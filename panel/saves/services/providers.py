from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import urlparse

from django.conf import settings

from saves.models import SaveVersion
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
        "python3 ~/memcard/scripts/switch-pc-sync.py --dry-run\n"
        "python3 ~/memcard/scripts/switch-pc-sync.py\n\n"
        "# 3. Opcional: usar como wrapper estilo Steam Cloud no atalho do jogo\n"
        "python3 ~/memcard/scripts/switch-pc-sync.py --game 'Super Mario Odyssey' --wrap -- /caminho/do/OdysseyRecomp\n"
    )


def render_switch_sync_json() -> str:
    payload = {
        "remote": "memcard-jksv:",
        "state_dir": "~/.local/state/memcard/switch-sync",
        "pc_prefix": "PC - ",
        "games": [
            {
                "name": "Super Mario Odyssey",
                "jksv_folder": "Super Mario Odyssey",
                "local_dir": "~/Games/SuperOdysseyRecomp/save",
                "process_names": ["OdysseyRecomp", "SuperOdyssey", "eden", "Ryujinx"],
                "required_files": ["Common.bin"],
                "slot_map": {},
                "enabled": True,
            }
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_switch_sync_systemd_service() -> str:
    return (
        "[Unit]\n"
        "Description=Sincronização bidirecional Switch (JKSV) <-> PC (MemCard)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "ExecStart=/usr/bin/env python3 %h/memcard/scripts/switch-pc-sync.py\n"
    )


def render_switch_sync_systemd_timer() -> str:
    return (
        "[Unit]\n"
        "Description=Timer de sincronização Switch (JKSV) <-> PC (MemCard)\n\n"
        "[Timer]\n"
        "OnCalendar=*:0/15\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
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
