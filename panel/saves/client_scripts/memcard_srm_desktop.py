#!/usr/bin/env python3
# MemCard SRM Desktop shortcut sync
"""Create Linux desktop launchers for Steam ROM Manager shortcuts."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlparse
from urllib.request import Request, urlopen

MANAGED_MARKER = "X-MemCard-SRM=true"
UNIT_MARKER = "# Managed by MemCard SRM desktop shortcut sync"
APP_ID_KEY = "X-MemCard-SRM-AppId"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
ICO_SIGNATURE = b"\x00\x00\x01\x00"
WEBP_RIFF_SIGNATURE = b"RIFF"
WEBP_SIGNATURE = b"WEBP"
ICON_EXTENSIONS = (".ico", ".png", ".jpg", ".webp")
SGDB_API_BASE = "https://www.steamgriddb.com/api/v2"
SGDB_API_KEY = "f80f92019254471cca9d62ff91c21eee"


def read_cstring(data: bytes, offset: int) -> tuple[str, int]:
    end = data.find(b"\0", offset)
    if end < 0:
        raise ValueError("String VDF binária sem terminador.")
    return data[offset:end].decode("utf-8", errors="replace"), end + 1


def parse_binary_vdf(data: bytes) -> dict:
    def parse_object(offset: int, depth: int) -> tuple[dict, int]:
        if depth > 32:
            raise ValueError("Profundidade excessiva em shortcuts.vdf.")
        values: dict = {}
        while offset < len(data):
            kind = data[offset]
            offset += 1
            if kind == 8:
                return values, offset
            key, offset = read_cstring(data, offset)
            if kind == 0:
                value, offset = parse_object(offset, depth + 1)
            elif kind == 1:
                value, offset = read_cstring(data, offset)
            elif kind in {2, 3, 4, 6}:
                if offset + 4 > len(data):
                    raise ValueError("Valor VDF binário truncado.")
                value = struct.unpack_from("<i", data, offset)[0]
                offset += 4
            elif kind == 5:
                end = offset
                while end + 1 < len(data) and data[end : end + 2] != b"\0\0":
                    end += 2
                if end + 1 >= len(data):
                    raise ValueError("String UTF-16 VDF binária sem terminador.")
                value = data[offset:end].decode("utf-16-le", errors="replace")
                offset = end + 2
            elif kind == 7:
                if offset + 8 > len(data):
                    raise ValueError("Valor VDF binário truncado.")
                value = struct.unpack_from("<Q", data, offset)[0]
                offset += 8
            else:
                raise ValueError(f"Tipo VDF binário desconhecido: {kind}.")
            values[key] = value
        raise ValueError("Objeto VDF binário sem terminador.")

    if not data or data[0] != 0:
        raise ValueError("Cabeçalho shortcuts.vdf inválido.")
    root_key, offset = read_cstring(data, 1)
    root, _ = parse_object(offset, 0)
    return {root_key: root}


def steam_roots(extra_roots: list[Path] | None = None) -> list[Path]:
    home = Path.home()
    candidates = [
        home / ".steam" / "steam",
        home / ".steam" / "root",
        Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "Steam",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        *(extra_roots or []),
    ]
    roots: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        resolved = candidate.resolve()
        if resolved not in seen:
            roots.append(resolved)
            seen.add(resolved)
    return roots


def parse_shortcuts(path: Path) -> list[dict]:
    payload = parse_binary_vdf(path.read_bytes())
    shortcuts = payload.get("shortcuts", {})
    if not isinstance(shortcuts, dict):
        raise ValueError("Estrutura shortcuts.vdf inesperada.")
    entries: list[dict] = []
    for item in shortcuts.values():
        if not isinstance(item, dict):
            continue
        name = str(item.get("appname") or "").strip()
        raw_app_id = item.get("appid")
        try:
            app_id = int(raw_app_id) & 0xFFFFFFFF
        except (TypeError, ValueError):
            continue
        if not name or not app_id:
            continue
        entries.append(
            {
                "app_id": str(app_id),
                "raw_app_id": str(int(raw_app_id)),
                "name": name,
                "icon": str(item.get("icon") or "").strip(),
            }
        )
    return entries


def discover_shortcuts(roots: list[Path]) -> tuple[list[dict], list[Path]]:
    files = sorted(
        {
            path
            for root in roots
            for path in (root / "userdata").glob("*/config/shortcuts.vdf")
            if path.is_file()
        }
    )
    if not files:
        return [], []

    by_id: dict[str, dict] = {}
    for path in files:
        try:
            entries = parse_shortcuts(path)
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Falha ao ler {path}: {exc}") from exc
        icon_dirs = [
            path.parent / "grid",
            path.parents[3] / "appcache" / "librarycache",
        ]
        for entry in entries:
            current = by_id.get(entry["app_id"])
            if current is None:
                by_id[entry["app_id"]] = {
                    **entry,
                    "icon_dirs": icon_dirs.copy(),
                }
                continue
            for icon_dir in icon_dirs:
                if icon_dir not in current["icon_dirs"]:
                    current["icon_dirs"].append(icon_dir)
            if not current.get("icon") and entry.get("icon"):
                current["icon"] = entry["icon"]
    return list(by_id.values()), files


def find_icon(entry: dict) -> Path | None:
    raw_icon = entry.get("icon", "")
    if raw_icon:
        if raw_icon.startswith("file://"):
            raw_icon = unquote(urlparse(raw_icon).path)
        candidate = Path(raw_icon).expanduser()
        if candidate.is_file() and is_image(candidate):
            return candidate

    app_ids = [entry["app_id"]]
    raw_app_id = entry.get("raw_app_id")
    if raw_app_id and raw_app_id not in app_ids:
        app_ids.append(raw_app_id)
    icon_dirs = entry.get("icon_dirs", [entry.get("grid_dir")])
    image_extensions = (".ico", ".png", ".jpg", ".jpeg", ".webp")
    icon_suffixes = ("_icon",)
    for suffix in icon_suffixes:
        for app_id in app_ids:
            for icon_dir in icon_dirs:
                if icon_dir is None:
                    continue
                for extension in image_extensions:
                    candidate = Path(icon_dir) / f"{app_id}{suffix}{extension}"
                    if candidate.is_file() and is_image(candidate):
                        return candidate

    return None


def is_image(path: Path) -> bool:
    try:
        with path.open("rb") as source:
            header = source.read(12)
    except OSError:
        return False
    return (
        header.startswith(PNG_SIGNATURE)
        or header.startswith(JPEG_SIGNATURE)
        or (
            header.startswith(ICO_SIGNATURE)
            and len(header) >= 6
            and int.from_bytes(header[4:6], "little") > 0
        )
        or (header.startswith(WEBP_RIFF_SIGNATURE) and header[8:12] == WEBP_SIGNATURE)
    )


def desktop_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    )


def steam_rungameid_64(app_id: str | int) -> int:
    unsigned_32bit = int(app_id) & 0xFFFFFFFF
    return (unsigned_32bit << 32) | 0x02000000


def launcher_contents(entry: dict, icon_path: Path | None) -> str:
    launch_id = steam_rungameid_64(entry["app_id"])
    lines = [
        "[Desktop Entry]",
        "Version=1.0",
        "Type=Application",
        f"Name={desktop_escape(entry['name'])}",
        f"Exec=xdg-open steam://rungameid/{launch_id}",
        "TryExec=xdg-open",
        "Terminal=false",
        "Categories=Game;",
        "StartupNotify=true",
        MANAGED_MARKER,
        f"{APP_ID_KEY}={entry['app_id']}",
    ]
    if icon_path:
        lines.insert(5, f"Icon={desktop_escape(str(icon_path))}")
    return "\n".join(lines) + "\n"


def write_atomic(path: Path, content: str, mode: int = 0o755) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".memcard-srm-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as target:
            target.write(content)
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise


def write_icon(source: Path, icon_dir: Path, app_id: str) -> Path:
    return write_icon_bytes(source.read_bytes(), icon_dir, app_id)


def write_icon_bytes(content: bytes, icon_dir: Path, app_id: str) -> Path:
    icon_dir.mkdir(parents=True, exist_ok=True)
    if content.startswith(PNG_SIGNATURE):
        suffix = ".png"
    elif content.startswith(JPEG_SIGNATURE):
        suffix = ".jpg"
    elif (
        content.startswith(ICO_SIGNATURE)
        and len(content) >= 6
        and int.from_bytes(content[4:6], "little") > 0
    ):
        suffix = ".ico"
    elif content.startswith(WEBP_RIFF_SIGNATURE) and content[8:12] == WEBP_SIGNATURE:
        suffix = ".webp"
    else:
        signature = content[:16].hex(" ") or "vazio"
        raise ValueError(
            f"O SteamGridDB retornou uma imagem em formato não suportado "
            f"para {app_id} (assinatura: {signature})."
        )
    destination = icon_dir / f"memcard-srm-icon-{app_id}{suffix}"
    if destination.is_file() and destination.read_bytes() == content:
        return destination
    fd, temp_name = tempfile.mkstemp(prefix=".memcard-srm-icon-", dir=icon_dir)
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(content)
        os.replace(temp_name, destination)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise
    for extension in ICON_EXTENSIONS:
        previous = icon_dir / f"memcard-srm-icon-{app_id}{extension}"
        if previous != destination:
            previous.unlink(missing_ok=True)
    return destination


def sgdb_request(url: str) -> bytes:
    parsed_url = urlparse(url)
    if parsed_url.scheme != "https" or not (
        parsed_url.hostname == "steamgriddb.com"
        or (parsed_url.hostname or "").endswith(".steamgriddb.com")
    ):
        raise ValueError("URL do SteamGridDB não confiável.")
    headers = {"User-Agent": "MemCard-SRM-Desktop/1.0"}
    if parsed_url.hostname == "www.steamgriddb.com":
        headers["Authorization"] = f"Bearer {os.environ.get('STEAMGRIDDB_API_KEY', SGDB_API_KEY)}"
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=15) as response:
            final_url = urlparse(response.geturl())
            if final_url.scheme != "https" or not (
                final_url.hostname == "steamgriddb.com"
                or (final_url.hostname or "").endswith(".steamgriddb.com")
            ):
                raise ValueError("O SteamGridDB redirecionou para um domínio não confiável.")
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > 15 * 1024 * 1024:
                raise ValueError("A resposta do SteamGridDB excede o limite de tamanho.")
            content = response.read(15 * 1024 * 1024 + 1)
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"Falha ao consultar o SteamGridDB: {exc}") from exc
    if len(content) > 15 * 1024 * 1024:
        raise ValueError("A resposta do SteamGridDB excede o limite de tamanho.")
    return content


def download_sgdb_icon(game_name: str) -> bytes:
    search_url = f"{SGDB_API_BASE}/search/autocomplete/{quote(game_name, safe='')}"
    search_data = json.loads(sgdb_request(search_url))
    games = search_data.get("data") if isinstance(search_data, dict) else None
    if not isinstance(games, list) or not games:
        raise RuntimeError(f"Nenhum jogo correspondente a {game_name!r} no SteamGridDB.")

    exact_match = next(
        (
            game
            for game in games
            if isinstance(game, dict)
            and str(game.get("name", "")).casefold() == game_name.casefold()
        ),
        None,
    )
    selected_game = exact_match or games[0]
    try:
        sgdb_id = int(selected_game["id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Resposta de busca inválida do SteamGridDB.") from exc

    icons_url = f"{SGDB_API_BASE}/icons/game/{sgdb_id}"
    icons_data = json.loads(sgdb_request(icons_url))
    icons = icons_data.get("data") if isinstance(icons_data, dict) else None
    if not isinstance(icons, list) or not icons:
        raise RuntimeError(f"Nenhum ícone disponível no SteamGridDB para {game_name!r}.")

    image_url = icons[0].get("url") if isinstance(icons[0], dict) else None
    parsed_url = urlparse(image_url or "")
    if parsed_url.scheme != "https" or parsed_url.hostname != "cdn2.steamgriddb.com":
        raise ValueError("O SteamGridDB retornou uma URL de ícone inválida.")
    content = sgdb_request(image_url)
    if not is_image_bytes(content):
        signature = content[:16].hex(" ") or "vazio"
        raise ValueError(
            f"O SteamGridDB retornou conteúdo que não é PNG, JPEG ou WebP "
            f"para {game_name!r} (assinatura: {signature})."
        )
    return content


def is_image_bytes(content: bytes) -> bool:
    return (
        content.startswith(PNG_SIGNATURE)
        or content.startswith(JPEG_SIGNATURE)
        or (
            content.startswith(ICO_SIGNATURE)
            and len(content) >= 6
            and int.from_bytes(content[4:6], "little") > 0
        )
        or (content.startswith(WEBP_RIFF_SIGNATURE) and content[8:12] == WEBP_SIGNATURE)
    )


def cached_icon(icon_dir: Path, app_id: str) -> Path | None:
    for extension in ICON_EXTENSIONS:
        candidate = icon_dir / f"memcard-srm-icon-{app_id}{extension}"
        if candidate.is_file() and is_image(candidate):
            return candidate
    return None


def desktop_dir() -> Path:
    xdg_user_dir = shutil.which("xdg-user-dir")
    if xdg_user_dir:
        result = subprocess.run(
            [xdg_user_dir, "DESKTOP"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip()).expanduser()
    return Path.home() / "Desktop"


def sync_shortcuts(roots: list[Path]) -> int:
    entries, files = discover_shortcuts(roots)
    if not files:
        print("Nenhum shortcuts.vdf foi encontrado; nenhum arquivo foi alterado.")
        return 0

    applications = (
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "applications"
    )
    desktop = desktop_dir()
    icon_dir = (
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        / "icons"
        / "memcard-srm"
    )

    created = 0
    icons_available = False
    for entry in entries:
        app_id = entry["app_id"]
        icon_source = find_icon(entry)
        icon_path = write_icon(icon_source, icon_dir, app_id) if icon_source else None
        if not icon_path:
            icon_path = cached_icon(icon_dir, app_id)
        if not icon_path:
            try:
                icon_path = write_icon_bytes(
                    download_sgdb_icon(entry["name"]),
                    icon_dir,
                    app_id,
                )
            except (OSError, RuntimeError, ValueError) as exc:
                print(
                    f"Aviso: não foi possível obter o ícone SteamGridDB de {entry['name']}: {exc}",
                    file=sys.stderr,
                )
        if not icon_path and icon_source:
            icon_path = write_icon(icon_source, icon_dir, app_id)
        icons_available = icons_available or icon_path is not None
        contents = launcher_contents(entry, icon_path)
        filename = f"memcard-srm-{app_id}.desktop"
        for target_dir in dict.fromkeys((applications, desktop)):
            path = target_dir / filename
            if path.exists():
                try:
                    old_contents = path.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    print(f"Aviso: não consegui ler {path}: {exc}", file=sys.stderr)
                    continue
                if MANAGED_MARKER not in old_contents:
                    print(
                        f"Aviso: preservando arquivo que não pertence ao MemCard: {path}",
                        file=sys.stderr,
                    )
                    continue
                if old_contents == contents:
                    continue
            write_atomic(path, contents)
            created += 1
            if target_dir == desktop:
                gio = shutil.which("gio")
                if gio:
                    trusted = subprocess.run(
                        [gio, "set", str(path), "metadata::trusted", "true"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                        check=False,
                    )
                    if trusted.returncode != 0:
                        print(
                            "Aviso: permita o lançamento de "
                            f"{path.name} no gerenciador de arquivos.",
                            file=sys.stderr,
                        )
    print(
        f"{len(entries)} atalho(s) Steam encontrado(s); "
        f"{created} arquivo(s) .desktop criado(s)/atualizado(s)."
    )
    if entries and not icons_available:
        print("Aviso: nenhum ícone local ou do SteamGridDB foi encontrado para os atalhos.")
    return 0


def install_service() -> int:
    source = Path(__file__).resolve()
    if not source.is_file():
        raise RuntimeError(f"Script não encontrado: {source}")
    bin_dir = Path.home() / ".local" / "bin"
    target_script = bin_dir / "memcard-srm-desktop.py"
    service_dir = Path.home() / ".config" / "systemd" / "user"
    service_path = service_dir / "memcard-srm-desktop-sync.service"
    timer_path = service_dir / "memcard-srm-desktop-sync.timer"
    service_content = (
        f"{UNIT_MARKER}\n"
        "[Unit]\n"
        "Description=MemCard: atualizar atalhos desktop do Steam ROM Manager\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart=%h/.local/bin/{target_script.name} --sync\n"
    )
    timer_content = (
        f"{UNIT_MARKER}\n"
        "[Unit]\n"
        "Description=Monitorar atalhos do Steam ROM Manager\n\n"
        "[Timer]\n"
        "OnBootSec=30s\n"
        "OnUnitActiveSec=60s\n"
        "AccuracySec=15s\n"
        "Persistent=true\n"
        "Unit=memcard-srm-desktop-sync.service\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )

    for path in (service_path, timer_path):
        if path.exists() and UNIT_MARKER not in path.read_text(encoding="utf-8", errors="replace"):
            raise RuntimeError(f"Preservando unidade existente que não pertence ao MemCard: {path}")
    if target_script.exists() and (
        b"MemCard SRM Desktop shortcut sync" not in target_script.read_bytes()[:256]
    ):
        raise RuntimeError(
            f"Preservando script existente que não pertence ao MemCard: {target_script}"
        )

    bin_dir.mkdir(parents=True, exist_ok=True)
    service_dir.mkdir(parents=True, exist_ok=True)
    script_bytes = source.read_bytes()
    temp_script = target_script.with_name(f".{target_script.name}.tmp")
    temp_script.write_bytes(script_bytes)
    os.chmod(temp_script, 0o755)
    os.replace(temp_script, target_script)
    write_atomic(service_path, service_content, mode=0o644)
    write_atomic(timer_path, timer_content, mode=0o644)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=15)
    subprocess.run(
        ["systemctl", "--user", "enable", "--now", timer_path.name],
        check=True,
        timeout=20,
    )
    print("Atualização automática habilitada (systemd --user, intervalo de 60 segundos).")
    return sync_shortcuts(steam_roots())


def uninstall_service() -> int:
    service_dir = Path.home() / ".config" / "systemd" / "user"
    service_path = service_dir / "memcard-srm-desktop-sync.service"
    timer_path = service_dir / "memcard-srm-desktop-sync.timer"
    target_script = Path.home() / ".local" / "bin" / "memcard-srm-desktop.py"
    for path in (service_path, timer_path):
        if path.exists() and UNIT_MARKER not in path.read_text(encoding="utf-8", errors="replace"):
            raise RuntimeError(f"Preservando unidade existente que não pertence ao MemCard: {path}")
    if timer_path.exists():
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", timer_path.name],
            check=True,
            timeout=20,
        )
    for path in (service_path, timer_path):
        path.unlink(missing_ok=True)
    if target_script.exists():
        marker = b"MemCard SRM Desktop shortcut sync"
        if marker not in target_script.read_bytes()[:256]:
            raise RuntimeError(
                f"Preservando script existente que não pertence ao MemCard: {target_script}"
            )
        target_script.unlink()
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True, timeout=15)
    print("Atualização automática desativada. Os .desktop criados foram mantidos.")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Cria atalhos .desktop que iniciam os mesmos IDs de jogo da Steam "
            "e reutilizam os ícones já baixados pelo SRM."
        )
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--install-service",
        action="store_true",
        help="OPCIONAL: instala explicitamente um timer systemd de sincronização.",
    )
    action.add_argument(
        "--uninstall-service",
        action="store_true",
        help="Desativa a atualização automática.",
    )
    action.add_argument(
        "--sync",
        action="store_true",
        help="Cria/atualiza os .desktop uma vez (padrão).",
    )
    parser.add_argument(
        "--steam-dir",
        action="append",
        type=Path,
        default=[],
        help="Adiciona uma pasta Steam para procurar shortcuts.vdf.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.install_service:
            return install_service()
        if args.uninstall_service:
            return uninstall_service()
        return sync_shortcuts(steam_roots(args.steam_dir))
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
