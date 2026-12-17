from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from urllib.parse import unquote

from django.conf import settings

from saves.services.runtime_settings import get_setting

logger = logging.getLogger(__name__)

# Nginx / Apache / NPM Combined Log Format:
# 192.168.0.25 - rg35xx [13/Dec/2026:12:00:05 -0300] "PUT /retroarch/saves/Snes9x/SMW.srm HTTP/1.1" 201 0 ...
COMBINED_LOG_RE = re.compile(
    r'^(?P<ip>\S+)\s+\S+\s+(?P<user>\S+)\s+\[[^\]]+\]\s+"(?P<method>[A-Z]+)\s+(?P<uri>\S+)\s+HTTP/[^"]+"\s+(?P<status>\d{3})'
)

# rclone serve webdav text log:
# 2026/12/14 12:00:05 INFO  : retroarch/saves/Snes9x/SMW.srm: PUT from 192.168.0.25:54321
RCLONE_TEXT_LOG_RE = re.compile(
    r"INFO\s*:\s*(?P<uri>.+?):\s+(?P<method>PUT|POST|MOVE|PATCH)\s+from\s+(?P<ip>[^\s:]+)(?::\d+)?(?:\s+user=(?P<user>\S+))?",
    re.IGNORECASE,
)

# rclone JSON log msg: "PUT from 192.168.0.25:54321"
RCLONE_MSG_RE = re.compile(
    r"^(?P<method>PUT|POST|MOVE|PATCH)\s+from\s+(?P<ip>[^\s:]+)(?::\d+)?",
    re.IGNORECASE,
)

WRITE_METHODS = {"PUT", "POST", "MOVE", "PATCH"}
MAX_AUDIT_TAIL_BYTES = 512 * 1024


def _parse_kv_map(raw: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        k, v = entry.split("=", 1)
        k_clean = k.strip().lower()
        v_clean = v.strip()
        if k_clean and v_clean:
            mapping[k_clean] = v_clean
    return mapping


def _normalize_device_from_identity(
    username: str,
    ip: str,
    user_map: dict[str, str],
    ip_map: dict[str, str],
    generic_user: str,
) -> str:
    u_clean = (username or "").strip()
    u_lower = u_clean.lower()
    if u_lower and u_lower not in {"-", "anonymous"}:
        if u_lower in user_map:
            return user_map[u_lower]
        # Se o usuário não for o genérico compartilhado (WEBDAV_USER), usa o próprio nome como dispositivo
        # Ex.: credenciais individuais via --htpasswd (pc, rg35xx, android, iphone, switch)
        if not generic_user or u_lower != generic_user:
            # Remove prefixo comum como "memcard-" (ex: memcard-rg35xx -> rg35xx)
            if u_lower.startswith("memcard-") and len(u_clean) > 8:
                return u_clean[8:]
            return u_clean

    ip_clean = (ip or "").strip().lower()
    if ip_clean and ip_clean in ip_map:
        return ip_map[ip_clean]

    return ""


def _normalize_rel_uri(uri: str) -> str:
    clean = (uri or "").split("?", 1)[0]
    clean = unquote(clean).replace("\\", "/").lstrip("/")
    return clean


def parse_webdav_access_log(
    log_path: Path,
    *,
    user_device_map: dict[str, str] | None = None,
    ip_device_map: dict[str, str] | None = None,
    generic_user: str = "",
    max_bytes: int = MAX_AUDIT_TAIL_BYTES,
) -> dict[str, str]:
    """Lê o final do log WebDAV (Combined Log ou JSON) e retorna mapa `relative_path -> device_name`."""
    if not log_path.is_file():
        return {}

    u_map = {k.lower(): v for k, v in (user_device_map or {}).items()}
    i_map = {k.lower(): v for k, v in (ip_device_map or {}).items()}
    gen_lower = (generic_user or "").strip().lower()

    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
                fh.readline()  # descarta primeira linha parcial
            raw_text = fh.read().decode("utf-8", errors="ignore")
    except OSError as exc:
        logger.warning("Não foi possível ler WEBDAV_ACCESS_LOG (%s): %s", log_path, exc)
        return {}

    path_to_device: dict[str, str] = {}
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue

        method = ""
        uri = ""
        user = ""
        ip = ""
        status = 200

        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            req = obj.get("request") if isinstance(obj.get("request"), dict) else {}
            method = str(obj.get("method") or req.get("method") or "").upper()
            uri = str(
                obj.get("uri")
                or obj.get("path")
                or obj.get("object")
                or req.get("uri")
                or ""
            )
            user = str(
                obj.get("remote_user")
                or obj.get("user")
                or obj.get("user_id")
                or req.get("remote_user")
                or ""
            )
            ip = str(
                obj.get("remote_ip")
                or obj.get("client_ip")
                or req.get("remote_ip")
                or ""
            )
            if not method or not ip:
                msg_str = str(obj.get("msg") or "")
                m_rc = RCLONE_MSG_RE.match(msg_str)
                if m_rc:
                    method = method or m_rc.group("method").upper()
                    ip = ip or m_rc.group("ip")
            try:
                status = int(obj.get("status") or 200)
            except (TypeError, ValueError):
                status = 200
        else:
            m = COMBINED_LOG_RE.match(line)
            if m:
                ip = m.group("ip")
                user = m.group("user")
                method = m.group("method").upper()
                uri = m.group("uri")
                status = int(m.group("status"))
            else:
                m_rc_txt = RCLONE_TEXT_LOG_RE.search(line)
                if not m_rc_txt:
                    continue
                ip = m_rc_txt.group("ip")
                user = m_rc_txt.group("user") or ""
                method = m_rc_txt.group("method").upper()
                uri = m_rc_txt.group("uri").strip()
                status = 200

        if method not in WRITE_METHODS or status >= 400:
            continue

        rel = _normalize_rel_uri(uri)
        if not rel:
            continue

        device = _normalize_device_from_identity(user, ip, u_map, i_map, gen_lower)
        if device:
            path_to_device[rel] = device

    return path_to_device


def load_webdav_device_hints() -> dict[str, str]:
    """Carrega hints `relative_path -> device_name` a partir de WEBDAV_ACCESS_LOG (ou DATA_DIR/webdav-access.log)."""
    raw_log = str(get_setting("WEBDAV_ACCESS_LOG", "") or "").strip()
    if raw_log:
        log_path = Path(os.path.expandvars(raw_log)).expanduser()
    else:
        default_log = Path(settings.DATA_DIR) / "webdav-access.log"
        if not default_log.is_file():
            return {}
        log_path = default_log

    user_map = _parse_kv_map(str(get_setting("WEBDAV_USER_DEVICE_MAP", "") or ""))
    # Mescla mapeamentos configurados diretamente em Device.webdav_username
    try:
        from saves.models import Device

        for webdav_user, dev_name in Device.objects.exclude(webdav_username="").values_list(
            "webdav_username", "name"
        ):
            u_low = (webdav_user or "").strip().lower()
            if u_low and u_low not in user_map:
                user_map[u_low] = dev_name
    except Exception:
        pass

    ip_map = _parse_kv_map(str(get_setting("WEBDAV_IP_DEVICE_MAP", "") or ""))
    generic_user = getattr(settings, "WEBDAV_USER", "")
    return parse_webdav_access_log(
        log_path,
        user_device_map=user_map,
        ip_device_map=ip_map,
        generic_user=generic_user,
    )
