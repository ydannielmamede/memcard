#!/usr/bin/env python3
"""Sincronização bidirecional de saves entre Nintendo Switch (JKSV via WebDAV) e PC (recomps/emuladores).

Usa apenas a biblioteca padrão do Python 3 + `rclone` configurado para `/jksv/`.

Exemplos:
  # Sincronizar todos os jogos configurados em ~/.config/memcard/switch-sync.json
  python3 scripts/switch-pc-sync.py

  # Puxar ou enviar um jogo específico
  python3 scripts/switch-pc-sync.py --game "Super Mario Odyssey" --pull
  python3 scripts/switch-pc-sync.py --game "Super Mario Odyssey" --push

  # Wrapper estilo Steam Cloud (puxa antes de abrir, envia ao fechar)
  python3 scripts/switch-pc-sync.py --game "Super Mario Odyssey" --wrap -- /caminho/do/OdysseyRecomp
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
import contextlib
import ctypes
import ctypes.util
import fnmatch
import hashlib
import io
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
import urllib
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

logger = logging.getLogger("memcard.switch_sync")

AGENT_VERSION = "2.6.21"

if sys.platform == "win32":
    DEFAULT_CONFIG_PATH = (
        Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        / "memcard"
        / "switch-sync.json"
    )
    DEFAULT_STATE_DIR = (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        / "memcard"
        / "switch-sync"
    )
    DEFAULT_RECOMP_SCAN_ROOTS: tuple[str, ...] = (
        "%APPDATA%",
        "%LOCALAPPDATA%",
        "~/Documents",
        "~/Games",
    )
elif sys.platform == "darwin":
    DEFAULT_CONFIG_PATH = Path.home() / ".config" / "memcard" / "switch-sync.json"
    DEFAULT_STATE_DIR = (
        Path.home() / "Library" / "Application Support" / "memcard" / "switch-sync"
    )
    DEFAULT_RECOMP_SCAN_ROOTS = (
        "~/Library/Application Support",
        "~/.local/share",
        "~/.config",
        "~/Games",
    )
else:
    DEFAULT_CONFIG_PATH = Path.home() / ".config" / "memcard" / "switch-sync.json"
    DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "memcard" / "switch-sync"
    DEFAULT_RECOMP_SCAN_ROOTS = (
        "~/.local/share",
        "~/.config",
        "~/Games",
        "~/.var/app",
    )

DEFAULT_REMOTE = "memcard-jksv:"
DEFAULT_PC_PREFIX = "PC - "
KNOWN_DEVICE_PREFIXES = ("pc - ", "android - ")
REMOTE_CONFIG_FILENAME = ".memcard-switch-sync.json"
REMOTE_STATUS_FILENAME = ".memcard-pc-status.json"
REMOTE_CLIENTS_DIR = ".memcard-clients"
REMOTE_CONFLICTS_DIR = ".memcard-conflicts"
REMOTE_DELETED_DIR = ".memcard-deleted"
REMOTE_AGENT_VERSION_PATH = ".memcard-agent/version.json"
REMOTE_AGENT_SCRIPT_PATH = ".memcard-agent/switch-pc-sync.py"
DEFAULT_WATCH_INTERVAL = 5.0
MAX_WATCH_INTERVAL = 30.0
EMULATOR_DESKTOP_HINTS: dict[str, tuple[str, ...]] = {
    "eden": ("eden",),
    "ryujinx": ("ryujinx",),
    "sudachi": ("sudachi",),
    "citron": ("citron",),
    "yuzu": ("yuzu",),
    "retroarch": ("retroarch",),
}
MOUNTED_DRIVE_FSTYPES = {
    "ext2",
    "ext3",
    "ext4",
    "btrfs",
    "xfs",
    "f2fs",
    "zfs",
    "jfs",
    "reiserfs",
    "bcachefs",
    "ntfs",
    "ntfs3",
    "fuse",
    "fuseblk",
    "exfat",
    "vfat",
}
SYSTEM_MOUNT_EXACT = {
    "/",
    "/boot",
    "/boot/efi",
    "/efi",
    "/home",
    "/var",
    "/usr",
    "/opt",
    "/tmp",
    "/srv",
    "/etc",
    "/root",
    "/snap",
    "/nix",
    "/swap",
}
SYSTEM_MOUNT_PREFIXES = (
    "/boot/",
    "/var/",
    "/usr/",
    "/proc",
    "/sys",
    "/dev",
    "/run/snapd",
    "/run/user/",
    "/snap/",
    "/nix/",
    "/etc/",
)
DEFAULT_DESKTOP_DIRS = (
    "~/.local/share/applications",
    "~/Desktop",
    "~/Área de Trabalho",
)
VALID_INITIAL_POLICIES = {"ask", "newest", "prefer_switch", "prefer_pc"}
META_FILENAMES = {".nx_save_meta.bin", ".jksv_meta"}
DEFAULT_IGNORE_PATTERNS = [".DS_Store", "Thumbs.db", "*.tmp", "*.part", "*.bak"]
MAX_LOCAL_BACKUPS = 10
MAX_ZIP_ENTRIES = 100_000
MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
NX_META_HEADER_STRUCT = struct.Struct("<4sBQ")
SWITCH_TID_RE = re.compile(r"^[0-9a-fA-F]{16}$")

GENERIC_SAVE_FILENAMES = {
    "save.dat",
    "save.bin",
    "save.sav",
    "save.json",
    "data.sav",
    "data.bin",
    "config.ini",
    "config.json",
    "settings.json",
    "settings.ini",
    "options.ini",
    "options.json",
    "user.dat",
    "profile.dat",
    "metadata.json",
    "state.json",
}
RECOMP_SCAN_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".cache",
    "cache",
    "caches",
    "shadercache",
    "shader_cache",
    "shaders",
    "shader",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "trash",
    "icons",
    "fonts",
    "themes",
    "locale",
    "locales",
    "man",
    "doc",
    "docs",
    "steam",
    "flatpak",
    "applications",
    "mime",
    "vulkan",
    "mesa_shader_cache",
    "nvidia",
    "chromium",
    "google-chrome",
    "firefox",
    "mozilla",
    "code",
    "electron",
    "discord",
    "spotify",
    "telegramdesktop",
    "retroarch",
    "memcard",
    "dolphin-emu",
    "pcsx2",
    "ppsspp",
    "rpcs3",
    "cemu",
    "citra-emu",
    "azahar",
    "eden",
    "yuzu",
    "sudachi",
    "citron",
    "ryujinx",
    "hydra-games",
    "steamapps",
    "compatdata",
    "pfx",
    "drive_c",
    "windows",
    "program files",
    "program files (x86)",
    "common",
    "depotcache",
    "downloading",
    "workshop",
    "unrealengine",
    "engine",
    "paks",
    "movies",
    "videos",
    "cutscenes",
    "audio",
    "sound",
    "sounds",
    "music",
    "textures",
    "models",
    "meshes",
    "i18n",
    "target",
    "dist",
    "build",
    "runtime",
    "repo",
    "ryujinx",
    "longshot",
    "nand",
    "bis",
    "romfs",
    "exefs",
    "logs",
    "log",
    "crash",
    "crashes",
    "backups",
    "backup",
    "save-tx",
    "save_tx",
    "savetx",
    "staging",
    "tmp",
    "temp",
    "lost+found",
    "$recycle.bin",
    "system volume information",
    "steamlibrary",
    "steamapps",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "timeshift",
    "msocache",
    "perflogs",
    "boot",
    "efi",
}
NAME_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "bros",
    "edition",
    "deluxe",
    "definitive",
    "recomp",
    "save",
    "saves",
    "user",
    "data",
    "game",
    "games",
    "local",
    "share",
    "config",
    "home",
    "var",
    "app",
    "linux",
    "x64",
    "x86",
    "appimage",
}


def extract_title_id_from_nx_meta(data: bytes) -> str | None:
    """Extrai o Title ID (16 hex maiúsculos) do cabeçalho binário `.nx_save_meta.bin` do JKSV."""
    if len(data) < NX_META_HEADER_STRUCT.size:
        return None
    magic, _revision, app_id = NX_META_HEADER_STRUCT.unpack_from(data, 0)
    if magic != b"JKSV" or app_id == 0:
        return None
    return f"{app_id:016X}"


def slugify_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "game"


def _expand_path(raw: str) -> Path:
    return Path(os.path.expandvars(raw)).expanduser()


def _matches_any(rel_posix: str, patterns: tuple[str, ...]) -> bool:
    name = PurePosixPath(rel_posix).name
    for pat in patterns:
        if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_posix, pat):
            return True
    return False


def _is_meta_file(rel_posix: str) -> bool:
    return PurePosixPath(rel_posix).name.lower() in META_FILENAMES


def _safe_zip_member(name: str) -> str | None:
    norm = name.replace("\\", "/").lstrip("/")
    if not norm or norm.endswith("/"):
        return None
    parts = PurePosixPath(norm).parts
    if not parts or any(p in {"", ".", ".."} for p in parts):
        return None
    return "/".join(parts)


class SyncLockBusyError(RuntimeError):
    """Levantada quando outra instância do agente já detém o lock local."""


@contextlib.contextmanager
def acquire_local_lock(
    state_dir: Path,
    *,
    blocking: bool = True,
    timeout: float | None = 30.0,
    poll_interval: float = 0.1,
):
    """Lock exclusivo entre processos locais (timer, --watch e --wrap) protegendo state.json e syncs."""
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / ".sync.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    acquired = False
    deadline = (time.monotonic() + timeout) if (blocking and timeout is not None) else None

    try:
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                if msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    acquired = True
                    break
                acquired = True
                break
            except (BlockingIOError, OSError) as exc:
                if not blocking:
                    raise SyncLockBusyError(
                        f"Outra instância do switch-pc-sync já está ativa ({lock_path})."
                    ) from exc
                if deadline is not None and time.monotonic() >= deadline:
                    raise SyncLockBusyError(
                        f"Tempo esgotado aguardando lock local ({lock_path})."
                    ) from exc
                time.sleep(max(0.02, poll_interval))

        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except OSError:
            pass
        yield lock_path
    finally:
        if acquired:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass


def detect_os_tag() -> str:
    """Retorna identificador curto do SO atual (`linux`, `android`, `windows`, `macos`)."""
    if os.environ.get("TERMUX_VERSION") or Path("/data/data/com.termux").is_dir():
        return "android"
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _hostname() -> str:
    if sys.platform.startswith("linux"):
        return os.uname().nodename
    import platform
    import socket

    return socket.gethostname() or platform.node()


def get_client_device_id(config: "SyncConfig | None" = None) -> str:
    """Retorna um device_id estável por máquina para telemetria em `.memcard-clients/<id>.json`."""
    if config is not None and config.device_id:
        return slugify_name(config.device_id)
    host = (_hostname() or "device").strip()
    os_tag = detect_os_tag()
    return slugify_name(f"{host}-{os_tag}")


def _clean_desktop_env() -> dict[str, str]:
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


def _is_usable_rclone_path(raw: str) -> bool:
    return (
        bool(raw)
        and not _is_ephemeral_mount_path(raw)
        and os.path.isfile(raw)
        and os.access(raw, os.X_OK)
    )


def notify_desktop(
    title: str,
    body: str,
    *,
    urgency: str = "normal",
    enabled: bool = True,
) -> bool:
    """Envia notificação desktop (Linux gdbus/notify-send sanitizado, macOS osascript, Windows toast)."""
    if not enabled:
        return False
    if sys.platform == "darwin":
        osascript = shutil.which("osascript")
        if not osascript:
            return False
        safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
        safe_body = body.replace("\\", "\\\\").replace('"', '\\"')
        try:
            proc = subprocess.run(
                [
                    osascript,
                    "-e",
                    f'display notification "{safe_body}" with title "{safe_title}"',
                ],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            return proc.returncode == 0
        except Exception as exc:
            logger.debug("Falha ao notificar no macOS: %s", exc)
        return False

    if sys.platform == "win32":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            return False
        safe_title = title.replace("'", "''")
        safe_body = body.replace("'", "''")
        script = (
            "[void][System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms');"
            "$n=New-Object System.Windows.Forms.NotifyIcon;"
            "$n.Icon=[System.Drawing.SystemIcons]::Information;"
            "$n.Visible=$true;"
            f"$n.ShowBalloonTip(3000,'{safe_title}','{safe_body}',[System.Windows.Forms.ToolTipIcon]::Info);"
            "Start-Sleep -Milliseconds 3500;$n.Dispose()"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(
                [ps, "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            return True
        except Exception as exc:
            logger.debug("Falha ao notificar no Windows: %s", exc)
        return False

    clean_env = _clean_desktop_env()
    urg_byte = {"low": "0", "normal": "1", "critical": "2"}.get(urgency, "1")
    gdbus_bin = shutil.which("gdbus", path=clean_env.get("PATH"))
    if gdbus_bin:
        try:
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
                    "emblem-synchronizing",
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
            logger.warning("gdbus falhou ao notificar (rc=%s)", proc.returncode)
        except Exception as exc:
            logger.warning("Falha ao chamar gdbus: %s", exc)

    binary = shutil.which("notify-send", path=clean_env.get("PATH"))
    if not binary:
        return False
    try:
        proc = subprocess.run(
            [binary, "-u", urgency, "-a", "MemCard", "--", title, body],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=clean_env,
            timeout=5,
        )
        if proc.returncode == 0:
            return True
        logger.warning("notify-send falhou ao notificar (rc=%s)", proc.returncode)
    except Exception as exc:
        logger.warning("Falha ao chamar notify-send: %s", exc)
    return False


def _find_running_processes_linux(targets: list[str], proc_root: Path = Path("/proc")) -> list[str]:
    if not proc_root.is_dir():
        return []
    my_pid = str(os.getpid())
    found: set[str] = set()
    for entry in proc_root.iterdir():
        if not entry.name.isdigit() or entry.name == my_pid:
            continue
        comm = ""
        cmdline_parts: list[str] = []
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip().lower()
        except OSError:
            pass
        try:
            raw_cmd = (entry / "cmdline").read_bytes()
            cmdline_parts = [
                part.decode("utf-8", errors="ignore")
                for part in raw_cmd.split(b"\x00")
                if part
            ]
        except OSError:
            pass

        exe_name = Path(cmdline_parts[0]).name.lower() if cmdline_parts else ""
        if exe_name.startswith("python") and any(
            ("switch-pc-sync.py" in a or "memcard-switch-sync" in a)
            for a in cmdline_parts
        ):
            continue

        for target in targets:
            if (
                target == comm
                or target == exe_name
                or (comm and target in comm)
                or (exe_name and target in exe_name)
            ):
                found.add(target)

    return sorted(found)


def _parse_windows_tasklist_csv(output: str, targets: list[str], my_pid: int | None = None) -> list[str]:
    """Extrai processos correspondentes da saída CSV de `tasklist /FO CSV /NH`."""
    found: set[str] = set()
    pid_str = str(my_pid if my_pid is not None else os.getpid())
    import csv

    reader = csv.reader(io.StringIO(output or ""))
    for row in reader:
        if len(row) < 2:
            continue
        image_name = row[0].strip().lower()
        proc_pid = row[1].strip()
        if not image_name or proc_pid == pid_str:
            continue
        stem = image_name[:-4] if image_name.endswith(".exe") else image_name
        for target in targets:
            t_stem = target[:-4] if target.endswith(".exe") else target
            if (
                target == image_name
                or t_stem == stem
                or target in image_name
                or (t_stem and t_stem in stem)
            ):
                found.add(target)
    return sorted(found)


def _find_running_processes_windows(targets: list[str]) -> list[str]:
    tasklist_bin = shutil.which("tasklist") or "tasklist"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [tasklist_bin, "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
            creationflags=creationflags,
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    return _parse_windows_tasklist_csv(proc.stdout, targets)


def _parse_posix_ps_output(output: str, targets: list[str], my_pid: int | None = None) -> list[str]:
    """Extrai processos correspondentes da saída de `ps -ax -o pid=,comm=,args=` (macOS/BSD)."""
    found: set[str] = set()
    pid_str = str(my_pid if my_pid is not None else os.getpid())
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        proc_pid = parts[0].strip()
        if proc_pid == pid_str:
            continue
        comm = Path(parts[1].strip()).name.lower()
        args_str = parts[2].strip() if len(parts) >= 3 else ""
        args_low = args_str.lower()
        if comm.startswith("python") and (
            "switch-pc-sync.py" in args_low or "memcard-switch-sync" in args_low
        ):
            continue
        exe_token = Path(args_str.split()[0]).name.lower() if args_str else ""
        for target in targets:
            if (
                target == comm
                or target == exe_token
                or (comm and target in comm)
                or (exe_token and target in exe_token)
            ):
                found.add(target)
    return sorted(found)


def _find_running_processes_posix_ps(targets: list[str]) -> list[str]:
    ps_bin = shutil.which("ps")
    if not ps_bin:
        return []
    try:
        proc = subprocess.run(
            [ps_bin, "-ax", "-o", "pid=,comm=,args="],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except Exception:
        return []
    if proc.returncode != 0:
        return []
    return _parse_posix_ps_output(proc.stdout, targets)


def find_running_processes(process_names: tuple[str, ...]) -> list[str]:
    """Verifica de forma cross-platform (Linux /proc, Windows tasklist, macOS ps) se algum processo está ativo."""
    if not process_names:
        return []
    targets = [p.strip().lower() for p in process_names if p.strip()]
    if not targets:
        return []

    if sys.platform == "win32":
        return _find_running_processes_windows(targets)
    if Path("/proc").is_dir():
        return _find_running_processes_linux(targets)
    return _find_running_processes_posix_ps(targets)


@dataclass(frozen=True)
class GameMapping:
    name: str
    jksv_folder: str
    local_dir: Path
    process_names: tuple[str, ...] = ()
    required_files: tuple[str, ...] = ()
    slot_map: dict[str, str] = field(default_factory=dict)
    ignore_patterns: tuple[str, ...] = tuple(DEFAULT_IGNORE_PATTERNS)
    jksv_profile: str = ""
    enabled: bool = True
    conflict_policy: str = ""  # "" (inherit) | ask | newest | prefer_switch | prefer_pc

    @property
    def slug(self) -> str:
        return slugify_name(self.name)

    @property
    def reverse_slot_map(self) -> dict[str, str]:
        return {v: k for k, v in self.slot_map.items()}

    def pc_to_switch_rel(self, rel_posix: str) -> str:
        return self.slot_map.get(rel_posix, rel_posix)

    def switch_to_pc_rel(self, rel_posix: str) -> str:
        return self.reverse_slot_map.get(rel_posix, rel_posix)


@dataclass(frozen=True)
class EmulatorSaveRoot:
    """Pasta raiz de saves de emulador de Switch no PC (ex.: Eden/Yuzu/Sudachi) para auto-casamento por Title ID."""

    name: str
    root_dir: Path
    process_names: tuple[str, ...] = ()
    create_missing: bool = False
    enabled: bool = True


@dataclass(frozen=True)
class SyncConfig:
    remote: str
    state_dir: Path
    pc_prefix: str
    games: tuple[GameMapping, ...]
    emulator_save_roots: tuple[EmulatorSaveRoot, ...] = ()
    auto_discover_recomps: bool = False
    auto_scan_mounted_drives: bool = True
    recomp_scan_roots: tuple[Path, ...] = tuple(
        _expand_path(p) for p in DEFAULT_RECOMP_SCAN_ROOTS
    )
    recomp_exclude_dirs: tuple[str, ...] = ()
    initial_conflict_policy: str = "ask"
    remote_config_sync: bool = True
    auto_wrap_desktop: bool = True
    save_debounce_seconds: float = 0.0
    jksv_profile: str = ""
    game_profiles: dict[str, str] = field(default_factory=dict)
    config_updated_at: str = ""
    remote_scan_requested_at: str = ""
    pc_zip_mode: str = "timestamped"
    cleanup_old_pc_zips: bool = False
    preserve_local_paths: bool = False
    notify_on_sync: bool = False
    auto_update: bool = True
    device_id: str = ""
    agent_url: str = ""
    wrap_emulators: bool = False

    def profile_for_folder(self, jksv_folder: str) -> str:
        """Retorna o perfil JKSV configurado para uma pasta específica (ou o perfil global)."""
        target = (jksv_folder or "").strip().lower()
        if target and self.game_profiles:
            for folder_key, prof in self.game_profiles.items():
                if folder_key.strip().lower() == target and prof.strip():
                    return prof.strip()
        return self.jksv_profile.strip()

    @classmethod
    def from_dict(cls, raw: dict) -> "SyncConfig":
        if not isinstance(raw, dict):
            raise ValueError("Configuração JSON deve ser um objeto { ... }.")
        remote = str(raw.get("remote") or DEFAULT_REMOTE).strip()
        if remote and not remote.endswith((":", "/")):
            remote += ":"
        state_dir = _expand_path(str(raw.get("state_dir") or DEFAULT_STATE_DIR))
        pc_prefix = str(raw.get("pc_prefix", DEFAULT_PC_PREFIX))

        auto_discover_recomps = bool(raw.get("auto_discover_recomps", False))
        auto_scan_mounted_drives = bool(raw.get("auto_scan_mounted_drives", True))
        raw_scan_roots = raw.get("recomp_scan_roots")
        if isinstance(raw_scan_roots, list) and raw_scan_roots:
            recomp_scan_roots = tuple(
                _expand_path(str(p).strip())
                for p in raw_scan_roots
                if str(p).strip()
            )
        else:
            recomp_scan_roots = tuple(
                _expand_path(p) for p in DEFAULT_RECOMP_SCAN_ROOTS
            )

        raw_exclude_dirs = raw.get("recomp_exclude_dirs")
        recomp_exclude_dirs = (
            tuple(str(p).strip() for p in raw_exclude_dirs if str(p).strip())
            if isinstance(raw_exclude_dirs, list)
            else ()
        )

        policy = str(raw.get("initial_conflict_policy") or "ask").strip().lower()
        if policy not in VALID_INITIAL_POLICIES:
            policy = "ask"

        remote_config_sync = bool(raw.get("remote_config_sync", True))
        auto_wrap_desktop = bool(raw.get("auto_wrap_desktop", True))
        jksv_profile = str(raw.get("jksv_profile") or "").strip()
        config_updated_at = str(raw.get("updated_at") or "").strip()
        remote_scan_requested_at = str(raw.get("remote_scan_requested_at") or "").strip()
        pc_zip_mode = str(raw.get("pc_zip_mode") or "timestamped").strip().lower()
        if pc_zip_mode not in {"fixed", "timestamped"}:
            pc_zip_mode = "timestamped"
        cleanup_old_pc_zips = bool(raw.get("cleanup_old_pc_zips", False))
        preserve_local_paths = bool(raw.get("preserve_local_paths", False))
        notify_on_sync = bool(raw.get("notify_on_sync", False))
        auto_update = bool(raw.get("auto_update", True))
        device_id = str(raw.get("device_id") or "").strip()
        agent_url = str(raw.get("agent_url") or "").strip()
        wrap_emulators = bool(raw.get("wrap_emulators", False))
        raw_game_profiles = raw.get("game_profiles") or {}
        game_profiles: dict[str, str] = {}
        if isinstance(raw_game_profiles, dict):
            for k, v in raw_game_profiles.items():
                fk = str(k or "").strip().strip("/")
                fv = str(v or "").strip()
                if fk and fv:
                    game_profiles[fk] = fv
        try:
            save_debounce = max(0.0, float(raw.get("save_debounce_seconds", 0.0)))
        except (TypeError, ValueError):
            save_debounce = 0.0

        emulator_roots: list[EmulatorSaveRoot] = []
        for idx, item in enumerate(raw.get("emulator_save_roots") or []):
            if not isinstance(item, dict):
                raise ValueError(f"Entrada emulator_save_roots inválida no índice {idx}.")
            emu_name = str(item.get("name") or f"Emulator {idx + 1}").strip()
            root_raw = str(item.get("root_dir") or "").strip()
            if not root_raw:
                continue
            emulator_roots.append(
                EmulatorSaveRoot(
                    name=emu_name,
                    root_dir=_expand_path(root_raw),
                    process_names=tuple(
                        str(p) for p in (item.get("process_names") or [])
                    ),
                    create_missing=bool(item.get("create_missing", False)),
                    enabled=bool(item.get("enabled", True)),
                )
            )

        games: list[GameMapping] = []
        for idx, item in enumerate(raw.get("games") or []):
            if not isinstance(item, dict):
                raise ValueError(f"Entrada de jogo inválida no índice {idx}.")
            name = str(item.get("name") or item.get("jksv_folder") or "").strip()
            jksv_folder = str(item.get("jksv_folder") or name).strip().strip("/")
            local_raw = str(item.get("local_dir") or "").strip()
            if not name or not jksv_folder or not local_raw:
                raise ValueError(
                    f"Jogo no índice {idx} precisa de 'name', 'jksv_folder' e 'local_dir'."
                )
            slot_map_raw = item.get("slot_map") or {}
            if not isinstance(slot_map_raw, dict):
                raise ValueError(f"'slot_map' inválido em '{name}'.")
            slot_map = {
                str(k).replace("\\", "/").lstrip("/"): str(v).replace("\\", "/").lstrip("/")
                for k, v in slot_map_raw.items()
            }
            if len(set(slot_map.values())) != len(slot_map):
                raise ValueError(f"'slot_map' em '{name}' tem destinos duplicados.")

            ignore_extra = item.get("ignore_patterns")
            ignore_patterns = (
                tuple(str(p) for p in ignore_extra)
                if isinstance(ignore_extra, list)
                else tuple(DEFAULT_IGNORE_PATTERNS)
            )
            games.append(
                GameMapping(
                    name=name,
                    jksv_folder=jksv_folder,
                    local_dir=_expand_path(local_raw),
                    process_names=tuple(str(p) for p in (item.get("process_names") or [])),
                    required_files=tuple(
                        str(f).replace("\\", "/").lstrip("/")
                        for f in (item.get("required_files") or [])
                    ),
                    slot_map=slot_map,
                    ignore_patterns=ignore_patterns,
                    jksv_profile=str(item.get("jksv_profile") or "").strip(),
                    enabled=bool(item.get("enabled", True)),
                )
            )
        return cls(
            remote=remote,
            state_dir=state_dir,
            pc_prefix=pc_prefix,
            games=tuple(games),
            emulator_save_roots=tuple(emulator_roots),
            auto_discover_recomps=auto_discover_recomps,
            auto_scan_mounted_drives=auto_scan_mounted_drives,
            recomp_scan_roots=recomp_scan_roots,
            recomp_exclude_dirs=recomp_exclude_dirs,
            initial_conflict_policy=policy,
            remote_config_sync=remote_config_sync,
            auto_wrap_desktop=auto_wrap_desktop,
            save_debounce_seconds=save_debounce,
            jksv_profile=jksv_profile,
            game_profiles=game_profiles,
            config_updated_at=config_updated_at,
            remote_scan_requested_at=remote_scan_requested_at,
            pc_zip_mode=pc_zip_mode,
            cleanup_old_pc_zips=cleanup_old_pc_zips,
            preserve_local_paths=preserve_local_paths,
            notify_on_sync=notify_on_sync,
            auto_update=auto_update,
            device_id=device_id,
            agent_url=agent_url,
            wrap_emulators=wrap_emulators,
        )

    @classmethod
    def from_file(cls, path: Path) -> "SyncConfig":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(raw)


@dataclass(frozen=True)
class RemoteZipEntry:
    name: str
    mod_time: str
    size: int


def resolve_memcard_rclone_bin(configured: str = "rclone") -> str:
    """Resolve persistent managed rclone before env/PATH and reject ephemeral AppImage mounts."""
    clean_cfg = (configured or "").strip()
    if clean_cfg and clean_cfg != "rclone" and _is_usable_rclone_path(clean_cfg):
        return clean_cfg
    xdg_data = os.environ.get("XDG_DATA_HOME")
    data_base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    managed = data_base / "memcard-desktop" / "tools" / "rclone"
    if _is_usable_rclone_path(str(managed)):
        return str(managed)
    env_path = (os.environ.get("MEMCARD_RCLONE_BIN") or "").strip()
    if _is_usable_rclone_path(env_path):
        return env_path
    found = shutil.which("rclone")
    if found and _is_usable_rclone_path(found):
        return found
    return "rclone"


class RcloneBackend:
    """Wrapper mínimo em cima do CLI `rclone` para listar, baixar e enviar `.zip` no WebDAV."""

    def __init__(self, remote: str, rclone_bin: str = "rclone"):
        self.remote = remote
        self.rclone_bin = resolve_memcard_rclone_bin(rclone_bin)
        self._http_probe_loaded = False
        self._http_base_url: str | None = None
        self._http_auth_header: str | None = None

    def _init_http_probe(self) -> None:
        """Resolve URL/credenciais WebDAV do remote rclone 1 vez para probes HTTP HEAD (ETag) leves no --watch."""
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
            if not url:
                return
            if subpath.strip("/"):
                url = f"{url}/{subpath.strip('/')}"
            user = str(cfg.get("user") or "").strip()
            obscured_pass = str(cfg.get("pass") or "").strip()
            raw_pass = ""
            if obscured_pass:
                rev = subprocess.run(
                    [self.rclone_bin, "reveal", obscured_pass],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5,
                )
                if rev.returncode == 0:
                    raw_pass = rev.stdout.rstrip("\r\n")
            self._http_base_url = url
            if user and raw_pass:
                token = base64.b64encode(f"{user}:{raw_pass}".encode("utf-8")).decode("ascii")
                self._http_auth_header = f"Basic {token}"
        except Exception:
            self._http_base_url = None
            self._http_auth_header = None

    def _stat_root_file_http(self, filename: str) -> str | None:
        self._init_http_probe()
        if not self._http_base_url:
            return None
        if sys.platform.startswith("linux") and filename in (REMOTE_CONFIG_FILENAME, REMOTE_AGENT_VERSION_PATH):
            try:
                if __package__:
                    from .memcard_sets.probe import marker as probe_marker
                else:
                    from memcard_sets.probe import marker as probe_marker
                return probe_marker(self._http_base_url, filename, self._http_auth_header)
            except (ImportError, FileNotFoundError):
                pass  # Standalone agent or no system curl.
        import urllib.request

        url = f"{self._http_base_url}/{filename.lstrip('/')}"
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
            if exc.code == 404:
                return ""
            return None
        except Exception:
            return None

    def _remote_folder(self, jksv_folder: str) -> str:
        base = self.remote.rstrip("/")
        folder = jksv_folder.strip("/")
        if base.endswith(":"):
            return f"{base}{folder}"
        return f"{base}/{folder}"

    def _remote_file(self, jksv_folder: str, filename: str) -> str:
        return f"{self._remote_folder(jksv_folder)}/{filename}"

    def list_folders(self) -> list[str]:
        """Lista todas as pastas de jogos existentes na raiz de `/jksv/`."""
        return self.list_subfolders("")

    def list_subfolders(self, jksv_folder: str) -> list[str]:
        """Lista subpastas dentro de `/jksv/` ou `/jksv/<jksv_folder>/`."""
        target = self._remote_folder(jksv_folder) if jksv_folder else self.remote.rstrip("/")
        proc = subprocess.run(
            [self.rclone_bin, "lsjson", "--dirs-only", target],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            if "directory not found" in stderr.lower() or "not found" in stderr.lower():
                return []
            raise RuntimeError(f"Erro ao listar pastas em '{target}' via rclone: {stderr}")
        items = json.loads(proc.stdout or "[]")
        return sorted(
            str(item.get("Name") or "").strip("/")
            for item in items
            if item.get("IsDir")
            and str(item.get("Name") or "").strip("/")
            and not str(item.get("Name") or "").strip("/").startswith(".")
        )

    def empty_remote_folders(self) -> set[str]:
        """One short-lived listing for the first pass over a large, empty library.

        Only directories positively identified as empty are eligible. Any error,
        nested directory, game file or pending panel decision keeps the normal scan.
        """
        if os.path.isabs(self.remote):
            return set()
        try:
            with tempfile.TemporaryFile() as listing:
                proc = subprocess.run(
                    [self.rclone_bin, "lsjson", self.remote, "--recursive", "--max-depth", "2",
                     "--no-modtime", "--no-mimetype", "--checkers", "4"],
                    stdout=listing, stderr=subprocess.DEVNULL, check=False, timeout=12,
                )
                if proc.returncode or listing.tell() > 1024 * 1024:
                    return set()
                listing.seek(0)
                rows = json.load(listing)
            if not isinstance(rows, list):
                return set()
            known = set()
            occupied = set()
            for item in rows:
                path = item["Path"]
                if not isinstance(path, str) or not path or path.startswith("/"):
                    return set()
                folder, slash, _ = path.partition("/")
                if slash and folder in {REMOTE_DELETED_DIR, REMOTE_CONFLICTS_DIR}:
                    return set()
                if not slash and item["IsDir"] is True:
                    known.add(folder)
                else:
                    occupied.add(folder.casefold())
            return {name for name in known if name.casefold() not in occupied}
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
            return set()

    def list_zips(self, jksv_folder: str) -> list[RemoteZipEntry]:
        target = self._remote_folder(jksv_folder)
        if os.path.isabs(self.remote):
            # Preserve rclone's timestamp spelling for existing archives. Only
            # short-circuit a successful scan of an empty local destination.
            try:
                with os.scandir(target) as entries:
                    if not any(item.name.lower().endswith(".zip") for item in entries):
                        return []
            except FileNotFoundError:
                if not Path(self.remote).is_dir():
                    raise
                return []
        proc = subprocess.run(
            [self.rclone_bin, "lsjson", "--files-only", target],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            if "directory not found" in stderr.lower() or "not found" in stderr.lower():
                return []
            raise RuntimeError(f"Erro ao listar '{target}' via rclone: {stderr}")

        items = json.loads(proc.stdout or "[]")
        entries: list[RemoteZipEntry] = []
        for item in items:
            if item.get("IsDir"):
                continue
            name = str(item.get("Name") or "")
            if not name.lower().endswith(".zip"):
                continue
            entries.append(
                RemoteZipEntry(
                    name=name,
                    mod_time=str(item.get("ModTime") or ""),
                    size=int(item.get("Size") or 0),
                )
            )
        entries.sort(key=lambda e: (e.mod_time, e.name))
        return entries

    def download_file(self, jksv_folder: str, filename: str, dest: Path) -> None:
        src = self._remote_file(jksv_folder, filename)
        dest.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self.rclone_bin, "copyto", src, str(dest)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Erro ao baixar '{src}' via rclone: {(proc.stderr or '').strip()}"
            )

    def upload_file(self, src: Path, jksv_folder: str, filename: str) -> None:
        dest = self._remote_file(jksv_folder, filename)
        proc = subprocess.run(
            [self.rclone_bin, "copyto", "--ignore-times", str(src), dest],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Erro ao enviar '{dest}' via rclone: {(proc.stderr or '').strip()}"
            )

        # Verify before acknowledging the base or pruning any older fixed-mode ZIP.
        with tempfile.TemporaryDirectory(prefix="memcard-receipt-") as tmp:
            receipt = Path(tmp) / "received.zip"
            self.download_file(jksv_folder, filename, receipt)
            with src.open("rb") as sent, receipt.open("rb") as received:
                while True:
                    block = sent.read(128 * 1024)
                    if received.read(128 * 1024) != block:
                        raise OSError(f"Falha na confirmação do conteúdo de {filename}.")
                    if not block:
                        break

    def delete_file(self, jksv_folder: str, filename: str) -> None:
        target = self._remote_file(jksv_folder, filename)
        proc = subprocess.run(
            [self.rclone_bin, "deletefile", target],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            logger.debug(
                "Não foi possível remover '%s': %s",
                target,
                (proc.stderr or "").strip(),
            )

    def download_root_file(self, filename: str, dest: Path) -> bool:
        """Baixa um arquivo da raiz de `/jksv/` (ex.: `.memcard-switch-sync.json`). Retorna False se não existir."""
        base = self.remote.rstrip("/")
        src = f"{base}{filename}" if base.endswith(":") else f"{base}/{filename}"
        if os.path.isabs(self.remote):
            try:
                os.lstat(src)
            except FileNotFoundError:
                if not Path(self.remote).is_dir():
                    raise
                return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self.rclone_bin, "copyto", src, str(dest)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and dest.is_file():
            return True
        stderr = (proc.stderr or "").lower()
        if any(tok in stderr for tok in ("not found", "doesn't exist", "404")):
            return False
        logger.debug("Não foi possível baixar '%s': %s", src, (proc.stderr or "").strip())
        return False

    def upload_root_file(self, src: Path, filename: str) -> None:
        """Envia um arquivo para a raiz de `/jksv/` (ex.: `.memcard-pc-status.json`)."""
        base = self.remote.rstrip("/")
        dest = f"{base}{filename}" if base.endswith(":") else f"{base}/{filename}"
        proc = subprocess.run(
            [self.rclone_bin, "copyto", "--ignore-times", str(src), dest],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Erro ao enviar '{dest}' via rclone: {(proc.stderr or '').strip()}"
            )

    def stat_root_file(self, filename: str) -> str | None:
        """Retorna um token de versão (ETag/Last-Modified via HTTP HEAD ou ModTime|Size via rclone), ou None."""
        if os.path.isabs(self.remote):
            try:
                info = (Path(self.remote) / filename.lstrip("/")).stat()
            except FileNotFoundError:
                return None
            return f"{info.st_mtime_ns}|{info.st_size}"
        http_marker = self._stat_root_file_http(filename)
        if http_marker is not None:
            return http_marker or None

        base = self.remote.rstrip("/")
        target = f"{base}{filename}" if base.endswith(":") else f"{base}/{filename}"
        proc = subprocess.run(
            [self.rclone_bin, "lsjson", "--files-only", target],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return None
        try:
            items = json.loads(proc.stdout or "[]")
        except ValueError:
            return None
        for item in items:
            if not item.get("IsDir"):
                return f"{item.get('ModTime', '')}|{item.get('Size', '')}"
        return None


def _hash_payload_map(files: dict[str, bytes]) -> str:
    """Calcula SHA-256 determinístico sobre o conjunto ordenado (caminho_switch -> bytes)."""
    if not files:
        return ""
    h = hashlib.sha256()
    for rel in sorted(files):
        data = files[rel]
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(hashlib.sha256(data).digest())
        h.update(b"\n")
    return h.hexdigest()


def collect_local_payload(game: GameMapping) -> dict[str, bytes]:
    """Lê arquivos de save em `game.local_dir`, já mapeados para caminhos do Switch/JKSV."""
    if not game.local_dir.is_dir():
        return {}

    payload: dict[str, bytes] = {}
    for root, dirnames, filenames in os.walk(game.local_dir):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fname in sorted(filenames):
            full = Path(root) / fname
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(game.local_dir).as_posix()
            if _is_meta_file(rel) or _matches_any(rel, game.ignore_patterns):
                continue
            switch_rel = game.pc_to_switch_rel(rel)
            if switch_rel in payload or _safe_zip_member(switch_rel) != switch_rel:
                raise ValueError(f"Mapeamento de slot inválido ou duplicado: {switch_rel}")
            payload[switch_rel] = full.read_bytes()
    return payload


def read_jksv_zip(
    zip_path: Path, ignore_patterns: tuple[str, ...], *, strict: bool = False
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Lê um `.zip` do JKSV e separa (arquivos_de_save, arquivos_de_metadados)."""
    saves: dict[str, bytes] = {}
    meta: dict[str, bytes] = {}
    import zipfile

    with zipfile.ZipFile(zip_path, "r") as zf:
        entries = zf.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise ValueError("ZIP excedeu o limite de entradas.")
        total_size = sum(max(0, int(info.file_size)) for info in entries)
        if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ValueError("ZIP excedeu o limite de tamanho descompactado.")
        for info in entries:
            if info.is_dir():
                continue
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("Link simbólico não permitido no ZIP de save.")
            safe_rel = _safe_zip_member(info.filename)
            if strict and (safe_rel is None or safe_rel != info.filename.replace("\\", "/")
                           or safe_rel in saves):
                raise ValueError(f"Entrada inválida ou repetida no save: {info.filename}")
            if safe_rel is None:
                logger.warning("Entrada insegura ignorada no zip: %s", info.filename)
                continue
            data = zf.read(info)
            if _is_meta_file(safe_rel):
                if strict and PurePosixPath(safe_rel).name in meta:
                    raise ValueError(f"Metadados ambíguos no save: {safe_rel}")
                meta[PurePosixPath(safe_rel).name] = data
                continue
            if _matches_any(safe_rel, ignore_patterns):
                continue
            saves[safe_rel] = data
    return saves, meta


