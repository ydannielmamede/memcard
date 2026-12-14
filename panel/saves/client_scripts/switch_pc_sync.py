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

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

logger = logging.getLogger("memcard.switch_sync")

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "memcard" / "switch-sync.json"
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "memcard" / "switch-sync"
DEFAULT_REMOTE = "memcard-jksv:"
DEFAULT_PC_PREFIX = "PC - "
KNOWN_DEVICE_PREFIXES = ("pc - ", "android - ")
REMOTE_CONFIG_FILENAME = ".memcard-switch-sync.json"
REMOTE_STATUS_FILENAME = ".memcard-pc-status.json"
DEFAULT_RECOMP_SCAN_ROOTS = (
    "~/.local/share",
    "~/.config",
    "~/Games",
    "~/.var/app",
)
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


def notify_desktop(title: str, body: str, *, urgency: str = "normal") -> None:
    """Envia notificação desktop via notify-send se disponível (melhor esforço)."""
    binary = shutil.which("notify-send")
    if not binary:
        return
    try:
        subprocess.run(
            [binary, "-u", urgency, "-a", "MemCard", title, body],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception:
        pass


def find_running_processes(process_names: tuple[str, ...]) -> list[str]:
    """Verifica em /proc (Linux) se algum processo listado está em execução."""
    if not process_names:
        return []
    targets = [p.strip().lower() for p in process_names if p.strip()]
    if not targets:
        return []

    proc_root = Path("/proc")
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
        # Ignore our own wrapper invocation mentioning the target binary in argv
        if exe_name.startswith("python") and any(
            ("switch-pc-sync.py" in a or "memcard-switch-sync" in a)
            for a in cmdline_parts
        ):
            continue

        for target in targets:
            if target == comm or target == exe_name or (comm and target in comm) or (exe_name and target in exe_name):
                found.add(target)

    return sorted(found)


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
    auto_discover_recomps: bool = True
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
    pc_zip_mode: str = "fixed"
    cleanup_old_pc_zips: bool = True
    preserve_local_paths: bool = False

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

        auto_discover_recomps = bool(raw.get("auto_discover_recomps", True))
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
        pc_zip_mode = str(raw.get("pc_zip_mode") or "fixed").strip().lower()
        if pc_zip_mode not in {"fixed", "timestamped"}:
            pc_zip_mode = "fixed"
        cleanup_old_pc_zips = bool(raw.get("cleanup_old_pc_zips", True))
        preserve_local_paths = bool(raw.get("preserve_local_paths", False))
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
            pc_zip_mode=pc_zip_mode,
            cleanup_old_pc_zips=cleanup_old_pc_zips,
            preserve_local_paths=preserve_local_paths,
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


class RcloneBackend:
    """Wrapper mínimo em cima do CLI `rclone` para listar, baixar e enviar `.zip` no WebDAV."""

    def __init__(self, remote: str, rclone_bin: str = "rclone"):
        self.remote = remote
        self.rclone_bin = rclone_bin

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
            if item.get("IsDir") and str(item.get("Name") or "").strip("/")
        )

    def list_zips(self, jksv_folder: str) -> list[RemoteZipEntry]:
        target = self._remote_folder(jksv_folder)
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
            [self.rclone_bin, "copyto", str(src), dest],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Erro ao enviar '{dest}' via rclone: {(proc.stderr or '').strip()}"
            )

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
            [self.rclone_bin, "copyto", str(src), dest],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Erro ao enviar '{dest}' via rclone: {(proc.stderr or '').strip()}"
            )

    def stat_root_file(self, filename: str) -> str | None:
        """Retorna um token de versão (ModTime|Size) de um arquivo na raiz de `/jksv/`, ou None."""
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
            payload[switch_rel] = full.read_bytes()
    return payload


