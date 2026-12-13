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
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

logger = logging.getLogger("memcard.switch_sync")

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "memcard" / "switch-sync.json"
DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "memcard" / "switch-sync"
DEFAULT_REMOTE = "memcard-jksv:"
DEFAULT_PC_PREFIX = "PC - "
META_FILENAMES = {".nx_save_meta.bin", ".jksv_meta"}
DEFAULT_IGNORE_PATTERNS = [".DS_Store", "Thumbs.db", "*.tmp", "*.part", "*.bak"]
MAX_LOCAL_BACKUPS = 10
NX_META_HEADER_STRUCT = struct.Struct("<4sBQ")
SWITCH_TID_RE = re.compile(r"^[0-9a-fA-F]{16}$")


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
        if exe_name.startswith("python") and any("switch-pc-sync.py" in a for a in cmdline_parts):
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

    @classmethod
    def from_file(cls, path: Path) -> "SyncConfig":
        raw = json.loads(path.read_text(encoding="utf-8"))
        remote = str(raw.get("remote") or DEFAULT_REMOTE).strip()
        if remote and not remote.endswith((":", "/")):
            remote += ":"
        state_dir = _expand_path(str(raw.get("state_dir") or DEFAULT_STATE_DIR))
        pc_prefix = str(raw.get("pc_prefix", DEFAULT_PC_PREFIX))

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
                    enabled=bool(item.get("enabled", True)),
                )
            )
        return cls(
            remote=remote,
            state_dir=state_dir,
            pc_prefix=pc_prefix,
            games=tuple(games),
            emulator_save_roots=tuple(emulator_roots),
        )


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
        target = self.remote.rstrip("/")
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

    games_state = state.setdefault("games", {})
    gstate = dict(games_state.get(game.slug) or {})
    last_synced_hash = str(gstate.get("last_synced_hash") or "")
    last_remote_zip = str(gstate.get("last_remote_zip") or "")
    last_remote_mtime = str(gstate.get("last_remote_mtime") or "")

    local_payload = collect_local_payload(game)
    local_hash = _hash_payload_map(local_payload)

    remote_entries = backend.list_zips(game.jksv_folder)
    latest_remote = remote_entries[-1] if remote_entries else None

    remote_payload: dict[str, bytes] | None = None
    remote_meta: dict[str, bytes] = {}
    remote_hash = ""

    if latest_remote is not None:
        same_as_last_remote = (
            latest_remote.name == last_remote_zip
            and latest_remote.mod_time == last_remote_mtime
            and bool(last_synced_hash)
        )
        if same_as_last_remote and mode != "pull" and not force_pull:
            remote_hash = last_synced_hash
        else:
            with tempfile.TemporaryDirectory(prefix="memcard-jksv-") as tmpdir:
                zip_tmp = Path(tmpdir) / latest_remote.name
                backend.download_file(game.jksv_folder, latest_remote.name, zip_tmp)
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
            "last_sync_at": datetime.now(timezone.utc).isoformat(),
        }

    def _do_pull() -> GameSyncResult:
        nonlocal remote_payload, remote_meta
        if latest_remote is None:
            return GameSyncResult(
                game=game.name,
                action="up_to_date",
                detail="Nenhum backup remoto encontrado em /jksv/.",
            )
        if remote_payload is None:
            with tempfile.TemporaryDirectory(prefix="memcard-jksv-") as tmpdir:
                zip_tmp = Path(tmpdir) / latest_remote.name
                backend.download_file(game.jksv_folder, latest_remote.name, zip_tmp)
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
        zip_name = f"{config.pc_prefix}{stamp}.zip"
        cached_meta = _load_cached_meta(config.state_dir, game.slug)
        if remote_meta:
            cached_meta.update(remote_meta)

        if dry_run:
            meta_note = f" (com {', '.join(sorted(cached_meta))})" if cached_meta else " (sem .nx_save_meta.bin em cache)"
            return GameSyncResult(
                game=game.name,
                action="pushed",
                detail=f"[dry-run] Enviaria '{zip_name}'{meta_note} para {game.jksv_folder}/.",
                remote_zip=zip_name,
            )

        with tempfile.TemporaryDirectory(prefix="memcard-push-") as tmpdir:
            zip_out = Path(tmpdir) / zip_name
            write_jksv_zip(zip_out, local_payload, cached_meta)
            backend.upload_file(zip_out, game.jksv_folder, zip_name)

        # Re-lê ModTime real gravado no WebDAV para cachear corretamente no próximo ciclo
        refreshed = [e for e in backend.list_zips(game.jksv_folder) if e.name == zip_name]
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
            detail=f"Enviado '{zip_name}' para {game.jksv_folder}/{meta_note}.",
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

    backend = RcloneBackend(config.remote)
    state_file = config.state_dir / "state.json"
    state = _load_state(state_file)

    discovered_games = discover_emulator_games(
        config, backend, state, dry_run=args.dry_run
    )
    games = list(config.games) + discovered_games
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
        )
        logger.info("[%s] push -> %s: %s", push_res.game, push_res.action, push_res.detail)
        if not args.dry_run:
            _save_state(state_file, state)
        if push_res.action in {"conflict", "error"}:
            return 1
        return game_proc.returncode

    mode = "pull" if args.pull else ("push" if args.push else "sync")
    exit_code = 0
    for game in games:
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
            )
            logger.info("[%s] %s: %s", res.game, res.action, res.detail)
            if res.action in {"conflict", "error"}:
                exit_code = 1
        except Exception as exc:
            logger.error("[%s] Falha inesperada: %s", game.name, exc)
            exit_code = 1

    if not args.dry_run:
        _save_state(state_file, state)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
