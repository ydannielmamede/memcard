#!/usr/bin/env python3
"""MemCard PC Steam Cloud Sync — Agente bidirecional para jogos de PC (Ludusavi + rclone).

Oferece experiência estilo Steam Cloud para qualquer jogo de PC (Steam/Proton, Heroic, Lutris,
GOG, Epic, Amazon e Non-Steam) sincronizando backups Ludusavi como ZIPs versionados no WebDAV `/pc/<Jogo>/`:
  - `--game "<Jogo>" --wrap -- %command%`: puxa o save mais recente, abre o jogo e envia ao fechar;
  - `--scan`: descobre automaticamente jogos instalados via Ludusavi + Steam/Heroic/Lutris;
  - `--install-wrappers` / `--unwrap`: injeta/remove launch options na Steam, Heroic e Lutris;
  - `--watch`: monitora pastas de saves em tempo real (Linux inotify / mtime) + auto-update;
  - `--status`: exibe resumo de jogos, launchers, sincronizações e versão do agente;
  - Detecção de conflitos multi-máquina integrada à tela Conflitos do painel MemCard.
"""

from __future__ import annotations

import os
import sys

# CPython can retain the parser's arenas throughout direct script execution.
# Run long-lived watchers in the same PID with a separate compilation frame.
# Only the standard library and modules beside the installed script are needed.
if (__name__ == "__main__" and sys.platform.startswith("linux") and sys.executable
        and "--watch" in sys.argv[1:] and "--" not in sys.argv[1:]
        and not globals().get("_WATCH_BOOTSTRAPPED")):
    os.execv(sys.executable, [
        sys.executable, "-I", "-S", "-c",
        "import os,runpy,sys; sys.argv.pop(0); "
        "sys.path.insert(0,os.path.dirname(os.path.realpath(sys.argv[0]))); "
        "runpy.run_path(sys.argv[0],run_name='__main__',init_globals={'_WATCH_BOOTSTRAPPED':True})",
        *sys.argv,
    ])

import argparse
import base64
import ctypes
import fnmatch
import hashlib
import json
import logging
import re
import select
import shlex
import shutil
import sqlite3
import stat
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None

AGENT_VERSION = "1.3.33"
PC_CONFIG_VERSION = 2
DEFAULT_REMOTE = "memcard-pc:"
REMOTE_CLIENTS_DIR = ".memcard-clients"
REMOTE_AGENT_DIR = ".memcard-agent"
REMOTE_CONFLICTS_DIR = ".memcard-conflicts"
REMOTE_DELETED_DIR = ".memcard-deleted"
WRAPPER_MARKER = "memcard-pc-sync"
ALL_ZERO_OR_FF_MIN_BYTES = 64
CONFIG_ONLY_SAVE_EXTENSIONS = {".ini", ".cfg", ".conf", ".log", ".txt"}
PUSH_REGRESSION_MIN_BYTES = 32 * 1024
PUSH_REGRESSION_MIN_RATIO = 0.20
MAX_ZIP_ENTRIES = 100_000
MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024

logger = logging.getLogger("memcard-pc-sync")


def slugify_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug or "game"


_KNOWN_RELEASE_EXTENSIONS = (
    ".tar.gz",
    ".tar.xz",
    ".tar.zst",
    ".tar.bz2",
    ".tgz",
    ".tbz2",
    ".txz",
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".exe",
    ".appimage",
    ".sh",
)

_KNOWN_RELEASE_DOMAINS = (
    "steamrip.com",
    "steamunlocked.net",
    "steamgg.net",
    "ankergames.net",
    "ovagames.com",
    "igggames.com",
    "igg-games.com",
    "gog-games.to",
    "gog-games.com",
    "online-fix.me",
    "fitgirl-repacks.site",
    "dodi-repacks.site",
    "cs.rin.ru",
    "elamigos.site",
    "skidrowreloaded.com",
    "skidrowcodex.net",
    "codex-pc.com",
    "gamebounty.world",
    "rexagames.com",
    "pivigames.blog",
    "game3rb.com",
    "cracked-games.org",
    "ipcgames.com",
    "oceanofgames.com",
    "koyso.com",
    "gload.to",
    "torlock.com",
    "1337x.to",
)

_GENERIC_TLDS = frozenset(
    {"com", "net", "org", "to", "site", "me", "ru", "gg", "cc", "xyz", "info", "world", "blog"}
)

_TRUNCATE_SINGLE_TOKENS = frozenset(
    {
        "steamrip",
        "fitgirl",
        "dodi",
        "elamigos",
        "steamunlocked",
        "steamgg",
        "ankergames",
        "ovagames",
        "igggames",
        "goggames",
        "onlinefix",
        "skidrowreloaded",
        "insaneramzes",
        "xatab",
        "chovka",
        "repack",
        "repacks",
        "preinstalled",
        "cracked",
        "tenoke",
        "codex",
        "hoodlum",
        "razor1911",
        "skidrow",
        "cpy",
        "p2p",
        "dix18",
        "tinyiso",
        "kaos",
        "0xdeadcode",
    }
)

_TRUNCATE_TOKEN_PAIRS = frozenset(
    {
        ("online", "fix"),
        ("gog", "games"),
        ("pre", "installed"),
        ("all", "dlc"),
        ("all", "dlcs"),
        ("incl", "dlc"),
        ("incl", "dlcs"),
        ("by", "fitgirl"),
        ("by", "dodi"),
        ("by", "xatab"),
        ("by", "elamigos"),
        ("by", "chovka"),
        ("by", "kaos"),
    }
)

_TRAILING_TECH_TOKENS = frozenset(
    {
        "setup",
        "install",
        "installer",
        "portable",
        "gog",
        "win64",
        "win32",
        "x64",
        "x86",
        "linux",
        "macos",
        "osx",
        "arm64",
        "rune",
        "plaza",
        "reloaded",
        "flt",
        "empress",
        "goldberg",
        "build",
        "update",
        "hotfix",
        "patch",
    }
)

_GENERIC_EXECUTABLE_NAMES = frozenset(
    {
        "flatpak",
        "retroarch",
        "sh",
        "bash",
        "python3",
        "env",
        "memcard-pc-sync",
        "memcard-switch-sync",
    }
)


def _fold_ascii_key(raw: str) -> str:
    norm = raw or ""
    if norm.isascii():
        stripped = norm
    else:
        import unicodedata

        norm = unicodedata.normalize("NFD", norm)
        stripped = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", stripped.lower())).strip()


def _strip_trailing_release_domains(name: str) -> str:
    seps = "-_. \t"
    while True:
        name = name.rstrip()
        low = name.lower()
        stripped_any = False
        for domain in _KNOWN_RELEASE_DOMAINS:
            for cand in (f"www.{domain}", domain):
                if low.endswith(cand):
                    prefix_len = len(low) - len(cand)
                    prefix = name[:prefix_len]
                    if prefix_len > 0 and prefix[-1] in seps:
                        clean_prefix = prefix.rstrip(seps).strip()
                        if clean_prefix:
                            name = clean_prefix
                            stripped_any = True
                            break
            if stripped_any:
                break
        if stripped_any:
            continue
        dot_pos = low.rfind(".")
        if dot_pos > 0:
            tld = low[dot_pos + 1 :]
            if tld in _GENERIC_TLDS:
                before = low[:dot_pos]
                sep_idx = max((before.rfind(s) for s in seps), default=-1)
                host = before[sep_idx + 1 :]
                if (
                    sep_idx > 0
                    and host
                    and re.fullmatch(r"[a-z0-9-]+", host)
                    and before[sep_idx] in seps
                ):
                    clean_prefix = name[:sep_idx].rstrip(seps).strip()
                    if clean_prefix:
                        if clean_prefix.lower().endswith("www"):
                            w_prefix = clean_prefix[:-3]
                            if w_prefix and w_prefix[-1] in seps:
                                w_trimmed = w_prefix.rstrip(seps).strip()
                                if w_trimmed:
                                    clean_prefix = w_trimmed
                        name = clean_prefix
                        stripped_any = True
        if not stripped_any:
            return name


def clean_game_name_for_dedup(raw: str) -> str:
    """Remove extensões, domínios de sites de release/repack, tags e versões para deduplicação."""
    original = (raw or "").strip()
    if not original:
        return ""
    name = original
    low_name = name.lower()
    for ext in _KNOWN_RELEASE_EXTENSIONS:
        if low_name.endswith(ext) and len(name) > len(ext):
            name = name[: -len(ext)]
            break
    name = _strip_trailing_release_domains(name)
    out_chars: list[str] = []
    b_depth = 0
    p_depth = 0
    for ch in name:
        if ch == "[":
            b_depth += 1
        elif ch == "]":
            b_depth = max(0, b_depth - 1)
        elif ch == "(":
            p_depth += 1
        elif ch == ")":
            p_depth = max(0, p_depth - 1)
        elif b_depth == 0 and p_depth == 0:
            out_chars.append(" " if ch in "._-" else ch)
    raw_tokens = "".join(out_chars).split()
    tokens: list[str] = []
    for idx, tok in enumerate(raw_tokens):
        low = tok.lower()
        if tokens:
            if (low.startswith("v") and len(low) > 1 and low[1].isdigit()) or (
                low.startswith("multi") and len(low) > 5 and low[5:].isdigit()
            ):
                break
            if low == "build" and idx + 1 < len(raw_tokens) and raw_tokens[idx + 1][:1].isdigit():
                break
            if low in _TRUNCATE_SINGLE_TOKENS:
                break
            if idx + 1 < len(raw_tokens) and (low, raw_tokens[idx + 1].lower()) in _TRUNCATE_TOKEN_PAIRS:
                break
        tokens.append(tok)
    while len(tokens) > 1 and tokens[-1].lower() in _TRAILING_TECH_TOKENS:
        tokens.pop()
    cleaned = " ".join(tokens).strip()
    return cleaned or original


def canonical_game_key(raw: str) -> str:
    """Chave canônica alfanumérica sem ruído de release/repack nem acentos."""
    return _fold_ascii_key(clean_game_name_for_dedup(raw))


def name_has_release_noise(raw: str) -> bool:
    basic = _fold_ascii_key(raw)
    canon = canonical_game_key(raw)
    return bool(basic and canon and basic != canon)


def _normalize_exe_for_dedup(raw: str) -> str:
    clean = (raw or "").strip().strip('"').strip().replace("\\", "/").lower()
    if not clean:
        return ""
    if clean.rsplit("/", 1)[-1] in _GENERIC_EXECUTABLE_NAMES:
        return ""
    return clean


def _collect_game_numeric_ids(game: "PcGameEntry") -> list[str]:
    out: list[str] = []
    if game.launcher == "heroic":
        return []  # Numeric GOG IDs are unrelated to Steam AppIDs.
    for raw in [game.app_id, *game.app_ids]:
        s = str(raw or "").strip()
        if s and s != "0" and s.isdigit() and s not in out:
            out.append(s)
    return out


def _dedup_entry_score(game: "PcGameEntry", idx: int) -> tuple[int, int, int]:
    score = 0
    if game.name.strip() and not name_has_release_noise(game.name):
        score += 1000
    if not game.pre_registered:
        score += 200
    has_existing_save = any(
        _expand_path(p).exists() for p in game.save_dirs if (p or "").strip()
    )
    if has_existing_save:
        score += 150
    elif game.save_dirs:
        score += 80
    if game.wrapped:
        score += 40
    if game.launcher == "steam" and game.app_id.strip():
        score += 20
    return (score, -len(game.name.strip()), -idx)


def _merge_unique_strs(groups: list[list[str]], *, case_insensitive: bool = False) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for items in groups:
        for raw in items:
            s = str(raw or "").strip()
            if not s:
                continue
            key = s.lower() if case_insensitive else s
            if key not in seen:
                seen.add(key)
                out.append(s)
    return out


def deduplicate_pc_game_entries(games: list["PcGameEntry"]) -> tuple[list["PcGameEntry"], int]:
    """Mescla entradas equivalentes (chave canônica, executável não genérico ou app_id) sem perder metadados."""
    n = len(games)
    if n <= 1:
        return list(games), 0

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    by_canon: dict[str, int] = {}
    by_exe: dict[str, int] = {}
    by_appid: dict[str, int] = {}

    for idx, g in enumerate(games):
        ckey = canonical_game_key(g.name)
        if ckey:
            if ckey in by_canon:
                union(by_canon[ckey], idx)
            else:
                by_canon[ckey] = idx
        exe_norm = _normalize_exe_for_dedup(g.exe_path)
        if exe_norm:
            if exe_norm in by_exe:
                union(by_exe[exe_norm], idx)
            else:
                by_exe[exe_norm] = idx
        for aid in _collect_game_numeric_ids(g):
            if aid in by_appid:
                union(by_appid[aid], idx)
            else:
                by_appid[aid] = idx

    groups: dict[int, list[int]] = {}
    for idx in range(n):
        groups.setdefault(find(idx), []).append(idx)

    if len(groups) == n:
        return list(games), 0

    merged_rows: list[tuple[int, PcGameEntry]] = []
    for idxs in groups.values():
        first_pos = min(idxs)
        if len(idxs) == 1:
            merged_rows.append((first_pos, games[idxs[0]]))
            continue
        ordered = sorted(idxs, key=lambda i: _dedup_entry_score(games[i], i), reverse=True)
        winner = games[ordered[0]]
        all_entries = [games[i] for i in ordered]
        losers = all_entries[1:]

        merged_save_dirs = _merge_unique_strs([e.save_dirs for e in all_entries])
        merged_custom_paths = _merge_unique_strs([e.custom_save_paths for e in all_entries])
        merged_app_ids = _merge_unique_strs([e.app_ids for e in all_entries])
        merged_procs = _merge_unique_strs(
            [e.process_names for e in all_entries], case_insensitive=True
        )

        launcher = winner.launcher
        if launcher in {"", "ludusavi"}:
            for loser in losers:
                if loser.launcher in {"steam", "heroic", "lutris"}:
                    launcher = loser.launcher
                    break

        winner_had_app_id = bool(winner.app_id.strip())
        app_id = winner.app_id.strip() or next(
            (loser.app_id.strip() for loser in losers if loser.app_id.strip()), ""
        )

        def pick_path(attr: str) -> str:
            cur = str(getattr(winner, attr) or "").strip()
            if cur and _expand_path(cur).exists():
                return cur
            for loser in losers:
                cand = str(getattr(loser, attr) or "").strip()
                if cand and _expand_path(cand).exists():
                    return cand
            return cur or next(
                (
                    str(getattr(loser, attr) or "").strip()
                    for loser in losers
                    if str(getattr(loser, attr) or "").strip()
                ),
                "",
            )

        conflict_policy = winner.conflict_policy or next(
            (loser.conflict_policy for loser in losers if loser.conflict_policy), ""
        )
        is_non_steam = (
            winner.is_non_steam
            if winner_had_app_id
            else any(e.is_non_steam for e in all_entries)
        )
        merged = PcGameEntry(
            name=winner.name,
            launcher=launcher,
            app_id=app_id,
            save_dirs=merged_save_dirs,
            enabled=any(e.enabled for e in all_entries),
            wrapped=any(e.wrapped for e in all_entries),
            config_path=pick_path("config_path"),
            app_ids=merged_app_ids,
            process_names=merged_procs,
            conflict_policy=conflict_policy,
            is_non_steam=is_non_steam,
            shortcuts_vdf_path=pick_path("shortcuts_vdf_path"),
            auto_sync_disabled=all(e.auto_sync_disabled for e in all_entries),
            preferred_prefix_path=pick_path("preferred_prefix_path"),
            pre_registered=all(e.pre_registered for e in all_entries),
            custom_save_paths=merged_custom_paths,
            exe_path=pick_path("exe_path"),
            heroic=next((dict(e.heroic) for e in all_entries if e.heroic), {}),
        )
        merged_rows.append((first_pos, merged))

    merged_rows.sort(key=lambda pair: pair[0])
    out = [entry for _, entry in merged_rows]
    return out, n - len(out)


def _is_ephemeral_mount_path(path: str | Path) -> bool:
    raw = str(path or "").strip()
    if not raw:
        return False
    if "/.mount_" in raw or "/tmp/appimage" in raw.lower():
        return True
    appdir = os.environ.get("APPDIR", "").strip().rstrip("/")
    if appdir and (raw == appdir or raw.startswith(f"{appdir}/")):
        return True
    return False


def _managed_tools_dir() -> Path:
    xdg_data = os.environ.get("XDG_DATA_HOME")
    data_base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return data_base / "memcard-desktop" / "tools"


def _managed_agents_dir() -> Path:
    xdg_data = os.environ.get("XDG_DATA_HOME")
    data_base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return data_base / "memcard-desktop" / "agents"


def _is_usable_tool_path(raw: str) -> bool:
    return (
        bool(raw)
        and not _is_ephemeral_mount_path(raw)
        and os.path.isfile(raw)
        and os.access(raw, os.X_OK)
    )


def resolve_memcard_tool(bin_name: str, configured: str = "", env_var: str = "") -> str:
    """Resolve persistent managed helper tools before env/PATH and reject ephemeral AppImage mounts."""
    clean_cfg = (configured or "").strip()
    if clean_cfg and clean_cfg != bin_name and _is_usable_tool_path(clean_cfg):
        return clean_cfg
    managed = _managed_tools_dir() / bin_name
    if _is_usable_tool_path(str(managed)):
        return str(managed)
    if env_var:
        env_path = (os.environ.get(env_var) or "").strip()
        if _is_usable_tool_path(env_path):
            return env_path
    found = shutil.which(bin_name)
    if found and _is_usable_tool_path(found):
        return found
    return bin_name


def _clean_desktop_env() -> dict[str, str]:
    """Strip Steam runtime / AppImage env vars so D-Bus/notify-send work reliably."""
    strip_keys = {
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "STEAM_RUNTIME",
        "STEAM_RUNTIME_LIBRARY_PATH",
        "STEAM_ZENITY",
        "APPIMAGE",
        "APPDIR",
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONUSERBASE",
        "VIRTUAL_ENV",
    }
    return {k: v for k, v in os.environ.items() if k not in strip_keys}


def _write_status_and_event(
    state_dir: Path,
    *,
    game: str = "",
    phase: str = "manual",
    status: str = "ok",
    message: str = "",
    origin: str = "wrapper",
    duration_ms: int = 0,
    bytes_transferred: int = 0,
    last_error: str = "",
    active_game: str | None = None,
    pending_count: int = 0,
) -> None:
    """Atomically persist `status.json` and append to rotated `events.jsonl` (last 100 events)."""
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        now_iso = datetime.now(timezone.utc).isoformat()
        event = {
            "ts": now_iso,
            "game": game,
            "phase": phase,
            "status": status,
            "origin": origin,
            "message": message,
            "duration_ms": max(0, int(duration_ms)),
            "bytes_transferred": max(0, int(bytes_transferred)),
            "last_error": last_error,
            "pid": os.getpid(),
        }
        status_payload = {
            "updated_at": now_iso,
            "last_sync_at": now_iso if status in {"ok", "up_to_date", "pushed", "pulled"} else None,
            "active_game": active_game,
            "phase": phase,
            "status": status,
            "pending_count": max(0, int(pending_count)),
            "last_error": last_error,
            "last_event": event,
            "pid": os.getpid(),
        }
        status_path = state_dir / "status.json"
        if status_payload["last_sync_at"] is None and status_path.is_file():
            try:
                prev = json.loads(status_path.read_text(encoding="utf-8"))
                if isinstance(prev, dict) and prev.get("last_sync_at"):
                    status_payload["last_sync_at"] = prev["last_sync_at"]
            except (OSError, ValueError):
                pass
        tmp_status = state_dir / f".status.{os.getpid()}.tmp"
        tmp_status.write_text(
            json.dumps(status_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_status, status_path)

        events_path = state_dir / "events.jsonl"
        lines: list[str] = []
        if events_path.is_file():
            try:
                lines = [
                    ln
                    for ln in events_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if ln.strip()
                ]
            except OSError:
                lines = []
        lines.append(json.dumps(event, ensure_ascii=False))
        lines = lines[-100:]
        tmp_events = state_dir / f".events.{os.getpid()}.tmp"
        tmp_events.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp_events, events_path)
    except OSError as exc:
        logger.warning("Não foi possível gravar status.json/events.jsonl em %s: %s", state_dir, exc)


def _expand_path(raw: str) -> Path:
    return Path(os.path.expandvars(raw)).expanduser()


def default_config_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "memcard-pc-sync" / "config.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "memcard-pc-sync" / "config.json"


def default_state_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "memcard-pc-sync"
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "state"
    return base / "memcard-pc-sync"


def _hostname() -> str:
    if sys.platform.startswith("linux"):
        return os.uname().nodename
    import platform
    import socket

    return socket.gethostname() or platform.node()


def get_client_device_id(device_id: str = "") -> str:
    if device_id.strip():
        return slugify_name(device_id)
    host = _hostname() or "pc"
    return slugify_name(host)


