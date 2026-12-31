"""Opt-in bridge between a paired desktop, the existing session locks and save sets."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from .contract import Binding, InvalidSet, resolve_roots
from .linux import LinuxSaveSet, OfflineError, _atomic_write_json


def _profile():
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    db = base / "br.memcard.desktop/memcard.db"
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute(
            "SELECT base_url FROM server_profile WHERE id=1 AND status='connected' "
            "AND credential_ref='memcard-server-token'"
        ).fetchone()
    if not row:
        raise InvalidSet("Reconecte o painel no MemCard Desktop.")
    return row[0].rstrip("/")


def _key():
    # Use the same Secret Service attributes as keyring_store.rs. No credentials
    # in the agent config, persisted queue, process arguments or child environment.
    tool = next(
        (p for p in ("/usr/bin/secret-tool", "/usr/sbin/secret-tool") if Path(p).is_file()), None
    )
    if not tool:
        raise InvalidSet("Instale secret-tool para acessar o cofre da sessão.")
    result = subprocess.run(
        [tool, "lookup", "service", "br.memcard.desktop", "username", "memcard-server-token"],
        capture_output=True,
        timeout=8,
        text=True,
        check=False,
    )
    if result.returncode or not result.stdout.strip():
        raise InvalidSet("Desbloqueie o cofre e confira o pareamento.")
    return result.stdout.strip()


def _roots(game):
    paths = [game.local_dir] if hasattr(game, "local_dir") else game.save_dirs
    if not paths or len(paths) > 16 or any(not Path(p).is_absolute() for p in paths):
        raise InvalidSet("Selecione pastas de save locais e dedicadas.")
    roots = resolve_roots(
        {("main" if i == 0 else f"extra{i}"): Path(path) for i, path in enumerate(paths)}
    )
    if any(p in (Path.home(), Path("/")) for p in roots.values()):
        raise InvalidSet("A pasta selecionada não é exclusiva deste jogo.")
    return roots


def _spec(game, roots, remote, local_profile):
    return {
        "game": game.name,
        "remote": remote,
        "local_profile": local_profile,
        "app": getattr(game, "app_id", ""),
        "folder": getattr(game, "jksv_folder", ""),
        "roots": {key: str(path) for key, path in roots.items()},
    }


def _endpoint(server, record):
    b = Binding(1, record["game_id"], record["player"], record["profile"], record["format"])
    return f"{server}/api/v1/games/{b.game}/save-sets/{b.player}/{b.profile}/{b.format}/"


def _peer_directories(game):
    """Check the other desktop-managed agent on every bind, review and sync."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    pc_peer = hasattr(game, "local_dir")
    paths = {base / ("memcard-pc-sync/config.json" if pc_peer else "memcard/switch-sync.json")}
    if not pc_peer:
        paths.add(Path.home() / ".config/memcard/switch-sync.json")
    for path in paths:
        try:
            with path.open("rb") as stream:
                limit = 4 * 1024 * 1024
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError
            games = json.loads(raw).get("games", [])
            if not isinstance(games, list):
                raise ValueError
            for row in games:
                if not row.get("enabled", True):
                    continue
                if pc_peer:
                    folders = row.get("save_dirs", []) + row.get("custom_save_paths", [])
                else:
                    folders = [row.get("local_dir")]
                if not isinstance(folders, list) or not all(isinstance(p, str) for p in folders):
                    raise ValueError
                yield from folders
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise InvalidSet("Confira a configuração do outro agente antes de vincular.") from exc


def _validated_roots(config, game):
    if not game.enabled or len([g for g in config.games if g.slug == game.slug]) != 1:
        raise InvalidSet("O jogo precisa estar ativo e ter um único vínculo.")
    if getattr(game, "slot_map", None):
        raise InvalidSet("Este jogo requer conversão de slots. Mantenha o modo anterior.")
    roots = _roots(game)
    directories = list(_peer_directories(game))
    for other in config.games:
        if other.slug == game.slug or not other.enabled:
            continue
        if hasattr(other, "local_dir"):
            directories.append(other.local_dir)
        else:
            directories.extend(other.save_dirs)
            directories.extend(getattr(other, "custom_save_paths", ()))
    for directory in directories:
        if not str(directory).strip():
            continue
        path = Path(os.path.expandvars(directory)).expanduser().resolve()
        if any(path.is_relative_to(root) or root.is_relative_to(path) for root in roots.values()):
            raise InvalidSet("Esta pasta já pertence a outro jogo ou agente.")
    state = config.state_dir.resolve()
    if any(state.is_relative_to(r) or r.is_relative_to(state) for r in roots.values()):
        raise InvalidSet("Use uma pasta de estado separada dos saves.")
    return roots