def read_jksv_zip(
    zip_path: Path, ignore_patterns: tuple[str, ...]
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """Lê um `.zip` do JKSV e separa (arquivos_de_save, arquivos_de_metadados)."""
    saves: dict[str, bytes] = {}
    meta: dict[str, bytes] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            safe_rel = _safe_zip_member(info.filename)
            if safe_rel is None:
                logger.warning("Entrada insegura ignorada no zip: %s", info.filename)
                continue
            data = zf.read(info)
            if _is_meta_file(safe_rel):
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
    shutil.copytree(game.local_dir, backup_dest)

    # Mantém apenas os últimos MAX_LOCAL_BACKUPS
    existing = sorted(p for p in backup_root.iterdir() if p.is_dir())
    for old in existing[:-MAX_LOCAL_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)
    return backup_dest


def _apply_payload_to_local(game: GameMapping, payload: dict[str, bytes]) -> None:
    game.local_dir.mkdir(parents=True, exist_ok=True)

    # Remove apenas arquivos gerenciados (não-ignorados, não-meta) que deixaram de existir no zip
    target_pc_paths = {game.switch_to_pc_rel(rel) for rel in payload}
    for root, dirnames, filenames in os.walk(game.local_dir):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            full = Path(root) / fname
            if full.is_symlink() or not full.is_file():
                continue
            rel = full.relative_to(game.local_dir).as_posix()
            if _is_meta_file(rel) or _matches_any(rel, game.ignore_patterns):
                continue
            if rel not in target_pc_paths:
                full.unlink(missing_ok=True)

    for switch_rel, data in payload.items():
        pc_rel = game.switch_to_pc_rel(switch_rel)
        dest = (game.local_dir / pc_rel).resolve()
        dest.relative_to(game.local_dir.resolve())
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".pull-", dir=dest.parent)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp_path, dest)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise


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
) -> GameSyncResult:
    if not game.enabled:
        return GameSyncResult(game=game.name, action="skipped_disabled", detail="Jogo desativado.")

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

    games_state = state.setdefault("games", {})
    gstate = dict(games_state.get(game.slug) or {})
    last_synced_hash = str(gstate.get("last_synced_hash") or "")
    last_remote_zip = str(gstate.get("last_remote_zip") or "")
    last_remote_mtime = str(gstate.get("last_remote_mtime") or "")
    last_profile = str(gstate.get("last_profile") or "")
    profile_switched = bool(effective_profile) and (
        last_profile.lower() != effective_profile.lower()
    )

    local_payload = collect_local_payload(game)
    local_hash = _hash_payload_map(local_payload)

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
        if same_as_last_remote and mode != "pull" and not force_pull:
            remote_hash = last_synced_hash
        else:
            with tempfile.TemporaryDirectory(prefix="memcard-jksv-") as tmpdir:
                zip_tmp = Path(tmpdir) / latest_remote.name
                backend.download_file(remote_folder, latest_remote.name, zip_tmp)
                remote_payload, remote_meta = read_jksv_zip(zip_tmp, game.ignore_patterns)
                remote_hash = _hash_payload_map(remote_payload)
                if not dry_run and remote_meta:
                    _cache_meta_files(config.state_dir, game.slug, remote_meta)

    local_changed = bool(local_hash) and local_hash != last_synced_hash
    remote_changed = bool(remote_hash) and remote_hash != last_synced_hash

    def _record_state(synced_hash: str, remote_name: str, remote_mtime: str) -> None:
        games_state[game.slug] = {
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
                remote_payload, remote_meta = read_jksv_zip(zip_tmp, game.ignore_patterns)
                if not dry_run and remote_meta:
                    _cache_meta_files(config.state_dir, game.slug, remote_meta)
        if dry_run:
            return GameSyncResult(
                game=game.name,
                action="pulled",
                detail=f"[dry-run] Puxaria '{latest_remote.name}' para {game.local_dir}.",
                remote_zip=latest_remote.name,
            )
        backup_dir = _backup_local_dir(config.state_dir, game)
        _apply_payload_to_local(game, remote_payload or {})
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

        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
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
        if local_changed and remote_changed:
            msg = (
                f"Conflito detectado em '{game.name}': tanto Switch ('{latest_remote.name}') "
                "quanto PC mudaram desde o último sync. Use --force-pull ou --force-push."
            )
            notify_desktop(f"MemCard — Conflito em {game.name}", msg, urgency="critical")
            return GameSyncResult(game=game.name, action="conflict", detail=msg)
        return _do_pull()

    if mode == "push":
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
    if not last_synced_hash and config.initial_conflict_policy != "ask":
        policy = config.initial_conflict_policy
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
        f"e PC (hash {local_hash[:10]}) divergem. Nada foi sobrescrito — rode com --force-pull ou --force-push."
    )
    notify_desktop(f"MemCard — Conflito em {game.name}", msg, urgency="critical")
    return GameSyncResult(game=game.name, action="conflict", detail=msg, remote_zip=remote_label)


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
    dry_run: bool = False,
) -> list[GameMapping]:
    """Casa automaticamente TODAS as pastas em `/jksv/` com `emulator_save_roots` via Title ID do `.nx_save_meta.bin`."""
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
        return []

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
                latest = zips[-1]
                try:
                    with tempfile.TemporaryDirectory(prefix="memcard-tid-") as tmpdir:
                        zpath = Path(tmpdir) / latest.name
                        backend.download_file(folder, latest.name, zpath)
                        _, meta = read_jksv_zip(zpath, tuple(DEFAULT_IGNORE_PATTERNS))
                        if not dry_run and meta:
                            _cache_meta_files(config.state_dir, slug, meta)
                        nx_meta = meta.get(".nx_save_meta.bin")
                        if nx_meta:
                            title_id = extract_title_id_from_nx_meta(nx_meta) or ""
                except Exception as exc:
                    logger.debug("Não foi possível ler Title ID de '%s': %s", folder, exc)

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


