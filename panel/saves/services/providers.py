from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from django.conf import settings

from saves.models import Game, SaveVersion
from saves.services.runtime_settings import get_setting

PASSWORD_PLACEHOLDER = "SUA_SENHA_WEBDAV"
DEFAULT_WEBDAV_USER = "memcard"
DEFAULT_EMULATOR_FOLDER = "PPSSPP-Ext"

PROVIDER_FOLDERS: tuple[tuple[str, str], ...] = (
    ("retroarch", "RetroArch (Cloud Sync)"),
    ("jksv", "Nintendo Switch (JKSV)"),
    ("pc", "PC moderno (Ludusavi + rclone)"),
    ("standalone", "Emuladores standalone"),
)


def _extract_host_only(raw_host: str) -> str:
    host = (raw_host or "").strip()
    if not host:
        return ""
    if "://" in host:
        parsed = urlparse(host)
        return parsed.hostname or ""
    # Strip :port for IPv4/hostnames or [ipv6]:port
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end != -1 else host
    return host.split(":", 1)[0]


def normalize_origin(raw_origin: str, fallback: str = "http://192.168.0.10:8080") -> str:
    cleaned = (raw_origin or "").strip().rstrip("/")
    if not cleaned:
        return fallback
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"http://{cleaned}"
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return fallback
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def sanitize_folder_segment(raw: str, fallback: str = DEFAULT_EMULATOR_FOLDER) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (raw or "").strip()).strip("-.")
    return cleaned or fallback


def build_webdav_presets(request_host: str = "") -> list[dict[str, str]]:
    """Retorna presets de endereço WebDAV (LAN, Tailscale, URL pública) a partir do .env."""
    presets: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    port = settings.WEBDAV_PORT or "8080"
    bind_ip = settings.WEBDAV_BIND_IP
    if bind_ip in {"", "0.0.0.0", "127.0.0.1", "localhost", "::"}:
        req_hostname = _extract_host_only(request_host)
        lan_host = (
            req_hostname
            if req_hostname and req_hostname not in {"127.0.0.1", "localhost"}
            else (bind_ip if bind_ip and bind_ip != "0.0.0.0" else "192.168.0.10")
        )
    else:
        lan_host = bind_ip

    lan_url = normalize_origin(f"http://{lan_host}:{port}")
    presets.append({"id": "lan", "label": "Rede local (LAN)", "url": lan_url})
    seen_urls.add(lan_url)

    tailscale_ip = get_setting("WEBDAV_TAILSCALE_IP", "")
    if tailscale_ip:
        ts_url = normalize_origin(f"http://{tailscale_ip}:{port}")
        if ts_url not in seen_urls:
            presets.append({"id": "tailscale", "label": "Tailscale", "url": ts_url})
            seen_urls.add(ts_url)

    public_url = get_setting("WEBDAV_PUBLIC_URL", "")
    if public_url:
        pub_url = normalize_origin(public_url)
        if pub_url not in seen_urls:
            presets.append({"id": "public", "label": "HTTPS / Domínio", "url": pub_url})
            seen_urls.add(pub_url)

    return presets


def get_provider_folder_status() -> dict[str, dict]:
    """Verifica existência das pastas esperadas em SAVES_ROOT e contagem de saves indexados."""
    saves_root = Path(settings.SAVES_ROOT)
    status: dict[str, dict] = {}
    for folder, label in PROVIDER_FOLDERS:
        folder_path = saves_root / folder
        exists = folder_path.is_dir()
        qs = SaveVersion.objects.filter(relative_path__startswith=f"{folder}/")
        versions_count = qs.count()
        games_count = qs.values("game_id").distinct().count()
        status[folder] = {
            "folder": folder,
            "label": label,
            "exists": exists,
            "versions_count": versions_count,
            "games_count": games_count,
        }
    return status


def _escape_cfg_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _shell_single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def render_jksv_webdav_json(origin: str, username: str, password: str) -> str:
    payload = {
        "origin": normalize_origin(origin),
        "basepath": "jksv",
        "username": username,
        "password": password,
    }
    return json.dumps(payload, indent=4, ensure_ascii=False) + "\n"


def render_retroarch_cfg(origin: str, username: str, password: str) -> str:
    base = normalize_origin(origin)
    return (
        "# MemCard — RetroArch 1.22+ Cloud Sync (WebDAV)\n"
        "# Edite o retroarch.cfg sempre com o RetroArch FECHADO.\n"
        'cloud_sync_enable = "true"\n'
        'cloud_sync_driver = "webdav"\n'
        f'webdav_url = "{_escape_cfg_value(base)}/retroarch/"\n'
        f'webdav_username = "{_escape_cfg_value(username)}"\n'
        f'webdav_password = "{_escape_cfg_value(password)}"\n'
        'cloud_sync_destructive = "false"\n'
        'cloud_sync_sync_mode = "0"\n'
        'cloud_sync_sync_saves = "true"\n'
        'cloud_sync_sync_configs = "false"\n'
        'cloud_sync_sync_thumbs = "false"\n'
        'cloud_sync_sync_system = "false"\n'
        'savefiles_in_content_dir = "false"\n'
        'savestates_in_content_dir = "false"\n'
        'sort_savefiles_enable = "true"\n'
        'sort_savestates_enable = "true"\n'
    )


