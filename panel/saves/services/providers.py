from __future__ import annotations

from datetime import datetime, timezone
import json
import os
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
        ).values_list("relative_path", flat=True)[:25]:
            parts = [p for p in str(rel).split("/") if p]
            if len(parts) >= 2 and not parts[1].startswith("."):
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


def _parse_agent_version(script_src: str) -> str:
    match = re.search(r'^AGENT_VERSION\s*=\s*["\']([^"\']+)["\']', script_src, re.M)
    return match.group(1).strip() if match else "0.0.0"


def get_switch_pc_sync_agent_info() -> dict[str, str | int]:
    """Retorna versão, SHA-256 e tamanho em bytes do agente `switch-pc-sync.py` atual."""
    import hashlib

    script_src = load_switch_pc_sync_script()
    raw_bytes = script_src.encode("utf-8")
    return {
        "version": _parse_agent_version(script_src),
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "size": len(raw_bytes),
    }


CLIENT_ONLINE_THRESHOLD_SECONDS = 900  # 15 minutos


def _format_age_label(age_seconds: float | None) -> str:
    if age_seconds is None:
        return "desconhecido"
    secs = max(0, int(age_seconds))
    if secs < 60:
        return "agora há pouco"
    mins = secs // 60
    if mins < 60:
        return f"há {mins} min"
    hours = mins // 60
    if hours < 48:
        return f"há {hours} h"
    days = hours // 24
    return f"há {days} d"


def _annotate_client_telemetry(client: dict, current_version: str) -> dict:
    item = dict(client)
    agent_ver = str(item.get("agent_version") or "").strip()
    item["agent_version"] = agent_ver or "desconhecida"
    item["latest_agent_version"] = current_version
    item["agent_outdated"] = bool(current_version) and (agent_ver != current_version)
    item.setdefault("device_id", str(item.get("hostname") or "pc"))
    item.setdefault("hostname", item["device_id"])
    item.setdefault("os", "linux")
    item.setdefault("wrapped_games", [])
    item.setdefault("games", {})

    age_seconds: float | None = None
    raw_updated = str(item.get("updated_at") or "").strip()
    if raw_updated:
        try:
            iso = raw_updated[:-1] + "+00:00" if raw_updated.endswith("Z") else raw_updated
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_seconds = (datetime.now(timezone.utc) - dt).total_seconds()
        except ValueError:
            age_seconds = None
    item["age_seconds"] = age_seconds
    item["is_online"] = age_seconds is not None and age_seconds <= CLIENT_ONLINE_THRESHOLD_SECONDS
    item["last_seen_label"] = _format_age_label(age_seconds)
    return item


def build_steam_cloud_game_map(clients: list[dict]) -> dict[str, dict]:
    """Mapeia `jksv_folder.lower()` -> resumo de agentes conectados / Steam Cloud ativo por jogo."""
    mapping: dict[str, dict] = {}
    for client in clients:
        gmap = client.get("games")
        if not isinstance(gmap, dict):
            continue
        for key, entry in gmap.items():
            if not isinstance(entry, dict):
                continue
            folder_key = str(entry.get("jksv_folder") or key).strip().lower()
            if not folder_key:
                continue
            bucket = mapping.setdefault(
                folder_key,
                {
                    "has_wrapped": False,
                    "has_online": False,
                    "clients": [],
                },
            )
            wrapped = bool(entry.get("wrapped"))
            is_online = bool(client.get("is_online"))
            if wrapped:
                bucket["has_wrapped"] = True
            if is_online:
                bucket["has_online"] = True
            bucket["clients"].append(
                {
                    "device_id": client.get("device_id", ""),
                    "hostname": client.get("hostname", ""),
                    "os": client.get("os", "linux"),
                    "agent_version": client.get("agent_version", ""),
                    "agent_outdated": bool(client.get("agent_outdated")),
                    "is_online": is_online,
                    "last_seen_label": client.get("last_seen_label", ""),
                    "wrapped": wrapped,
                    "desktop_entry": entry.get("desktop_entry", ""),
                    "local_dir": entry.get("local_dir", ""),
                    "profile": entry.get("profile", ""),
                    "action": entry.get("action", ""),
                    "synced_at": entry.get("synced_at", ""),
                }
            )
    return mapping