def _name_affinity_score(game_name: str, candidate_path: Path) -> float:
    """Mede afinidade léxica [0.0, 1.0] entre o nome do jogo no JKSV e o caminho da pasta no PC."""
    game_tokens = _tokenize_identifier(game_name)
    if not game_tokens:
        return 0.0
    # Usa apenas os últimos 4 componentes do caminho para evitar ruído do nome do usuário/home
    rel_parts = [p.lower() for p in candidate_path.parts[-4:]]
    path_joined = " ".join(rel_parts)
    path_compact = re.sub(r"[^a-z0-9]+", "", path_joined)
    path_tokens = _tokenize_identifier(path_joined)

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


def resolve_recomp_scan_roots(
    config: SyncConfig,
    *,
    mounted_roots: tuple[Path, ...] | None = None,
    excluded_dirs: set[Path] | None = None,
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
        for mroot in raw_mounted:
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


def _is_skipped_scan_dir(
    dirname: str, extra_skip_names: set[str] | None = None
) -> bool:
    low = dirname.lower()
    if low.startswith("."):
        return True
    if low in RECOMP_SCAN_SKIP_DIRS:
        return True
    if extra_skip_names and low in extra_skip_names:
        return True
    if "backup" in low or low.endswith(".bak"):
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
    max_depth: int = 5,
    max_files_per_dir: int = 120,
    max_files_per_subdir: int = 40,
    max_nested_total: int = 400,
) -> list[tuple[Path, set[str]]]:
    """Varre raízes padrão do PC em 1 passada rápida e indexa pastas candidatas com seus arquivos relativos."""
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

    for root_dir in scan_roots:
        if not root_dir.is_dir():
            continue
        try:
            root_resolved = root_dir.resolve()
        except OSError:
            continue
        root_depth = len(root_resolved.parts)

        for current_str, dirnames, filenames in os.walk(root_resolved):
            current = Path(current_str)
            depth = len(current.parts) - root_depth

            if current != root_resolved and _is_excluded(current):
                dirnames[:] = []
                continue

            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if not _is_skipped_scan_dir(d, extra_skip_names)
                )

            if current == root_resolved or current in seen_dirs:
                continue

            visible_files = [
                f for f in filenames if not f.startswith(".") and not f.endswith((".tmp", ".part", ".bak"))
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

    matched = sorted(remote_files & cand_files)
    if not matched:
        return 0.0, [], 0.0

    specific_matched = [
        f for f in matched if PurePosixPath(f).name.lower() not in GENERIC_SAVE_FILENAMES
    ]
    affinity = _name_affinity_score(jksv_folder, cand_dir)
    overlap_ratio = len(matched) / max(1, len(remote_files))

    # Critérios de alta confiança para evitar falsos positivos
    high_confidence = (
        (len(matched) >= 2 and (len(specific_matched) >= 1 or affinity >= 0.35 or overlap_ratio >= 0.5))
        or (len(specific_matched) >= 1 and affinity >= 0.4)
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

    game_tokens = _tokenize_identifier(game_name)
    app_tokens = _tokenize_identifier(" ".join(app_parts))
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
            haystack_tokens = _tokenize_identifier(haystack)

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
    desktop_dirs: tuple[Path, ...] | None = None,
    mounted_roots: tuple[Path, ...] | None = None,
    dry_run: bool = False,
    force_rescan: bool = False,
    unmatched_ttl_seconds: float = 3600.0,
) -> list[GameMapping]:
    """Descobre automaticamente recomps/apps nativos no PC pela assinatura de arquivos dos `.zip` de `/jksv/`."""
    if not config.auto_discover_recomps:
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
            if cdir.is_dir():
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

    for folder in need_scan:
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
        try:
            with tempfile.TemporaryDirectory(prefix="memcard-recomp-") as tmpdir:
                zpath = Path(tmpdir) / latest.name
                backend.download_file(inspect_folder, latest.name, zpath)
                remote_payload, meta = read_jksv_zip(zpath, tuple(DEFAULT_IGNORE_PATTERNS))
                if not dry_run and meta:
                    _cache_meta_files(config.state_dir, slug, meta)
        except Exception as exc:
            logger.debug("Não foi possível inspecionar '%s' para descoberta de recomp: %s", folder, exc)
            continue

        remote_files = {rel.lower() for rel in remote_payload}
        if not remote_files:
            continue

        scored: list[tuple[float, Path, list[str], float]] = []
        for cand_dir, cand_files in candidates:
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
        best_score, best_dir, best_matched, _best_aff = scored[0]
        if len(scored) >= 2 and scored[1][0] >= best_score * 0.85:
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
                "updated_at",
            ):
                if shared_key in remote_raw:
                    merged[shared_key] = remote_raw[shared_key]
        else:
            merged = dict(remote_raw)
            # Preserva remote/state_dir específicos desta máquina se já configurados localmente
            if local_raw.get("remote"):
                merged["remote"] = local_raw["remote"]
            if local_raw.get("state_dir"):
                merged["state_dir"] = local_raw["state_dir"]
            if "remote_config_sync" in local_raw:
                merged["remote_config_sync"] = local_raw["remote_config_sync"]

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
        if "memcard-switch-sync" in current_exec or "switch-pc-sync.py" in current_exec:
            logger.debug("[wrap] %s já está configurado em %s.", game.name, desk_path.name)
            continue

        new_exec = f"{shlex.quote(str(binary))} --game {shlex.quote(game.name)} --wrap -- {current_exec}"
        if dry_run:
            msg = f"[dry-run] Envolveria {desk_path} -> Exec={new_exec}"
            logger.info("[wrap] %s", msg)
            wrapped_reports.append(msg)
            continue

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
            continue

        backup_path = desk_path.with_suffix(desk_path.suffix + ".memcard.bak")
        if not backup_path.exists():
            shutil.copy2(desk_path, backup_path)
        desk_path.write_text("".join(out_lines), encoding="utf-8")
        msg = f"Atalho atualizado: {desk_path} (backup em {backup_path.name})"
        logger.info("[wrap] %s", msg)
        wrapped_reports.append(msg)

    return wrapped_reports