def list_jksv_game_folders() -> list[str]:
    """Lista todas as pastas de jogos já existentes em SAVES_ROOT/jksv/ e no banco (core=JKSV)."""
    found: set[str] = set()
    jksv_dir = Path(settings.SAVES_ROOT) / "jksv"
    if jksv_dir.is_dir():
        try:
            for entry in jksv_dir.iterdir():
                if entry.is_dir() and not entry.name.startswith("."):
                    found.add(entry.name)
        except OSError:
            pass
    try:
        for name in Game.objects.filter(core="JKSV").values_list("name", flat=True):
            if name:
                found.add(name)
    except Exception:
        pass
    return sorted(found, key=str.lower)


def _extract_profile_from_jksv_filename(filename: str) -> str:
    """Extrai o nome do perfil de um `.zip` do JKSV (`Daniel - 2026...zip`, `PC - Daniel.zip`, `PC - Daniel - 2026...zip`)."""
    name = (filename or "").strip()
    if not name.lower().endswith(".zip"):
        return ""
    stem = name[:-4].strip()
    if not stem:
        return ""
    # Ignora backups automáticos pré-restauração criados pelo JKSV (`AUTO - <Perfil> - <data>.zip`)
    if stem.lower().startswith(("auto - ", "auto-", "auto_")) or stem.lower() == "auto":
        return ""
    # Remove prefixo de dispositivo ("PC - " ou "Android - ")
    for dev_pfx in ("pc - ", "android - "):
        if stem.lower().startswith(dev_pfx):
            rest = stem[len(dev_pfx):].strip()
            if not rest or rest.lower() == "latest" or rest[:4].isdigit():
                return ""
            if " - " in rest:
                cand = rest.split(" - ", 1)[0].strip()
                if cand and cand.lower() != "latest" and not cand[:4].isdigit():
                    return cand
                return ""
            return rest
    if " - " in stem:
        cand = stem.split(" - ", 1)[0].strip()
        if cand and cand.lower() not in {"pc", "android", "latest"} and not cand[:4].isdigit():
            return cand
        return ""
    # Ex.: Daniel_2026-12-13.zip ou Daniel.zip
    parts = stem.split("_", 1)
    cand = parts[0].strip()
    if cand and cand.lower() not in {"pc", "android", "latest"} and not cand[:4].isdigit():
        return cand
    return ""


def extract_jksv_profile_from_relpath(rel_posix: str) -> str:
    """Extrai o perfil JKSV a partir de um `relative_path` (`jksv/<Jogo>/<Arquivo>.zip` ou `jksv/<Jogo>/<Perfil>/<Arquivo>.zip`)."""
    parts = [p for p in str(rel_posix or "").replace("\\", "/").split("/") if p]
    if len(parts) < 3 or parts[0].lower() != "jksv":
        return ""
    if len(parts) >= 4 and parts[2].lower() not in {"deleted", "pc"}:
        return parts[2]
    return _extract_profile_from_jksv_filename(parts[-1])


def list_jksv_profiles() -> list[str]:
    """Descobre automaticamente os perfis existentes nos backups de `/jksv/<Jogo>/` (prefixo do .zip ou subpasta)."""
    found: dict[str, str] = {}
    jksv_dir = Path(settings.SAVES_ROOT) / "jksv"
    if jksv_dir.is_dir():
        try:
            for game_dir in jksv_dir.iterdir():
                if not game_dir.is_dir() or game_dir.name.startswith("."):
                    continue
                for entry in game_dir.iterdir():
                    if entry.name.startswith("."):
                        continue
                    if entry.is_dir() and entry.name.lower() not in {"deleted", "pc"}:
                        found.setdefault(entry.name.lower(), entry.name)
                    elif entry.is_file() and entry.name.lower().endswith(".zip"):
                        prof = _extract_profile_from_jksv_filename(entry.name)
                        if prof:
                            found.setdefault(prof.lower(), prof)
        except OSError:
            pass
    try:
        from saves.models import SaveVersion

        for rel in SaveVersion.objects.filter(
            relative_path__istartswith="jksv/"
        ).values_list("relative_path", flat=True).distinct():
            parts = [p for p in str(rel).split("/") if p]
            if len(parts) >= 3:
                if len(parts) >= 4 and parts[2].lower() not in {"deleted", "pc"}:
                    found.setdefault(parts[2].lower(), parts[2])
                prof = _extract_profile_from_jksv_filename(parts[-1])
                if prof:
                    found.setdefault(prof.lower(), prof)
    except Exception:
        pass
    return sorted(found.values(), key=str.lower)


def resolve_game_jksv_folder(game) -> str:
    """Resolve o nome exato da pasta em `/jksv/` correspondente a um `Game` do catálogo."""
    try:
        from saves.models import SaveVersion

        for rel in SaveVersion.objects.filter(
            game=game, relative_path__istartswith="jksv/"
        ).values_list("relative_path", flat=True)[:10]:
            parts = [p for p in str(rel).split("/") if p]
            if len(parts) >= 2:
                return parts[1]
    except Exception:
        pass

    if (getattr(game, "core", "") or "").strip().upper() == "JKSV":
        jksv_dir = Path(settings.SAVES_ROOT) / "jksv"
        if jksv_dir.is_dir():
            target_low = (game.name or "").strip().lower()
            try:
                for entry in jksv_dir.iterdir():
                    if entry.is_dir() and entry.name.lower() == target_low:
                        return entry.name
            except OSError:
                pass
        return (game.name or "").strip()
    return ""