def write_jksv_zip(
    dest_zip: Path,
    payload: dict[str, bytes],
    meta_files: dict[str, bytes],
) -> None:
    """Empacota `payload` + metadados preservados (ex.: `.nx_save_meta.bin`) em um `.zip`."""
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    import zipfile

    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for meta_name in sorted(meta_files):
            zf.writestr(meta_name, meta_files[meta_name])
        for rel in sorted(payload):
            zf.writestr(rel, payload[rel])


def validate_required_files(game: GameMapping, payload: dict[str, bytes]) -> list[str]:
    if not game.required_files:
        return []
    present_lower = {k.lower() for k in payload}
    return [req for req in game.required_files if req.lower() not in present_lower]


def _load_state(state_file: Path) -> dict:
    if not state_file.is_file():
        return {"games": {}}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("games"), dict):
            return data
    except Exception as exc:
        logger.warning("Estado corrompido em %s (%s); iniciando limpo.", state_file, exc)
    return {"games": {}}


def _save_state(state_file: Path, state: dict) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".state-", dir=state_file.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_path, state_file)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _cache_meta_files(state_dir: Path, slug: str, meta_files: dict[str, bytes]) -> None:
    if not meta_files:
        return
    meta_dir = state_dir / "meta" / slug
    meta_dir.mkdir(parents=True, exist_ok=True)
    for name, data in meta_files.items():
        (meta_dir / name).write_bytes(data)


def _load_cached_meta(state_dir: Path, slug: str) -> dict[str, bytes]:
    meta_dir = state_dir / "meta" / slug
    if not meta_dir.is_dir():
        return {}
    cached: dict[str, bytes] = {}
    for entry in sorted(meta_dir.iterdir()):
        if entry.is_file() and entry.name.lower() in META_FILENAMES:
            cached[entry.name] = entry.read_bytes()
    return cached


def _backup_local_dir(state_dir: Path, game: GameMapping) -> Path | None:
    if not game.local_dir.is_dir():
        return None
    has_files = any(p.is_file() for p in game.local_dir.rglob("*"))
    if not has_files:
        return None

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_root = state_dir / "backups" / game.slug
    backup_dest = backup_root / stamp
    suffix = 1
    while backup_dest.exists():
        backup_dest = backup_root / f"{stamp}-{suffix}"
        suffix += 1
    backup_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(game.local_dir, backup_dest, symlinks=True)

    # Mantém apenas os últimos MAX_LOCAL_BACKUPS
    existing = sorted(p for p in backup_root.iterdir() if p.is_dir())
    for old in existing[:-MAX_LOCAL_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)
    return backup_dest


def _restore_targets(game: GameMapping, payload: dict[str, bytes]) -> dict[str, bytes]:
    targets: dict[str, bytes] = {}
    paths: set[str] = set()
    for switch_rel, data in payload.items():
        rel = game.switch_to_pc_rel(switch_rel)
        if (_safe_zip_member(rel) != rel or ":" in rel or game.pc_to_switch_rel(rel) != switch_rel
                or _matches_any(rel, game.ignore_patterns) or _is_meta_file(rel)):
            raise ValueError(f"Destino inválido para {switch_rel}")
        path = game.local_dir
        for part in PurePosixPath(rel).parts:
            path = path / part
            if path.is_symlink():
                raise ValueError(f"Link simbólico no destino de {rel}")
        if path.exists() and not path.is_file():
            raise ValueError(f"Destino ocupado para {rel}")
        key = rel.casefold()
        if key in paths:
            raise ValueError(f"Destinos de save duplicados: {rel}")
        paths.add(key)
        targets[rel] = data
    for key in paths:
        if any(parent.as_posix() in paths for parent in PurePosixPath(key).parents):
            raise ValueError(f"Arquivo e diretório no mesmo caminho: {key}")
    return targets