def publish_pc_sync_status(
    backend: RcloneBackend,
    results: list[tuple[GameMapping, GameSyncResult, str]],
    *,
    config: SyncConfig,
    dry_run: bool = False,
) -> None:
    """Publica recibo `.memcard-pc-status.json` em `/jksv/` para o painel confirmar a troca de perfil ao vivo."""
    if dry_run or not hasattr(backend, "upload_root_file"):
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    games_map: dict[str, dict] = {}
    for game, res, eff_profile in results:
        games_map[game.jksv_folder.lower()] = {
            "game": game.name,
            "jksv_folder": game.jksv_folder,
            "profile": eff_profile,
            "action": res.action,
            "remote_zip": res.remote_zip,
            "detail": res.detail,
            "synced_at": now_iso,
            "config_updated_at": config.config_updated_at,
        }
    payload = {
        "updated_at": now_iso,
        "config_updated_at": config.config_updated_at,
        "games": games_map,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="memcard-status-") as tmpdir:
            out_path = Path(tmpdir) / REMOTE_STATUS_FILENAME
            out_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            backend.upload_root_file(out_path, REMOTE_STATUS_FILENAME)
    except Exception as exc:
        logger.debug("Não foi possível publicar %s: %s", REMOTE_STATUS_FILENAME, exc)