def list_jksv_profiles_for_folder(jksv_folder: str, *, game=None) -> list[str]:
    """Lista os perfis encontrados especificamente em `/jksv/<jksv_folder>/` (e nos arquivos do `game`)."""
    found: dict[str, str] = {}
    folder = (jksv_folder or "").strip().strip("/")
    if folder:
        game_dir = Path(settings.SAVES_ROOT) / "jksv" / folder
        if game_dir.is_dir():
            try:
                for entry in game_dir.iterdir():
                    if entry.name.startswith("."):
                        continue
                    if entry.is_dir() and entry.name.lower() not in {"deleted", "pc"}:
                        found.setdefault(entry.name.lower(), entry.name)
                    elif entry.is_file() and entry.name.lower().endswith(".zip"):
                        prof = _extract_profile_from_jksv_filename(entry.name)
                        if prof:
                            found.setdefault(prof.lower(), prof)
            except OSError:
                pass

    if game is not None:
        try:
            from saves.models import SaveVersion

            rels = list(
                SaveVersion.objects.filter(
                    game=game, relative_path__istartswith="jksv/"
                ).values_list("relative_path", flat=True).distinct()[:100]
            )
            for rel in rels:
                parts = [p for p in str(rel).split("/") if p]
                if len(parts) >= 3:
                    if len(parts) >= 4 and parts[2].lower() not in {"deleted", "pc"}:
                        found.setdefault(parts[2].lower(), parts[2])
                    prof = _extract_profile_from_jksv_filename(parts[-1])
                    if prof:
                        found.setdefault(prof.lower(), prof)
        except Exception:
            pass

    return sorted(found.values(), key=str.lower)


def get_game_jksv_profile_info(game, payload: dict | None = None) -> dict | None:
    """Retorna metadados de seleção de perfil Switch/JKSV para exibir no catálogo e na página do jogo."""
    jksv_folder = resolve_game_jksv_folder(game)
    if not jksv_folder:
        return None
    cfg = payload if payload is not None else load_saved_switch_sync_payload()
    game_profiles = cfg.get("game_profiles") or {}
    selected = ""
    if isinstance(game_profiles, dict):
        for k, v in game_profiles.items():
            if str(k).strip().lower() == jksv_folder.lower():
                selected = str(v or "").strip()
                break
    if not selected:
        for item in cfg.get("games") or []:
            if isinstance(item, dict) and str(item.get("jksv_folder") or "").strip().lower() == jksv_folder.lower():
                selected = str(item.get("jksv_profile") or "").strip()
                break

    global_profile = str(cfg.get("jksv_profile") or "").strip()
    profiles = list_jksv_profiles_for_folder(jksv_folder, game=game)
    if selected and all(p.lower() != selected.lower() for p in profiles):
        profiles.append(selected)
        profiles.sort(key=str.lower)

    return {
        "jksv_folder": jksv_folder,
        "profiles": profiles,
        "selected": selected,
        "global_profile": global_profile,
        "effective": selected or global_profile,
    }