def publish_switch_conflict_resolution(
    *,
    game_slug: str,
    jksv_folder: str,
    chosen_side: str,
    chosen_zip: str,
    conflict_id: int,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> tuple[bool, str]:
    """Publica diretiva `.memcard-conflicts/<slug>.resolved.json` para o agente aplicar a resolução do painel."""
    slug = (game_slug or "").strip()
    if not slug:
        return False, "invalid_slug"
    payload = {
        "conflict_id": conflict_id,
        "jksv_folder": jksv_folder,
        "chosen_side": chosen_side,  # "switch" | "pc"
        "chosen_zip": chosen_zip,
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fname = f"{slug}.resolved.json"

    jksv_dir = Path(settings.SAVES_ROOT) / "jksv"
    if jksv_dir.is_dir():
        cdir = jksv_dir / REMOTE_CONFLICTS_DIR
        try:
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / fname).write_text(serialized, encoding="utf-8")
            # Remove o marcador pendente para não reabrir o mesmo conflito
            pending = cdir / f"{slug}.json"
            if pending.is_file():
                pending.unlink(missing_ok=True)
            return True, "filesystem"
        except OSError:
            pass

    webdav_user = (username or getattr(settings, "WEBDAV_USER", "") or "").strip()
    webdav_pass = password or getattr(settings, "WEBDAV_PASS", "") or ""
    base_url = (
        normalize_origin(origin)
        if origin
        else normalize_origin(os.environ.get("WEBDAV_INTERNAL_URL", "http://webdav:8080"))
    )
    if base_url and webdav_user and webdav_pass:
        try:
            import requests

            dir_url = f"{base_url}/jksv/{REMOTE_CONFLICTS_DIR}/"
            requests.request("MKCOL", dir_url, auth=(webdav_user, webdav_pass), timeout=4)
            resp = requests.put(
                f"{dir_url}{fname}",
                data=serialized.encode("utf-8"),
                auth=(webdav_user, webdav_pass),
                headers={"Content-Type": "application/json; charset=utf-8"},
                timeout=5,
            )
            if resp.status_code in {200, 201, 204}:
                requests.delete(
                    f"{dir_url}{slug}.json",
                    auth=(webdav_user, webdav_pass),
                    timeout=4,
                )
                return True, "webdav"
        except Exception:
            pass
    return False, "panel_only"


def trigger_remote_switch_scan(
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> tuple[bool, str, str]:
    """Registra `remote_scan_requested_at` em `.memcard-switch-sync.json` para os agentes rodarem `--scan`."""
    payload = load_saved_switch_sync_payload()
    now_iso = datetime.now(timezone.utc).isoformat()
    payload["remote_scan_requested_at"] = now_iso
    payload["updated_at"] = now_iso
    _, published, method = save_switch_sync_payload(
        json.dumps(payload, indent=2, ensure_ascii=False),
        origin=origin,
        username=username,
        password=password,
        return_meta=True,
    )
    return published, method, now_iso


def read_all_client_statuses(
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> list[dict]:
    """Lê telemetria multi-cliente em `/jksv/.memcard-clients/*.json` (com fallback legado)."""
    try:
        current_version = str(get_switch_pc_sync_agent_info().get("version") or "")
    except Exception:
        current_version = ""

    clients_by_id: dict[str, dict] = {}
    clients_dir = Path(settings.SAVES_ROOT) / "jksv" / REMOTE_CLIENTS_DIR
    if clients_dir.is_dir():
        for entry in sorted(clients_dir.glob("*.json")):
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            cid = str(data.get("device_id") or entry.stem).strip() or entry.stem
            data["device_id"] = cid
            data.setdefault("agent_type", "switch-jksv")
            clients_by_id[cid] = _annotate_client_telemetry(data, current_version)

    # Lê também telemetria multi-cliente do agente PC (Ludusavi) em /pc/.memcard-clients/*.json
    pc_clients_dir = Path(settings.SAVES_ROOT) / "pc" / REMOTE_CLIENTS_DIR
    if pc_clients_dir.is_dir():
        try:
            pc_ver = str(get_pc_save_sync_agent_info().get("version") or "")
        except Exception:
            pc_ver = ""
        for entry in sorted(pc_clients_dir.glob("*.json")):
            try:
                data = json.loads(entry.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            cid = str(data.get("device_id") or entry.stem).strip() or entry.stem
            data["device_id"] = cid
            data.setdefault("agent_type", "pc-ludusavi")
            annotated = _annotate_client_telemetry(data, pc_ver)
            # Evita sobrescrever se mesma máquina roda ambos agentes (chave composta quando já existe)
            key = f"{cid}::pc" if cid in clients_by_id else cid
            clients_by_id[key] = annotated

    # Fallback legado se nenhum cliente multi-máquina existir ainda
    if not clients_by_id:
        legacy_path = Path(settings.SAVES_ROOT) / "jksv" / REMOTE_PC_STATUS_NAME
        legacy_data = None
        if legacy_path.is_file():
            try:
                parsed = json.loads(legacy_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    legacy_data = parsed
            except Exception:
                pass
        if legacy_data is None:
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
                        parsed = resp.json()
                        if isinstance(parsed, dict):
                            legacy_data = parsed
                except Exception:
                    pass
        if isinstance(legacy_data, dict):
            cid = str(legacy_data.get("device_id") or legacy_data.get("hostname") or "pc")
            legacy_data["device_id"] = cid
            clients_by_id[cid] = _annotate_client_telemetry(legacy_data, current_version)

    return sorted(
        clients_by_id.values(),
        key=lambda c: str(c.get("updated_at") or ""),
        reverse=True,
    )


def read_pc_sync_status(
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> dict | None:
    """Agrega telemetria de todos os clientes (`.memcard-clients/*.json` e `.memcard-pc-status.json`)."""
    clients = read_all_client_statuses(
        origin=origin, username=username, password=password
    )
    if not clients:
        return None

    merged_games: dict[str, dict] = {}
    newest_updated = ""
    newest_cfg_updated = ""
    for client in clients:
        c_upd = str(client.get("updated_at") or "")
        c_cfg = str(client.get("config_updated_at") or "")
        if c_upd > newest_updated:
            newest_updated = c_upd
        if c_cfg > newest_cfg_updated:
            newest_cfg_updated = c_cfg
        gmap = client.get("games")
        if not isinstance(gmap, dict):
            continue
        for key, entry in gmap.items():
            if not isinstance(entry, dict):
                continue
            prev = merged_games.get(key)
            if prev is None or str(entry.get("synced_at") or "") >= str(
                prev.get("synced_at") or ""
            ):
                enriched = dict(entry)
                enriched.setdefault("device_id", client.get("device_id", ""))
                enriched.setdefault("hostname", client.get("hostname", ""))
                enriched.setdefault("os", client.get("os", ""))
                merged_games[key] = enriched

    return {
        "updated_at": newest_updated,
        "config_updated_at": newest_cfg_updated,
        "games": merged_games,
        "clients": clients,
        "outdated_clients": [c for c in clients if c.get("agent_outdated")],
    }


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
REMOTE_CLIENTS_DIR = ".memcard-clients"
REMOTE_CONFLICTS_DIR = ".memcard-conflicts"
REMOTE_AGENT_DIR = ".memcard-agent"
REMOTE_AGENT_SCRIPT_NAME = "switch-pc-sync.py"
REMOTE_AGENT_VERSION_NAME = "version.json"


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
        "recomp_exclude_dirs": [],
        "initial_conflict_policy": "newest",
        "remote_config_sync": True,
        "auto_wrap_desktop": True,
        "wrap_emulators": False,
        "notify_on_sync": True,
        "auto_update": True,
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
                if not isinstance(base.get("recomp_exclude_dirs"), list):
                    base["recomp_exclude_dirs"] = []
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


def publish_switch_sync_agent_to_jksv(
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
    retries: int = 3,
    retry_delay: float = 1.5,
) -> tuple[bool, str, dict]:
    """Publica o agente `switch-pc-sync.py` e `version.json` em `/jksv/.memcard-agent/` para auto-update dos clientes.

    Tenta gravar direto no disco (`SAVES_ROOT/jksv/.memcard-agent/`) e, se `/saves` estiver
    montado em somente leitura (`ro`), envia via WebDAV (`MKCOL` + `PUT`) usando o serviço
    interno do Docker (`WEBDAV_INTERNAL_URL`, padrão `http://webdav:8080`) ou `origin`.
    """
    import time as _time

    script_src = load_switch_pc_sync_script()
    info = get_switch_pc_sync_agent_info()
    meta_payload = {
        "version": info["version"],
        "sha256": info["sha256"],
        "size": info["size"],
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    meta_json = json.dumps(meta_payload, indent=2, ensure_ascii=False) + "\n"

    # 1. Tentativa direta em disco (quando SAVES_ROOT/jksv tem permissão de escrita)
    jksv_dir = Path(settings.SAVES_ROOT) / "jksv"
    if jksv_dir.is_dir():
        agent_dir = jksv_dir / REMOTE_AGENT_DIR
        try:
            agent_dir.mkdir(parents=True, exist_ok=True)
            (agent_dir / REMOTE_AGENT_SCRIPT_NAME).write_text(script_src, encoding="utf-8")
            (agent_dir / REMOTE_AGENT_VERSION_NAME).write_text(meta_json, encoding="utf-8")
            return True, "filesystem", meta_payload
        except OSError:
            pass

    # 2. Fallback WebDAV (container panel com /saves:ro falando com http://webdav:8080)
    webdav_user = (username or getattr(settings, "WEBDAV_USER", "") or "").strip()
    webdav_pass = password or getattr(settings, "WEBDAV_PASS", "") or ""
    candidate_origins: list[str] = []
    if origin:
        candidate_origins.append(normalize_origin(origin))
    env_internal = os.environ.get("WEBDAV_INTERNAL_URL", "").strip()
    if env_internal:
        candidate_origins.append(normalize_origin(env_internal))
    bind_ip = (getattr(settings, "WEBDAV_BIND_IP", "") or "").strip()
    port = (getattr(settings, "WEBDAV_PORT", "8080") or "8080").strip()
    if bind_ip and bind_ip not in {"0.0.0.0", "::"}:
        candidate_origins.append(f"http://{bind_ip}:{port}")
    candidate_origins.append("http://webdav:8080")
    # Deduplica mantendo ordem
    seen_origins: list[str] = []
    for o in candidate_origins:
        if o and o not in seen_origins:
            seen_origins.append(o)

    if webdav_user and webdav_pass and seen_origins:
        import requests

        for attempt in range(max(1, retries)):
            for base_url in seen_origins:
                dir_url = f"{base_url}/jksv/{REMOTE_AGENT_DIR}/"
                script_url = f"{dir_url}{REMOTE_AGENT_SCRIPT_NAME}"
                ver_url = f"{dir_url}{REMOTE_AGENT_VERSION_NAME}"
                try:
                    # Garante pasta /jksv/.memcard-agent/
                    requests.request(
                        "MKCOL",
                        dir_url,
                        auth=(webdav_user, webdav_pass),
                        timeout=4,
                    )
                    r1 = requests.put(
                        script_url,
                        data=script_src.encode("utf-8"),
                        auth=(webdav_user, webdav_pass),
                        headers={"Content-Type": "text/x-python; charset=utf-8"},
                        timeout=8,
                    )
                    if r1.status_code not in {200, 201, 204}:
                        continue
                    r2 = requests.put(
                        ver_url,
                        data=meta_json.encode("utf-8"),
                        auth=(webdav_user, webdav_pass),
                        headers={"Content-Type": "application/json; charset=utf-8"},
                        timeout=5,
                    )
                    if r2.status_code in {200, 201, 204}:
                        return True, f"webdav ({base_url})", meta_payload
                except Exception:
                    continue
            if attempt + 1 < retries:
                _time.sleep(retry_delay)

    return False, "skipped", meta_payload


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
        "Description=Monitor instantâneo de trocas de perfil e saves locais Switch <-> PC (MemCard)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=%h/.local/bin/memcard-switch-sync --watch --watch-interval 5\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def render_switch_sync_launch_options(game_name: str = "Super Mario Odyssey") -> str:
    """Gera opções de inicialização prontas para Steam / Steam Deck (%command%), Lutris e Heroic."""
    safe_name = (game_name or "Super Mario Odyssey").strip() or "Super Mario Odyssey"
    escaped = safe_name.replace("\\", "\\\\").replace('"', '\\"')
    return (
        f"# Steam / Steam Deck (Big Picture -> Propriedades -> Opções de inicialização)\n"
        f"~/.local/bin/memcard-switch-sync --game \"{escaped}\" --wrap -- %command%\n\n"
        f"# Steam Deck com AppImage (ex.: recomps/emuladores em AppImage)\n"
        f"APPIMAGE_EXTRACT_AND_RUN=1 ~/.local/bin/memcard-switch-sync --game \"{escaped}\" --wrap -- %command%\n\n"
        f"# Emulador inteiro na Steam (Eden / Ryujinx / RetroArch)\n"
        f"~/.local/bin/memcard-switch-sync --emulator \"Eden\" --wrap -- %command%\n\n"
        f"# Lutris (Configurar -> Opções de sistema -> Prefixo de comando / Command prefix)\n"
        f"~/.local/bin/memcard-switch-sync --game \"{escaped}\" --wrap --\n\n"
        f"# Heroic Games Launcher (Configurações -> Avançado -> Wrapper)\n"
        f"# Wrapper: ~/.local/bin/memcard-switch-sync\n"
        f"# Argumentos: --game \"{escaped}\" --wrap --\n"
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


def _inject_agent_url_into_json(raw_json: str, agent_url: str) -> str:
    url = (agent_url or "").strip()
    if not url:
        return raw_json
    try:
        parsed = json.loads(raw_json)
        if isinstance(parsed, dict) and not parsed.get("agent_url"):
            parsed["agent_url"] = url
            return json.dumps(parsed, indent=2, ensure_ascii=False)
    except Exception:
        pass
    return raw_json


def render_switch_sync_all_in_one_installer(
    origin: str,
    username: str,
    password: str,
    *,
    config_json: str | None = None,
    service_content: str | None = None,
    timer_content: str | None = None,
    agent_url: str = "",
) -> str:
    """Gera um único script .sh auto-contido que instala e ativa todo o sync Switch <-> PC sem precisar clonar o repositório."""
    base = normalize_origin(origin)
    script_src = load_switch_pc_sync_script().rstrip("\n")
    cfg_src = (
        config_json.strip()
        if config_json and config_json.strip()
        else render_switch_sync_json().strip()
    )
    cfg_src = _inject_agent_url_into_json(cfg_src, agent_url)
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


ANDROID_DEFAULT_RECOMP_SCAN_ROOTS: tuple[str, ...] = (
    "/storage/emulated/0/Games",
    "/storage/emulated/0/Documents",
    "/storage/emulated/0/Download",
)

ANDROID_RECOMP_EXCLUDE_DIRS: tuple[str, ...] = (
    "Android",
    "DCIM",
    "Pictures",
    "Movies",
    "Music",
    "Podcasts",
    "Alarms",
    "Notifications",
    "Ringtones",
    "Audiobooks",
    "Recordings",
)

ANDROID_EMULATOR_PRESETS: tuple[dict[str, str], ...] = (
    {
        "id": "eden",
        "name": "Eden Android",
        "root_dir": "/storage/emulated/0/Eden/nand/user/save/0000000000000000",
    },
    {
        "id": "sudachi",
        "name": "Sudachi Android",
        "root_dir": "/storage/emulated/0/Sudachi/nand/user/save/0000000000000000",
    },
    {
        "id": "citron",
        "name": "Citron Android",
        "root_dir": "/storage/emulated/0/Citron/nand/user/save/0000000000000000",
    },
    {
        "id": "yuzu",
        "name": "Yuzu Android",
        "root_dir": "/storage/emulated/0/Yuzu/nand/user/save/0000000000000000",
    },
)


def _normalize_android_recomp_roots(
    recomp_scan_roots: list[str] | tuple[str, ...] | None,
) -> list[str]:
    if recomp_scan_roots is None:
        return list(ANDROID_DEFAULT_RECOMP_SCAN_ROOTS)
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in recomp_scan_roots:
        item = str(raw or "").strip()
        if not item or item in seen:
            continue
        seen.add(item)
        cleaned.append(item)
    return cleaned or list(ANDROID_DEFAULT_RECOMP_SCAN_ROOTS)


def _normalize_android_emulator_roots(
    *,
    emu_name: str,
    emu_root_dir: str,
    emulator_roots: list[dict] | None,
    create_missing: bool,
    allow_empty: bool = False,
) -> list[dict]:
    normalized: list[dict] = []
    seen_dirs: set[str] = set()
    if emulator_roots is not None:
        for entry in emulator_roots:
            if not isinstance(entry, dict):
                continue
            rdir = str(entry.get("root_dir") or "").strip()
            if not rdir or rdir in seen_dirs:
                continue
            seen_dirs.add(rdir)
            rname = str(entry.get("name") or "").strip() or "Emulador Android"
            normalized.append(
                {
                    "name": rname,
                    "root_dir": rdir,
                    "process_names": [],
                    "create_missing": bool(entry.get("create_missing", create_missing)),
                    "enabled": bool(entry.get("enabled", True)),
                }
            )
        if normalized or allow_empty:
            return normalized
    if not normalized and not (allow_empty and not (emu_root_dir or "").strip()):
        clean_emu_name = (emu_name or "Eden Android").strip() or "Eden Android"
        clean_emu_dir = (
            emu_root_dir or "/storage/emulated/0/Eden/nand/user/save/0000000000000000"
        ).strip()
        normalized.append(
            {
                "name": clean_emu_name,
                "root_dir": clean_emu_dir,
                "process_names": [],
                "create_missing": bool(create_missing),
                "enabled": True,
            }
        )
    return normalized


def render_switch_sync_android_installer(
    origin: str,
    username: str,
    password: str,
    *,
    emu_name: str = "Eden Android",
    emu_root_dir: str = "/storage/emulated/0/Eden/nand/user/save/0000000000000000",
    emulator_roots: list[dict] | None = None,
    create_missing: bool = True,
    auto_discover_recomps: bool = True,
    recomp_scan_roots: list[str] | tuple[str, ...] | None = None,
    enable_termux_boot: bool = False,
    enable_termux_tasker: bool = True,
    agent_url: str = "",
) -> str:
    """Gera instalador auto-contido para Termux (Android) sincronizar Switch <-> Android <-> PC via /jksv/."""
    base = normalize_origin(origin)
    script_src = load_switch_pc_sync_script().rstrip("\n")
    saved_panel = load_saved_switch_sync_payload()

    resolved_emu_roots = _normalize_android_emulator_roots(
        emu_name=emu_name,
        emu_root_dir=emu_root_dir,
        emulator_roots=emulator_roots,
        create_missing=create_missing,
        allow_empty=bool(auto_discover_recomps),
    )
    resolved_recomp_roots = _normalize_android_recomp_roots(recomp_scan_roots)

    android_cfg = {
        "remote": "memcard-jksv:",
        "state_dir": "~/.local/state/memcard/switch-sync",
        "pc_prefix": "Android - ",
        "pc_zip_mode": "fixed",
        "cleanup_old_pc_zips": True,
        "preserve_local_paths": True,
        "remote_config_sync": True,
        "auto_discover_recomps": bool(auto_discover_recomps),
        "auto_scan_mounted_drives": False,
        "recomp_scan_roots": resolved_recomp_roots,
        "recomp_exclude_dirs": list(ANDROID_RECOMP_EXCLUDE_DIRS),
        "auto_wrap_desktop": False,
        "notify_on_sync": True,
        "agent_url": (agent_url or "").strip(),
        "initial_conflict_policy": saved_panel.get("initial_conflict_policy") or "newest",
        "jksv_profile": saved_panel.get("jksv_profile") or "",
        "game_profiles": saved_panel.get("game_profiles") or {},
        "emulator_save_roots": resolved_emu_roots,
        "games": [],
    }
    cfg_src = json.dumps(android_cfg, indent=2, ensure_ascii=False)
    py_delim = _heredoc_delimiter(script_src, "MEMCARD_PY_EOF")
    cfg_delim = _heredoc_delimiter(cfg_src, "MEMCARD_CFG_EOF")

    tasker_block = ""
    if enable_termux_tasker:
        tasker_block = (
            "mkdir -p \"$HOME/.termux/tasker\"\n"
            "cat <<'TASKER_EOF' > \"$HOME/.termux/tasker/memcard-sync.sh\"\n"
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            "~/.local/bin/memcard-switch-sync\n"
            "TASKER_EOF\n"
            "chmod +x \"$HOME/.termux/tasker/memcard-sync.sh\"\n"
        )

    boot_block = ""
    if enable_termux_boot:
        boot_block = (
            "mkdir -p \"$HOME/.termux/boot\"\n"
            "cat <<'BOOT_EOF' > \"$HOME/.termux/boot/memcard-watch.sh\"\n"
            "#!/data/data/com.termux/files/usr/bin/bash\n"
            "termux-wake-lock || true\n"
            "exec ~/.local/bin/memcard-switch-sync --watch --watch-interval 5\n"
            "BOOT_EOF\n"
            "chmod +x \"$HOME/.termux/boot/memcard-watch.sh\"\n"
        )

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
        "echo '[4/5] Criando atalhos de 1 toque para Termux:Widget / Tasker / Boot ...'\n"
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
        "chmod +x \"$HOME/.shortcuts/Monitor Switch Live (MemCard).sh\"\n"
        "cat <<'SCAN_WIDGET_EOF' > \"$HOME/.shortcuts/Descobrir Jogos (MemCard).sh\"\n"
        "#!/data/data/com.termux/files/usr/bin/bash\n"
        "~/.local/bin/memcard-switch-sync --scan\n"
        "echo ''\n"
        "read -rp 'Descoberta concluída! Pressione Enter para fechar...' _\n"
        "SCAN_WIDGET_EOF\n"
        "chmod +x \"$HOME/.shortcuts/Descobrir Jogos (MemCard).sh\"\n"
        f"{tasker_block}"
        f"{boot_block}\n"
        "echo '[5/5] Descobrindo jogos (emuladores + recomps) e executando a 1ª sincronização agora ...'\n"
        "~/.local/bin/memcard-switch-sync --scan || true\n"
        "~/.local/bin/memcard-switch-sync || true\n\n"
        "echo ''\n"
        "echo 'Tudo pronto e sincronizado no Android! Nenhum passo extra necessário.'\n"
        "echo 'Use o widget Sync Switch (MemCard) na tela inicial sempre que quiser sincronizar com 1 toque.'\n"
    )


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_switch_sync_windows_installer(
    origin: str,
    username: str,
    password: str,
    *,
    config_json: str | None = None,
    agent_url: str = "",
) -> str:
    """Gera instalador PowerShell (.ps1) para Windows com Tarefa Agendada (5 min) e wrapper `.cmd`."""
    base = normalize_origin(origin)
    saved_panel = load_saved_switch_sync_payload()
    if config_json and config_json.strip():
        cfg_src = _inject_agent_url_into_json(config_json.strip(), agent_url)
    else:
        win_cfg = dict(saved_panel)
        win_cfg["state_dir"] = "%LOCALAPPDATA%\\memcard\\switch-sync"
        win_cfg["recomp_scan_roots"] = [
            "%APPDATA%",
            "%LOCALAPPDATA%",
            "~/Documents",
            "~/Games",
        ]
        win_cfg["auto_wrap_desktop"] = False
        win_cfg["preserve_local_paths"] = True
        if agent_url:
            win_cfg["agent_url"] = agent_url.strip()
        cfg_src = json.dumps(win_cfg, indent=2, ensure_ascii=False)

    script_src = load_switch_pc_sync_script().rstrip("\n")
    import base64 as _b64

    script_b64 = _b64.b64encode(script_src.encode("utf-8")).decode("ascii")
    cfg_b64 = _b64.b64encode((cfg_src + "\n").encode("utf-8")).decode("ascii")

    return (
        "# MemCard — Instalador Automático Switch (JKSV) <-> Windows (PowerShell)\n"
        "$ErrorActionPreference = 'Stop'\n"
        "Write-Host '=== MemCard — Instalador Switch (JKSV) <-> Windows ===' -ForegroundColor Cyan\n\n"
        "$installDir = Join-Path $env:LOCALAPPDATA 'MemCard'\n"
        "$configDir = Join-Path $env:APPDATA 'memcard'\n"
        "$agentPy = Join-Path $installDir 'switch-pc-sync.py'\n"
        "$agentCmd = Join-Path $installDir 'memcard-switch-sync.cmd'\n"
        "$configPath = Join-Path $configDir 'switch-sync.json'\n"
        "New-Item -ItemType Directory -Force -Path $installDir, $configDir | Out-Null\n\n"
        "if (-not (Get-Command python -ErrorAction SilentlyContinue) -and -not (Get-Command py -ErrorAction SilentlyContinue)) {\n"
        "  if (Get-Command winget -ErrorAction SilentlyContinue) {\n"
        "    Write-Host '[0/5] Instalando Python 3 via winget ...'\n"
        "    winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements\n"
        "  } else {\n"
        "    throw 'Instale Python 3 (python.org) e rode este script novamente.'\n"
        "  }\n"
        "}\n"
        "if (-not (Get-Command rclone -ErrorAction SilentlyContinue)) {\n"
        "  if (Get-Command winget -ErrorAction SilentlyContinue) {\n"
        "    Write-Host '[0/5] Instalando rclone via winget ...'\n"
        "    winget install -e --id Rclone.Rclone --silent --accept-package-agreements --accept-source-agreements\n"
        "  } else {\n"
        "    throw 'Instale rclone (rclone.org) e rode este script novamente.'\n"
        "  }\n"
        "}\n\n"
        "Write-Host '[1/5] Instalando agente em ' $agentPy\n"
        f"$scriptBytes = [Convert]::FromBase64String('{script_b64}')\n"
        "[IO.File]::WriteAllBytes($agentPy, $scriptBytes)\n"
        "$cmdWrapper = \"@echo off`r`npython `\"%~dp0switch-pc-sync.py`\" %*`r`n\"\n"
        "[IO.File]::WriteAllText($agentCmd, $cmdWrapper, [Text.Encoding]::ASCII)\n"
        "$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')\n"
        "if ($userPath -notlike \"*$installDir*\") {\n"
        "  [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $installDir), 'User')\n"
        "}\n\n"
        "Write-Host '[2/5] Configurando remote WebDAV memcard-jksv no rclone ...'\n"
        f"$webdavPass = {_ps_single_quote(password)}\n"
        f"if ([string]::IsNullOrWhiteSpace($webdavPass) -or $webdavPass -eq {_ps_single_quote(PASSWORD_PLACEHOLDER)}) {{\n"
        "  $sec = Read-Host 'Digite a senha do WebDAV (WEBDAV_PASS)' -AsSecureString\n"
        "  $webdavPass = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))\n"
        "}\n"
        f"& rclone config create memcard-jksv webdav url={_ps_single_quote(base + '/jksv/')} vendor=other user={_ps_single_quote(username)} pass=$webdavPass | Out-Null\n"
        "& rclone lsd memcard-jksv: | Out-Null\n\n"
        "Write-Host '[3/5] Gravando configuração em ' $configPath\n"
        f"$cfgBytes = [Convert]::FromBase64String('{cfg_b64}')\n"
        "[IO.File]::WriteAllBytes($configPath, $cfgBytes)\n\n"
        "Write-Host '[4/5] Registrando Tarefa Agendada (MemCardSwitchSync a cada 5 minutos) ...'\n"
        "$action = New-ScheduledTaskAction -Execute $agentCmd\n"
        "$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)\n"
        "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable\n"
        "Register-ScheduledTask -TaskName 'MemCardSwitchSync' -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null\n\n"
        "Write-Host '[5/5] Executando descoberta e 1ª sincronização ...'\n"
        "& $agentCmd --scan\n"
        "& $agentCmd\n"
        "Write-Host ''\n"
        "Write-Host 'Tudo pronto no Windows! Use `memcard-switch-sync --status` para diagnóstico.' -ForegroundColor Green\n"
        "Write-Host 'Wrapper para atalhos (.bat/.lnk): memcard-switch-sync --game \"Nome do Jogo\" --wrap -- \"C:\\caminho\\jogo.exe\"'\n"
    )


def render_switch_sync_macos_installer(
    origin: str,
    username: str,
    password: str,
    *,
    config_json: str | None = None,
    agent_url: str = "",
) -> str:
    """Gera instalador auto-contido para macOS com `LaunchAgent` (timer 5 min + monitor `--watch`)."""
    base = normalize_origin(origin)
    saved_panel = load_saved_switch_sync_payload()
    if config_json and config_json.strip():
        cfg_src = _inject_agent_url_into_json(config_json.strip(), agent_url)
    else:
        mac_cfg = dict(saved_panel)
        mac_cfg["state_dir"] = "~/Library/Application Support/memcard/switch-sync"
        mac_cfg["recomp_scan_roots"] = [
            "~/Library/Application Support",
            "~/.local/share",
            "~/.config",
            "~/Games",
        ]
        mac_cfg["auto_wrap_desktop"] = False
        mac_cfg["preserve_local_paths"] = True
        if agent_url:
            mac_cfg["agent_url"] = agent_url.strip()
        cfg_src = json.dumps(mac_cfg, indent=2, ensure_ascii=False)

    script_src = load_switch_pc_sync_script().rstrip("\n")
    py_delim = _heredoc_delimiter(script_src, "MEMCARD_PY_EOF")
    cfg_delim = _heredoc_delimiter(cfg_src, "MEMCARD_CFG_EOF")

    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n\n"
        "echo '=== MemCard — Instalador Automático Switch (JKSV) <-> macOS (LaunchAgent) ==='\n\n"
        "if ! command -v python3 >/dev/null 2>&1 || ! command -v rclone >/dev/null 2>&1; then\n"
        "  if command -v brew >/dev/null 2>&1; then\n"
        "    echo '[0/5] Instalando python3 e rclone via Homebrew ...'\n"
        "    brew install python rclone\n"
        "  else\n"
        "    echo 'Erro: instale Homebrew (brew.sh) ou python3 + rclone manualmente.' >&2\n"
        "    exit 1\n"
        "  fi\n"
        "fi\n\n"
        "echo '[1/5] Instalando agente em ~/.local/bin/memcard-switch-sync ...'\n"
        "mkdir -p ~/.local/bin ~/.config/memcard ~/Library/LaunchAgents\n"
        f"cat <<'{py_delim}' > ~/.local/bin/memcard-switch-sync\n"
        f"{script_src}\n"
        f"{py_delim}\n"
        "chmod +x ~/.local/bin/memcard-switch-sync\n"
        "for rc in \"$HOME/.zshrc\" \"$HOME/.bash_profile\"; do\n"
        "  if [ -f \"$rc\" ] && ! grep -q '.local/bin' \"$rc\"; then\n"
        "    echo 'export PATH=\"$HOME/.local/bin:$PATH\"' >> \"$rc\"\n"
        "  fi\n"
        "done\n\n"
        "echo '[2/5] Configurando remote WebDAV memcard-jksv no rclone ...'\n"
        f"WEBDAV_PASS={_shell_single_quote(password)}\n"
        f"if [ \"$WEBDAV_PASS\" = {_shell_single_quote(PASSWORD_PLACEHOLDER)} ] || [ -z \"$WEBDAV_PASS\" ]; then\n"
        "  if [ -t 0 ]; then\n"
        "    read -rsp 'Digite a senha do WebDAV (WEBDAV_PASS): ' WEBDAV_PASS\n"
        "    echo ''\n"
        "  fi\n"
        "fi\n"
        f"rclone config create memcard-jksv webdav url={_shell_single_quote(base + '/jksv/')} vendor=other user={_shell_single_quote(username)} pass=\"$WEBDAV_PASS\" >/dev/null\n"
        "rclone lsd memcard-jksv: >/dev/null\n\n"
        "echo '[3/5] Gravando configuração em ~/.config/memcard/switch-sync.json ...'\n"
        f"cat <<'{cfg_delim}' > ~/.config/memcard/switch-sync.json\n"
        f"{cfg_src}\n"
        f"{cfg_delim}\n\n"
        "echo '[4/5] Criando LaunchAgents em ~/Library/LaunchAgents/ ...'\n"
        "cat <<PLIST_EOF > \"$HOME/Library/LaunchAgents/com.memcard.switch-sync.plist\"\n"
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n"
        "<plist version=\"1.0\"><dict>\n"
        "  <key>Label</key><string>com.memcard.switch-sync</string>\n"
        "  <key>ProgramArguments</key><array><string>$HOME/.local/bin/memcard-switch-sync</string></array>\n"
        "  <key>StartInterval</key><integer>300</integer>\n"
        "  <key>RunAtLoad</key><true/>\n"
        "</dict></plist>\n"
        "PLIST_EOF\n\n"
        "cat <<WATCH_PLIST_EOF > \"$HOME/Library/LaunchAgents/com.memcard.switch-sync-watch.plist\"\n"
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n"
        "<plist version=\"1.0\"><dict>\n"
        "  <key>Label</key><string>com.memcard.switch-sync-watch</string>\n"
        "  <key>ProgramArguments</key><array>\n"
        "    <string>$HOME/.local/bin/memcard-switch-sync</string>\n"
        "    <string>--watch</string><string>--watch-interval</string><string>5</string>\n"
        "  </array>\n"
        "  <key>KeepAlive</key><true/>\n"
        "  <key>RunAtLoad</key><true/>\n"
        "</dict></plist>\n"
        "WATCH_PLIST_EOF\n\n"
        "launchctl unload \"$HOME/Library/LaunchAgents/com.memcard.switch-sync.plist\" 2>/dev/null || true\n"
        "launchctl load -w \"$HOME/Library/LaunchAgents/com.memcard.switch-sync.plist\"\n"
        "launchctl unload \"$HOME/Library/LaunchAgents/com.memcard.switch-sync-watch.plist\" 2>/dev/null || true\n"
        "launchctl load -w \"$HOME/Library/LaunchAgents/com.memcard.switch-sync-watch.plist\"\n\n"
        "echo '[5/5] Descobrindo jogos e executando a 1ª sincronização ...'\n"
        "~/.local/bin/memcard-switch-sync --scan || true\n"
        "~/.local/bin/memcard-switch-sync || true\n"
        "echo 'Tudo pronto no macOS!'\n"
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


# ---------------------------------------------------------------------------
# Seção 6 — "Steam Cloud" próprio para jogos de PC em geral (Ludusavi + rclone)
# ---------------------------------------------------------------------------

REMOTE_PC_AGENT_SCRIPT_NAME = "pc-save-sync.py"


def load_pc_save_sync_script() -> str:
    """Carrega o código-fonte canônico de `pc-save-sync.py` (memcard-pc-sync)."""
    candidates = (
        Path(settings.BASE_DIR) / "saves" / "client_scripts" / "pc_save_sync.py",
        Path(settings.BASE_DIR).parent / "scripts" / "pc-save-sync.py",
    )
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError("Script cliente pc-save-sync.py não encontrado.")


def get_pc_save_sync_agent_info() -> dict[str, str | int]:
    import hashlib

    script_src = load_pc_save_sync_script()
    raw_bytes = script_src.encode("utf-8")
    return {
        "version": _parse_agent_version(script_src),
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "size": len(raw_bytes),
    }


def publish_pc_sync_agent_to_pc(
    *,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
    retries: int = 1,
    retry_delay: float = 2.0,
) -> tuple[bool, str, dict[str, str | int]]:
    """Publica `pc-save-sync.py` e `version.json` em `/pc/.memcard-agent/` para auto-update."""
    import time as _time

    script_src = load_pc_save_sync_script()
    info = get_pc_save_sync_agent_info()
    meta_payload = {
        "version": info["version"],
        "sha256": info["sha256"],
        "size": info["size"],
        "script": REMOTE_PC_AGENT_SCRIPT_NAME,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    meta_json = json.dumps(meta_payload, indent=2, ensure_ascii=False) + "\n"

    pc_dir = Path(settings.SAVES_ROOT) / "pc"
    if pc_dir.is_dir():
        agent_dir = pc_dir / REMOTE_AGENT_DIR
        try:
            agent_dir.mkdir(parents=True, exist_ok=True)
            (agent_dir / REMOTE_PC_AGENT_SCRIPT_NAME).write_text(script_src, encoding="utf-8")
            (agent_dir / REMOTE_AGENT_VERSION_NAME).write_text(meta_json, encoding="utf-8")
            return True, "filesystem", meta_payload
        except OSError:
            pass

    webdav_user = (username or getattr(settings, "WEBDAV_USER", "") or "").strip()
    webdav_pass = password or getattr(settings, "WEBDAV_PASS", "") or ""
    candidate_origins: list[str] = []
    if origin:
        candidate_origins.append(normalize_origin(origin))
    internal = os.environ.get("WEBDAV_INTERNAL_URL", "").strip()
    if internal:
        candidate_origins.append(normalize_origin(internal))
    if not candidate_origins:
        candidate_origins.append("http://webdav:8080")

    if webdav_user and webdav_pass:
        import requests

        for attempt in range(max(1, retries)):
            for base_url in candidate_origins:
                dir_url = f"{base_url}/pc/{REMOTE_AGENT_DIR}/"
                try:
                    requests.request("MKCOL", f"{base_url}/pc/", auth=(webdav_user, webdav_pass), timeout=4)
                    requests.request("MKCOL", dir_url, auth=(webdav_user, webdav_pass), timeout=4)
                    r1 = requests.put(
                        f"{dir_url}{REMOTE_PC_AGENT_SCRIPT_NAME}",
                        data=script_src.encode("utf-8"),
                        auth=(webdav_user, webdav_pass),
                        headers={"Content-Type": "text/x-python; charset=utf-8"},
                        timeout=8,
                    )
                    if r1.status_code not in {200, 201, 204}:
                        continue
                    r2 = requests.put(
                        f"{dir_url}{REMOTE_AGENT_VERSION_NAME}",
                        data=meta_json.encode("utf-8"),
                        auth=(webdav_user, webdav_pass),
                        headers={"Content-Type": "application/json; charset=utf-8"},
                        timeout=5,
                    )
                    if r2.status_code in {200, 201, 204}:
                        return True, f"webdav ({base_url})", meta_payload
                except Exception:
                    continue
            if attempt + 1 < retries:
                _time.sleep(retry_delay)

    return False, "skipped", meta_payload


def publish_pc_conflict_resolution(
    *,
    game_slug: str,
    pc_folder: str,
    chosen_side: str,  # "remote" | "local"
    conflict_id: int,
    origin: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> tuple[bool, str]:
    """Publica diretiva `/pc/.memcard-conflicts/<slug>.resolved.json` para o memcard-pc-sync aplicar."""
    slug = (game_slug or "").strip()
    if not slug:
        return False, "invalid_slug"
    payload = {
        "conflict_id": conflict_id,
        "pc_folder": pc_folder,
        "chosen_side": chosen_side,
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fname = f"{slug}.resolved.json"

    pc_dir = Path(settings.SAVES_ROOT) / "pc"
    if pc_dir.is_dir():
        cdir = pc_dir / REMOTE_CONFLICTS_DIR
        try:
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / fname).write_text(serialized, encoding="utf-8")
            pending = cdir / f"{slug}.json"
            if pending.is_file():
                pending.unlink(missing_ok=True)
            return True, "filesystem"
        except OSError:
            pass

    webdav_user = (username or getattr(settings, "WEBDAV_USER", "") or "").strip()
    webdav_pass = password or getattr(settings, "WEBDAV_PASS", "") or ""
    base_url = (
        normalize_origin(origin)
        if origin
        else normalize_origin(os.environ.get("WEBDAV_INTERNAL_URL", "http://webdav:8080"))
    )
    if base_url and webdav_user and webdav_pass:
        try:
            import requests

            dir_url = f"{base_url}/pc/{REMOTE_CONFLICTS_DIR}/"
            requests.request("MKCOL", dir_url, auth=(webdav_user, webdav_pass), timeout=4)
            resp = requests.put(
                f"{dir_url}{fname}",
                data=serialized.encode("utf-8"),
                auth=(webdav_user, webdav_pass),
                headers={"Content-Type": "application/json; charset=utf-8"},
                timeout=5,
            )
            if resp.status_code in {200, 201, 204}:
                requests.delete(f"{dir_url}{slug}.json", auth=(webdav_user, webdav_pass), timeout=4)
                return True, "webdav"
        except Exception:
            pass
    return False, "panel_only"


def render_pc_sync_config_json(*, agent_url: str = "") -> str:
    payload = {
        "remote": "memcard-pc:",
        "ludusavi_bin": "ludusavi",
        "rclone_bin": "rclone",
        "agent_url": agent_url,
        "auto_update": True,
        "notify_on_sync": True,
        "save_debounce_seconds": 5,
        "conflict_policy": "ask",
        "games": [],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_pc_sync_launch_options(game_name: str = "Nome do Jogo") -> dict[str, str]:
    safe = (game_name or "Nome do Jogo").replace('"', '\\"')
    return {
        "steam": f'~/.local/bin/memcard-pc-sync --game "{safe}" --wrap -- %command%',
        "heroic": f'~/.local/bin/memcard-pc-sync --game "{safe}" --wrap --',
        "lutris": f'~/.local/bin/memcard-pc-sync --game "{safe}" --wrap --',
        "windows": f'python "%LOCALAPPDATA%\\MemCard\\memcard-pc-sync.py" --game "{safe}" --wrap -- %command%',
    }


def render_pc_sync_all_in_one_installer(
    origin: str,
    username: str,
    password: str,
    *,
    agent_url: str = "",
) -> str:
    """Gera instalador 1-clique Linux / Steam Deck para o `memcard-pc-sync` (Steam Cloud próprio)."""
    base = normalize_origin(origin)
    script_src = load_pc_save_sync_script().rstrip("\n")
    cfg_json = render_pc_sync_config_json(agent_url=agent_url).rstrip("\n")
    py_delim = _heredoc_delimiter(script_src, "MEMCARD_PC_SYNC_EOF")
    cfg_delim = _heredoc_delimiter(cfg_json, "MEMCARD_PC_CFG_EOF")
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n\n"
        "echo '=== MemCard PC Steam Cloud (Ludusavi + rclone) — Linux / Steam Deck ==='\n"
        "for dep in python3 rclone ludusavi; do\n"
        "  if ! command -v \"$dep\" >/dev/null 2>&1; then\n"
        "    echo \"AVISO: '$dep' não encontrado no PATH. Instale '$dep' antes de sincronizar.\" >&2\n"
        "  fi\n"
        "done\n\n"
        "mkdir -p ~/.local/bin ~/.config/memcard-pc-sync ~/.config/systemd/user\n\n"
        f"cat <<'{py_delim}' > ~/.local/bin/memcard-pc-sync\n"
        f"{script_src}\n"
        f"{py_delim}\n"
        "chmod +x ~/.local/bin/memcard-pc-sync\n\n"
        "if [ ! -f ~/.config/memcard-pc-sync/config.json ]; then\n"
        f"cat <<'{cfg_delim}' > ~/.config/memcard-pc-sync/config.json\n"
        f"{cfg_json}\n"
        f"{cfg_delim}\n"
        "fi\n\n"
        "rclone config create memcard-pc webdav "
        f"url={_shell_single_quote(base + '/pc/')} "
        "vendor=other "
        f"user={_shell_single_quote(username)} "
        f"pass={_shell_single_quote(password)}\n\n"
        "cat <<'SVC_EOF' > ~/.config/systemd/user/memcard-pc-sync-watch.service\n"
        "[Unit]\n"
        "Description=MemCard PC Steam Cloud (monitor em tempo real)\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "ExecStart=%h/.local/bin/memcard-pc-sync --watch\n"
        "Restart=on-failure\n"
        "RestartSec=10\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
        "SVC_EOF\n\n"
        "~/.local/bin/memcard-pc-sync --scan || true\n"
        "systemctl --user daemon-reload || true\n"
        "systemctl --user enable --now memcard-pc-sync-watch.service || true\n"
        "echo '=== Instalação concluída! Use ~/.local/bin/memcard-pc-sync --status para verificar. ==='\n"
    )


def render_pc_sync_windows_installer(
    origin: str,
    username: str,
    password: str,
    *,
    agent_url: str = "",
) -> str:
    """Gera instalador PowerShell (.ps1) 1-clique para Windows (Ludusavi + rclone + Tarefa Agendada)."""
    base = normalize_origin(origin)
    cfg_json = render_pc_sync_config_json(agent_url=agent_url).rstrip("\n")
    ps_url = base.replace("'", "''")
    ps_user = username.replace("'", "''")
    ps_pass = password.replace("'", "''")
    ps_agent = (agent_url or f"{base}/pc/.memcard-agent/pc-save-sync.py").replace("'", "''")
    return (
        "# MemCard PC Steam Cloud — Instalador Windows (PowerShell)\n"
        "$ErrorActionPreference = 'Stop'\n"
        "$BinDir = Join-Path $env:LOCALAPPDATA 'MemCard'\n"
        "$CfgDir = Join-Path $env:APPDATA 'memcard-pc-sync'\n"
        "New-Item -ItemType Directory -Force -Path $BinDir, $CfgDir | Out-Null\n\n"
        f"Invoke-WebRequest -Uri '{ps_agent}' -OutFile (Join-Path $BinDir 'memcard-pc-sync.py')\n"
        "$CfgPath = Join-Path $CfgDir 'config.json'\n"
        "if (-not (Test-Path $CfgPath)) {\n"
        "@'\n"
        f"{cfg_json}\n"
        "'@ | Set-Content -Path $CfgPath -Encoding UTF8\n"
        "}\n\n"
        f"& rclone config create memcard-pc webdav url='{ps_url}/pc/' vendor=other user='{ps_user}' pass='{ps_pass}'\n"
        "$PyScript = Join-Path $BinDir 'memcard-pc-sync.py'\n"
        "& python $PyScript --scan\n\n"
        "$Action = New-ScheduledTaskAction -Execute 'pythonw.exe' -Argument \"`\"$PyScript`\" --watch\"\n"
        "$Trigger = New-ScheduledTaskTrigger -AtLogOn\n"
        "Register-ScheduledTask -TaskName 'MemCardPcSync' -Action $Action -Trigger $Trigger -Force | Out-Null\n"
        "Write-Host 'MemCard PC Steam Cloud instalado no Windows com sucesso!'\n"
    )


def render_pc_sync_macos_installer(
    origin: str,
    username: str,
    password: str,
    *,
    agent_url: str = "",
) -> str:
    """Gera instalador 1-clique macOS (.sh) com LaunchAgent para o `memcard-pc-sync`."""
    base = normalize_origin(origin)
    script_src = load_pc_save_sync_script().rstrip("\n")
    cfg_json = render_pc_sync_config_json(agent_url=agent_url).rstrip("\n")
    py_delim = _heredoc_delimiter(script_src, "MEMCARD_PC_MAC_EOF")
    cfg_delim = _heredoc_delimiter(cfg_json, "MEMCARD_PC_MAC_CFG_EOF")
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "mkdir -p \"$HOME/.local/bin\" \"$HOME/.config/memcard-pc-sync\" \"$HOME/Library/LaunchAgents\"\n"
        f"cat <<'{py_delim}' > \"$HOME/.local/bin/memcard-pc-sync\"\n"
        f"{script_src}\n"
        f"{py_delim}\n"
        "chmod +x \"$HOME/.local/bin/memcard-pc-sync\"\n"
        "if [ ! -f \"$HOME/.config/memcard-pc-sync/config.json\" ]; then\n"
        f"cat <<'{cfg_delim}' > \"$HOME/.config/memcard-pc-sync/config.json\"\n"
        f"{cfg_json}\n"
        f"{cfg_delim}\n"
        "fi\n"
        "rclone config create memcard-pc webdav "
        f"url={_shell_single_quote(base + '/pc/')} "
        "vendor=other "
        f"user={_shell_single_quote(username)} "
        f"pass={_shell_single_quote(password)}\n"
        "cat <<PLIST_EOF > \"$HOME/Library/LaunchAgents/com.memcard.pc-sync.plist\"\n"
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n"
        "<plist version=\"1.0\"><dict>\n"
        "  <key>Label</key><string>com.memcard.pc-sync</string>\n"
        "  <key>ProgramArguments</key><array><string>$HOME/.local/bin/memcard-pc-sync</string><string>--watch</string></array>\n"
        "  <key>RunAtLoad</key><true/>\n"
        "  <key>KeepAlive</key><true/>\n"
        "</dict></plist>\n"
        "PLIST_EOF\n"
        "launchctl load -w \"$HOME/Library/LaunchAgents/com.memcard.pc-sync.plist\" || true\n"
        "\"$HOME/.local/bin/memcard-pc-sync\" --scan || true\n"
        "echo 'MemCard PC Steam Cloud instalado no macOS com sucesso!'\n"
    )