def _apply_payload_to_local(game: GameMapping, payload: dict[str, bytes]) -> None:
    targets = _restore_targets(game, payload)
    game.local_dir.mkdir(parents=True, exist_ok=True)
    for pc_rel, data in targets.items():
        dest = (game.local_dir / pc_rel).resolve()
        dest.relative_to(game.local_dir.resolve())
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".pull-", dir=dest.parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, dest)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    # Defer removal of obsolete managed slots until every replacement succeeded.
    for root, dirnames, filenames in os.walk(game.local_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            full = Path(root) / fname
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(game.local_dir).as_posix()
            if _is_meta_file(rel) or _matches_any(rel, game.ignore_patterns):
                continue
            if rel not in targets:
                full.unlink(missing_ok=True)


def _newest_local_mtime(game: GameMapping) -> float:
    """Retorna o maior mtime (epoch segundos) entre os arquivos gerenciados em `game.local_dir`."""
    if not game.local_dir.is_dir():
        return 0.0
    newest = 0.0
    for root, dirnames, filenames in os.walk(game.local_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            full = Path(root) / fname
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(game.local_dir).as_posix()
            if _is_meta_file(rel) or _matches_any(rel, game.ignore_patterns):
                continue
            try:
                mt = full.stat().st_mtime
                if mt > newest:
                    newest = mt
            except OSError:
                pass
    return newest


def _parse_remote_mtime(raw: str) -> float | None:
    """Converte ModTime retornado pelo rclone (ISO-8601 ou inteiro ns/s) para epoch segundos."""
    text = (raw or "").strip()
    if not text:
        return None
    if text.isdigit():
        val = int(text)
        if val > 10**15:
            return val / 1e9
        if val > 10**12:
            return val / 1e3
        return float(val)
    try:
        iso = text[:-1] + "+00:00" if text.endswith("Z") else text
        # Python 3.11+ fromisoformat handles fractional seconds, trim >6 digits if needed
        iso = re.sub(r"(\.\d{6})\d+", r"\1", iso)
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _is_jksv_auto_backup(zip_name: str) -> bool:
    """Detecta backups automáticos pré-restauração criados pelo JKSV (`AUTO - <Perfil> - <data>.zip`)."""
    low = (zip_name or "").strip().lower()
    return low.startswith(("auto - ", "auto-", "auto_"))


def _zip_matches_profile(zip_name: str, profile: str, pc_prefix: str = DEFAULT_PC_PREFIX) -> bool:
    """Verifica se um `.zip` do JKSV pertence ao perfil informado (case-insensitive)."""
    if _is_jksv_auto_backup(zip_name):
        return False
    prof = (profile or "").strip().lower()
    if not prof:
        return True
    stem = zip_name[:-4].lower() if zip_name.lower().endswith(".zip") else zip_name.lower()

    def _starts_with_token(text: str, token: str) -> bool:
        if text == token:
            return True
        for sep in (" - ", " -", "-", "_", " "):
            if text.startswith(token + sep):
                return True
        return False

    if _starts_with_token(stem, prof):
        return True
    prefixes = list(KNOWN_DEVICE_PREFIXES)
    pfx = (pc_prefix or "").lower()
    if pfx and pfx not in prefixes:
        prefixes.append(pfx)
    for dev_pfx in prefixes:
        if stem.startswith(dev_pfx):
            after_pfx = stem[len(dev_pfx):].lstrip()
            if _starts_with_token(after_pfx, prof):
                return True
    return False


def _build_pc_zip_name(
    pc_prefix: str, profile: str, stamp: str, *, mode: str = "fixed"
) -> str:
    """Monta o nome do `.zip` enviado pelo PC (`PC - Daniel.zip` no modo fixo ou com timestamp)."""
    prof = (profile or "").strip()
    if mode == "fixed":
        if prof:
            return f"{pc_prefix}{prof}.zip"
        return f"{pc_prefix}Latest.zip"
    if prof:
        return f"{pc_prefix}{prof} - {stamp}.zip"
    return f"{pc_prefix}{stamp}.zip"


def _is_old_pc_zip_for_profile(
    filename: str, keep_name: str, pc_prefix: str, profile: str
) -> bool:
    """Identifica `.zip` antigos gerados pelo PC para o mesmo perfil (nunca apaga backups do Switch)."""
    low = filename.lower()
    if low == keep_name.lower() or not low.endswith(".zip"):
        return False
    pfx = (pc_prefix or "").lower()
    if not pfx or not low.startswith(pfx):
        return False
    prof = (profile or "").strip()
    if prof:
        return _zip_matches_profile(filename, prof, pc_prefix)
    # Sem perfil: apaga apenas zips datados genéricos `PC - YYYY-...zip`
    after_pfx = low[len(pfx):].lstrip()
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}", after_pfx))


def _resolve_remote_folder_and_zips(
    backend: RcloneBackend,
    jksv_folder: str,
    profile: str,
    pc_prefix: str,
) -> tuple[str, list[RemoteZipEntry]]:
    """Lista `.zip` filtrados pelo perfil (ignorando backups `AUTO - ` do JKSV); suporta prefixo ou subpasta."""
    all_entries = [
        e for e in backend.list_zips(jksv_folder) if not _is_jksv_auto_backup(e.name)
    ]
    prof = (profile or "").strip()
    if not prof:
        return jksv_folder, all_entries

    matched = [e for e in all_entries if _zip_matches_profile(e.name, prof, pc_prefix)]
    if matched:
        return jksv_folder, matched

    # Fallback: verifica se existe subpasta `<jksv_folder>/<perfil>/` (case-insensitive)
    if hasattr(backend, "list_subfolders"):
        try:
            subs = backend.list_subfolders(jksv_folder)
        except Exception:
            subs = []
        for sub in subs:
            if sub.lower() == prof.lower():
                sub_folder = f"{jksv_folder}/{sub}"
                return sub_folder, [
                    e
                    for e in backend.list_zips(sub_folder)
                    if not _is_jksv_auto_backup(e.name)
                ]

    return jksv_folder, []


@dataclass
class GameSyncResult:
    game: str
    action: str  # up_to_date, pulled, pushed, conflict, skipped_running, skipped_disabled, error
    detail: str = ""
    remote_zip: str = ""


def _session_dir(config: SyncConfig, game: GameMapping) -> Path:
    root = str(game.local_dir.resolve())
    return config.state_dir / "sessions" / hashlib.sha256(root.encode()).hexdigest()


def _session_active(config: SyncConfig, game: GameMapping) -> bool:
    # Watcher and timer already hold the state lock through their transfers.
    directory = _session_dir(config, game)
    if not directory.exists():
        return False
    try:
        with acquire_local_lock(directory, blocking=False):
            return False
    except SyncLockBusyError:
        return True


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


def _switch_pending_key(config: SyncConfig, game: GameMapping, profile: str | None = None) -> str:
    if profile is None:
        profile = game.jksv_profile or config.profile_for_folder(game.jksv_folder) or ""
    binding = [config.remote, config.pc_prefix, game.name, game.jksv_folder, profile.strip(),
               str(game.local_dir.resolve()), game.slot_map, game.required_files, game.ignore_patterns,
               config.initial_conflict_policy, game.conflict_policy, config.pc_zip_mode]
    if (stamp := _set_binding(config, game)) is not None:
        binding.append(stamp)
    digest = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
    return f"wrap:{game.slug}:{digest}"


def _queue_switch_session(config: SyncConfig, game: GameMapping, profile: str | None) -> None:
    try:
        BoundedSwitchQueue.submit(config.state_dir / "switch-pending.sqlite3",
                                  _switch_pending_key(config, game, profile))
    except (OSError, sqlite3.Error) as exc:
        logger.error("[%s] Falha ao agendar nova tentativa: %s", game.name, exc)


def _switch_pending_game(key: str, config: SyncConfig, games: list[GameMapping]) -> GameMapping | None:
    matches = [g for g in games if g.slug == key.split(":")[1]]
    if len(matches) == 1 and matches[0].enabled and _switch_pending_key(config, matches[0]) == key:
        return matches[0]
    return None


def sync_game(
    game: GameMapping,
    *,
    config: SyncConfig,
    backend: RcloneBackend,
    state: dict,
    mode: str = "sync",  # sync | pull | push
    force_pull: bool = False,
    force_push: bool = False,
    dry_run: bool = False,
    ignore_running: bool = False,
    profile_override: str | None = None,
    process_checker=find_running_processes,
    session_held: bool = False,
    empty_at_start: set[str] | None = None,
) -> GameSyncResult:
    if not game.enabled:
        return GameSyncResult(game=game.name, action="skipped_disabled", detail="Jogo desativado.")

    if not session_held and (mode == "sync" or _set_dir(config, game).exists()) and _session_active(config, game):
        return GameSyncResult(game.name, "skipped_running", "Sessão aberta pelo atalho.")
    if not ignore_running:
        running = process_checker(game.process_names)
        if running:
            msg = f"Processo em execução ({', '.join(running)}); sync adiado para evitar corrupção."
            logger.warning("[%s] %s", game.name, msg)
            return GameSyncResult(game=game.name, action="skipped_running", detail=msg)
        if (
            mode == "sync"
            and config.save_debounce_seconds > 0
            and not force_pull
            and not force_push
        ):
            newest_local = _newest_local_mtime(game)
            if newest_local and (time.time() - newest_local) < config.save_debounce_seconds:
                msg = (
                    f"Save modificado há menos de {config.save_debounce_seconds:.0f}s; "
                    "sync adiado para evitar leitura durante gravação."
                )
                logger.info("[%s] %s", game.name, msg)
                return GameSyncResult(game=game.name, action="skipped_running", detail=msg)

    effective_profile = (
        profile_override.strip()
        if profile_override is not None
        else (game.jksv_profile or config.profile_for_folder(game.jksv_folder) or "").strip()
    )

    if _set_dir(config, game).exists():
        try:
            action, detail = _set_agent().synchronize(
                config, game, effective_profile, dry_run=dry_run, forced=force_pull or force_push)
        except ImportError:
            action, detail = "error", "Reinstale o agente com suporte a conjuntos."
        return GameSyncResult(game.name, "error" if action == "offline_local" else action, detail)

    games_state = state.setdefault("games", {})
    gstate = dict(games_state.get(game.slug) or {})
    last_synced_hash = str(gstate.get("last_synced_hash") or "")
    last_remote_zip = str(gstate.get("last_remote_zip") or "")
    last_remote_mtime = str(gstate.get("last_remote_mtime") or "")
    last_profile = str(gstate.get("last_profile") or "")
    profile_switched = bool(effective_profile or last_profile) and (
        last_profile.lower() != effective_profile.lower()
    )

    local_payload = collect_local_payload(game)
    local_hash = _hash_payload_map(local_payload)
    recovery = _session_dir(config, game) / "restore.json"
    if recovery.is_file():
        interrupted = json.loads(recovery.read_text(encoding="utf-8"))
        if local_hash in (interrupted["before"], interrupted["after"]):
            if not dry_run:
                recovery.unlink()
        elif not force_pull:
            return GameSyncResult(game.name, "conflict", "Restauração interrompida. Confira a cópia em "
                                  + (interrupted.get("backup") or str(config.state_dir)))

    if (empty_at_start and game.jksv_folder in empty_at_start and mode == "sync"
            and not effective_profile and not gstate and not force_pull and not force_push
            and not local_payload and game.local_dir.is_dir() and not game.local_dir.is_symlink()
            and not any(game.local_dir.iterdir())):
        return GameSyncResult(game.name, "up_to_date", "Aguardando o primeiro save.")

    remote_folder, remote_entries = _resolve_remote_folder_and_zips(
        backend, game.jksv_folder, effective_profile, config.pc_prefix
    )
    latest_remote = remote_entries[-1] if remote_entries else None

    remote_payload: dict[str, bytes] | None = None
    remote_meta: dict[str, bytes] = {}
    remote_hash = ""

    if latest_remote is not None:
        same_as_last_remote = (
            not profile_switched
            and latest_remote.name == last_remote_zip
            and latest_remote.mod_time == last_remote_mtime
            and bool(last_synced_hash)
        )
        if (same_as_last_remote and mode == "sync" and not force_pull
                and local_hash == last_synced_hash and config.pc_zip_mode != "fixed"):
            remote_hash = last_synced_hash
        else:
            with tempfile.TemporaryDirectory(prefix="memcard-jksv-") as tmpdir:
                zip_tmp = Path(tmpdir) / latest_remote.name
                backend.download_file(remote_folder, latest_remote.name, zip_tmp)
                remote_payload, remote_meta = read_jksv_zip(zip_tmp, game.ignore_patterns, strict=True)
                remote_hash = _hash_payload_map(remote_payload)
                if not dry_run and remote_meta:
                    _cache_meta_files(config.state_dir, game.slug, remote_meta)

    local_changed = bool(local_hash) and local_hash != last_synced_hash
    remote_changed = bool(remote_hash) and remote_hash != last_synced_hash

    def _record_state(synced_hash: str, remote_name: str, remote_mtime: str) -> None:
        previous = games_state.get(game.slug, {})
        games_state[game.slug] = {
            **{k: previous[k] for k in ("last_deleted_at", "last_conflict_resolved_at") if k in previous},
            "last_synced_hash": synced_hash,
            "last_remote_zip": remote_name,
            "last_remote_mtime": remote_mtime,
            "last_profile": effective_profile,
            "last_sync_at": datetime.now(timezone.utc).isoformat(),
        }

    def _do_pull() -> GameSyncResult:
        nonlocal remote_payload, remote_meta
        if latest_remote is None:
            prof_note = f" para o perfil '{effective_profile}'" if effective_profile else ""
            return GameSyncResult(
                game=game.name,
                action="up_to_date",
                detail=f"Nenhum backup remoto encontrado em /jksv/{prof_note}.",
            )
        if remote_payload is None:
            with tempfile.TemporaryDirectory(prefix="memcard-jksv-") as tmpdir:
                zip_tmp = Path(tmpdir) / latest_remote.name
                backend.download_file(remote_folder, latest_remote.name, zip_tmp)
                remote_payload, remote_meta = read_jksv_zip(zip_tmp, game.ignore_patterns, strict=True)
                if not dry_run and remote_meta:
                    _cache_meta_files(config.state_dir, game.slug, remote_meta)
        if not force_pull:
            sanity_err = check_payload_sanity(remote_payload or {})
            if sanity_err:
                msg = f"Pull bloqueado (Save Sanity Check): {sanity_err}"
                logger.error("[%s] %s", game.name, msg)
                notify_desktop(f"MemCard — Alerta de integridade em {game.name}", msg, urgency="critical")
                return GameSyncResult(game=game.name, action="error", detail=msg)
        if dry_run:
            return GameSyncResult(
                game=game.name,
                action="pulled",
                detail=f"[dry-run] Puxaria '{latest_remote.name}' para {game.local_dir}.",
                remote_zip=latest_remote.name,
            )
        if not remote_payload or validate_required_files(game, remote_payload):
            return GameSyncResult(game.name, "error", "Pacote incompleto. Save local preservado.")
        _restore_targets(game, remote_payload)
        _restore_targets(game, local_payload)
        backup_dir = _backup_local_dir(config.state_dir, game)
        if _hash_payload_map(collect_local_payload(game)) != local_hash:
            return GameSyncResult(game.name, "conflict", "O save local mudou durante a preparação.")
        _atomic_write_json(recovery, {"before": local_hash, "after": remote_hash,
                                      "backup": str(backup_dir or "")})
        try:
            _apply_payload_to_local(game, remote_payload)
            if _hash_payload_map(collect_local_payload(game)) != remote_hash:
                raise OSError("Falha ao conferir o conjunto restaurado.")
        except Exception:
            _apply_payload_to_local(game, local_payload)
            if _hash_payload_map(collect_local_payload(game)) == local_hash:
                recovery.unlink()
            raise
        recovery.unlink()
        _record_state(remote_hash, latest_remote.name, latest_remote.mod_time)
        extra = f" (backup local em {backup_dir})" if backup_dir else ""
        return GameSyncResult(
            game=game.name,
            action="pulled",
            detail=f"Aplicado '{latest_remote.name}' em {game.local_dir}{extra}.",
            remote_zip=latest_remote.name,
        )

    def _do_push() -> GameSyncResult:
        if not local_payload:
            return GameSyncResult(
                game=game.name,
                action="up_to_date",
                detail=f"Nenhum arquivo de save encontrado em {game.local_dir}.",
            )
        missing_req = validate_required_files(game, local_payload)
        if missing_req:
            msg = (
                f"Push bloqueado: arquivo(s) obrigatório(s) ausente(s) em {game.local_dir}: "
                f"{', '.join(missing_req)}."
            )
            logger.error("[%s] %s", game.name, msg)
            return GameSyncResult(game=game.name, action="error", detail=msg)

        if not force_push:
            sanity_err = _do_sanity_guard_for_push(game, local_payload)
            if sanity_err:
                msg = f"Push bloqueado (Save Sanity Check): {sanity_err}"
                logger.error("[%s] %s", game.name, msg)
                notify_desktop(f"MemCard — Alerta de integridade em {game.name}", msg, urgency="critical")
                return GameSyncResult(game=game.name, action="error", detail=msg)

        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")
        # Se está usando subpasta dedicada por perfil, não duplica o nome do perfil no zip
        zip_profile = "" if remote_folder != game.jksv_folder else effective_profile
        zip_name = _build_pc_zip_name(
            config.pc_prefix, zip_profile, stamp, mode=config.pc_zip_mode
        )
        cached_meta = _load_cached_meta(config.state_dir, game.slug)
        if remote_meta:
            cached_meta.update(remote_meta)

        if dry_run:
            meta_note = f" (com {', '.join(sorted(cached_meta))})" if cached_meta else " (sem .nx_save_meta.bin em cache)"
            return GameSyncResult(
                game=game.name,
                action="pushed",
                detail=f"[dry-run] Enviaria '{zip_name}'{meta_note} para {remote_folder}/.",
                remote_zip=zip_name,
            )

        with tempfile.TemporaryDirectory(prefix="memcard-push-") as tmpdir:
            zip_out = Path(tmpdir) / zip_name
            write_jksv_zip(zip_out, local_payload, cached_meta)
            backend.upload_file(zip_out, remote_folder, zip_name)

        # No modo fixo, limpa zips antigos datados do PC para este mesmo perfil (nunca apaga backups do Switch)
        if (
            config.pc_zip_mode == "fixed"
            and config.cleanup_old_pc_zips
            and hasattr(backend, "delete_file")
        ):
            for old_entry in backend.list_zips(remote_folder):
                if _is_old_pc_zip_for_profile(
                    old_entry.name, zip_name, config.pc_prefix, zip_profile
                ):
                    try:
                        backend.delete_file(remote_folder, old_entry.name)
                        logger.info(
                            "[%s] Removido zip antigo redundante do PC: %s",
                            game.name,
                            old_entry.name,
                        )
                    except Exception as exc:
                        logger.debug("Falha ao limpar '%s': %s", old_entry.name, exc)

        # Re-lê ModTime real gravado no WebDAV para cachear corretamente no próximo ciclo
        refreshed = [e for e in backend.list_zips(remote_folder) if e.name == zip_name]
        recorded_mtime = (
            refreshed[-1].mod_time
            if refreshed
            else datetime.now(timezone.utc).isoformat()
        )
        _record_state(local_hash, zip_name, recorded_mtime)
        meta_note = (
            f" (preservando {', '.join(sorted(cached_meta))})"
            if cached_meta
            else " (aviso: nenhum .nx_save_meta.bin em cache ainda — faça 1 backup no JKSV do Switch para capturar)"
        )
        return GameSyncResult(
            game=game.name,
            action="pushed",
            detail=f"Enviado '{zip_name}' para {remote_folder}/{meta_note}.",
            remote_zip=zip_name,
        )

    if (profile_switched and last_synced_hash and local_hash and local_hash != remote_hash
            and (local_changed or not remote_hash or mode == "push")
            and not force_pull and not force_push):
        return GameSyncResult(game.name, "conflict",
                              "Perfil alterado. Confira o progresso local antes de trocar de jogador.")

    # Verifica tombstone de exclusão publicado pelo servidor/desktop antes de decidir
    tombstone = _check_panel_switch_deletion(backend, game, gstate)
    if tombstone is not None:
        tb_scope = str(tombstone.get("scope") or "version").strip().lower()
        tb_deleted_at = str(tombstone.get("deleted_at") or "").strip()
        tb_files = [str(f) for f in (tombstone.get("deleted_files") or []) if f]
        if tb_scope == "game" and not remote_hash and local_hash:
            if not force_push:
                return GameSyncResult(
                    game=game.name, action="conflict",
                    detail="Jogo excluído na nuvem. Cópia local preservada. Confirme se deseja reenviar.",
                )
            # Only consume this deletion when the explicit upload is acknowledged.
            result = _do_push()
            if not dry_run and result.action == "pushed":
                games_state[game.slug]["last_deleted_at"] = tb_deleted_at
            return result
        if tb_scope == "game" or not tb_files or last_remote_zip in tb_files:
            last_synced_hash = ""
            last_remote_zip = ""
            last_remote_mtime = ""
            local_changed = bool(local_hash)
            remote_changed = bool(remote_hash)
            games_state[game.slug] = {"last_deleted_at": tb_deleted_at}

    # Verifica resolução de conflito publicada pelo painel web antes de decidir
    if not force_pull and not force_push:
        panel_res = _check_panel_conflict_resolution(backend, game, gstate)
        if panel_res is not None:
            chosen_side, resolved_at = panel_res
            logger.info(
                "[%s] Aplicando resolução de conflito escolhida no painel (%s).",
                game.name,
                chosen_side,
            )
            res_applied = _do_pull() if chosen_side == "switch" else _do_push()
            if not dry_run and game.slug in games_state:
                games_state[game.slug]["last_conflict_resolved_at"] = resolved_at
            return res_applied

    # Decisão de sincronização
    if force_pull:
        return _do_pull()
    if force_push:
        return _do_push()

    if local_hash == remote_hash:
        if local_hash and not dry_run and latest_remote is not None:
            _record_state(local_hash, latest_remote.name, latest_remote.mod_time)
        return GameSyncResult(
            game=game.name,
            action="up_to_date",
            detail="Saves já estão sincronizados.",
            remote_zip=latest_remote.name if latest_remote else "",
        )

    # Ao trocar de perfil (ou ativar um perfil específico pela 1ª vez), puxa o save do perfil escolhido
    # com backup local do save anterior para nunca sobrescrever um perfil com o save de outro.
    if profile_switched and latest_remote is not None and mode in {"sync", "pull"}:
        logger.info(
            "[%s] Perfil JKSV selecionado ('%s') -> carregando '%s' (com backup local do anterior).",
            game.name,
            effective_profile,
            latest_remote.name,
        )
        res_sw = _do_pull()
        if not dry_run and res_sw.action == "pulled":
            notify_desktop(
                f"MemCard — {game.name}",
                f"Save atualizado para o perfil '{effective_profile}' ({latest_remote.name}).",
            )
        return res_sw

    if mode == "pull":
        if local_changed and not remote_changed:
            return GameSyncResult(game=game.name, action="local_ahead", detail="Progresso local preservado para envio.")
        if local_changed and remote_changed:
            msg = (
                f"Conflito detectado em '{game.name}': tanto Switch ('{latest_remote.name}') "
                "quanto PC mudaram desde o último sync. Use --force-pull ou --force-push."
            )
            notify_desktop(f"MemCard — Conflito em {game.name}", msg, urgency="critical")
            return GameSyncResult(game=game.name, action="conflict", detail=msg)
        return _do_pull()

    if mode == "push":
        if remote_changed and not local_changed:
            return GameSyncResult(game=game.name, action="server_ahead", detail="Progresso remoto preservado para a próxima abertura.")
        if local_changed and remote_changed:
            msg = (
                f"Conflito detectado em '{game.name}': tanto Switch ('{latest_remote.name}') "
                "quanto PC mudaram desde o último sync. Use --force-pull ou --force-push."
            )
            notify_desktop(f"MemCard — Conflito em {game.name}", msg, urgency="critical")
            return GameSyncResult(game=game.name, action="conflict", detail=msg)
        return _do_push()

    # mode == "sync"
    if not local_hash and remote_hash:
        return _do_pull()
    if local_hash and not remote_hash:
        return _do_push()
    if remote_changed and not local_changed:
        return _do_pull()
    if local_changed and not remote_changed:
        return _do_push()

    # Ambos mudaram de forma divergente (ou primeiro sync com conteúdo diferente nos dois lados)
    effective_initial_policy = game.conflict_policy or config.initial_conflict_policy
    if not last_synced_hash and effective_initial_policy != "ask":
        policy = effective_initial_policy
        if policy == "prefer_switch":
            logger.info(
                "[%s] 1º sync com saves nos dois lados -> aplicando política 'prefer_switch'.",
                game.name,
            )
            return _do_pull()
        if policy == "prefer_pc":
            logger.info(
                "[%s] 1º sync com saves nos dois lados -> aplicando política 'prefer_pc'.",
                game.name,
            )
            return _do_push()
        if policy == "newest" and latest_remote is not None:
            remote_ts = _parse_remote_mtime(latest_remote.mod_time)
            local_ts = _newest_local_mtime(game)
            if remote_ts is not None and local_ts > 0:
                if remote_ts >= local_ts:
                    logger.info(
                        "[%s] 1º sync (política 'newest'): Switch é mais recente -> pull.",
                        game.name,
                    )
                    return _do_pull()
                logger.info(
                    "[%s] 1º sync (política 'newest'): PC é mais recente -> push.",
                    game.name,
                )
                return _do_push()

    remote_label = latest_remote.name if latest_remote else "(remoto)"
    msg = (
        f"Conflito detectado em '{game.name}': Switch ('{remote_label}', hash {remote_hash[:10]}) "
        f"e PC (hash {local_hash[:10]}) divergem. Nada foi sobrescrito — resolva no painel web ou rode com --force-pull / --force-push."
    )
    _publish_switch_conflict(
        backend,
        game,
        config=config,
        local_payload=local_payload,
        cached_meta=_load_cached_meta(config.state_dir, game.slug),
        remote_zip=remote_label,
        remote_hash=remote_hash,
        local_hash=local_hash,
        effective_profile=effective_profile,
        dry_run=dry_run,
    )
    notify_desktop(f"MemCard — Conflito em {game.name}", msg, urgency="critical")
    return GameSyncResult(game=game.name, action="conflict", detail=msg, remote_zip=remote_label)


def check_payload_sanity(payload: dict[str, bytes]) -> str | None:
    """Save Sanity Check: retorna motivo de bloqueio se todos os arquivos parecerem vazios ou zerados (0x00/0xFF)."""
    if not payload:
        return "Nenhum arquivo de save no pacote."
    total_bytes = sum(len(b) for b in payload.values())
    if total_bytes == 0:
        return "Todos os arquivos de save têm 0 bytes."
    all_filled_null_or_ff = True
    has_nontrivial = False
    for data in payload.values():
        if len(data) == 0:
            continue
        if len(data) >= 64:
            has_nontrivial = True
            first = data[0]
            if first not in (0x00, 0xFF) or data.count(first) != len(data):
                all_filled_null_or_ff = False
                break
        else:
            all_filled_null_or_ff = False
            break
    if has_nontrivial and all_filled_null_or_ff:
        return "Save preenchido apenas com bytes 0x00/0xFF (possível save zerado ou corrompido)."
    return None


def _publish_switch_conflict(
    backend: RcloneBackend,
    game: GameMapping,
    *,
    config: SyncConfig,
    local_payload: dict[str, bytes],
    cached_meta: dict[str, bytes],
    remote_zip: str,
    remote_hash: str,
    local_hash: str,
    effective_profile: str,
    dry_run: bool = False,
) -> None:
    """Envia cópia de conflito do PC + descritor em `/jksv/.memcard-conflicts/<slug>.json` para o painel web."""
    if dry_run or not hasattr(backend, "upload_root_file"):
        return
    device_id = get_client_device_id(config)
    hostname = (_hostname() or device_id).strip()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    pc_zip_name = f"CONFLICT-{game.slug}-{device_id}-{stamp}.zip"
    descriptor = {
        "slug": game.slug,
        "game": game.name,
        "jksv_folder": game.jksv_folder,
        "device_id": device_id,
        "hostname": hostname,
        "profile": effective_profile,
        "remote_zip": remote_zip,
        "remote_hash": remote_hash,
        "local_hash": local_hash,
        "pc_conflict_zip": pc_zip_name,
        "detected_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-conflict-") as tmpdir:
            zip_out = Path(tmpdir) / pc_zip_name
            write_jksv_zip(zip_out, local_payload, cached_meta)
            backend.upload_root_file(zip_out, f"{REMOTE_CONFLICTS_DIR}/{pc_zip_name}")

            json_out = Path(tmpdir) / f"{game.slug}.json"
            json_out.write_text(
                json.dumps(descriptor, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            backend.upload_root_file(json_out, f"{REMOTE_CONFLICTS_DIR}/{game.slug}.json")
    except Exception as exc:
        logger.debug("[%s] Não foi possível publicar conflito no painel: %s", game.name, exc)


def _check_panel_conflict_resolution(
    backend: RcloneBackend,
    game: GameMapping,
    gstate: dict,
) -> tuple[str, str] | None:
    """Verifica se há resolução publicada pelo painel em `/jksv/.memcard-conflicts/<slug>.resolved.json`."""
    if not hasattr(backend, "download_root_file"):
        return None
    rel = f"{REMOTE_CONFLICTS_DIR}/{game.slug}.resolved.json"
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-res-") as tmpdir:
            tmp_file = Path(tmpdir) / "resolved.json"
            if not backend.download_root_file(rel, tmp_file):
                return None
            data = json.loads(tmp_file.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    chosen_side = str(data.get("chosen_side") or "").strip().lower()
    resolved_at = str(data.get("resolved_at") or "").strip()
    if chosen_side not in {"switch", "pc"} or not resolved_at:
        return None
    if resolved_at == str(gstate.get("last_conflict_resolved_at") or ""):
        return None
    return chosen_side, resolved_at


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


def _check_panel_switch_deletion(
    backend: RcloneBackend,
    game: GameMapping,
    gstate: dict,
) -> dict | None:
    """Verifica se há tombstone publicado em `/jksv/.memcard-deleted/<slug>.json`."""
    if not hasattr(backend, "download_root_file"):
        return None
    rel = f"{REMOTE_DELETED_DIR}/{game.slug}.json"
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-del-") as tmpdir:
            tmp_file = Path(tmpdir) / "deleted.json"
            if not backend.download_root_file(rel, tmp_file):
                return None
            data = json.loads(tmp_file.read_text(encoding="utf-8"))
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


def purge_local_switch_game_saves(
    game: GameMapping,
    *,
    config: SyncConfig,
    state: dict,
    deleted_at: str = "",
    purge_files: bool = True,
    dry_run: bool = False,
) -> int:
    """Apaga saves locais mapeados de um jogo Switch/Recomp e limpa estado/cache/backups."""
    removed = 0
    if purge_files and game.local_dir.is_dir():
        root_resolved = game.local_dir.resolve()
        if root_resolved != Path("/") and root_resolved != Path.home().resolve():
            payload = collect_local_payload(game)
            for rel_posix in sorted(payload.keys()):
                norm = rel_posix.replace("\\", "/").lstrip("/")
                if not norm:
                    continue
                target = game.local_dir / norm
                if target.is_symlink():
                    continue
                try:
                    resolved = target.resolve()
                    resolved.relative_to(root_resolved)
                except (OSError, ValueError):
                    continue
                if resolved.is_file():
                    if not dry_run:
                        try:
                            resolved.unlink(missing_ok=True)
                            removed += 1
                        except OSError:
                            continue
                    else:
                        removed += 1
                    parent = resolved.parent
                    while parent != root_resolved:
                        try:
                            if any(parent.iterdir()):
                                break
                            parent.rmdir()
                        except OSError:
                            break
                        parent = parent.parent

        meta_dir = config.state_dir / "meta" / game.slug
        if meta_dir.exists() and not meta_dir.is_symlink():
            if not dry_run:
                shutil.rmtree(meta_dir, ignore_errors=True)
        backups_dir = config.state_dir / "backups"
        if backups_dir.is_dir():
            for entry in list(backups_dir.glob(f"{game.slug}*")):
                if entry.is_symlink():
                    continue
                if not dry_run:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    elif entry.is_file():
                        entry.unlink(missing_ok=True)

    games_state = state.setdefault("games", {})
    games_state[game.slug] = {
        "last_deleted_at": deleted_at or datetime.now(timezone.utc).isoformat(),
    }
    return removed


def _do_sanity_guard_for_push(game: GameMapping, local_payload: dict[str, bytes]) -> str | None:
    return check_payload_sanity(local_payload)


def _find_emulator_dir_for_title_id(
    emu: EmulatorSaveRoot, title_id: str
) -> Path | None:
    """Localiza a pasta do Title ID em emuladores como Eden/Yuzu/Sudachi (`<root>/<profile>/<TID>` ou `<root>/<TID>`)."""
    if not emu.root_dir.is_dir():
        return None
    tid_upper = title_id.upper()

    # 1. Direto em root_dir/<TITLE_ID>
    for child in sorted(emu.root_dir.iterdir()):
        if child.is_dir() and child.name.upper() == tid_upper:
            return child

    # 2. Dentro de subpasta de perfil (<root_dir>/<profile_uuid>/<TITLE_ID>)
    profile_dirs: list[Path] = []
    for child in sorted(emu.root_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if not SWITCH_TID_RE.match(child.name):
            profile_dirs.append(child)
        for sub in sorted(child.iterdir()):
            if sub.is_dir() and sub.name.upper() == tid_upper:
                return sub

    # 3. Se create_missing=True, cria em <profile>/<TITLE_ID> (ou <root>/<TITLE_ID>)
    if emu.create_missing:
        base = profile_dirs[0] if profile_dirs else emu.root_dir
        return base / tid_upper
    return None


def discover_emulator_games(
    config: SyncConfig,
    backend: RcloneBackend,
    state: dict,
    *,
    only_folders: set[str] | None = None,
    dry_run: bool = False,
    errors: list[str] | None = None,
) -> list[GameMapping]:
    """Casa automaticamente pastas em `/jksv/` com `emulator_save_roots` via Title ID do `.nx_save_meta.bin`."""
    enabled_roots = [e for e in config.emulator_save_roots if e.enabled]
    if not enabled_roots:
        return []

    explicit_folders = {g.jksv_folder.lower() for g in config.games}
    title_id_cache = state.setdefault("title_ids", {})
    discovered: list[GameMapping] = []

    try:
        remote_folders = backend.list_folders()
    except Exception as exc:
        logger.warning("Auto-descoberta de emuladores ignorada (%s).", exc)
        if errors is not None:
            errors.append(str(exc))
        return []

    if only_folders:
        wanted_lower = {f.strip().lower() for f in only_folders if f.strip()}
        wanted_slugs = {slugify_name(f) for f in only_folders if f.strip()}
        remote_folders = [
            f
            for f in remote_folders
            if f.strip().lower() in wanted_lower or slugify_name(f) in wanted_slugs
        ]

    for folder in remote_folders:
        if folder.lower() in explicit_folders:
            continue

        slug = slugify_name(folder)
        title_id = str(title_id_cache.get(folder) or "").upper()

        if not title_id:
            cached_meta = _load_cached_meta(config.state_dir, slug)
            nx_meta = cached_meta.get(".nx_save_meta.bin")
            if nx_meta:
                title_id = extract_title_id_from_nx_meta(nx_meta) or ""

        if not title_id:
            zips = backend.list_zips(folder)
            if zips:
                pc_prefix = getattr(config, "pc_prefix", "PC - ") or "PC - "
                non_pc = [z for z in reversed(zips) if not z.name.startswith(pc_prefix)]
                pc_only = [z for z in reversed(zips) if z.name.startswith(pc_prefix)]
                candidates = (non_pc + pc_only)[:5]
                for candidate in candidates:
                    try:
                        with tempfile.TemporaryDirectory(prefix="memcard-tid-") as tmpdir:
                            zpath = Path(tmpdir) / candidate.name
                            backend.download_file(folder, candidate.name, zpath)
                            _, meta = read_jksv_zip(zpath, tuple(DEFAULT_IGNORE_PATTERNS))
                            if not dry_run and meta:
                                _cache_meta_files(config.state_dir, slug, meta)
                            nx_meta = meta.get(".nx_save_meta.bin")
                            if nx_meta:
                                extracted = extract_title_id_from_nx_meta(nx_meta)
                                if extracted:
                                    title_id = extracted
                                    break
                    except Exception as exc:
                        logger.debug(
                            "Não foi possível ler Title ID de '%s/%s': %s",
                            folder,
                            candidate.name,
                            exc,
                        )

        if not title_id:
            continue

        title_id_cache[folder] = title_id
        for emu in enabled_roots:
            matched_dir = _find_emulator_dir_for_title_id(emu, title_id)
            if matched_dir is not None:
                logger.info(
                    "[auto:%s] '%s' (%s) -> %s",
                    emu.name,
                    folder,
                    title_id,
                    matched_dir,
                )
                discovered.append(
                    GameMapping(
                        name=folder,
                        jksv_folder=folder,
                        local_dir=matched_dir,
                        process_names=emu.process_names,
                    )
                )
                break

    return discovered


def _tokenize_identifier(text: str) -> set[str]:
    """Extrai tokens alfanuméricos relevantes (>=3 chars) ignorando stopwords genéricas."""
    raw_tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in raw_tokens if len(t) >= 3 and t not in NAME_STOPWORDS}


def _expand_recomp_aliases(text: str) -> set[str]:
    """Expande siglas/nomes curtos de recomps conhecidos (ex.: totk, lasrecomp, superwonders) em tokens."""
    low = (text or "").lower()
    if not low:
        return set()
    compact = re.sub(r"[^a-z0-9]+", "", low)
    raw_tokens = set(re.findall(r"[a-z0-9]+", low))
    expanded: set[str] = set()
    for key, mapped in RECOMP_NAME_ALIASES.items():
        if key in raw_tokens or (len(key) >= 4 and key in compact):
            expanded.update(mapped)
    return expanded


def _name_affinity_score(game_name: str, candidate_path: Path) -> float:
    """Mede afinidade léxica [0.0, 1.0] entre o nome do jogo no JKSV e o caminho da pasta no PC."""
    game_tokens = _tokenize_identifier(game_name) | _expand_recomp_aliases(game_name)
    if not game_tokens:
        return 0.0
    # Usa os últimos 6 componentes do caminho para cobrir recomps em pastas aninhadas (ex.: ~/hd500/Jogo/Recomp/save)
    rel_parts = [p.lower() for p in candidate_path.parts[-6:]]
    path_joined = " ".join(rel_parts)
    path_compact = re.sub(r"[^a-z0-9]+", "", path_joined)
    path_tokens = _tokenize_identifier(path_joined) | _expand_recomp_aliases(path_joined)

    hits = 0.0
    for tok in game_tokens:
        if tok in path_tokens:
            hits += 1.0
        elif len(tok) >= 4 and tok in path_compact:
            # Ex.: "wonder" dentro de "superwonders", "odyssey" dentro de "superodysseyrecomp"
            hits += 0.9
    return min(1.0, hits / max(1, min(len(game_tokens), 3)))


def _unescape_proc_mount_path(raw: str) -> str:
    """Decodifica escapes octais usados em `/proc/mounts` (ex.: `\\040` -> espaço)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), raw)


def discover_mounted_drive_roots(
    mounts_file: Path = Path("/proc/mounts"),
    *,
    home_dir: Path | None = None,
) -> tuple[Path, ...]:
    """Descobre automaticamente discos/partições extras montados no Linux (ex.: `/mnt/*`, `/media/*`, `~/hd500`)."""
    if not mounts_file.is_file():
        return ()

    try:
        raw_text = mounts_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ()

    try:
        resolved_home = (home_dir or Path.home()).resolve()
    except OSError:
        resolved_home = home_dir or Path.home()

    discovered: list[Path] = []
    seen: set[Path] = set()
    for line in raw_text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        device, raw_mp, fstype, options = parts[0], parts[1], parts[2].lower(), parts[3]
        if fstype not in MOUNTED_DRIVE_FSTYPES:
            continue
        if device.startswith(("/dev/loop", "/dev/zram", "/dev/sr")):
            continue
        opt_set = {o.strip() for o in options.split(",") if o.strip()}
        if "ro" in opt_set:
            continue

        mp_str = _unescape_proc_mount_path(raw_mp).rstrip("/") or "/"
        if mp_str in SYSTEM_MOUNT_EXACT:
            continue
        if any(mp_str == p.rstrip("/") or mp_str.startswith(p) for p in SYSTEM_MOUNT_PREFIXES):
            continue

        mp_path = Path(mp_str)
        if any(part.startswith(".") for part in mp_path.parts[1:]):
            continue
        try:
            resolved_mp = mp_path.resolve()
        except OSError:
            continue
        if resolved_mp == resolved_home:
            continue
        if resolved_mp in seen:
            continue
        if not resolved_mp.is_dir() or not os.access(resolved_mp, os.R_OK | os.X_OK):
            continue
        seen.add(resolved_mp)
        discovered.append(resolved_mp)

    return tuple(discovered)


HOME_EXTRA_SCAN_PREFIXES = (
    "hd",
    "ssd",
    "nvme",
    "disk",
    "drive",
    "games",
    "jogos",
    "recomp",
)
HOME_RECOMP_KEYWORDS = (
    "odyssey",
    "wonder",
    "dread",
    "metroid",
    "zelda",
    "totk",
    "botw",
    "mario",
    "switch",
    "nintendo",
    "lasrecomp",
)
RECOMP_NAME_ALIASES: dict[str, tuple[str, ...]] = {
    "totk": ("tears", "kingdom", "zelda"),
    "botw": ("breath", "wild", "zelda"),
    "lasrecomp": ("link", "links", "awakening", "zelda"),
    "larecomp": ("link", "links", "awakening", "zelda"),
    "superwonders": ("super", "mario", "bros", "wonder"),
    "mariowonder": ("super", "mario", "bros", "wonder"),
    "dreadrecomp": ("metroid", "dread"),
    "metroiddread": ("metroid", "dread"),
    "odysseyrecomp": ("super", "mario", "odyssey"),
    "superodyssey": ("super", "mario", "odyssey"),
}
_WRAP_SKIP_TOKENS = frozenset(
    {"env", "sh", "bash", "reaper", "pressure-vessel-wrap", "gamemoderun", "mangohud", "setsid", "nohup"}
)
_RECOMP_INI_DIR_KEYS = frozenset({"profile_dir", "save_dir", "data_dir", "data_root"})
_NON_GAME_BINARY_PREFIXES = ("/usr/", "/bin/", "/sbin/", "/snap/", "/var/lib/flatpak/", "/lib/", "/opt/steam")
HOME_NON_GAME_DIRS = {
    "desktop",
    "downloads",
    "music",
    "pictures",
    "videos",
    "public",
    "templates",
    "snap",
    "memcard",
    "node_modules",
}


def _is_save_like_dir(path: Path) -> bool:
    low = (path.name or "").strip().lower()
    if low in {"save", "saves", "savedata", "save_data", "userdata", "profile", "profiles"}:
        return True
    if low.startswith(("save_", "save-", "slot_", "slot-", "profile_", "profile-")):
        return True
    parent_low = (path.parent.name or "").strip().lower()
    if parent_low.endswith("_data") and low in {"save", "saves", "profile", "profiles"}:
        return True
    return False


def _read_vdf_cstring(data: bytes, offset: int) -> tuple[str, int]:
    end = data.find(b"\0", offset)
    if end == -1:
        raise ValueError("String VDF binária sem terminador.")
    return data[offset:end].decode("utf-8", errors="replace"), end + 1


def _parse_steam_binary_vdf(data: bytes) -> dict:
    """Lê os tipos usados por `shortcuts.vdf` sem depender de bibliotecas externas."""

    def parse_object(offset: int, depth: int) -> tuple[dict, int]:
        if depth > 16:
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


def _discover_steam_roots(home_dir: Path | None = None) -> tuple[Path, ...]:
    base = home_dir or Path.home()
    candidates = (
        base / ".steam" / "steam",
        base / ".steam" / "root",
        base / ".local" / "share" / "Steam",
        base / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    )
    roots: list[Path] = []
    seen: set[Path] = set()
    for p in candidates:
        if not p.is_dir():
            continue
        try:
            res = p.resolve()
        except OSError:
            res = p
        if res in seen:
            continue
        seen.add(res)
        roots.append(p)
    return tuple(roots)


def _parse_steam_shortcuts_vdf(path: Path) -> list[dict[str, str]]:
    """Lê `shortcuts.vdf` e retorna entradas normalizadas (app_id, app_name, exe, start_dir, launch_options)."""
    if not path.is_file():
        return []
    try:
        payload = _parse_steam_binary_vdf(path.read_bytes())
    except (OSError, ValueError) as exc:
        logger.debug("Não foi possível ler %s: %s", path, exc)
        return []
    rows = payload.get("shortcuts", payload)
    if not isinstance(rows, dict):
        return []
    out: list[dict[str, str]] = []
    for entry in rows.values():
        if not isinstance(entry, dict):
            continue
        app_name = str(entry.get("appname") or entry.get("AppName") or "").strip()
        exe = str(entry.get("exe") or entry.get("Exe") or "").strip()
        start_dir = str(entry.get("StartDir") or entry.get("startdir") or "").strip()
        launch_options = str(
            entry.get("LaunchOptions") or entry.get("launchoptions") or ""
        ).strip()
        raw_id = entry.get("appid")
        if isinstance(raw_id, int):
            app_id = str(raw_id & 0xFFFFFFFF)
        elif exe or app_name:
            crc = zlib.crc32(f"{exe}{app_name}".encode("utf-8", errors="ignore")) & 0xFFFFFFFF
            app_id = str(crc | 0x80000000)
        else:
            continue
        if not app_name and not exe:
            continue
        out.append(
            {
                "app_id": app_id,
                "app_name": app_name,
                "exe": exe,
                "start_dir": start_dir,
                "launch_options": launch_options,
            }
        )
    return out


def _iter_steam_shortcuts(
    steam_roots: tuple[Path, ...] | None = None,
    *,
    home_dir: Path | None = None,
) -> list[tuple[Path, dict[str, str]]]:
    """Itera sobre `(userdata_config_dir, shortcut_dict)` em todas as raízes da Steam."""
    roots = steam_roots if steam_roots is not None else _discover_steam_roots(home_dir=home_dir)
    results: list[tuple[Path, dict[str, str]]] = []
    seen_files: set[Path] = set()
    for root in roots:
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for vdf_path in sorted(userdata.glob("*/config/shortcuts.vdf")):
            try:
                res_file = vdf_path.resolve()
            except OSError:
                res_file = vdf_path
            if res_file in seen_files:
                continue
            seen_files.add(res_file)
            cfg_dir = vdf_path.parent
            for item in _parse_steam_shortcuts_vdf(vdf_path):
                results.append((cfg_dir, item))
    return results


def _strip_outer_quotes(raw: str) -> str:
    s = (raw or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in {'"', "'"}:
        return s[1:-1].strip()
    return s


def _expand_path_with_home(raw: str, base_home: Path) -> Path:
    s = _strip_outer_quotes(raw)
    if s.startswith("~/"):
        return base_home / s[2:]
    if s == "~":
        return base_home
    return Path(os.path.expandvars(s))


def _discover_recomp_config_roots(home_dir: Path) -> list[Path]:
    """Descobre raízes de dados/saves apontadas por `data-folder.txt` ou arquivos `.ini` de recomps."""
    roots: list[Path] = []
    cfg_dir = home_dir / ".config"
    if cfg_dir.is_dir():
        try:
            for child in sorted(cfg_dir.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                marker = child / "data-folder.txt"
                if marker.is_file():
                    try:
                        if marker.stat().st_size <= 8192:
                            for line in marker.read_text(encoding="utf-8", errors="ignore").splitlines():
                                cleaned = line.strip()
                                if cleaned:
                                    cand = _expand_path_with_home(cleaned, home_dir)
                                    if cand.is_dir() and os.access(cand, os.R_OK | os.X_OK):
                                        roots.append(cand)
                                    break
                    except OSError:
                        continue
        except OSError:
            pass

    for base in (cfg_dir, home_dir / ".local" / "share"):
        if not base.is_dir():
            continue
        try:
            for child in sorted(base.iterdir(), key=lambda p: p.name.lower()):
                if not child.is_dir() or child.name.startswith("."):
                    continue
                low_child = child.name.lower()
                if low_child in {"memcard", "steam", "eden", "yuzu", "sudachi", "citron", "ryujinx"}:
                    continue
                try:
                    ini_files = list(child.glob("*.ini"))
                except OSError:
                    continue
                for ini in ini_files[:8]:
                    try:
                        if ini.stat().st_size > 131_072:
                            continue
                        text = ini.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    for raw_line in text.splitlines():
                        line = raw_line.strip()
                        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
                            continue
                        key, val = line.split("=", 1)
                        if key.strip().lower() not in _RECOMP_INI_DIR_KEYS:
                            continue
                        val_clean = _strip_outer_quotes(val)
                        if not val_clean or val_clean.startswith(("http://", "https://")):
                            continue
                        cand = _expand_path_with_home(val_clean, home_dir)
                        if not cand.is_absolute():
                            cand = ini.parent / cand
                        if cand.is_dir() and os.access(cand, os.R_OK | os.X_OK):
                            roots.append(cand)
        except OSError:
            pass
    return roots


def _discover_shortcut_recomp_roots(
    home_dir: Path,
    *,
    desktop_dirs: tuple[Path, ...] | None = None,
    steam_roots: tuple[Path, ...] | None = None,
) -> list[Path]:
    """Coleta pastas de instalação de jogos apontadas por atalhos `.desktop` e Steam `shortcuts.vdf`."""
    candidates: list[Path] = []
    try:
        home_resolved = home_dir.resolve()
    except OSError:
        home_resolved = home_dir

    def _consider_dir(raw_dir: Path) -> None:
        if not raw_dir.is_dir():
            return
        raw_str = str(raw_dir)
        if any(raw_str.startswith(pfx) for pfx in _NON_GAME_BINARY_PREFIXES):
            return
        try:
            res = raw_dir.resolve()
        except OSError:
            res = raw_dir
        if res == home_resolved or len(res.parts) <= 2:
            return
        if res.name.lower() in HOME_NON_GAME_DIRS:
            return
        if res.parent == home_resolved and res.name.startswith("."):
            return
        if os.access(res, os.R_OK | os.X_OK):
            candidates.append(res)

    dirs = (
        desktop_dirs
        if desktop_dirs is not None
        else tuple(_expand_path(d) for d in DEFAULT_DESKTOP_DIRS)
    )
    for ddir in dirs:
        if not ddir.is_dir():
            continue
        for entry in sorted(ddir.glob("*.desktop")):
            try:
                lines = entry.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            in_main = False
            exec_line = ""
            for raw_line in lines:
                s = raw_line.strip()
                if s.startswith("["):
                    in_main = s == "[Desktop Entry]"
                    continue
                if in_main and s.startswith("Exec=") and not exec_line:
                    exec_line = s.split("=", 1)[1].strip()
                    break
            if not exec_line:
                continue
            if "--wrap" in exec_line and " -- " in exec_line:
                exec_line = exec_line.split(" -- ", 1)[1].strip()
            binary = _extract_exec_binary(exec_line)
            if not binary:
                continue
            bin_path = _expand_path_with_home(binary, home_dir)
            if bin_path.is_absolute():
                _consider_dir(bin_path.parent)

    for _cfg_dir, sc in _iter_steam_shortcuts(steam_roots, home_dir=home_dir):
        start_dir = _strip_outer_quotes(sc.get("start_dir", ""))
        exe = _strip_outer_quotes(sc.get("exe", ""))
        if start_dir:
            _consider_dir(_expand_path_with_home(start_dir, home_dir))
        if exe and "memcard-switch-sync" not in exe and "memcard-pc-sync" not in exe:
            exe_path = _expand_path_with_home(exe, home_dir)
            if exe_path.is_absolute():
                _consider_dir(exe_path.parent)
    return candidates


def _newest_direct_file_mtime(path: Path) -> float:
    newest = 0.0
    try:
        for entry in path.iterdir():
            if entry.is_file() and not entry.is_symlink():
                mt = entry.stat().st_mtime
                if mt > newest:
                    newest = mt
    except OSError:
        pass
    return newest


def resolve_recomp_scan_roots(
    config: SyncConfig,
    *,
    mounted_roots: tuple[Path, ...] | None = None,
    excluded_dirs: set[Path] | None = None,
    home_dir: Path | None = None,
    desktop_dirs: tuple[Path, ...] | None = None,
    steam_roots: tuple[Path, ...] | None = None,
) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """Retorna `(todas_as_raizes, discos_extras_adicionados)` sem duplicatas ou exclusões."""
    resolved_excluded: set[Path] = set()
    for ex in excluded_dirs or ():
        try:
            resolved_excluded.add(ex.resolve())
        except OSError:
            resolved_excluded.add(ex)

    def _is_ex(path: Path) -> bool:
        for ex in resolved_excluded:
            if path == ex or ex in path.parents:
                return True
        return False

    combined: list[Path] = []
    seen_resolved: list[Path] = []
    for root in config.recomp_scan_roots:
        try:
            res = root.resolve()
        except OSError:
            res = root
        if res not in seen_resolved:
            seen_resolved.append(res)
            combined.append(root)

    extra_added: list[Path] = []
    if config.auto_scan_mounted_drives:
        raw_mounted = (
            discover_mounted_drive_roots() if mounted_roots is None else mounted_roots
        )
        candidates: list[Path] = list(raw_mounted)
        base_home = home_dir or Path.home()
        if base_home.is_dir():
            candidates.extend(_discover_recomp_config_roots(base_home))
            candidates.extend(
                _discover_shortcut_recomp_roots(
                    base_home, desktop_dirs=desktop_dirs, steam_roots=steam_roots
                )
            )
            try:
                for entry in sorted(base_home.iterdir(), key=lambda p: p.name.lower()):
                    if entry.name.startswith("."):
                        continue
                    low_name = entry.name.lower()
                    is_hinted = low_name.startswith(HOME_EXTRA_SCAN_PREFIXES)
                    if entry.is_symlink() or is_hinted:
                        if entry.is_dir() and os.access(entry, os.R_OK | os.X_OK):
                            candidates.append(entry)
                        continue
                    if low_name in HOME_NON_GAME_DIRS:
                        continue
                    if not entry.is_dir() or not os.access(entry, os.R_OK | os.X_OK):
                        continue
                    if "recomp" in low_name or any(kw in low_name for kw in HOME_RECOMP_KEYWORDS):
                        candidates.append(entry)
                        continue
                    try:
                        for idx, child in enumerate(
                            sorted(entry.iterdir(), key=lambda p: p.name.lower())
                        ):
                            if idx >= 64:
                                break
                            clow = child.name.lower()
                            if (
                                not child.name.startswith(".")
                                and (
                                    "recomp" in clow
                                    or any(kw in clow for kw in HOME_RECOMP_KEYWORDS)
                                )
                                and child.is_dir()
                                and os.access(child, os.R_OK | os.X_OK)
                            ):
                                candidates.append(child)
                    except OSError:
                        pass
            except OSError:
                pass
        for mroot in candidates:
            try:
                res = mroot.resolve()
            except OSError:
                res = mroot
            if _is_ex(res):
                continue
            if any(res == existing or existing in res.parents for existing in seen_resolved):
                continue
            seen_resolved.append(res)
            combined.append(mroot)
            extra_added.append(mroot)

    return tuple(combined), tuple(extra_added)


NON_SAVE_FILE_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".ogg",
    ".wav",
    ".mp3",
    ".mp4",
    ".mkv",
    ".so",
    ".dll",
    ".exe",
    ".o",
    ".a",
    ".cpp",
    ".c",
    ".h",
    ".hpp",
    ".py",
    ".sh",
    ".txt",
    ".md",
    ".appimage",
)


_BACKUP_DUMP_DATE_RE = re.compile(
    r"(?:^|[\s._-])(?:\d{4}[-.]\d{2}[-.]\d{2}|\d{2}[-.]\d{2}[-.]\d{4})(?:$|[\s._-]|[_T]\d{2}[-:.]\d{2})"
)
_BACKUP_DUMP_HASH_SUFFIX_RE = re.compile(r"_[0-9a-f]{8,16}$")
_BACKUP_DUMP_TOKEN_RE = re.compile(
    r"(?:^|[\s._-])(?:backup|backups|bak|dump|dumps|jksv|export|exports|archive|archives|restored)(?:$|[\s._-])"
)
_GAME_INSTALL_MARKER_FILES = frozenset(
    {"settings.ini", "config.ini", "config.json", "recomp.toml", "gamecontrollerdb.txt"}
)
_GAME_INSTALL_MARKER_DIRS = frozenset({"romfs", "mods", "assets", "resources", "shaders"})
_GAME_INSTALL_EXEC_SUFFIXES = (".appimage", ".exe", ".x86_64", ".sh")


def _is_backup_or_dump_dir_name(dirname: str) -> bool:
    """Identifica nomes de pastas de backup/dump extraído do JKSV (com data, hash ou palavras-chave)."""
    low = (dirname or "").strip().lower()
    if not low:
        return False
    if _BACKUP_DUMP_DATE_RE.search(low):
        return True
    if " - " in dirname and _BACKUP_DUMP_HASH_SUFFIX_RE.search(low):
        return True
    if _BACKUP_DUMP_TOKEN_RE.search(low):
        return True
    return False


def _is_backup_or_dump_dir(path: Path) -> bool:
    """Retorna True se o caminho parecer um backup/dump extraído (pelo nome ou por conter metadados JKSV)."""
    if any(_is_backup_or_dump_dir_name(seg) for seg in path.parts[-4:]):
        return True
    for check_dir in (path, path.parent):
        try:
            if not check_dir.is_dir():
                continue
            for meta_name in META_FILENAMES:
                if (check_dir / meta_name).is_file():
                    return True
        except OSError:
            continue
    return False


def _has_game_install_markers(cand_dir: Path) -> bool:
    """Retorna True se uma pasta ancestral próxima (até 3 níveis) contiver marcadores de instalação real de jogo."""
    try:
        home_resolved = Path.home().resolve()
    except OSError:
        home_resolved = Path.home()

    current = cand_dir
    for _ in range(3):
        parent = current.parent
        if parent == current or len(parent.parts) <= 2:
            break
        try:
            parent_resolved = parent.resolve()
        except OSError:
            parent_resolved = parent
        if parent_resolved == home_resolved:
            break
        try:
            entries = list(parent.iterdir())
        except OSError:
            break
        if len(entries) <= 200:
            if parent.name.lower().endswith((".appimage.home", "_data")):
                return True
            for entry in entries:
                try:
                    name_low = entry.name.lower()
                    if entry.is_dir() and name_low in _GAME_INSTALL_MARKER_DIRS:
                        return True
                    if entry.is_file() and not entry.is_symlink():
                        if name_low in _GAME_INSTALL_MARKER_FILES or name_low.endswith(".ini"):
                            return True
                        if name_low.endswith(_GAME_INSTALL_EXEC_SUFFIXES):
                            return True
                        if (entry.stat().st_mode & stat.S_IXUSR) and not name_low.endswith(
                            (".bin", ".sav", ".dat", ".zip", ".bak")
                        ):
                            return True
                except OSError:
                    continue
        current = parent
    return False


def _is_skipped_scan_dir(
    dirname: str,
    extra_skip_names: set[str] | None = None,
    *,
    parent_path: Path | None = None,
) -> bool:
    low = dirname.lower()
    if low.startswith("."):
        return True
    if low == "nand" and parent_path is not None and "recomp" in str(parent_path).lower():
        return False
    if low in RECOMP_SCAN_SKIP_DIRS:
        return True
    if extra_skip_names and low in extra_skip_names:
        return True
    if "backup" in low or low.endswith(".bak"):
        return True
    if _is_backup_or_dump_dir_name(dirname):
        return True
    if low.endswith(
        ("-cache", "_cache", "-tx", "_tx", "-backup", "_backup", "-tmp", "_tmp", "-temp", "_temp")
    ):
        return True
    if low.startswith(("romfs-", "romfs_", "exefs-", "exefs_", "shader-", "shader_", "mesa-")):
        return True
    return False


def _is_generic_or_id_dir(name: str) -> bool:
    """Retorna True para nomes de pasta genéricos ou IDs/UIDs (ex.: `save`, `profile`, `5f8cda...`)."""
    low = (name or "").strip().lower()
    if not low or low in {"/", "\\"} or low.startswith("."):
        return True
    if low in {
        "save",
        "saves",
        "user",
        "users",
        "profile",
        "profiles",
        "data",
        "share",
        "local",
        "config",
        "games",
        "home",
        "mnt",
        "media",
        "run",
        "opt",
        "var",
        "app",
        "slot",
        "default",
        Path.home().name.lower(),
    }:
        return True
    if low.startswith(("save_", "save-", "slot_", "slot-", "user_", "profile_")):
        return True
    if low.isdigit() or re.fullmatch(r"[0-9a-f]{8,}", low):
        return True
    return False


def _index_local_save_candidates(
    scan_roots: tuple[Path, ...],
    excluded_dirs: set[Path],
    *,
    extra_skip_names: set[str] | None = None,
    max_depth: int = 6,
    max_files_per_dir: int = 250,
    max_files_per_subdir: int = 40,
    max_nested_total: int = 400,
    max_dirs_per_root: int = 2500,
    max_total_dirs: int = 12000,
    time_budget_seconds: float = 12.0,
) -> list[tuple[Path, set[str]]]:
    """Varre raízes padrão do PC em 1 passada rápida com orçamento de tempo/diretórios."""
    candidates: list[tuple[Path, set[str]]] = []
    seen_dirs: set[Path] = set()
    resolved_excluded = set()
    for ex in excluded_dirs:
        try:
            resolved_excluded.add(ex.resolve())
        except OSError:
            resolved_excluded.add(ex)

    def _is_excluded(path: Path) -> bool:
        try:
            res = path.resolve()
        except OSError:
            res = path
        for ex in resolved_excluded:
            if res == ex or ex in res.parents:
                return True
        return False

    started_mono = time.monotonic()
    total_dirs = 0

    for root_dir in scan_roots:
        if total_dirs >= max_total_dirs or (time.monotonic() - started_mono) >= time_budget_seconds:
            logger.debug("[auto:recomp] Orçamento de varredura atingido (%d pastas).", total_dirs)
            break
        if not root_dir.is_dir():
            continue
        try:
            root_resolved = root_dir.resolve()
        except OSError:
            continue
        root_depth = len(root_resolved.parts)
        root_dirs = 0

        for current_str, dirnames, filenames in os.walk(root_resolved):
            total_dirs += 1
            root_dirs += 1
            if (
                root_dirs > max_dirs_per_root
                or total_dirs > max_total_dirs
                or (time.monotonic() - started_mono) >= time_budget_seconds
            ):
                dirnames[:] = []
                logger.debug(
                    "[auto:recomp] Limite de varredura atingido em %s (%d/%d pastas).",
                    root_resolved,
                    root_dirs,
                    total_dirs,
                )
                break

            current = Path(current_str)
            depth = len(current.parts) - root_depth

            if current != root_resolved and _is_excluded(current):
                dirnames[:] = []
                continue

            if depth >= max_depth:
                dirnames[:] = []
            else:
                has_exe = any(f.lower().endswith(".exe") for f in filenames)
                cur_low = current.name.lower()
                is_recomp_named = "recomp" in cur_low or any(
                    kw in cur_low for kw in HOME_RECOMP_KEYWORDS
                )
                has_recomp_hint_child = any(
                    d.lower() in {"save", "saves", "profile", "profiles"}
                    for d in dirnames
                ) or any(f.lower().endswith(".ini") for f in filenames)
                if has_exe and not is_recomp_named and not has_recomp_hint_child:
                    dirnames[:] = []
                else:
                    dirnames[:] = sorted(
                        d
                        for d in dirnames
                        if not _is_skipped_scan_dir(d, extra_skip_names, parent_path=current)
                    )

            if current == root_resolved or current in seen_dirs:
                continue

            if any(f.lower() in META_FILENAMES for f in filenames):
                dirnames[:] = []
                continue

            visible_files = [
                f
                for f in filenames
                if not f.startswith(".")
                and not f.endswith((".tmp", ".part", ".bak"))
                and not f.lower().endswith(NON_SAVE_FILE_EXTENSIONS)
            ]
            if len(visible_files) > max_files_per_dir:
                continue

            rel_set: set[str] = {f.lower() for f in visible_files}

            # Também inclui arquivos 1 nível abaixo (para saves aninhados como `slot_00/progress.sav`)
            if dirnames and len(dirnames) <= 32:
                for sub_name in dirnames:
                    if len(rel_set) >= max_nested_total:
                        break
                    sub_path = current / sub_name
                    try:
                        sub_entries = sorted(sub_path.iterdir(), key=lambda p: p.name.lower())
                    except OSError:
                        continue
                    if len(sub_entries) > 500:
                        continue
                    added_from_sub = 0
                    for entry in sub_entries:
                        if (
                            entry.is_file()
                            and not entry.is_symlink()
                            and not entry.name.startswith(".")
                        ):
                            rel_set.add(f"{sub_name.lower()}/{entry.name.lower()}")
                            added_from_sub += 1
                            if (
                                added_from_sub >= max_files_per_subdir
                                or len(rel_set) >= max_nested_total
                            ):
                                break

            if 1 <= len(rel_set) <= max_nested_total:
                seen_dirs.add(current)
                candidates.append((current, rel_set))

    return candidates


def _score_recomp_candidate(
    jksv_folder: str,
    remote_files: set[str],
    cand_dir: Path,
    cand_files: set[str],
) -> tuple[float, list[str], float]:
    """Pontua uma pasta candidata do PC comparando assinatura de arquivos + afinidade do nome."""
    if not remote_files or not cand_files:
        return 0.0, [], 0.0
    if _is_backup_or_dump_dir(cand_dir):
        return 0.0, [], 0.0

    affinity = _name_affinity_score(jksv_folder, cand_dir)
    matched = sorted(remote_files & cand_files)
    if not matched:
        # Fallback conservador para slots de recomp recém-criados (ex.: .../Super-Odyssey-Recomp/save/save_0)
        # que ainda não têm os mesmos nomes de arquivo do backup JKSV.
        has_recomp_segment = any("recomp" in p.lower() for p in cand_dir.parts[-5:])
        has_markers = _has_game_install_markers(cand_dir)
        if (has_recomp_segment or has_markers) and affinity >= 0.6 and _is_save_like_dir(cand_dir):
            remote_exts = {
                PurePosixPath(f).suffix.lower()
                for f in remote_files
                if PurePosixPath(f).suffix
            }
            save_exts = remote_exts & {".bin", ".sav", ".dat", ".srm", ".json"}
            if save_exts:
                has_direct_ext_file = any(
                    "/" not in f and PurePosixPath(f).suffix.lower() in save_exts
                    for f in cand_files
                )
                if has_direct_ext_file:
                    ext_score = affinity * 4.0 + 1.5
                    if has_markers:
                        ext_score += 1.5
                    return ext_score, ["(ext-fallback)"], affinity
        return 0.0, [], 0.0

    specific_matched = [
        f for f in matched if PurePosixPath(f).name.lower() not in GENERIC_SAVE_FILENAMES
    ]
    overlap_ratio = len(matched) / max(1, len(remote_files))

    # Critérios de alta confiança para evitar falsos positivos
    high_confidence = (
        (len(matched) >= 2 and (len(specific_matched) >= 1 or affinity >= 0.35 or overlap_ratio >= 0.5))
        or (len(specific_matched) >= 1 and affinity >= 0.4)
        or (len(matched) >= 1 and affinity >= 0.85 and _is_save_like_dir(cand_dir))
    )
    if not high_confidence:
        return 0.0, matched, affinity

    # Favorece arquivos específicos, maior cobertura do zip e afinidade léxica do caminho
    score = (
        len(specific_matched) * 4.0
        + len(matched) * 2.0
        + overlap_ratio * 3.0
        + affinity * 4.5
    )
    # Leve bônus se os arquivos batem direto na raiz da pasta candidata (não só via subpasta)
    direct_hits = sum(1 for f in matched if "/" not in f)
    if direct_hits:
        score += 0.5
    if any("recomp" in p.lower() for p in cand_dir.parts[-5:]):
        score += 3.5
    if _is_save_like_dir(cand_dir):
        score += 2.5
    if _has_game_install_markers(cand_dir):
        score += 3.0
    return score, matched, affinity


def _extract_exec_binary(exec_line: str) -> str:
    """Extrai o executável principal de uma linha `Exec=` de arquivo `.desktop`."""
    try:
        parts = shlex.split(exec_line)
    except ValueError:
        parts = exec_line.split()
    for part in parts:
        if "=" in part and not part.startswith(("/", "./", "~")):
            continue
        if part in {"env", "sh", "bash"}:
            continue
        return part
    return ""


def _process_hints_from_binary(binary_path: str) -> list[str]:
    """Deriva nomes de processo limpos a partir de um executável/AppImage."""
    if not binary_path:
        return []
    name = Path(binary_path).name
    if not name or name in {"memcard-switch-sync", "switch-pc-sync.py", "python3", "python"}:
        return []
    hints: list[str] = [name]
    stem = re.sub(r"\.appimage$", "", name, flags=re.IGNORECASE)
    stem = re.sub(r"[-_ ]+v?\d+\.\d+.*$", "", stem, flags=re.IGNORECASE).strip(" .-_")
    if stem and len(stem) >= 4 and stem not in hints:
        hints.append(stem)
    return hints


def find_matching_desktop_entry(
    game_name: str,
    local_dir: Path,
    desktop_dirs: tuple[Path, ...] | None = None,
) -> tuple[Path, str, tuple[str, ...]] | None:
    """Localiza o `.desktop` correspondente a um recomp no PC e retorna (path, exec_line, process_hints)."""
    dirs = (
        desktop_dirs
        if desktop_dirs is not None
        else tuple(_expand_path(d) for d in DEFAULT_DESKTOP_DIRS)
    )
    # Localiza o diretório raiz do app (pulando `save`, `profile`, UIDs hex, home/usuário)
    app_dir_candidate: Path | None = None
    for parent in (local_dir, *local_dir.parents):
        if parent.name and not _is_generic_or_id_dir(parent.name):
            app_dir_candidate = parent
            break
    app_parts = [app_dir_candidate.name] if app_dir_candidate is not None else []

    game_tokens = _tokenize_identifier(game_name) | _expand_recomp_aliases(game_name)
    app_tokens = _tokenize_identifier(" ".join(app_parts)) | _expand_recomp_aliases(
        " ".join(app_parts)
    )
    app_compact = [re.sub(r"[^a-z0-9]+", "", p.lower()) for p in app_parts if len(p) >= 4]
    app_dir_resolved: Path | None = None
    if app_dir_candidate is not None:
        try:
            app_dir_resolved = app_dir_candidate.resolve()
        except OSError:
            app_dir_resolved = app_dir_candidate

    best: tuple[float, Path, str, tuple[str, ...]] | None = None
    for ddir in dirs:
        if not ddir.is_dir():
            continue
        for entry in sorted(ddir.glob("*.desktop")):
            try:
                lines = entry.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue

            in_main = False
            desk_name = ""
            desk_exec = ""
            for raw_line in lines:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    in_main = line == "[Desktop Entry]"
                    continue
                if not in_main:
                    continue
                if line.startswith("Name=") and not desk_name:
                    desk_name = line.split("=", 1)[1].strip()
                elif line.startswith("Exec=") and not desk_exec:
                    desk_exec = line.split("=", 1)[1].strip()

            if not desk_exec:
                continue

            # Se já estiver envolvido com --wrap, extrai o executável após '--'
            effective_exec = desk_exec
            if "--wrap" in desk_exec and " -- " in desk_exec:
                effective_exec = desk_exec.split(" -- ", 1)[1].strip()

            binary = _extract_exec_binary(effective_exec)

            haystack = f"{entry.stem} {desk_name} {effective_exec}".lower()
            haystack_compact = re.sub(r"[^a-z0-9]+", "", haystack)
            haystack_tokens = _tokenize_identifier(haystack) | _expand_recomp_aliases(haystack)

            score = 0.0
            if app_dir_resolved is not None and binary:
                try:
                    bin_path = _expand_path(binary).resolve()
                    if bin_path == app_dir_resolved or app_dir_resolved in bin_path.parents:
                        score += 8.0
                except OSError:
                    pass
            for ac in app_compact:
                if ac in haystack_compact:
                    score += 5.0
            for tok in app_tokens:
                if tok in haystack_tokens or (len(tok) >= 4 and tok in haystack_compact):
                    score += 2.5
            for tok in game_tokens:
                if tok in haystack_tokens or (len(tok) >= 4 and tok in haystack_compact):
                    score += 2.0

            if score < 4.0:
                continue

            hints = _process_hints_from_binary(binary)
            for p in app_parts:
                if len(p) >= 5 and p not in hints:
                    hints.append(p)

            if best is None or score > best[0]:
                best = (score, entry, desk_exec, tuple(hints))

    if best is None:
        return None
    return best[1], best[2], best[3]


def discover_recomp_games(
    config: SyncConfig,
    backend: RcloneBackend,
    state: dict,
    *,
    already_mapped_folders: set[str] | None = None,
    only_folders: set[str] | None = None,
    desktop_dirs: tuple[Path, ...] | None = None,
    mounted_roots: tuple[Path, ...] | None = None,
    dry_run: bool = False,
    force_rescan: bool = False,
    unmatched_ttl_seconds: float = 3600.0,
) -> list[GameMapping]:
    """Descobre automaticamente recomps/apps nativos no PC pela assinatura de arquivos dos `.zip` de `/jksv/`."""
    if not config.auto_discover_recomps and not force_rescan:
        return []

    mapped_lower = {g.jksv_folder.lower() for g in config.games}
    if already_mapped_folders:
        mapped_lower.update(f.lower() for f in already_mapped_folders)

    try:
        remote_folders = backend.list_folders()
    except Exception as exc:
        logger.warning("Auto-descoberta de recomps ignorada (%s).", exc)
        return []

    pending_folders = [f for f in remote_folders if f.lower() not in mapped_lower]
    if only_folders:
        wanted_lower = {f.strip().lower() for f in only_folders if f.strip()}
        wanted_slugs = {slugify_name(f) for f in only_folders if f.strip()}
        pending_folders = [
            f
            for f in pending_folders
            if f.strip().lower() in wanted_lower or slugify_name(f) in wanted_slugs
        ]
    if not pending_folders:
        return []

    recomp_cache = state.setdefault("discovered_recomps", {})
    unmatched_cache = state.setdefault("unmatched_recomps", {})
    now_ts = time.time()
    discovered: list[GameMapping] = []
    need_scan: list[str] = []

    # 1. Reaproveita vínculos já descobertos (e cache negativo de pastas sem match/ambíguas)
    for folder in pending_folders:
        cached = recomp_cache.get(folder)
        if isinstance(cached, dict) and cached.get("local_dir"):
            cdir = Path(str(cached["local_dir"]))
            if cdir.is_dir() and _is_backup_or_dump_dir(cdir):
                logger.info(
                    "[auto:recomp] Ignorando cache antigo de pasta de backup para '%s': %s",
                    folder,
                    cdir,
                )
                if not dry_run:
                    recomp_cache.pop(folder, None)
            elif not force_rescan and cdir.is_dir():
                procs = tuple(str(p) for p in (cached.get("process_names") or []))
                logger.debug("[auto:recomp:cache] '%s' -> %s", folder, cdir)
                discovered.append(
                    GameMapping(
                        name=folder,
                        jksv_folder=folder,
                        local_dir=cdir,
                        process_names=procs,
                    )
                )
                continue
        if not force_rescan:
            neg = unmatched_cache.get(folder)
            if isinstance(neg, dict):
                checked_at = float(neg.get("checked_at") or 0.0)
                if checked_at > 0 and (now_ts - checked_at) < unmatched_ttl_seconds:
                    logger.debug(
                        "[auto:recomp:skip] '%s' em cache negativo (%s).",
                        folder,
                        neg.get("reason", "unmatched"),
                    )
                    continue
        need_scan.append(folder)

    if not need_scan:
        return discovered

    excluded_dirs: set[Path] = {g.local_dir for g in config.games}
    excluded_dirs.update(e.root_dir for e in config.emulator_save_roots)
    excluded_dirs.add(config.state_dir)
    extra_skip_names: set[str] = set()
    for raw_ex in config.recomp_exclude_dirs:
        if "/" in raw_ex or raw_ex.startswith("~"):
            excluded_dirs.add(_expand_path(raw_ex))
        else:
            extra_skip_names.add(raw_ex.lower())

    scan_roots, extra_drives = resolve_recomp_scan_roots(
        config,
        mounted_roots=mounted_roots,
        excluded_dirs=excluded_dirs,
    )
    if extra_drives:
        log_fn = logger.info if force_rescan else logger.debug
        log_fn(
            "[auto:recomp] Discos extras incluídos na varredura: %s",
            ", ".join(str(p) for p in extra_drives),
        )
    candidates = _index_local_save_candidates(
        scan_roots, excluded_dirs, extra_skip_names=extra_skip_names
    )
    if not candidates:
        return discovered

    used_dirs: set[Path] = {g.local_dir.resolve() for g in discovered if g.local_dir.exists()}
    remote_sig_cache = state.setdefault("remote_signatures", {})
    targeted_single = len(need_scan) == 1 and bool(only_folders)

    for folder in need_scan:
        # Pré-filtro local por afinidade de nome/alias ANTES de qualquer chamada de rede:
        # evita baixar dezenas de .zip de jogos que nem estão instalados neste PC.
        if targeted_single:
            likely_candidates = candidates
        else:
            likely_candidates = [
                (cand_dir, cand_files)
                for cand_dir, cand_files in candidates
                if _name_affinity_score(folder, cand_dir) >= 0.30
            ]
            if not likely_candidates:
                if not dry_run:
                    unmatched_cache[folder] = {
                        "reason": "no_local_candidate",
                        "checked_at": time.time(),
                    }
                continue

        folder_profile = config.profile_for_folder(folder)
        inspect_folder, zips = _resolve_remote_folder_and_zips(
            backend, folder, folder_profile, config.pc_prefix
        )
        if not zips and not folder_profile and hasattr(backend, "list_subfolders"):
            try:
                for sub in backend.list_subfolders(folder):
                    sub_path = f"{folder}/{sub}"
                    sub_zips = backend.list_zips(sub_path)
                    if sub_zips:
                        inspect_folder, zips = sub_path, sub_zips
                        break
            except Exception:
                pass
        if not zips:
            continue
        latest = zips[-1]
        slug = slugify_name(folder)

        remote_files: set[str] = set()
        cached_sig = remote_sig_cache.get(folder)
        if (
            isinstance(cached_sig, dict)
            and cached_sig.get("zip") == latest.name
            and isinstance(cached_sig.get("files"), list)
            and cached_sig["files"]
        ):
            remote_files = {str(f).lower() for f in cached_sig["files"] if str(f).strip()}
        else:
            try:
                with tempfile.TemporaryDirectory(prefix="memcard-recomp-") as tmpdir:
                    zpath = Path(tmpdir) / latest.name
                    backend.download_file(inspect_folder, latest.name, zpath)
                    remote_payload, meta = read_jksv_zip(zpath, tuple(DEFAULT_IGNORE_PATTERNS))
                    if not dry_run and meta:
                        _cache_meta_files(config.state_dir, slug, meta)
            except Exception as exc:
                logger.debug(
                    "Não foi possível inspecionar '%s' para descoberta de recomp: %s",
                    folder,
                    exc,
                )
                continue
            remote_files = {rel.lower() for rel in remote_payload}
            if not dry_run and remote_files:
                remote_sig_cache[folder] = {
                    "zip": latest.name,
                    "files": sorted(remote_files),
                }

        if not remote_files:
            continue

        scored: list[tuple[float, Path, list[str], float]] = []
        for cand_dir, cand_files in likely_candidates:
            try:
                if cand_dir.resolve() in used_dirs:
                    continue
            except OSError:
                pass
            score, matched, affinity = _score_recomp_candidate(
                folder, remote_files, cand_dir, cand_files
            )
            if score > 0:
                scored.append((score, cand_dir, matched, affinity))

        if not scored:
            if not dry_run:
                unmatched_cache[folder] = {
                    "reason": "no_match",
                    "checked_at": time.time(),
                }
            continue

        scored.sort(key=lambda item: item[0], reverse=True)
        # Se tanto a pasta pai (ex.: .../save) quanto um slot filho (ex.: .../save/save_0)
        # pontuarem, mantém o slot folha mais específico.
        leaf_scored = []
        for entry in scored:
            cand_res = entry[1].resolve()
            is_ancestor_of_stronger = any(
                other[1].resolve() != cand_res
                and cand_res in other[1].resolve().parents
                and other[0] >= entry[0] * 0.85
                for other in scored
            )
            if not is_ancestor_of_stronger:
                leaf_scored.append(entry)
        if leaf_scored:
            scored = leaf_scored

        best_score, best_dir, best_matched, _best_aff = scored[0]
        if len(scored) >= 2 and scored[1][0] >= best_score * 0.85:
            top_tied = [item for item in scored if item[0] >= best_score * 0.85]
            parents = {item[1].resolve().parent for item in top_tied}
            if len(parents) == 1:
                # Slots irmãos na mesma pasta (ex.: save/save_0 e save/save_1): escolhe o mais recente
                # (ou save_0/slot_0 em caso de empate de mtime).
                top_tied.sort(
                    key=lambda item: (
                        _newest_direct_file_mtime(item[1]),
                        1 if item[1].name.lower() in {"save_0", "slot_0", "0"} else 0,
                        item[1].name.lower() == "save_0",
                    ),
                    reverse=True,
                )
                best_score, best_dir, best_matched, _best_aff = top_tied[0]
            else:
                logger.warning(
                    "[auto:recomp] Match ambíguo para '%s' (%s vs %s); configure manualmente em switch-sync.json.",
                    folder,
                    best_dir,
                    scored[1][1],
                )
                if not dry_run:
                    unmatched_cache[folder] = {
                        "reason": "ambiguous",
                        "candidates": [str(best_dir), str(scored[1][1])],
                        "checked_at": time.time(),
                    }
                continue

        unmatched_cache.pop(folder, None)

        desktop_match = find_matching_desktop_entry(
            folder, best_dir, desktop_dirs=desktop_dirs
        )
        process_names: tuple[str, ...] = desktop_match[2] if desktop_match else ()
        if not process_names:
            for parent in (best_dir, *best_dir.parents):
                if parent.name and len(parent.name) >= 4 and not _is_generic_or_id_dir(parent.name):
                    process_names = (parent.name,)
                    break

        logger.info(
            "[auto:recomp] '%s' -> %s (assinatura: %s%s)",
            folder,
            best_dir,
            ", ".join(best_matched[:4]),
            f"; processos: {', '.join(process_names)}" if process_names else "",
        )
        if not dry_run:
            recomp_cache[folder] = {
                "local_dir": str(best_dir),
                "process_names": list(process_names),
                "matched_files": best_matched,
                "discovered_at": datetime.now(timezone.utc).isoformat(),
            }
        try:
            used_dirs.add(best_dir.resolve())
        except OSError:
            pass
        discovered.append(
            GameMapping(
                name=folder,
                jksv_folder=folder,
                local_dir=best_dir,
                process_names=process_names,
            )
        )

    return discovered


def refresh_config_from_remote(
    config: SyncConfig,
    config_path: Path,
    backend: RcloneBackend,
    *,
    dry_run: bool = False,
) -> SyncConfig:
    """Atualiza a lista de jogos/opções a partir de `/jksv/.memcard-switch-sync.json` sem precisar rebaixar o instalador."""
    if not config.remote_config_sync:
        return config
    if not hasattr(backend, "download_root_file"):
        return config

    with tempfile.TemporaryDirectory(prefix="memcard-cfg-") as tmpdir:
        tmp_cfg = Path(tmpdir) / REMOTE_CONFIG_FILENAME
        if not backend.download_root_file(REMOTE_CONFIG_FILENAME, tmp_cfg):
            return config
        try:
            remote_raw = json.loads(tmp_cfg.read_text(encoding="utf-8"))
            if not isinstance(remote_raw, dict):
                return config
            local_raw = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(local_raw, dict):
                local_raw = {}
        except Exception as exc:
            logger.warning("[config] Configuração remota inválida ignorada: %s", exc)
            return config

        if config.preserve_local_paths or bool(local_raw.get("preserve_local_paths", False)):
            # Modo multi-dispositivo (ex.: Android/Termux): mantém pastas e prefixo locais,
            # mas sincroniza perfis por jogo e políticas definidas no painel!
            merged = dict(local_raw)
            for shared_key in (
                "jksv_profile",
                "game_profiles",
                "pc_zip_mode",
                "cleanup_old_pc_zips",
                "initial_conflict_policy",
                "agent_url",
                "updated_at",
            ):
                if shared_key in remote_raw and remote_raw[shared_key]:
                    merged[shared_key] = remote_raw[shared_key]
        else:
            merged = dict(remote_raw)
            # Preserva remote/state_dir/device_id/notify_on_sync específicos desta máquina se já configurados localmente
            for local_keep in ("remote", "state_dir", "device_id", "agent_url"):
                if local_raw.get(local_keep):
                    merged[local_keep] = local_raw[local_keep]
            for local_bool in (
                "remote_config_sync",
                "notify_on_sync",
                "wrap_emulators",
                "auto_update",
                "auto_discover_recomps",
            ):
                if local_bool in local_raw:
                    merged[local_bool] = local_raw[local_bool]

        try:
            updated_cfg = SyncConfig.from_dict(merged)
        except Exception as exc:
            logger.warning("[config] Falha ao aplicar configuração remota: %s", exc)
            return config

        normalized_merged = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
        normalized_local = json.dumps(local_raw, indent=2, ensure_ascii=False) + "\n"
        if normalized_merged != normalized_local:
            if dry_run:
                logger.info("[config] [dry-run] Nova configuração detectada no servidor (%s).", REMOTE_CONFIG_FILENAME)
            else:
                fd, tmp_name = tempfile.mkstemp(prefix=".cfg-", dir=config_path.parent)
                tmp_out = Path(tmp_name)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(normalized_merged)
                    os.replace(tmp_out, config_path)
                    logger.info("[config] Configuração sincronizada automaticamente do servidor.")
                except Exception:
                    tmp_out.unlink(missing_ok=True)
                    raise
        return updated_cfg


DESKTOP_EXEC_RESERVED_CHARS = set(" \t\n\"'\\><~|&;$*?()#`")


def quote_desktop_exec_arg(arg: str) -> str:
    """Formata um argumento da linha `Exec=` conforme a especificação Freedesktop `.desktop`.

    - Escapa `%` como `%%` para não ser interpretado como field code.
    - Quando o argumento está vazio ou contém caracteres reservados (incluindo espaço e `'`),
      envolve em aspas duplas `\"...\"` escapando `\\`, `\"`, `` ` `` e `$` com barra dupla
      para sobreviver ao unescaping de string do parser `.desktop`.
    """
    text = str(arg).replace("%", "%%")
    if text and not any(ch in DESKTOP_EXEC_RESERVED_CHARS for ch in text):
        return text
    escaped = (
        text.replace("\\", "\\\\\\\\")
        .replace('"', '\\\\"')
        .replace("`", "\\\\`")
        .replace("$", "\\\\$")
    )
    return f'"{escaped}"'


def _replace_desktop_exec_line(
    desk_path: Path,
    new_exec: str,
    *,
    dry_run: bool = False,
) -> str | None:
    if dry_run:
        msg = f"[dry-run] Envolveria {desk_path} -> Exec={new_exec}"
        logger.info("[wrap] %s", msg)
        return msg

    lines = desk_path.read_text(encoding="utf-8").splitlines(keepends=True)
    out_lines: list[str] = []
    in_main = False
    replaced = False
    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped.startswith("["):
            in_main = stripped == "[Desktop Entry]"
        elif in_main and not replaced and stripped.startswith("Exec="):
            eol = "\n" if raw_line.endswith("\n") else ""
            out_lines.append(f"Exec={new_exec}{eol}")
            replaced = True
            continue
        out_lines.append(raw_line)

    if not replaced:
        return None

    backup_path = desk_path.with_suffix(desk_path.suffix + ".memcard.bak")
    if not backup_path.exists():
        shutil.copy2(desk_path, backup_path)
    desk_path.write_text("".join(out_lines), encoding="utf-8")
    msg = f"Atalho atualizado: {desk_path} (backup em {backup_path.name})"
    logger.info("[wrap] %s", msg)
    return msg


def _is_desktop_exec_wrapped(exec_line: str) -> bool:
    return "memcard-switch-sync" in exec_line or "switch-pc-sync.py" in exec_line


def install_desktop_wrappers(
    games: list[GameMapping],
    *,
    desktop_dirs: tuple[Path, ...] | None = None,
    sync_bin: Path | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Envolve automaticamente o `Exec=` principal de `.desktop` correspondentes com `--wrap` (estilo Steam Cloud)."""
    binary = sync_bin or (Path.home() / ".local" / "bin" / "memcard-switch-sync")
    wrapped_reports: list[str] = []

    for game in games:
        match = find_matching_desktop_entry(
            game.name, game.local_dir, desktop_dirs=desktop_dirs
        )
        if match is None:
            continue
        desk_path, current_exec, _hints = match
        if _is_desktop_exec_wrapped(current_exec):
            logger.debug("[wrap] %s já está configurado em %s.", game.name, desk_path.name)
            continue

        new_exec = (
            f"{quote_desktop_exec_arg(str(binary))} "
            f"--game {quote_desktop_exec_arg(game.name)} "
            f"--wrap -- {current_exec}"
        )
        report = _replace_desktop_exec_line(desk_path, new_exec, dry_run=dry_run)
        if report:
            wrapped_reports.append(report)
    return wrapped_reports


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


def _find_vdf_app_block(text: str, app_id: str) -> tuple[int, int] | None:
    """Encontra `(inicio_body, fim_body)` do bloco `"<app_id>" { ... }` respeitando sub-blocos aninhados."""
    for m in re.finditer(rf'"{re.escape(app_id)}"[ \t]*\r?\n([ \t]*)\{{', text):
        body_start = m.end()
        depth = 1
        in_str = False
        escaped = False
        i = body_start
        n = len(text)
        while i < n and depth > 0:
            ch = text[i]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return body_start, i
            i += 1
    return None


def _wrap_steam_launch_options(
    localconfig_vdf: Path,
    *,
    app_id: str,
    game_name: str,
    sync_bin: Path,
    dry_run: bool = False,
) -> bool:
    """Injeta `--wrap` do `memcard-switch-sync` no nível raiz de `app_id` em `localconfig.vdf` (idempotente + backup `.memcard.bak`)."""
    if not localconfig_vdf.is_file() or not app_id.isdigit():
        return False
    text = localconfig_vdf.read_text(encoding="utf-8", errors="ignore")
    span = _find_vdf_app_block(text, app_id)
    if span is None:
        return False
    body_start, body_end = span
    body = text[body_start:body_end]
    top_prefix = body.split("{", 1)[0]
    if "memcard-switch-sync" in top_prefix or "memcard-pc-sync" in top_prefix:
        return False

    launch_opt = format_launch_options(game_name, sync_bin=sync_bin)["steam"].replace('"', '\\"')
    m_indent = re.search(r"\r?\n([ \t]+)\"", body)
    indent = m_indent.group(1) if m_indent else "\t\t\t\t\t\t"

    lo_re = re.compile(r'("LaunchOptions"[ \t]+")([^"]*)(")')
    m_lo = lo_re.search(body)
    if m_lo:
        existing = m_lo.group(2).strip()
        if "memcard-switch-sync" in existing or "memcard-pc-sync" in existing:
            return False
        new_val = (
            f"{launch_opt} {existing}"
            if (existing and "%command%" not in existing)
            else (existing or launch_opt)
        )
        new_body = body[: m_lo.start(2)] + new_val + body[m_lo.end(2) :]
    else:
        new_body = f'\n{indent}"LaunchOptions"\t\t"{launch_opt}"' + body

    if dry_run:
        return True
    bak_path = localconfig_vdf.with_name(f"{localconfig_vdf.name}.memcard.bak")
    if not bak_path.exists():
        shutil.copy2(localconfig_vdf, bak_path)
    updated = text[:body_start] + new_body + text[body_end:]
    tmp_path = localconfig_vdf.with_name(f".{localconfig_vdf.name}.memcard.tmp")
    tmp_path.write_text(updated, encoding="utf-8")
    os.replace(tmp_path, localconfig_vdf)
    return True


def _unwrap_steam_launch_options(
    localconfig_vdf: Path,
    *,
    app_id: str | None = None,
    dry_run: bool = False,
) -> int:
    """Remove o wrapper `memcard-switch-sync` de `LaunchOptions` em `localconfig.vdf`."""
    if not localconfig_vdf.is_file():
        return 0
    text = localconfig_vdf.read_text(encoding="utf-8", errors="ignore")
    if "memcard-switch-sync" not in text:
        return 0
    pattern = re.compile(
        r'\r?\n?[ \t]*"LaunchOptions"[ \t]+"[^\r\n]*memcard-switch-sync[^\r\n]*--wrap(?:-auto)?[^\r\n]*"'
    )
    if app_id:
        span = _find_vdf_app_block(text, app_id)
        if span is None:
            return 0
        body = text[span[0] : span[1]]
        new_body, count = pattern.subn("", body)
        updated = text[: span[0]] + new_body + text[span[1] :]
    else:
        updated, count = pattern.subn("", text)
    if count and not dry_run:
        tmp_path = localconfig_vdf.with_name(f".{localconfig_vdf.name}.memcard.tmp")
        tmp_path.write_text(updated, encoding="utf-8")
        os.replace(tmp_path, localconfig_vdf)
    return count


def _non_generic_install_root(path: Path) -> Path | None:
    for parent in (path, *path.parents):
        if parent.name and not _is_generic_or_id_dir(parent.name):
            return parent
    return None


def _paths_share_install_root(a: Path, b: Path) -> bool:
    root_a = _non_generic_install_root(a)
    root_b = _non_generic_install_root(b)
    if root_a is None or root_b is None:
        return False
    try:
        ra = root_a.resolve()
        rb = root_b.resolve()
    except OSError:
        ra, rb = root_a, root_b
    return ra == rb or ra in rb.parents or rb in ra.parents


def _match_game_to_steam_shortcut(game: GameMapping, sc: dict[str, str]) -> float:
    exe_raw = _strip_outer_quotes(sc.get("exe", ""))
    start_raw = _strip_outer_quotes(sc.get("start_dir", ""))
    app_name = sc.get("app_name", "")
    for raw_p in (start_raw, str(Path(exe_raw).parent) if exe_raw else ""):
        if raw_p:
            p = Path(raw_p)
            if p.is_absolute() and _paths_share_install_root(game.local_dir, p):
                return 1.0
    hay = f"{app_name} {Path(exe_raw).name if exe_raw else ''} {Path(start_raw).name if start_raw else ''}"
    game_tokens = _tokenize_identifier(game.name) | _expand_recomp_aliases(game.name)
    hay_tokens = _tokenize_identifier(hay) | _expand_recomp_aliases(hay)
    hay_compact = re.sub(r"[^a-z0-9]+", "", hay.lower())
    if not game_tokens:
        return 0.0
    hits = 0.0
    for tok in game_tokens:
        if tok in hay_tokens:
            hits += 1.0
        elif len(tok) >= 4 and tok in hay_compact:
            hits += 0.9
    return min(1.0, hits / max(1, min(len(game_tokens), 3)))


def install_steam_wrappers(
    games: list[GameMapping],
    *,
    steam_roots: tuple[Path, ...] | None = None,
    sync_bin: Path | None = None,
    dry_run: bool = False,
) -> tuple[list[str], list[str]]:
    """Envolve atalhos não-Steam correspondentes aos recomps em `localconfig.vdf` (pula atalhos SRM `--wrap-auto`)."""
    binary = sync_bin or (Path.home() / ".local" / "bin" / "memcard-switch-sync")
    shortcuts = _iter_steam_shortcuts(steam_roots)
    reports: list[str] = []
    warnings: list[str] = []
    pending_edits: list[tuple[Path, str, GameMapping, str]] = []

    for cfg_dir, sc in shortcuts:
        exe_raw = sc.get("exe", "")
        launch_opts = sc.get("launch_options", "")
        if "memcard-switch-sync" in exe_raw or "switch-pc-sync.py" in exe_raw:
            reports.append(f"Steam (SRM --wrap-auto já ativo): {sc.get('app_name') or exe_raw}")
            continue
        if "memcard-switch-sync" in launch_opts or "memcard-pc-sync" in launch_opts:
            continue
        best: tuple[float, GameMapping] | None = None
        for game in games:
            score = _match_game_to_steam_shortcut(game, sc)
            if score >= 0.65 and (best is None or score > best[0]):
                best = (score, game)
        if best is None:
            continue
        localconfig = cfg_dir / "localconfig.vdf"
        if not localconfig.is_file():
            continue
        pending_edits.append((localconfig, sc["app_id"], best[1], sc.get("app_name") or best[1].name))

    if not pending_edits:
        return reports, warnings

    if not dry_run and _is_steam_running():
        warnings.append(
            f"Feche a Steam e clique novamente em 'Ativar nos atalhos' para envolver {len(pending_edits)} atalho(s) da Steam."
        )
        return reports, warnings

    for localconfig, app_id, game, sc_name in pending_edits:
        changed = _wrap_steam_launch_options(
            localconfig,
            app_id=app_id,
            game_name=game.name,
            sync_bin=binary,
            dry_run=dry_run,
        )
        if changed:
            prefix = "[dry-run] " if dry_run else ""
            msg = f"{prefix}Steam wrapper ativado: '{sc_name}' -> {game.name} ({localconfig})"
            logger.info("[wrap:steam] %s", msg)
            reports.append(msg)
    return reports, warnings


def unwrap_steam_wrappers(
    *,
    steam_roots: tuple[Path, ...] | None = None,
    dry_run: bool = False,
) -> tuple[list[str], list[str]]:
    """Remove wrappers `memcard-switch-sync` de `localconfig.vdf` em todas as instalações Steam."""
    roots = steam_roots if steam_roots is not None else _discover_steam_roots()
    reports: list[str] = []
    warnings: list[str] = []
    vdf_files: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for vdf in sorted(userdata.glob("*/config/localconfig.vdf")):
            try:
                res = vdf.resolve()
            except OSError:
                res = vdf
            if res in seen:
                continue
            seen.add(res)
            try:
                if "memcard-switch-sync" in vdf.read_text(encoding="utf-8", errors="ignore"):
                    vdf_files.append(vdf)
            except OSError:
                continue
    if not vdf_files:
        return reports, warnings
    if not dry_run and _is_steam_running():
        warnings.append(
            f"Feche a Steam e tente novamente para remover wrappers de {len(vdf_files)} arquivo(s) localconfig.vdf."
        )
        return reports, warnings
    for vdf in vdf_files:
        removed = _unwrap_steam_launch_options(vdf, dry_run=dry_run)
        if removed:
            prefix = "[dry-run] " if dry_run else ""
            msg = f"{prefix}Removido(s) {removed} wrapper(s) Steam de {vdf}"
            logger.info("[unwrap:steam] %s", msg)
            reports.append(msg)
    return reports, warnings


def _extract_target_exec_from_wrap_cmd(wrap_cmd: list[str]) -> str:
    for part in wrap_cmd:
        cleaned = _strip_outer_quotes(part)
        if not cleaned:
            continue
        if "=" in cleaned and not cleaned.startswith(("/", "./", "~")):
            continue
        if Path(cleaned).name.lower() in _WRAP_SKIP_TOKENS:
            continue
        if cleaned.startswith("-"):
            continue
        return cleaned
    return ""


def _resolve_wrap_target_from_command(
    wrap_cmd: list[str],
    games: list[GameMapping],
) -> list[GameMapping]:
    """Identifica automaticamente qual jogo JKSV corresponde ao executável passado para `--wrap-auto`."""
    if not games or not wrap_cmd:
        return []
    target_raw = _extract_target_exec_from_wrap_cmd(wrap_cmd)
    if not target_raw:
        return []
    target_path = Path(os.path.expanduser(target_raw))
    target_hay = f"{target_path.parent.name} {target_path.stem} {target_path.name}"

    best: tuple[float, GameMapping] | None = None
    for game in games:
        score = 0.0
        if target_path.is_absolute() and _paths_share_install_root(game.local_dir, target_path.parent):
            score = 10.0
        else:
            aff = _name_affinity_score(game.name, Path(target_hay))
            if aff >= 0.6:
                score = aff * 5.0
        if score > 0 and (best is None or score > best[0]):
            best = (score, game)
    return [best[1]] if best else []


def _merge_discovered_games(
    manual_games: list[GameMapping],
    discovered_emu: list[GameMapping],
    discovered_recomps: list[GameMapping],
) -> list[GameMapping]:
    """Combina jogos manuais + emuladores + recomps (descarta emulador sintético quando há recomp real)."""
    recomp_folders_lower = {g.jksv_folder.lower() for g in discovered_recomps}
    real_emu_folders_lower = {
        g.jksv_folder.lower() for g in discovered_emu if g.local_dir.is_dir()
    }
    filtered_emu = [
        g
        for g in discovered_emu
        if g.local_dir.is_dir() or g.jksv_folder.lower() not in recomp_folders_lower
    ]
    adjusted_recomps = [
        GameMapping(
            name=f"{r.name} (Recomp)",
            jksv_folder=r.jksv_folder,
            local_dir=r.local_dir,
            process_names=r.process_names,
            required_files=r.required_files,
            slot_map=r.slot_map,
            ignore_patterns=r.ignore_patterns,
            jksv_profile=r.jksv_profile,
            enabled=r.enabled,
        )
        if r.jksv_folder.lower() in real_emu_folders_lower
        else r
        for r in discovered_recomps
    ]
    return list(manual_games) + filtered_emu + adjusted_recomps


def find_emulator_desktop_entries(
    emulator_names: list[str] | tuple[str, ...] | None = None,
    *,
    desktop_dirs: tuple[Path, ...] | None = None,
) -> list[tuple[str, Path, str]]:
    """Localiza atalhos `.desktop` de emuladores (Eden, Ryujinx, Sudachi, Citron, Yuzu, RetroArch)."""
    dirs = (
        desktop_dirs
        if desktop_dirs is not None
        else tuple(_expand_path(d) for d in DEFAULT_DESKTOP_DIRS)
    )
    wanted_keys: list[tuple[str, tuple[str, ...]]] = []
    if emulator_names:
        for raw_name in emulator_names:
            cleaned = raw_name.strip()
            if not cleaned:
                continue
            low = cleaned.lower()
            tokens = EMULATOR_DESKTOP_HINTS.get(low) or (low.split()[0],)
            wanted_keys.append((cleaned, tokens))
    else:
        for key, tokens in EMULATOR_DESKTOP_HINTS.items():
            wanted_keys.append((key.capitalize(), tokens))

    found: list[tuple[str, Path, str]] = []
    seen_paths: set[Path] = set()
    for ddir in dirs:
        if not ddir.is_dir():
            continue
        for entry in sorted(ddir.glob("*.desktop")):
            if entry in seen_paths:
                continue
            try:
                lines = entry.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            in_main = False
            desk_name = ""
            desk_exec = ""
            for raw_line in lines:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    in_main = line == "[Desktop Entry]"
                    continue
                if not in_main:
                    continue
                if line.startswith("Name=") and not desk_name:
                    desk_name = line.split("=", 1)[1].strip()
                elif line.startswith("Exec=") and not desk_exec:
                    desk_exec = line.split("=", 1)[1].strip()
            if not desk_exec:
                continue
            haystack = f"{entry.stem} {desk_name} {desk_exec}".lower()
            for label, tokens in wanted_keys:
                if any(tok in haystack for tok in tokens):
                    found.append((label, entry, desk_exec))
                    seen_paths.add(entry)
                    break
    return found


def install_emulator_desktop_wrappers(
    emulator_roots: tuple[EmulatorSaveRoot, ...] = (),
    *,
    extra_emulators: list[str] | tuple[str, ...] = (),
    desktop_dirs: tuple[Path, ...] | None = None,
    sync_bin: Path | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Envolve atalhos `.desktop` de emuladores (Eden, Ryujinx, RetroArch, etc.) com `--wrap`."""
    binary = sync_bin or (Path.home() / ".local" / "bin" / "memcard-switch-sync")
    target_names: list[str] = []
    for root in emulator_roots:
        if root.enabled and root.name:
            target_names.append(root.name)
    for name in extra_emulators:
        if name.strip():
            target_names.append(name.strip())
    entries = find_emulator_desktop_entries(
        target_names or None, desktop_dirs=desktop_dirs
    )
    reports: list[str] = []
    for label, desk_path, current_exec in entries:
        if _is_desktop_exec_wrapped(current_exec):
            logger.debug("[wrap:emu] %s já está configurado em %s.", label, desk_path.name)
            continue
        new_exec = (
            f"{quote_desktop_exec_arg(str(binary))} "
            f"--emulator {quote_desktop_exec_arg(label)} "
            f"--wrap -- {current_exec}"
        )
        report = _replace_desktop_exec_line(desk_path, new_exec, dry_run=dry_run)
        if report:
            reports.append(report)
    return reports


def unwrap_desktop_entries(
    *,
    game_filter: str | None = None,
    desktop_dirs: tuple[Path, ...] | None = None,
    dry_run: bool = False,
) -> list[str]:
    """Restaura atalhos `.desktop` a partir dos `.desktop.memcard.bak` (ou remove o prefixo `--wrap`)."""
    dirs = (
        desktop_dirs
        if desktop_dirs is not None
        else tuple(_expand_path(d) for d in DEFAULT_DESKTOP_DIRS)
    )
    wanted = (game_filter or "").strip().lower()
    reports: list[str] = []
    handled: set[Path] = set()

    for ddir in dirs:
        if not ddir.is_dir():
            continue
        # 1. Restaura backups .desktop.memcard.bak
        for bak_path in sorted(ddir.glob("*.desktop.memcard.bak")):
            orig_name = bak_path.name[: -len(".memcard.bak")]
            desk_path = ddir / orig_name
            try:
                current_text = desk_path.read_text(encoding="utf-8", errors="ignore") if desk_path.is_file() else ""
            except OSError:
                current_text = ""
            if wanted and wanted not in orig_name.lower() and wanted not in current_text.lower():
                continue
            handled.add(desk_path)
            if dry_run:
                msg = f"[dry-run] Restauraria {desk_path} a partir de {bak_path.name}"
                logger.info("[unwrap] %s", msg)
                reports.append(msg)
                continue
            shutil.copy2(bak_path, desk_path)
            bak_path.unlink(missing_ok=True)
            msg = f"Atalho restaurado: {desk_path} (backup {bak_path.name} removido)"
            logger.info("[unwrap] %s", msg)
            reports.append(msg)

        # 2. Fallback: .desktop envolvido sem arquivo .bak
        for desk_path in sorted(ddir.glob("*.desktop")):
            if desk_path in handled:
                continue
            try:
                lines = desk_path.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)
            except OSError:
                continue
            full_lower = "".join(lines).lower()
            if not _is_desktop_exec_wrapped(full_lower):
                continue
            if wanted and wanted not in desk_path.name.lower() and wanted not in full_lower:
                continue

            out_lines: list[str] = []
            in_main = False
            unwrapped = False
            for raw_line in lines:
                stripped = raw_line.strip()
                if stripped.startswith("["):
                    in_main = stripped == "[Desktop Entry]"
                elif in_main and not unwrapped and stripped.startswith("Exec="):
                    exec_val = stripped.split("=", 1)[1].strip()
                    if _is_desktop_exec_wrapped(exec_val) and " -- " in exec_val:
                        orig_exec = exec_val.split(" -- ", 1)[1].strip()
                        eol = "\n" if raw_line.endswith("\n") else ""
                        out_lines.append(f"Exec={orig_exec}{eol}")
                        unwrapped = True
                        continue
                out_lines.append(raw_line)
            if not unwrapped:
                continue
            if dry_run:
                msg = f"[dry-run] Removeria --wrap de {desk_path}"
                logger.info("[unwrap] %s", msg)
                reports.append(msg)
                continue
            desk_path.write_text("".join(out_lines), encoding="utf-8")
            msg = f"Wrapper removido de {desk_path}"
            logger.info("[unwrap] %s", msg)
            reports.append(msg)

    return reports


def format_launch_options(
    game_name: str,
    *,
    sync_bin: Path | None = None,
    is_appimage: bool = False,
) -> dict[str, str]:
    """Gera opções de inicialização prontas para Steam / Steam Deck, Lutris e Heroic."""
    binary = str(sync_bin or (Path.home() / ".local" / "bin" / "memcard-switch-sync"))
    quoted_bin = quote_desktop_exec_arg(binary)
    quoted_game = quote_desktop_exec_arg(game_name)
    env_prefix = "APPIMAGE_EXTRACT_AND_RUN=1 " if is_appimage else ""
    steam_cmd = f"{env_prefix}{quoted_bin} --game {quoted_game} --wrap -- %command%"
    steam_appimage_cmd = (
        f"APPIMAGE_EXTRACT_AND_RUN=1 {quoted_bin} --game {quoted_game} --wrap -- %command%"
    )
    lutris_prefix = f"{quoted_bin} --game {quoted_game} --wrap --"
    heroic_args = f"--game {quoted_game} --wrap --"
    return {
        "steam": steam_cmd,
        "steam_deck_appimage": steam_appimage_cmd,
        "lutris_command_prefix": lutris_prefix,
        "heroic_wrapper_bin": binary,
        "heroic_wrapper_args": heroic_args,
    }


def _check_game_wrapped(
    game: GameMapping,
    *,
    desktop_dirs: tuple[Path, ...] | None = None,
) -> tuple[bool, str]:
    """Retorna `(is_wrapped, desktop_filename)` para um jogo."""
    match = find_matching_desktop_entry(
        game.name, game.local_dir, desktop_dirs=desktop_dirs
    )
    if match is None:
        return False, ""
    desk_path, current_exec, _hints = match
    return _is_desktop_exec_wrapped(current_exec), desk_path.name


def publish_pc_sync_status(
    backend: RcloneBackend,
    results: list[tuple[GameMapping, GameSyncResult, str]],
    *,
    config: SyncConfig,
    dry_run: bool = False,
    desktop_dirs: tuple[Path, ...] | None = None,
) -> None:
    """Publica telemetria multi-cliente em `.memcard-clients/<device-id>.json` e recibo legado `.memcard-pc-status.json`."""
    if dry_run or not hasattr(backend, "upload_root_file"):
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    device_id = get_client_device_id(config)
    import platform

    hostname = (_hostname() or device_id).strip()
    os_tag = detect_os_tag()

    games_map: dict[str, dict] = {}
    wrapped_games: list[str] = []
    for game, res, eff_profile in results:
        is_wrapped, desktop_name = (
            _check_game_wrapped(game, desktop_dirs=desktop_dirs)
            if os_tag == "linux"
            else (False, "")
        )
        if is_wrapped:
            wrapped_games.append(game.name)
        games_map[game.jksv_folder.lower()] = {
            "game": game.name,
            "jksv_folder": game.jksv_folder,
            "local_dir": str(game.local_dir),
            "profile": eff_profile,
            "action": res.action,
            "remote_zip": res.remote_zip,
            "detail": res.detail,
            "wrapped": is_wrapped,
            "desktop_entry": desktop_name,
            "synced_at": now_iso,
            "config_updated_at": config.config_updated_at,
        }

    client_payload = {
        "device_id": device_id,
        "hostname": hostname,
        "os": os_tag,
        "platform_detail": platform.platform(),
        "agent_version": AGENT_VERSION,
        "pc_prefix": config.pc_prefix,
        "updated_at": now_iso,
        "config_updated_at": config.config_updated_at,
        "wrapped_games": sorted(set(wrapped_games)),
        "games": games_map,
    }
    serialized = json.dumps(client_payload, indent=2, ensure_ascii=False) + "\n"
    with tempfile.TemporaryDirectory(prefix="memcard-status-") as tmpdir:
        client_rel = f"{REMOTE_CLIENTS_DIR}/{device_id}.json"
        client_out = Path(tmpdir) / f"{device_id}.json"
        client_out.write_text(serialized, encoding="utf-8")
        try:
            backend.upload_root_file(client_out, client_rel)
        except Exception as exc:
            logger.debug("Não foi possível publicar %s: %s", client_rel, exc)

        # Mantém também o arquivo legado para compatibilidade com painéis/backends anteriores
        legacy_out = Path(tmpdir) / REMOTE_STATUS_FILENAME
        legacy_out.write_text(serialized, encoding="utf-8")
        try:
            backend.upload_root_file(legacy_out, REMOTE_STATUS_FILENAME)
        except Exception as exc:
            logger.debug("Não foi possível publicar %s: %s", REMOTE_STATUS_FILENAME, exc)


def collect_status_rows(
    games: list[tuple[GameMapping, str]],
    *,
    config: SyncConfig,
    state: dict,
    desktop_dirs: tuple[Path, ...] | None = None,
) -> list[dict[str, str]]:
    """Monta linhas de diagnóstico para `--status`."""
    games_state = state.get("games") if isinstance(state.get("games"), dict) else {}
    rows: list[dict[str, str]] = []
    for game, source in games:
        gstate = games_state.get(game.slug) if isinstance(games_state, dict) else None
        gstate = gstate if isinstance(gstate, dict) else {}
        eff_prof = (
            game.jksv_profile or config.profile_for_folder(game.jksv_folder) or ""
        ).strip() or "Todos"
        is_wrapped, desk_name = _check_game_wrapped(game, desktop_dirs=desktop_dirs)
        if is_wrapped:
            wrap_label = f"ativo ({desk_name})"
        elif desk_name:
            wrap_label = f"sem wrap ({desk_name})"
        else:
            wrap_label = "-"
        last_sync = str(gstate.get("last_sync_at") or "-")
        if "T" in last_sync:
            last_sync = last_sync.split(".", 1)[0].replace("T", " ")
        rows.append(
            {
                "game": game.name,
                "jksv_folder": game.jksv_folder,
                "source": source,
                "profile": eff_prof,
                "wrap": wrap_label,
                "wrapped": "true" if is_wrapped else "false",
                "last_sync": last_sync,
                "last_remote_zip": str(gstate.get("last_remote_zip") or "-"),
                "local_dir": str(game.local_dir),
                "exists": "sim" if game.local_dir.is_dir() else "nao",
            }
        )
    return rows


def render_status_table(rows: list[dict[str, str]]) -> str:
    """Formata uma tabela legível para `memcard-switch-sync --status`."""
    if not rows:
        return "Nenhum jogo mapeado ou descoberto ainda."
    headers = [
        ("Jogo", "game"),
        ("Origem", "source"),
        ("Perfil", "profile"),
        ("Wrapper .desktop", "wrap"),
        ("Último sync", "last_sync"),
        ("Pasta local", "local_dir"),
    ]
    widths: list[int] = []
    for title, key in headers:
        max_len = max([len(title)] + [len(str(r.get(key, ""))) for r in rows])
        widths.append(min(max_len, 48))

    def _fmt_cell(val: str, width: int) -> str:
        if len(val) > width:
            return val[: max(1, width - 1)] + "…"
        return val.ljust(width)

    header_line = " | ".join(_fmt_cell(t, w) for (t, _), w in zip(headers, widths))
    sep_line = "-+-".join("-" * w for w in widths)
    lines = [header_line, sep_line]
    for r in rows:
        lines.append(
            " | ".join(_fmt_cell(str(r.get(k, "")), w) for (_, k), w in zip(headers, widths))
        )
    return "\n".join(lines)


def _restart_watch_service_if_active() -> bool:
    """Reinicia switch-sync-watch.service (systemd --user) se estiver ativo, evitando processo antigo em memória."""
    if os.name == "nt" or not shutil.which("systemctl"):
        return False
    try:
        res = subprocess.run(
            ["systemctl", "--user", "try-restart", "switch-sync-watch.service"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _post_self_update_refresh(config_path: Path, target_script: Path | None = None) -> None:
    """Após --self-update, reinicia o daemon --watch e executa um sync rápido com o binário novo."""
    if _restart_watch_service_if_active():
        logger.info("Serviço switch-sync-watch.service reiniciado com a nova versão.")
    script = (target_script or Path(__file__)).resolve()
    if config_path.is_file() and script.is_file():
        try:
            subprocess.run(
                [sys.executable, str(script), "--config", str(config_path)],
                timeout=60,
                check=False,
            )
        except Exception as exc:
            logger.debug("Não foi possível republicar status pós-update: %s", exc)


def self_update_agent(
    update_url: str,
    *,
    target_path: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
    timeout: float = 15.0,
) -> tuple[bool, str]:
    """Baixa a versão mais recente do agente do painel, valida SHA-256 e substitui atomicamente."""
    url = (update_url or "").strip()
    if not url:
        raise ValueError(
            "URL do agente ausente. Passe --update-url http://<IP>:8000/connect/agent/switch-pc-sync.py "
            "ou configure 'agent_url' em switch-sync.json."
        )
    if not url.endswith("/switch-pc-sync.py") and "/connect/agent/" not in url:
        url = url.rstrip("/") + "/connect/agent/switch-pc-sync.py"

    target = (target_path or Path(__file__)).resolve()
    current_sha = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else ""

    import urllib.request

    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"memcard-switch-sync/{AGENT_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
        remote_version = (resp.headers.get("X-MemCard-Agent-Version") or "").strip()
        expected_sha = (resp.headers.get("X-MemCard-Agent-SHA256") or "").strip().lower()

    if not data:
        raise RuntimeError("Resposta vazia ao baixar atualização do agente.")

    actual_sha = hashlib.sha256(data).hexdigest().lower()
    if expected_sha and actual_sha != expected_sha:
        raise RuntimeError(
            f"SHA-256 divergente na atualização do agente (esperado {expected_sha[:12]}, obtido {actual_sha[:12]})."
        )

    source_text = data.decode("utf-8")
    if not remote_version:
        m_ver = re.search(r'^AGENT_VERSION\s*=\s*["\']([^"\']+)["\']', source_text, re.M)
        remote_version = m_ver.group(1) if m_ver else "desconhecida"

    # Valida sintaxe Python antes de tocar no binário instalado
    compile(source_text, str(target), "exec")

    if not force and current_sha and actual_sha == current_sha:
        return False, f"Agente já está atualizado (versão {AGENT_VERSION}, sha256 {actual_sha[:12]})."

    if dry_run:
        return (
            True,
            f"[dry-run] Atualizaria {target} da versão {AGENT_VERSION} para {remote_version} (sha256 {actual_sha[:12]}).",
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".agent-update-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if os.name != "nt":
            try:
                mode = target.stat().st_mode if target.exists() else 0o755
                os.chmod(tmp_path, mode | 0o111)
            except OSError:
                pass
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return (
        True,
        f"Agente atualizado com sucesso: {AGENT_VERSION} -> {remote_version} (sha256 {actual_sha[:12]}).",
    )


def _parse_semver_tuple(raw: str) -> tuple[int, ...] | None:
    nums = re.findall(r"\d+", raw or "")
    if not nums:
        return None
    return tuple(int(n) for n in nums[:4])


def _is_running_from_git_checkout(target: Path) -> bool:
    """Retorna True apenas se o arquivo for o código-fonte dentro do repositório Git do MemCard.

    Não bloqueia instalações em `~/.local/bin/memcard-switch-sync` gerenciadas por GNU Stow / dotfiles.
    """
    for parent in list(target.parents)[:5]:
        if (parent / ".git").exists() and (
            (parent / "panel" / "saves" / "client_scripts" / "switch_pc_sync.py").exists()
            or (parent / "docker-compose.yml").exists()
        ):
            return True
    return False


def check_and_apply_remote_agent_update(
    backend: RcloneBackend,
    *,
    target_path: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> tuple[bool, str]:
    """Verifica `/jksv/.memcard-agent/version.json` no WebDAV e atualiza este agente automaticamente se houver nova versão."""
    if not hasattr(backend, "download_root_file"):
        return False, "Backend sem suporte a download de arquivos raiz."

    if target_path is None:
        raw_self = Path(__file__)
        if raw_self.is_symlink():
            return False, "Executando via symlink de desenvolvimento; auto-update ignorado."
        target = raw_self.resolve()
        if _is_running_from_git_checkout(target):
            return False, "Executando dentro de repositório Git; auto-update ignorado."
    else:
        target = target_path.resolve()

    current_sha = hashlib.sha256(target.read_bytes()).hexdigest().lower() if target.is_file() else ""

    with tempfile.TemporaryDirectory(prefix="memcard-autoupdate-") as tmpdir:
        ver_tmp = Path(tmpdir) / "version.json"
        if not backend.download_root_file(REMOTE_AGENT_VERSION_PATH, ver_tmp):
            return False, "Nenhum pacote publicado em /jksv/.memcard-agent/."
        try:
            meta = json.loads(ver_tmp.read_text(encoding="utf-8"))
        except Exception as exc:
            return False, f"version.json remoto inválido: {exc}"
        if not isinstance(meta, dict):
            return False, "version.json remoto inválido."

        expected_sha = str(meta.get("sha256") or "").strip().lower()
        remote_version = str(meta.get("version") or "").strip() or "desconhecida"
        if not expected_sha or len(expected_sha) != 64:
            return False, "SHA-256 ausente ou inválido em /jksv/.memcard-agent/version.json."

        if not force and current_sha and expected_sha == current_sha:
            return False, f"Agente já está na versão mais recente ({AGENT_VERSION})."

        if not force:
            cur_ver = _parse_semver_tuple(AGENT_VERSION)
            rem_ver = _parse_semver_tuple(remote_version)
            if cur_ver is not None and rem_ver is not None and rem_ver < cur_ver:
                return (
                    False,
                    f"Versão local ({AGENT_VERSION}) é mais nova que a remota ({remote_version}); downgrade ignorado.",
                )

        if dry_run:
            return (
                True,
                f"[dry-run] Atualizaria {target} via WebDAV ({AGENT_VERSION} -> {remote_version}, sha256 {expected_sha[:12]}).",
            )

        script_tmp = Path(tmpdir) / "switch-pc-sync.py"
        if not backend.download_root_file(REMOTE_AGENT_SCRIPT_PATH, script_tmp):
            raise RuntimeError("Não foi possível baixar /jksv/.memcard-agent/switch-pc-sync.py.")

        data = script_tmp.read_bytes()
        actual_sha = hashlib.sha256(data).hexdigest().lower()
        if actual_sha != expected_sha:
            raise RuntimeError(
                f"SHA-256 divergente no auto-update WebDAV (esperado {expected_sha[:12]}, obtido {actual_sha[:12]})."
            )

        source_text = data.decode("utf-8")
        compile(source_text, str(target), "exec")

        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".agent-autoupdate-", dir=target.parent)
        tmp_out = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            if os.name != "nt":
                try:
                    mode = target.stat().st_mode if target.exists() else 0o755
                    os.chmod(tmp_out, mode | 0o111)
                except OSError:
                    pass
            os.replace(tmp_out, target)
        except Exception:
            tmp_out.unlink(missing_ok=True)
            raise

    return (
        True,
        f"Agente atualizado automaticamente via WebDAV: {AGENT_VERSION} -> {remote_version} (sha256 {expected_sha[:12]}).",
    )


def _reexec_current_process() -> None:
    """Reinicia o processo atual em cima do novo binário atualizado (com guarda anti-loop)."""
    env = dict(os.environ)
    env["MEMCARD_AUTO_UPDATED"] = "1"
    os.execve(sys.executable, [sys.executable, *sys.argv], env)


_IN_CLOSE_WRITE = 0x00000008
_IN_MOVED_TO = 0x00000080
_IN_CREATE = 0x00000100
_IN_DELETE = 0x00000200
_IN_NONBLOCK = 0o0004000
_IN_CLOEXEC = 0o2000000
_INOTIFY_EVENT_STRUCT = struct.Struct("iIII")


SWITCH_WATCHER_MAX_DEPTH = 4
SWITCH_WATCHER_MAX_DIRS = 512
SWITCH_WATCHER_MAX_QUEUE = 64
SWITCH_FALLBACK_BASE_S = 10.0
SWITCH_FALLBACK_MAX_S = 60.0
SWITCH_BACKOFF_BASE_S = 15.0
SWITCH_BACKOFF_MAX_S = 300.0
SWITCH_MAX_RETRIES = 5


class BoundedSwitchQueue:
    """One durable row per game. Limit the working batch, never discard another game."""

    def __init__(self, max_size: int = SWITCH_WATCHER_MAX_QUEUE, journal: Path | None = None):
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
            delay = min(SWITCH_BACKOFF_MAX_S, SWITCH_BACKOFF_BASE_S * 2 ** min(failures, SWITCH_MAX_RETRIES))
            db.execute("""UPDATE pending SET failures=failures+1, retry_at=?, running=0
                WHERE slug=?""", (datetime.now(timezone.utc).timestamp() + delay, slug))
            return delay

    def backoff_games(self) -> list[str]:
        with self._lock:
            return [s for s, in self._db.execute("SELECT slug FROM pending WHERE failures>0 ORDER BY slug")]

    def has_session(self, slug: str) -> bool:
        with self._lock:
            return self._db.execute(
                "SELECT 1 FROM pending WHERE slug GLOB ? LIMIT 1", (f"wrap:{slug}:*",)
            ).fetchone() is not None

    def snapshot_len(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()
            self._owner.close()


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


def _dir_fingerprint(game_dir: Path) -> tuple[int, int, int]:
    if not game_dir.is_dir():
        return 0, 0, 0
    count = 0
    total_bytes = 0
    max_mtime_ns = 0
    for root, dirnames, filenames in os.walk(game_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            if fname.startswith("."):
                continue
            try:
                st = (Path(root) / fname).stat()
            except OSError:
                continue
            count += 1
            total_bytes += st.st_size
            if st.st_mtime_ns > max_mtime_ns:
                max_mtime_ns = st.st_mtime_ns
    return count, total_bytes, max_mtime_ns


def _check_save_stability(
    game_dir: Path,
    stability_seconds: float,
    stop_event: threading.Event | None = None,
) -> tuple[int, int, int] | None:
    prev = _dir_fingerprint(game_dir)
    if stop_event is not None:
        if stop_event.wait(max(0.05, stability_seconds)):
            return None
    else:
        time.sleep(max(0.05, stability_seconds))
    cur = _dir_fingerprint(game_dir)
    return cur if cur == prev else None


class LocalSaveWatcher:
    """Monitora pastas locais de saves via `inotify` recursivo limitado com fallback adaptativo."""

    def __init__(self, games: list[GameMapping], *, enable_inotify: bool = True):
        self._fd: int | None = None
        self._libc = None
        self._wd_to_slug: dict[int, str] = {}
        self._watched_dirs: dict[Path, str] = {}
        self._mtime_cache: dict[str, tuple[int, int, int]] = {}
        self._games_by_slug: dict[str, GameMapping] = {}
        self._enable_inotify = enable_inotify and sys.platform.startswith("linux")
        self._fallback_interval = SWITCH_FALLBACK_BASE_S
        self._init_inotify()
        self.update_games(games)

    @property
    def using_inotify(self) -> bool:
        return self._fd is not None

    def _init_inotify(self) -> None:
        if not self._enable_inotify:
            return
        try:
            libc_name = ctypes.util.find_library("c") or "libc.so.6"
            libc = ctypes.CDLL(libc_name, use_errno=True)
            libc.inotify_init1.argtypes = [ctypes.c_int]
            libc.inotify_init1.restype = ctypes.c_int
            libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
            libc.inotify_add_watch.restype = ctypes.c_int
            fd = libc.inotify_init1(_IN_NONBLOCK | _IN_CLOEXEC)
            if fd >= 0:
                self._libc = libc
                self._fd = fd
        except Exception:
            self._fd = None
            self._libc = None

    def _snapshot_game_dir(self, game: GameMapping) -> tuple[int, int, int]:
        return _dir_fingerprint(game.local_dir)

    def _add_watch_dir(self, path: Path, slug: str) -> None:
        if self._fd is None or self._libc is None or not path.is_dir():
            return
        if len(self._watched_dirs) >= SWITCH_WATCHER_MAX_DIRS:
            return
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in self._watched_dirs:
            return
        mask = _IN_CLOSE_WRITE | _IN_MOVED_TO | _IN_CREATE | _IN_DELETE
        wd = self._libc.inotify_add_watch(self._fd, os.fsencode(str(resolved)), mask)
        if wd >= 0:
            self._wd_to_slug[wd] = slug
            self._watched_dirs[resolved] = slug

    def update_games(self, games: list[GameMapping]) -> None:
        self._games_by_slug = {g.slug: g for g in games}
        for game in games:
            if game.slug not in self._mtime_cache:
                self._mtime_cache[game.slug] = self._snapshot_game_dir(game)
            if self._fd is not None and game.local_dir.is_dir():
                base_depth = len(game.local_dir.parts)
                for root, dirnames, _files in os.walk(game.local_dir):
                    cur_path = Path(root)
                    depth = len(cur_path.parts) - base_depth
                    dirnames[:] = [
                        d
                        for d in dirnames
                        if depth < SWITCH_WATCHER_MAX_DEPTH and not d.startswith(".")
                    ]
                    self._add_watch_dir(cur_path, game.slug)
                    if len(self._watched_dirs) >= SWITCH_WATCHER_MAX_DIRS:
                        break

    def wait_for_changes(self, timeout: float) -> set[str]:
        """Aguarda até `timeout` segundos por eventos locais e retorna slugs de jogos alterados."""
        changed: set[str] = set()
        wait_sec = max(0.0, float(timeout))
        if self._fd is not None:
            try:
                ready, _, _ = select.select([self._fd], [], [], wait_sec)
            except (OSError, ValueError):
                ready = []
            if ready:
                try:
                    raw = os.read(self._fd, 65536)
                except BlockingIOError:
                    raw = b""
                except OSError:
                    raw = b""
                offset = 0
                hdr_size = _INOTIFY_EVENT_STRUCT.size
                while offset + hdr_size <= len(raw):
                    wd, _mask, _cookie, name_len = _INOTIFY_EVENT_STRUCT.unpack_from(raw, offset)
                    offset += hdr_size
                    ev_name = raw[offset : offset + name_len].rstrip(b"\x00").decode(
                        "utf-8", errors="ignore"
                    )
                    offset += name_len
                    if ev_name.startswith("."):
                        continue
                    slug = self._wd_to_slug.get(wd)
                    if slug:
                        changed.add(slug)
            return changed

        # Fallback adaptativo cross-platform (Windows/macOS/sem inotify)
        sleep_for = max(1.0, self._fallback_interval) if wait_sec <= 1.0 else max(wait_sec, self._fallback_interval)
        time.sleep(sleep_for)
        for slug, game in self._games_by_slug.items():
            snap = self._snapshot_game_dir(game)
            prev = self._mtime_cache.get(slug)
            if prev is not None and snap != prev:
                changed.add(slug)
            self._mtime_cache[slug] = snap
        if changed:
            self._fallback_interval = SWITCH_FALLBACK_BASE_S
        else:
            self._fallback_interval = min(SWITCH_FALLBACK_MAX_S, self._fallback_interval * 1.5)
        return changed

    def refresh_snapshots(self, slugs: set[str] | None = None) -> None:
        targets = slugs if slugs is not None else set(self._games_by_slug)
        for slug in targets:
            game = self._games_by_slug.get(slug)
            if game is not None:
                self._mtime_cache[slug] = self._snapshot_game_dir(game)

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
            self._wd_to_slug.clear()
            self._watched_dirs.clear()


def run_watch_loop(
    config_path: Path,
    *,
    interval_seconds: float = DEFAULT_WATCH_INTERVAL,
    max_interval_seconds: float = MAX_WATCH_INTERVAL,
    no_remote_config: bool = False,
    dry_run: bool = False,
    ignore_running: bool = False,
    enable_inotify: bool = True,
    notify_enabled: bool = True,
    max_iterations: int | None = None,
) -> int:
    """Monitora mudanças do painel (polling adaptativo + ETag) e alterações locais de saves (`inotify`)."""
    config = SyncConfig.from_file(config_path)
    backend = RcloneBackend(config.remote)
    last_marker: str | None = None
    last_agent_marker: str | None = None
    iterations = 0
    base_interval = max(1.0, float(interval_seconds))
    max_interval = max(base_interval, float(max_interval_seconds))
    current_remote_interval = base_interval
    next_remote_check = 0.0

    state_file = config.state_dir / "state.json"
    state = _load_state(state_file)
    games: list[GameMapping] = list(config.games)
    # Pré-carrega recomps do cache local para o watcher começar monitorando imediatamente
    recomp_cache = state.get("discovered_recomps") or {}
    if isinstance(recomp_cache, dict):
        known_folders = {g.jksv_folder.lower() for g in games}
        for folder, info in recomp_cache.items():
            if folder.lower() in known_folders or not isinstance(info, dict):
                continue
            cdir = Path(str(info.get("local_dir") or ""))
            if cdir.is_dir() and not _is_backup_or_dump_dir(cdir):
                games.append(
                    GameMapping(
                        name=folder,
                        jksv_folder=folder,
                        local_dir=cdir,
                        process_names=tuple(str(p) for p in (info.get("process_names") or [])),
                    )
                )

    watcher = LocalSaveWatcher(games, enable_inotify=enable_inotify)
    _release_startup_memory()
    event_queue = BoundedSwitchQueue(journal=None if dry_run else config.state_dir / "switch-pending.sqlite3")
    deferred_running: set[str] = set()
    counters = {"success": 0, "error": 0, "last_event_at": None}
    local_debounce = max(2.0, float(config.save_debounce_seconds or 0.0))
    last_deferred_check = 0.0

    def _any_game_running() -> bool:
        if ignore_running:
            return False
        for g in games:
            if g.process_names and find_running_processes(g.process_names):
                return True
        return False

    status_writer = WatcherStatusWriter()

    def _publish_status(label: str, paused_until: str | None = None, control: dict | None = None) -> None:
        ctrl = control or load_watcher_control(config.state_dir)
        status_writer.write(
            config.state_dir,
            {
                "state": label,
                "queue_len": event_queue.snapshot_len(),
                "deferred_games": sorted(deferred_running),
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

    if os.environ.get("MEMCARD_AUTO_UPDATED") == "1":
        # Recém-reiniciado após auto-update: registra o marker atual e libera futuras atualizações no daemon
        try:
            last_agent_marker = backend.stat_root_file(REMOTE_AGENT_VERSION_PATH)
        except Exception:
            last_agent_marker = None
        os.environ.pop("MEMCARD_AUTO_UPDATED", None)

    logger.info(
        "[watch] Monitorando %s (polling adaptativo %.1fs..%.1fs | inotify local: %s)...",
        config.remote,
        base_interval,
        max_interval,
        "ativo" if watcher.using_inotify else "fallback mtime",
    )
    initial_discovery_done = False
    try:
        while max_iterations is None or iterations < max_iterations:
            iterations += 1
            now_mono = time.monotonic()
            control = load_watcher_control(config.state_dir)
            paused, paused_until = _is_watcher_paused(control)
            if paused:
                _publish_status("paused", paused_until=paused_until, control=control)
                if max_iterations is not None and iterations >= max_iterations:
                    break
                time.sleep(min(2.0, max(0.25, next_remote_check - time.monotonic())))
                continue

            pause_during_gameplay = bool(control.get("pause_during_gameplay", True)) and not ignore_running

            # Recheck deferred active games every 10s without spinning sync_game
            if deferred_running and (now_mono - last_deferred_check >= 10.0):
                last_deferred_check = now_mono
                games_map = {g.slug: g for g in games}
                for slug in list(deferred_running):
                    g = games_map.get(slug)
                    if g is None or not (g.process_names and find_running_processes(g.process_names)):
                        deferred_running.discard(slug)
                        event_queue.enqueue(slug, now_ts=now_mono)

            # 1. Verifica mudanças remotas (polling adaptativo com ETag/HTTP HEAD)
            if now_mono >= next_remote_check and not (pause_during_gameplay and _any_game_running()):
                try:
                    # 1a. Verifica se há nova versão do agente publicada em /jksv/.memcard-agent/
                    if config.auto_update and not dry_run:
                        agent_marker = backend.stat_root_file(REMOTE_AGENT_VERSION_PATH)
                        if agent_marker is not None and agent_marker != last_agent_marker:
                            try:
                                updated, upd_msg = check_and_apply_remote_agent_update(
                                    backend, dry_run=False
                                )
                                last_agent_marker = agent_marker
                                if updated:
                                    logger.info("[watch] %s Reiniciando monitor...", upd_msg)
                                    watcher.close()
                                    _reexec_current_process()
                            except Exception as exc:
                                logger.warning("[watch] Falha no auto-update do agente: %s", exc)

                    poll_config = config.remote_config_sync and not no_remote_config
                    marker = backend.stat_root_file(REMOTE_CONFIG_FILENAME) if poll_config else None
                    if (not initial_discovery_done) or (marker is not None and marker != last_marker):
                        logger.info("[watch] Atualizando descoberta e sincronizando jogos...")
                        try:
                            with acquire_local_lock(config.state_dir, blocking=False):
                                if poll_config:
                                    config = refresh_config_from_remote(
                                        config, config_path, backend, dry_run=dry_run
                                    )
                                state_file = config.state_dir / "state.json"
                                state = _load_state(state_file)
                                remote_scan_req = config.remote_scan_requested_at
                                force_remote_scan = bool(remote_scan_req) and (
                                    remote_scan_req != str(state.get("last_remote_scan_at") or "")
                                )
                                discovered_recomps = discover_recomp_games(
                                    config,
                                    backend,
                                    state,
                                    already_mapped_folders=None,
                                    dry_run=dry_run,
                                    force_rescan=force_remote_scan,
                                )
                                if force_remote_scan and not dry_run:
                                    state["last_remote_scan_at"] = remote_scan_req
                                if config.auto_wrap_desktop:
                                    install_desktop_wrappers(
                                        list(config.games) + discovered_recomps, dry_run=dry_run
                                    )
                                games = list(config.games) + discovered_recomps
                                watcher.update_games(games)
                                empty_at_start = set()
                                if not initial_discovery_done and len(games) >= 8:
                                    candidates = [g for g in games if g.enabled and not g.jksv_profile
                                                  and not _set_dir(config, g).exists()
                                                  and not state.get("games", {}).get(g.slug)]
                                    if len(candidates) >= 8:
                                        empty_at_start = backend.empty_remote_folders()
                                recorded: list[tuple[GameMapping, GameSyncResult, str]] = []
                                for game in games:
                                    if event_queue.has_session(game.slug):
                                        # Only the original binding may consume pending progress.
                                        continue
                                    eff_prof = (
                                        game.jksv_profile
                                        or config.profile_for_folder(game.jksv_folder)
                                        or ""
                                    ).strip()
                                    try:
                                        res = sync_game(
                                            game,
                                            config=config,
                                            backend=backend,
                                            state=state,
                                            mode="sync",
                                            dry_run=dry_run,
                                            ignore_running=ignore_running,
                                            empty_at_start=empty_at_start,
                                        )
                                        logger.info("[watch:%s] %s: %s", res.game, res.action, res.detail)
                                        recorded.append((game, res, eff_prof))
                                    except Exception as exc:
                                        logger.error("[watch:%s] Falha: %s", game.name, exc)
                                        recorded.append(
                                            (
                                                game,
                                                GameSyncResult(
                                                    game=game.name, action="error", detail=str(exc)
                                                ),
                                                eff_prof,
                                            )
                                        )
                                if not dry_run:
                                    _save_state(state_file, state)
                                watcher.refresh_snapshots()
                                publish_pc_sync_status(
                                    backend, recorded, config=config, dry_run=dry_run
                                )
                                if not initial_discovery_done:
                                    empty_at_start.clear()
                                    _release_startup_memory()
                                initial_discovery_done = True
                                last_marker = marker
                                current_remote_interval = base_interval
                        except SyncLockBusyError:
                            logger.debug("[watch] Lock local ocupado; tentando novamente no próximo ciclo.")
                    else:
                        # Sem mudanças: aplica backoff adaptativo para economizar CPU/rede
                        current_remote_interval = min(
                            max_interval, current_remote_interval * 1.5
                        )
                except Exception as exc:
                    logger.warning("[watch] Erro temporário ao consultar servidor: %s", exc)
                    current_remote_interval = min(max_interval, current_remote_interval * 1.5)
                next_remote_check = time.monotonic() + current_remote_interval

            # 2. Sincroniza jogos alterados localmente assim que o debounce expirar
            ready_slugs = event_queue.pop_ready(local_debounce, now_ts=time.monotonic())
            if ready_slugs:
                games_by_slug = {g.slug: g for g in games}
                try:
                    with acquire_local_lock(config.state_dir, blocking=False):
                        state = _load_state(state_file)
                        recorded_local: list[tuple[GameMapping, GameSyncResult, str]] = []
                        completed_keys: list[str] = []
                        for slug in ready_slugs:
                            if slug.startswith("wrap:"):
                                game = _switch_pending_game(slug, config, games)
                                try:
                                    latest = SyncConfig.from_file(config_path)
                                    candidates = list(latest.games)
                                    if game and game not in config.games and not any(
                                            g.slug == game.slug for g in candidates):
                                        candidates.append(game)  # Discovered recomp.
                                    if (latest.state_dir != config.state_dir
                                            or _switch_pending_game(slug, latest, candidates) is None):
                                        game = None
                                except (OSError, ValueError, TypeError):
                                    game = None
                                if game is None:
                                    event_queue.retry(slug)
                                    continue
                            else:
                                if event_queue.has_session(slug):
                                    event_queue.retry(slug)
                                    continue
                                game = games_by_slug.get(slug)
                                if game is None:
                                    event_queue.complete(slug)
                                    continue
                            if _session_active(config, game):
                                deferred_running.add(slug)
                                continue
                            if pause_during_gameplay and game.process_names and find_running_processes(game.process_names):
                                deferred_running.add(slug)
                                continue
                            # Fail-safe stability check when process_names is empty or unknown
                            if max_iterations is None:
                                stability_s = 10.0 if not game.process_names else 3.0
                                if _check_save_stability(game.local_dir, stability_s) is None:
                                    event_queue.enqueue(slug)
                                    continue
                            eff_prof = (
                                game.jksv_profile
                                or config.profile_for_folder(game.jksv_folder)
                                or ""
                            ).strip()
                            try:
                                res = sync_game(
                                    game,
                                    config=config,
                                    backend=backend,
                                    state=state,
                                    mode="sync",
                                    dry_run=dry_run,
                                    ignore_running=ignore_running,
                                )
                                logger.info("[watch:local:%s] %s: %s", res.game, res.action, res.detail)
                                if res.action == "skipped_running":
                                    deferred_running.add(slug)
                                else:
                                    recorded_local.append((game, res, eff_prof))
                                    if res.action == "error":
                                        counters["error"] += 1
                                        event_queue.retry(slug)
                                    else:
                                        completed_keys.append(slug)
                                        counters["error" if res.action == "conflict" else "success"] += 1
                                    if (
                                        not dry_run
                                        and res.action == "pushed"
                                        and notify_enabled
                                        and config.notify_on_sync
                                    ):
                                        notify_desktop(
                                            f"MemCard — {game.name}",
                                            f"Save enviado para a nuvem ({res.remote_zip}).",
                                        )
                            except Exception as exc:
                                logger.warning("[watch:local:%s] Falha ao sincronizar: %s", game.name, exc)
                                counters["error"] += 1
                                event_queue.retry(slug)
                        if not dry_run and recorded_local:
                            _save_state(state_file, state)
                        for key in completed_keys:
                            event_queue.complete(key)
                        if not dry_run and recorded_local:
                            watcher.refresh_snapshots({g.slug for g, _, _ in recorded_local})
                            publish_pc_sync_status(
                                backend, recorded_local, config=config, dry_run=dry_run
                            )
                            current_remote_interval = base_interval
                except SyncLockBusyError:
                    logger.debug("[watch:local] Lock ocupado; adiando envio local.")
                    for slug in ready_slugs:
                        event_queue.enqueue(slug)

            _publish_status("paused_gameplay" if deferred_running else "running", control=control)

            if max_iterations is not None and iterations >= max_iterations:
                break

            sleep_budget = max(0.25, min(2.0, next_remote_check - time.monotonic()))
            local_hits = watcher.wait_for_changes(sleep_budget)
            if local_hits:
                hit_ts = time.monotonic()
                counters["last_event_at"] = datetime.now(timezone.utc).isoformat()
                for slug in local_hits:
                    event_queue.enqueue(slug, now_ts=hit_ts)
    except KeyboardInterrupt:
        logger.info("[watch] Encerrado pelo usuário.")
    finally:
        watcher.close()
        _publish_status("stopped")
        event_queue.close()
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ponte bidirecional JKSV (WebDAV) <-> PC para recomps e emuladores de Switch."
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"memcard-switch-sync {AGENT_VERSION}",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Caminho do switch-sync.json (padrão: {DEFAULT_CONFIG_PATH}).",
    )
    parser.add_argument(
        "--game",
        type=str,
        default=None,
        help="Sincroniza apenas o jogo com este nome ou pasta JKSV.",
    )
    parser.add_argument(
        "--emulator",
        type=str,
        default=None,
        help="Alvo de emulador para --wrap (ex.: Eden, Ryujinx, RetroArch), sincronizando todos os jogos dele.",
    )
    parser.add_argument(
        "--profile",
        type=str,
        default=None,
        help="Filtra backups JKSV por perfil específico (ex.: Daniel), sobrescrevendo jksv_profile da config.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--pull",
        action="store_true",
        help="Puxa o backup mais recente do Switch/WebDAV para o PC.",
    )
    mode_group.add_argument(
        "--push",
        action="store_true",
        help="Envia o save atual do PC como novo .zip para /jksv/.",
    )
    mode_group.add_argument(
        "--wrap",
        action="store_true",
        help="Wrapper estilo Steam Cloud: faz --pull (com fallback offline), executa o comando após '--' e faz --push ao encerrar.",
    )
    mode_group.add_argument(
        "--wrap-auto",
        action="store_true",
        help="Wrapper automático para SRM/Steam: identifica o jogo pelo caminho do executável após '--', puxa antes de abrir e envia ao fechar.",
    )
    force_group = parser.add_mutually_exclusive_group()
    force_group.add_argument(
        "--force-pull",
        action="store_true",
        help="Força sobrescrever o PC com o último backup do Switch (faz backup local antes).",
    )
    force_group.add_argument(
        "--force-push",
        action="store_true",
        help="Força enviar o save atual do PC mesmo em caso de divergência.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Mostra o que seria feito sem alterar arquivos locais ou enviar ao servidor.",
    )
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Lista todos os jogos configurados e auto-descobertos (emuladores + recomps por assinatura) sem sincronizar.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Exibe tabela de diagnóstico com jogos mapeados/descobertos, perfil ativo, último sync e status de --wrap.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Saída em JSON (compatível com --status e --launch-options).",
    )
    parser.add_argument(
        "--install-wrappers",
        action="store_true",
        help="Envolve automaticamente os atalhos .desktop dos recomps descobertos com --wrap (estilo Steam Cloud).",
    )
    parser.add_argument(
        "--wrap-emulators",
        action="store_true",
        help="Também envolve atalhos .desktop de emuladores (Eden, Ryujinx, Sudachi, Citron, Yuzu, RetroArch).",
    )
    parser.add_argument(
        "--unwrap",
        action="store_true",
        help="Restaura os atalhos .desktop originais a partir dos arquivos .desktop.memcard.bak.",
    )
    parser.add_argument(
        "--purge-local",
        action="store_true",
        help="Apaga saves locais mapeados do jogo e limpa o estado de sync (requer --game).",
    )
    parser.add_argument(
        "--clear-sync-state",
        action="store_true",
        help="Limpa apenas o estado local de sync do jogo sem apagar arquivos (requer --game).",
    )
    parser.add_argument(
        "--launch-options",
        action="store_true",
        help="Imprime opções de inicialização prontas para Steam / Steam Deck (%%command%%), Lutris e Heroic.",
    )
    parser.add_argument(
        "--self-update",
        action="store_true",
        help="Atualiza este agente diretamente pelo endpoint /connect/agent/switch-pc-sync.py do painel (validando SHA-256).",
    )
    parser.add_argument(
        "--update-url",
        type=str,
        default=None,
        help="URL do painel ou endpoint /connect/agent/switch-pc-sync.py usada com --self-update.",
    )
    parser.add_argument(
        "--force-update",
        action="store_true",
        help="Força reescrever o agente mesmo se o SHA-256 já for igual.",
    )
    parser.add_argument(
        "--no-auto-update",
        action="store_true",
        help="Desativa a verificação automática de nova versão do agente publicada no WebDAV.",
    )
    parser.add_argument(
        "--no-remote-config",
        action="store_true",
        help="Não busca atualização automática de .memcard-switch-sync.json no servidor WebDAV.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Modo daemon leve: monitora mudanças no painel (adaptativo/ETag) e pastas locais via inotify.",
    )
    parser.add_argument(
        "--watch-interval",
        type=float,
        default=DEFAULT_WATCH_INTERVAL,
        help=f"Intervalo base em segundos do modo --watch (padrão: {DEFAULT_WATCH_INTERVAL:.1f}).",
    )
    parser.add_argument(
        "--watch-max-interval",
        type=float,
        default=MAX_WATCH_INTERVAL,
        help=f"Intervalo máximo do backoff adaptativo do --watch (padrão: {MAX_WATCH_INTERVAL:.1f}).",
    )
    parser.add_argument(
        "--no-inotify",
        action="store_true",
        help="Desativa monitoramento local via inotify no modo --watch (usa fallback por mtime).",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Suprime notificações desktop de pull/push nesta execução.",
    )
    parser.add_argument(
        "--ignore-running",
        action="store_true",
        help="Ignora a verificação de processo em execução.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Logs detalhados.",
    )
    parser.add_argument(
        "wrap_cmd",
        nargs=argparse.REMAINDER,
        help="Comando do jogo a executar com --wrap (separe com '--').",
    )
    sets = parser.add_mutually_exclusive_group()
    sets.add_argument("--bind-set", type=int, metavar="GAME_ID", help="Vincular pastas ao jogo do painel")
    sets.add_argument("--review-set", action="store_true", help="Comparar versões e obter o identificador da revisão")
    parser.add_argument("--import-from", help="Pasta externa de saves já extraídos para comparar")
    sets.add_argument("--choose-set", choices=("local", "remote", "undo", "import"), help="Escolher ou desfazer a versão revisada")
    parser.add_argument("--bind-root", action="append", help="Repetir para cada pasta na ordem revisada")
    parser.add_argument("--review-id", help="Identificador exibido por --review-set")
    parser.add_argument("--set-player",default="default")
    parser.add_argument("--set-profile",default="default")
    parser.add_argument("--set-format",default="raw-v1",choices=("raw-v1","jksv-v1","retroarch-sram-v1"))
    return parser


def _load_cached_games_offline(config: SyncConfig, state: dict) -> list[tuple[GameMapping, str]]:
    """Reconstrói jogos configurados + recomps já em cache sem exigir conexão com o servidor."""
    tagged: list[tuple[GameMapping, str]] = [(g, "manual") for g in config.games]
    known = {g.jksv_folder.lower() for g in config.games}

    # Emuladores a partir do title_ids cacheado localmente
    tid_cache = state.get("title_ids") if isinstance(state.get("title_ids"), dict) else {}
    enabled_roots = [e for e in config.emulator_save_roots if e.enabled]
    for folder, tid in sorted(tid_cache.items()):
        if folder.lower() in known or not tid:
            continue
        for emu in enabled_roots:
            matched_dir = _find_emulator_dir_for_title_id(emu, str(tid))
            if matched_dir is not None:
                tagged.append(
                    (
                        GameMapping(
                            name=folder,
                            jksv_folder=folder,
                            local_dir=matched_dir,
                            process_names=emu.process_names,
                        ),
                        f"emulador:{emu.name}",
                    )
                )
                known.add(folder.lower())
                break

    # Recomps a partir do discovered_recomps cacheado localmente
    recomp_cache = (
        state.get("discovered_recomps")
        if isinstance(state.get("discovered_recomps"), dict)
        else {}
    )
    for folder, info in sorted(recomp_cache.items()):
        if folder.lower() in known or not isinstance(info, dict):
            continue
        local_raw = str(info.get("local_dir") or "").strip()
        if not local_raw:
            continue
        cdir = Path(local_raw)
        if cdir.is_dir() and not _is_backup_or_dump_dir(cdir):
            tagged.append(
                (
                    GameMapping(
                        name=folder,
                        jksv_folder=folder,
                        local_dir=cdir,
                        process_names=tuple(str(p) for p in (info.get("process_names") or [])),
                    ),
                    "recomp",
                )
            )
            known.add(folder.lower())
    return tagged


def _run_wrap_mode(
    *,
    target_games: list[GameMapping],
    wrap_cmd: list[str],
    config: SyncConfig,
    backend: RcloneBackend,
    state_file: Path,
    args: argparse.Namespace,
    label: str,
) -> int:
    """Executa modo --wrap estilo Steam Cloud com notificações e resiliência offline."""
    with contextlib.ExitStack() as sessions:
        try:
            for directory in sorted({_session_dir(config, game) for game in target_games}):
                sessions.enter_context(acquire_local_lock(directory, blocking=False))
        except SyncLockBusyError:
            logger.warning("[%s] Já existe uma sessão nessa pasta.", label)
            return 1
        return _run_switch_session(target_games=target_games, wrap_cmd=wrap_cmd, config=config,
                                   backend=backend, state_file=state_file, args=args, label=label)


def _run_switch_session(
    *,
    target_games: list[GameMapping],
    wrap_cmd: list[str],
    config: SyncConfig,
    backend: RcloneBackend,
    state_file: Path,
    args: argparse.Namespace,
    label: str,
) -> int:
    bindings = {g.slug: _set_binding(config, g) for g in target_games}
    if any((_set_dir(config, g)/"restore.json").exists() for g in target_games):
        logger.error("Restauração interrompida. Confira o backup antes de jogar.")
        return 1
    notify_ok = (not args.no_notify) and config.notify_on_sync
    offline_pull = False
    pulled_games: list[GameSyncResult] = []

    try:
        with acquire_local_lock(config.state_dir, blocking=True, timeout=30.0):
            state = _load_state(state_file)
            for target_game in target_games:
                try:
                    pull_res = sync_game(
                        target_game,
                        config=config,
                        backend=backend,
                        state=state,
                        mode="pull",
                        force_pull=args.force_pull,
                        dry_run=args.dry_run,
                        ignore_running=args.ignore_running,
                        profile_override=args.profile,
                        session_held=True,
                    )
                except Exception as exc:
                    if bindings[target_game.slug]:
                        logger.error("Falha ao verificar o conjunto. Abertura interrompida.")
                        return 1
                    logger.warning(
                        "[%s] Servidor indisponível no pull (%s) — abrindo em modo offline com save local.",
                        target_game.name,
                        exc,
                    )
                    offline_pull = True
                    continue

                logger.info("[%s] pull -> %s: %s", pull_res.game, pull_res.action, pull_res.detail)
                if pull_res.action == "conflict":
                    if not args.dry_run:
                        _save_state(state_file, state)
                    return 1
                if bindings[target_game.slug] and pull_res.action in {"error","skipped_running"}:
                    if not args.dry_run:
                        _queue_switch_session(config, target_game,args.profile)
                    return 1
                if pull_res.action == "error":
                    logger.warning(
                        "[%s] Erro no pull (%s) — abrindo em modo offline com save local.",
                        target_game.name,
                        pull_res.detail,
                    )
                    offline_pull = True
                    continue
                if pull_res.action == "pulled":
                    pulled_games.append(pull_res)
            if not args.dry_run:
                _save_state(state_file, state)
    except SyncLockBusyError as exc:
        if any(bindings.values()):
            logger.warning("Sessão ocupada. Tente abrir o jogo novamente.")
            return 1
        logger.warning("[%s] Lock local ocupado no pull (%s) — abrindo com save local.", label, exc)
        offline_pull = True

    if not args.dry_run:
        if offline_pull:
            notify_desktop(
                f"MemCard — {label}",
                "Modo offline — save local usado.",
                urgency="low",
                enabled=not args.no_notify,
            )
        elif pulled_games and notify_ok:
            if len(pulled_games) == 1:
                body = f"Save baixado da nuvem ({pulled_games[0].remote_zip})."
            else:
                body = f"{len(pulled_games)} save(s) baixado(s) da nuvem."
            notify_desktop(f"MemCard — {label}", body, urgency="low", enabled=True)

    # Lock liberado antes de abrir o jogo para não bloquear outros timers/jogos enquanto joga
    logger.info("[%s] Executando: %s", label, " ".join(wrap_cmd))
    game_proc = subprocess.run(wrap_cmd, check=False)

    # Fase de push ao fechar o jogo (também resiliente offline)
    offline_push = False
    pushed_games: list[GameSyncResult] = []
    recorded_results: list[tuple[GameMapping, GameSyncResult, str]] = []
    try:
        with acquire_local_lock(config.state_dir, blocking=True, timeout=30.0):
            state = _load_state(state_file)
            for target_game in target_games:
                if bindings[target_game.slug] != _set_binding(config, target_game):
                    logger.error("Vínculo alterado durante a sessão. Progresso local preservado.")
                    continue
                eff_prof = (
                    args.profile.strip()
                    if args.profile is not None
                    else (
                        target_game.jksv_profile
                        or config.profile_for_folder(target_game.jksv_folder)
                        or ""
                    ).strip()
                )
                try:
                    push_res = sync_game(
                        target_game,
                        config=config,
                        backend=backend,
                        state=state,
                        mode="push",
                        force_push=args.force_push,
                        dry_run=args.dry_run,
                        ignore_running=args.ignore_running,
                        profile_override=args.profile,
                        session_held=True,
                    )
                except Exception as exc:
                    logger.warning(
                        "[%s] Servidor indisponível no push (%s) — save preservado localmente.",
                        target_game.name,
                        exc,
                    )
                    offline_push = True
                    if not args.dry_run:
                        _queue_switch_session(config, target_game, args.profile)
                    continue

                logger.info("[%s] push -> %s: %s", push_res.game, push_res.action, push_res.detail)
                recorded_results.append((target_game, push_res, eff_prof))
                if push_res.action == "pushed":
                    pushed_games.append(push_res)
                elif push_res.action in {"error", "skipped_running"}:
                    offline_push = True
                    if not args.dry_run:
                        _queue_switch_session(config, target_game, args.profile)
            if not args.dry_run:
                _save_state(state_file, state)
                if recorded_results:
                    publish_pc_sync_status(
                        backend, recorded_results, config=config, dry_run=False
                    )
    except SyncLockBusyError as exc:
        logger.warning("[%s] Lock ocupado no push (%s).", label, exc)
        if not args.dry_run:
            for target_game in target_games:
                _queue_switch_session(config, target_game, args.profile)
        offline_push = True

    if not args.dry_run:
        if offline_push:
            notify_desktop(
                f"MemCard — {label}",
                "Modo offline — save salvo localmente. O monitor pode tentar novamente.",
                urgency="low",
                enabled=not args.no_notify,
            )
        elif pushed_games and notify_ok:
            if len(pushed_games) == 1:
                body = f"Save enviado para a nuvem ({pushed_games[0].remote_zip})."
            else:
                body = f"{len(pushed_games)} save(s) enviado(s) para a nuvem."
            notify_desktop(f"MemCard — {label}", body, urgency="low", enabled=True)

    return game_proc.returncode


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="[%(levelname)s] %(message)s",
    )

    if args.self_update:
        update_url = (args.update_url or "").strip()
        cfg_tmp: SyncConfig | None = None
        if args.config.is_file():
            try:
                cfg_tmp = SyncConfig.from_file(args.config)
                if not update_url:
                    update_url = cfg_tmp.agent_url
            except Exception:
                cfg_tmp = None
        try:
            if update_url:
                _updated, msg = self_update_agent(
                    update_url,
                    dry_run=args.dry_run,
                    force=args.force_update,
                )
            elif cfg_tmp is not None:
                _updated, msg = check_and_apply_remote_agent_update(
                    RcloneBackend(cfg_tmp.remote),
                    dry_run=args.dry_run,
                    force=args.force_update,
                )
            else:
                raise ValueError(
                    "Informe --update-url http://<IP>:8000/connect/agent/switch-pc-sync.py "
                    "ou configure switch-sync.json para atualizar via WebDAV."
                )
            logger.info("%s", msg)
            if _updated and not args.dry_run:
                _post_self_update_refresh(args.config)
            return 0
        except Exception as exc:
            logger.error("Falha ao atualizar agente: %s", exc)
            return 1

    if args.unwrap:
        desk_reports = unwrap_desktop_entries(
            game_filter=args.game,
            dry_run=args.dry_run,
        )
        steam_reports, steam_warnings = unwrap_steam_wrappers(dry_run=args.dry_run)
        for warn in steam_warnings:
            logger.warning("%s", warn)
        total = len(desk_reports) + len(steam_reports)
        if not total and not steam_warnings:
            logger.info("Nenhum atalho envolvido pelo MemCard foi encontrado.")
        else:
            logger.info(
                "Wrappers removidos: %d (.desktop) + %d (Steam).",
                len(desk_reports),
                len(steam_reports),
            )
        return 0

    if not args.config.is_file():
        logger.error("Arquivo de configuração não encontrado: %s", args.config)
        return 2

    try:
        config = SyncConfig.from_file(args.config)
    except Exception as exc:
        logger.error("Configuração inválida em %s: %s", args.config, exc)
        return 2

    if args.bind_set is not None or args.review_set or args.choose_set or args.import_from is not None:
        try:
            adapter = _set_agent()
        except ImportError:
            print("Reinstale o agente pelo MemCard Desktop para usar conjuntos.", file=sys.stderr)
            return 2
        return adapter.set_cli(
            args, config,
            lambda g: acquire_local_lock(_session_dir(config, g), blocking=False),
            lambda g: bool(find_running_processes(g.process_names)),
        )
    if args.watch:
        return run_watch_loop(
            args.config,
            interval_seconds=args.watch_interval,
            max_interval_seconds=args.watch_max_interval,
            no_remote_config=args.no_remote_config,
            dry_run=args.dry_run,
            ignore_running=args.ignore_running,
            enable_inotify=not args.no_inotify,
            notify_enabled=not args.no_notify,
        )

    backend = RcloneBackend(config.remote)
    state_file = config.state_dir / "state.json"

    # Auto-update silencioso via WebDAV (/jksv/.memcard-agent/) em execuções normais (timer/manual)
    if (
        config.auto_update
        and not args.no_auto_update
        and not args.wrap
        and not args.wrap_auto
        and not args.dry_run
        and not args.status
        and not args.launch_options
        and os.environ.get("MEMCARD_AUTO_UPDATED") != "1"
    ):
        try:
            updated, upd_msg = check_and_apply_remote_agent_update(backend, dry_run=False)
            if updated:
                logger.info("%s Reexecutando com a nova versão...", upd_msg)
                _reexec_current_process()
        except Exception as exc:
            logger.debug("Auto-update via WebDAV ignorado nesta execução: %s", exc)

    if args.wrap or args.wrap_auto:
        wrap_cmd = list(args.wrap_cmd)
        if wrap_cmd and wrap_cmd[0] == "--":
            wrap_cmd = wrap_cmd[1:]
        if not wrap_cmd:
            logger.error("--wrap / --wrap-auto exige um comando após '--'.")
            return 2

        # Em --wrap / --wrap-auto, falhas de rede no refresh/descoberta NÃO podem impedir o jogo de abrir!
        if not args.no_remote_config:
            try:
                config = refresh_config_from_remote(
                    config, args.config, backend, dry_run=args.dry_run
                )
            except Exception as exc:
                logger.warning("[wrap] Refresh remoto ignorado (offline): %s", exc)

        state = _load_state(state_file)
        offline_tagged = _load_cached_games_offline(config, state)
        try:
            discovered_recomps = discover_recomp_games(
                config,
                backend,
                state,
                already_mapped_folders=None,
                dry_run=args.dry_run,
            )
            games = list(config.games) + discovered_recomps
        except Exception as exc:
            logger.warning("[wrap] Descoberta remota ignorada (offline): %s", exc)
            games = [g for g, _ in offline_tagged]

        if not games and offline_tagged:
            games = [g for g, _ in offline_tagged]

        if args.wrap_auto:
            games = _resolve_wrap_target_from_command(wrap_cmd, games)
            if not games:
                logger.warning(
                    "[wrap-auto] Nenhum jogo JKSV corresponde a '%s' — abrindo diretamente.",
                    " ".join(wrap_cmd),
                )
                return subprocess.run(wrap_cmd, check=False).returncode
            label = games[0].name
        elif args.game:
            wanted = args.game.strip().lower()
            games = [
                g
                for g in games
                if g.name.lower() == wanted or g.jksv_folder.lower() == wanted
            ]
            if not games:
                # Mesmo sem achar no cache, se estivermos offline não travamos o jogo se wrap_cmd existir
                logger.warning(
                    "Jogo '%s' não encontrado em %s — abrindo comando diretamente.",
                    args.game,
                    args.config,
                )
                return subprocess.run(wrap_cmd, check=False).returncode
            label = games[0].name
        elif args.emulator:
            label = args.emulator.strip()
            if not games:
                logger.info("[%s] Nenhum jogo de emulador mapeado ainda; abrindo diretamente.", label)
                return subprocess.run(wrap_cmd, check=False).returncode
        else:
            if len(games) == 1:
                label = games[0].name
            elif games:
                label = "MemCard"
            else:
                logger.error("--wrap exige --game '<Nome>' ou --emulator '<Emulador>'.")
                return 2

        return _run_wrap_mode(
            target_games=games,
            wrap_cmd=wrap_cmd,
            config=config,
            backend=backend,
            state_file=state_file,
            args=args,
            label=label,
        )

    if args.status or args.launch_options:
        state = _load_state(state_file)
        tagged_games: list[tuple[GameMapping, str]] = []
        if not args.no_remote_config:
            try:
                config = refresh_config_from_remote(
                    config, args.config, backend, dry_run=True
                )
            except Exception:
                pass
        try:
            discovered_recomps = discover_recomp_games(
                config,
                backend,
                state,
                already_mapped_folders=None,
                dry_run=True,
            )
            tagged_games = (
                [(g, "manual") for g in config.games]
                + [(g, "recomp") for g in discovered_recomps]
            )
        except Exception:
            tagged_games = _load_cached_games_offline(config, state)
        if not tagged_games:
            tagged_games = _load_cached_games_offline(config, state)

        if args.game:
            wanted = args.game.strip().lower()
            tagged_games = [
                (g, src)
                for g, src in tagged_games
                if g.name.lower() == wanted or g.jksv_folder.lower() == wanted
            ]

        if args.launch_options:
            targets = [g.name for g, _ in tagged_games] or (
                [args.game] if args.game else ["Super Mario Odyssey"]
            )
            options_out = {name: format_launch_options(name) for name in targets}
            if args.json:
                print(json.dumps(options_out, indent=2, ensure_ascii=False))
            else:
                for name, opts in options_out.items():
                    print(f"=== {name} ===")
                    print(f"Steam / Big Picture : {opts['steam']}")
                    print(f"Steam Deck AppImage : {opts['steam_deck_appimage']}")
                    print(f"Lutris (Prefix)     : {opts['lutris_command_prefix']}")
                    print(
                        f"Heroic (Wrapper)    : {opts['heroic_wrapper_bin']}  |  Args: {opts['heroic_wrapper_args']}"
                    )
                    print()
            return 0

        rows = collect_status_rows(tagged_games, config=config, state=state)
        if args.json:
            print(
                json.dumps(
                    {
                        "agent_version": AGENT_VERSION,
                        "device_id": get_client_device_id(config),
                        "os": detect_os_tag(),
                        "remote": config.remote,
                        "games": rows,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
        else:
            print(
                f"MemCard Switch Sync v{AGENT_VERSION} | device={get_client_device_id(config)} | os={detect_os_tag()} | remote={config.remote}"
            )
            print(render_status_table(rows))
        return 0

    try:
        lock_ctx = acquire_local_lock(
            config.state_dir,
            blocking=not args.scan,
            timeout=30.0,
        )
    except Exception:
        lock_ctx = contextlib.nullcontext()

    try:
        with lock_ctx:
            if not args.no_remote_config:
                config = refresh_config_from_remote(
                    config, args.config, backend, dry_run=args.dry_run
                )

            state = _load_state(state_file)

            target_game_filter: set[str] | None = (
                {args.game.strip()} if (args.game and not args.scan) else None
            )
            recomp_only_folders: set[str] | None = None
            force_recomp_rescan = bool(args.scan)
            if target_game_filter:
                wanted_low = args.game.strip().lower()
                wanted_slug = slugify_name(args.game)
                in_manual = any(
                    g.name.strip().lower() == wanted_low
                    or g.jksv_folder.strip().lower() == wanted_low
                    or slugify_name(g.jksv_folder) == wanted_slug
                    or slugify_name(g.name) == wanted_slug
                    for g in config.games
                )
                if not in_manual:
                    recomp_only_folders = target_game_filter
                    force_recomp_rescan = True

            discovered_recomps = (
                discover_recomp_games(
                    config,
                    backend,
                    state,
                    already_mapped_folders=None,
                    only_folders=recomp_only_folders,
                    dry_run=args.dry_run,
                    force_rescan=force_recomp_rescan,
                )
                if (config.auto_discover_recomps or force_recomp_rescan)
                else []
            )
            games = list(config.games) + discovered_recomps

            if args.scan:
                if config.auto_discover_recomps:
                    all_roots, extra_drives = resolve_recomp_scan_roots(config)
                    logger.info(
                        "Raízes de descoberta (%d): %s",
                        len(all_roots),
                        ", ".join(str(p) for p in all_roots),
                    )
                    if extra_drives:
                        logger.info(
                            "Discos extras detectados automaticamente (%d): %s",
                            len(extra_drives),
                            ", ".join(str(p) for p in extra_drives),
                        )
                logger.info("Total de jogos prontos para sync: %d", len(games))
                for g in games:
                    desk = find_matching_desktop_entry(g.name, g.local_dir)
                    desk_note = f" | .desktop: {desk[0].name}" if desk else ""
                    proc_note = (
                        f" | processos: {', '.join(g.process_names)}"
                        if g.process_names
                        else ""
                    )
                    logger.info("  - %s -> %s%s%s", g.name, g.local_dir, proc_note, desk_note)
                if not args.dry_run:
                    _save_state(state_file, state)
                return 0

            if args.install_wrappers or args.wrap_emulators or config.auto_wrap_desktop:
                wrap_targets = list(config.games) + discovered_recomps
                desk_reports: list[str] = []
                steam_reports: list[str] = []
                steam_warnings: list[str] = []
                if args.install_wrappers or config.auto_wrap_desktop:
                    desk_reports = install_desktop_wrappers(wrap_targets, dry_run=args.dry_run)
                    steam_reports, steam_warnings = install_steam_wrappers(
                        wrap_targets, dry_run=args.dry_run
                    )
                for warn in steam_warnings:
                    logger.warning("%s", warn)
                if args.install_wrappers or args.wrap_emulators:
                    logger.info(
                        "Wrappers configurados: %d (.desktop), %d (Steam).",
                        len(desk_reports),
                        len(steam_reports),
                    )
                    if not args.dry_run:
                        _save_state(state_file, state)
                    return 0

            if args.purge_local or args.clear_sync_state:
                if not args.game:
                    parser.error("--purge-local/--clear-sync-state requer --game.")
                wanted = args.game.strip().lower()
                wanted_slug = slugify_name(args.game)
                matched = [
                    g
                    for g in games
                    if g.name.strip().lower() == wanted
                    or g.jksv_folder.strip().lower() == wanted
                    or slugify_name(g.jksv_folder) == wanted_slug
                    or slugify_name(g.name) == wanted_slug
                ]
                removed_total = 0
                if matched:
                    for g in matched:
                        removed_total += purge_local_switch_game_saves(
                            g,
                            config=config,
                            state=state,
                            purge_files=bool(args.purge_local),
                            dry_run=args.dry_run,
                        )
                else:
                    games_state = state.setdefault("games", {})
                    games_state[wanted_slug] = {
                        "last_deleted_at": datetime.now(timezone.utc).isoformat(),
                    }
                if not args.dry_run:
                    _save_state(state_file, state)
                logger.info(
                    "[%s] purged=%d arquivo(s), state_cleared=True",
                    args.game,
                    removed_total,
                )
                return 0

            if args.game:
                wanted = args.game.strip().lower()
                wanted_slug = slugify_name(args.game)
                matched = [
                    g
                    for g in games
                    if g.name.strip().lower() == wanted
                    or g.jksv_folder.strip().lower() == wanted
                ]
                if not matched:
                    matched = [
                        g
                        for g in games
                        if slugify_name(g.jksv_folder) == wanted_slug
                        or slugify_name(g.name) == wanted_slug
                    ]
                games = matched
                if not games:
                    logger.error(
                        "NO_LOCAL_MAPPING: Jogo '%s' não possui pasta local de recomp encontrada (crie o primeiro save no recomp ou adicione manualmente em %s).",
                        args.game,
                        args.config,
                    )
                    return 2

            mode = "pull" if args.pull else ("push" if args.push else "sync")
            exit_code = 0
            recorded_results: list[tuple[GameMapping, GameSyncResult, str]] = []
            for game in games:
                eff_prof = (
                    args.profile.strip()
                    if args.profile is not None
                    else (
                        game.jksv_profile
                        or config.profile_for_folder(game.jksv_folder)
                        or ""
                    ).strip()
                )
                try:
                    res = sync_game(
                        game,
                        config=config,
                        backend=backend,
                        state=state,
                        mode=mode,
                        force_pull=args.force_pull,
                        force_push=args.force_push,
                        dry_run=args.dry_run,
                        ignore_running=args.ignore_running,
                        profile_override=args.profile,
                    )
                    logger.info("[%s] %s: %s", res.game, res.action, res.detail)
                    recorded_results.append((game, res, eff_prof))
                    if res.action in {"conflict", "error", "skipped_running"}:
                        exit_code = 1
                except Exception as exc:
                    logger.error("[%s] Falha inesperada: %s", game.name, exc)
                    recorded_results.append(
                        (
                            game,
                            GameSyncResult(game=game.name, action="error", detail=str(exc)),
                            eff_prof,
                        )
                    )
                    exit_code = 1

            if not args.dry_run:
                _save_state(state_file, state)
                if recorded_results:
                    publish_pc_sync_status(
                        backend, recorded_results, config=config, dry_run=False
                    )
            return exit_code
    except SyncLockBusyError as exc:
        logger.warning("%s", exc)
        return 0


if __name__ == "__main__":
    sys.exit(main())