def set_game_jksv_profile(
    jksv_folder: str,
    profile: str,
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> tuple[bool, str]:
    """Define (ou limpa) o perfil JKSV de um jogo específico e publica `.memcard-switch-sync.json`."""
    folder = (jksv_folder or "").strip().strip("/")
    prof = (profile or "").strip()
    if not folder:
        raise ValueError("Pasta JKSV inválida.")

    payload = load_saved_switch_sync_payload()
    game_profiles = dict(payload.get("game_profiles") or {})
    # Remove chave anterior equivalente (case-insensitive)
    for existing_key in [k for k in game_profiles if str(k).strip().lower() == folder.lower()]:
        game_profiles.pop(existing_key, None)
    if prof:
        game_profiles[folder] = prof
    payload["game_profiles"] = game_profiles

    # Sincroniza também se houver entrada manual explícita deste jogo em `games`
    for item in payload.get("games") or []:
        if isinstance(item, dict) and str(item.get("jksv_folder") or "").strip().lower() == folder.lower():
            item["jksv_profile"] = prof

    requested_at = datetime.now(timezone.utc).isoformat()
    payload["updated_at"] = requested_at

    _, published, method = save_switch_sync_payload(
        json.dumps(payload, indent=2, ensure_ascii=False),
        origin=origin,
        username=username,
        password=password,
        return_meta=True,
    )
    return published, method, requested_at


def read_pc_sync_status(
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> dict | None:
    """Lê `/jksv/.memcard-pc-status.json` publicado pelo agente no PC (disco local ou fallback WebDAV)."""
    status_path = Path(settings.SAVES_ROOT) / "jksv" / REMOTE_PC_STATUS_NAME
    if status_path.is_file():
        try:
            data = json.loads(status_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    webdav_user = (username or getattr(settings, "WEBDAV_USER", "") or "").strip()
    webdav_pass = password or getattr(settings, "WEBDAV_PASS", "") or ""
    if origin and webdav_user and webdav_pass:
        try:
            import requests

            get_url = f"{normalize_origin(origin)}/jksv/{REMOTE_PC_STATUS_NAME}"
            resp = requests.get(
                get_url,
                auth=(webdav_user, webdav_pass),
                timeout=4,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return None


def load_switch_pc_sync_script() -> str:
    """Carrega o código-fonte de `switch-pc-sync.py` para embutir no instalador 1-clique."""
    candidates = (
        Path(settings.BASE_DIR) / "saves" / "client_scripts" / "switch_pc_sync.py",
        Path(settings.BASE_DIR).parent / "scripts" / "switch-pc-sync.py",
    )
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError("Script cliente switch-pc-sync.py não encontrado.")


def render_jksv_pc_rclone_cmd(origin: str, username: str, password: str) -> str:
    base = normalize_origin(origin)
    return (
        "# 1. Criar o remote WebDAV /jksv/ no rclone (uma única vez)\n"
        f"rclone config create memcard-jksv webdav "
        f"url={_shell_single_quote(base + '/jksv/')} "
        f"vendor=other "
        f"user={_shell_single_quote(username)} "
        f"pass={_shell_single_quote(password)}\n\n"
        "# 2. Sincronizar manualmente Switch <-> PC (teste com --dry-run primeiro)\n"
        "~/.local/bin/memcard-switch-sync --dry-run\n"
        "~/.local/bin/memcard-switch-sync\n\n"
        "# 3. Opcional: usar como wrapper estilo Steam Cloud no atalho do jogo\n"
        "~/.local/bin/memcard-switch-sync --game 'Super Mario Odyssey' --wrap -- /caminho/do/OdysseyRecomp\n"
    )


SWITCH_SYNC_SETTING_KEY = "SWITCH_SYNC_CONFIG"
REMOTE_SWITCH_SYNC_CONFIG_NAME = ".memcard-switch-sync.json"
REMOTE_PC_STATUS_NAME = ".memcard-pc-status.json"


def default_switch_sync_payload() -> dict:
    return {
        "remote": "memcard-jksv:",
        "state_dir": "~/.local/state/memcard/switch-sync",
        "pc_prefix": "PC - ",
        "pc_zip_mode": "fixed",
        "cleanup_old_pc_zips": True,
        "jksv_profile": "",
        "game_profiles": {},
        "auto_discover_recomps": True,
        "auto_scan_mounted_drives": True,
        "recomp_scan_roots": [
            "~/.local/share",
            "~/.config",
            "~/Games",
            "~/.var/app",
        ],
        "initial_conflict_policy": "newest",
        "remote_config_sync": True,
        "auto_wrap_desktop": True,
        "save_debounce_seconds": 3,
        "emulator_save_roots": [],
        "games": [],
    }


def load_saved_switch_sync_payload() -> dict:
    """Carrega a lista Switch <-> PC salva no painel (AppSetting) ou retorna o modelo inicial limpo."""
    try:
        from saves.models import AppSetting

        row = AppSetting.objects.filter(key=SWITCH_SYNC_SETTING_KEY).only("value").first()
        if row and row.value.strip():
            parsed = json.loads(row.value)
            if isinstance(parsed, dict):
                base = default_switch_sync_payload()
                base.update(parsed)
                if not isinstance(base.get("games"), list):
                    base["games"] = []
                if not isinstance(base.get("emulator_save_roots"), list):
                    base["emulator_save_roots"] = []
                if not isinstance(base.get("game_profiles"), dict):
                    base["game_profiles"] = {}
                if not isinstance(base.get("recomp_scan_roots"), list):
                    base["recomp_scan_roots"] = default_switch_sync_payload()["recomp_scan_roots"]
                return base
    except Exception:
        pass
    return default_switch_sync_payload()


def publish_switch_sync_config_to_jksv(
    normalized_json: str,
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> tuple[bool, str]:
    """Publica `.memcard-switch-sync.json` em `/jksv/` para o agente no PC atualizar sem rebaixar o instalador."""
    jksv_dir = Path(settings.SAVES_ROOT) / "jksv"
    if jksv_dir.is_dir():
        target = jksv_dir / REMOTE_SWITCH_SYNC_CONFIG_NAME
        try:
            target.write_text(normalized_json, encoding="utf-8")
            return True, "filesystem"
        except OSError:
            pass

    # Fallback: se /saves está montado read-only no painel, tenta PUT direto no WebDAV
    webdav_user = (username or getattr(settings, "WEBDAV_USER", "") or "").strip()
    webdav_pass = password or getattr(settings, "WEBDAV_PASS", "") or ""
    if origin and webdav_user and webdav_pass:
        try:
            import requests

            put_url = f"{normalize_origin(origin)}/jksv/{REMOTE_SWITCH_SYNC_CONFIG_NAME}"
            resp = requests.put(
                put_url,
                data=normalized_json.encode("utf-8"),
                auth=(webdav_user, webdav_pass),
                headers={"Content-Type": "application/json; charset=utf-8"},
                timeout=5,
            )
            if resp.status_code in {200, 201, 204}:
                return True, "webdav"
        except Exception:
            pass

    return False, "panel_only"


def save_switch_sync_payload(
    raw_json: str,
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
    return_meta: bool = False,
):
    """Valida e persiste o JSON da lista Switch <-> PC em AppSetting e publica em `/jksv/` quando possível."""
    from saves.models import AppSetting

    parsed = json.loads(raw_json)
    if not isinstance(parsed, dict):
        raise ValueError("O JSON de configuração precisa ser um objeto { ... }.")
    normalized = json.dumps(parsed, indent=2, ensure_ascii=False) + "\n"
    AppSetting.objects.update_or_create(
        key=SWITCH_SYNC_SETTING_KEY,
        defaults={"value": normalized},
    )
    published, method = publish_switch_sync_config_to_jksv(
        normalized,
        origin=origin,
        username=username,
        password=password,
    )
    if return_meta:
        return normalized, published, method
    return normalized


def render_switch_sync_json(discovered_folders: list[str] | None = None) -> str:
    payload = load_saved_switch_sync_payload()
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_switch_sync_systemd_service() -> str:
    return (
        "[Unit]\n"
        "Description=Sincronização bidirecional Switch (JKSV) <-> PC (MemCard)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "ExecStart=%h/.local/bin/memcard-switch-sync\n"
    )


def render_switch_sync_systemd_timer() -> str:
    return (
        "[Unit]\n"
        "Description=Timer de sincronização Switch (JKSV) <-> PC (MemCard)\n\n"
        "[Timer]\n"
        "OnCalendar=*:0/5\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def render_switch_sync_watch_service() -> str:
    return (
        "[Unit]\n"
        "Description=Monitor instantâneo de trocas de perfil Switch <-> PC (MemCard)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=%h/.local/bin/memcard-switch-sync --watch --watch-interval 2\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def render_switch_sync_systemd_install_cmd(
    service_content: str | None = None,
    timer_content: str | None = None,
) -> str:
    svc = (
        service_content
        if service_content is not None
        else render_switch_sync_systemd_service()
    ).rstrip("\n")
    tmr = (
        timer_content
        if timer_content is not None
        else render_switch_sync_systemd_timer()
    ).rstrip("\n")
    svc_delim = _heredoc_delimiter(svc, "EOF")
    tmr_delim = _heredoc_delimiter(tmr, "EOF")
    return (
        "mkdir -p ~/.config/systemd/user\n\n"
        f"cat <<'{svc_delim}' > ~/.config/systemd/user/switch-sync.service\n"
        f"{svc}\n"
        f"{svc_delim}\n\n"
        f"cat <<'{tmr_delim}' > ~/.config/systemd/user/switch-sync.timer\n"
        f"{tmr}\n"
        f"{tmr_delim}\n\n"
        "systemctl --user daemon-reload\n"
        "systemctl --user enable --now switch-sync.timer\n"
    )


def render_switch_sync_all_in_one_installer(
    origin: str,
    username: str,
    password: str,
    *,
    config_json: str | None = None,
    service_content: str | None = None,
    timer_content: str | None = None,
) -> str:
    """Gera um único script .sh auto-contido que instala e ativa todo o sync Switch <-> PC sem precisar clonar o repositório."""
    base = normalize_origin(origin)
    script_src = load_switch_pc_sync_script().rstrip("\n")
    cfg_src = (
        config_json.strip()
        if config_json and config_json.strip()
        else render_switch_sync_json().strip()
    )
    svc_src = (
        service_content
        if service_content is not None
        else render_switch_sync_systemd_service()
    ).rstrip("\n")
    tmr_src = (
        timer_content
        if timer_content is not None
        else render_switch_sync_systemd_timer()
    ).rstrip("\n")
    watch_src = render_switch_sync_watch_service().rstrip("\n")

    py_delim = _heredoc_delimiter(script_src, "MEMCARD_PY_EOF")
    cfg_delim = _heredoc_delimiter(cfg_src, "MEMCARD_CFG_EOF")
    svc_delim = _heredoc_delimiter(svc_src, "MEMCARD_SVC_EOF")
    tmr_delim = _heredoc_delimiter(tmr_src, "MEMCARD_TMR_EOF")
    watch_delim = _heredoc_delimiter(watch_src, "MEMCARD_WATCH_EOF")

    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n\n"
        "echo '=== MemCard — Instalador Automático Switch (JKSV) <-> PC ==='\n\n"
        "if ! command -v python3 >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1; then\n"
        "  echo '[0/5] Instalando dependências ausentes (python3 / rclone) ...'\n"
        "  if command -v pacman >/dev/null 2>&1; then\n"
        "    sudo pacman -S --needed --noconfirm python rclone\n"
        "  elif command -v apt-get >/dev/null 2>&1; then\n"
        "    sudo apt-get update && sudo apt-get install -y python3 rclone\n"
        "  elif command -v dnf >/dev/null 2>&1; then\n"
        "    sudo dnf install -y python3 rclone\n"
        "  else\n"
        "    echo 'Erro: instale python3 e rclone manualmente e rode este script novamente.' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "fi\n\n"
        "echo '[1/5] Instalando agente em ~/.local/bin/memcard-switch-sync ...'\n"
        "mkdir -p ~/.local/bin ~/.config/memcard ~/.config/systemd/user\n"
        f"cat <<'{py_delim}' > ~/.local/bin/memcard-switch-sync\n"
        f"{script_src}\n"
        f"{py_delim}\n"
        "chmod +x ~/.local/bin/memcard-switch-sync\n"
        "for rc in \"$HOME/.bashrc\" \"$HOME/.zshrc\"; do\n"
        "  if [ -f \"$rc\" ] && ! grep -q '.local/bin' \"$rc\"; then\n"
        "    echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> \"$rc\"\n"
        "  fi\n"
        "done\n\n"
        "echo '[2/5] Configurando e testando remote WebDAV memcard-jksv no rclone ...'\n"
        f"WEBDAV_PASS={_shell_single_quote(password)}\n"
        f"if [ \"$WEBDAV_PASS\" = {_shell_single_quote(PASSWORD_PLACEHOLDER)} ] || [ -z \"$WEBDAV_PASS\" ]; then\n"
        "  echo ''\n"
        "  echo 'Atenção: o instalador foi baixado sem clicar em \"Usar senha do .env\" no painel.'\n"
        "  if [ -t 0 ]; then\n"
        "    read -rsp 'Digite a senha real do WebDAV (WEBDAV_PASS) para configurar o rclone: ' WEBDAV_PASS\n"
        "    echo ''\n"
        "  fi\n"
        f"  if [ -z \"$WEBDAV_PASS\" ] || [ \"$WEBDAV_PASS\" = {_shell_single_quote(PASSWORD_PLACEHOLDER)} ]; then\n"
        "    echo 'Erro: senha WebDAV ausente. Volte ao painel, clique em \"Usar senha do .env\" e baixe novamente.' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "fi\n"
        f"rclone config create memcard-jksv webdav "
        f"url={_shell_single_quote(base + '/jksv/')} "
        f"vendor=other "
        f"user={_shell_single_quote(username)} "
        "pass=\"$WEBDAV_PASS\" >/dev/null\n"
        "rclone lsd memcard-jksv: >/dev/null\n"
        "echo 'Conexão WebDAV autenticada com sucesso!'\n\n"
        "echo '[3/5] Gravando configuração em ~/.config/memcard/switch-sync.json ...'\n"
        f"cat <<'{cfg_delim}' > ~/.config/memcard/switch-sync.json\n"
        f"{cfg_src}\n"
        f"{cfg_delim}\n\n"
        "echo '[4/5] Instalando e ativando timer (5 min) + monitor instantâneo de perfis ...'\n"
        f"cat <<'{svc_delim}' > ~/.config/systemd/user/switch-sync.service\n"
        f"{svc_src}\n"
        f"{svc_delim}\n\n"
        f"cat <<'{tmr_delim}' > ~/.config/systemd/user/switch-sync.timer\n"
        f"{tmr_src}\n"
        f"{tmr_delim}\n\n"
        f"cat <<'{watch_delim}' > ~/.config/systemd/user/switch-sync-watch.service\n"
        f"{watch_src}\n"
        f"{watch_delim}\n\n"
        "if command -v systemctl >/dev/null 2>&1; then\n"
        "  systemctl --user daemon-reload\n"
        "  systemctl --user enable --now switch-sync.timer switch-sync-watch.service\n"
        "  systemctl --user restart switch-sync-watch.service\n"
        "  echo 'Timer e monitor instantâneo (switch-sync-watch.service) ativos!'\n"
        "else\n"
        "  echo 'Aviso: systemctl não encontrado; agende ~/.local/bin/memcard-switch-sync pelo cron.'\n"
        "fi\n\n"
        "echo '[5/5] Descobrindo jogos e executando a 1ª sincronização agora ...'\n"
        "~/.local/bin/memcard-switch-sync --scan || true\n"
        "~/.local/bin/memcard-switch-sync || true\n\n"
        "echo ''\n"
        "echo 'Tudo pronto e sincronizado! Nenhum passo extra necessário.'\n"
        "echo 'Troque os perfis de cada jogo diretamente na tela inicial (Jogos) do painel.'\n"
    )


def render_switch_sync_android_installer(
    origin: str,
    username: str,
    password: str,
    *,
    emu_name: str = "Eden Android",
    emu_root_dir: str = "/storage/emulated/0/Eden/nand/user/save/0000000000000000",
    create_missing: bool = True,
) -> str:
    """Gera instalador auto-contido para Termux (Android) sincronizar Switch <-> Android <-> PC via /jksv/."""
    base = normalize_origin(origin)
    script_src = load_switch_pc_sync_script().rstrip("\n")
    saved_panel = load_saved_switch_sync_payload()

    clean_emu_name = (emu_name or "Eden Android").strip() or "Eden Android"
    clean_emu_dir = (
        emu_root_dir or "/storage/emulated/0/Eden/nand/user/save/0000000000000000"
    ).strip()

    android_cfg = {
        "remote": "memcard-jksv:",
        "state_dir": "~/.local/state/memcard/switch-sync",
        "pc_prefix": "Android - ",
        "pc_zip_mode": "fixed",
        "cleanup_old_pc_zips": True,
        "preserve_local_paths": True,
        "remote_config_sync": True,
        "auto_discover_recomps": False,
        "auto_wrap_desktop": False,
        "initial_conflict_policy": saved_panel.get("initial_conflict_policy") or "newest",
        "jksv_profile": saved_panel.get("jksv_profile") or "",
        "game_profiles": saved_panel.get("game_profiles") or {},
        "emulator_save_roots": [
            {
                "name": clean_emu_name,
                "root_dir": clean_emu_dir,
                "process_names": [],
                "create_missing": bool(create_missing),
                "enabled": True,
            }
        ],
        "games": [],
    }
    cfg_src = json.dumps(android_cfg, indent=2, ensure_ascii=False)
    py_delim = _heredoc_delimiter(script_src, "MEMCARD_PY_EOF")
    cfg_delim = _heredoc_delimiter(cfg_src, "MEMCARD_CFG_EOF")

    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n\n"
        "echo '=== MemCard — Instalador Automático Switch (JKSV) <-> Android (Termux) ==='\n\n"
        "if command -v pkg >/dev/null 2>&1; then\n"
        "  if ! command -v python3 >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1; then\n"
        "    echo '[0/5] Instalando python e rclone no Termux ...'\n"
        "    pkg update -y && pkg install -y python rclone\n"
        "  fi\n"
        "fi\n\n"
        "if ! command -v python3 >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1; then\n"
        "  echo 'Erro: python3 e rclone são obrigatórios. No Termux rode: pkg install python rclone' >&2\n"
        "  exit 1\n"
        "fi\n\n"
        "if [ ! -d \"$HOME/storage/shared\" ] && command -v termux-setup-storage >/dev/null 2>&1; then\n"
        "  echo 'Solicitando permissão de armazenamento no Android (aceite no pop-up)...'\n"
        "  termux-setup-storage || true\n"
        "  sleep 2\n"
        "fi\n\n"
        "echo '[1/5] Instalando agente em ~/.local/bin/memcard-switch-sync ...'\n"
        "mkdir -p ~/.local/bin ~/.config/memcard ~/.shortcuts\n"
        f"cat <<'{py_delim}' > ~/.local/bin/memcard-switch-sync\n"
        f"{script_src}\n"
        f"{py_delim}\n"
        "chmod +x ~/.local/bin/memcard-switch-sync\n"
        "if [ ! -f \"$HOME/.bashrc\" ] || ! grep -q '.local/bin' \"$HOME/.bashrc\"; then\n"
        "  echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> \"$HOME/.bashrc\"\n"
        "fi\n\n"
        "echo '[2/5] Configurando e testando remote WebDAV memcard-jksv no rclone ...'\n"
        f"WEBDAV_PASS={_shell_single_quote(password)}\n"
        f"if [ \"$WEBDAV_PASS\" = {_shell_single_quote(PASSWORD_PLACEHOLDER)} ] || [ -z \"$WEBDAV_PASS\" ]; then\n"
        "  echo ''\n"
        "  echo 'Atenção: o instalador foi baixado sem clicar em \"Usar senha do .env\" no painel.'\n"
        "  if [ -t 0 ]; then\n"
        "    read -rsp 'Digite a senha real do WebDAV (WEBDAV_PASS) para configurar o rclone: ' WEBDAV_PASS\n"
        "    echo ''\n"
        "  fi\n"
        f"  if [ -z \"$WEBDAV_PASS\" ] || [ \"$WEBDAV_PASS\" = {_shell_single_quote(PASSWORD_PLACEHOLDER)} ]; then\n"
        "    echo 'Erro: senha WebDAV ausente. Volte ao painel, clique em \"Usar senha do .env\" e baixe novamente.' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "fi\n"
        f"rclone config create memcard-jksv webdav "
        f"url={_shell_single_quote(base + '/jksv/')} "
        f"vendor=other "
        f"user={_shell_single_quote(username)} "
        "pass=\"$WEBDAV_PASS\" >/dev/null\n"
        "rclone lsd memcard-jksv: >/dev/null\n"
        "echo 'Conexão WebDAV autenticada com sucesso!'\n\n"
        "echo '[3/5] Gravando configuração Android em ~/.config/memcard/switch-sync.json ...'\n"
        f"cat <<'{cfg_delim}' > ~/.config/memcard/switch-sync.json\n"
        f"{cfg_src}\n"
        f"{cfg_delim}\n\n"
        "echo '[4/5] Criando atalhos de 1 toque para Termux:Widget (~/.shortcuts/) ...'\n"
        "cat <<'WIDGET_EOF' > \"$HOME/.shortcuts/Sync Switch (MemCard).sh\"\n"
        "#!/data/data/com.termux/files/usr/bin/bash\n"
        "~/.local/bin/memcard-switch-sync\n"
        "echo ''\n"
        "read -rp 'Concluído! Pressione Enter para fechar...' _\n"
        "WIDGET_EOF\n"
        "chmod +x \"$HOME/.shortcuts/Sync Switch (MemCard).sh\"\n"
        "cat <<'WATCH_WIDGET_EOF' > \"$HOME/.shortcuts/Monitor Switch Live (MemCard).sh\"\n"
        "#!/data/data/com.termux/files/usr/bin/bash\n"
        "~/.local/bin/memcard-switch-sync --watch --watch-interval 2\n"
        "WATCH_WIDGET_EOF\n"
        "chmod +x \"$HOME/.shortcuts/Monitor Switch Live (MemCard).sh\"\n\n"
        "echo '[5/5] Descobrindo jogos pelo Title ID e executando a 1ª sincronização agora ...'\n"
        "~/.local/bin/memcard-switch-sync --scan || true\n"
        "~/.local/bin/memcard-switch-sync || true\n\n"
        "echo ''\n"
        "echo 'Tudo pronto e sincronizado no Android! Nenhum passo extra necessário.'\n"
        "echo 'Use o widget Sync Switch (MemCard) na tela inicial sempre que quiser sincronizar com 1 toque.'\n"
    )


def render_ludusavi_rclone_cmd(origin: str, username: str, password: str) -> str:
    base = normalize_origin(origin)
    return (
        "# 1. Criar o remote WebDAV no rclone (uma única vez)\n"
        f"rclone config create memcard-pc webdav "
        f"url={_shell_single_quote(base + '/pc/')} "
        f"vendor=other "
        f"user={_shell_single_quote(username)} "
        f"pass={_shell_single_quote(password)}\n\n"
        "# 2. Fazer backup com o Ludusavi e enviar ao MemCard (usa copy para nunca apagar backups no servidor)\n"
        "ludusavi backup --force\n"
        "# Se instalou o Ludusavi via Flatpak, use: flatpak run com.github.mtkennerly.ludusavi backup --force\n"
        "rclone copy ~/ludusavi-backup memcard-pc:\n"
    )


def render_ludusavi_systemd_service() -> str:
    return (
        "[Unit]\n"
        "Description=Backup de saves de PC (Ludusavi -> MemCard WebDAV)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "ExecStart=/usr/bin/env ludusavi backup --force\n"
        "# Flatpak: troque a linha acima por ExecStart=/usr/bin/env flatpak run com.github.mtkennerly.ludusavi backup --force\n"
        "ExecStart=/usr/bin/env rclone copy %h/ludusavi-backup memcard-pc:\n"
    )


def render_ludusavi_systemd_timer() -> str:
    return (
        "[Unit]\n"
        "Description=Sincronização automática de saves de PC (Ludusavi -> MemCard)\n\n"
        "[Timer]\n"
        "OnCalendar=hourly\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def _heredoc_delimiter(content: str, base: str = "EOF") -> str:
    delim = base
    suffix = 1
    lines = set(content.splitlines())
    while delim in lines:
        delim = f"{base}_{suffix}"
        suffix += 1
    return delim


def render_ludusavi_systemd_install_cmd(
    service_content: str | None = None,
    timer_content: str | None = None,
) -> str:
    svc = (
        service_content
        if service_content is not None
        else render_ludusavi_systemd_service()
    ).rstrip("\n")
    tmr = (
        timer_content
        if timer_content is not None
        else render_ludusavi_systemd_timer()
    ).rstrip("\n")
    svc_delim = _heredoc_delimiter(svc, "EOF")
    tmr_delim = _heredoc_delimiter(tmr, "EOF")
    return (
        "mkdir -p ~/.config/systemd/user\n\n"
        f"cat <<'{svc_delim}' > ~/.config/systemd/user/ludusavi-sync.service\n"
        f"{svc}\n"
        f"{svc_delim}\n\n"
        f"cat <<'{tmr_delim}' > ~/.config/systemd/user/ludusavi-sync.timer\n"
        f"{tmr}\n"
        f"{tmr_delim}\n\n"
        "systemctl --user daemon-reload\n"
        "systemctl --user enable --now ludusavi-sync.timer\n"
    )


def render_standalone_rclone_cmd(
    origin: str,
    username: str,
    password: str,
    emulator: str = DEFAULT_EMULATOR_FOLDER,
) -> str:
    base = normalize_origin(origin)
    emu = sanitize_folder_segment(emulator)
    return (
        "# 1. Criar o remote WebDAV (uma única vez)\n"
        f"rclone config create memcard-standalone webdav "
        f"url={_shell_single_quote(base + '/standalone/')} "
        f"vendor=other "
        f"user={_shell_single_quote(username)} "
        f"pass={_shell_single_quote(password)}\n\n"
        f"# 2a. Backup unidirecional (1 aparelho) — seguro contra exclusões acidentais ({emu})\n"
        f"rclone copy /caminho/dos/saves/{emu} memcard-standalone:{emu}\n\n"
        f"# 2b. Sync bidirecional (2+ aparelhos) — rode com --resync na 1ª vez, depois sem --resync\n"
        f"# rclone bisync /caminho/dos/saves/{emu} memcard-standalone:{emu} --resync\n"
        f"# rclone bisync /caminho/dos/saves/{emu} memcard-standalone:{emu}\n"
    )


def render_curl_test_cmd(
    origin: str,
    username: str,
    password: str,
    folder: str = "retroarch",
) -> str:
    base = normalize_origin(origin)
    creds = _shell_single_quote(f"{username}:{password}")
    target = _shell_single_quote(f"{base}/{folder}/memcard-teste.txt")
    return (
        f"curl -f -u {creds} -T /etc/hostname {target}\n"
        f"curl -f -u {creds} -X DELETE {target}\n"
    )