def send_desktop_notification(
    title: str,
    body: str,
    *,
    enabled: bool = True,
    icon: str = "emblem-synchronizing",
    urgency: str = "normal",
) -> bool:
    if not enabled:
        return False
    clean_env = _clean_desktop_env()
    try:
        if sys.platform.startswith("linux"):
            urg_byte = {"low": "0", "normal": "1", "critical": "2"}.get(urgency, "1")
            gdbus_bin = shutil.which("gdbus", path=clean_env.get("PATH"))
            if gdbus_bin:
                hints = f"{{'urgency': <byte {urg_byte}>}}"
                proc = subprocess.run(
                    [
                        gdbus_bin,
                        "call",
                        "--session",
                        "--dest",
                        "org.freedesktop.Notifications",
                        "--object-path",
                        "/org/freedesktop/Notifications",
                        "--method",
                        "org.freedesktop.Notifications.Notify",
                        "MemCard",
                        "0",
                        icon,
                        title,
                        body,
                        "[]",
                        hints,
                        "5000",
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    env=clean_env,
                    timeout=3,
                )
                if proc.returncode == 0:
                    return True
                logger.warning(
                    "gdbus falhou ao notificar (rc=%s): %s",
                    proc.returncode,
                    (proc.stderr or b"").decode("utf-8", errors="ignore").strip(),
                )
            notify_bin = shutil.which("notify-send", path=clean_env.get("PATH"))
            if notify_bin:
                proc = subprocess.run(
                    [
                        notify_bin,
                        "-a",
                        "MemCard",
                        "-i",
                        icon,
                        "-u",
                        urgency,
                        "-t",
                        "5000",
                        "--",
                        title,
                        body,
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    env=clean_env,
                    timeout=3,
                )
                if proc.returncode == 0:
                    return True
                logger.warning(
                    "notify-send falhou ao notificar (rc=%s): %s",
                    proc.returncode,
                    (proc.stderr or b"").decode("utf-8", errors="ignore").strip(),
                )
            return False
        elif sys.platform == "darwin" and shutil.which("osascript"):
            t = title.replace('"', "'")
            b = body.replace('"', "'")
            proc = subprocess.run(
                ["osascript", "-e", f'display notification "{b}" with title "{t}"'],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            return proc.returncode == 0
    except Exception as exc:
        logger.warning("Falha ao enviar notificação desktop: %s", exc)
    return False


def resolve_persistent_sync_bin(current: Path) -> Path | None:
    """Retorna um caminho permanente do agente (prefere diretório gerenciado; rejeita AppImage efêmero)."""
    managed = _managed_agents_dir() / "memcard-pc-sync"
    try:
        if (
            managed.is_file()
            and not managed.is_symlink()
            and os.access(managed, os.X_OK)
            and not _is_ephemeral_mount_path(managed)
        ):
            return managed
    except OSError:
        pass
    if not _is_ephemeral_mount_path(current):
        return current
    fallback = Path.home() / ".local" / "bin" / "memcard-pc-sync"
    try:
        if (
            fallback.is_file()
            and not fallback.is_symlink()
            and os.access(fallback, os.X_OK)
            and not _is_ephemeral_mount_path(fallback)
        ):
            return fallback
    except OSError:
        return None
    return None


@contextmanager
def acquire_game_lock(state_dir: Path, game_slug: str, timeout_s: float = 15.0):
    """Lock exclusivo cross-platform (fcntl.flock / msvcrt) por jogo para evitar corridas entre --wrap e --watch."""
    locks_dir = state_dir / "locks"
    locks_dir.mkdir(parents=True, exist_ok=True)
    lock_path = locks_dir / f"{game_slug}.lock"
    fh = lock_path.open("a+b")
    acquired = False
    deadline = time.monotonic() + max(0.0, timeout_s)
    try:
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Lock ocupado para '{game_slug}' após {timeout_s:.1f}s.")
                time.sleep(0.15)
        yield
    finally:
        if acquired:
            try:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                elif msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        fh.close()


# ---------------------------------------------------------------------------
# Configuração e modelos de dados
# ---------------------------------------------------------------------------


@dataclass
class PcGameEntry:
    name: str
    launcher: str = "ludusavi"  # steam | heroic | lutris | desktop | ludusavi
    app_id: str = ""
    save_dirs: list[str] = field(default_factory=list)
    enabled: bool = True
    wrapped: bool = False
    config_path: str = ""
    app_ids: list[str] = field(default_factory=list)
    process_names: list[str] = field(default_factory=list)
    conflict_policy: str = ""  # "" (inherit) | ask | remote | local
    is_non_steam: bool = False
    shortcuts_vdf_path: str = ""
    auto_sync_disabled: bool = False
    preferred_prefix_path: str = ""
    pre_registered: bool = False
    custom_save_paths: list[str] = field(default_factory=list)
    exe_path: str = ""
    heroic: dict = field(default_factory=dict)

    @property
    def slug(self) -> str:
        return slugify_name(self.name)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "launcher": self.launcher,
            "app_id": self.app_id,
            "save_dirs": list(self.save_dirs),
            "enabled": self.enabled,
            "wrapped": self.wrapped,
            "config_path": self.config_path,
            "app_ids": list(self.app_ids),
            "process_names": list(self.process_names),
            "conflict_policy": self.conflict_policy,
            "is_non_steam": self.is_non_steam,
            "shortcuts_vdf_path": self.shortcuts_vdf_path,
            "auto_sync_disabled": self.auto_sync_disabled,
            "preferred_prefix_path": self.preferred_prefix_path,
            "pre_registered": self.pre_registered,
            "custom_save_paths": list(self.custom_save_paths),
            "exe_path": self.exe_path,
            **({"heroic": dict(self.heroic)} if self.heroic else {}),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "PcGameEntry":
        policy = str(raw.get("conflict_policy") or "").strip().lower()
        if policy not in {"", "ask", "remote", "local"}:
            policy = ""
        return cls(
            name=str(raw.get("name") or "").strip(),
            launcher=str(raw.get("launcher") or "ludusavi").strip().lower(),
            app_id=str(raw.get("app_id") or "").strip(),
            save_dirs=[str(p) for p in (raw.get("save_dirs") or []) if str(p).strip()],
            enabled=bool(raw.get("enabled", True)),
            wrapped=bool(raw.get("wrapped", False)),
            config_path=str(raw.get("config_path") or "").strip(),
            app_ids=list(
                dict.fromkeys(
                    str(app_id).strip()
                    for app_id in (raw.get("app_ids") or [])
                    if str(app_id).strip().isdigit()
                )
            ),
            process_names=[
                str(p).strip()
                for p in (raw.get("process_names") or [])
                if str(p).strip()
            ],
            conflict_policy=policy,
            is_non_steam=bool(raw.get("is_non_steam", False)),
            shortcuts_vdf_path=str(raw.get("shortcuts_vdf_path") or "").strip(),
            auto_sync_disabled=bool(raw.get("auto_sync_disabled", False)),
            preferred_prefix_path=str(raw.get("preferred_prefix_path") or "").strip(),
            pre_registered=bool(raw.get("pre_registered", False)),
            custom_save_paths=[
                str(p).strip()
                for p in (raw.get("custom_save_paths") or [])
                if str(p).strip()
            ],
            exe_path=str(raw.get("exe_path") or "").strip(),
            heroic=dict(raw["heroic"]) if isinstance(raw.get("heroic"), dict) else {},
        )


@dataclass
class PcSyncConfig:
    remote: str = DEFAULT_REMOTE
    state_dir: Path = field(default_factory=default_state_dir)
    staging_dir: Path | None = None
    ludusavi_bin: str = "ludusavi"
    rclone_bin: str = "rclone"
    device_id: str = ""
    agent_url: str = ""
    auto_update: bool = True
    auto_discover: bool = False
    auto_wrap: bool = True
    notify_on_sync: bool = False
    notify_on_problem: bool = True
    save_debounce_seconds: float = 5.0
    conflict_policy: str = "ask"  # ask | remote | local
    games: list[PcGameEntry] = field(default_factory=list)

    @property
    def effective_staging_dir(self) -> Path:
        return self.staging_dir or (self.state_dir / "staging")

    def to_dict(self) -> dict:
        safe_ludusavi = (
            "ludusavi"
            if _is_ephemeral_mount_path(self.ludusavi_bin)
            else self.ludusavi_bin
        )
        safe_rclone = (
            "rclone"
            if _is_ephemeral_mount_path(self.rclone_bin)
            else self.rclone_bin
        )
        return {
            "config_version": PC_CONFIG_VERSION,
            "remote": self.remote,
            "state_dir": str(self.state_dir),
            "staging_dir": str(self.effective_staging_dir),
            "ludusavi_bin": safe_ludusavi,
            "rclone_bin": safe_rclone,
            "device_id": self.device_id,
            "agent_url": self.agent_url,
            "auto_update": self.auto_update,
            "auto_discover": self.auto_discover,
            "auto_wrap": self.auto_wrap,
            "notify_on_sync": self.notify_on_sync,
            "notify_on_problem": self.notify_on_problem,
            "save_debounce_seconds": self.save_debounce_seconds,
            "conflict_policy": self.conflict_policy,
            "games": [g.to_dict() for g in self.games],
        }

    def save(self, path: Path) -> None:
        _atomic_write_json(path, self.to_dict())

    @classmethod
    def from_dict(cls, raw: dict) -> "PcSyncConfig":
        try:
            int(raw.get("config_version", 1))
        except (TypeError, ValueError) as exc:
            raise ValueError("config_version inválida na configuração PC Sync.") from exc
        state_dir = (
            _expand_path(str(raw["state_dir"]))
            if raw.get("state_dir")
            else default_state_dir()
        )
        staging = (
            _expand_path(str(raw["staging_dir"]))
            if raw.get("staging_dir")
            else None
        )
        games = [
            PcGameEntry.from_dict(item)
            for item in (raw.get("games") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]
        policy = str(raw.get("conflict_policy") or "ask").strip().lower()
        if policy not in {"ask", "remote", "local"}:
            policy = "ask"
        return cls(
            remote=str(raw.get("remote") or DEFAULT_REMOTE).strip(),
            state_dir=state_dir,
            staging_dir=staging,
            ludusavi_bin=resolve_memcard_tool(
                "ludusavi",
                str(raw.get("ludusavi_bin") or "ludusavi").strip(),
                "MEMCARD_LUDUSAVI_BIN",
            ),
            rclone_bin=resolve_memcard_tool(
                "rclone",
                str(raw.get("rclone_bin") or "rclone").strip(),
                "MEMCARD_RCLONE_BIN",
            ),
            device_id=str(raw.get("device_id") or "").strip(),
            agent_url=str(raw.get("agent_url") or "").strip(),
            auto_update=bool(raw.get("auto_update", True)),
            auto_discover=bool(raw.get("auto_discover", False)),
            auto_wrap=bool(raw.get("auto_wrap", True)),
            notify_on_sync=bool(raw.get("notify_on_sync", False)),
            notify_on_problem=bool(raw.get("notify_on_problem", raw.get("notify_on_sync", True))),
            save_debounce_seconds=max(1.0, float(raw.get("save_debounce_seconds", 5.0))),
            conflict_policy=policy,
            games=games,
        )

    @classmethod
    def from_file(cls, path: Path) -> "PcSyncConfig":
        if not path.is_file():
            return cls()
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))


@dataclass
class PcSyncResult:
    game: str
    action: str  # pulled | pushed | up_to_date | conflict | offline_local | skipped_corrupt | skipped_empty | error
    detail: str = ""
    local_hash: str = ""
    remote_hash: str = ""
    def status(self) -> str:
        if self.action == "conflict":
            return "conflict"
        if self.action in {"pulled", "pushed", "up_to_date", "deleted", "noop"}:
            return "ok"
        return "empty" if self.action == "skipped_empty" else "error"



# ---------------------------------------------------------------------------
# Integridade e hash determinístico de backups Ludusavi
# ---------------------------------------------------------------------------

IGNORED_BACKUP_DIRS = frozenset(
    {"cachedshaders", "crash", "crashes", "crashdumps", "crashreports"}
)
IGNORED_BACKUP_FILES = frozenset(
    {"output_log.txt", "system.reg", "user.reg", "userdef.reg"}
)
IGNORED_BACKUP_SUFFIXES = frozenset({".dmp", ".log", ".mdmp"})


def _is_ignored_backup_path(relative_path: str) -> bool:
    path = PurePosixPath(relative_path)
    if any(part.casefold() in IGNORED_BACKUP_DIRS for part in path.parts):
        return True
    filename = path.name.casefold()
    return (
        filename in IGNORED_BACKUP_FILES
        or path.suffix.casefold() in IGNORED_BACKUP_SUFFIXES
    )


def hash_ludusavi_game_dir(game_dir: Path) -> str:
    """Calcula SHA-256 determinístico de todos os arquivos de save de um backup Ludusavi."""
    if not game_dir.is_dir():
        return ""
    files: list[tuple[str, Path]] = []
    for p in sorted(game_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(game_dir).as_posix()
        name_low = p.name.lower()
        if (
            name_low.startswith(".memcard-")
            or name_low in {"mapping.yaml", "custom_mapping.json"}
            or _is_ignored_backup_path(rel)
        ):
            continue
        files.append((rel, p))
    if not files:
        return ""
    h = hashlib.sha256()
    for rel, p in files:
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        with p.open("rb") as fh:
            while chunk := fh.read(65536):
                h.update(chunk)
        h.update(b"\x00")
    return h.hexdigest()


def check_backup_sanity(game_dir: Path) -> str | None:
    """Save Sanity Check: impede envio de backup vazio ou corrompido (todo 0x00/0xFF)."""
    if not game_dir.is_dir():
        return "Pasta de backup Ludusavi inexistente."
    save_files = [
        p
        for p in game_dir.rglob("*")
        if p.is_file()
        and p.name.lower() not in {"mapping.yaml", "custom_mapping.json"}
        and not p.name.lower().startswith(".memcard-")
        and not _is_ignored_backup_path(p.relative_to(game_dir).as_posix())
    ]
    if not save_files:
        return "Backup Ludusavi sem arquivos de save."

    non_empty = 0
    corrupt_all = True
    for p in save_files:
        data = p.read_bytes()
        if not data:
            continue
        non_empty += 1
        if len(data) < ALL_ZERO_OR_FF_MIN_BYTES:
            corrupt_all = False
            continue
        first = data[0]
        if first not in (0x00, 0xFF) or data.count(first) != len(data):
            corrupt_all = False
    if non_empty == 0:
        return "Todos os arquivos de save no backup têm 0 bytes."
    if corrupt_all:
        return "Todos os arquivos de save estão preenchidos apenas com 0x00/0xFF (possível corrupção)."
    return None


def pack_dir_to_zip(src_dir: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    import zipfile

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src_dir.rglob("*")):
            if p.is_file():
                relative = p.relative_to(src_dir).as_posix()
                if not _is_ignored_backup_path(relative):
                    zf.write(p, arcname=relative)


def extract_game_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extrai um snapshot de jogo sem permitir caminhos ou links fora da pasta destino."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    root = dest_dir.resolve()
    import zipfile

    with zipfile.ZipFile(zip_path) as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"ZIP de save corrompido (entrada inválida: {bad_member}).")
        entries = zf.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise ValueError("ZIP excedeu o limite de entradas.")
        total_size = sum(max(0, int(info.file_size)) for info in entries)
        if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ValueError("ZIP excedeu o limite de tamanho descompactado.")
        if total_size:
            probe = dest_dir.parent if dest_dir.parent.exists() else Path.home()
            try:
                free_bytes = shutil.disk_usage(probe).free
            except OSError:
                free_bytes = None
            if free_bytes is not None and free_bytes < total_size:
                raise IOError("Espaço em disco insuficiente para extrair o ZIP de save.")
        for info in entries:
            path = PurePosixPath(info.filename)
            if (
                path.is_absolute()
                or "\\" in info.filename
                or any(part in {"", ".", ".."} for part in path.parts)
                or re.match(r"^[A-Za-z]:", info.filename)
            ):
                raise ValueError(f"Caminho inválido no ZIP de save: {info.filename!r}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"Link simbólico não permitido no ZIP: {info.filename!r}")
            target = (root / Path(*path.parts)).resolve()
            try:
                target.relative_to(root)
            except ValueError as exc:
                raise ValueError(f"Caminho fora do destino no ZIP: {info.filename!r}") from exc
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def _pc_archive_name(game_name: str, *, now: datetime | None = None, sequence: int = 0) -> str:
    stamp = (now or datetime.now()).strftime("%d-%m-%Y_%H-%M-%S")
    suffix = f"-{sequence:02d}" if sequence else ""
    return f"{_ludusavi_safe_dir_name(game_name)}_{stamp}{suffix}.zip"


class IncompatibleSaveError(ValueError):
    """The remote package cannot be safely mapped to this installation."""


def validate_mobile_layout(local: Path, remote: Path) -> None:
    """Only map an Android package onto an identical, known Ludusavi file set."""
    def layout(root: Path) -> set[str]:
        return {
            f.relative_to(root).as_posix() for f in root.rglob("*")
            if f.is_file() and f.name != "mapping.yaml"
        }

    paths = layout(remote)
    if (
        not paths or paths != layout(local)
        or not (remote / "mapping.yaml").is_file()
        or not (local / "mapping.yaml").is_file()
        or any(not re.match(r"^drive-(0|[a-zA-Z])/", name) or name.startswith("drive-0/memcard/") for name in paths)
        or check_backup_sanity(remote)
    ):
        raise IncompatibleSaveError(
            "Save Android com mapeamento incompatível. As duas cópias foram preservadas."
        )


def _pc_archive_datetime(filename: str, game_name: str) -> tuple[datetime, int] | None:
    android = re.fullmatch(r"Android - [^/]+ - (\d{8}T\d{6}Z)\.zip", filename, re.I)
    if android:
        try:
            stamp = datetime.strptime(android[1], "%Y%m%dT%H%M%SZ")
            return stamp.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None), 0
        except ValueError:
            return None
    prefix = re.escape(_ludusavi_safe_dir_name(game_name))
    match = re.fullmatch(
        rf"{prefix}_(\d{{2}}-\d{{2}}-\d{{4}}_\d{{2}}-\d{{2}}-\d{{2}})(?:-(\d+))?\.zip",
        filename,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    try:
        stamp = datetime.strptime(match.group(1), "%d-%m-%Y_%H-%M-%S")
    except ValueError:
        return None
    return stamp, int(match.group(2) or 0)


# ---------------------------------------------------------------------------
# Auto-descoberta de jogos de PC (Ludusavi + Steam + Heroic + Lutris)
# ---------------------------------------------------------------------------


def _read_vdf_cstring(data: bytes, offset: int) -> tuple[str, int]:
    end = data.find(b"\0", offset)
    if end < 0:
        raise ValueError("String VDF binária sem terminador.")
    return data[offset:end].decode("utf-8", errors="replace"), end + 1


def _parse_steam_binary_vdf(data: bytes) -> dict:
    """Lê os tipos usados por `shortcuts.vdf` sem depender de bibliotecas externas."""

    def parse_object(offset: int, depth: int) -> tuple[dict, int]:
        if depth > 32:
            raise ValueError("Profundidade excessiva em shortcuts.vdf.")
        values: dict = {}
        while offset < len(data):
            kind = data[offset]
            offset += 1
            if kind == 8:
                return values, offset
            key, offset = _read_vdf_cstring(data, offset)
            if kind == 0:
                value, offset = parse_object(offset, depth + 1)
            elif kind == 1:
                value, offset = _read_vdf_cstring(data, offset)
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
    root_key, offset = _read_vdf_cstring(data, 1)
    root, _offset = parse_object(offset, 0)
    return {root_key: root}


def _parse_steam_binary_vdf_typed(data: bytes) -> list[tuple[str, int, object]]:
    """Lê `shortcuts.vdf` preservando ordem e tipo binário exato de cada campo para round-trip seguro."""

    def parse_entries(offset: int, depth: int) -> tuple[list[tuple[str, int, object]], int]:
        if depth > 32:
            raise ValueError("Profundidade excessiva em shortcuts.vdf.")
        entries: list[tuple[str, int, object]] = []
        while offset < len(data):
            kind = data[offset]
            offset += 1
            if kind == 8:
                return entries, offset
            key, offset = _read_vdf_cstring(data, offset)
            if kind == 0:
                val, offset = parse_entries(offset, depth + 1)
            elif kind == 1:
                val, offset = _read_vdf_cstring(data, offset)
            elif kind in {2, 3, 4, 6}:
                if offset + 4 > len(data):
                    raise ValueError("Valor VDF binário truncado.")
                val = data[offset : offset + 4]
                offset += 4
            elif kind == 5:
                end = offset
                while end + 1 < len(data) and data[end : end + 2] != b"\0\0":
                    end += 2
                if end + 1 >= len(data):
                    raise ValueError("String UTF-16 VDF binária sem terminador.")
                val = data[offset : end + 2]
                offset = end + 2
            elif kind == 7:
                if offset + 8 > len(data):
                    raise ValueError("Valor VDF binário truncado.")
                val = data[offset : offset + 8]
                offset += 8
            else:
                raise ValueError(f"Tipo VDF binário desconhecido: {kind}.")
            entries.append((key, kind, val))
        raise ValueError("Objeto VDF binário sem terminador.")

    if not data or data[0] != 0:
        raise ValueError("Cabeçalho shortcuts.vdf inválido.")
    root_key, offset = _read_vdf_cstring(data, 1)
    root_entries, _offset = parse_entries(offset, 0)
    return [(root_key, 0, root_entries)]


def _serialize_steam_binary_vdf(root_entries: list[tuple[str, int, object]]) -> bytes:
    """Serializa `shortcuts.vdf` preservando exatamente tipos, ordem e valores originais."""

    def write_entries(entries: list[tuple[str, int, object]], buf: bytearray) -> None:
        for key, kind, val in entries:
            buf.append(kind)
            buf.extend(key.encode("utf-8"))
            buf.append(0)
            if kind == 0:
                write_entries(val, buf)  # type: ignore[arg-type]
                buf.append(8)
            elif kind == 1:
                buf.extend(str(val).encode("utf-8"))
                buf.append(0)
            elif kind in {2, 3, 4, 6}:
                if isinstance(val, (bytes, bytearray)) and len(val) == 4:
                    buf.extend(val)
                else:
                    buf.extend(struct.pack("<i", int(val)))  # type: ignore[arg-type]
            elif kind == 5:
                if isinstance(val, (bytes, bytearray)):
                    buf.extend(val)
                else:
                    buf.extend(str(val).encode("utf-16-le") + b"\0\0")
            elif kind == 7:
                if isinstance(val, (bytes, bytearray)) and len(val) == 8:
                    buf.extend(val)
                else:
                    buf.extend(struct.pack("<Q", int(val)))  # type: ignore[arg-type]
            else:
                raise ValueError(f"Tipo VDF binário não suportado na escrita: {kind}.")

    out = bytearray()
    write_entries(root_entries, out)
    # Steam binary VDF files terminate the root object with an extra 0x08 byte.
    out.append(8)
    return bytes(out)


def discover_steam_shortcuts_files(steam_roots: list[Path] | None = None) -> list[Path]:
    if steam_roots is None:
        steam_roots = [
            path
            for path in (
                Path.home() / ".local" / "share" / "Steam",
                Path.home() / ".steam" / "steam",
                Path.home()
                / ".var"
                / "app"
                / "com.valvesoftware.Steam"
                / ".local"
                / "share"
                / "Steam",
            )
            if path.is_dir()
        ]
    paths: list[Path] = []
    seen: set[str] = set()
    for root in steam_roots:
        for path in sorted((root / "userdata").glob("*/config/shortcuts.vdf")):
            key = str(path.resolve())
            if key not in seen and path.is_file():
                seen.add(key)
                paths.append(path)
    return paths


def _shortcut_entry_app_id(entries: list[tuple[str, int, object]]) -> str:
    for key, kind, val in entries:
        if key.lower() == "appid" and kind == 2:
            if isinstance(val, (bytes, bytearray)) and len(val) == 4:
                raw_id = struct.unpack("<I", val)[0]
                return str(raw_id)
            return str(int(val) & 0xFFFFFFFF)  # type: ignore[arg-type]
    return ""


def _steam_shortcut_has_memcard_wrapper(
    shortcuts_vdf: Path,
    app_id: str,
    *,
    expected_sync_bin: Path | None = None,
) -> bool:
    if not shortcuts_vdf.is_file() or not app_id.isdigit():
        return False
    try:
        root = _parse_steam_binary_vdf_typed(shortcuts_vdf.read_bytes())
    except (OSError, ValueError):
        return False
    if not root or root[0][1] != 0:
        return False
    for _idx, kind, val in root[0][2]:  # type: ignore[index,union-attr]
        if kind != 0 or not isinstance(val, list):
            continue
        if _shortcut_entry_app_id(val) == app_id:
            for k, tk, tv in val:
                if k.lower() == "launchoptions" and tk == 1:
                    lo = str(tv)
                    if WRAPPER_MARKER not in lo or "/.mount_" in lo:
                        return False
                    if expected_sync_bin is not None and str(expected_sync_bin) not in lo:
                        return False
                    return True
    return False


def wrap_steam_shortcut_launch_options(
    shortcuts_vdf: Path,
    *,
    app_id: str,
    game_name: str,
    sync_bin: Path,
) -> bool:
    """Injeta LaunchOptions em `shortcuts.vdf` (Non-Steam/SRM) com backup, escrita atômica e verificação pós-escrita."""
    if not shortcuts_vdf.is_file() or not app_id.isdigit():
        return False
    try:
        root = _parse_steam_binary_vdf_typed(shortcuts_vdf.read_bytes())
    except (OSError, ValueError) as exc:
        logger.warning("Falha ao ler shortcuts.vdf (%s): %s", shortcuts_vdf, exc)
        return False
    if not root or root[0][1] != 0:
        return False

    launch_opt = format_launch_option(game_name, sync_bin=sync_bin)
    sync_bin_str = str(sync_bin)
    changed = False
    shortcut_rows: list[tuple[str, int, object]] = root[0][2]  # type: ignore[assignment]
    for _idx, kind, val in shortcut_rows:
        if kind != 0 or not isinstance(val, list):
            continue
        if _shortcut_entry_app_id(val) != app_id:
            continue
        lo_pos = next(
            (i for i, (k, tk, _tv) in enumerate(val) if k.lower() == "launchoptions" and tk == 1),
            None,
        )
        if lo_pos is not None:
            k_orig, _tk, tv = val[lo_pos]
            existing = str(tv).strip()
            if WRAPPER_MARKER in existing:
                if sync_bin_str in existing and "/.mount_" not in existing:
                    return False
                new_val = _replace_memcard_wrapper_value(
                    existing, launch_opt, escaped_quotes=False
                )
            elif existing and "%command%" in existing:
                new_val = existing.replace("%command%", launch_opt, 1)
            elif existing and "STEAM_COMPAT_DATA_PATH=" in existing:
                new_val = f"{existing} {launch_opt}"
            elif existing:
                new_val = f"{launch_opt} {existing}"
            else:
                new_val = launch_opt
            val[lo_pos] = (k_orig, 1, new_val)
        else:
            val.append(("LaunchOptions", 1, launch_opt))
        changed = True
        break

    if not changed:
        return False

    _backup_once(shortcuts_vdf)
    payload = _serialize_steam_binary_vdf(root)
    tmp_path = shortcuts_vdf.with_name(f".{shortcuts_vdf.name}.{os.getpid()}.tmp")
    tmp_path.write_bytes(payload)
    os.replace(tmp_path, shortcuts_vdf)

    if not _steam_shortcut_has_memcard_wrapper(
        shortcuts_vdf, app_id, expected_sync_bin=sync_bin
    ):
        logger.error("Verificação pós-escrita falhou em %s para app_id=%s", shortcuts_vdf, app_id)
        return False
    return True


def unwrap_steam_shortcut_launch_options(shortcuts_vdf: Path, *, app_id: str) -> bool:
    """Remove o wrapper MemCard de `LaunchOptions` em `shortcuts.vdf` de forma atômica."""
    if not shortcuts_vdf.is_file() or not app_id.isdigit():
        return False
    try:
        root = _parse_steam_binary_vdf_typed(shortcuts_vdf.read_bytes())
    except (OSError, ValueError):
        return False
    if not root or root[0][1] != 0:
        return False

    changed = False
    shortcut_rows: list[tuple[str, int, object]] = root[0][2]  # type: ignore[assignment]
    for _idx, kind, val in shortcut_rows:
        if kind != 0 or not isinstance(val, list):
            continue
        if _shortcut_entry_app_id(val) != app_id:
            continue
        for i, (k, tk, tv) in enumerate(val):
            if k.lower() == "launchoptions" and tk == 1 and WRAPPER_MARKER in str(tv):
                cleaned = _strip_memcard_wrapper_value(str(tv), escaped_quotes=False)
                val[i] = (k, 1, cleaned)
                changed = True
        break

    if not changed:
        return False

    _backup_once(shortcuts_vdf)
    payload = _serialize_steam_binary_vdf(root)
    tmp_path = shortcuts_vdf.with_name(f".{shortcuts_vdf.name}.{os.getpid()}.tmp")
    tmp_path.write_bytes(payload)
    os.replace(tmp_path, shortcuts_vdf)
    return True


def discover_steam_shortcuts(steam_roots: list[Path] | None = None) -> list[dict]:
    """Descobre atalhos não-Steam, incluindo os criados pelo Steam ROM Manager."""
    shortcuts: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for path in discover_steam_shortcuts_files(steam_roots=steam_roots):
        try:
            payload = _parse_steam_binary_vdf(path.read_bytes())
        except (OSError, ValueError) as exc:
            logger.warning("Não foi possível ler atalhos Steam em %s: %s", path, exc)
            continue
        rows = payload.get("shortcuts", payload)
        if not isinstance(rows, dict):
            continue
        for shortcut in rows.values():
            if not isinstance(shortcut, dict):
                continue
            name = str(shortcut.get("appname") or shortcut.get("AppName") or "").strip()
            if any("heroic://launch" in str(v).lower() for k, v in shortcut.items()
                   if k.lower() in ("exe", "launchoptions")):
                continue
            raw_app_id = shortcut.get("appid")
            if not name or not isinstance(raw_app_id, int):
                continue
            app_id = str(raw_app_id & 0xFFFFFFFF)
            key = (slugify_name(name), app_id)
            if not app_id.isdigit() or app_id == "0" or key in seen:
                continue
            seen.add(key)
            shortcuts.append(
                {
                    "name": name,
                    "launcher": "steam",
                    "app_id": app_id,
                    "is_non_steam": True,
                    "shortcuts_vdf_path": str(path),
                    "exe_path": str(shortcut.get("exe") or shortcut.get("Exe") or "").strip('"'),
                }
            )
    return shortcuts


def discover_steam_installed(steam_roots: list[Path] | None = None) -> list[dict]:
    """Lê `libraryfolders.vdf` e `appmanifest_*.acf` para descobrir jogos Steam instalados."""
    if steam_roots is None:
        candidates = [
            Path.home() / ".local" / "share" / "Steam",
            Path.home() / ".steam" / "steam",
            Path.home() / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        ]
        if os.name == "nt":
            candidates.append(Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Steam")
        steam_roots = [c for c in candidates if c.is_dir()]

    library_dirs: list[Path] = []
    seen_libs: set[str] = set()
    for root in steam_roots:
        for cand in (root,):
            key = str(cand.resolve())
            if key not in seen_libs:
                seen_libs.add(key)
                library_dirs.append(cand)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            text = vdf.read_text(encoding="utf-8", errors="ignore")
            for match in re.finditer(r'"path"\s+"([^"]+)"', text):
                lib = Path(match.group(1).replace("\\\\", "\\"))
                if lib.is_dir():
                    key = str(lib.resolve())
                    if key not in seen_libs:
                        seen_libs.add(key)
                        library_dirs.append(lib)

    games: list[dict] = []
    seen_appids: set[str] = set()
    for lib in library_dirs:
        steamapps = lib / "steamapps"
        if not steamapps.is_dir():
            continue
        for acf in sorted(steamapps.glob("appmanifest_*.acf")):
            text = acf.read_text(encoding="utf-8", errors="ignore")
            m_id = re.search(r'"appid"\s+"(\d+)"', text)
            m_name = re.search(r'"name"\s+"([^"]+)"', text)
            if not m_id or not m_name:
                continue
            appid = m_id.group(1)
            if appid in seen_appids:
                continue
            seen_appids.add(appid)
            name = m_name.group(1).strip()
            # Ignora runtimes Steam / Proton
            if any(
                skip in name.lower()
                for skip in ("proton ", "steam linux runtime", "steamworks common")
            ):
                continue
            compat = steamapps / "compatdata" / appid
            games.append(
                {
                    "name": name,
                    "launcher": "steam",
                    "app_id": appid,
                    "compatdata_dir": str(compat) if compat.is_dir() else "",
                }
            )
    games.extend(discover_steam_shortcuts(steam_roots=steam_roots))
    return games


def _heroic_roots(override: Path | None = None) -> list[Path]:
    if override is not None:
        return [override] if override.is_dir() else []
    home = Path.home()
    roots = [Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "heroic",
             home / ".config/heroic", home / ".var/app/com.heroicgameslauncher.hgl/config/heroic"]
    return list(dict.fromkeys(p.resolve() for p in roots if p.is_dir()))


def _heroic_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _heroic_rows(data):
    if isinstance(data, dict):
        data = data.get("installed", data)
    if isinstance(data, dict):
        return [(key, row) for key, row in data.items() if isinstance(row, dict)]
    if isinstance(data, list):
        return [("", row) for row in data if isinstance(row, dict)]
    return []


def _heroic_executable(root: Path, raw: str) -> str:
    if not raw or not root.is_absolute() or not root.is_dir() or ".." in Path(raw.replace("\\", "/")).parts:
        return ""
    try:
        exe = (root / raw.replace("\\", "/")).resolve(strict=True)
        if exe.is_relative_to(root.resolve()) and exe.is_file():
            return str(exe)
    except (OSError, ValueError, RuntimeError):
        pass
    return ""


def _heroic_status(path: Path, cfg: dict | None) -> str:
    if cfg is None or path.is_symlink() or path.parent.is_symlink():
        return "invalid"
    if not _heroic_host_accessible({"config_path": str(path)}):
        return "flatpak"
    enabled = cfg.get("autoSyncSaves")
    if enabled is None:
        settings = path.parent.parent / "config.json"
        if settings.exists():
            data = _heroic_json(settings)
            defaults = data.get("defaultSettings", {}) if isinstance(data, dict) else None
            if not isinstance(defaults, dict):
                return "invalid"
            enabled = defaults.get("autoSyncSaves")
    return "cloud" if enabled else "ready"


def discover_heroic_installed(heroic_dir: Path | None = None) -> list[dict]:
    """Read installed titles only. Library caches can label an installation, never create one."""
    games = []
    seen = set()
    for base in _heroic_roots(heroic_dir):
        for runner, rel in (
            ("legendary", "legendaryConfig/legendary/installed.json"),
            ("gog", "gog_store/installed.json"),
            ("nile", "nile_config/nile/installed.json"),
            ("nile", "nile_store/installed.json"),
            ("legendary", "installed.json"),
        ):
            library = None
            for key, item in _heroic_rows(_heroic_json(base / rel)):
                if item.get("is_dlc") or item.get("isDlc") or item.get("is_installed") is False:
                    continue
                app_id = str(item.get("app_name") or item.get("appName") or item.get("appId")
                             or item.get("id") or key).strip()
                identity = (base, runner, app_id)
                if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}", app_id) or identity in seen:
                    continue
                title = item.get("title") or item.get("name")
                if not title:
                    if library is None:
                        cache = _heroic_json(base / f"store_cache/{runner}_library.json")
                        rows = cache.get("library") if isinstance(cache, dict) else cache
                        library = {str(row.get("app_name") or row.get("id") or k): row.get("title")
                                   for k, row in _heroic_rows(rows)}
                    title = library.get(app_id)
                if not isinstance(title, str) or not title.strip():
                    continue
                install = item.get("install")
                install = install if isinstance(install, dict) else {}
                root = Path(str(item.get("install_path") or item.get("installPath")
                                or item.get("path") or install.get("install_path") or ""))
                exe = str(item.get("executable") or install.get("executable") or "")
                if root.is_absolute() and (root == Path("/") or not root.is_dir()):
                    continue
                cfg_path = base / "GamesConfig" / f"{app_id}.json"
                parsed = _heroic_wrappers(cfg_path)
                status = _heroic_status(cfg_path, parsed[1] if parsed else None)
                cfg = parsed[1] if parsed else {}
                prefix = Path(str(cfg.get("winePrefix") or ""))
                if prefix.parts[:1] == ("~",):
                    prefix = prefix.expanduser()
                seen.add(identity)
                games.append(dict(
                    name=title.strip(), launcher="heroic", app_id=app_id, runner=runner,
                    status=status, manifest=str(base / rel),
                    config_path=str(cfg_path), exe_path=_heroic_executable(root, exe),
                    install_path=str(root) if root.is_absolute() else "",
                    prefix=str(prefix) if prefix.is_absolute() and prefix != Path("/") else "",
                ))
    return games


def _heroic_install(game: PcGameEntry, installs=None) -> dict | None:
    """A Steam shortcut is an alias only if its .exe belongs to one installed Heroic game."""
    if not game.heroic and game.launcher != "heroic" and not (game.is_non_steam and game.exe_path):
        return None
    rows = discover_heroic_installed() if installs is None else installs
    if game.heroic:
        matches = [r for r in rows if all(game.heroic.get(k) == r[k]
                                          for k in ("runner", "app_id", "config_path"))]
    elif game.launcher == "heroic":
        matches = [r for r in rows if r["app_id"] == game.app_id
                   and (not game.config_path or r["config_path"] == game.config_path)]
    else:
        try:
            exe = Path(game.exe_path.strip('"')).resolve(strict=True)
        except (OSError, ValueError, RuntimeError):
            return None
        matches = [r for r in rows if r["exe_path"] == str(exe)]
        if not matches:
            # Nile and some GOG versions only record the installation directory.
            matches = [r for r in rows if r["runner"] in ("nile", "gog") and not r["exe_path"]
                       and r["install_path"] and exe.is_relative_to(Path(r["install_path"]).resolve())
                       and slugify_name(r["name"]) == game.slug]
    return matches[0] if len(matches) == 1 else None


def _heroic_sync_blocked(game: PcGameEntry, install: dict | None) -> bool:
    return install["status"] != "ready" if install else bool(game.heroic or game.launcher == "heroic")


def _heroic_catalog_names(slugs: set[str]) -> dict[str, str]:
    # Resolve punctuation and trademarks against local titles only on first import.
    catalog = default_ludusavi_manifest_path() if slugs else None
    names = {}
    if catalog:
        try:
            with catalog.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if line[0].isspace() or not line.rstrip().endswith(":"):
                        continue
                    title = _unquote_yaml_scalar(line.rstrip()[:-1])
                    key = slugify_name(title)
                    if key in slugs:
                        names[key] = title if key not in names else ""
        except OSError:
            return {}
    return names


def _heroic_missing_status(binding: dict) -> str:
    # Never treat an incomplete write, missing drive or missing cache as an uninstall.
    path = Path(binding.get("manifest", ""))
    data = _heroic_json(path)
    if isinstance(data, dict):
        data = data.get("installed", data)
    if not isinstance(data, (dict, list)):
        return "unavailable"
    for key, item in _heroic_rows(data):
        identity = item.get("app_name") or item.get("appName") or item.get("appId") or item.get("id") or key
        if str(identity) == binding.get("app_id") and item.get("is_installed") is not False:
            return "unavailable"
    return "uninstalled"


def refresh_heroic(cfg_path: Path, sync_bin: Path | None, *, import_new: bool = True) -> bool:
    """Reconcile local metadata only. Never run a backup or contact the remote here."""
    if sync_bin and (sync_bin.name != WRAPPER_MARKER or not sync_bin.is_file() or not os.access(sync_bin, os.X_OK)):
        sync_bin = None
    config = PcSyncConfig.from_file(cfg_path)
    with acquire_game_lock(config.state_dir, ".heroic-refresh", timeout_s=1):
        original = cfg_path.read_bytes() if cfg_path.exists() else None
        raw = json.loads(original) if original else config.to_dict()
        records = raw.setdefault("games", [])
        if not isinstance(records, list):
            raise ValueError("Lista de jogos inválida.")
        entries = [(PcGameEntry.from_dict(r), r) for r in records if isinstance(r, dict)]
        installs = discover_heroic_installed()
        assigned = set()
        jobs = []
        changed = False
        for game, record in entries:
            row = _heroic_install(game, installs)
            if row:
                assigned.add(row["config_path"])
                jobs.append((game, record, row))
            elif game.heroic:
                status = _heroic_missing_status(game.heroic)
                if status == "uninstalled":
                    path = Path(game.heroic.get("config_path", ""))
                    if (path.stem == game.heroic.get("app_id") and path.parent.name == "GamesConfig"
                            and path.parent.parent in _heroic_roots() and _heroic_host_accessible(game.heroic)):
                        changed |= unwrap_heroic_game_config(path)
                if game.heroic.get("status") != status or game.wrapped:
                    record["heroic"] = dict(game.heroic, status=status)
                    record["wrapped"] = False
                    changed = True

        candidates = [r for r in installs if import_new and r["config_path"] not in assigned]
        titles = _heroic_catalog_names({slugify_name(r["name"]) for r in candidates})
        for row in candidates:
            slug = slugify_name(row["name"])
            if slug == "game" and row["name"].lower() != "game":
                continue
            if sum(slugify_name(r["name"]) == slug or r["config_path"] == row["config_path"]
                   for r in installs) != 1:
                continue
            matches = [(g, rec) for g, rec in entries if g.slug == slug]
            if matches:
                if len(matches) != 1:
                    continue
                game, record = matches[0]
                if game.heroic or game.launcher != "ludusavi" or game.app_id or game.exe_path:
                    continue
            else:
                game = PcGameEntry(name=titles.get(slug) or row["name"], pre_registered=True)
                record = game.to_dict()
                records.append(record)
                entries.append((game, record))
            game.launcher = "heroic"
            record.update(launcher="heroic", app_id=row["app_id"], config_path=row["config_path"])
            jobs.append((game, record, row))
            changed = True

        for game, record, row in jobs:
            path = Path(row["config_path"])
            binding = {k: row[k] for k in ("app_id", "runner", "config_path", "manifest",
                                            "install_path", "prefix", "status")}
            if row["status"] == "invalid" and game.heroic:
                binding["prefix"] = game.heroic.get("prefix", "")
            if game.launcher == "heroic" and row["exe_path"] and game.exe_path != row["exe_path"]:
                record["exe_path"] = row["exe_path"]
                changed = True
            old_prefix = game.heroic.get("prefix")
            if old_prefix and binding["prefix"] and old_prefix != binding["prefix"] and not game.custom_save_paths:
                # Keep manual paths. Only retire save directories resolved inside the previous prefix.
                retained = [d for d in game.save_dirs if not _prefix_contains_logical_path(Path(old_prefix), d)]
                if retained != game.save_dirs:
                    record.update(save_dirs=retained, pre_registered=not retained)
            if game.heroic != binding:
                record["heroic"] = binding
                changed = True
            if row["status"] in ("invalid", "flatpak"):
                wrapped = False
            else:
                if row["status"] == "cloud" or not game.enabled or game.auto_sync_disabled:
                    changed |= unwrap_heroic_game_config(path)
                elif sync_bin and config.auto_wrap:
                    changed |= wrap_heroic_game_config(path, game_name=game.name, sync_bin=sync_bin,
                                                       app_id=row["app_id"])
                parsed = _heroic_wrappers(path)
                wrapped = bool(parsed and any(_is_heroic_wrapper(w) for w in parsed[2]))
            if game.wrapped != wrapped:
                record["wrapped"] = wrapped
                changed = True
        if changed:
            if (cfg_path.read_bytes() if cfg_path.exists() else None) != original:
                raise RuntimeError("A configuração mudou durante a importação do Heroic.")
            if not original or raw != json.loads(original):
                _atomic_write_json(cfg_path, raw)
        return changed


def discover_lutris_installed(lutris_dir: Path | None = None) -> list[dict]:
    """Lê jogos instalados do Lutris (`pga.db` e/ou `games/*.yml`)."""
    data_dir = lutris_dir or (Path.home() / ".local" / "share" / "lutris")
    cfg_dir = Path.home() / ".config" / "lutris" / "games"
    games: list[dict] = []
    seen: set[str] = set()

    db_path = data_dir / "pga.db"
    if db_path.is_file():
        try:
            conn = sqlite3.connect(str(db_path))
            rows = conn.execute(
                "SELECT id, name, slug, configpath FROM games WHERE installed = 1"
            ).fetchall()
            conn.close()
            for gid, name, slug, cfgpath in rows:
                title = str(name or "").strip()
                if not title or title.lower() in seen:
                    continue
                seen.add(title.lower())
                yml = ""
                if cfgpath:
                    cand = cfg_dir / f"{cfgpath}.yml"
                    if not cand.is_file():
                        cand = data_dir / "games" / f"{cfgpath}.yml"
                    yml = str(cand)
                games.append(
                    {
                        "name": title,
                        "launcher": "lutris",
                        "app_id": str(slug or gid),
                        "config_path": yml,
                    }
                )
        except sqlite3.Error:
            pass

    for yml_root in (cfg_dir, data_dir / "games"):
        if not yml_root.is_dir():
            continue
        for yml_file in sorted(yml_root.glob("*.yml")):
            text = yml_file.read_text(encoding="utf-8", errors="ignore")
            m_name = re.search(r"^name:\s*(.+)$", text, re.MULTILINE)
            title = m_name.group(1).strip().strip("'\"") if m_name else yml_file.stem
            if title.lower() in seen:
                continue
            seen.add(title.lower())
            games.append(
                {
                    "name": title,
                    "launcher": "lutris",
                    "app_id": yml_file.stem,
                    "config_path": str(yml_file),
                }
            )
    return games


def discover_ludusavi_games(
    ludusavi_bin: str = "ludusavi",
    *,
    runner=subprocess.run,
) -> list[dict]:
    """Executa `ludusavi backup --preview --api` e extrai jogos detectados + pastas reais de save."""
    try:
        proc = runner(
            [ludusavi_bin, "backup", "--preview", "--api"],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Não foi possível executar '%s': %s", ludusavi_bin, exc)
        return []
    if proc.returncode not in (0, 1) or not (proc.stdout or "").strip():
        return []
    try:
        payload = json.loads(proc.stdout)
    except ValueError:
        return []

    raw_games = payload.get("games") if isinstance(payload, dict) else None
    if not isinstance(raw_games, dict):
        return []

    discovered: list[dict] = []
    for name, info in sorted(raw_games.items()):
        if not isinstance(info, dict):
            continue
        files_map = info.get("files") if isinstance(info.get("files"), dict) else {}
        if not files_map:
            continue
        save_dirs: list[str] = []
        seen_dirs: set[str] = set()
        for fpath in files_map.keys():
            parent = str(Path(fpath).parent)
            if parent and parent not in seen_dirs:
                seen_dirs.add(parent)
                save_dirs.append(parent)
        discovered.append({"name": name, "save_dirs": save_dirs[:20]})
    return discovered


def default_ludusavi_config_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "ludusavi" / "config.yaml"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ludusavi" / "config.yaml"
    return Path.home() / ".config" / "ludusavi" / "config.yaml"


def ensure_ludusavi_roots(
    *,
    config_path: Path | None = None,
    steam_roots: list[Path] | None = None,
    heroic_dir: Path | None = None,
    lutris_dir: Path | None = None,
    heroic_only: bool = False,
) -> list[tuple[str, str]]:
    """Garante que Steam, Heroic (Epic/GOG/Amazon) e Lutris detectados estejam registrados em `roots:` do Ludusavi.

    Evita que jogos da Steam/Epic passem despercebidos quando o usuário nunca abriu a GUI do Ludusavi.
    """
    cfg_file = config_path or default_ludusavi_config_path()
    candidates: list[tuple[str, Path]] = []

    if heroic_only:
        steam_roots = []
    if steam_roots is not None:
        for sr in steam_roots:
            if sr.is_dir():
                candidates.append(("steam", sr))
    else:
        for sr in (
            Path.home() / ".local" / "share" / "Steam",
            Path.home() / ".steam" / "steam",
            Path.home() / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        ):
            if sr.is_dir():
                candidates.append(("steam", sr))
                # Também inclui bibliotecas Steam adicionais listadas em libraryfolders.vdf
                vdf = sr / "steamapps" / "libraryfolders.vdf"
                if vdf.is_file():
                    vtext = vdf.read_text(encoding="utf-8", errors="ignore")
                    for m in re.finditer(r'"path"\s+"([^"]+)"', vtext):
                        lib = Path(m.group(1).replace("\\\\", "\\"))
                        if lib.is_dir():
                            candidates.append(("steam", lib))
        if os.name == "nt":
            win_steam = Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Steam"
            if win_steam.is_dir():
                candidates.append(("steam", win_steam))

    candidates.extend(("heroic", hd) for hd in _heroic_roots(heroic_dir))

    if not heroic_only and lutris_dir is not None:
        if lutris_dir.is_dir():
            candidates.append(("lutris", lutris_dir))
    elif not heroic_only:
        for ld in (
            Path.home() / ".local" / "share" / "lutris",
            Path.home() / ".var" / "app" / "net.lutris.Lutris" / "data" / "lutris",
        ):
            if ld.is_dir():
                candidates.append(("lutris", ld))

    # Deduplica caminhos equivalentes (ex.: ~/.steam/steam symlink -> ~/.local/share/Steam)
    unique_candidates: list[tuple[str, str]] = []
    seen_resolved: set[str] = set()
    for store, p in candidates:
        try:
            key = str(p.resolve())
        except OSError:
            key = str(p)
        if key in seen_resolved:
            continue
        seen_resolved.add(key)
        unique_candidates.append((store, key))

    if not unique_candidates:
        return []

    text = cfg_file.read_text(encoding="utf-8", errors="ignore") if cfg_file.is_file() else ""
    existing_paths: set[str] = set()
    for m in re.finditer(r"^\s*(?:-\s+)?path:\s*([^\n]+)$", text, re.MULTILINE):
        raw_p = m.group(1).removesuffix(" # memcard-managed").strip()
        if raw_p.startswith('"'):
            try:
                raw_p = json.loads(raw_p)
            except ValueError:
                continue
        elif raw_p.startswith("'") and raw_p.endswith("'"):
            raw_p = raw_p[1:-1].replace("''", "'")
        try:
            existing_paths.add(str(Path(raw_p).expanduser().resolve()))
        except OSError:
            existing_paths.add(raw_p)

    missing = [(store, p) for store, p in unique_candidates if p not in existing_paths]
    if not missing:
        return []

    def yaml_path(value: str) -> str:
        return json.dumps(value, ensure_ascii=False) if re.search(r"[:#'\"\n\r]", value) else value

    block_lines = "".join(f"  - store: {store}\n    path: {yaml_path(p)}\n" for store, p in missing)

    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    if cfg_file.is_file():
        _backup_once(cfg_file)

    if not text.strip():
        updated = f"---\nroots:\n{block_lines}"
    elif re.search(r"^roots:\s*\[\s*\]\s*$", text, re.MULTILINE):
        updated = re.sub(r"^roots:\s*\[\s*\]\s*$", lambda _: f"roots:\n{block_lines.rstrip()}", text, count=1, flags=re.MULTILINE)
    elif re.search(r"^roots:\s*$", text, re.MULTILINE):
        updated = re.sub(r"^(roots:\s*\n)", lambda m: m.group(1) + block_lines, text, count=1, flags=re.MULTILINE)
    else:
        updated = text.rstrip("\n") + f"\nroots:\n{block_lines}"

    _atomic_write_text(cfg_file, updated)
    return missing


def scan_installed_pc_games(
    *,
    ludusavi_bin: str = "ludusavi",
    steam_roots: list[Path] | None = None,
    heroic_dir: Path | None = None,
    lutris_dir: Path | None = None,
    ludusavi_config_path: Path | None = None,
    runner=subprocess.run,
) -> list[PcGameEntry]:
    """Cruza jogos descobertos pelo Ludusavi com metadados de Steam, Heroic e Lutris."""
    if runner is subprocess.run or ludusavi_config_path is not None:
        try:
            added_roots = ensure_ludusavi_roots(
                config_path=ludusavi_config_path,
                steam_roots=steam_roots,
                heroic_dir=heroic_dir,
                lutris_dir=lutris_dir,
            )
            if added_roots:
                logger.info(
                    "Ludusavi: %d biblioteca(s) adicionada(s) automaticamente em config.yaml (%s).",
                    len(added_roots),
                    ", ".join(f"{s}:{p}" for s, p in added_roots),
                )
        except Exception as exc:
            logger.debug("Não foi possível atualizar roots do Ludusavi: %s", exc)

    ludusavi_games = discover_ludusavi_games(ludusavi_bin, runner=runner)
    steam_list = discover_steam_installed(steam_roots=steam_roots)
    heroic_list = discover_heroic_installed(heroic_dir=heroic_dir)
    lutris_list = discover_lutris_installed(lutris_dir=lutris_dir)

    launcher_index: dict[str, list[dict]] = {}
    for entry in steam_list + heroic_list + lutris_list:
        launcher_index.setdefault(slugify_name(entry["name"]), []).append(entry)

    entries: list[PcGameEntry] = []
    for lg in ludusavi_games:
        name = lg["name"]
        slug = slugify_name(name)
        exact_matches = launcher_index.get(slug, [])
        steam_matches = [
            item
            for item in exact_matches
            if item.get("launcher") == "steam" and str(item.get("app_id", "")).isdigit()
        ]
        meta = steam_matches[0] if steam_matches else (exact_matches[0] if exact_matches else None)
        if meta is None:
            # Tenta match parcial por prefixo/subconjunto de palavras
            for k, cand in launcher_index.items():
                if k in slug or slug in k:
                    # Never attach a sequel, DLC or prefix by a substring of a Heroic title.
                    meta = next((row for row in cand if row["launcher"] != "heroic"), None)
                    if meta:
                        break
        if meta and meta["launcher"] == "heroic" and len(exact_matches) > 1:
            meta = None
        app_ids = list(dict.fromkeys(str(item["app_id"]) for item in steam_matches))
        entries.append(
            PcGameEntry(
                name=name,
                launcher=meta["launcher"] if meta else "ludusavi",
                app_id=meta.get("app_id", "") if meta else "",
                save_dirs=list(lg.get("save_dirs") or []),
                config_path=meta.get("config_path", "") if meta else "",
                app_ids=app_ids,
                is_non_steam=bool(meta.get("is_non_steam", False)) if meta else False,
                shortcuts_vdf_path=str(meta.get("shortcuts_vdf_path") or "") if meta else "",
                exe_path=str(meta.get("exe_path") or "") if meta else "",
            )
        )
    for game in entries:
        match = _heroic_install(game, heroic_list)
        if match and match["prefix"]:
            prefix = Path(match["prefix"])
            game.save_dirs = [d for d in game.save_dirs if _prefix_contains_logical_path(prefix, d)]
    return entries


# ---------------------------------------------------------------------------
# Wrappers seguros para Steam (localconfig.vdf), Heroic, Lutris e Launch Options
# ---------------------------------------------------------------------------


def format_launch_option(
    game_name: str,
    *,
    sync_bin: str | Path = "~/.local/bin/memcard-pc-sync",
) -> str:
    bin_str = str(sync_bin)
    if " " in bin_str:
        bin_str = f'"{bin_str}"'
    safe_game = game_name.replace('"', '\\"')
    return f'{bin_str} --game "{safe_game}" --wrap -- %command%'


def _backup_once(path: Path) -> Path:
    bak = path.with_name(f"{path.name}.memcard.bak")
    if not bak.exists() and path.is_file():
        shutil.copy2(path, bak)
    return bak


def discover_steam_localconfigs(steam_roots: list[Path] | None = None) -> list[Path]:
    """Localiza todos os arquivos `userdata/<uid>/config/localconfig.vdf` da Steam."""
    if steam_roots is None:
        candidates = [
            Path.home() / ".local" / "share" / "Steam",
            Path.home() / ".steam" / "steam",
            Path.home() / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        ]
        if os.name == "nt":
            candidates.append(Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Steam")
        steam_roots = [c for c in candidates if c.is_dir()]

    found: list[Path] = []
    seen: set[str] = set()
    for root in steam_roots:
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for vdf in sorted(userdata.glob("*/config/localconfig.vdf")):
            if not vdf.is_file():
                continue
            key = str(vdf.resolve())
            if key not in seen:
                seen.add(key)
                found.append(vdf)
    return found


def _is_steam_running() -> bool:
    """Detecta se o cliente Steam está em execução (editar localconfig.vdf com Steam aberta é sobrescrito)."""
    if os.name == "nt":
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq steam.exe"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return "steam.exe" in (proc.stdout or "").lower()
        except Exception:
            return False
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return False
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip().lower()
            if comm in {"steam", "steamwebhelper"}:
                return True
        except OSError:
            continue
    return False


def _read_text_vdf_quoted(text: str, pos: int) -> tuple[str, int] | None:
    n = len(text)
    if pos >= n or text[pos] != '"':
        return None
    i = pos + 1
    out: list[str] = []
    while i < n:
        ch = text[i]
        i += 1
        if ch == "\\" and i < n:
            out.append(ch)
            out.append(text[i])
            i += 1
        elif ch == '"':
            return "".join(out), i
        else:
            out.append(ch)
    return None


def _skip_text_vdf_ws(text: str, pos: int) -> int:
    n = len(text)
    while pos < n and text[pos] in " \t\r\n":
        pos += 1
    return pos


def _find_matching_vdf_brace(text: str, open_brace_pos: int) -> int | None:
    n = len(text)
    if open_brace_pos >= n or text[open_brace_pos] != "{":
        return None
    depth = 1
    i = open_brace_pos + 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == '"':
            parsed = _read_text_vdf_quoted(text, i)
            if parsed is None:
                return None
            _, i = parsed
        elif ch == "{":
            depth += 1
            i += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
            i += 1
        else:
            i += 1
    return None


def _iter_vdf_children(
    text: str,
    start: int,
    end: int,
) -> list[tuple[str, str, int, int, int, int]]:
    """Itera apenas entradas diretas (depth=1) entre `start` e `end`.

    Retorna tuplas `(kind, key, val_start, val_end, line_start, entry_end)` onde:
    - `kind == "string"`: `text[val_start:val_end]` é o valor cru (com escapes VDF).
    - `kind == "block"`: `text[val_start:val_end]` é o corpo dentro de `{ ... }`.
    """
    entries: list[tuple[str, str, int, int, int, int]] = []
    i = _skip_text_vdf_ws(text, start)
    while i < end:
        if text[i] == "}":
            break
        if text[i] != '"':
            i += 1
            continue
        key_start = i
        parsed_key = _read_text_vdf_quoted(text, i)
        if parsed_key is None:
            break
        key, after_key = parsed_key
        j = _skip_text_vdf_ws(text, after_key)
        if j >= end:
            break
        if text[j] == '"':
            val_start = j + 1
            parsed_val = _read_text_vdf_quoted(text, j)
            if parsed_val is None:
                break
            _, after_val = parsed_val
            val_end = after_val - 1
            line_start = key_start
            while line_start > start and text[line_start - 1] in " \t":
                line_start -= 1
            entries.append(("string", key, val_start, val_end, line_start, after_val))
            i = _skip_text_vdf_ws(text, after_val)
        elif text[j] == "{":
            close_pos = _find_matching_vdf_brace(text, j)
            if close_pos is None or close_pos > end:
                break
            line_start = key_start
            while line_start > start and text[line_start - 1] in " \t":
                line_start -= 1
            entries.append(("block", key, j + 1, close_pos, line_start, close_pos + 1))
            i = _skip_text_vdf_ws(text, close_pos + 1)
        else:
            i = _skip_text_vdf_ws(text, j + 1)
    return entries


def _find_vdf_child_block(text: str, start: int, end: int, target_key: str) -> tuple[int, int] | None:
    target_low = target_key.lower()
    for kind, key, val_start, val_end, _ls, _ee in _iter_vdf_children(text, start, end):
        if kind == "block" and key.lower() == target_low:
            return val_start, val_end
    return None


def _find_top_level_vdf_key(
    text: str, start: int, end: int, target_key: str
) -> tuple[int, int, int, int] | None:
    """Retorna `(val_start, val_end, line_start, entry_end)` para uma chave string no nível raiz do bloco."""
    target_low = target_key.lower()
    for kind, key, val_start, val_end, line_start, entry_end in _iter_vdf_children(
        text, start, end
    ):
        if kind == "string" and key.lower() == target_low:
            return val_start, val_end, line_start, entry_end
    return None


def _find_vdf_app_block(text: str, app_id: str) -> tuple[int, int] | None:
    """Encontra `(inicio_body, fim_body)` do bloco `<app_id>` dentro da hierarquia `apps` da Steam."""
    n = len(text)
    # 1) Caminho canônico UserLocalConfigStore -> Software -> Valve -> Steam -> apps -> <app_id>
    store = _find_vdf_child_block(text, 0, n, "UserLocalConfigStore")
    if store is not None:
        cur: tuple[int, int] | None = store
        for part in ("Software", "Valve", "Steam", "apps"):
            if cur is None:
                break
            cur = _find_vdf_child_block(text, cur[0], cur[1], part)
        if cur is not None:
            found = _find_vdf_child_block(text, cur[0], cur[1], app_id)
            if found is not None:
                return found

    # 2) Fallback: bloco top-level "apps" -> <app_id> (usado em fixtures reduzidas)
    apps_block = _find_vdf_child_block(text, 0, n, "apps")
    if apps_block is not None:
        found = _find_vdf_child_block(text, apps_block[0], apps_block[1], app_id)
        if found is not None:
            return found

    # 3) Fallback: bloco top-level "<app_id>"
    return _find_vdf_child_block(text, 0, n, app_id)


def _strip_memcard_wrapper_value(raw_val: str, *, escaped_quotes: bool) -> str:
    """Remove o segmento `memcard-pc-sync ... --wrap -- %command%` preservando argumentos do usuário."""
    if WRAPPER_MARKER not in raw_val:
        return raw_val
    quote = r'\\"' if escaped_quotes else r'"'
    pat = re.compile(
        rf'(?:{quote}[^"\r\n]*memcard-pc-sync[^"\r\n]*{quote}|[^\s]*memcard-pc-sync[^\s]*)'
        rf'\s+--game\s+(?:{quote}(?:\\.|.)*?{quote}|\S+)\s+--wrap\s+--\s+%command%'
    )
    new_val, count = pat.subn("%command%", raw_val, count=1)
    if count == 0:
        # Formato legado/inesperado contendo memcard-pc-sync
        return ""
    cleaned = new_val.strip()
    if cleaned == "%command%":
        return ""
    return cleaned


def _replace_memcard_wrapper_value(
    existing: str, launch_opt: str, *, escaped_quotes: bool
) -> str:
    """Substitui o wrapper MemCard antigo/efêmero preservando prefixo (ex.: MANGOHUD=1) e sufixo."""
    quote = r'\\"' if escaped_quotes else r'"'
    pat = re.compile(
        rf'(?:{quote}[^"\r\n]*memcard-pc-sync[^"\r\n]*{quote}|[^\s]*memcard-pc-sync[^\s]*)'
        rf'\s+--game\s+(?:{quote}(?:\\.|.)*?{quote}|\S+)\s+--wrap\s+--\s+%command%'
    )
    updated, count = pat.subn(lambda _m: launch_opt, existing, count=1)
    if count > 0:
        return updated
    suffix = ""
    if "%command%" in existing:
        tail = existing.split("%command%", 1)[1]
        if tail.strip():
            suffix = tail
    return f"{launch_opt}{suffix}"


def _atomic_write_text(path: Path, text: str) -> None:
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)


def _steam_app_has_memcard_wrapper(
    localconfig_vdf: Path,
    app_id: str,
    *,
    expected_sync_bin: Path | None = None,
) -> bool:
    if not localconfig_vdf.is_file():
        return False
    try:
        text = localconfig_vdf.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    span = _find_vdf_app_block(text, app_id)
    if span is None:
        return False
    lo_entry = _find_top_level_vdf_key(text, span[0], span[1], "LaunchOptions")
    if lo_entry is None:
        return False
    lo = text[lo_entry[0] : lo_entry[1]]
    if WRAPPER_MARKER not in lo or "/.mount_" in lo:
        return False
    if expected_sync_bin is not None and str(expected_sync_bin) not in lo:
        return False
    return True


def wrap_steam_launch_options(
    localconfig_vdf: Path,
    *,
    app_id: str,
    game_name: str,
    sync_bin: Path,
) -> bool:
    """Injeta LaunchOptions do MemCard no nível raiz de `app_id` em `localconfig.vdf` (idempotente + backup `.memcard.bak`)."""
    if not localconfig_vdf.is_file() or not app_id.isdigit():
        return False
    text = localconfig_vdf.read_text(encoding="utf-8", errors="ignore")
    span = _find_vdf_app_block(text, app_id)
    if span is None:
        return False
    body_start, body_end = span
    sync_bin_str = str(sync_bin)
    launch_opt = format_launch_option(game_name, sync_bin=sync_bin).replace('"', '\\"')

    lo_entry = _find_top_level_vdf_key(text, body_start, body_end, "LaunchOptions")
    if lo_entry is not None:
        val_start, val_end, _line_start, _entry_end = lo_entry
        existing = text[val_start:val_end]
        if WRAPPER_MARKER in existing:
            if sync_bin_str in existing and "/.mount_" not in existing:
                return False
            new_val = _replace_memcard_wrapper_value(
                existing, launch_opt, escaped_quotes=True
            )
        elif existing.strip() and "%command%" in existing:
            new_val = existing.replace("%command%", launch_opt, 1)
        elif existing.strip() and "STEAM_COMPAT_DATA_PATH=" in existing:
            new_val = f"{existing.strip()} {launch_opt}"
        elif existing.strip():
            new_val = f"{launch_opt} {existing.strip()}"
        else:
            new_val = launch_opt
        if new_val == existing:
            return False
        updated = text[:val_start] + new_val + text[val_end:]
    else:
        body = text[body_start:body_end]
        m_indent = re.search(r"\r?\n([ \t]+)\"", body)
        indent = m_indent.group(1) if m_indent else "\t\t\t\t\t\t"
        new_body = f'\n{indent}"LaunchOptions"\t\t"{launch_opt}"' + body
        updated = text[:body_start] + new_body + text[body_end:]

    _backup_once(localconfig_vdf)
    _atomic_write_text(localconfig_vdf, updated)
    return True


def unwrap_steam_launch_options(localconfig_vdf: Path, *, app_id: str) -> bool:
    """Remove o wrapper MemCard de `LaunchOptions` para `app_id` em `localconfig.vdf`."""
    if not localconfig_vdf.is_file() or not app_id.isdigit():
        return False
    text = localconfig_vdf.read_text(encoding="utf-8", errors="ignore")
    span = _find_vdf_app_block(text, app_id)
    if span is None:
        return False
    body_start, body_end = span
    lo_entry = _find_top_level_vdf_key(text, body_start, body_end, "LaunchOptions")
    if lo_entry is None:
        return False
    val_start, val_end, line_start, entry_end = lo_entry
    existing = text[val_start:val_end]
    if WRAPPER_MARKER not in existing:
        return False
    cleaned = _strip_memcard_wrapper_value(existing, escaped_quotes=True)
    if cleaned:
        updated = text[:val_start] + cleaned + text[val_end:]
    else:
        # Remove a linha inteira de LaunchOptions (e eventual quebra de linha precedente)
        rm_start = line_start
        if rm_start >= 2 and text[rm_start - 2 : rm_start] == "\r\n":
            rm_start -= 2
        elif rm_start >= 1 and text[rm_start - 1] == "\n":
            rm_start -= 1
        updated = text[:rm_start] + text[entry_end:]
    if updated == text:
        return False
    _backup_once(localconfig_vdf)
    _atomic_write_text(localconfig_vdf, updated)
    return True


def _heroic_wrappers(game_json: Path):
    if game_json.is_symlink() or game_json.parent.is_symlink() or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}", game_json.stem):
        return None
    data = _heroic_json(game_json) if game_json.exists() else {game_json.stem: {}}
    cfg = data.get(game_json.stem) if isinstance(data, dict) else None
    if not isinstance(cfg, dict):
        return None
    wrappers = cfg.get("wrapperOptions", [])
    if not isinstance(wrappers, list) or not all(isinstance(w, dict) for w in wrappers):
        return None
    return data, cfg, wrappers


def _is_heroic_wrapper(row: dict) -> bool:
    return Path(str(row.get("exe", ""))).name == WRAPPER_MARKER


def wrap_heroic_game_config(
    game_json: Path,
    *,
    game_name: str,
    sync_bin: Path,
    app_id: str = "",
) -> bool:
    """Install an outer wrapper around Heroic's authenticated command, never its .exe."""
    parsed = _heroic_wrappers(game_json)
    if parsed is None or (app_id and app_id != game_json.stem):
        return False
    data, cfg, wrappers = parsed
    if _heroic_status(game_json, cfg) != "ready":
        return False
    # Heroic parses these arguments with shlex. Avoid shell interpolation and
    # keep the title a single token even with launchers that split on spaces.
    managed = {"exe": str(sync_bin),
               "args": f"--game={slugify_name(game_name)} --heroic-session={game_json.stem} --wrap --"}
    updated = [managed, *(w for w in wrappers if not _is_heroic_wrapper(w))]
    if updated == wrappers:
        return False
    return _save_heroic_wrappers(game_json, data, updated)


def _save_heroic_wrappers(game_json: Path, data: dict, updated: list[dict]) -> bool:
    # Heroic can save settings concurrently, including its own cloud switch.
    current = _heroic_wrappers(game_json)
    if current is None or current[0] != data:
        raise RuntimeError("O Heroic alterou as configurações durante a atualização.")
    _backup_once(game_json)
    data[game_json.stem]["wrapperOptions"] = updated
    _atomic_write_json(game_json, data)
    return True


def unwrap_heroic_game_config(game_json: Path) -> bool:
    parsed = _heroic_wrappers(game_json)
    if parsed is None:
        return False
    data, cfg, wrappers = parsed
    updated = [w for w in wrappers if not _is_heroic_wrapper(w)]
    if updated == wrappers:
        return False
    return _save_heroic_wrappers(game_json, data, updated)


def wrap_lutris_game_config(
    game_yml: Path,
    *,
    game_name: str,
    sync_bin: Path,
) -> bool:
    """Injeta `prefix_command` no YAML de jogo do Lutris (idempotente + backup)."""
    if not game_yml.is_file():
        return False
    text = game_yml.read_text(encoding="utf-8", errors="ignore")
    if WRAPPER_MARKER in text:
        return False
    safe_game = game_name.replace('"', '\\"')
    prefix_cmd = f'{sync_bin} --game "{safe_game}" --wrap --'
    _backup_once(game_yml)
    if re.search(r"^system:\s*$", text, re.MULTILINE):
        updated = re.sub(
            r"^(system:\s*)$",
            rf'\1\n  prefix_command: \'{prefix_cmd}\'',
            text,
            count=1,
            flags=re.MULTILINE,
        )
    else:
        updated = text.rstrip("\n") + f"\nsystem:\n  prefix_command: '{prefix_cmd}'\n"
    game_yml.write_text(updated, encoding="utf-8")
    return True


def unwrap_lutris_game_config(game_yml: Path) -> bool:
    if not game_yml.is_file():
        return False
    text = game_yml.read_text(encoding="utf-8", errors="ignore")
    if WRAPPER_MARKER not in text:
        return False
    updated = re.sub(
        r"\n?[ \t]*prefix_command:\s*['\"]?[^\n]*memcard-pc-sync[^\n]*['\"]?",
        "",
        text,
    )
    if updated == text:
        return False
    game_yml.write_text(updated, encoding="utf-8")
    return True


_DESKTOP_STOPWORDS = frozenset(
    {
        "the",
        "of",
        "and",
        "for",
        "in",
        "to",
        "on",
        "at",
        "by",
        "with",
        "from",
        "bros",
        "edition",
        "remastered",
        "definitive",
        "complete",
        "collection",
        "deluxe",
        "ultimate",
        "goty",
        "game",
        "play",
        "linux",
        "windows",
        "native",
        "recomp",
        "port",
        "appimage",
        "flatpak",
        "demo",
        "beta",
    }
)
_GENERIC_SAVE_DIR_NAMES = frozenset(
    {
        "save",
        "saves",
        "savedata",
        "saved",
        "savegames",
        "profile",
        "profiles",
        "user",
        "users",
        "data",
        "config",
        "local",
        "share",
        "games",
        "documents",
        "home",
        "app",
        "var",
        "opt",
        "srv",
        "bin",
        "steam",
        "steamapps",
        "compatdata",
        "pfx",
        "drive_c",
        "appdata",
        "roaming",
        "locallow",
        "my games",
        "default",
        "slot",
        "slots",
        "storage",
    }
)
_ROMAN_SEQUEL_MAP = {
    "ii": "2",
    "iii": "3",
    "iv": "4",
    "vi": "6",
    "vii": "7",
    "viii": "8",
    "ix": "9",
    "xi": "11",
    "xii": "12",
}
_DESKTOP_EXEC_WRAPPERS = frozenset(
    {"env", "gamemoderun", "mangohud", "prime-run", "gamescope", "nohup"}
)


def _compact_alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _tokenize_game_words(text: str) -> list[str]:
    """Extrai palavras significativas (minúsculas) suportando CamelCase e pontuação."""
    if not text:
        return []
    # Separa CamelCase (ex.: "SuperWonders" -> "Super Wonders")
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    raw_tokens = re.findall(r"[a-z0-9]+", spaced.lower())
    seen: list[str] = []
    for tok in raw_tokens:
        if len(tok) < 4 or tok in _DESKTOP_STOPWORDS or tok.isdigit():
            continue
        if tok not in seen:
            seen.append(tok)
    return seen


def _extract_sequel_markers(text: str) -> set[str]:
    """Extrai números e algarismos romanos de sequência para impedir troca entre sequências (ex.: 1 vs 2 vs 64)."""
    if not text:
        return set()
    # Remove anos (1980-2039) e sufixos técnicos comuns (x64, win64, 32bit, 64bit)
    cleaned = re.sub(r"\b(?:19[89]\d|20[0-3]\d)\b", " ", text.lower())
    cleaned = re.sub(r"\b(?:x64|x86|win64|win32|64bit|32bit|3d)\b", " ", cleaned)
    markers: set[str] = set()
    for tok in re.findall(r"[a-z]+|\d+", cleaned):
        if tok.isdigit():
            val = str(int(tok))
            if val != "0":
                markers.add(val)
        elif tok in _ROMAN_SEQUEL_MAP:
            markers.add(_ROMAN_SEQUEL_MAP[tok])
    return markers


def _parse_desktop_main_section(text: str) -> dict[str, str]:
    """Lê chaves relevantes apenas da seção `[Desktop Entry]`."""
    in_main = False
    data: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            in_main = line == "[Desktop Entry]"
            continue
        if not in_main or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key in {"Type", "Name", "Exec", "Categories", "NoDisplay", "Hidden"} and key not in data:
            data[key] = val.strip()
    return data


def _extract_desktop_exec_binary(exec_val: str) -> str:
    """Extrai o executável real da linha `Exec=` pulando `env`, variáveis e wrappers como `gamemoderun`."""
    try:
        parts = shlex.split(exec_val)
    except ValueError:
        parts = exec_val.split()
    for part in parts:
        if "=" in part and not part.startswith(("/", ".", "~")):
            continue
        base = Path(part).name.lower()
        if base in _DESKTOP_EXEC_WRAPPERS:
            continue
        return part
    return ""


def _extract_specific_save_roots(save_dirs: list[str] | tuple[str, ...]) -> tuple[list[Path], list[str]]:
    """Retorna `(diretórios_raiz_do_app, nomes_específicos_compactos)` derivados dos `save_dirs`."""
    roots: list[Path] = []
    names: list[str] = []
    home_resolved = Path.home().resolve()
    for raw in save_dirs or ():
        if not raw:
            continue
        p = _expand_path(raw)
        for cand in (p, *p.parents):
            try:
                resolved = cand.resolve()
            except OSError:
                resolved = cand
            if resolved == home_resolved or resolved == resolved.parent:
                break
            low_name = cand.name.lower().lstrip(".")
            if not low_name or low_name in _GENERIC_SAVE_DIR_NAMES or len(low_name) < 4:
                continue
            if re.fullmatch(r"[0-9a-f]{8,}", low_name):
                continue
            if resolved not in roots:
                roots.append(resolved)
            compact = _compact_alnum(low_name)
            if len(compact) >= 5 and compact not in names:
                names.append(compact)
            break
    return roots, names


def _score_desktop_entry_for_game(
    game_name: str,
    save_dirs: list[str] | tuple[str, ...],
    desk_path: Path,
    desk_name: str,
    desk_exec: str,
    categories: str,
) -> tuple[float, bool]:
    """Calcula `(pontuação, is_exact)` com guardas rígidas contra falsos positivos.

    Retorna `(0.0, False)` quando não há confiança segura para envolver o atalho.
    """
    target_slug = slugify_name(game_name)
    desk_slug = slugify_name(desk_name)
    if not target_slug or not desk_slug:
        return 0.0, False

    # Tier 1: correspondência exata de nome ou subtítulo entre parênteses específico (ex.: "(Ship of Harkinian)")
    if desk_slug == target_slug:
        return 100.0, True

    for paren in re.findall(r"\(([^)]{5,})\)", game_name):
        sub_slug = slugify_name(paren)
        sub_tokens = _tokenize_game_words(paren)
        if sub_slug and len(sub_slug) >= 6 and len(sub_tokens) >= 2 and desk_slug == sub_slug:
            return 95.0, True

    # Guarda de sequência/número: nunca cruza jogos com números conflitantes (ex.: "Mario 64" vs "Mario Wonder")
    game_nums = _extract_sequel_markers(game_name)
    desk_nums = _extract_sequel_markers(desk_name)
    if game_nums != desk_nums:
        return 0.0, False

    binary = _extract_desktop_exec_binary(desk_exec)
    bin_stem = re.sub(r"\.appimage$", "", Path(binary).name, flags=re.IGNORECASE) if binary else ""
    desk_compact = _compact_alnum(desk_name)
    exec_compact = _compact_alnum(f"{desk_path.stem} {bin_stem}")

    # Tier 2: prova estrutural por caminho de pasta / pasta do save
    save_roots, save_app_names = _extract_specific_save_roots(save_dirs)
    if binary and save_roots:
        try:
            bin_resolved = _expand_path(binary).resolve()
        except OSError:
            bin_resolved = None
        if bin_resolved is not None:
            for root in save_roots:
                if bin_resolved == root or root in bin_resolved.parents:
                    return 85.0, False

    for app_compact in save_app_names:
        if app_compact == desk_compact or (bin_stem and app_compact == _compact_alnum(bin_stem)):
            return 75.0, False

    # Tier 3: match conservador para abreviações/nomes compostos (ex.: "SuperWonders" -> "Super Mario Bros. Wonder")
    # Se Categories estiver preenchido, exige que seja um jogo (evita envolver utilitários/apps do sistema)
    if categories:
        cat_tokens = {c.strip().lower() for c in categories.split(";") if c.strip()}
        if "game" not in cat_tokens:
            return 0.0, False

    game_tokens = _tokenize_game_words(game_name)
    if len(game_tokens) < 2 or len(desk_compact) < 6:
        return 0.0, False

    matched_tokens = [tok for tok in game_tokens if tok in desk_compact]
    if len(matched_tokens) < 2:
        # Tenta também combinando com o nome do binário se o Name= for muito curto, mas exige >= 2 tokens
        combined_compact = f"{desk_compact}{exec_compact}"
        matched_tokens = [tok for tok in game_tokens if tok in combined_compact]
        if len(matched_tokens) < 2:
            return 0.0, False
        target_len = max(len(desk_compact), 1)
    else:
        target_len = len(desk_compact)

    # Precisão: os tokens do jogo precisam explicar >= 65% do Name= do .desktop
    # ("SuperWonders" = 12 chars, "super"(5) + "wonder"(6) = 11/12 = 91.7% -> OK;
    #  "Super Mario Odyssey" vs "Super Mario Bros. Wonder" = 10/17 = 58.8% -> REJEITADO)
    covered_chars = sum(len(tok) for tok in matched_tokens)
    coverage = min(covered_chars / target_len, 1.0)
    if coverage < 0.65:
        return 0.0, False

    # Verifica também que não haja palavras extras totalmente estranhas no Name=
    desk_words = _tokenize_game_words(desk_name)
    if desk_words:
        unmatched_desk_words = [
            w for w in desk_words
            if not any(tok in w or w in tok for tok in game_tokens)
        ]
        if unmatched_desk_words:
            return 0.0, False

    score = 50.0 + min(len(matched_tokens) * 5.0, 15.0) + (coverage * 10.0)
    return score, False


def _iter_wrappable_desktop_entries(
    desktop_dirs: tuple[Path, ...] | None = None,
) -> list[tuple[Path, str, dict[str, str]]]:
    """Lista arquivos `.desktop` locais elegíveis (não envolvidos e não-launcher)."""
    dirs = desktop_dirs or (Path.home() / ".local" / "share" / "applications",)
    entries: list[tuple[Path, str, dict[str, str]]] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for desk in sorted(d.glob("*.desktop")):
            if desk.name.endswith(".memcard.bak"):
                continue
            try:
                text = desk.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if WRAPPER_MARKER in text or "memcard-switch-sync" in text:
                continue
            meta = _parse_desktop_main_section(text)
            if meta.get("Type", "Application").lower() != "application":
                continue
            if meta.get("NoDisplay", "").lower() == "true" or meta.get("Hidden", "").lower() == "true":
                continue
            desk_name = meta.get("Name", "")
            exec_val = meta.get("Exec", "")
            if not desk_name or not exec_val:
                continue
            # Não envolve atalhos que chamam Steam/Heroic/Lutris (eles usam wrapper nativo)
            if any(k in exec_val.lower() for k in ("steam://", "heroic://", "lutris:", "com.valvesoftware.steam")):
                continue
            entries.append((desk, text, meta))
    return entries


def find_safe_pc_desktop_matches(
    games: list[PcGameEntry],
    *,
    desktop_dirs: tuple[Path, ...] | None = None,
) -> dict[str, tuple[Path, str, str]]:
    """Resolve correspondências seguras 1-para-1 entre jogos standalone e arquivos `.desktop`.

    Rejeita empates ou conflitos entre dois jogos disputando o mesmo `.desktop`.
    Retorna `{game.name: (desk_path, raw_text, exec_val)}`.
    """
    if os.name == "nt" or not games:
        return {}
    entries = _iter_wrappable_desktop_entries(desktop_dirs=desktop_dirs)
    if not entries:
        return {}

    # 1) Pontua todos os pares (jogo, .desktop) para detectar conflitos globais
    per_game_scored: dict[str, list[tuple[float, bool, Path, str, str]]] = {}
    desktop_all_matches: dict[Path, list[tuple[str, float, bool]]] = {}
    for g in games:
        scored: list[tuple[float, bool, Path, str, str]] = []
        for desk, text, meta in entries:
            score, is_exact = _score_desktop_entry_for_game(
                g.name,
                g.save_dirs,
                desk,
                meta["Name"],
                meta["Exec"],
                meta.get("Categories", ""),
            )
            if score > 0.0:
                scored.append((score, is_exact, desk, text, meta["Exec"]))
                desktop_all_matches.setdefault(desk, []).append((g.name, score, is_exact))
        if scored:
            scored.sort(key=lambda item: item[0], reverse=True)
            per_game_scored[g.name] = scored

    # Identifica atalhos ambíguos: qualquer .desktop que pontua para 2+ jogos sem um único vencedor exato
    ambiguous_desktops: set[Path] = set()
    for desk, matches_for_desk in desktop_all_matches.items():
        if len(matches_for_desk) <= 1:
            continue
        exact_ones = [m for m in matches_for_desk if m[2]]
        if len(exact_ones) != 1:
            ambiguous_desktops.add(desk)
            logger.warning(
                "Atalho .desktop '%s' é ambíguo entre %s — ignorando wrapper automático por segurança.",
                desk.name,
                ", ".join(m[0] for m in matches_for_desk),
            )

    # 2) Para cada jogo, seleciona o melhor candidato sem empate e sem ambiguidade global
    per_game_best: dict[str, tuple[float, bool, Path, str, str]] = {}
    for g_name, scored in per_game_scored.items():
        top = scored[0]
        if top[2] in ambiguous_desktops:
            continue
        if len(scored) > 1 and not top[1] and (top[0] - scored[1][0]) < 15.0:
            logger.warning(
                "Atalho .desktop ambíguo para '%s' (%s vs %s) — ignorando wrapper automático por segurança.",
                g_name,
                top[2].name,
                scored[1][2].name,
            )
            continue
        per_game_best[g_name] = top

    # 3) Garante 1-para-1 final
    by_desktop: dict[Path, list[tuple[str, float, bool, str, str]]] = {}
    for g_name, (score, is_exact, desk, text, exec_val) in per_game_best.items():
        by_desktop.setdefault(desk, []).append((g_name, score, is_exact, text, exec_val))

    resolved: dict[str, tuple[Path, str, str]] = {}
    for desk, claimants in by_desktop.items():
        if len(claimants) == 1:
            g_name, _score, _exact, text, exec_val = claimants[0]
            resolved[g_name] = (desk, text, exec_val)
            continue
        exact_claimants = [c for c in claimants if c[2]]
        if len(exact_claimants) == 1:
            g_name, _score, _exact, text, exec_val = exact_claimants[0]
            resolved[g_name] = (desk, text, exec_val)
            continue
    return resolved


def _apply_wrap_to_desktop_file(desk: Path, text: str, game_name: str, sync_bin: Path) -> bool:
    """Reescreve apenas a linha `Exec=` dentro de `[Desktop Entry]` com backup `.memcard.bak`."""
    safe_game = game_name.replace('"', '\\"')
    lines = text.splitlines(keepends=True)
    in_main = False
    replaced = False
    out_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            in_main = stripped == "[Desktop Entry]"
        elif in_main and not replaced and stripped.startswith("Exec="):
            exec_val = stripped.split("=", 1)[1].strip()
            eol = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
            out_lines.append(f'Exec={sync_bin} --game "{safe_game}" --wrap -- {exec_val}{eol}')
            replaced = True
            continue
        out_lines.append(line)
    if not replaced:
        return False
    _backup_once(desk)
    desk.write_text("".join(out_lines), encoding="utf-8")
    return True


def wrap_pc_desktop_entry(
    game_name: str,
    *,
    sync_bin: Path,
    desktop_dirs: tuple[Path, ...] | None = None,
    save_dirs: list[str] | tuple[str, ...] | None = None,
) -> bool:
    """Envolve atalho `.desktop` local em `~/.local/share/applications/` para jogos standalone de PC."""
    if os.name == "nt":
        return False
    game = PcGameEntry(name=game_name, save_dirs=list(save_dirs or ()))
    matches = find_safe_pc_desktop_matches([game], desktop_dirs=desktop_dirs)
    match = matches.get(game_name)
    if not match:
        return False
    desk, text, _exec_val = match
    return _apply_wrap_to_desktop_file(desk, text, game_name, sync_bin)


def _desktop_wrapper_matches_game(text: str, game_name: str) -> bool:
    safe_name = game_name.replace('"', '\\"')
    return f'--game "{safe_name}"' in text


def unwrap_pc_desktop_entries(
    desktop_dirs: tuple[Path, ...] | None = None,
    *,
    game_names: set[str] | None = None,
) -> int:
    """Reverte atalhos `.desktop` MemCard, opcionalmente limitados a jogos escolhidos."""
    if os.name == "nt":
        return 0
    dirs = desktop_dirs or (Path.home() / ".local" / "share" / "applications",)
    count = 0
    for d in dirs:
        if not d.is_dir():
            continue
        for desk in sorted(d.glob("*.desktop")):
            try:
                text = desk.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if WRAPPER_MARKER not in text:
                continue
            if game_names and not any(_desktop_wrapper_matches_game(text, name) for name in game_names):
                continue
            bak = desk.with_name(f"{desk.name}.memcard.bak")

            if bak.is_file():
                shutil.copy2(bak, desk)
                count += 1
                continue
            updated = re.sub(
                r'^(Exec=)[^\n]*memcard-pc-sync[^\n]*--\s+',
                r"\1",
                text,
                flags=re.MULTILINE,
            )
            if updated != text:
                desk.write_text(updated, encoding="utf-8")
                count += 1
    return count


def apply_wrappers_to_games(
    games: list[PcGameEntry],
    *,
    sync_bin: Path,
    steam_roots: list[Path] | None = None,
    desktop_dirs: tuple[Path, ...] | None = None,
    check_steam_running: bool = True,
    dry_run: bool = False,
) -> tuple[int, bool]:
    """Aplica automaticamente wrappers Steam Cloud em todos os jogos descobertos (Steam nativo em localconfig.vdf, Non-Steam/SRM em shortcuts.vdf, Heroic/Epic, Lutris e .desktop).

    Retorna `(quantidade_aplicada, steam_pendente_porque_esta_aberta)`.
    """
    persistent_sync_bin = resolve_persistent_sync_bin(sync_bin) or sync_bin
    changed = 0
    steam_pending = False
    steam_vdfs: list[Path] | None = None
    shortcut_vdfs: list[Path] | None = None
    shortcut_app_ids_map: dict[str, list[Path]] | None = None
    shortcut_by_exe: dict[str, tuple[str, Path]] = {}
    shortcut_by_slug: dict[str, tuple[str, Path]] = {}
    steam_running: bool | None = None
    standalone_candidates: list[PcGameEntry] = []

    def _get_shortcut_map() -> dict[str, list[Path]]:
        nonlocal shortcut_vdfs, shortcut_app_ids_map
        if shortcut_app_ids_map is not None:
            return shortcut_app_ids_map
        shortcut_vdfs = discover_steam_shortcuts_files(steam_roots=steam_roots)
        mapping: dict[str, list[Path]] = {}
        for sp in shortcut_vdfs:
            try:
                root = _parse_steam_binary_vdf_typed(sp.read_bytes())
                if root and root[0][1] == 0:
                    for _idx, kind, val in root[0][2]:  # type: ignore[index,union-attr]
                        if kind == 0 and isinstance(val, list):
                            aid = _shortcut_entry_app_id(val)
                            if aid:
                                mapping.setdefault(aid, []).append(sp)
                                for k, tk, tv in val:
                                    if tk != 1:
                                        continue
                                    kl = k.lower()
                                    if kl == "exe":
                                        exe_norm = str(tv).strip().strip('"').strip().lower()
                                        if exe_norm:
                                            shortcut_by_exe.setdefault(exe_norm, (aid, sp))
                                    elif kl == "appname":
                                        nm_slug = slugify_name(str(tv))
                                        if nm_slug:
                                            shortcut_by_slug.setdefault(nm_slug, (aid, sp))
            except (OSError, ValueError):
                continue
        shortcut_app_ids_map = mapping
        return mapping

    heroic_installs = discover_heroic_installed()
    for g in games:
        if not g.enabled or g.auto_sync_disabled:
            continue
        heroic = _heroic_install(g, heroic_installs)
        if (g.heroic and not heroic) or (heroic and heroic["status"] != "ready"):
            continue
        if g.launcher == "steam" and g.is_non_steam and not dry_run:
            if heroic and _heroic_host_accessible(heroic):
                if wrap_heroic_game_config(Path(heroic["config_path"]), game_name=g.name,
                                           sync_bin=persistent_sync_bin, app_id=heroic["app_id"]):
                    changed += 1
        if g.launcher == "steam" and (g.app_id or g.app_ids):
            app_ids = list(dict.fromkeys([g.app_id, *g.app_ids]))
            app_ids = [app_id for app_id in app_ids if app_id.isdigit()]
            if not app_ids:
                continue
            if steam_running is None:
                steam_running = _is_steam_running() if check_steam_running else False
            if steam_vdfs is None:
                steam_vdfs = discover_steam_localconfigs(steam_roots=steam_roots)
            sc_map = _get_shortcut_map()
            if g.is_non_steam and not any(aid in sc_map for aid in app_ids):
                relinked: tuple[str, Path] | None = None
                exe_norm = g.exe_path.strip().strip('"').strip().lower() if g.exe_path else ""
                if exe_norm:
                    relinked = shortcut_by_exe.get(exe_norm)
                if relinked is None:
                    nm_slug = slugify_name(g.name)
                    if nm_slug:
                        relinked = shortcut_by_slug.get(nm_slug)
                if relinked is not None:
                    live_aid, live_sp = relinked
                    app_ids = [live_aid, *[aid for aid in app_ids if aid != live_aid]]
                    g.app_id = live_aid
                    if live_aid not in g.app_ids:
                        g.app_ids = [live_aid, *g.app_ids]
                    g.shortcuts_vdf_path = str(live_sp)
            if steam_running:
                all_verified = True
                for app_id in app_ids:
                    sc_targets = list(sc_map.get(app_id, []))
                    if g.shortcuts_vdf_path:
                        gp = Path(g.shortcuts_vdf_path)
                        if gp.is_file() and gp not in sc_targets:
                            sc_targets.append(gp)
                    if g.is_non_steam or sc_targets:
                        if not sc_targets or not any(
                            _steam_shortcut_has_memcard_wrapper(
                                sp, app_id, expected_sync_bin=persistent_sync_bin
                            )
                            for sp in sc_targets
                        ):
                            all_verified = False
                            break
                    elif not any(
                        _steam_app_has_memcard_wrapper(
                            vdf, app_id, expected_sync_bin=persistent_sync_bin
                        )
                        for vdf in steam_vdfs
                    ):
                        all_verified = False
                        break
                if not all_verified:
                    steam_pending = True
                continue
            applied_here = False
            wrapped_app_ids: set[str] = set()
            matched_live_ids: set[str] = set()
            for app_id in app_ids:
                sc_targets = list(sc_map.get(app_id, []))
                if app_id in sc_map:
                    matched_live_ids.add(app_id)
                if g.shortcuts_vdf_path:
                    gp = Path(g.shortcuts_vdf_path)
                    if gp.is_file() and gp not in sc_targets:
                        sc_targets.append(gp)
                if g.is_non_steam or sc_targets:
                    g.is_non_steam = True
                    for sc_path in sc_targets:
                        if dry_run:
                            continue
                        if wrap_steam_shortcut_launch_options(
                            sc_path, app_id=app_id, game_name=g.name, sync_bin=persistent_sync_bin
                        ):
                            applied_here = True
                            wrapped_app_ids.add(app_id)
                            g.shortcuts_vdf_path = str(sc_path)
                        elif _steam_shortcut_has_memcard_wrapper(
                            sc_path, app_id, expected_sync_bin=persistent_sync_bin
                        ):
                            wrapped_app_ids.add(app_id)
                            g.shortcuts_vdf_path = str(sc_path)
                    # Limpa eventual LaunchOptions órfão gravado por versões antigas em localconfig.vdf
                    if not dry_run:
                        for vdf in steam_vdfs:
                            unwrap_steam_launch_options(vdf, app_id=app_id)
                else:
                    for vdf in steam_vdfs:
                        if dry_run:
                            continue
                        if wrap_steam_launch_options(
                            vdf, app_id=app_id, game_name=g.name, sync_bin=persistent_sync_bin
                        ):
                            applied_here = True
                            wrapped_app_ids.add(app_id)
                        elif _steam_app_has_memcard_wrapper(
                            vdf, app_id, expected_sync_bin=persistent_sync_bin
                        ):
                            wrapped_app_ids.add(app_id)
            if applied_here:
                changed += 1
            if not dry_run:
                if g.is_non_steam:
                    g.wrapped = bool(matched_live_ids) and matched_live_ids.issubset(wrapped_app_ids)
                else:
                    g.wrapped = len(wrapped_app_ids) == len(app_ids)
        elif g.launcher == "heroic" and g.config_path:
            if not dry_run and _heroic_host_accessible({"config_path": g.config_path}):
                path = Path(g.config_path)
                if wrap_heroic_game_config(path, game_name=g.name, sync_bin=persistent_sync_bin, app_id=g.app_id):
                    changed += 1
                parsed = _heroic_wrappers(path)
                g.wrapped = bool(parsed and any(_is_heroic_wrapper(w) for w in parsed[2]))
        elif g.launcher == "lutris" and g.config_path:
            if not dry_run and wrap_lutris_game_config(
                Path(g.config_path), game_name=g.name, sync_bin=persistent_sync_bin
            ):
                g.wrapped = True
                changed += 1
        elif not g.wrapped:
            standalone_candidates.append(g)

    if standalone_candidates and not dry_run:
        desktop_matches = find_safe_pc_desktop_matches(
            standalone_candidates, desktop_dirs=desktop_dirs
        )
        for g in standalone_candidates:
            match = desktop_matches.get(g.name)
            if match and _apply_wrap_to_desktop_file(match[0], match[1], g.name, persistent_sync_bin):
                g.wrapped = True
                changed += 1
    return changed, steam_pending


def remove_wrappers_from_games(
    games: list[PcGameEntry],
    *,
    steam_roots: list[Path] | None = None,
    desktop_dirs: tuple[Path, ...] | None = None,
    desktop_game_names: set[str] | None = None,
) -> int:
    """Remove wrappers MemCard de Steam (`localconfig.vdf` e `shortcuts.vdf`), Heroic (Epic/GOG/Amazon), Lutris e atalhos `.desktop`."""
    changed = 0
    steam_vdfs = discover_steam_localconfigs(steam_roots=steam_roots)
    shortcut_vdfs = discover_steam_shortcuts_files(steam_roots=steam_roots)
    for g in games:
        if g.launcher == "steam" and (g.app_id or g.app_ids):
            heroic = _heroic_install(g)
            removed_any = bool(heroic and unwrap_heroic_game_config(Path(heroic["config_path"])))
            app_ids = list(dict.fromkeys([g.app_id, *g.app_ids]))
            sc_targets = list(shortcut_vdfs)
            if g.shortcuts_vdf_path:
                gp = Path(g.shortcuts_vdf_path)
                if gp.is_file() and gp not in sc_targets:
                    sc_targets.append(gp)
            for app_id in app_ids:
                if not app_id.isdigit():
                    continue
                for vdf in steam_vdfs:
                    if unwrap_steam_launch_options(vdf, app_id=app_id):
                        removed_any = True
                for sc_path in sc_targets:
                    if unwrap_steam_shortcut_launch_options(sc_path, app_id=app_id):
                        removed_any = True
            if removed_any or g.wrapped:
                g.wrapped = False
                if removed_any:
                    changed += 1
        elif g.launcher == "heroic" and g.config_path:
            if unwrap_heroic_game_config(Path(g.config_path)):
                g.wrapped = False
                changed += 1
        elif g.launcher == "lutris" and g.config_path:
            if unwrap_lutris_game_config(Path(g.config_path)):
                g.wrapped = False
                changed += 1
    changed += unwrap_pc_desktop_entries(
        desktop_dirs=desktop_dirs,
        game_names=desktop_game_names,
    )
    return changed


# ---------------------------------------------------------------------------
# Backends rclone + Ludusavi
# ---------------------------------------------------------------------------


class LudusaviRunner:
    def __init__(self, binary: str = "ludusavi"):
        self.binary = binary

    def backup(self, game_name: str, dest_root: Path, *, heroic: dict | None = None) -> None:
        dest_root.mkdir(parents=True, exist_ok=True)
        cmd = [self.binary]
        if heroic and default_ludusavi_manifest_path():
            # An offline manifest update must never turn existing progress into an empty scan.
            cmd.append("--no-manifest-update")
        cmd.extend(["backup", "--force", "--path", str(dest_root)])
        if heroic and heroic.get("prefix"):
            base = Path(heroic["prefix"])
            for prefix in (base / "pfx", base):
                if (prefix / "drive_c").is_dir():
                    cmd.extend(["--wine-prefix", str(prefix)])
                    break
        proc = subprocess.run(
            [*cmd, game_name],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"ludusavi backup falhou ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
            )

    def restore(self, game_name: str, src_root: Path) -> None:
        proc = subprocess.run(
            [self.binary, "restore", "--force", "--path", str(src_root), game_name],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"ludusavi restore falhou ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}"
            )


def _is_missing_remote_dir_error(err_text: str, *, allow_bad_request: bool = False) -> bool:
    """Identifica erro de pasta remota ausente (e 400 Bad Request apenas para aliases não sanitizados)."""
    err = (err_text or "").lower()
    if "directory not found" in err or "not found" in err or "404" in err:
        return True
    if allow_bad_request and (
        "400 bad request" in err
        or "bad request" in err
        or "invalid path" in err
        or "illegal" in err
    ):
        return True
    return False


class RclonePcBackend:
    """Backend WebDAV via `rclone` para a pasta `/pc/` do MemCard."""

    def __init__(self, remote: str, rclone_bin: str = "rclone"):
        self.remote = remote.rstrip("/")
        self.rclone_bin = rclone_bin
        self._http_probe_loaded = False
        self._http_base_url: str | None = None
        self._http_auth_header: str | None = None
        self.last_pulled_archive: str | None = None

    def _remote_path(self, rel: str) -> str:
        clean = rel.lstrip("/")
        if self.remote.endswith(":"):
            return f"{self.remote}{clean}"
        return f"{self.remote}/{clean}"

    def _list_game_archives(self, game_name: str) -> list[str]:
        remote_dir = self._remote_path(game_name).rstrip("/") + "/"
        proc = subprocess.run(
            [self.rclone_bin, "lsf", "--files-only", remote_dir],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if proc.returncode != 0:
            err = proc.stderr or proc.stdout or ""
            is_unsanitized = game_name != _ludusavi_safe_dir_name(game_name)
            if _is_missing_remote_dir_error(err, allow_bad_request=is_unsanitized):
                return []
            raise ConnectionError(err.strip() or "Falha ao listar ZIPs PC")
        return [
            name.strip()
            for name in proc.stdout.splitlines()
            if _pc_archive_datetime(name.strip(), game_name) is not None
        ]

    def _latest_game_archive(self, game_name: str) -> str | None:
        archives = self._list_game_archives(game_name)
        if not archives:
            return None
        return max(
            archives,
            key=lambda name: _pc_archive_datetime(name, game_name) or (datetime.min, 0),
        )

    def _download_game_archive(self, game_name: str, archive_name: str, dest: Path) -> None:
        remote_file = self._remote_path(f"{game_name}/{archive_name}")
        proc = subprocess.run(
            [self.rclone_bin, "copyto", remote_file, str(dest)],
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
        if proc.returncode != 0:
            raise ConnectionError((proc.stderr or proc.stdout).strip() or "Falha ao baixar ZIP PC")

    def _init_http_probe(self) -> None:
        if self._http_probe_loaded:
            return
        self._http_probe_loaded = True
        remote_name, _, subpath = self.remote.partition(":")
        if not remote_name:
            return
        try:
            proc = subprocess.run(
                [self.rclone_bin, "config", "dump"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            if proc.returncode != 0:
                return
            dump = json.loads(proc.stdout or "{}")
            cfg = dump.get(remote_name) if isinstance(dump, dict) else None
            if not isinstance(cfg, dict) or str(cfg.get("type") or "").lower() != "webdav":
                return
            url = str(cfg.get("url") or "").strip().rstrip("/")
            if subpath.strip("/"):
                url = f"{url}/{subpath.strip('/')}"
            user = str(cfg.get("user") or "").strip()
            obscured = str(cfg.get("pass") or "").strip()
            raw_pass = ""
            if obscured:
                rev = subprocess.run(
                    [self.rclone_bin, "reveal", obscured],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5,
                )
                if rev.returncode == 0:
                    raw_pass = rev.stdout.rstrip("\r\n")
            self._http_base_url = url
            if user and raw_pass:
                tok = base64.b64encode(f"{user}:{raw_pass}".encode("utf-8")).decode("ascii")
                self._http_auth_header = f"Basic {tok}"
        except Exception:
            self._http_base_url = None
            self._http_auth_header = None

    def stat_root_file(self, rel_name: str) -> str | None:
        self._init_http_probe()
        if not self._http_base_url:
            return None
        if sys.platform.startswith("linux") and rel_name == f"{REMOTE_AGENT_DIR}/version.json":
            try:
                if __package__:
                    from .memcard_sets.probe import marker as probe_marker
                else:
                    from memcard_sets.probe import marker as probe_marker
                return probe_marker(self._http_base_url, rel_name, self._http_auth_header)
            except (ImportError, FileNotFoundError):
                pass  # Standalone agent or no system curl.
        import urllib.request

        url = f"{self._http_base_url}/{urllib.parse.quote(rel_name.lstrip('/'))}"
        req = urllib.request.Request(url, method="HEAD")
        if self._http_auth_header:
            req.add_header("Authorization", self._http_auth_header)
        try:
            with urllib.request.urlopen(req, timeout=4) as resp:
                etag = (resp.headers.get("ETag") or "").strip()
                last_mod = (resp.headers.get("Last-Modified") or "").strip()
                length = (resp.headers.get("Content-Length") or "").strip()
                marker = f"{etag}|{last_mod}|{length}"
                return marker if marker != "||" else None
        except urllib.error.HTTPError as exc:
            return "" if exc.code == 404 else None
        except Exception:
            return None

    def _archive_revision(self, folder: str, name: str) -> str | None:
        rel = f"{folder}/{name}"
        if Path(self.remote).is_absolute():
            try:
                st = Path(self.remote, rel).stat()
            except OSError:
                return None
            return f"{self.remote}/{rel}|{st.st_dev}:{st.st_ino}:{st.st_ctime_ns}:{st.st_mtime_ns}:{st.st_size}"
        marker = self.stat_root_file(rel)
        # Modification time and size alone can match a different archive.
        if not marker or not marker.startswith('"') or not self._http_base_url:
            return None
        identity = f"{self._http_base_url}/{rel}|{marker}"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def compare_archive(
        self, folder: str, dest: Path, local_hash: str, gstate: dict,
    ) -> str:
        """Only reuse bytes previously hashed while the same strong revision was current."""
        self.last_pulled_archive = None
        name = self._latest_game_archive(folder)
        if not name:
            if self._pull_legacy_dir(folder, dest):
                return hash_ludusavi_game_dir(dest)
            return ""
        name = _validate_archive_filename(name)
        before = self._archive_revision(folder, name)
        cache = gstate.get("verified_archive")
        if (local_hash and before and isinstance(cache, dict)
                and cache.get("hash") == local_hash == gstate.get("last_synced_hash")
                and cache.get("revision") == before):
            self.last_pulled_archive = name
            return local_hash
        self.pull_game_dir(folder, dest, archive_name=name)
        remote_hash = hash_ludusavi_game_dir(dest)
        if before:
            if self._archive_revision(folder, name) != before:
                raise ConnectionError("O arquivo remoto mudou durante a leitura. Tente novamente.")
            # Mobile layout validation must run before accepting a new checkpoint.
            if not name.lower().startswith("android - "):
                gstate["verified_archive"] = {"revision": before, "hash": remote_hash}
        return remote_hash

    def pull_game_dir(
        self,
        game_name: str,
        dest_dir: Path,
        *,
        archive_name: str | None = None,
    ) -> bool:
        dest_dir.mkdir(parents=True, exist_ok=True)
        self.last_pulled_archive = None
        archive_name = archive_name or self._latest_game_archive(game_name)
        if archive_name:
            clean_name = _validate_archive_filename(archive_name)
            with tempfile.TemporaryDirectory(prefix="memcard-pc-archive-") as tmpdir:
                archive_path = Path(tmpdir) / clean_name
                self._download_game_archive(game_name, clean_name, archive_path)
                extract_game_zip(archive_path, dest_dir)
            self.last_pulled_archive = clean_name
            return True

        return self._pull_legacy_dir(game_name, dest_dir)

    def _pull_legacy_dir(self, game_name: str, dest_dir: Path) -> bool:
        dest_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self.rclone_bin, "sync", self._remote_path(game_name), str(dest_dir)],
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
        if proc.returncode == 0:
            # A read must never publish or delete files. Migration is explicit.
            if any(p.is_file() and p.suffix.lower() == ".zip" for p in dest_dir.iterdir()):
                raise IncompatibleSaveError("ZIP desconhecido na pasta PC. Arquivos preservados.")
            return bool(hash_ludusavi_game_dir(dest_dir))
        err = proc.stderr or proc.stdout or ""
        is_unsanitized = game_name != _ludusavi_safe_dir_name(game_name)
        if _is_missing_remote_dir_error(err, allow_bad_request=is_unsanitized):
            return False
        raise ConnectionError(err.strip() or "Falha rclone pull")

    def push_game_dir(self, src_dir: Path, game_name: str) -> None:
        archives = set(self._list_game_archives(game_name))
        sequence = 0
        archive_name = _pc_archive_name(game_name, sequence=sequence)
        while archive_name in archives:
            sequence += 1
            archive_name = _pc_archive_name(game_name, sequence=sequence)

        with tempfile.TemporaryDirectory(prefix="memcard-pc-upload-") as tmpdir:
            archive_path = Path(tmpdir) / archive_name
            pack_dir_to_zip(src_dir, archive_path)
            proc = subprocess.run(
                [
                    self.rclone_bin,
                    "copyto",
                    "--ignore-times",
                    str(archive_path),
                    self._remote_path(f"{game_name}/{archive_name}"),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
            if proc.returncode != 0:
                raise ConnectionError((proc.stderr or proc.stdout).strip() or "Falha rclone push ZIP")

            verify_path = Path(tmpdir) / f"verify-{archive_name}"
            self._download_game_archive(game_name, archive_name, verify_path)
            extract_path = Path(tmpdir) / "verified"
            extract_game_zip(verify_path, extract_path)
            if hash_ludusavi_game_dir(extract_path) != hash_ludusavi_game_dir(src_dir):
                raise IOError("Falha na validação do ZIP enviado; arquivos remotos antigos foram mantidos.")

    def upload_root_file(self, src: Path, rel_name: str) -> None:
        proc = subprocess.run(
            [self.rclone_bin, "copyto", "--ignore-times", str(src), self._remote_path(rel_name)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if proc.returncode != 0:
            raise ConnectionError((proc.stderr or proc.stdout).strip() or "Falha upload_root_file")

    def download_root_file(self, rel_name: str, dest: Path) -> bool:
        dest.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self.rclone_bin, "copyto", self._remote_path(rel_name), str(dest)],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        return proc.returncode == 0 and dest.is_file()


# ---------------------------------------------------------------------------
# Motor de sincronização bidirecional + conflitos + telemetria
# ---------------------------------------------------------------------------


def _load_state(state_dir: Path, *, strict: bool = False) -> dict:
    try:
        data = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.setdefault("games", {}), dict):
            raise ValueError("Estrutura inválida em state.json")
        return data
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        if strict:
            raise
    return {"games": {}}


@contextmanager
def _locked_game_state(state_dir: Path, state: dict, slug: str, dry_run: bool):
    # Read the base after the previous owner has published its result. Keep the
    # cross-game lock short, even on slow network transfers.
    with acquire_game_lock(state_dir, slug):
        disk = _load_state(state_dir, strict=True)
        current = disk["games"].get(slug, state.get("games", {}).get(slug, {}))
        if not isinstance(current, dict):
            raise ValueError(f"Estado inválido em state.json para {slug}")
        updated = current.copy()
        yield updated
        if dry_run:
            return
        if updated != current:
            with acquire_game_lock(state_dir, ".state"):
                latest = _load_state(state_dir, strict=True)
                latest["games"][slug] = updated
                _save_state(state_dir, latest)
        state.setdefault("games", {})[slug] = updated


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _save_state(state_dir: Path, state: dict) -> None:
    _atomic_write_json(state_dir / "state.json", state)


def _publish_pc_conflict(
    backend,
    game: PcGameEntry,
    *,
    config: PcSyncConfig,
    local_dir: Path,
    local_hash: str,
    remote_hash: str,
    dry_run: bool = False,
) -> None:
    if dry_run or not hasattr(backend, "upload_root_file"):
        return
    device_id = get_client_device_id(config.device_id)
    hostname = (_hostname() or device_id).strip()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    pc_zip = f"CONFLICT-{game.slug}-{device_id}-{stamp}.zip"
    descriptor = {
        "slug": game.slug,
        "game": game.name,
        "pc_folder": game.name,
        "device_id": device_id,
        "hostname": hostname,
        "local_hash": local_hash,
        "remote_hash": remote_hash,
        "pc_conflict_zip": pc_zip,
        "detected_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-pc-conf-") as tmpdir:
            zip_out = Path(tmpdir) / pc_zip
            pack_dir_to_zip(local_dir, zip_out)
            backend.upload_root_file(zip_out, f"{REMOTE_CONFLICTS_DIR}/{pc_zip}")

            json_out = Path(tmpdir) / f"{game.slug}.json"
            json_out.write_text(
                json.dumps(descriptor, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            backend.upload_root_file(json_out, f"{REMOTE_CONFLICTS_DIR}/{game.slug}.json")
    except Exception as exc:
        logger.debug("[%s] Falha ao publicar conflito PC: %s", game.name, exc)


def _check_panel_pc_resolution(backend, game: PcGameEntry, gstate: dict) -> tuple[str, str] | None:
    if not hasattr(backend, "download_root_file"):
        return None
    rel = f"{REMOTE_CONFLICTS_DIR}/{game.slug}.resolved.json"
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-pc-res-") as tmpdir:
            tmp_f = Path(tmpdir) / "resolved.json"
            if not backend.download_root_file(rel, tmp_f):
                return None
            data = json.loads(tmp_f.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    side = str(data.get("chosen_side") or "").strip().lower()
    resolved_at = str(data.get("resolved_at") or "").strip()
    if side not in {"remote", "local"} or not resolved_at:
        return None
    if resolved_at == str(gstate.get("last_conflict_resolved_at") or ""):
        return None
    return side, resolved_at


def _parse_iso_timestamp(raw: str) -> float | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _check_panel_pc_deletion(backend, game: PcGameEntry, gstate: dict) -> dict | None:
    if not hasattr(backend, "download_root_file"):
        return None
    rel = f"{REMOTE_DELETED_DIR}/{game.slug}.json"
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-pc-del-") as tmpdir:
            tmp_f = Path(tmpdir) / "deleted.json"
            if not backend.download_root_file(rel, tmp_f):
                return None
            data = json.loads(tmp_f.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    deleted_at = str(data.get("deleted_at") or "").strip()
    if not deleted_at:
        return None
    last_deleted = str(gstate.get("last_deleted_at") or "").strip()
    if deleted_at == last_deleted:
        return None
    del_ts = _parse_iso_timestamp(deleted_at)
    last_ts = _parse_iso_timestamp(last_deleted)
    if del_ts is not None and last_ts is not None and del_ts <= last_ts:
        return None
    return data


def _is_safe_pc_purge_target(target: Path, allowed_roots: list[Path]) -> bool:
    if target.is_symlink() or not target.is_file():
        return False
    try:
        resolved = target.resolve()
    except OSError:
        return False
    home = Path.home().resolve()
    if resolved == Path("/") or resolved == home:
        return False
    for root in allowed_roots:
        try:
            root_resolved = root.resolve()
        except OSError:
            continue
        if root_resolved == Path("/"):
            continue
        try:
            resolved.relative_to(root_resolved)
            return True
        except ValueError:
            continue
    return False


def _purge_pc_files_from_stage(
    game: PcGameEntry,
    config: PcSyncConfig,
    local_game_dir: Path | None,
    *,
    dry_run: bool = False,
) -> tuple[int, int]:
    allowed_roots: list[Path] = [Path.home()]
    for raw in game.save_dirs:
        if raw:
            allowed_roots.append(Path(raw))
    compat_roots = _discover_steam_compatdata_user_roots(game)
    allowed_roots.extend(compat_roots)

    targets: dict[str, Path] = {}
    if local_game_dir is not None and local_game_dir.is_dir():
        for logical, _staged in _iter_ludusavi_stage_files(local_game_dir):
            if not logical.startswith("/"):
                continue
            cand = Path(logical)
            targets[str(cand)] = cand
            split = _split_prefix_relative(logical)
            if split and split[0] == "windows_user":
                rel_tail = split[2]
                for croot in compat_roots:
                    alt = croot / rel_tail
                    targets[str(alt)] = alt

    files_removed = 0
    for cand in targets.values():
        if not _is_safe_pc_purge_target(cand, allowed_roots):
            continue
        if not dry_run:
            try:
                cand.unlink(missing_ok=True)
                files_removed += 1
            except OSError:
                continue
        else:
            files_removed += 1

    safety_removed = 0
    safety_dir = config.state_dir / "safety"
    if safety_dir.is_dir():
        for zpath in sorted(safety_dir.glob(f"{game.slug}-*.zip")):
            if zpath.is_symlink() or not zpath.is_file():
                continue
            if not dry_run:
                try:
                    zpath.unlink(missing_ok=True)
                    safety_removed += 1
                except OSError:
                    continue
            else:
                safety_removed += 1
    return files_removed, safety_removed


def purge_local_pc_game_saves(
    game: PcGameEntry,
    *,
    config: PcSyncConfig,
    ludusavi: LudusaviRunner,
    state: dict,
    deleted_at: str = "",
    purge_files: bool = True,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Limpa estado local de sincronização e opcionalmente apaga saves locais do jogo via Ludusavi."""
    files_removed = 0
    safety_removed = 0
    with _locked_game_state(config.state_dir, state, game.slug, dry_run) as gstate:
        if purge_files:
            with tempfile.TemporaryDirectory(prefix=f"memcard-pc-purge-{game.slug}-") as tmpdir:
                stage_root = Path(tmpdir) / "local"
                local_game_dir: Path | None = None
                try:
                    ludusavi.backup(game.name, stage_root)
                    local_game_dir = _resolve_staged_game_dir(stage_root, game.name)
                except Exception as exc:
                    logger.debug("[%s] Falha ao listar saves locais via Ludusavi: %s", game.name, exc)
                files_removed, safety_removed = _purge_pc_files_from_stage(
                    game, config, local_game_dir, dry_run=dry_run
                )
        gstate.pop("last_synced_hash", None)
        gstate["last_deleted_at"] = deleted_at or datetime.now(timezone.utc).isoformat()
    return files_removed, safety_removed


def _publish_converged_pc_resolution(
    backend,
    game: PcGameEntry,
    *,
    local_hash: str,
    remote_hash: str,
) -> bool:
    """Fecha um conflito antigo somente quando os hashes locais e remotos voltaram a coincidir."""
    if not local_hash or local_hash != remote_hash:
        return False
    if not hasattr(backend, "download_root_file") or not hasattr(backend, "upload_root_file"):
        return False

    pending_rel = f"{REMOTE_CONFLICTS_DIR}/{game.slug}.json"
    resolved_rel = f"{REMOTE_CONFLICTS_DIR}/{game.slug}.resolved.json"
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-pc-converged-") as tmpdir:
            tmp_root = Path(tmpdir)
            resolved_path = tmp_root / "resolved.json"
            if backend.download_root_file(resolved_rel, resolved_path):
                return False

            pending_path = tmp_root / "pending.json"
            if not backend.download_root_file(pending_rel, pending_path):
                return False
            descriptor = json.loads(pending_path.read_text(encoding="utf-8"))
            if not isinstance(descriptor, dict):
                return False
            if (
                str(descriptor.get("slug") or "").strip() != game.slug
                or str(descriptor.get("pc_folder") or descriptor.get("game") or "")
                .strip()
                .casefold()
                != game.name.casefold()
            ):
                logger.warning("[%s] Ignorando descritor de conflito com identidade divergente.", game.name)
                return False

            resolved_path.write_text(
                json.dumps(
                    {
                        "slug": game.slug,
                        "pc_folder": str(descriptor.get("pc_folder") or game.name),
                        "chosen_side": "remote",
                        "resolution_reason": "converged",
                        "resolved_at": datetime.now(timezone.utc).isoformat(),
                    },
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            backend.upload_root_file(resolved_path, resolved_rel)
            logger.info("[%s] Conflito antigo marcado como resolvido: saves local e remoto coincidem.", game.name)
            return True
    except Exception as exc:
        logger.warning("[%s] Não foi possível publicar resolução do conflito convergente: %s", game.name, exc)
        return False


def _find_config_game(games: list[PcGameEntry], query: str) -> PcGameEntry | None:
    """Resolve `--game` aceitando diferenças entre `:`, `_`, `-`, espaços e tags de release."""
    clean = (query or "").strip()
    if not clean:
        return None
    cf = clean.casefold()
    for g in games:
        if g.name.strip().casefold() == cf:
            return g
    q_slug = slugify_name(clean)
    for g in games:
        if slugify_name(g.name) == q_slug:
            return g
    q_safe = _ludusavi_safe_dir_name(clean).casefold()
    for g in games:
        if _ludusavi_safe_dir_name(g.name).casefold() == q_safe:
            return g
    q_canon = canonical_game_key(clean)
    if q_canon:
        for g in games:
            if canonical_game_key(g.name) == q_canon:
                return g
    return None


def _ludusavi_safe_dir_name(game_name: str) -> str:
    """Nome da subpasta que o Ludusavi grava em disco (substitui caracteres inválidos como `:` por `_`)."""
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", (game_name or "").strip())
    return cleaned.rstrip(" .") or "game"


def _resolve_staged_game_dir(stage_root: Path, game_name: str) -> Path:
    """Localiza a subpasta real criada pelo Ludusavi (ex.: `Shovel Knight_ Treasure Trove` para `Shovel Knight: Treasure Trove`)."""
    direct = stage_root / game_name
    if direct.is_dir():
        return direct
    safe = stage_root / _ludusavi_safe_dir_name(game_name)
    if safe.is_dir():
        return safe
    if stage_root.is_dir():
        subdirs = [p for p in sorted(stage_root.iterdir()) if p.is_dir()]
        if len(subdirs) == 1:
            return subdirs[0]
    return safe


def _validate_archive_filename(archive_name: str) -> str:
    """Valida nome simples de arquivo `.zip` (sem diretórios, traversal ou flags)."""
    clean = (archive_name or "").strip()
    if not clean:
        raise ValueError("Nome do arquivo ZIP não pode ser vazio.")
    if len(clean) > 255:
        raise ValueError("Nome do arquivo ZIP excede o limite de 255 caracteres.")
    if clean.startswith("-"):
        raise ValueError("Nome do arquivo ZIP não pode iniciar com '-'.")
    if "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError(f"Nome do arquivo ZIP inválido: {archive_name!r}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in clean):
        raise ValueError("Nome do arquivo ZIP contém caracteres de controle inválidos.")
    if not clean.lower().endswith(".zip"):
        raise ValueError("O arquivo informado deve terminar com .zip.")
    return clean


def _split_prefix_relative(path_str: str) -> tuple[str, str, str] | None:
    """Normaliza um caminho de save em `(kind, prefix_root, rel_under_prefix)` para remapeamento cross-prefix."""
    norm = (path_str or "").replace("\\", "/").rstrip("/")
    if not norm:
        return None
    m = re.match(r"^(.*?/drive_c/users/[^/]+)/(.+)$", norm, flags=re.IGNORECASE)
    if m:
        return ("windows_user", m.group(1), m.group(2))
    m = re.match(r"^([A-Za-z]:/Users/[^/]+)/(.+)$", norm, flags=re.IGNORECASE)
    if m:
        return ("windows_user", m.group(1), m.group(2))
    m = re.match(r"^(.*?/drive_c/ProgramData)/(.+)$", norm, flags=re.IGNORECASE)
    if m:
        return ("windows_programdata", m.group(1), m.group(2))
    m = re.match(r"^([A-Za-z]:/ProgramData)/(.+)$", norm, flags=re.IGNORECASE)
    if m:
        return ("windows_programdata", m.group(1), m.group(2))
    if "/drive_c/" not in norm.lower():
        m = re.match(r"^(/home/[^/]+)/(.+)$", norm)
        if m:
            return ("linux_home", m.group(1), m.group(2))
    return None


def _iter_ludusavi_stage_files(game_dir: Path) -> list[tuple[str, Path]]:
    """Lista `(caminho_lógico_absoluto, arquivo_no_stage)` de um diretório Ludusavi extraído."""
    if not game_dir.is_dir():
        return []
    entries: list[tuple[str, Path]] = []
    for p in sorted(game_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(game_dir).as_posix()
        name_low = p.name.lower()
        if (
            name_low == "mapping.yaml"
            or name_low.startswith(".memcard-")
            or _is_ignored_backup_path(rel)
        ):
            continue
        parts = PurePosixPath(rel).parts
        if len(parts) < 2 or not parts[0].lower().startswith("drive-"):
            continue
        drive_token = parts[0]
        drive_suffix = drive_token[len("drive-") :]
        tail = "/".join(parts[1:])
        if drive_suffix == "0":
            logical = f"/{tail}"
        elif len(drive_suffix) == 1 and drive_suffix.isalpha():
            logical = f"{drive_suffix.upper()}:/{tail}"
        else:
            continue
        entries.append((logical, p))
    return entries


def _resolve_case_insensitive_path(base_dir: Path, rel_parts: tuple[str, ...]) -> Path:
    """Resolve `rel_parts` dentro de `base_dir` reaproveitando casing existente sem permitir traversal/symlinks."""
    base_resolved = base_dir.resolve()
    current = base_dir
    for part in rel_parts:
        if (
            not part
            or part in {".", ".."}
            or "/" in part
            or "\\" in part
            or ":" in part
        ):
            raise ValueError(f"Segmento de caminho inválido na restauração: {part!r}")
        chosen = part
        if current.is_dir():
            exact = current / part
            if exact.exists() or exact.is_symlink():
                chosen = part
            else:
                part_low = part.casefold()
                try:
                    for entry in current.iterdir():
                        if entry.name.casefold() == part_low:
                            chosen = entry.name
                            break
                except OSError:
                    pass
        candidate = current / chosen
        if candidate.is_symlink():
            raise ValueError(f"Link simbólico não permitido no destino de restauração: {candidate}")
        current = candidate
    resolved = current.resolve()
    try:
        resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(f"Caminho fora do diretório permitido na restauração: {current}") from exc
    return current


def _atomic_copy_file(src: Path, dest: Path, allowed_root: Path) -> None:
    """Copia `src` para `dest` atomicamente, validando contenção dentro de `allowed_root`."""
    root_resolved = allowed_root.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    parent_resolved = dest.parent.resolve()
    try:
        parent_resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"Diretório destino fora do prefixo permitido: {dest.parent}") from exc
    if dest.is_symlink():
        raise ValueError(f"Link simbólico não permitido no destino: {dest}")
    fd, tmp_name = tempfile.mkstemp(prefix=".memcard-rst-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with src.open("rb") as in_fh, os.fdopen(fd, "wb") as out_fh:
            shutil.copyfileobj(in_fh, out_fh)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _discover_steam_library_roots(steam_roots: list[Path] | None = None) -> list[Path]:
    """Localiza raízes Steam e bibliotecas adicionais declaradas em `libraryfolders.vdf`."""
    if steam_roots is None:
        home = Path.home()
        candidates = [
            home / ".local" / "share" / "Steam",
            home / ".steam" / "steam",
            home / ".steam" / "root",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
        ]
        steam_roots = [c for c in candidates if c.is_dir()]

    found: list[Path] = []
    seen: set[str] = set()

    def _add(path: Path) -> None:
        if not path.is_dir():
            return
        try:
            key = str(path.resolve()).casefold()
        except OSError:
            key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            found.append(path)

    for sr in steam_roots:
        _add(sr)
        vdf = sr / "steamapps" / "libraryfolders.vdf"
        if not vdf.is_file():
            continue
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            lib_path = Path(match.group(1).replace("\\\\", "/"))
            _add(lib_path)
    return found


def _check_proton_dll_dir(dll_dir: Path, required_dlls: tuple[str, ...]) -> tuple[bool, str]:
    """Valida DLLs essenciais do Proton/Wine em `system32/` ou `syswow64/`."""
    for dll_name in required_dlls:
        dll_path = dll_dir / dll_name
        if dll_path.is_symlink():
            if not dll_path.exists():
                return False, f"symlink quebrado em {dll_dir.name}/{dll_name}"
            try:
                if dll_path.stat().st_size == 0:
                    return False, f"destino com 0 bytes em {dll_dir.name}/{dll_name}"
            except OSError as exc:
                return False, f"erro ao acessar {dll_dir.name}/{dll_name}: {exc}"
        elif dll_path.is_file():
            try:
                if dll_path.stat().st_size == 0:
                    return False, f"{dll_dir.name}/{dll_name} tem 0 bytes"
            except OSError as exc:
                return False, f"erro ao ler {dll_dir.name}/{dll_name}: {exc}"
        else:
            return False, f"{dll_dir.name}/{dll_name} ausente"
    return True, "ok"


def inspect_proton_prefix_health(compat_dir: Path) -> tuple[bool, str]:
    """Inspeciona integridade básica de um prefixo Proton (`compatdata/<id>`).

    Prefixos ainda não inicializados (`pfx/drive_c/windows/system32` ausente) retornam saudável.
    """
    windows_dir = compat_dir / "pfx" / "drive_c" / "windows"
    system32 = windows_dir / "system32"
    if not system32.is_dir():
        return True, "uninitialized"
    ok, reason = _check_proton_dll_dir(system32, ("kernel32.dll", "ntdll.dll"))
    if not ok:
        return False, reason
    syswow64 = windows_dir / "syswow64"
    if syswow64.is_dir():
        ok, reason = _check_proton_dll_dir(syswow64, ("kernel32.dll",))
        if not ok:
            return False, reason
    return True, "ok"


def inspect_proton_tool_health(tool_dir: Path) -> tuple[bool, str]:
    """Inspeciona o `default_pfx` de uma instalação Proton para detectar DLLs 0-byte ou links quebrados."""
    windows_dir = tool_dir / "files" / "share" / "default_pfx" / "drive_c" / "windows"
    system32 = windows_dir / "system32"
    if not system32.is_dir():
        return True, "no_default_pfx"
    ok, reason = _check_proton_dll_dir(system32, ("kernel32.dll", "ntdll.dll"))
    if not ok:
        return False, f"default_pfx corrompido ({reason})"
    syswow64 = windows_dir / "syswow64"
    if syswow64.is_dir():
        ok, reason = _check_proton_dll_dir(syswow64, ("kernel32.dll",))
        if not ok:
            return False, f"default_pfx corrompido ({reason})"
    return True, "ok"


def _collect_prefix_user_files(compat_dir: Path) -> list[tuple[Path, Path]]:
    """Lista arquivos reais do usuário em `pfx/drive_c/users` ignorando Temp/Microsoft padrão."""
    users_dir = compat_dir / "pfx" / "drive_c" / "users"
    if not users_dir.is_dir():
        return []
    kept: list[tuple[Path, Path]] = []
    for item in sorted(users_dir.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(users_dir)
        parts_low = [p.lower() for p in rel.parts]
        if "temp" in parts_low and "appdata" in parts_low:
            continue
        if "microsoft" in parts_low and "appdata" in parts_low:
            continue
        try:
            if item.stat().st_size == 0:
                continue
        except OSError:
            continue
        kept.append((item, rel))
    return kept


def repair_corrupted_proton_prefix(
    compat_dir: Path,
    *,
    safety_root: Path,
    dry_run: bool = False,
) -> tuple[bool, str]:
    """Repara um prefixo Proton corrompido preservando todos os arquivos de usuário/saves."""
    healthy, reason = inspect_proton_prefix_health(compat_dir)
    if healthy:
        return False, f"Prefixo saudável ({reason})."

    user_files = _collect_prefix_user_files(compat_dir)
    if dry_run:
        return (
            True,
            f"[dry-run] Prefixo {compat_dir.name} seria reparado ({reason}; {len(user_files)} arquivo(s) de usuário preservado(s)).",
        )

    backup_dir: Path | None = None
    if user_files:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        backup_dir = safety_root / f"pfx-repair-{compat_dir.name}-{stamp}"
        for src, rel in user_files:
            dest = backup_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

    # Move para nome temporário no mesmo filesystem antes de remover (evita estado meio-apagado)
    parent = compat_dir.parent
    trash_dir = parent / f".{compat_dir.name}.memcard-corrupt-{int(time.time())}"
    os.rename(compat_dir, trash_dir)
    shutil.rmtree(trash_dir, ignore_errors=False)

    if backup_dir is not None and user_files:
        users_dest = compat_dir / "pfx" / "drive_c" / "users"
        for _, rel in user_files:
            src_bak = backup_dir / rel
            dst_user = users_dest / rel
            dst_user.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_bak, dst_user)

    detail = (
        f"Prefixo Proton {compat_dir.name} reparado automaticamente ({reason}). "
        f"{len(user_files)} arquivo(s) de usuário preservado(s)."
    )
    if backup_dir is not None:
        detail += f" Backup em {backup_dir}."
    return True, detail


def _resolve_compat_dir_for_wrap(game: PcGameEntry) -> Path | None:
    """Resolve o prefixo Wine/Proton para o jogo atual durante --wrap."""
    if game.launcher == "heroic" or _heroic_install(game):
        return None  # Never rebuild a prefix owned by Heroic.
    env_compat = (os.environ.get("STEAM_COMPAT_DATA_PATH") or "").strip()
    if env_compat:
        return Path(env_compat)
    preferred = (getattr(game, "preferred_prefix_path", "") or "").strip()
    if preferred:
        pref_path = Path(preferred)
        if pref_path.is_dir():
            return pref_path
    if game.launcher != "steam":
        return None
    app_ids = [aid for aid in dict.fromkeys([game.app_id, *game.app_ids]) if aid and aid.isdigit()]
    if not app_ids:
        return None
    for sr in _discover_steam_library_roots():
        for aid in app_ids:
            candidate = sr / "steamapps" / "compatdata" / aid
            if candidate.is_dir():
                return candidate
    return None


def _extract_proton_tool_dir_from_command(command: list[str]) -> Path | None:
    """Extrai o diretório da ferramenta Proton a partir do comando do Steam (`.../proton`)."""
    for arg in command:
        cleaned = str(arg or "").strip().strip("'\"")
        if cleaned.endswith("/proton") or cleaned.endswith("\\proton"):
            tool_dir = Path(cleaned).parent
            if tool_dir.is_dir():
                return tool_dir
    return None


def repair_all_steam_proton_prefixes(
    *,
    safety_root: Path,
    steam_roots: list[Path] | None = None,
    dry_run: bool = False,
) -> list[tuple[Path, bool, str]]:
    """Inspeciona e repara todos os prefixos `compatdata/*` corrompidos nas bibliotecas Steam."""
    results: list[tuple[Path, bool, str]] = []
    seen: set[str] = set()
    for sr in _discover_steam_library_roots(steam_roots):
        compat_root = sr / "steamapps" / "compatdata"
        if not compat_root.is_dir():
            continue
        for entry in sorted(compat_root.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            try:
                key = str(entry.resolve()).casefold()
            except OSError:
                key = str(entry).casefold()
            if key in seen:
                continue
            seen.add(key)
            healthy, reason = inspect_proton_prefix_health(entry)
            if not healthy:
                repaired, msg = repair_corrupted_proton_prefix(
                    entry, safety_root=safety_root, dry_run=dry_run
                )
                results.append((entry, repaired, f"{msg} [causa: {reason}]"))
    return results


def _resolve_explicit_active_prefix(game: PcGameEntry) -> Path | None:
    """Prefer Heroic's real Wine prefix over the Steam shortcut's temporary one."""
    heroic = _heroic_install(game)
    if heroic:
        if heroic["prefix"]:
            return Path(heroic["prefix"])
        # The Steam shortcut can carry an unrelated compatibility directory.
        prefix = Path(os.environ.get("WINEPREFIX") or "")
        return prefix if prefix.is_absolute() and prefix != Path("/") else None
    env_compat = (os.environ.get("STEAM_COMPAT_DATA_PATH") or "").strip()
    if env_compat:
        return Path(env_compat)
    preferred = (getattr(game, "preferred_prefix_path", "") or "").strip()
    if preferred:
        return Path(preferred)
    return None


def _resolve_active_prefix_for_game(game: PcGameEntry) -> Path | None:
    """Retorna o prefixo Wine/Proton ativo (explícito ou `compatdata/<app_id>` principal)."""
    explicit = _resolve_explicit_active_prefix(game)
    if explicit is not None:
        return explicit
    if game.launcher != "steam" or game.heroic:
        return None
    app_id = str(getattr(game, "app_id", "") or "").strip()
    if not app_id or not app_id.isdigit():
        return None
    for sr in _discover_steam_library_roots():
        candidate = sr / "steamapps" / "compatdata" / app_id
        if candidate.is_dir():
            return candidate
    return None


def _prefix_contains_logical_path(prefix_dir: Path, logical_path: str) -> bool:
    """Indica se `logical_path` pertence ao diretório do prefixo informado."""
    norm = (logical_path or "").replace("\\", "/").casefold()
    if not norm:
        return False
    candidates = {str(prefix_dir).replace("\\", "/").rstrip("/").casefold()}
    try:
        candidates.add(str(prefix_dir.resolve()).replace("\\", "/").rstrip("/").casefold())
    except OSError:
        pass
    for base in candidates:
        if base and (norm == base or norm.startswith(base + "/")):
            return True
    return False


def _discover_steam_compatdata_user_roots(game: PcGameEntry) -> list[Path]:
    """Localiza raízes `drive_c/users/<user>` priorizando prefixo explícito/configurado."""
    found: list[Path] = []
    seen: set[str] = set()

    def _add_prefix_users(prefix_dir: Path, *, allow_uninitialized: bool = False) -> None:
        if not prefix_dir.is_dir():
            return
        added_here = 0
        for users_base in (
            prefix_dir / "pfx" / "drive_c" / "users",
            prefix_dir / "drive_c" / "users",
        ):
            if not users_base.is_dir():
                continue
            steamuser = users_base / "steamuser"
            if steamuser.is_dir():
                try:
                    key = str(steamuser.resolve()).casefold()
                except OSError:
                    key = str(steamuser).casefold()
                if key not in seen:
                    seen.add(key)
                    found.append(steamuser)
                added_here += 1
            try:
                children = sorted(users_base.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_dir():
                    continue
                if child.name.lower() in {"public", "default", "default user", "all users", "steamuser"}:
                    continue
                try:
                    key = str(child.resolve()).casefold()
                except OSError:
                    key = str(child).casefold()
                if key not in seen:
                    seen.add(key)
                    found.append(child)
                added_here += 1
        if allow_uninitialized and added_here == 0:
            default_user = (
                prefix_dir / "drive_c" / "users" / "steamuser"
                if prefix_dir.name == "pfx"
                else prefix_dir / "pfx" / "drive_c" / "users" / "steamuser"
            )
            try:
                key = str(default_user.resolve()).casefold()
            except OSError:
                key = str(default_user).casefold()
            if key not in seen:
                seen.add(key)
                found.append(default_user)

    heroic = _heroic_install(game)
    if heroic and heroic["prefix"]:
        _add_prefix_users(Path(heroic["prefix"]))
        return found

    env_compat = (os.environ.get("STEAM_COMPAT_DATA_PATH") or "").strip()
    if env_compat:
        _add_prefix_users(Path(env_compat), allow_uninitialized=True)
    preferred = (getattr(game, "preferred_prefix_path", "") or "").strip()
    if preferred:
        _add_prefix_users(Path(preferred), allow_uninitialized=True)

    if game.launcher != "steam":
        return found
    app_ids = [aid for aid in dict.fromkeys([game.app_id, *game.app_ids]) if aid and aid.isdigit()]
    if not app_ids:
        return found
    home = Path.home()
    steam_roots: list[Path] = []
    for candidate in (
        home / ".local" / "share" / "Steam",
        home / ".steam" / "steam",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ):
        if candidate.is_dir():
            steam_roots.append(candidate)
    # Inclui bibliotecas Steam listadas em libraryfolders.vdf
    extra_libs: list[Path] = []
    for sr in steam_roots:
        vdf = sr / "steamapps" / "libraryfolders.vdf"
        if not vdf.is_file():
            continue
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', text):
            lib_path = Path(match.group(1).replace("\\\\", "/"))
            if lib_path.is_dir():
                extra_libs.append(lib_path)
    # Inclui bibliotecas inferidas de save_dirs existentes
    for raw_dir in game.save_dirs:
        norm = raw_dir.replace("\\", "/")
        idx = norm.lower().find("/steamapps/")
        if idx > 0:
            lib_path = Path(norm[:idx])
            if lib_path.is_dir():
                extra_libs.append(lib_path)

    all_roots = list(dict.fromkeys([*steam_roots, *extra_libs]))
    for sr in all_roots:
        for aid in app_ids:
            user_root = sr / "steamapps" / "compatdata" / aid / "pfx" / "drive_c" / "users" / "steamuser"
            if user_root.is_dir():
                key = str(user_root.resolve()).casefold()
                if key not in seen:
                    seen.add(key)
                    found.append(user_root)
    return found


def _collect_local_target_dirs(
    game: PcGameEntry,
    local_game_dir: Path | None,
) -> tuple[list[Path], list[Path]]:
    """Coleta pastas locais de save do jogo e prefixos Steam/Proton extras existentes."""
    target_dirs: list[Path] = []
    seen_dirs: set[str] = set()

    def _add_dir(path: Path) -> None:
        if not path.is_dir():
            return
        try:
            key = str(path.resolve()).casefold()
        except OSError:
            return
        if key not in seen_dirs:
            seen_dirs.add(key)
            target_dirs.append(path)

    heroic = _heroic_install(game)
    for raw in game.save_dirs:
        if raw and (not heroic or not heroic["prefix"]
                    or _prefix_contains_logical_path(Path(heroic["prefix"]), raw)):
            _add_dir(Path(raw))

    if local_game_dir is not None and local_game_dir.is_dir():
        for logical, _staged in _iter_ludusavi_stage_files(local_game_dir):
            if logical.startswith("/"):
                _add_dir(Path(logical).parent)

    extra_prefix_roots = _discover_steam_compatdata_user_roots(game)
    return target_dirs, extra_prefix_roots


def propagate_cross_prefix_restore(
    game: PcGameEntry,
    remote_game_dir: Path,
    local_game_dir: Path | None,
) -> tuple[int, list[str]]:
    """Propaga arquivos restaurados para prefixos locais diferentes (ex.: Wine/Windows -> Steam Proton).

    Preserva intactos os diretórios que já vieram diretamente no arquivo remoto (evitando
    sobrescrever arquivos Proton com arquivos Wine em pacotes multi-prefixo).
    """
    staged_files = _iter_ludusavi_stage_files(remote_game_dir)
    if not staged_files:
        return 0, []

    restored_dirs: set[str] = set()
    parsed_remote: list[tuple[str, str, str, str, Path]] = []
    for logical, staged_path in staged_files:
        if logical.startswith("/"):
            parent = Path(logical).parent
            restored_dirs.add(str(parent).replace("\\", "/").rstrip("/").casefold())
            try:
                restored_dirs.add(str(parent.resolve()).replace("\\", "/").rstrip("/").casefold())
            except OSError:
                pass
        split = _split_prefix_relative(logical)
        if split is not None:
            r_kind, r_prefix, r_rel = split
            parsed_remote.append((r_kind, r_prefix, r_rel, logical, staged_path))

    if not parsed_remote:
        return 0, []

    target_save_dirs, extra_prefix_roots = _collect_local_target_dirs(game, local_game_dir)
    propagated_count = 0
    written_dirs: set[str] = set()
    covered_target_norms: set[str] = set(restored_dirs)

    # Passo 1: propagar para pastas de save locais conhecidas (game.save_dirs + local_game_dir)
    for target_dir in target_save_dirs:
        raw_norm = str(target_dir).replace("\\", "/").rstrip("/").casefold()
        try:
            res_norm = str(target_dir.resolve()).replace("\\", "/").rstrip("/").casefold()
        except OSError:
            res_norm = raw_norm
        if raw_norm in restored_dirs or res_norm in restored_dirs:
            continue
        t_split = _split_prefix_relative(str(target_dir))
        if t_split is None:
            continue
        t_kind, _t_prefix, t_rel = t_split
        t_rel_low = t_rel.rstrip("/").casefold()
        t_prefix_match = t_rel_low + "/"
        for r_kind, _r_prefix, r_rel, _logical, staged_path in parsed_remote:
            if r_kind != t_kind:
                continue
            r_rel_norm = r_rel.replace("\\", "/")
            if not r_rel_norm.casefold().startswith(t_prefix_match):
                continue
            tail = r_rel_norm[len(t_prefix_match) :]
            tail_parts = PurePosixPath(tail).parts
            if not tail_parts:
                continue
            try:
                dest = _resolve_case_insensitive_path(target_dir, tail_parts)
                _atomic_copy_file(staged_path, dest, target_dir)
            except (OSError, ValueError) as exc:
                logger.warning("[%s] Falha ao propagar save para %s: %s", game.name, target_dir, exc)
                continue
            propagated_count += 1
            written_dirs.add(str(dest.parent))
            covered_target_norms.add(raw_norm)
            covered_target_norms.add(res_norm)

    # Passo 2: propaga arquivos ausentes para prefixos locais/isolados (inclusive quando outra
    # subpasta do mesmo prefixo — ex.: configs .ini — já existia ou já foi restaurada no Passo 1).
    # Se um ZIP legado tiver arquivos duplicados de múltiplos prefixos para o mesmo caminho
    # relativo, prefere o maior arquivo (evita que save vazio recém-criado sobrescreva o real).
    def _is_dir_covered(path: Path) -> bool:
        raw_low = str(path).replace("\\", "/").rstrip("/").casefold()
        try:
            res_low = str(path.resolve()).replace("\\", "/").rstrip("/").casefold()
        except OSError:
            res_low = raw_low
        return raw_low in covered_target_norms or res_low in covered_target_norms

    dedup_user_files: dict[str, tuple[str, Path, int]] = {}
    dedup_programdata_files: dict[str, tuple[str, Path, int]] = {}
    for r_kind, _r_prefix, r_rel, _logical, staged_path in parsed_remote:
        norm_rel = r_rel.replace("\\", "/")
        key = norm_rel.casefold()
        try:
            fsize = staged_path.stat().st_size
        except OSError:
            fsize = 0
        if r_kind == "windows_user":
            prev = dedup_user_files.get(key)
            if prev is None or fsize > prev[2]:
                dedup_user_files[key] = (norm_rel, staged_path, fsize)
        elif r_kind == "windows_programdata":
            prev = dedup_programdata_files.get(key)
            if prev is None or fsize > prev[2]:
                dedup_programdata_files[key] = (norm_rel, staged_path, fsize)

    for prefix_root in extra_prefix_roots:
        for norm_rel, staged_path, _fsize in dedup_user_files.values():
            rel_parts = PurePosixPath(norm_rel).parts
            if not rel_parts:
                continue
            try:
                dest = _resolve_case_insensitive_path(prefix_root, rel_parts)
                if _is_dir_covered(dest.parent):
                    continue
                _atomic_copy_file(staged_path, dest, prefix_root)
            except (OSError, ValueError) as exc:
                logger.warning("[%s] Falha ao propagar save para prefixo Steam %s: %s", game.name, prefix_root, exc)
                continue
            propagated_count += 1
            written_dirs.add(str(dest.parent))

        if dedup_programdata_files:
            programdata_root = prefix_root.parent.parent / "ProgramData"
            if programdata_root.is_dir():
                for norm_rel, staged_path, _fsize in dedup_programdata_files.values():
                    rel_parts = PurePosixPath(norm_rel).parts
                    if not rel_parts:
                        continue
                    try:
                        dest = _resolve_case_insensitive_path(programdata_root, rel_parts)
                        if _is_dir_covered(dest.parent):
                            continue
                        _atomic_copy_file(staged_path, dest, programdata_root)
                    except (OSError, ValueError) as exc:
                        logger.warning(
                            "[%s] Falha ao propagar ProgramData para prefixo %s: %s",
                            game.name,
                            programdata_root,
                            exc,
                        )
                        continue
                    propagated_count += 1
                    written_dirs.add(str(dest.parent))

    return propagated_count, sorted(written_dirs)


def _prune_mapping_yaml_paths(mapping_path: Path, should_remove) -> bool:
    """Remove entradas de `files:` em `mapping.yaml` que satisfaçam `should_remove(norm_key)`."""
    if not mapping_path.is_file():
        return False
    try:
        lines = mapping_path.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)
        out: list[str] = []
        in_files = False
        files_indent = -1
        entry_indent: int | None = None
        skip_indent: int | None = None
        changed = False
        for line in lines:
            stripped = line.lstrip(" ")
            indent = len(line) - len(stripped)
            content = stripped.strip()
            if not content:
                if skip_indent is None:
                    out.append(line)
                continue
            if skip_indent is not None:
                if indent > skip_indent:
                    changed = True
                    continue
                skip_indent = None
            if not in_files:
                out.append(line)
                if content == "files:":
                    in_files = True
                    files_indent = indent
                    entry_indent = None
                continue
            if indent <= files_indent:
                in_files = False
                entry_indent = None
                out.append(line)
                continue
            if entry_indent is None:
                entry_indent = indent
            if indent == entry_indent and content.endswith(":"):
                raw_key = content[:-1].strip()
                if len(raw_key) >= 2 and raw_key[0] == raw_key[-1] and raw_key[0] in {'"', "'"}:
                    raw_key = raw_key[1:-1]
                norm_key = raw_key.replace("\\", "/")
                if should_remove(norm_key):
                    skip_indent = indent
                    changed = True
                    continue
            out.append(line)
        if changed:
            mapping_path.write_text("".join(out), encoding="utf-8")
        return changed
    except OSError:
        return False


def _prune_ignored_from_ludusavi_stage(stage_game_dir: Path) -> int:
    """Remove arquivos ignorados (ex.: registros Wine/Proton e logs) de um stage extraído e de seu mapping.yaml."""
    if not stage_game_dir.is_dir():
        return 0
    removed = 0
    for p in sorted(stage_game_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(stage_game_dir).as_posix()
        if p.name.casefold() == "mapping.yaml":
            continue
        if _is_ignored_backup_path(rel):
            try:
                p.unlink(missing_ok=True)
                removed += 1
            except OSError:
                continue

    _prune_mapping_yaml_paths(stage_game_dir / "mapping.yaml", _is_ignored_backup_path)
    return removed


def _prune_inactive_prefixes_from_stage(stage_game_dir: Path, active_prefix: Path) -> tuple[int, int]:
    """Mantém no stage apenas arquivos pertencentes ao prefixo ativo (ou fora de prefixos Wine/Proton)."""
    if not stage_game_dir.is_dir():
        return 0, 0
    kept = 0
    removed = 0
    removed_logicals: set[str] = set()
    for logical, staged_path in _iter_ludusavi_stage_files(stage_game_dir):
        split = _split_prefix_relative(logical)
        if split is not None and split[0] in {"windows_user", "windows_programdata"}:
            if not _prefix_contains_logical_path(active_prefix, logical):
                try:
                    staged_path.unlink(missing_ok=True)
                    removed += 1
                    removed_logicals.add(logical.replace("\\", "/").casefold())
                except OSError:
                    kept += 1
                continue
        kept += 1
    if removed_logicals:
        _prune_mapping_yaml_paths(
            stage_game_dir / "mapping.yaml",
            lambda norm_key: norm_key.casefold() in removed_logicals,
        )
    return kept, removed


def check_push_regression(local_game_dir: Path, remote_game_dir: Path) -> str | None:
    """Impede push automático que substitua saves reais por configs (.ini) ou queda >80%."""
    if not remote_game_dir.is_dir() or not local_game_dir.is_dir():
        return None
    remote_files = _iter_ludusavi_stage_files(remote_game_dir)
    if not remote_files:
        return None
    local_files = _iter_ludusavi_stage_files(local_game_dir)

    def _primary_stats(entries: list[tuple[str, Path]]) -> tuple[int, int]:
        count = 0
        total = 0
        for logical, p in entries:
            ext = PurePosixPath(logical.replace("\\", "/")).suffix.lower()
            if ext in CONFIG_ONLY_SAVE_EXTENSIONS:
                continue
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            count += 1
            total += sz
        return count, total

    rem_cnt, rem_bytes = _primary_stats(remote_files)
    loc_cnt, loc_bytes = _primary_stats(local_files)
    if rem_cnt >= 1 and loc_cnt == 0:
        return (
            "Envio automático bloqueado: a nuvem possui "
            f"{rem_cnt} arquivo(s) de save real, mas o prefixo local contém apenas "
            "configurações (.ini/.cfg/.log). Restaure o save da nuvem ou use envio forçado manual."
        )
    if rem_bytes >= PUSH_REGRESSION_MIN_BYTES and loc_bytes < rem_bytes * PUSH_REGRESSION_MIN_RATIO:
        return (
            "Envio automático bloqueado: queda drástica no tamanho do save "
            f"(local {loc_bytes} B vs nuvem {rem_bytes} B, >80% menor). "
            "Verifique o prefixo ativo ou use envio forçado manual se o reset for intencional."
        )
    return None


def _prune_extra_local_files_after_restore(
    game: PcGameEntry,
    remote_game_dir: Path,
    local_game_dir: Path | None,
) -> int:
    """Remove arquivos de save locais extras que não pertencem à versão remota restaurada (mirror seguro)."""
    if local_game_dir is None or not local_game_dir.is_dir():
        return 0
    remote_files = _iter_ludusavi_stage_files(remote_game_dir)
    if not remote_files:
        return 0

    remote_logical: set[str] = set()
    remote_win_tails: set[str] = set()
    for logical, _staged in remote_files:
        remote_logical.add(logical.replace("\\", "/").casefold())
        split = _split_prefix_relative(logical)
        if split and split[0] == "windows_user":
            remote_win_tails.add(split[2].replace("\\", "/").casefold())

    compat_roots = _discover_steam_compatdata_user_roots(game)
    allowed_roots: list[Path] = [Path.home(), *compat_roots]
    for raw in game.save_dirs:
        if raw:
            allowed_roots.append(Path(raw))

    candidates: dict[str, Path] = {}
    for local_logical, _local_staged in _iter_ludusavi_stage_files(local_game_dir):
        if not local_logical.startswith("/"):
            continue
        norm_local = local_logical.replace("\\", "/").casefold()
        if norm_local in remote_logical:
            continue
        split = _split_prefix_relative(local_logical)
        if split and split[0] == "windows_user":
            tail_low = split[2].replace("\\", "/").casefold()
            if tail_low in remote_win_tails:
                continue
            for croot in compat_roots:
                alt = croot / split[2]
                candidates[str(alt)] = alt
        cand = Path(local_logical)
        candidates[str(cand)] = cand

    removed = 0
    for cand in candidates.values():
        if not _is_safe_pc_purge_target(cand, allowed_roots):
            continue
        try:
            cand.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


_INSTALL_DIR_CONTAINER_NAMES = frozenset(
    {
        "pc-games",
        "recomps",
        "prefixes",
        "memcardlibrary",
        "steamapps",
        "common",
        "games",
        "downloads",
        "desktop",
        "documents",
    }
)


def _unquote_yaml_scalar(raw: str) -> str:
    s = (raw or "").strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1].replace("\\\\", "\\").replace('\\"', '"')
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1].replace("''", "'")
    return s


def _find_manifest_in_dir(base: Path) -> Path | None:
    if not base.is_dir():
        return None
    primary = base / "manifest.yaml"
    if primary.is_file():
        return primary
    for cand in sorted(base.glob("*.yaml")):
        if "manifest" in cand.name.lower() and cand.is_file():
            return cand
    return None


def default_ludusavi_manifest_path() -> Path | None:
    """Localiza o `manifest.yaml` local do Ludusavi (priorizando ~/.config/ludusavi no Linux)."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return _find_manifest_in_dir(base / "ludusavi")
    if sys.platform == "darwin":
        return _find_manifest_in_dir(Path.home() / "Library" / "Application Support" / "ludusavi")
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    cfg_dir = (Path(xdg_cfg) if xdg_cfg else Path.home() / ".config") / "ludusavi"
    found = _find_manifest_in_dir(cfg_dir)
    if found is not None:
        return found
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    cache_dir = (Path(xdg_cache) if xdg_cache else Path.home() / ".cache") / "ludusavi"
    return _find_manifest_in_dir(cache_dir)


def _extract_install_relative_subpath(manifest_file_path: str) -> str | None:
    norm = manifest_file_path.replace("\\", "/")
    low = norm.lower()
    if low.startswith("<root>/steamapps/common/"):
        after = low[len("<root>/steamapps/common/") :]
        slash_idx = after.find("/")
        if slash_idx < 0:
            return None
        rest = norm[len("<root>/steamapps/common/") + slash_idx + 1 :]
    elif low.startswith("<base>/"):
        rest = norm[len("<base>/") :]
    else:
        return None
    clean = rest.strip().strip("/")
    if not clean or clean == ".":
        return None
    parts = clean.split("/")
    if any(part == ".." or "\x00" in part for part in parts):
        return None
    return clean


def _collect_candidate_install_roots(exe_path: str) -> list[Path]:
    clean = (exe_path or "").strip().strip('"').strip()
    if not clean:
        return []
    cur = _expand_path(clean).parent
    try:
        home_resolved = Path.home().resolve()
    except OSError:
        home_resolved = Path.home()
    roots: list[Path] = []
    for _ in range(4):
        if cur == cur.parent:
            break
        if cur.name.lower() in _INSTALL_DIR_CONTAINER_NAMES:
            break
        try:
            if cur.resolve() == home_resolved:
                break
        except OSError:
            if cur == Path.home():
                break
        roots.append(cur)
        cur = cur.parent
    return roots


def _resolve_segment_ci(parent: Path, segment: str) -> Path | None:
    exact = parent / segment
    try:
        if exact.exists() and not exact.is_symlink():
            return exact
        if exact.is_symlink():
            return None
    except OSError:
        return None
    want = segment.lower()
    try:
        for child in parent.iterdir():
            if child.name.lower() == want and not child.is_symlink():
                return child
    except OSError:
        return None
    return None


def _is_within_root_safe(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _has_glob_wildcard(text: str) -> bool:
    return any(ch in text for ch in "*?[")


def _resolve_subpath_under_root(root: Path, raw_subpath: str, *, existing_only: bool) -> list[str]:
    sub = raw_subpath.replace("\\", "/").strip().strip("/")
    if not sub or sub in {".", "*", "**"}:
        return []
    stripped_dir_glob = False
    while sub.endswith("/**") or sub.endswith("/*"):
        sub = sub[:-3] if sub.endswith("/**") else sub[:-2]
        sub = sub.rstrip("/")
        stripped_dir_glob = True
    if not sub or sub in {".", "*", "**"}:
        return []

    segments = [s for s in sub.split("/") if s and s != "."]
    if not segments or ".." in segments:
        return []

    if not _has_glob_wildcard(sub):
        cur = root
        found = True
        for seg in segments:
            nxt = _resolve_segment_ci(cur, seg)
            if nxt is None:
                found = False
                break
            cur = nxt
        if found and _is_within_root_safe(root, cur) and (cur.is_dir() or cur.is_file()):
            return [str(cur)]
        if not existing_only and not stripped_dir_glob and root.is_dir():
            joined = root.joinpath(*segments)
            if joined != root:
                return [str(joined)]
        return []

    last_seg = segments[-1]
    parent_segs = segments[:-1]
    if any(_has_glob_wildcard(s) for s in parent_segs) or not root.is_dir():
        return []
    parent = root
    for seg in parent_segs:
        nxt = _resolve_segment_ci(parent, seg)
        if nxt is None:
            return []
        parent = nxt
    if not parent.is_dir() or not _is_within_root_safe(root, parent):
        return []
    out: list[str] = []
    last_low = last_seg.lower()
    try:
        for child in sorted(parent.iterdir()):
            if (
                not child.is_symlink()
                and child.is_file()
                and fnmatch.fnmatchcase(child.name.lower(), last_low)
                and _is_within_root_safe(root, child)
            ):
                out.append(str(child))
    except OSError:
        return []
    return out


def _extract_manifest_install_subpaths(manifest_path: Path, game_name: str) -> list[str]:
    exact_target = (game_name or "").strip().lower()
    canon_target = canonical_game_key(game_name)
    if not exact_target and not canon_target:
        return []

    subpaths: list[str] = []
    matched = False
    in_files = False
    files_indent = 0
    entry_indent: int | None = None
    pending_path = ""
    pending_in_tags = False
    pending_tags: list[str] = []

    def _flush_pending() -> None:
        nonlocal pending_path, pending_in_tags, pending_tags
        if pending_path:
            keep = not pending_tags or any(t.lower() == "save" for t in pending_tags)
            if keep:
                sub = _extract_install_relative_subpath(pending_path)
                if sub and all(s.lower() != sub.lower() for s in subpaths):
                    subpaths.append(sub)
        pending_path = ""
        pending_in_tags = False
        pending_tags = []

    try:
        with manifest_path.open("r", encoding="utf-8", errors="ignore") as fh:
            for raw_line in fh:
                line = raw_line.rstrip("\r\n")
                if not line or line.startswith("#") or not line.strip():
                    continue
                indent = len(line) - len(line.lstrip(" "))
                trimmed = line.strip()

                if indent == 0 and not line.startswith("-") and not line.startswith("\t"):
                    if matched:
                        _flush_pending()
                    in_files = False
                    entry_indent = None
                    if not trimmed.endswith(":"):
                        matched = False
                        continue
                    title = _unquote_yaml_scalar(trimmed[:-1])
                    if not title or title.startswith("http"):
                        matched = False
                        continue
                    matched = (
                        title.strip().lower() == exact_target
                        or (bool(canon_target) and canonical_game_key(title) == canon_target)
                    )
                    continue

                if not matched:
                    continue

                if in_files and indent <= files_indent:
                    _flush_pending()
                    in_files = False
                    entry_indent = None

                if not in_files:
                    if indent == 2 and trimmed == "files:":
                        in_files = True
                        files_indent = indent
                        entry_indent = None
                    continue

                if entry_indent is None:
                    entry_indent = indent
                if indent == entry_indent and trimmed.endswith(":") and not trimmed.startswith("-"):
                    _flush_pending()
                    pending_path = _unquote_yaml_scalar(trimmed[:-1])
                    continue

                if pending_path and indent > entry_indent:
                    if trimmed == "tags:":
                        pending_in_tags = True
                    elif trimmed.startswith("tags:"):
                        pending_in_tags = False
                        inline = trimmed[len("tags:") :].strip()
                        if inline.startswith("[") and inline.endswith("]"):
                            for item in inline[1:-1].split(","):
                                tok = _unquote_yaml_scalar(item)
                                if tok:
                                    pending_tags.append(tok)
                    elif pending_in_tags and trimmed.startswith("-"):
                        tok = _unquote_yaml_scalar(trimmed[1:])
                        if tok:
                            pending_tags.append(tok)
                    elif trimmed.endswith(":") and not trimmed.startswith("-"):
                        pending_in_tags = False
        if matched:
            _flush_pending()
    except OSError:
        return []
    return subpaths


def resolve_install_dir_save_paths(
    game_name: str,
    exe_path: str,
    *,
    manifest_path: Path | None = None,
    existing_only: bool = True,
) -> list[str]:
    """Resolve subpastas de save (`<root>/steamapps/common/...` ou `<base>/...`) a partir do `exe_path`."""
    if not (game_name or "").strip() or not (exe_path or "").strip():
        return []
    mpath = manifest_path or default_ludusavi_manifest_path()
    if mpath is None or not mpath.is_file():
        return []
    subpaths = _extract_manifest_install_subpaths(mpath, game_name)
    if not subpaths:
        return []
    candidate_roots = _collect_candidate_install_roots(exe_path)
    if not candidate_roots:
        return []
    resolved: list[str] = []
    for sp in subpaths:
        matched_existing = False
        for root in candidate_roots:
            hits = _resolve_subpath_under_root(root, sp, existing_only=True)
            if hits:
                matched_existing = True
                for h in hits:
                    if h not in resolved:
                        resolved.append(h)
                break
        if not matched_existing and not existing_only:
            for h in _resolve_subpath_under_root(candidate_roots[0], sp, existing_only=False):
                if h not in resolved:
                    resolved.append(h)
    return resolved


def _hydrate_install_dir_saves_for_game(
    game: PcGameEntry,
    *,
    manifest_path: Path | None = None,
) -> list[str]:
    if not game.exe_path.strip() or not _expand_path(game.exe_path).is_file():
        return []
    if any(_expand_path(p).exists() for p in game.custom_save_paths if p.strip()):
        return []
    found = resolve_install_dir_save_paths(
        game.name,
        game.exe_path,
        manifest_path=manifest_path,
        existing_only=True,
    )
    if not found:
        return []
    for p in found:
        if p not in game.custom_save_paths:
            game.custom_save_paths.append(p)
        if p not in game.save_dirs:
            game.save_dirs.append(p)
    return found


def _stage_custom_save_paths(game: PcGameEntry, local_game_dir: Path) -> int:
    """Copia arquivos de `custom_save_paths` para o staging local quando o Ludusavi ainda não capturou."""
    if not game.custom_save_paths:
        return 0
    mapping: dict[str, dict[str, object]] = {}
    copied = 0
    custom_root = local_game_dir / "custom_saves"
    for idx, raw_path in enumerate(game.custom_save_paths):
        src = _expand_path(raw_path)
        if not src.exists():
            continue
        bucket = custom_root / str(idx)
        if src.is_file() and not src.is_symlink():
            dst = bucket / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            rel_key = f"custom_saves/{idx}/{src.name}"
            mapping[rel_key] = {
                "original": str(src),
                "size": src.stat().st_size,
                "root_index": idx,
                "rel": src.name,
            }
            copied += 1
        elif src.is_dir():
            for child in sorted(src.rglob("*")):
                if not child.is_file() or child.is_symlink():
                    continue
                rel = child.relative_to(src)
                dst = bucket / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(child, dst)
                rel_posix = rel.as_posix()
                rel_key = f"custom_saves/{idx}/{rel_posix}"
                mapping[rel_key] = {
                    "original": str(child),
                    "size": child.stat().st_size,
                    "root_index": idx,
                    "rel": rel_posix,
                }
                copied += 1
    if copied > 0:
        local_game_dir.mkdir(parents=True, exist_ok=True)
        (local_game_dir / "custom_mapping.json").write_text(
            json.dumps({"paths": list(game.custom_save_paths), "files": mapping}, indent=2),
            encoding="utf-8",
        )
    return copied


def _restore_custom_save_paths(game: PcGameEntry, remote_game_dir: Path) -> tuple[int, list[str]]:
    """Restaura arquivos salvos via `custom_save_paths` de volta para a pasta local do jogo ou original."""
    manifest_path = remote_game_dir / "custom_mapping.json"
    if not manifest_path.is_file():
        return 0, []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0, []
    files_map = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files_map, dict):
        return 0, []

    local_roots: list[str] = [p for p in game.custom_save_paths if (p or "").strip()]
    if not local_roots and game.exe_path.strip():
        local_roots = resolve_install_dir_save_paths(
            game.name, game.exe_path, existing_only=False
        )

    restored_files = 0
    restored_dirs: list[str] = []
    seen_dirs: set[str] = set()
    remote_resolved = remote_game_dir.resolve()
    for rel_key, meta in files_map.items():
        if not isinstance(meta, dict):
            continue
        orig_raw = str(meta.get("original") or "").strip()
        if not orig_raw:
            continue
        staged_file = (remote_game_dir / rel_key).resolve()
        try:
            staged_file.relative_to(remote_resolved)
        except ValueError:
            continue
        if not staged_file.is_file():
            continue

        dest: Path | None = None
        root_idx = meta.get("root_index")
        rel_str = str(meta.get("rel") or "").replace("\\", "/").strip()
        if (
            isinstance(root_idx, int)
            and 0 <= root_idx < len(local_roots)
            and rel_str
            and not rel_str.startswith("/")
            and ".." not in PurePosixPath(rel_str).parts
            and not re.match(r"^[A-Za-z]:", rel_str)
        ):
            orig_path = _expand_path(orig_raw)
            mapped_root = _expand_path(local_roots[root_idx])
            use_mapped = (
                not game.custom_save_paths
                or mapped_root.exists()
                or not orig_path.parent.exists()
                or str(mapped_root) != str(orig_path)
            )
            if use_mapped:
                if mapped_root.is_file() or (
                    not mapped_root.is_dir()
                    and mapped_root.name.lower() == PurePosixPath(rel_str).name.lower()
                    and len(PurePosixPath(rel_str).parts) == 1
                ):
                    dest = mapped_root
                else:
                    candidate = mapped_root.joinpath(*PurePosixPath(rel_str).parts)
                    if _is_within_root_safe(mapped_root, candidate) if mapped_root.exists() else True:
                        dest = candidate
        if dest is None:
            dest = _expand_path(orig_raw)

        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_file, dest)
        restored_files += 1
        dstr = str(dest.parent)
        if dstr not in seen_dirs:
            seen_dirs.add(dstr)
            restored_dirs.append(dstr)
    return restored_files, restored_dirs


def restore_remote_game_dir(
    ludusavi: LudusaviRunner,
    game: PcGameEntry,
    remote_stage_root: Path,
    remote_game_dir: Path,
    local_game_dir: Path | None,
) -> tuple[int, int, int]:
    """Restaura via Ludusavi e propaga para prefixos locais divergentes (Wine/Windows/Proton)."""
    _prune_ignored_from_ludusavi_stage(remote_game_dir)
    custom_files, custom_dirs = _restore_custom_save_paths(game, remote_game_dir)
    if custom_files > 0 and not (remote_game_dir / "mapping.yaml").is_file():
        return 0, custom_files, len(custom_dirs)

    ludusavi_error: RuntimeError | None = None
    try:
        ludusavi.restore(game.name, remote_stage_root)
    except RuntimeError as exc:
        ludusavi_error = exc

    propagated_files, propagated_dirs = propagate_cross_prefix_restore(
        game, remote_game_dir, local_game_dir
    )
    if ludusavi_error is not None:
        if propagated_files > 0 or custom_files > 0:
            logger.warning(
                "[%s] ludusavi restore retornou aviso (%s), mas %d arquivo(s) foram restaurados via remapeamento.",
                game.name,
                ludusavi_error,
                propagated_files + custom_files,
            )
        else:
            raise ludusavi_error
    propagated_files += custom_files
    for d in custom_dirs:
        if d not in propagated_dirs:
            propagated_dirs.append(d)

    pruned = _prune_extra_local_files_after_restore(game, remote_game_dir, local_game_dir)
    if pruned > 0:
        logger.info("[%s] %d arquivo(s) local(is) extra(s) removido(s) após restauração.", game.name, pruned)

    staged_files = _iter_ludusavi_stage_files(remote_game_dir)
    if ludusavi_error is None:
        native_files = sum(
            1 for logical, _p in staged_files if logical.startswith("/") and Path(logical).is_file()
        )
    else:
        native_files = 0
    return native_files, propagated_files, len(propagated_dirs)


def _format_restore_detail(
    base_msg: str,
    archive_label: str | None,
    propagated_files: int,
    propagated_dirs: int,
) -> str:
    msg = base_msg
    if archive_label:
        msg = f"{msg} ({archive_label})"
    if propagated_files > 0:
        msg = (
            f"{msg} + {propagated_files} arquivo(s) sincronizado(s) "
            f"para {propagated_dirs} pasta(s) de prefixo local (Steam/Proton)."
        )
    return msg


def _record_ludusavi_resolved_paths(gstate: dict, local_game_dir: Path) -> None:
    """Persiste no state.json os caminhos reais resolvidos pelo Ludusavi sem tocar em config.json."""
    stage_files: list[dict[str, str]] = []
    dirs_seen: set[str] = set()
    for logical, staged in _iter_ludusavi_stage_files(local_game_dir):
        if not logical.startswith("/"):
            continue
        p = Path(logical)
        if not p.is_file():
            continue
        rel = staged.relative_to(local_game_dir).as_posix()
        stage_files.append({"rel": rel, "path": str(p)})
        dirs_seen.add(str(p.parent))
        if len(stage_files) >= 64:
            break
    if stage_files:
        gstate["ludusavi_stage_files"] = stage_files
        gstate["ludusavi_resolved_dirs"] = sorted(dirs_seen)[:20]


def sync_pc_game(
    game: PcGameEntry,
    *,
    config: PcSyncConfig,
    backend,
    ludusavi: LudusaviRunner,
    state: dict,
    mode: str = "sync",  # sync | pull | push
    force_pull: bool = False,
    force_push: bool = False,
    dry_run: bool = False,
    archive_name: str | None = None,
    session_held: bool = False,
) -> PcSyncResult:
    if not game.enabled:
        return PcSyncResult(game=game.name, action="skipped_empty", detail="Jogo desativado.")
    heroic = _heroic_install(game)
    backup_options = {"heroic": heroic} if heroic else {}
    if _heroic_sync_blocked(game, heroic):
        return PcSyncResult(game.name, "skipped_empty", "Heroic indisponível ou nuvem da loja ativa.")
    if heroic and heroic["prefix"] and not Path(heroic["prefix"]).is_dir():
        if session_held and game.pre_registered and not game.save_dirs and not game.custom_save_paths:
            return PcSyncResult(game.name, "skipped_empty", "Aguardando a criação do prefixo pelo Heroic.")
        return PcSyncResult(game.name, "error", "Prefixo do Heroic indisponível. Confira o disco e o acesso.")

    if _set_dir(config, game).exists():
        try:
            from contextlib import nullcontext

            guard = nullcontext() if session_held else acquire_game_lock(
                config.state_dir, ".session-" + game.slug, timeout_s=0
            )
            with guard:
                action, detail = _set_agent().synchronize(
                    config, game, dry_run=dry_run, forced=bool(force_push or force_pull or archive_name)
                )
            return PcSyncResult(game.name, action, detail)
        except TimeoutError:
            return PcSyncResult(game.name, "error", "Já existe uma sessão deste jogo.")
        except ImportError:
            return PcSyncResult(game.name, "error", "Reinstale o agente com suporte a conjuntos.")

    with _locked_game_state(config.state_dir, state, game.slug, dry_run) as gstate:
        last_hash = str(gstate.get("last_synced_hash") or "")
        with tempfile.TemporaryDirectory(prefix=f"memcard-pc-{game.slug}-") as tmpdir:
            tmp_root = Path(tmpdir)
            local_stage_root = tmp_root / "local"
            remote_stage_root = tmp_root / "remote"
            safe_dir_name = _ludusavi_safe_dir_name(game.name)
            local_game_dir = local_stage_root / safe_dir_name
            remote_game_dir = remote_stage_root / safe_dir_name

            # 1. Verifica resolução pendente do painel web
            panel_res = _check_panel_pc_resolution(backend, game, gstate)
            explicit_push = force_push
            if panel_res is not None and not force_push and not force_pull:
                chosen_side, resolved_at = panel_res
                gstate["last_conflict_resolved_at"] = resolved_at
                if chosen_side == "remote":
                    force_pull = True
                elif chosen_side == "local":
                    force_push = True

            # 2. Captura estado local via Ludusavi backup (ou fallback install-dir / custom_save_paths)
            local_hash = ""
            active_prefix = _resolve_active_prefix_for_game(game)
            inactive_local_dir: Path | None = None
            ludusavi_exc: Exception | None = None
            try:
                ludusavi.backup(game.name, local_stage_root, **backup_options)
                local_game_dir = _resolve_staged_game_dir(local_stage_root, game.name)
                if active_prefix is not None and local_game_dir.is_dir():
                    raw_local_hash = hash_ludusavi_game_dir(local_game_dir)
                    has_active_files = any(
                        _prefix_contains_logical_path(active_prefix, logical)
                        for logical, _p in _iter_ludusavi_stage_files(local_game_dir)
                    )
                    if not has_active_files and raw_local_hash:
                        inactive_copy = tmp_root / "inactive_local"
                        shutil.copytree(local_game_dir, inactive_copy)
                        inactive_local_dir = inactive_copy
                    _kept, _pruned = _prune_inactive_prefixes_from_stage(local_game_dir, active_prefix)
                local_hash = hash_ludusavi_game_dir(local_game_dir)
            except (FileNotFoundError, PermissionError, OSError) as exc:
                ludusavi_exc = exc
            except Exception as exc:
                ludusavi_exc = exc

            if not local_hash:
                _hydrate_install_dir_saves_for_game(game)
                if game.custom_save_paths:
                    custom_copied = _stage_custom_save_paths(game, local_game_dir)
                    if custom_copied > 0:
                        local_hash = hash_ludusavi_game_dir(local_game_dir)

            if not local_hash and ludusavi_exc is not None:
                if isinstance(ludusavi_exc, (FileNotFoundError, PermissionError, OSError)):
                    if not game.custom_save_paths:
                        return PcSyncResult(
                            game=game.name,
                            action="error",
                            detail=f"Ferramenta Ludusavi indisponível: {ludusavi_exc}",
                        )
                elif heroic and "manifest" in str(ludusavi_exc).lower() and not game.custom_save_paths:
                    return PcSyncResult(game.name, "error", "Catálogo do Ludusavi indisponível. Tente novamente com conexão.")
                elif mode == "push" and not game.custom_save_paths:
                    return PcSyncResult(game=game.name, action="error", detail=str(ludusavi_exc))

            if local_hash:
                game.pre_registered = False
                _record_ludusavi_resolved_paths(gstate, local_game_dir)

            # 3. Baixa estado remoto de /pc/<Jogo>/
            remote_hash = ""
            if mode != "push" or not force_push:
                try:
                    for folder in dict.fromkeys((safe_dir_name, game.name)):
                        if (isinstance(backend, RclonePcBackend) and mode == "sync"
                                and not archive_name and not force_push and not force_pull):
                            remote_hash = backend.compare_archive(folder, remote_game_dir, local_hash, gstate)
                        elif archive_name:
                            if backend.pull_game_dir(folder, remote_game_dir, archive_name=archive_name):
                                remote_hash = hash_ludusavi_game_dir(remote_game_dir)
                        elif backend.pull_game_dir(folder, remote_game_dir):
                            remote_hash = hash_ludusavi_game_dir(remote_game_dir)
                        if remote_hash:
                            selected = archive_name or getattr(backend, "last_pulled_archive", "") or ""
                            if selected.lower().startswith("android - "):
                                validate_mobile_layout(local_game_dir, remote_game_dir)
                            break
                except IncompatibleSaveError as exc:
                    return PcSyncResult(game=game.name, action="error", detail=str(exc), local_hash=local_hash)
                except (FileNotFoundError, PermissionError) as exc:
                    return PcSyncResult(
                        game=game.name,
                        action="error",
                        detail=f"Ferramenta rclone indisponível: {exc}",
                        local_hash=local_hash,
                    )
                except Exception as exc:
                    return PcSyncResult(
                        game=game.name,
                        action="offline_local",
                        detail=f"Servidor indisponível ({exc}) — usando save local.",
                        local_hash=local_hash,
                    )

            archive_label = archive_name or getattr(backend, "last_pulled_archive", None)

            # 3b. Verifica tombstone de exclusão publicado pelo servidor/desktop
            tombstone = _check_panel_pc_deletion(backend, game, gstate)
            if tombstone is not None:
                tb_scope = str(tombstone.get("scope") or "version").strip().lower()
                tb_deleted_at = str(tombstone.get("deleted_at") or "").strip()
                if tb_scope == "game" and not remote_hash and local_hash:
                    # A remote delete cannot authorize deleting the player's files or safety copies.
                    if not explicit_push:
                        return PcSyncResult(
                            game=game.name, action="conflict", local_hash=local_hash,
                            detail="Jogo excluído na nuvem. Cópia local preservada. Confirme se deseja reenviar.",
                        )
                elif not dry_run:
                    gstate.pop("last_synced_hash", None)
                    gstate["last_deleted_at"] = tb_deleted_at
                    last_hash = ""

            # 4. Modo pull explícito ou force_pull
            if (mode == "pull" or force_pull) and remote_hash:
                if remote_hash == local_hash and not force_pull:
                    gstate["last_synced_hash"] = remote_hash
                    gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                    return PcSyncResult(game=game.name, action="up_to_date", local_hash=local_hash, remote_hash=remote_hash)
                propagated_files = 0
                propagated_dirs = 0
                if not dry_run:
                    # Backup local de segurança antes de sobrescrever
                    if local_hash:
                        safety_zip = config.state_dir / "safety" / f"{game.slug}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
                        pack_dir_to_zip(local_game_dir, safety_zip)
                    _native, propagated_files, propagated_dirs = restore_remote_game_dir(
                        ludusavi, game, remote_stage_root, remote_game_dir, local_game_dir
                    )
                    _record_ludusavi_resolved_paths(gstate, remote_game_dir)
                gstate["last_synced_hash"] = remote_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(
                    game=game.name,
                    action="pulled",
                    detail=_format_restore_detail(
                        "Save restaurado da nuvem MemCard via Ludusavi",
                        archive_label,
                        propagated_files,
                        propagated_dirs,
                    ),
                    local_hash=remote_hash,
                    remote_hash=remote_hash,
                )

            if mode == "sync" and not local_hash and remote_hash and not force_push:
                if (inactive_local_dir is not None
                        and hash_ludusavi_game_dir(inactive_local_dir) != remote_hash):
                    return PcSyncResult(
                        game=game.name, action="conflict", remote_hash=remote_hash,
                        detail="Outro prefixo contém um progresso diferente. Confira a pasta antes de restaurar.",
                    )
                propagated_files = 0
                propagated_dirs = 0
                if not dry_run:
                    _native, propagated_files, propagated_dirs = restore_remote_game_dir(
                        ludusavi, game, remote_stage_root, remote_game_dir, local_game_dir
                    )
                    _record_ludusavi_resolved_paths(gstate, remote_game_dir)
                gstate["last_synced_hash"] = remote_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(
                    game=game.name,
                    action="pulled",
                    detail=_format_restore_detail(
                        "Save remoto restaurado automaticamente: não havia save local",
                        archive_label,
                        propagated_files,
                        propagated_dirs,
                    ),
                    local_hash=remote_hash,
                    remote_hash=remote_hash,
                )

            # 5. Modo push explícito ou force_push
            if mode == "push" or force_push:
                if not local_hash:
                    return PcSyncResult(game=game.name, action="skipped_empty", detail="Nenhum save local encontrado pelo Ludusavi.")
                sanity_err = check_backup_sanity(local_game_dir)
                if sanity_err and not force_push:
                    return PcSyncResult(game=game.name, action="skipped_corrupt", detail=sanity_err, local_hash=local_hash)
                if remote_hash and not force_push:
                    reg_err = check_push_regression(local_game_dir, remote_game_dir)
                    if reg_err:
                        return PcSyncResult(
                            game=game.name,
                            action="skipped_corrupt",
                            detail=reg_err,
                            local_hash=local_hash,
                            remote_hash=remote_hash,
                        )
                if local_hash == remote_hash and not force_push:
                    if not dry_run:
                        _publish_converged_pc_resolution(
                            backend,
                            game,
                            local_hash=local_hash,
                            remote_hash=remote_hash,
                        )
                    gstate["last_synced_hash"] = local_hash
                    gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                    return PcSyncResult(game=game.name, action="up_to_date", local_hash=local_hash, remote_hash=remote_hash)
                if not dry_run:
                    try:
                        backend.push_game_dir(local_game_dir, safe_dir_name)
                        if tombstone is not None and explicit_push:
                            gstate["last_deleted_at"] = tb_deleted_at
                        _publish_converged_pc_resolution(
                            backend,
                            game,
                            local_hash=local_hash,
                            remote_hash=local_hash,
                        )
                    except (FileNotFoundError, PermissionError) as exc:
                        return PcSyncResult(
                            game=game.name,
                            action="error",
                            detail=f"Ferramenta rclone indisponível no push: {exc}",
                            local_hash=local_hash,
                        )
                    except Exception as exc:
                        return PcSyncResult(
                            game=game.name,
                            action="offline_local",
                            detail=f"Servidor indisponível no push ({exc}) — save preservado localmente.",
                            local_hash=local_hash,
                        )
                gstate["last_synced_hash"] = local_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(
                    game=game.name,
                    action="pushed",
                    detail="Save enviado para /pc/ na nuvem MemCard.",
                    local_hash=local_hash,
                    remote_hash=local_hash,
                )

            # Migração offline / pré-primeiro-upload: se o prefixo ativo ainda está vazio
            # e há save apenas em prefixo anterior, semeia o prefixo ativo antes do push inicial.
            if (
                mode == "sync"
                and not local_hash
                and not remote_hash
                and inactive_local_dir is not None
                and active_prefix is not None
                and not dry_run
            ):
                seeded_cnt, _seeded_dirs = propagate_cross_prefix_restore(
                    game, inactive_local_dir, None
                )
                if seeded_cnt > 0:
                    try:
                        shutil.rmtree(local_stage_root, ignore_errors=True)
                        ludusavi.backup(game.name, local_stage_root, **backup_options)
                        local_game_dir = _resolve_staged_game_dir(local_stage_root, game.name)
                        _prune_inactive_prefixes_from_stage(local_game_dir, active_prefix)
                        local_hash = hash_ludusavi_game_dir(local_game_dir)
                    except Exception:
                        pass

            if local_hash and not remote_hash:
                sanity_err = check_backup_sanity(local_game_dir)
                if sanity_err:
                    return PcSyncResult(
                        game=game.name,
                        action="skipped_corrupt",
                        detail=sanity_err,
                        local_hash=local_hash,
                    )
                if not dry_run:
                    try:
                        backend.push_game_dir(local_game_dir, safe_dir_name)
                    except (FileNotFoundError, PermissionError) as exc:
                        return PcSyncResult(
                            game=game.name,
                            action="error",
                            detail=f"Ferramenta rclone indisponível no push inicial: {exc}",
                            local_hash=local_hash,
                        )
                    except Exception as exc:
                        return PcSyncResult(
                            game=game.name,
                            action="offline_local",
                            detail=f"Servidor indisponível no push inicial ({exc}) — save preservado localmente.",
                            local_hash=local_hash,
                        )
                gstate["last_synced_hash"] = local_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(
                    game=game.name,
                    action="pushed",
                    detail="Save local enviado para /pc/ (backup remoto ainda não existia).",
                    local_hash=local_hash,
                    remote_hash=local_hash,
                )

            # 6. Modo sync bidirecional (comparação 3-way)
            if not local_hash and not remote_hash:
                if game.pre_registered:
                    return PcSyncResult(
                        game=game.name,
                        action="skipped_empty",
                        detail="Pré-registrado — aguardando 1º save.",
                    )
                return PcSyncResult(game=game.name, action="skipped_empty", detail="Nenhum save local ou remoto encontrado.")
            if local_hash == remote_hash:
                if not dry_run:
                    _publish_converged_pc_resolution(
                        backend,
                        game,
                        local_hash=local_hash,
                        remote_hash=remote_hash,
                    )
                gstate["last_synced_hash"] = local_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(game=game.name, action="up_to_date", local_hash=local_hash, remote_hash=remote_hash)

            local_changed = bool(local_hash) and (local_hash != last_hash)
            remote_changed = bool(remote_hash) and (remote_hash != last_hash)

            if remote_changed and not local_changed:
                propagated_files = 0
                propagated_dirs = 0
                if not dry_run:
                    if local_hash:
                        safety_zip = config.state_dir / "safety" / f"{game.slug}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
                        pack_dir_to_zip(local_game_dir, safety_zip)
                    _native, propagated_files, propagated_dirs = restore_remote_game_dir(
                        ludusavi, game, remote_stage_root, remote_game_dir, local_game_dir
                    )
                    _record_ludusavi_resolved_paths(gstate, remote_game_dir)
                gstate["last_synced_hash"] = remote_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(
                    game=game.name,
                    action="pulled",
                    detail=_format_restore_detail(
                        "Save atualizado a partir de /pc/",
                        archive_label,
                        propagated_files,
                        propagated_dirs,
                    ),
                    local_hash=remote_hash,
                    remote_hash=remote_hash,
                )

            if local_changed and not remote_changed:
                sanity_err = check_backup_sanity(local_game_dir)
                if sanity_err:
                    return PcSyncResult(game=game.name, action="skipped_corrupt", detail=sanity_err, local_hash=local_hash)
                reg_err = check_push_regression(local_game_dir, remote_game_dir)
                if reg_err:
                    return PcSyncResult(
                        game=game.name,
                        action="skipped_corrupt",
                        detail=reg_err,
                        local_hash=local_hash,
                        remote_hash=remote_hash,
                    )
                if not dry_run:
                    backend.push_game_dir(local_game_dir, safe_dir_name)
                    _publish_converged_pc_resolution(
                        backend,
                        game,
                        local_hash=local_hash,
                        remote_hash=local_hash,
                    )
                gstate["last_synced_hash"] = local_hash
                gstate["last_synced_at"] = datetime.now(timezone.utc).isoformat()
                return PcSyncResult(
                    game=game.name,
                    action="pushed",
                    detail="Save enviado para /pc/.",
                    local_hash=local_hash,
                    remote_hash=local_hash,
                )

            # Divergência simultânea (conflito multi-máquina)
            effective_policy = game.conflict_policy or config.conflict_policy
            if effective_policy == "remote":
                propagated_files = 0
                propagated_dirs = 0
                if not dry_run:
                    if local_hash:
                        safety_zip = (
                            config.state_dir
                            / "safety"
                            / f"{game.slug}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
                        )
                        pack_dir_to_zip(local_game_dir, safety_zip)
                    _native, propagated_files, propagated_dirs = restore_remote_game_dir(
                        ludusavi, game, remote_stage_root, remote_game_dir, local_game_dir
                    )
                    _record_ludusavi_resolved_paths(gstate, remote_game_dir)
                gstate["last_synced_hash"] = remote_hash
                return PcSyncResult(
                    game=game.name,
                    action="pulled",
                    detail=_format_restore_detail(
                        "Conflito resolvido por política (remoto)",
                        archive_label,
                        propagated_files,
                        propagated_dirs,
                    ),
                )
            if effective_policy == "local":
                sanity_err = check_backup_sanity(local_game_dir)
                if sanity_err:
                    return PcSyncResult(game=game.name, action="skipped_corrupt", detail=sanity_err)
                reg_err = check_push_regression(local_game_dir, remote_game_dir)
                if reg_err:
                    return PcSyncResult(
                        game=game.name,
                        action="skipped_corrupt",
                        detail=reg_err,
                        local_hash=local_hash,
                        remote_hash=remote_hash,
                    )
                if not dry_run:
                    backend.push_game_dir(local_game_dir, safe_dir_name)
                    _publish_converged_pc_resolution(
                        backend,
                        game,
                        local_hash=local_hash,
                        remote_hash=local_hash,
                    )
                gstate["last_synced_hash"] = local_hash
                return PcSyncResult(game=game.name, action="pushed", detail="Conflito resolvido por política (local).")

            _publish_pc_conflict(
                backend,
                game,
                config=config,
                local_dir=local_game_dir,
                local_hash=local_hash,
                remote_hash=remote_hash,
                dry_run=dry_run,
            )
            return PcSyncResult(
                game=game.name,
                action="conflict",
                detail="Save divergiu entre esta máquina e a nuvem — abra Conflitos no painel MemCard para escolher.",
                local_hash=local_hash,
                remote_hash=remote_hash,
            )


def publish_pc_client_status(
    backend,
    config: PcSyncConfig,
    results: list[PcSyncResult],
    *,
    dry_run: bool = False,
) -> None:
    """Publica telemetria multi-cliente em `/pc/.memcard-clients/<device-id>.json`."""
    if dry_run or not hasattr(backend, "upload_root_file"):
        return
    device_id = get_client_device_id(config.device_id)
    import platform

    hostname = (_hostname() or device_id).strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    res_map = {r.game: r for r in results}
    games_payload: dict[str, dict] = {}
    for g in config.games:
        r = res_map.get(g.name)
        games_payload[g.name] = {
            "jksv_folder": g.name,
            "pc_folder": g.name,
            "launcher": g.launcher,
            "app_id": g.app_id,
            "wrapped": g.wrapped,
            "local_dir": g.save_dirs[0] if g.save_dirs else "",
            "action": r.action if r else "",
            "synced_at": now_iso if r and r.action in {"up_to_date", "pulled", "pushed"} else "",
        }
    payload = {
        "device_id": device_id,
        "hostname": hostname,
        "os": platform.system().lower() or "linux",
        "agent_type": "pc-ludusavi",
        "agent_version": AGENT_VERSION,
        "updated_at": now_iso,
        "games": games_payload,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-pc-status-") as tmpdir:
            out = Path(tmpdir) / f"{device_id}.json"
            out.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            backend.upload_root_file(out, f"{REMOTE_CLIENTS_DIR}/{device_id}.json")
    except Exception as exc:
        logger.debug("Falha ao publicar telemetria PC: %s", exc)


def _format_archive_short_stamp(text: str | None) -> str:
    if not text:
        return ""
    m = re.search(r"_(\d{2})-(\d{2})-(\d{4})_(\d{2})-(\d{2})-\d{2}(?:-\d+)?\.zip", text, flags=re.IGNORECASE)
    if not m:
        return ""
    return f"{m.group(1)}/{m.group(2)} {m.group(4)}:{m.group(5)}"


def _release_startup_memory():
    """Release temporary allocations from parsing this standalone script once."""
    if not sys.platform.startswith("linux"):
        return
    import gc

    gc.collect()
    try:
        trim = ctypes.CDLL(None).malloc_trim
        trim.argtypes = [ctypes.c_size_t]
        trim(0)
    except (AttributeError, OSError):
        pass  # Optional glibc extension.


def _set_dir(config, game):
    return config.state_dir / "save-sets" / game.slug


def _set_binding(config, game):
    folder = _set_dir(config, game)
    if not folder.exists():
        return None
    try:
        return hashlib.sha256((folder / "binding.json").read_bytes()).hexdigest()
    except OSError:
        return "unavailable"


def _set_agent():
    if __package__:
        from .memcard_sets import agent
    else:
        from memcard_sets import agent
    return agent


def _pc_pending_key(config: PcSyncConfig, game: PcGameEntry) -> str:
    binding = [config.remote, game.name, game.launcher, game.app_id, sorted(game.app_ids),
               sorted(game.save_dirs), sorted(game.custom_save_paths), game.preferred_prefix_path,
               game.exe_path, game.conflict_policy, config.conflict_policy]
    if (stamp := _set_binding(config, game)) is not None:
        binding.append(stamp)
    heroic = _heroic_install(game)
    if heroic:
        binding.append([heroic[k] for k in ("runner", "app_id", "config_path", "prefix", "install_path")])
        if heroic["status"] != "ready":
            binding.append(heroic["status"])
    digest = hashlib.sha256(json.dumps(binding).encode()).hexdigest()
    return f"wrap:{game.slug}:{digest}"


def _pc_pending_game(key: str, config: PcSyncConfig, cfg_path: Path) -> PcGameEntry | None:
    try:
        latest = PcSyncConfig.from_file(cfg_path)
    except (OSError, ValueError, TypeError):
        return None
    if latest.state_dir != config.state_dir or latest.remote != config.remote:
        return None
    matches = [g for g in latest.games if g.slug == key.split(":")[1]]
    if len(matches) != 1:
        return None
    game = matches[0]
    if game.enabled and not game.auto_sync_disabled and _pc_pending_key(config, game) == key == _pc_pending_key(latest, game):
        return game
    return None


def _heroic_host_accessible(install: dict) -> bool:
    return "com.heroicgameslauncher.hgl" not in Path(install["config_path"]).parts


def _heroic_launch_command(install: dict) -> list[str]:
    uri = "heroic://launch?" + urllib.parse.urlencode(
        {"appName": install["app_id"], "runner": install["runner"]}
    )
    if not _heroic_host_accessible(install):
        return ["flatpak", "run", "com.heroicgameslauncher.hgl", "--no-gui", uri]
    executable = shutil.which("heroic")
    if executable:
        return [executable, "--no-gui", uri]
    return ["xdg-open", uri]


def _forward_steam_to_heroic(game, command, config, *, dry_run=False, runner=subprocess.run):
    """Return None for an unrelated Steam command. The inner wrapper owns the sync session."""
    if game.launcher != "steam" or not game.is_non_steam or not game.exe_path:
        return None
    install = _heroic_install(game)
    if not install:
        return None
    exe = Path(game.exe_path.strip('"')).resolve()
    if not any(Path(arg.strip('"')).resolve() == exe for arg in command
               if arg.strip('"').startswith("/") and arg.strip('"').lower().endswith(".exe")):
        return None
    if (_set_dir(config, game) / "restore.json").exists():
        logger.error("Restauração interrompida. Confira o backup de %s.", game.name)
        return 1
    target = _heroic_launch_command(install)
    if dry_run:
        print(shlex.join(target))
        return 0
    env = _clean_desktop_env()
    for key in list(env):
        if key.startswith(("STEAM_COMPAT_", "PROTON_", "SteamApp", "SteamGame", "WINE")):
            del env[key]
    requested_at = time.time_ns()
    try:
        result = runner(target, env=env, check=False, cwd=Path.home())
    except OSError:
        logger.error("Não foi possível abrir o Heroic para %s.", game.name)
        return 1
    if result.returncode or game.auto_sync_disabled or not game.enabled:
        return int(result.returncode)
    parsed = _heroic_wrappers(Path(install["config_path"]))
    if not parsed or not any(_is_heroic_wrapper(w) for w in parsed[2]) or fcntl is None:
        return 0
    # A running Heroic instance accepts the URI and returns immediately. Keep the
    # Steam shortcut alive until the actual wrapper finishes its post-game sync.
    lock = config.state_dir / "locks" / f".session-{game.slug}.lock"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if lock.is_file():
            with lock.open("rb") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    fcntl.flock(fh, fcntl.LOCK_SH)
                    return 0
                if os.fstat(fh.fileno()).st_mtime_ns >= requested_at:
                    return 0  # A cold-started Heroic may exit after the game itself.
        time.sleep(0.25)
    logger.warning("[%s] Heroic aberto, mas a sessão ainda não foi confirmada.", game.name)
    return 0


def run_wrapped_game(
    game: PcGameEntry,
    command: list[str],
    *,
    config: PcSyncConfig,
    backend,
    ludusavi: LudusaviRunner,
    state: dict,
    dry_run: bool = False,
    runner=subprocess.run,
) -> int:
    """Modo Steam Cloud (`--wrap -- %command%`): pull pré-jogo -> executa jogo -> push pós-jogo."""
    if (_set_dir(config, game) / "restore.json").exists():
        logger.error("Restauração interrompida. Confira o backup de %s.", game.name)
        return 1
    if not game.enabled or game.auto_sync_disabled or _heroic_sync_blocked(game, _heroic_install(game)):
        logger.info("Auto sync indisponível para %s; executando sem sync.", game.name)
        proc = runner(command)
        return int(proc.returncode)
    with acquire_game_lock(config.state_dir, ".session-" + game.slug):
        if _heroic_install(game):
            (config.state_dir / "locks" / f".session-{game.slug}.lock").touch()
        return _run_pc_session(game, command, config=config, backend=backend, ludusavi=ludusavi,
                               state=state, dry_run=dry_run, runner=runner)


def _run_pc_session(
    game: PcGameEntry,
    command: list[str],
    *,
    config: PcSyncConfig,
    backend,
    ludusavi: LudusaviRunner,
    state: dict,
    dry_run: bool = False,
    runner=subprocess.run,
) -> int:
    start_key = _pc_pending_key(config, game)
    is_set = _set_dir(config, game).exists()
    pre_t0 = time.monotonic()
    _write_status_and_event(
        config.state_dir,
        game=game.name,
        phase="pre_launch",
        status="syncing",
        message=f"Verificando save de {game.name} antes de abrir…",
        origin="wrapper",
        active_game=game.name,
    )
    try:
        pre = sync_pc_game(
            game, config=config, backend=backend, ludusavi=ludusavi, state=state, session_held=True, mode="sync", dry_run=dry_run
        )
    except Exception as exc:
        pre = PcSyncResult(game.name, "error", str(exc))
    pre_ms = int((time.monotonic() - pre_t0) * 1000)
    if pre.action == "pulled":
        stamp = _format_archive_short_stamp(
            getattr(backend, "last_pulled_archive", None) or pre.detail
        )
        body = (
            f"Versão do servidor aplicada ({stamp}). Bom jogo."
            if stamp
            else "Versão do servidor aplicada. Bom jogo."
        )
        send_desktop_notification(
            f"Save atualizado · {game.name}",
            body,
            enabled=config.notify_on_sync,
            icon="document-save",
        )
    elif pre.action == "pushed":
        send_desktop_notification(
            f"Save sincronizado · {game.name}",
            "Save local enviado antes de abrir. Bom jogo.",
            enabled=config.notify_on_sync,
            icon="emblem-default",
        )
    elif pre.action == "offline_local":
        send_desktop_notification(
            f"Modo offline · {game.name}",
            "Servidor indisponível; abrindo com o save local.",
            enabled=config.notify_on_problem,
            icon="network-offline",
        )
    elif pre.action == "conflict":
        send_desktop_notification(
            f"Conflito detectado em {game.name}",
            "Save local e servidor diferem. Abra o aplicativo para decidir.",
            enabled=config.notify_on_problem,
            icon="dialog-warning",
            urgency="critical",
        )
    elif pre.action in {"error", "skipped_corrupt"}:
        send_desktop_notification(
            f"Falha no sync de {game.name}",
            pre.detail or "Erro ao preparar o save antes de abrir o jogo.",
            enabled=config.notify_on_problem,
            icon="dialog-error",
            urgency="critical",
        )
    elif pre.action == "skipped_empty":
        send_desktop_notification(
            game.name, pre.detail or "Aguardando o primeiro save.", enabled=config.notify_on_sync,
            icon="dialog-information",
        )
    elif pre.action in {"up_to_date", "noop"}:
        send_desktop_notification(
            "Save atualizado · pronto para jogar",
            f"{game.name} em dia. Bom jogo.",
            enabled=config.notify_on_sync,
            icon="emblem-default",
        )
    if is_set and (pre.action in {"error", "conflict"} or (
            pre.action == "offline_local" and not (_set_dir(config, game)/"state.json").is_file())):
        _write_status_and_event(config.state_dir, game=game.name, phase="pre_launch",
                                status=pre.status(),message=pre.detail,origin="wrapper",
                                last_error=pre.detail,active_game=None)
        if pre.action != "conflict" and not dry_run:
            BoundedWatcherQueue.submit(config.state_dir / "pc-pending.sqlite3", start_key)
        return 1
    _write_status_and_event(
        config.state_dir,
        game=game.name,
        phase="running",
        status=pre.status(),
        message=pre.detail or f"Pré-abertura: {pre.action}",
        origin="wrapper",
        duration_ms=pre_ms,
        last_error=pre.detail if pre.status() == "error" else "",
        active_game=game.name,
    )

    # Verifica e auto-repara prefixo/ferramenta Proton corrompida (ex.: kernel32.dll 0 bytes)
    safety_root = config.state_dir / "safety"
    compat_dir = _resolve_compat_dir_for_wrap(game)
    if compat_dir is not None:
        pfx_ok, pfx_reason = inspect_proton_prefix_health(compat_dir)
        if not pfx_ok:
            try:
                repaired, repair_msg = repair_corrupted_proton_prefix(
                    compat_dir, safety_root=safety_root, dry_run=dry_run
                )
            except OSError as exc:
                repaired, repair_msg = False, f"Falha ao reparar prefixo {compat_dir.name}: {exc}"
            _write_status_and_event(
                config.state_dir,
                game=game.name,
                phase="pre_launch",
                status="ok" if repaired else "error",
                message=repair_msg,
                origin="wrapper",
                last_error="" if repaired else pfx_reason,
                active_game=game.name,
            )
            send_desktop_notification(
                f"Prefixo Proton reparado · {game.name}" if repaired else f"Prefixo Proton corrompido · {game.name}",
                repair_msg,
                enabled=config.notify_on_problem,
                icon="dialog-information" if repaired else "dialog-error",
                urgency="normal" if repaired else "critical",
            )

    tool_dir = None if _heroic_install(game) else _extract_proton_tool_dir_from_command(command)
    if tool_dir is not None:
        tool_ok, tool_reason = inspect_proton_tool_health(tool_dir)
        if not tool_ok:
            warn_msg = (
                f"Ferramenta Proton '{tool_dir.name}' está corrompida ({tool_reason}). "
                "Troque para Proton Experimental ou Proton 11 nas Propriedades do jogo na Steam."
            )
            _write_status_and_event(
                config.state_dir,
                game=game.name,
                phase="pre_launch",
                status="error",
                message=warn_msg,
                origin="wrapper",
                last_error=tool_reason,
                active_game=game.name,
            )
            send_desktop_notification(
                f"Proton corrompido · {tool_dir.name}",
                warn_msg,
                enabled=config.notify_on_problem,
                icon="dialog-error",
                urgency="critical",
            )

    proc = runner(command, check=False)
    exit_code = int(getattr(proc, "returncode", 0))

    post_t0 = time.monotonic()
    _write_status_and_event(
        config.state_dir,
        game=game.name,
        phase="post_exit",
        status="syncing",
        message=f"Verificando save de {game.name}…",
        origin="wrapper",
        active_game=None,
    )
    # Never promote the losing side of an unresolved pre-launch conflict.
    if start_key != _pc_pending_key(config, game):
        post = PcSyncResult(game.name, "conflict", "O vínculo mudou durante a partida. Progresso preservado.")
    elif pre.action in {"conflict", "error", "skipped_corrupt"}:
        post = pre
    else:
        try:
            post = sync_pc_game(
                game, config=config, backend=backend, ludusavi=ludusavi, state=state,
                session_held=True, mode="sync", dry_run=dry_run,
            )
        except Exception as exc:
            post = PcSyncResult(game=game.name, action="error", detail=str(exc))
    if not dry_run and post.action in {"offline_local", "error"}:
        try:
            BoundedWatcherQueue.submit(config.state_dir / "pc-pending.sqlite3", _pc_pending_key(config, game))
        except (OSError, sqlite3.Error) as exc:
            logger.error("[%s] Falha ao agendar nova tentativa: %s", game.name, exc)
    post_ms = int((time.monotonic() - post_t0) * 1000)
    if post.action == "pushed":
        send_desktop_notification(
            f"Save de {game.name} enviado ao servidor",
            f"Sincronizado em {post_ms / 1000:.1f} s.",
            enabled=config.notify_on_sync,
            icon="emblem-default",
        )
    elif post.action == "skipped_corrupt":
        send_desktop_notification(
            f"Envio bloqueado ({game.name})",
            post.detail,
            enabled=config.notify_on_problem,
            icon="dialog-error",
            urgency="critical",
        )
    elif post.action == "conflict":
        send_desktop_notification(
            f"Conflito detectado em {game.name}",
            "Save local e servidor diferem. Abra o aplicativo para decidir.",
            enabled=config.notify_on_problem,
            icon="dialog-warning",
            urgency="critical",
        )
    elif post.action == "offline_local":
        send_desktop_notification(
            f"Jogo encerrado (offline) · {game.name}",
            "Servidor indisponível; save preservado localmente.",
            enabled=config.notify_on_problem,
            icon="network-offline",
        )
    elif post.action == "pulled":
        send_desktop_notification(
            f"Save de {game.name} atualizado",
            "O progresso de outro aparelho foi aplicado após o encerramento.",
            enabled=config.notify_on_sync,
        )
    elif post.action in {"up_to_date", "noop"}:
        send_desktop_notification(
            f"{game.name} em dia",
            "Nenhuma alteração nova para enviar.",
            enabled=config.notify_on_sync,
            icon="emblem-default",
        )
    elif post.action in {"skipped_empty", "deleted"}:
        send_desktop_notification(
            f"{game.name}",
            post.detail or "Nenhum save local encontrado.",
            enabled=config.notify_on_sync,
            icon="dialog-information",
            urgency="normal",
        )
    else:
        send_desktop_notification(
            f"Falha ao enviar save de {game.name}",
            post.detail or "Não foi possível enviar o save ao servidor.",
            enabled=config.notify_on_problem,
            icon="dialog-error",
            urgency="critical",
        )
    _write_status_and_event(
        config.state_dir,
        game=game.name,
        phase="post_exit",
        status=post.status(),
        message=post.detail or f"Pós-fechamento: {post.action}",
        origin="wrapper",
        duration_ms=post_ms,
        last_error=post.detail if post.action in {"error", "skipped_corrupt", "offline_local"} else "",
        active_game=None,
    )
    publish_pc_client_status(backend, config, [post], dry_run=dry_run)
    return exit_code


# ---------------------------------------------------------------------------
# Auto-update via /pc/.memcard-agent/ + LocalDirWatcher (inotify / mtime)
# ---------------------------------------------------------------------------


def _is_running_from_git_checkout(target_path: Path) -> bool:
    try:
        resolved = target_path.resolve()
    except OSError:
        resolved = target_path
    for parent in resolved.parents:
        if (parent / ".git").exists() and (
            (parent / "panel" / "saves" / "client_scripts" / "pc_save_sync.py").is_file()
            or (parent / "docker-compose.yml").is_file()
        ):
            return True
    return False


def _newer_agent_release(meta) -> bool:
    """The desktop can ship Heroic support before a paired server is upgraded."""
    version = str(meta.get("version", "")).strip() if isinstance(meta, dict) else ""
    if not re.fullmatch(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}", version):
        return False
    return tuple(map(int, version.split("."))) > tuple(map(int, AGENT_VERSION.split(".")))


def check_and_apply_self_update(
    *,
    backend=None,
    agent_url: str = "",
    target_path: Path | None = None,
) -> tuple[bool, str]:
    """Verifica `/pc/.memcard-agent/version.json` (ou HTTP) e atualiza o binário atomicamente."""
    dst = target_path or Path(sys.argv[0]).resolve()
    if _is_running_from_git_checkout(dst):
        return False, "Executando direto do checkout Git; auto-update ignorado."

    remote_meta: dict | None = None
    script_bytes: bytes | None = None

    if backend is not None and hasattr(backend, "download_root_file"):
        with tempfile.TemporaryDirectory(prefix="memcard-pc-upd-") as tmpdir:
            ver_file = Path(tmpdir) / "version.json"
            if backend.download_root_file(f"{REMOTE_AGENT_DIR}/version.json", ver_file):
                try:
                    remote_meta = json.loads(ver_file.read_text(encoding="utf-8"))
                except ValueError:
                    remote_meta = None
            if _newer_agent_release(remote_meta):
                scr_file = Path(tmpdir) / "pc-save-sync.py"
                if backend.download_root_file(f"{REMOTE_AGENT_DIR}/pc-save-sync.py", scr_file):
                    script_bytes = scr_file.read_bytes()

    if script_bytes is None and agent_url:
        import urllib.request

        try:
            with urllib.request.urlopen(f"{agent_url}?meta=1", timeout=6) as resp:
                remote_meta = json.loads(resp.read().decode("utf-8"))
            if _newer_agent_release(remote_meta):
                with urllib.request.urlopen(agent_url, timeout=15) as resp:
                    script_bytes = resp.read()
        except Exception as exc:
            return False, f"Falha ao consultar {agent_url}: {exc}"

    if not isinstance(remote_meta, dict):
        return False, "Metadados de atualização indisponíveis."
    new_ver = str(remote_meta.get("version") or "").strip()
    if not _newer_agent_release(remote_meta):
        return False, f"Nenhuma versão mais recente disponível (v{AGENT_VERSION})."
    if not script_bytes:
        return False, "Não foi possível baixar o novo script do agente."

    expected_sha = str(remote_meta.get("sha256") or "").strip().lower()
    actual_sha = hashlib.sha256(script_bytes).hexdigest().lower()
    if not expected_sha or actual_sha != expected_sha:
        return False, "SHA-256 do script baixado não confere com version.json."
    declared = re.search(rb"""^AGENT_VERSION\s*=\s*["']([0-9.]+)["']""", script_bytes[:8192], re.MULTILINE)
    if not declared or declared[1].decode("ascii") != new_ver:
        return False, "A versão do script não corresponde ao manifesto."

    fd, tmp_name = tempfile.mkstemp(prefix=".pc-sync-upd-", dir=dst.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(script_bytes)
        os.chmod(tmp_path, 0o755)
        os.replace(tmp_path, dst)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return False, f"Falha ao substituir {dst}: {exc}"
    return True, f"Atualizado de v{AGENT_VERSION} para v{new_ver}."


WATCHER_MAX_DEPTH = 4
WATCHER_MAX_DIRS = 512
WATCHER_MAX_QUEUE = 64
WATCHER_SKIP_DIRS = {".git", ".hg", ".svn", "cache", "caches", "shadercache", "logs", "log", "tmp", "temp"}
WATCHER_FALLBACK_BASE_INTERVAL_S = 10.0
WATCHER_FALLBACK_MAX_INTERVAL_S = 60.0
WATCHER_BACKOFF_BASE_S = 15.0
WATCHER_BACKOFF_MAX_S = 300.0
WATCHER_MAX_RETRIES = 5


def is_pc_game_running(game: PcGameEntry, proc_root: Path = Path("/proc")) -> str:
    """Return 'running', 'stopped', or 'unknown' without spawning subprocesses."""
    if not sys.platform.startswith("linux"):
        return "unknown"
    if not proc_root.is_dir():
        return "unknown"
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return "unknown"

    app_ids = {aid for aid in ([game.app_id, *game.app_ids]) if str(aid).strip().isdigit()}
    proc_targets = {p.strip().lower() for p in game.process_names if p.strip()}
    name_token = re.sub(r"[^a-z0-9]+", "", game.name.lower())
    my_pid = str(os.getpid())

    for entry in entries:
        pid = entry.name
        if not pid.isdigit() or pid == my_pid:
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip().lower()
        except OSError:
            continue
        try:
            cmdline_raw = (entry / "cmdline").read_bytes()
            cmdline = cmdline_raw.replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
        except OSError:
            cmdline = ""

        if proc_targets and any(t == comm or t in cmdline for t in proc_targets):
            return "running"
        if app_ids:
            for aid in app_ids:
                if f"appid={aid}" in cmdline or f"steamappid={aid}" in cmdline or f"app_id_{aid}" in cmdline:
                    return "running"
        if len(name_token) >= 5 and ("steamapps/common" in cmdline or "wine" in comm or "proton" in comm):
            compact_cmd = re.sub(r"[^a-z0-9]+", "", cmdline)
            if name_token in compact_cmd:
                return "running"
    return "stopped"


def compute_save_dirs_fingerprint(dirs: list[Path]) -> tuple[int, int, int]:
    """Lightweight (file_count, total_bytes, max_mtime_ns) fingerprint without hashing content."""
    count = 0
    total_bytes = 0
    max_mtime_ns = 0
    for root_dir in dirs:
        if not root_dir.is_dir():
            continue
        for cur, dirnames, filenames in os.walk(root_dir):
            dirnames[:] = [d for d in dirnames if d.lower() not in WATCHER_SKIP_DIRS]
            for fname in filenames:
                try:
                    st = (Path(cur) / fname).stat()
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                count += 1
                total_bytes += st.st_size
                if st.st_mtime_ns > max_mtime_ns:
                    max_mtime_ns = st.st_mtime_ns
    return count, total_bytes, max_mtime_ns


def wait_for_stable_save_dir(
    dirs: list[Path],
    *,
    stability_seconds: float = 3.0,
    max_checks: int = 3,
    stop_event: threading.Event | None = None,
) -> tuple[int, int, int] | None:
    """Confirm save directory fingerprint stays unchanged before reading/zipping."""
    wait_s = max(0.05, float(stability_seconds))
    prev = compute_save_dirs_fingerprint(dirs)
    for _ in range(max(1, max_checks)):
        if stop_event is not None:
            if stop_event.wait(wait_s):
                return None
        else:
            time.sleep(wait_s)
        cur = compute_save_dirs_fingerprint(dirs)
        if cur == prev:
            return cur
        prev = cur
    return None


class BoundedWatcherQueue:
    """One durable row per game. Limit the working batch, never discard another game."""

    def __init__(self, max_size: int = WATCHER_MAX_QUEUE, journal: Path | None = None):
        self.max_size = max(1, int(max_size))
        self._lock = threading.Lock()
        if journal is not None:
            journal.parent.mkdir(parents=True, exist_ok=True)
        # Lifetime lease on a separate file: only one consumer may recover
        # interrupted rows, but wrappers must still be able to submit work.
        self._owner = sqlite3.connect(str(journal) + ".owner" if journal else ":memory:",
                                      check_same_thread=False, timeout=0)
        try:
            self._owner.execute("BEGIN EXCLUSIVE")
            self._db = self._open(journal, recover=True)
        except Exception:
            self._owner.close()
            raise

    @staticmethod
    def _open(journal: Path | None, *, recover: bool) -> sqlite3.Connection:
        db = sqlite3.connect(journal or ":memory:", check_same_thread=False, timeout=3)
        try:
            db.execute("PRAGMA cache_size=-256")
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS pending (
                    slug TEXT PRIMARY KEY, changed REAL NOT NULL,
                    running INTEGER DEFAULT 0, failures INTEGER DEFAULT 0, retry_at REAL DEFAULT 0
                )""")
                if recover:
                    # Monotonic clocks cannot be compared across boots.
                    db.execute("UPDATE pending SET running=0, changed=0")
            return db
        except Exception:
            db.close()
            raise

    @classmethod
    def submit(cls, journal: Path, key: str) -> None:
        journal.parent.mkdir(parents=True, exist_ok=True)
        db = cls._open(journal, recover=False)
        try:
            with db:
                cls._enqueue(db, key, time.monotonic())
        finally:
            db.close()

    @staticmethod
    def _enqueue(db: sqlite3.Connection, slug: str, ts: float) -> None:
        db.execute("""INSERT INTO pending(slug, changed) VALUES (?, ?)
            ON CONFLICT(slug) DO UPDATE SET changed=excluded.changed, running=0""", (slug, ts))

    def enqueue(self, slug: str, now_ts: float | None = None) -> None:
        ts = time.monotonic() if now_ts is None else float(now_ts)
        with self._lock, self._db as db:
            self._enqueue(db, slug, ts)

    def pop_ready(self, debounce_seconds: float, now_ts: float | None = None) -> list[str]:
        now = time.monotonic() if now_ts is None else float(now_ts)
        with self._lock, self._db as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""SELECT slug FROM pending WHERE running=0
                AND changed<=? AND retry_at<=? ORDER BY changed, rowid LIMIT ?""",
                (now - max(0.0, debounce_seconds), datetime.now(timezone.utc).timestamp(), self.max_size)
            ).fetchall()
            if rows:
                db.executemany("UPDATE pending SET running=1 WHERE slug=?", rows)
            return [slug for slug, in rows]

    def complete(self, slug: str) -> None:
        with self._lock, self._db as db:
            # If the game changed mid-transfer, enqueue already cleared running.
            db.execute("DELETE FROM pending WHERE slug=? AND running=1", (slug,))
            db.execute("UPDATE pending SET failures=0, retry_at=0 WHERE slug=?", (slug,))

    def retry(self, slug: str) -> float:
        with self._lock, self._db as db:
            failures, = db.execute("SELECT failures FROM pending WHERE slug=?", (slug,)).fetchone()
            delay = min(WATCHER_BACKOFF_MAX_S, WATCHER_BACKOFF_BASE_S * 2 ** min(failures, WATCHER_MAX_RETRIES))
            db.execute("""UPDATE pending SET failures=failures+1, retry_at=?, running=0
                WHERE slug=?""", (datetime.now(timezone.utc).timestamp() + delay, slug))
            return delay

    def backoff_games(self) -> list[str]:
        with self._lock:
            return [s for s, in self._db.execute("SELECT slug FROM pending WHERE failures>0 ORDER BY slug")]

    def snapshot_len(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()
            self._owner.close()


def load_watcher_control(state_dir: Path) -> dict:
    defaults = {
        "paused": False,
        "paused_until": None,
        "pause_during_gameplay": True,
        "sync_on_game_close": True,
    }
    path = state_dir / "watcher-control.json"
    if not path.is_file():
        return defaults
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            defaults["paused"] = bool(raw.get("paused", False))
            defaults["paused_until"] = raw.get("paused_until") or None
            defaults["pause_during_gameplay"] = bool(raw.get("pause_during_gameplay", True))
            defaults["sync_on_game_close"] = bool(raw.get("sync_on_game_close", True))
    except (OSError, ValueError):
        pass
    return defaults


def _is_watcher_paused(control: dict) -> tuple[bool, str | None]:
    if control.get("paused"):
        return True, control.get("paused_until")
    paused_until = control.get("paused_until")
    if paused_until:
        try:
            until_dt = datetime.fromisoformat(str(paused_until).replace("Z", "+00:00"))
            if until_dt.tzinfo is None:
                until_dt = until_dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) < until_dt:
                return True, str(paused_until)
        except ValueError:
            pass
    return False, None


class WatcherStatusWriter:
    """Publish every transition immediately. Refresh unchanged status twice a minute."""

    def __init__(self):
        self._previous = None
        self._published = None

    def write(self, state_dir: Path, payload: dict) -> None:
        now = datetime.now(timezone.utc)
        if (self._previous == (state_dir, payload) and self._published is not None
                and 0 <= (now - self._published).total_seconds() < 30):
            return
        try:
            _atomic_write_json(state_dir / "watcher-status.json", {**payload, "updated_at": now.isoformat()})
        except OSError:
            return
        self._previous = (state_dir, payload.copy())
        self._published = now


class LocalDirWatcher:
    """Monitora pastas de saves de PC sem IN_MODIFY (inotify recursivo limitado + fallback adaptativo)."""

    IN_CLOSE_WRITE = 0x00000008
    IN_MOVED_FROM = 0x00000040
    IN_MOVED_TO = 0x00000080
    IN_CREATE = 0x00000100
    IN_DELETE = 0x00000200
    WATCH_MASK = IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE

    def __init__(self, watch_map: dict[str, list[Path]], *, enable_inotify: bool = True):
        self.watch_map = watch_map
        self._fd: int | None = None
        self._libc = None
        self._wd_to_slug: dict[int, str] = {}
        self._mtime_snap: dict[str, tuple[int, int, int]] = {}
        self._fallback_interval = WATCHER_FALLBACK_BASE_INTERVAL_S
        if enable_inotify:
            self._init_inotify()
        else:
            self._snapshot_fingerprints()

    @property
    def using_inotify(self) -> bool:
        return self._fd is not None

    def _iter_watch_dirs(self, base: Path) -> list[Path]:
        found: list[Path] = []
        if not base.is_dir():
            return found
        base_depth = len(base.parts)
        for cur, dirnames, _files in os.walk(base):
            cur_path = Path(cur)
            depth = len(cur_path.parts) - base_depth
            dirnames[:] = [
                d
                for d in dirnames
                if depth < WATCHER_MAX_DEPTH and d.lower() not in WATCHER_SKIP_DIRS
            ]
            found.append(cur_path)
            if len(found) >= WATCHER_MAX_DIRS:
                break
        return found

    def _init_inotify(self) -> None:
        if not sys.platform.startswith("linux"):
            self._snapshot_fingerprints()
            return
        try:
            libc = ctypes.CDLL("libc.so.6", use_errno=True)
            fd = libc.inotify_init1(0x800 | 0x80000)  # IN_NONBLOCK | IN_CLOEXEC
            if fd < 0:
                self._snapshot_fingerprints()
                return
            self._libc = libc
            self._fd = fd
            total_watches = 0
            for slug, dirs in self.watch_map.items():
                for d in dirs:
                    for sub in self._iter_watch_dirs(d):
                        if total_watches >= WATCHER_MAX_DIRS:
                            break
                        wd = libc.inotify_add_watch(fd, os.fsencode(str(sub)), self.WATCH_MASK)
                        if wd >= 0:
                            self._wd_to_slug[wd] = slug
                            total_watches += 1
            if not self._wd_to_slug:
                os.close(fd)
                self._fd = None
                self._snapshot_fingerprints()
        except Exception:
            self._fd = None
            self._snapshot_fingerprints()

    def _snapshot_fingerprints(self) -> dict[str, tuple[int, int, int]]:
        snap: dict[str, tuple[int, int, int]] = {}
        for slug, dirs in self.watch_map.items():
            snap[slug] = compute_save_dirs_fingerprint(dirs)
        self._mtime_snap = snap
        return snap

    def wait_dirty_slugs(self, timeout_s: float = 2.0) -> set[str]:
        if self._fd is not None:
            rlist, _, _ = select.select([self._fd], [], [], max(0.1, timeout_s))
            if not rlist:
                return set()
            dirty: set[str] = set()
            try:
                buf = os.read(self._fd, 65536)
            except (BlockingIOError, OSError):
                return set()
            offset = 0
            header_fmt = "iIII"
            header_size = struct.calcsize(header_fmt)
            while offset + header_size <= len(buf):
                wd, _mask, _cookie, name_len = struct.unpack_from(header_fmt, buf, offset)
                offset += header_size + name_len
                if wd in self._wd_to_slug:
                    dirty.add(self._wd_to_slug[wd])
            return dirty

        # Adaptive fallback polling (10s..60s) when inotify is unavailable.
        time.sleep(max(1.0, self._fallback_interval))
        old = dict(self._mtime_snap)
        new = self._snapshot_fingerprints()
        dirty = {slug for slug, fp in new.items() if fp != old.get(slug)}
        if dirty:
            self._fallback_interval = WATCHER_FALLBACK_BASE_INTERVAL_S
        else:
            self._fallback_interval = min(
                WATCHER_FALLBACK_MAX_INTERVAL_S, self._fallback_interval * 1.5
            )
        return dirty

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="memcard-pc-sync",
        description="Steam Cloud próprio para jogos de PC (Ludusavi + MemCard WebDAV).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=str(default_config_path()),
        help="Caminho do config.json do memcard-pc-sync.",
    )
    parser.add_argument(
        "--game",
        type=str,
        default="",
        help="Sincroniza ou envolve apenas o jogo especificado (nome canônico Ludusavi).",
    )
    parser.add_argument(
        "--mode",
        choices=("sync", "pull", "push"),
        default="sync",
        help="Direção do sync (padrão: sync bidirecional).",
    )
    parser.add_argument(
        "--wrap",
        action="store_true",
        help="Modo Steam Cloud: pull -> executa comando após '--' (ex.: %%command%%) -> push.",
    )
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Descobre jogos via Ludusavi + Steam/SRM/Heroic/Lutris e aplica wrappers.",
    )
    parser.add_argument(
        "--install-wrappers",
        action="store_true",
        help="Injeta wrappers do MemCard nas configurações dos launchers descobertos (com backup).",
    )
    parser.add_argument(
        "--unwrap",
        action="store_true",
        help="Remove os wrappers do MemCard dos launchers configurados.",
    )
    parser.add_argument(
        "--repair-proton",
        action="store_true",
        help="Inspeciona prefixos compatdata Steam e repara automaticamente prefixos corrompidos.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Exibe tabela resumida de jogos, launchers, último sync e versão do agente.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Daemon contínuo: monitora saves em tempo real (inotify) + auto-update.",
    )
    parser.add_argument(
        "--self-update",
        action="store_true",
        help="Verifica e aplica atualização do agente em /pc/.memcard-agent/.",
    )
    parser.add_argument(
        "--no-auto-wrap",
        action="store_true",
        help="Não injeta wrappers automaticamente durante --scan ou sync padrão.",
    )
    parser.add_argument(
        "--archive",
        type=str,
        default="",
        help="Nome do arquivo .zip específico em /pc/<Jogo>/ para restaurar diretamente (requer --game).",
    )
    parser.add_argument("--force-pull", action="store_true", help="Força restauração do save remoto.")
    parser.add_argument("--force-push", action="store_true", help="Força envio do save local.")
    parser.add_argument(
        "--purge-local",
        action="store_true",
        help="Remove saves locais do jogo e limpa o estado de sync (requer --game).",
    )
    parser.add_argument(
        "--clear-sync-state",
        action="store_true",
        help="Limpa apenas o estado local de sync do jogo sem apagar arquivos (requer --game).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Simula sem modificar arquivos/nuvem.")
    parser.add_argument("--verbose", "-v", action="store_true", help="Logs detalhados.")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Comando do jogo após '--'.")
    parser.add_argument("--no-inotify", action="store_true", help="Usar varredura adaptativa no monitor.")
    sets = parser.add_mutually_exclusive_group()
    sets.add_argument("--bind-set", type=int, metavar="GAME_ID", help="Vincular pastas ao jogo do painel")
    sets.add_argument("--review-set", action="store_true", help="Comparar versões e obter o identificador da revisão")
    parser.add_argument("--import-from", help="Pasta externa de saves já extraídos para comparar")
    sets.add_argument("--choose-set", choices=("local", "remote", "undo", "import"), help="Escolher ou desfazer a versão revisada")
    parser.add_argument("--heroic-refresh", action="store_true", help="Atualiza instalações locais do Heroic.")
    parser.add_argument("--known-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--heroic-session", default="", help=argparse.SUPPRESS)
    parser.add_argument("--bind-root", action="append", help="Repetir para cada pasta na ordem revisada")
    parser.add_argument("--review-id", help="Identificador exibido por --review-set")
    parser.add_argument("--set-player",default="default")
    parser.add_argument("--set-profile",default="default")
    parser.add_argument("--set-format",default="raw-v1",choices=("raw-v1","jksv-v1","retroarch-sram-v1"))
    return parser


def _build_watch_map(games: list[PcGameEntry]) -> dict[str, list[Path]]:
    """O wrapper sincroniza jogos no início/fim; o watcher só monitora jogos sem wrapper."""
    return {
        game.slug: [Path(directory) for directory in game.save_dirs]
        for game in games
        if game.enabled and game.save_dirs and not game.wrapped and not game.auto_sync_disabled
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )

    cfg_path = _expand_path(args.config)
    if args.heroic_refresh or (args.scan and not args.dry_run):
        if not args.dry_run:
            agent = None if args.no_auto_wrap else resolve_persistent_sync_bin(Path(sys.argv[0]).resolve())
            changed = refresh_heroic(cfg_path, agent, import_new=not args.known_only)
            if args.heroic_refresh and changed:
                print("heroic-updated")
        if args.heroic_refresh:
            return 0
    config = PcSyncConfig.from_file(cfg_path)
    if args.bind_set is not None or args.review_set or args.choose_set or args.import_from is not None:
        try:
            adapter = _set_agent()
        except ImportError:
            print("Reinstale o agente pelo MemCard Desktop para usar conjuntos.", file=sys.stderr)
            return 2
        return adapter.set_cli(
            args, config,
            lambda g: acquire_game_lock(config.state_dir, ".session-" + g.slug, timeout_s=0),
            lambda g: is_pc_game_running(g) != "stopped",
            blocked=lambda g: _heroic_sync_blocked(g, _heroic_install(g)),
        )
    state = _load_state(config.state_dir)
    backend = RclonePcBackend(
        config.remote,
        rclone_bin=resolve_memcard_tool("rclone", config.rclone_bin, "MEMCARD_RCLONE_BIN"),
    )
    ludusavi = LudusaviRunner(
        resolve_memcard_tool("ludusavi", config.ludusavi_bin, "MEMCARD_LUDUSAVI_BIN")
    )

    if args.self_update:
        ok, msg = check_and_apply_self_update(backend=backend, agent_url=config.agent_url)
        print(msg)
        return 0 if ok or "mais recente" in msg else 1

    def _merge_discovered_and_autowrap(
        *,
        sync_bin: Path,
        dry_run: bool = False,
        allow_auto_wrap: bool = True,
    ) -> tuple[list[PcGameEntry], int, bool]:
        found = scan_installed_pc_games(ludusavi_bin=config.ludusavi_bin)
        existing_map = {g.slug: g for g in config.games}
        canon_map: dict[str, PcGameEntry] = {}
        appid_map: dict[str, PcGameEntry] = {}
        for g in config.games:
            ck = canonical_game_key(g.name)
            if ck and ck not in canon_map:
                canon_map[ck] = g
            for aid in _collect_game_numeric_ids(g):
                if aid not in appid_map:
                    appid_map[aid] = g
        for entry in found:
            entry_canon = canonical_game_key(entry.name)
            entry_ids = _collect_game_numeric_ids(entry)
            existing = existing_map.get(entry.slug)
            if existing is None and entry_canon:
                existing = canon_map.get(entry_canon)
            if existing is None:
                for aid in entry_ids:
                    if aid in appid_map:
                        existing = appid_map[aid]
                        break
            if existing is not None:
                if name_has_release_noise(existing.name) and not name_has_release_noise(entry.name):
                    old_slug = existing.slug
                    existing.name = entry.name
                    if old_slug in existing_map and existing_map[old_slug] is existing:
                        del existing_map[old_slug]
                    existing_map[existing.slug] = existing
                if entry.save_dirs:
                    existing.save_dirs = entry.save_dirs
                if entry.exe_path and not existing.exe_path:
                    existing.exe_path = entry.exe_path
                if entry.launcher != "ludusavi" and not existing.heroic:
                    existing.launcher = entry.launcher
                    if entry.app_id:
                        existing.app_id = entry.app_id
                    if entry.app_ids:
                        existing.app_ids = list(
                            dict.fromkeys([*existing.app_ids, *entry.app_ids])
                        )
                    if entry.config_path:
                        existing.config_path = entry.config_path
                    existing.is_non_steam = entry.is_non_steam or existing.is_non_steam
                    if entry.shortcuts_vdf_path:
                        existing.shortcuts_vdf_path = entry.shortcuts_vdf_path
                existing.pre_registered = existing.pre_registered and entry.pre_registered
            else:
                config.games.append(entry)
                existing_map[entry.slug] = entry
                if entry_canon and entry_canon not in canon_map:
                    canon_map[entry_canon] = entry
                for aid in entry_ids:
                    if aid not in appid_map:
                        appid_map[aid] = entry
        config.games, _merged_dups = deduplicate_pc_game_entries(config.games)
        for cg in config.games:
            if _hydrate_install_dir_saves_for_game(cg):
                cg.pre_registered = False
        wrapped_now = 0
        steam_pending = False
        persistent_bin = resolve_persistent_sync_bin(sync_bin) if (allow_auto_wrap and config.auto_wrap) else None
        if persistent_bin is not None:
            wrapped_now, steam_pending = apply_wrappers_to_games(
                config.games, sync_bin=persistent_bin, dry_run=dry_run
            )
        if not dry_run:
            config.save(cfg_path)
        return found, wrapped_now, steam_pending

    sync_bin = Path(sys.argv[0]).resolve()

    if args.scan:
        found, wrapped_now, steam_pending = _merge_discovered_and_autowrap(
            sync_bin=sync_bin,
            dry_run=args.dry_run,
            allow_auto_wrap=not args.no_auto_wrap,
        )
        print(
            f"Descobertos {len(found)} jogo(s) de PC via Ludusavi "
            f"(total no config: {len(config.games)}, Steam Cloud aplicado agora: {wrapped_now})."
        )
        if steam_pending:
            print("  [info] Steam está aberta; wrappers da Steam serão aplicados automaticamente ao fechar a Steam.")
        for g in config.games:
            tag = " ☁ Steam Cloud" if g.wrapped else ""
            print(f"  - {g.name} [{g.launcher}{':' + g.app_id if g.app_id else ''}]{tag}")
        publish_pc_client_status(backend, config, [], dry_run=args.dry_run)
        return 0

    if args.status:
        print(f"MemCard PC Sync v{AGENT_VERSION} · remote={config.remote} · jogos={len(config.games)}")
        for g in config.games:
            gs = state.get("games", {}).get(g.slug, {})
            ts = gs.get("last_synced_at") or "nunca"
            wrap_tag = "wrapped" if g.wrapped else "manual"
            if g.pre_registered and ts == "nunca" and not g.save_dirs and not g.custom_save_paths:
                print(f"  - {g.name} [{g.launcher}] ({wrap_tag}) · pré-registrado · aguardando 1º save")
            else:
                print(f"  - {g.name} [{g.launcher}] ({wrap_tag}) · último sync: {ts}")
        return 0

    if args.repair_proton:
        if not args.dry_run and _is_steam_running():
            print(
                "Steam está em execução; feche a Steam antes de reparar prefixos compatdata.",
                file=sys.stderr,
            )
            return 2
        repaired_items = repair_all_steam_proton_prefixes(
            safety_root=config.state_dir / "safety",
            dry_run=args.dry_run,
        )
        if not repaired_items:
            print("Nenhum prefixo Proton corrompido encontrado.")
            return 0
        for pfx_path, ok, msg in repaired_items:
            status_tag = "OK" if ok else "FALHA"
            print(f"[{status_tag}] {pfx_path}: {msg}")
        return 0 if all(ok for _, ok, _ in repaired_items) else 1

    if args.purge_local or args.clear_sync_state:
        if not args.game:
            parser.error("--purge-local/--clear-sync-state requer --game.")
        target = _find_config_game(config.games, args.game) or PcGameEntry(
            name=args.game.strip()
        )
        removed_files, removed_safety = purge_local_pc_game_saves(
            target,
            config=config,
            ludusavi=ludusavi,
            state=state,
            purge_files=bool(args.purge_local),
            dry_run=args.dry_run,
        )
        print(
            f"[{target.name}] purged={removed_files} arquivo(s), "
            f"safety={removed_safety} backup(s), state_cleared=True"
        )
        return 0

    if args.install_wrappers or args.unwrap:
        if args.game:
            matched = _find_config_game(config.games, args.game)
            if matched is None:
                print(f"Jogo não encontrado na configuração: {args.game}", file=sys.stderr)
                return 1
            targets = [matched]
        else:
            targets = list(config.games)
        before_state = [g.to_dict() for g in targets]
        if args.install_wrappers:
            if args.game:
                for g in targets:
                    g.auto_sync_disabled = False
            persistent_bin = resolve_persistent_sync_bin(sync_bin)
            if persistent_bin is None:
                print(
                    "Instale o agente em ~/.local/bin/memcard-pc-sync antes de aplicar wrappers "
                    "(caminho temporário de AppImage não pode ser gravado em launchers).",
                    file=sys.stderr,
                )
                return 1
            changed, steam_pending = apply_wrappers_to_games(
                targets, sync_bin=persistent_bin, dry_run=args.dry_run
            )
            if steam_pending:
                if not args.dry_run and [g.to_dict() for g in targets] != before_state:
                    config.save(cfg_path)
                print(
                    "Steam está em execução; feche a Steam completamente para aplicar os wrappers pendentes.",
                    file=sys.stderr,
                )
                return 2
        else:
            for g in targets:
                g.auto_sync_disabled = True
            has_steam_target = any(
                g.launcher == "steam" and (g.app_id or g.app_ids) for g in targets
            )
            if has_steam_target and _is_steam_running():
                if not args.dry_run and [g.to_dict() for g in targets] != before_state:
                    config.save(cfg_path)
                print(
                    "Steam está em execução; feche a Steam para remover os wrappers.",
                    file=sys.stderr,
                )
                return 2
            changed = remove_wrappers_from_games(
                targets,
                desktop_game_names={g.name for g in targets} if args.game else None,
            )
        if (changed or [g.to_dict() for g in targets] != before_state) and not args.dry_run:
            config.save(cfg_path)
        verb = "aplicado(s)" if args.install_wrappers else "removido(s)"
        scope = f" para {len(targets)} jogo(s) escolhido(s)" if args.game else " em todos os jogos"
        print(f"{changed} wrapper(s) {verb}{scope}.")
        return 0

    if args.wrap:
        cmd = list(args.command or [])
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
        if not args.game or not cmd:
            parser.error("Use: memcard-pc-sync --game \"Nome do Jogo\" --wrap -- <comando>")
        target = _find_config_game(config.games, args.game) or PcGameEntry(
            name=args.game.strip(), wrapped=True
        )
        if args.heroic_session:
            install = _heroic_install(target)
            if (not install or install["app_id"] != args.heroic_session
                    or os.environ.get("HEROIC_APP_NAME", args.heroic_session) != args.heroic_session
                    or os.environ.get("HEROIC_APP_RUNNER", install["runner"]) != install["runner"]):
                logger.error("O vínculo do Heroic mudou. Confira o jogo antes de sincronizar.")
                return 1
            if not args.dry_run and target.enabled and not target.auto_sync_disabled and install["status"] == "ready":
                ensure_ludusavi_roots(
                    heroic_only=True, heroic_dir=Path(install["config_path"]).parent.parent
                )
        else:
            forwarded = _forward_steam_to_heroic(target, cmd, config, dry_run=args.dry_run)
            if forwarded is not None:
                return forwarded
        before_target = target.to_dict()
        rc = run_wrapped_game(
            target,
            cmd,
            config=config,
            backend=backend,
            ludusavi=ludusavi,
            state=state,
            dry_run=args.dry_run,
        )
        if not args.dry_run and before_target["pre_registered"] and not target.pre_registered:
            # Never write a pre-launch copy of the configuration after a long session.
            try:
                snapshot = cfg_path.read_bytes()
                document = json.loads(snapshot)
                latest = PcSyncConfig.from_dict(document)
                current = _find_config_game(latest.games, target.name)
                if current and current.to_dict() == before_target and latest.remote == config.remote:
                    current.pre_registered = False
                    if current.heroic and not current.save_dirs:
                        entry_state = _load_state(config.state_dir).get("games", {}).get(current.slug, {})
                        current.save_dirs = [d for d in entry_state.get("ludusavi_resolved_dirs", [])
                                             if Path(d).is_dir()]
                    matches = [row for row in document.get("games", []) if isinstance(row, dict)
                               and row.get("name") == current.name]
                    if len(matches) == 1 and cfg_path.read_bytes() == snapshot:
                        matches[0]["pre_registered"] = False
                        if current.heroic and current.save_dirs:
                            matches[0]["save_dirs"] = current.save_dirs
                        _atomic_write_json(cfg_path, document)
            except (OSError, ValueError, TypeError) as exc:
                logger.warning("Não foi possível atualizar o cadastro de %s: %s", target.name, exc)
        return rc

    if args.watch:
        watch_map = _build_watch_map(config.games)
        games_by_slug = {g.slug: g for g in config.games}
        watcher = LocalDirWatcher(watch_map, enable_inotify=not args.no_inotify)
        _release_startup_memory()
        event_queue = BoundedWatcherQueue(journal=None if args.dry_run else config.state_dir / "pc-pending.sqlite3")
        stop_event = threading.Event()
        deferred_games: set[str] = set()
        counters = {"success": 0, "error": 0, "last_event_at": None}

        status_writer = WatcherStatusWriter()

        def _publish_status(state_label: str, paused_until: str | None = None, control: dict | None = None) -> None:
            ctrl = control or load_watcher_control(config.state_dir)
            status_writer.write(
                config.state_dir,
                {
                    "state": state_label,
                    "queue_len": event_queue.snapshot_len(),
                    "deferred_games": sorted(deferred_games),
                    "backoff_games": event_queue.backoff_games(),
                    "paused_until": paused_until,
                    "pause_during_gameplay": bool(ctrl.get("pause_during_gameplay", True)),
                    "sync_on_game_close": bool(ctrl.get("sync_on_game_close", True)),
                    "sync_success_count": counters["success"],
                    "sync_error_count": counters["error"],
                    "last_event_at": counters["last_event_at"],
                    "watcher_backend": "inotify" if watcher.using_inotify else "mtime_adaptive",
                },
            )

        def _worker_loop() -> None:
            last_steam_check = time.monotonic()
            last_update_check = time.monotonic()
            last_deferred_check = time.monotonic()
            last_agent_marker = ""
            was_steam_running = _is_steam_running()
            if config.auto_update and not args.dry_run:
                try:
                    last_agent_marker = backend.stat_root_file(f"{REMOTE_AGENT_DIR}/version.json") or ""
                except Exception:
                    last_agent_marker = ""

            while not stop_event.is_set():
                control = load_watcher_control(config.state_dir)
                paused, paused_until = _is_watcher_paused(control)
                if paused:
                    _publish_status("paused", paused_until=paused_until, control=control)
                    stop_event.wait(2.0)
                    continue

                now_m = time.monotonic()
                pause_during_gameplay = bool(control.get("pause_during_gameplay", True))

                # Recheck deferred active games every 10s without touching save files
                if deferred_games and (now_m - last_deferred_check >= 10.0):
                    last_deferred_check = now_m
                    for slug in list(deferred_games):
                        g = games_by_slug.get(slug)
                        if g is None or is_pc_game_running(g) != "running":
                            deferred_games.discard(slug)
                            event_queue.enqueue(slug, now_ts=now_m)

                ready_slugs = event_queue.pop_ready(config.save_debounce_seconds, now_ts=now_m)
                if ready_slugs:
                    results: list[PcSyncResult] = []
                    for slug in ready_slugs:
                        if stop_event.is_set():
                            break
                        if slug.startswith("wrap:"):
                            g = _pc_pending_game(slug, config, cfg_path)
                            if g is None:
                                event_queue.retry(slug)
                                continue
                        else:
                            g = games_by_slug.get(slug)
                            if g is None or slug not in watch_map:
                                event_queue.complete(slug)
                                continue
                        if _set_dir(config, g).exists() and not slug.startswith("wrap:"):
                            if _pc_pending_game(_pc_pending_key(config, g),config,cfg_path) is None:
                                event_queue.retry(slug)
                                continue
                        if pause_during_gameplay or _set_dir(config, g).exists():
                            proc_state = is_pc_game_running(g)
                            if proc_state == "running":
                                deferred_games.add(slug)
                                _publish_status("paused_gameplay", control=control)
                                continue
                            stability_s = 10.0 if proc_state == "unknown" else 3.0
                        else:
                            stability_s = 3.0

                        try:
                            with acquire_game_lock(config.state_dir, ".session-" + g.slug, timeout_s=0):
                                if wait_for_stable_save_dir(
                                    [Path(d) for d in g.save_dirs], stability_seconds=stability_s,
                                    stop_event=stop_event,
                                ) is None:
                                    event_queue.enqueue(slug)
                                    continue
                                if slug.startswith("wrap:") and _pc_pending_game(slug, config, cfg_path) is None:
                                    event_queue.retry(slug)
                                    continue
                                r = sync_pc_game(
                                    g, config=config, backend=backend, ludusavi=ludusavi, state=state,
                                    session_held=True, mode="sync", dry_run=args.dry_run,
                                )
                        except TimeoutError:
                            event_queue.retry(slug)
                            continue
                        except Exception as exc:
                            r = PcSyncResult(g.name, "error", str(exc))
                        results.append(r)
                        print(f"[{g.name}] {r.action}: {r.detail}")
                        if r.action in {"offline_local", "error"}:
                            counters["error"] += 1
                            event_queue.retry(slug)
                        else:
                            counters["success" if r.status() in {"ok", "empty"} else "error"] += 1
                            event_queue.complete(slug)

                    if results:
                        try:
                            publish_pc_client_status(backend, config, results)
                        except Exception:
                            pass

                state_label = "paused_gameplay" if deferred_games else "running"
                _publish_status(state_label, control=control)

                if config.auto_wrap and (now_m - last_steam_check >= 30.0):
                    last_steam_check = now_m
                    steam_now = _is_steam_running()
                    if was_steam_running and not steam_now:
                        persistent_bin = resolve_persistent_sync_bin(sync_bin)
                        w_cnt = 0
                        if persistent_bin is not None:
                            w_cnt, _ = apply_wrappers_to_games(
                                config.games, sync_bin=persistent_bin, check_steam_running=False
                            )
                        if w_cnt:
                            config.save(cfg_path)
                            publish_pc_client_status(backend, config, [])
                            print(f"[auto-wrap] Steam fechada — {w_cnt} jogo(s) ativado(s) como Steam Cloud.")
                    was_steam_running = steam_now

                if config.auto_update and not args.dry_run and (now_m - last_update_check >= 180.0):
                    last_update_check = now_m
                    try:
                        marker = backend.stat_root_file(f"{REMOTE_AGENT_DIR}/version.json") or ""
                        if marker and marker != last_agent_marker:
                            last_agent_marker = marker
                            ok, msg = check_and_apply_self_update(
                                backend=backend, agent_url=config.agent_url
                            )
                            if ok:
                                print(f"[auto-update] {msg} Reiniciando...")
                                os.execv(sys.executable, [sys.executable, *sys.argv])
                    except Exception:
                        pass

                stop_event.wait(1.0)

        worker = threading.Thread(target=_worker_loop, name="memcard-pc-worker", daemon=True)
        worker.start()
        try:
            print(
                f"MemCard PC Sync v{AGENT_VERSION} monitorando {len(watch_map)} jogo(s) "
                f"(backend={'inotify' if watcher.using_inotify else 'mtime_adaptive'})..."
            )
            while True:
                dirty = watcher.wait_dirty_slugs(timeout_s=2.0)
                if dirty:
                    now_ts = time.monotonic()
                    counters["last_event_at"] = datetime.now(timezone.utc).isoformat()
                    for slug in dirty:
                        event_queue.enqueue(slug, now_ts=now_ts)
        except KeyboardInterrupt:
            return 0
        finally:
            stop_event.set()
            watcher.close()
            worker.join(timeout=5.0)
            _publish_status("stopped")
            if not getattr(worker, "is_alive", lambda: False)():
                event_queue.close()

    # Sync padrão (um jogo ou todos configurados)
    if not args.game and (config.auto_discover or config.auto_wrap):
        try:
            allow_wrap = not args.no_auto_wrap
            if config.auto_discover:
                _merge_discovered_and_autowrap(
                    sync_bin=sync_bin,
                    dry_run=args.dry_run,
                    allow_auto_wrap=allow_wrap,
                )
            elif allow_wrap and config.auto_wrap:
                persistent_bin = resolve_persistent_sync_bin(sync_bin)
                if persistent_bin is not None:
                    w_cnt, _ = apply_wrappers_to_games(
                        config.games, sync_bin=persistent_bin, dry_run=args.dry_run
                    )
                    if w_cnt and not args.dry_run:
                        config.save(cfg_path)
        except Exception as exc:
            logger.debug("Auto-discover/auto-wrap ignorado neste ciclo: %s", exc)

    archive_arg = ""
    if args.archive:
        if not args.game:
            parser.error("--archive requer --game.")
        try:
            archive_arg = _validate_archive_filename(args.archive)
        except ValueError as exc:
            parser.error(str(exc))

    targets = (
        [
            _find_config_game(config.games, args.game)
            or PcGameEntry(name=args.game.strip())
        ]
        if args.game
        else list(config.games)
    )
    explicit_transfer = bool(args.force_pull or args.force_push or archive_arg)
    before_games_snapshot = [g.to_dict() for g in config.games]
    results: list[PcSyncResult] = []
    has_error = False
    for g in targets:
        t0 = time.monotonic()
        r = sync_pc_game(
            g,
            config=config,
            backend=backend,
            ludusavi=ludusavi,
            state=state,
            mode=args.mode,
            force_pull=args.force_pull,
            force_push=args.force_push,
            dry_run=args.dry_run,
            archive_name=archive_arg or None,
        )
        if r.action in {"pushed", "pulled", "up_to_date"}:
            g.pre_registered = False
        dur_ms = int((time.monotonic() - t0) * 1000)
        results.append(r)
        print(f"[{g.name}] {r.action}: {r.detail}")
        failed_here = r.status() in {"error", "conflict"} or (
            explicit_transfer and r.status() == "empty"
        )
        if failed_here:
            has_error = True
        if not args.dry_run:
            _write_status_and_event(
                config.state_dir,
                game=g.name,
                phase="manual",
                status="error" if failed_here and r.status() == "empty" else r.status(),
                message=r.detail or r.action,
                origin="manual",
                duration_ms=dur_ms,
                last_error=r.detail if failed_here else "",
                active_game=None,
            )
    if not args.dry_run and [g.to_dict() for g in config.games] != before_games_snapshot:
        config.save(cfg_path)
    publish_pc_client_status(backend, config, results, dry_run=args.dry_run)
    return 1 if has_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