def bind(config, game, game_id, player, profile, format_id, local_profile="", reviewed=None):
    roots = _validated_roots(config, game)
    if reviewed is not None and (
        any(not Path(path).is_absolute() for path in reviewed)
        or list(roots.values()) != [Path(path).resolve(strict=True) for path in reviewed]
    ):
        raise InvalidSet("As pastas ou a ordem mudaram. Revise o vínculo.")
    server = _profile()
    spec = _spec(game, roots, config.remote, local_profile)
    record = dict(
        spec, server=server, game_id=game_id, player=player, profile=profile, format=format_id
    )
    parent = config.state_dir / "save-sets"
    folder = parent / game.slug
    if folder.exists():
        raise InvalidSet("Já existe um vínculo. Não é seguro substituir a base existente.")
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Probe the capability and device identity without modifying a live save.
    tmp = Path(tempfile.mkdtemp(dir=parent))
    try:
        with closing(LinuxSaveSet(_endpoint(server, record), _key(), roots, tmp)) as client:
            info = client._head()
            if not info["uploads_enabled"]:
                raise InvalidSet("O servidor não permite publicar saves.")
            record.update(device=info["device"], set=info["set"])
            _atomic_write_json(tmp / "binding.json", record)
        tmp.rename(folder)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)


def client_for(config, game, local_profile=""):
    folder = config.state_dir / "save-sets" / game.slug
    record = json.loads((folder / "binding.json").read_text())
    server = _profile()
    roots = _validated_roots(config, game)
    current = _spec(game, roots, config.remote, local_profile)
    if server != record["server"] or any(record[key] != value for key, value in current.items()):
        raise InvalidSet("Servidor, jogo, perfil ou pasta alterados. Revise o vínculo.")
    client = LinuxSaveSet(_endpoint(server, record), _key(), roots, folder)
    client.expected = (record["set"], record["device"])
    return client


def synchronize(config, game, local_profile="", *, dry_run=False, forced=False):
    if dry_run:
        return "skipped_empty", "Simulação. Nenhuma transferência realizada."
    if forced:
        return "conflict", "Restaure a revisão pelo histórico de conjuntos."
    try:
        with closing(client_for(config, game, local_profile)) as client:
            decision = client.sync()
    except OfflineError as exc:
        return "offline_local", str(exc)
    except InvalidSet as exc:
        return "conflict", str(exc)
    except Exception:
        return "error", "Falha ao verificar o conjunto. Confira a conexão, o cofre e as pastas."
    return {
        "publish": ("pushed", "Conjunto publicado e conferido."),
        "apply": ("pulled", "Conjunto restaurado e conferido."),
        "confirm": ("up_to_date", "Revisão confirmada neste aparelho."),
        "wait": ("skipped_empty", "Aguardando o primeiro save."),
        "defer": ("error", "Revisão pendente de verificação."),
        "conflict": ("conflict", "Os dois progressos foram preservados. Escolha uma versão."),
    }[decision]


def set_cli(args, config, guard, running, blocked=None):
    try:
        matches = [g for g in config.games if g.name == args.game]
        if len(matches) != 1 or args.dry_run:
            raise InvalidSet("Informe um único jogo configurado com --game e sem --dry-run.")
        game = matches[0]
        local_profile = ""
        if hasattr(game, "jksv_folder"):
            local_profile = (
                game.jksv_profile or config.profile_for_folder(game.jksv_folder) or ""
            ).strip()
        with guard(game):
            if blocked and blocked(game):
                raise InvalidSet("Heroic indisponível ou nuvem da loja ativa. Confira a instalação.")
            if running(game):
                raise InvalidSet("Feche o jogo antes de revisar ou vincular.")
            if args.bind_set is not None:
                bind(
                    config,
                    game,
                    args.bind_set,
                    args.set_player,
                    args.set_profile,
                    args.set_format,
                    local_profile,
                    reviewed=args.bind_root,
                )
                print(
                    "Conjunto vinculado. A próxima sincronização vai conferir os dois progressos."
                )
                return 0
            from .resolution import choose_set, import_candidate, review_set

            with closing(client_for(config, game, local_profile)) as client:
                if args.import_from is not None:
                    if not args.review_set and args.choose_set != "import":
                        raise InvalidSet("Confira a cópia externa antes de escolher.")
                    if args.choose_set and not args.review_id:
                        raise InvalidSet("Confirme o identificador da comparação.")
                    result = import_candidate(
                        client, Path(args.import_from), None if args.review_set else args.review_id
                    )
                    print(
                        json.dumps(result) if args.review_set else "Cópia importada e confirmada."
                    )
                    return 0
                if args.review_set:
                    print(json.dumps(review_set(client)))
                    return 0
                result = choose_set(client, args.choose_set, args.review_id)
                if result in {"confirm", "publish"}:
                    print("Versão confirmada neste aparelho. Sincronize os outros aparelhos.")
                    return 0
                raise InvalidSet("A aplicação ainda precisa ser confirmada. Confira as versões.")
    except InvalidSet as exc:
        print(str(exc))
    except (TimeoutError, BlockingIOError):
        print("Sessão ocupada. Aguarde o fim da partida ou transferência.")
    except Exception:
        print("Não foi possível conferir o conjunto. Verifique o pareamento, o cofre e as pastas.")
    return 2