def run_watch_loop(
    config_path: Path,
    *,
    interval_seconds: float = 3.0,
    no_remote_config: bool = False,
    dry_run: bool = False,
    ignore_running: bool = False,
    max_iterations: int | None = None,
) -> int:
    """Monitora mudanças de `.memcard-switch-sync.json` no WebDAV e aplica trocas de perfil imediatamente."""
    config = SyncConfig.from_file(config_path)
    backend = RcloneBackend(config.remote)
    last_marker: str | None = None
    iterations = 0
    interval = max(1.0, float(interval_seconds))
    logger.info(
        "[watch] Monitorando alterações do painel em %s (a cada %.1fs)...",
        config.remote,
        interval,
    )
    try:
        while max_iterations is None or iterations < max_iterations:
            iterations += 1
            try:
                marker = backend.stat_root_file(REMOTE_CONFIG_FILENAME)
                if marker is not None and marker != last_marker:
                    logger.info("[watch] Nova configuração detectada no painel; sincronizando agora...")
                    if not no_remote_config:
                        config = refresh_config_from_remote(
                            config, config_path, backend, dry_run=dry_run
                        )
                    state_file = config.state_dir / "state.json"
                    state = _load_state(state_file)
                    discovered_emu = discover_emulator_games(
                        config, backend, state, dry_run=dry_run
                    )
                    discovered_recomps = discover_recomp_games(
                        config,
                        backend,
                        state,
                        already_mapped_folders={g.jksv_folder for g in discovered_emu},
                        dry_run=dry_run,
                    )
                    if config.auto_wrap_desktop:
                        install_desktop_wrappers(
                            list(config.games) + discovered_recomps, dry_run=dry_run
                        )
                    games = list(config.games) + discovered_emu + discovered_recomps
                    recorded: list[tuple[GameMapping, GameSyncResult, str]] = []
                    for game in games:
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
                    publish_pc_sync_status(
                        backend, recorded, config=config, dry_run=dry_run
                    )
                    last_marker = marker
            except Exception as exc:
                logger.warning("[watch] Erro temporário ao consultar servidor: %s", exc)

            if max_iterations is not None and iterations >= max_iterations:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("[watch] Encerrado pelo usuário.")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ponte bidirecional JKSV (WebDAV) <-> PC para recomps e emuladores de Switch."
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
        help="Wrapper estilo Steam Cloud: faz --pull, executa o comando após '--' e faz --push ao encerrar.",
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
        "--install-wrappers",
        action="store_true",
        help="Envolve automaticamente os atalhos .desktop dos recomps descobertos com --wrap (estilo Steam Cloud).",
    )
    parser.add_argument(
        "--no-remote-config",
        action="store_true",
        help="Não busca atualização automática de .memcard-switch-sync.json no servidor WebDAV.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Modo daemon leve: monitora mudanças no painel e aplica trocas de perfil imediatamente.",
    )
    parser.add_argument(
        "--watch-interval",
        type=float,
        default=2.0,
        help="Intervalo em segundos do modo --watch (padrão: 2.0).",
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
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="[%(levelname)s] %(message)s",
    )

    if not args.config.is_file():
        logger.error("Arquivo de configuração não encontrado: %s", args.config)
        return 2

    try:
        config = SyncConfig.from_file(args.config)
    except Exception as exc:
        logger.error("Configuração inválida em %s: %s", args.config, exc)
        return 2

    if args.watch:
        return run_watch_loop(
            args.config,
            interval_seconds=args.watch_interval,
            no_remote_config=args.no_remote_config,
            dry_run=args.dry_run,
            ignore_running=args.ignore_running,
        )

    backend = RcloneBackend(config.remote)
    if not args.no_remote_config:
        config = refresh_config_from_remote(
            config, args.config, backend, dry_run=args.dry_run
        )

    state_file = config.state_dir / "state.json"
    state = _load_state(state_file)

    discovered_emu = discover_emulator_games(
        config, backend, state, dry_run=args.dry_run
    )
    discovered_recomps = discover_recomp_games(
        config,
        backend,
        state,
        already_mapped_folders={g.jksv_folder for g in discovered_emu},
        dry_run=args.dry_run,
        force_rescan=args.scan,
    )
    games = list(config.games) + discovered_emu + discovered_recomps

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
            proc_note = f" | processos: {', '.join(g.process_names)}" if g.process_names else ""
            logger.info("  - %s -> %s%s%s", g.name, g.local_dir, proc_note, desk_note)
        if not args.dry_run:
            _save_state(state_file, state)
        return 0

    if args.install_wrappers or (config.auto_wrap_desktop and not args.wrap):
        wrap_targets = list(config.games) + discovered_recomps
        install_desktop_wrappers(wrap_targets, dry_run=args.dry_run)
        if args.install_wrappers:
            if not args.dry_run:
                _save_state(state_file, state)
            return 0
    if args.game:
        wanted = args.game.strip().lower()
        games = [
            g
            for g in games
            if g.name.lower() == wanted or g.jksv_folder.lower() == wanted
        ]
        if not games:
            logger.error("Jogo '%s' não encontrado em %s.", args.game, args.config)
            return 2

    if args.wrap:
        wrap_cmd = list(args.wrap_cmd)
        if wrap_cmd and wrap_cmd[0] == "--":
            wrap_cmd = wrap_cmd[1:]
        if not wrap_cmd:
            logger.error("--wrap exige um comando após '--'.")
            return 2
        if len(games) != 1:
            logger.error("--wrap exige exatamente 1 jogo (passe --game '<Nome>').")
            return 2

        target_game = games[0]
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
        )
        logger.info("[%s] pull -> %s: %s", pull_res.game, pull_res.action, pull_res.detail)
        if not args.dry_run:
            _save_state(state_file, state)
        if pull_res.action in {"conflict", "error"}:
            return 1

        logger.info("[%s] Executando: %s", target_game.name, " ".join(wrap_cmd))
        game_proc = subprocess.run(wrap_cmd, check=False)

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
        )
        logger.info("[%s] push -> %s: %s", push_res.game, push_res.action, push_res.detail)
        if not args.dry_run:
            _save_state(state_file, state)
        if push_res.action in {"conflict", "error"}:
            return 1
        return game_proc.returncode

    mode = "pull" if args.pull else ("push" if args.push else "sync")
    exit_code = 0
    recorded_results: list[tuple[GameMapping, GameSyncResult, str]] = []
    for game in games:
        eff_prof = (
            args.profile.strip()
            if args.profile is not None
            else (game.jksv_profile or config.profile_for_folder(game.jksv_folder) or "").strip()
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
            if res.action in {"conflict", "error"}:
                exit_code = 1
        except Exception as exc:
            logger.error("[%s] Falha inesperada: %s", game.name, exc)
            recorded_results.append(
                (game, GameSyncResult(game=game.name, action="error", detail=str(exc)), eff_prof)
            )
            exit_code = 1

    if not args.dry_run:
        _save_state(state_file, state)
        if recorded_results:
            publish_pc_sync_status(backend, recorded_results, config=config, dry_run=False)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
