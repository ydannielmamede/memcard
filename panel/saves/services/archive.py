from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from saves.models import Conflict, Game, SaveVersion, TrackedFile

try:
    import zstandard as _zstd
except ImportError:
    _zstd = None

SNAPSHOT_COMPRESS_MIN_BYTES = 512


def compute_sha256(file_path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def snapshot_relpath_for_hash(sha256: str, *, suffix: str = "") -> str:
    return f"{sha256[:2]}/{sha256}{suffix}"


def _active_compression_mode() -> str:
    raw = str(getattr(settings, "SNAPSHOT_COMPRESSION", "gzip") or "gzip").strip().lower()
    if raw == "zstd":
        return "zstd" if _zstd is not None else "gzip"
    if raw in {"gzip", "gz"}:
        return "gzip"
    return "none"


def read_blob_bytes(path: Path) -> bytes:
    """Lê bytes descomprimidos de um arquivo de snapshot (suporta raw, `.gz` e `.zst`)."""
    name_low = path.name.lower()
    if name_low.endswith(".gz"):
        with gzip.open(path, "rb") as fh:
            return fh.read()
    if name_low.endswith(".zst"):
        if _zstd is None:
            raise RuntimeError(
                "Suporte a compressão zstandard indisponível para ler este snapshot."
            )
        dctx = _zstd.ZstdDecompressor()
        with path.open("rb") as fh:
            return dctx.decompress(fh.read())
    return path.read_bytes()


def is_compressed_blob(path: Path | str) -> bool:
    low = str(path).lower()
    return low.endswith((".gz", ".zst"))


class SnapshotChangedError(OSError):
    """The source changed after the caller calculated its digest."""


def store_snapshot(source_path: Path, sha256: str) -> str:
    """Guarda uma cópia imutável content-addressed em SNAPSHOT_ARCHIVE_DIR (com compressão transparente opcional).

    Mantém deduplicação pelo SHA-256 do conteúdo original e comprime blobs >= 512 B
    quando a versão comprimida economiza espaço.
    """
    archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR)
    # Reaproveita blob já existente (seja comprimido ou cru) pelo mesmo SHA-256
    for existing_suffix in (".zst", ".gz", ""):
        existing_rel = snapshot_relpath_for_hash(sha256, suffix=existing_suffix)
        if (archive_root / existing_rel).is_file():
            return existing_rel

    raw_bytes = source_path.read_bytes()
    actual_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha256 != sha256:
        raise SnapshotChangedError("Save alterado durante a captura. Tente novamente.")
    mode = _active_compression_mode()
    payload = raw_bytes
    suffix = ""

    if len(raw_bytes) >= SNAPSHOT_COMPRESS_MIN_BYTES and mode != "none":
        if mode == "zstd" and _zstd is not None:
            compressed = _zstd.ZstdCompressor(level=6).compress(raw_bytes)
            if len(compressed) < len(raw_bytes):
                payload = compressed
                suffix = ".zst"
        elif mode == "gzip":
            compressed = gzip.compress(raw_bytes, compresslevel=6, mtime=0)
            if len(compressed) < len(raw_bytes):
                payload = compressed
                suffix = ".gz"

    rel = snapshot_relpath_for_hash(sha256, suffix=suffix)
    dest = archive_root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".snap-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh:
            out_fh.write(payload)
            out_fh.flush()
            os.fsync(out_fh.fileno())
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return rel


def read_version_bytes(version: SaveVersion) -> bytes | None:
    """Retorna os bytes descomprimidos de uma SaveVersion (do snapshot arquivado ou arquivo ativo)."""
    file_path = resolve_download_path(version)
    if not file_path or not file_path.is_file():
        return None
    try:
        return read_blob_bytes(file_path)
    except OSError:
        return None


def update_retroarch_manifest(
    target_rel: str,
    file_bytes: bytes,
    *,
    saves_root: Path | None = None,
) -> bool:
    """Atualiza (ou insere) a entrada correspondente em `retroarch/manifest.server` após restauração/upload.

    Suporta tanto o formato padrão do RetroArch (array JSON `[{"path": "...", "hash": "<md5>"}]`)
    quanto o formato dicionário (`{"path": {"hash": "..."}}`).
    """
    norm_rel = (target_rel or "").replace("\\", "/").lstrip("/")
    if not norm_rel.startswith("retroarch/"):
        return False
    inner_rel = norm_rel[len("retroarch/") :]
    if not inner_rel or inner_rel.lower() == "manifest.server":
        return False

    root = Path(saves_root or settings.SAVES_ROOT)
    manifest_path = safe_resolve_under(root, "retroarch/manifest.server")
    if manifest_path is None or not manifest_path.is_file():
        return False

    try:
        raw_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False

    md5_hex = hashlib.md5(file_bytes).hexdigest()
    sha256_hex = hashlib.sha256(file_bytes).hexdigest()
    now_ts = int(time.time())

    def _pick_hash(existing_hash: str | None) -> str:
        if existing_hash and len(existing_hash.strip()) == 64:
            return sha256_hex
        return md5_hex

    updated = False
    if isinstance(raw_data, list):
        sample_hash = ""
        for entry in raw_data:
            if isinstance(entry, dict) and entry.get("hash"):
                sample_hash = str(entry["hash"])
                break
        for entry in raw_data:
            if not isinstance(entry, dict):
                continue
            epath = str(entry.get("path") or "").replace("\\", "/").lstrip("/")
            if epath == inner_rel:
                entry["hash"] = _pick_hash(str(entry.get("hash") or sample_hash))
                if "size" in entry:
                    entry["size"] = len(file_bytes)
                if "mtime" in entry:
                    entry["mtime"] = now_ts
                if "deleted" in entry:
                    entry["deleted"] = False
                updated = True
                break
        if not updated:
            raw_data.append({"path": inner_rel, "hash": _pick_hash(sample_hash)})
            updated = True
    elif isinstance(raw_data, dict):
        # Suporta {"files": [...]} ou mapa direto {"saves/...": {"hash": "..."}}
        if isinstance(raw_data.get("files"), list):
            files_list = raw_data["files"]
            sample_hash = next(
                (str(e["hash"]) for e in files_list if isinstance(e, dict) and e.get("hash")),
                "",
            )
            for entry in files_list:
                if not isinstance(entry, dict):
                    continue
                epath = str(entry.get("path") or "").replace("\\", "/").lstrip("/")
                if epath == inner_rel:
                    entry["hash"] = _pick_hash(str(entry.get("hash") or sample_hash))
                    if "size" in entry:
                        entry["size"] = len(file_bytes)
                    if "deleted" in entry:
                        entry["deleted"] = False
                    updated = True
                    break
            if not updated:
                files_list.append({"path": inner_rel, "hash": _pick_hash(sample_hash)})
                updated = True
        else:
            existing = raw_data.get(inner_rel)
            if isinstance(existing, dict):
                existing["hash"] = _pick_hash(str(existing.get("hash") or ""))
                if "size" in existing:
                    existing["size"] = len(file_bytes)
                if "mtime" in existing:
                    existing["mtime"] = now_ts
                if "deleted" in existing:
                    existing["deleted"] = False
            else:
                raw_data[inner_rel] = {"hash": md5_hex, "size": len(file_bytes)}
            updated = True
    else:
        return False

    if not updated:
        return False

    serialized = json.dumps(raw_data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".manifest-", dir=manifest_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(serialized)
        os.replace(tmp_path, manifest_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        return False
    return True


def compress_existing_snapshots(*, dry_run: bool = False) -> dict[str, int]:
    """Comprime retroativamente blobs não comprimidos em SNAPSHOT_ARCHIVE_DIR e atualiza SaveVersion.archived_path."""
    archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR).resolve()
    mode = _active_compression_mode()
    stats = {"scanned": 0, "compressed": 0, "bytes_saved": 0}
    if mode == "none" or not archive_root.is_dir():
        return stats

    ext = ".zst" if mode == "zstd" else ".gz"
    for dirpath, _dirnames, filenames in os.walk(archive_root):
        for fname in filenames:
            if fname.startswith(".") or fname.endswith((".gz", ".zst")):
                continue
            full = Path(dirpath) / fname
            if not full.is_file() or full.is_symlink():
                continue
            stats["scanned"] += 1
            raw = full.read_bytes()
            if len(raw) < SNAPSHOT_COMPRESS_MIN_BYTES:
                continue
            if mode == "zstd" and _zstd is not None:
                comp = _zstd.ZstdCompressor(level=6).compress(raw)
            else:
                comp = gzip.compress(raw, compresslevel=6, mtime=0)
            if len(comp) >= len(raw):
                continue

            old_rel = full.relative_to(archive_root).as_posix()
            new_rel = f"{old_rel}{ext}"
            stats["compressed"] += 1
            stats["bytes_saved"] += len(raw) - len(comp)
            if dry_run:
                continue
            dest = archive_root / new_rel
            fd, tmp_name = tempfile.mkstemp(prefix=".snapc-", dir=dest.parent)
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as out_fh:
                    out_fh.write(comp)
                os.replace(tmp_path, dest)
                SaveVersion.objects.filter(archived_path=old_rel).update(archived_path=new_rel)
                SaveVersion.objects.filter(screenshot_path=old_rel).update(screenshot_path=new_rel)
                full.unlink(missing_ok=True)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
    return stats


def safe_resolve_under(root: Path, relative_path: str) -> Path | None:
    root_resolved = root.resolve()
    candidate = (root_resolved / relative_path).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def resolve_download_path(version: SaveVersion) -> Path | None:
    """Retorna o caminho físico para download de uma SaveVersion."""
    if version.archived_path:
        archived = safe_resolve_under(
            Path(settings.SNAPSHOT_ARCHIVE_DIR), version.archived_path
        )
        if archived and archived.is_file():
            return archived

    live = safe_resolve_under(Path(settings.SAVES_ROOT), version.relative_path)
    if live and live.is_file():
        return live
    return None


def resolve_state_screenshot_path(version: SaveVersion) -> Path | None:
    """Retorna o caminho físico da miniatura `.state*.png` de um save state, se existir."""
    if version.screenshot_path:
        archived = safe_resolve_under(
            Path(settings.SNAPSHOT_ARCHIVE_DIR), version.screenshot_path
        )
        if archived and archived.is_file():
            return archived

    if version.kind != SaveVersion.Kind.STATE and ".state" not in version.relative_path.lower():
        return None

    for base_rel in (version.relative_path, version.origin_path):
        if not base_rel:
            continue
        sidecar = safe_resolve_under(Path(settings.SAVES_ROOT), f"{base_rel}.png")
        if sidecar and sidecar.is_file():
            return sidecar
    return None


def _next_pc_restored_zip_path(parent_dir: Path, target_name: str) -> Path:
    """Gera nome `.zip` datado mais recente que todos os existentes na pasta do jogo PC."""
    folder_name = parent_dir.name
    if not folder_name or not target_name.lower().endswith(".zip"):
        return parent_dir / target_name
    pattern = re.compile(
        rf"^{re.escape(folder_name)}_(\d{{2}}-\d{{2}}-\d{{4}}_\d{{2}}-\d{{2}}-\d{{2}})(?:-(\d+))?\.zip$",
        re.IGNORECASE,
    )
    latest_dt: datetime | None = None
    existing_names: set[str] = set()
    if parent_dir.is_dir():
        for entry in parent_dir.iterdir():
            if not entry.is_file():
                continue
            existing_names.add(entry.name)
            m = pattern.match(entry.name)
            if not m:
                continue
            try:
                dt = datetime.strptime(m.group(1), "%d-%m-%Y_%H-%M-%S")
            except ValueError:
                continue
            if latest_dt is None or dt > latest_dt:
                latest_dt = dt
    now_naive = timezone.localtime().replace(tzinfo=None, microsecond=0)
    if latest_dt is not None and latest_dt >= now_naive:
        stamp_dt = latest_dt + timedelta(seconds=1)
    else:
        stamp_dt = now_naive
    stamp = stamp_dt.strftime("%d-%m-%Y_%H-%M-%S")
    candidate = f"{folder_name}_{stamp}.zip"
    seq = 1
    while candidate in existing_names:
        candidate = f"{folder_name}_{stamp}-{seq:02d}.zip"
        seq += 1
    return parent_dir / candidate


def _pre_restore_root() -> Path:
    return Path(settings.DATA_DIR) / "pre-restore"


def _backup_active_file_before_restore(target: Path, version: SaveVersion) -> str:
    """Persist an atomic pre-restore copy outside SAVES_ROOT for safe undo."""
    if not target.is_file():
        return ""
    pre_root = _pre_restore_root()
    pre_root.mkdir(parents=True, exist_ok=True)
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S-%f")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", target.name)[:80] or "save"
    rel = f"{stamp}-v{version.pk}-{safe_name}"
    backup_path = pre_root / rel
    raw_prev = target.read_bytes()
    fd, tmp_name = tempfile.mkstemp(prefix=".prerestore-", dir=pre_root)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw_prev)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, backup_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return rel


def restore_pre_restore_snapshot(snapshot_rel: str, target_rel: str) -> Path:
    """Restore a previously saved pre-restore snapshot back to active SAVES_ROOT."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError("Restauração direta está desativada (ALLOW_RESTORE=False).")
    pre_root = _pre_restore_root()
    src = safe_resolve_under(pre_root, snapshot_rel)
    if src is None or not src.is_file():
        raise FileNotFoundError("Cópia pré-restauração não encontrada para desfazer.")
    saves_root = Path(settings.SAVES_ROOT)
    target = safe_resolve_under(saves_root, target_rel)
    if target is None:
        raise ValueError(f"Caminho de destino inválido: {target_rel}")
    raw_bytes = src.read_bytes()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".undo-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh:
            out_fh.write(raw_bytes)
            out_fh.flush()
            os.fsync(out_fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    update_retroarch_manifest(target_rel, raw_bytes)
    return target


def restore_version_to_active_safe(version: SaveVersion) -> tuple[Path, str]:
    """Verify SHA-256 + integrity, save pre-restore backup, and atomically replace target."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Restauração direta está desativada (ALLOW_RESTORE=False)."
        )

    raw_bytes = read_version_bytes(version)
    if raw_bytes is None:
        raise FileNotFoundError(
            f"Arquivo fonte da versão {version.short_hash} não encontrado."
        )

    actual_hash = hashlib.sha256(raw_bytes).hexdigest()
    if version.sha256 and actual_hash != version.sha256.lower():
        raise ValueError(
            f"Verificação SHA-256 falhou antes da restauração ({actual_hash[:12]} != {version.short_hash})."
        )

    from .integrity import check_save_bytes_integrity

    integ_report = check_save_bytes_integrity(raw_bytes, filename=version.filename)
    if integ_report.status == SaveVersion.IntegrityStatus.CORRUPT:
        raise ValueError(
            f"Restauração bloqueada: arquivo corrompido ({integ_report.detail})."
        )

    saves_root = Path(settings.SAVES_ROOT)
    target_rel = version.canonical_target_path
    target = safe_resolve_under(saves_root, target_rel)
    if target is None:
        raise ValueError(f"Caminho de destino inválido: {target_rel}")

    target.parent.mkdir(parents=True, exist_ok=True)
    if (
        version.kind == SaveVersion.Kind.PC
        and target.suffix.lower() == ".zip"
        and target_rel.replace("\\", "/").startswith("pc/")
    ):
        next_target = _next_pc_restored_zip_path(target.parent, target.name)
        next_rel = next_target.relative_to(saves_root).as_posix()
        validated = safe_resolve_under(saves_root, next_rel)
        if validated is not None:
            target = validated
            target_rel = next_rel

    backup_rel = _backup_active_file_before_restore(target, version)

    prev_mtime = target.stat().st_mtime if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=".restore-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh:
            out_fh.write(raw_bytes)
            out_fh.flush()
            os.fsync(out_fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    if prev_mtime is not None:
        current_mtime = target.stat().st_mtime
        if current_mtime <= prev_mtime:
            bumped = max(time.time(), prev_mtime + 1.0)
            os.utime(target, (bumped, bumped))

    update_retroarch_manifest(target_rel, raw_bytes)
    return target, backup_rel


def restore_version_to_active(version: SaveVersion) -> Path:
    """Copia os bytes da versão escolhida de volta para o caminho ativo em SAVES_ROOT.

    Requer `ALLOW_RESTORE=True` e permissão de escrita em SAVES_ROOT.
    Para saves de PC (`.zip` sob `pc/`), gera um novo `.zip` datado mais recente
    para que o agente `pc_save_sync.py` sempre selecione a versão restaurada.
    Atualiza automaticamente `retroarch/manifest.server` quando aplicável.
    """
    target, _backup = restore_version_to_active_safe(version)
    return target


def cleanup_sync_conflict_files(conflict: Conflict) -> int:
    """Remove arquivos `.sync-conflict-*` do diretório ativo após garantir snapshot imutável."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Limpeza de arquivos está desativada (ALLOW_RESTORE=False)."
        )

    saves_root = Path(settings.SAVES_ROOT)
    removed = 0
    for ver in conflict.versions.all():
        rel = ver.relative_path
        if ".sync-conflict-" not in rel.lower() or rel == conflict.relative_path:
            continue
        live = safe_resolve_under(saves_root, rel)
        if not live or not live.is_file():
            continue
        if not ver.archived_path:
            ver.archived_path = store_snapshot(live, ver.sha256)
            ver.save(update_fields=["archived_path"])
        live.unlink(missing_ok=True)
        TrackedFile.objects.filter(relative_path=rel).update(missing=True)
        removed += 1
    return removed


class UploadBaseChanged(Exception):
    """The caller's previously confirmed revision is no longer active."""

    def __init__(self, current_sha256: str | None):
        self.current_sha256 = current_sha256
        super().__init__("O save mudou. Compare as duas cópias antes de enviar novamente.")


def _upload_identity(path: Path) -> tuple[int, ...] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def write_uploaded_bytes(
    game: Game, target_rel: str, data: bytes, *, base_sha256: str | None = None,
) -> tuple[Path, str, bool]:
    """Called under the scanner lock. Return target, content hash and whether this was a replay."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Upload direto de save está desativado (ALLOW_RESTORE=False)."
        )
    if base_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", base_sha256):
        raise ValueError("base_sha256 deve conter 64 dígitos hexadecimais minúsculos.")

    norm_rel = (target_rel or "").replace("\\", "/").lstrip("/")
    allowed_targets = {
        v.canonical_target_path
        for v in game.versions.only("relative_path", "origin_path")
    }
    if not norm_rel or norm_rel not in allowed_targets:
        raise ValueError("Caminho de destino inválido para este jogo.")

    if not data or len(data) > 64 * 1024 * 1024:
        raise ValueError("Arquivo vazio ou maior que 64 MB.")

    target = safe_resolve_under(Path(settings.SAVES_ROOT), norm_rel)
    if target is None:
        raise ValueError("Caminho de destino fora de SAVES_ROOT.")

    digest = hashlib.sha256(data).hexdigest()
    identity = _upload_identity(target)
    prev_mtime = None
    if identity is None and base_sha256 is not None:
        raise UploadBaseChanged(None)
    if identity is not None:
        prev_mtime = target.stat().st_mtime
        prev_sha = compute_sha256(target)
        if _upload_identity(target) != identity:
            raise UploadBaseChanged(None)
        if base_sha256 is not None:
            if prev_sha == digest:
                return target, digest, True
            if prev_sha != base_sha256:
                raise UploadBaseChanged(prev_sha)
        prev_snap = store_snapshot(target, prev_sha)
        latest_existing = (
            SaveVersion.objects.filter(relative_path=norm_rel, sha256=prev_sha)
            .order_by("-detected_at", "-id")
            .first()
        )
        if latest_existing and not latest_existing.archived_path:
            latest_existing.archived_path = prev_snap
            latest_existing.save(update_fields=["archived_path"])

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh:
            out_fh.write(data)
            out_fh.flush()
            os.fsync(out_fh.fileno())
        # Also notice out-of-band changes made while we were staging the file.
        if _upload_identity(target) != identity:
            raise UploadBaseChanged(None)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    if prev_mtime is not None:
        current_mtime = target.stat().st_mtime
        if current_mtime <= prev_mtime:
            bumped = max(time.time(), prev_mtime + 1.0)
            os.utime(target, (bumped, bumped))

    update_retroarch_manifest(norm_rel, data)
    return target, digest, False


PROTECTED_SAVE_DIRS: frozenset[str] = frozenset(
    {
        "retroarch",
        "retroarch/saves",
        "retroarch/states",
        "retroarch/file",
        "retroarch/state",
        "retroarch/deleted",
        "pc",
        "jksv",
        "standalone",
        "file",
        "saves",
        "state",
        "states",
        "drastic",
        "drastic-legacy",
        "drastic/backup",
        "drastic/savestates",
        "drastic-legacy/backup",
        "drastic-legacy/savestates",
        "memcards",
        "pico8",
        "game",
    }
)
REMOTE_DELETED_DIR = ".memcard-deleted"
REMOTE_CONFLICTS_DIR = ".memcard-conflicts"


def _webdav_internal_auth() -> tuple[str, str, str] | None:
    user = (getattr(settings, "WEBDAV_USER", "") or "").strip()
    password = getattr(settings, "WEBDAV_PASS", "") or ""
    raw_url = (
        os.environ.get("WEBDAV_INTERNAL_URL", "")
        or getattr(settings, "WEBDAV_PUBLIC_URL", "")
        or ""
    ).strip().rstrip("/")
    if not raw_url or not user or not password:
        return None
    if not (raw_url.startswith("http://") or raw_url.startswith("https://")):
        return None
    return raw_url, user, password


def _webdav_delete_rel(rel_path: str) -> bool:
    cfg = _webdav_internal_auth()
    if cfg is None:
        return False
    base_url, user, password = cfg
    norm = (rel_path or "").replace("\\", "/").lstrip("/")
    if not norm:
        return False
    try:
        from urllib.parse import quote

        import requests

        encoded = "/".join(quote(seg, safe="") for seg in norm.split("/"))
        resp = requests.delete(f"{base_url}/{encoded}", auth=(user, password), timeout=5)
        return resp.status_code in {200, 204, 404}
    except Exception:
        return False


def _webdav_put_json_rel(rel_path: str, payload: str) -> bool:
    cfg = _webdav_internal_auth()
    if cfg is None:
        return False
    base_url, user, password = cfg
    norm = (rel_path or "").replace("\\", "/").lstrip("/")
    if not norm:
        return False
    try:
        from urllib.parse import quote

        import requests

        parts = norm.split("/")
        for idx in range(1, len(parts)):
            dir_encoded = "/".join(quote(seg, safe="") for seg in parts[:idx])
            requests.request(
                "MKCOL",
                f"{base_url}/{dir_encoded}/",
                auth=(user, password),
                timeout=4,
            )
        encoded = "/".join(quote(seg, safe="") for seg in parts)
        resp = requests.put(
            f"{base_url}/{encoded}",
            data=payload.encode("utf-8"),
            auth=(user, password),
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=5,
        )
        return resp.status_code in {200, 201, 204}
    except Exception:
        return False


def remove_from_retroarch_manifest(
    target_rels: list[str] | tuple[str, ...],
    *,
    saves_root: Path | None = None,
) -> bool:
    """Remove entradas de `retroarch/manifest.server` correspondentes aos arquivos excluídos."""
    removed_inner: set[str] = set()
    for raw in target_rels:
        norm = (raw or "").replace("\\", "/").lstrip("/")
        if not norm.startswith("retroarch/"):
            continue
        inner = norm[len("retroarch/") :]
        if not inner or inner.lower() == "manifest.server":
            continue
        removed_inner.add(inner)
    if not removed_inner:
        return False

    root = Path(saves_root or settings.SAVES_ROOT)
    manifest_path = safe_resolve_under(root, "retroarch/manifest.server")
    if manifest_path is None or not manifest_path.is_file():
        return False

    try:
        raw_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False

    changed = False
    if isinstance(raw_data, list):
        kept = []
        for entry in raw_data:
            if isinstance(entry, dict):
                epath = str(entry.get("path") or "").replace("\\", "/").lstrip("/")
                if epath in removed_inner:
                    changed = True
                    continue
            kept.append(entry)
        raw_data = kept
    elif isinstance(raw_data, dict):
        if isinstance(raw_data.get("files"), list):
            kept = []
            for entry in raw_data["files"]:
                if isinstance(entry, dict):
                    epath = str(entry.get("path") or "").replace("\\", "/").lstrip("/")
                    if epath in removed_inner:
                        changed = True
                        continue
                kept.append(entry)
            raw_data["files"] = kept
        else:
            for inner in list(removed_inner):
                if inner in raw_data:
                    raw_data.pop(inner, None)
                    changed = True
    else:
        return False

    if not changed:
        return False

    serialized = json.dumps(raw_data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".manifest-", dir=manifest_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(serialized)
        os.replace(tmp_path, manifest_path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        return False
    return True


def _prune_empty_parents(saves_root: Path, start_dir: Path) -> None:
    root_resolved = saves_root.resolve()
    current = start_dir
    while True:
        try:
            current_resolved = current.resolve()
            rel_posix = current_resolved.relative_to(root_resolved).as_posix()
        except (OSError, ValueError):
            break
        if not rel_posix or rel_posix == "." or rel_posix.lower() in PROTECTED_SAVE_DIRS:
            break
        try:
            if any(current_resolved.iterdir()):
                break
            current_resolved.rmdir()
        except OSError:
            break
        current = current_resolved.parent


def _delete_live_file(saves_root: Path, rel_path: str) -> tuple[bool, int]:
    """Apaga um arquivo ativo em SAVES_ROOT (com rejeição de symlinks e fallback WebDAV)."""
    norm = (rel_path or "").replace("\\", "/").lstrip("/")
    if not norm:
        return False, 0
    candidate = safe_resolve_under(saves_root, norm)
    if candidate is None:
        return False, 0
    if candidate.is_symlink():
        return False, 0
    raw_target = saves_root.resolve() / norm
    if raw_target.is_symlink():
        return False, 0
    if not candidate.exists():
        return False, 0
    if not candidate.is_file():
        return False, 0
    try:
        size = candidate.stat().st_size
    except OSError:
        size = 0
    try:
        candidate.unlink()
        _prune_empty_parents(saves_root, candidate.parent)
        return True, size
    except OSError:
        if _webdav_delete_rel(norm):
            return True, size
        raise


def _cleanup_conflict_descriptors(saves_root: Path, area: str, game_slug: str) -> None:
    if area not in {"pc", "jksv"} or not game_slug:
        return
    cdir_rel = f"{area}/{REMOTE_CONFLICTS_DIR}"
    cdir = safe_resolve_under(saves_root, cdir_rel)
    if cdir is not None and cdir.is_dir():
        for entry in list(cdir.iterdir()):
            name_low = entry.name.lower()
            slug_low = game_slug.lower()
            if name_low == f"{slug_low}.json" or name_low.startswith(f"{slug_low}."):
                if entry.is_file() and not entry.is_symlink():
                    try:
                        entry.unlink(missing_ok=True)
                    except OSError:
                        _webdav_delete_rel(f"{cdir_rel}/{entry.name}")
    else:
        for suffix in (".json", ".resolved.json"):
            _webdav_delete_rel(f"{cdir_rel}/{game_slug}{suffix}")


def _write_deletion_tombstone(
    *,
    area: str,
    game_name: str,
    game_slug: str,
    scope: str,
    deleted_hashes: list[str],
    deleted_files: list[str],
) -> bool:
    """Grava marcador `.memcard-deleted/<slug>.json` para propagar exclusão aos agentes."""
    if area not in {"pc", "jksv"} or not game_slug:
        return False
    saves_root = Path(settings.SAVES_ROOT)
    payload = {
        "scope": "game" if scope == "game" else "version",
        "game": game_name,
        "slug": game_slug,
        "deleted_at": timezone.now().isoformat(),
        "deleted_hashes": sorted({h for h in deleted_hashes if h}),
        "deleted_files": sorted({f for f in deleted_files if f}),
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    rel_file = f"{area}/{REMOTE_DELETED_DIR}/{game_slug}.json"
    written = False

    area_dir = safe_resolve_under(saves_root, area)
    if area_dir is not None and area_dir.is_dir():
        dest = safe_resolve_under(saves_root, rel_file)
        if dest is not None:
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(prefix=".del-", dir=dest.parent)
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(serialized)
                    os.replace(tmp_path, dest)
                    written = True
                except OSError:
                    tmp_path.unlink(missing_ok=True)
                    raise
            except OSError:
                written = _webdav_put_json_rel(rel_file, serialized)
    else:
        written = _webdav_put_json_rel(rel_file, serialized)

    if scope == "game":
        _cleanup_conflict_descriptors(saves_root, area, game_slug)

    return written


def _cleanup_unreferenced_snapshot_blobs(blob_rels: set[str]) -> tuple[int, int]:
    """Remove blobs de snapshot somente quando nenhuma SaveVersion os referencia mais."""
    archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR).resolve()
    blobs_deleted = 0
    bytes_freed = 0
    for rel in sorted({r.replace("\\", "/").lstrip("/") for r in blob_rels if r}):
        still_used = (
            SaveVersion.objects.filter(archived_path=rel).exists()
            or SaveVersion.objects.filter(screenshot_path=rel).exists()
        )
        if still_used:
            continue
        blob_path = safe_resolve_under(archive_root, rel)
        if blob_path is None or blob_path.is_symlink() or not blob_path.is_file():
            continue
        try:
            size = blob_path.stat().st_size
            blob_path.unlink(missing_ok=True)
            blobs_deleted += 1
            bytes_freed += size
        except OSError:
            continue
        parent = blob_path.parent
        while parent != archive_root:
            try:
                if any(parent.iterdir()):
                    break
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    return blobs_deleted, bytes_freed


def _delete_game_media_files(game: Game) -> None:
    for field_name in ("cover", "banner"):
        media_field = getattr(game, field_name, None)
        if not media_field:
            continue
        try:
            media_field.delete(save=False)
        except OSError:
            pass


def _extract_area_and_folder(rel_paths: list[str], fallback_game_name: str, kind: str = "") -> list[tuple[str, str]]:
    found: dict[tuple[str, str], None] = {}
    for raw in rel_paths:
        norm = (raw or "").replace("\\", "/").lstrip("/")
        parts = PurePosixPath(norm).parts
        if len(parts) >= 3 and parts[0].lower() in {"pc", "jksv"} and not parts[1].startswith("."):
            found[(parts[0].lower(), parts[1])] = None
    if not found:
        if kind == SaveVersion.Kind.PC:
            found[("pc", fallback_game_name)] = None
        elif kind == SaveVersion.Kind.JKSV:
            found[("jksv", fallback_game_name)] = None
    return list(found.keys())


def _is_unique_version_path(version: SaveVersion) -> bool:
    rel_norm = (version.relative_path or "").replace("\\", "/").lstrip("/")
    rel_low = rel_norm.lower()
    if version.is_deleted_copy or ".sync-conflict-" in rel_low:
        return True
    if rel_low.startswith(("pc/", "jksv/")) and rel_low.endswith(".zip"):
        return True
    return False


def delete_save_version_everywhere(version: SaveVersion) -> dict:
    """Apaga uma SaveVersion do banco, snapshots, disco ativo, manifestos e propaga tombstone."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Exclusão de saves está desativada no servidor (ALLOW_RESTORE=False)."
        )

    from saves.services.scanner import acquire_scan_lock

    with acquire_scan_lock(blocking=True):
        version = SaveVersion.objects.select_related("game").get(pk=version.pk)
        game = version.game
        game_id = game.pk
        game_name = game.name
        platform = game.platform
        version_id = version.pk
        rel_path = (version.relative_path or "").replace("\\", "/").lstrip("/")
        sha256 = version.sha256
        kind = version.kind
        filename = version.filename
        blob_rels = {r for r in (version.archived_path, version.screenshot_path) if r}

        saves_root = Path(settings.SAVES_ROOT)
        other_same_path = SaveVersion.objects.filter(relative_path=rel_path).exclude(pk=version_id).exists()
        should_delete_active = _is_unique_version_path(version) or not other_same_path
        if not should_delete_active:
            live = safe_resolve_under(saves_root, rel_path)
            if live is not None and live.is_file() and not live.is_symlink():
                try:
                    should_delete_active = compute_sha256(live) == sha256
                except OSError:
                    should_delete_active = False

        deleted_active_files: list[str] = []
        active_bytes_freed = 0
        manifest_updated = False
        active_gone = True

        if should_delete_active:
            removed, fsize = _delete_live_file(saves_root, rel_path)
            if removed:
                deleted_active_files.append(rel_path)
                active_bytes_freed += fsize
            if kind == SaveVersion.Kind.STATE or ".state" in rel_path.lower():
                sidecar_rel = f"{rel_path}.png"
                s_removed, s_size = _delete_live_file(saves_root, sidecar_rel)
                if s_removed:
                    deleted_active_files.append(sidecar_rel)
                    active_bytes_freed += s_size
            if rel_path.startswith("retroarch/"):
                manifest_updated = remove_from_retroarch_manifest([rel_path], saves_root=saves_root)
            remaining_live = safe_resolve_under(saves_root, rel_path)
            active_gone = remaining_live is None or not remaining_live.exists()
        else:
            remaining_live = safe_resolve_under(saves_root, rel_path)
            active_gone = remaining_live is None or not remaining_live.exists()

        deleted_game = False
        with transaction.atomic():
            if active_gone:
                TrackedFile.objects.filter(relative_path=rel_path).delete()

            for conflict in list(version.conflicts.all()):
                conflict.versions.remove(version)
                remaining_candidates = conflict.versions.count()
                if remaining_candidates == 0 or remaining_candidates < 2:
                    conflict.delete()
                elif conflict.chosen_id == version_id:
                    conflict.chosen = None
                    conflict.resolved_at = None
                    conflict.save(update_fields=["chosen", "resolved_at"])

            version.delete()
            remaining = SaveVersion.objects.filter(game_id=game_id).count()
            if remaining == 0:
                Conflict.objects.filter(game_id=game_id).delete()
                _delete_game_media_files(game)
                game.delete()
                deleted_game = True

        blobs_deleted, snap_bytes_freed = _cleanup_unreferenced_snapshot_blobs(blob_rels)

        tombstone_written = False
        for area, folder in _extract_area_and_folder([rel_path], game_name, kind=kind):
            folder_slug = slugify(folder) or slugify(game_name) or "game"
            wrote = _write_deletion_tombstone(
                area=area,
                game_name=folder,
                game_slug=folder_slug,
                scope="game" if deleted_game else "version",
                deleted_hashes=[sha256],
                deleted_files=[filename],
            )
            tombstone_written = tombstone_written or wrote

        return {
            "game_id": game_id,
            "game_name": game_name,
            "platform": platform,
            "game_deleted": deleted_game,
            "deleted_version_ids": [version_id],
            "deleted_relative_paths": [rel_path],
            "deleted_active_files": deleted_active_files,
            "deleted_sha256s": [sha256],
            "deleted_snapshots": blobs_deleted,
            "bytes_freed": active_bytes_freed + snap_bytes_freed,
            "manifest_updated": manifest_updated,
            "tombstone_written": tombstone_written,
            "remaining_versions": remaining,
        }


def delete_game_saves_everywhere(game: Game) -> dict:
    """Apaga um jogo inteiro, todas as suas versões, snapshots, conflitos, mídia e propaga tombstones."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Exclusão de saves está desativada no servidor (ALLOW_RESTORE=False)."
        )

    from saves.services.scanner import acquire_scan_lock

    with acquire_scan_lock(blocking=True):
        game = Game.objects.get(pk=game.pk)
        game_id = game.pk
        game_name = game.name
        platform = game.platform
        versions = list(game.versions.all())
        conflicts = list(game.conflicts.all())

        deleted_version_ids = [v.pk for v in versions]
        deleted_sha256s = sorted({v.sha256 for v in versions if v.sha256})
        deleted_filenames = sorted({v.filename for v in versions if v.filename})
        blob_rels: set[str] = set()
        all_rel_paths: set[str] = set()
        state_rel_paths: set[str] = set()

        for v in versions:
            norm = (v.relative_path or "").replace("\\", "/").lstrip("/")
            if norm:
                all_rel_paths.add(norm)
                if v.kind == SaveVersion.Kind.STATE or ".state" in norm.lower():
                    state_rel_paths.add(norm)
            if v.origin_path:
                orig = v.origin_path.replace("\\", "/").lstrip("/")
                if orig:
                    all_rel_paths.add(orig)
            if v.archived_path:
                blob_rels.add(v.archived_path)
            if v.screenshot_path:
                blob_rels.add(v.screenshot_path)

        for c in conflicts:
            if c.relative_path:
                norm_c = c.relative_path.replace("\\", "/").lstrip("/")
                if norm_c:
                    all_rel_paths.add(norm_c)

        saves_root = Path(settings.SAVES_ROOT)
        deleted_active_files: list[str] = []
        active_bytes_freed = 0

        for rel in sorted(all_rel_paths):
            removed, fsize = _delete_live_file(saves_root, rel)
            if removed:
                deleted_active_files.append(rel)
                active_bytes_freed += fsize
            if rel in state_rel_paths:
                sidecar_rel = f"{rel}.png"
                s_removed, s_size = _delete_live_file(saves_root, sidecar_rel)
                if s_removed:
                    deleted_active_files.append(sidecar_rel)
                    active_bytes_freed += s_size

        # Limpa arquivos remanescentes dentro de pastas dedicadas pc/<Folder>/ ou jksv/<Folder>/
        area_folders = _extract_area_and_folder(
            sorted(all_rel_paths),
            game_name,
            kind=versions[0].kind if versions else "",
        )
        for area, folder in area_folders:
            folder_rel = f"{area}/{folder}"
            # Garante que nenhum outro jogo compartilha esta mesma pasta antes de limpar sobras
            other_uses_folder = (
                SaveVersion.objects.filter(relative_path__istartswith=f"{folder_rel}/")
                .exclude(game_id=game_id)
                .exists()
            )
            if other_uses_folder:
                continue
            folder_abs = safe_resolve_under(saves_root, folder_rel)
            if folder_abs is not None and folder_abs.is_dir() and not folder_abs.is_symlink():
                for dirpath, _dirnames, filenames in os.walk(folder_abs, topdown=False):
                    for fname in filenames:
                        full = Path(dirpath) / fname
                        if full.is_symlink() or not full.is_file():
                            continue
                        try:
                            item_rel = full.relative_to(saves_root.resolve()).as_posix()
                        except ValueError:
                            continue
                        removed, fsize = _delete_live_file(saves_root, item_rel)
                        if removed:
                            deleted_active_files.append(item_rel)
                            active_bytes_freed += fsize
                _prune_empty_parents(saves_root, folder_abs)

        manifest_updated = remove_from_retroarch_manifest(
            sorted(all_rel_paths), saves_root=saves_root
        )

        with transaction.atomic():
            if all_rel_paths:
                TrackedFile.objects.filter(relative_path__in=all_rel_paths).delete()
            Conflict.objects.filter(game_id=game_id).delete()
            SaveVersion.objects.filter(game_id=game_id).delete()
            _delete_game_media_files(game)
            game.delete()

        blobs_deleted, snap_bytes_freed = _cleanup_unreferenced_snapshot_blobs(blob_rels)

        tombstone_written = False
        for area, folder in area_folders:
            folder_slug = slugify(folder) or slugify(game_name) or "game"
            wrote = _write_deletion_tombstone(
                area=area,
                game_name=folder,
                game_slug=folder_slug,
                scope="game",
                deleted_hashes=deleted_sha256s,
                deleted_files=deleted_filenames,
            )
            tombstone_written = tombstone_written or wrote

        return {
            "game_id": game_id,
            "game_name": game_name,
            "platform": platform,
            "game_deleted": True,
            "deleted_version_ids": deleted_version_ids,
            "deleted_relative_paths": sorted(all_rel_paths),
            "deleted_active_files": sorted(set(deleted_active_files)),
            "deleted_sha256s": deleted_sha256s,
            "deleted_snapshots": blobs_deleted,
            "bytes_freed": active_bytes_freed + snap_bytes_freed,
            "manifest_updated": manifest_updated,
            "tombstone_written": tombstone_written,
            "remaining_versions": 0,
        }


def build_saves_zip_bundle(
    versions: list[SaveVersion],
    *,
    bundle_title: str = "memcard-export",
) -> tuple[tempfile.SpooledTemporaryFile, int]:
    """Monta um .zip com as versões informadas + manifest.json em SpooledTemporaryFile."""
    spooled = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    manifest_items: list[dict] = []
    used_names: set[str] = set()
    written = 0

    with zipfile.ZipFile(spooled, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for ver in versions:
            raw_bytes = read_version_bytes(ver)
            if raw_bytes is None:
                continue
            arcname = ver.relative_path.replace("\\", "/").lstrip("/")
            if arcname in used_names:
                p = PurePosixPath(arcname)
                arcname = str(p.with_name(f"{p.stem}_{ver.short_hash}{p.suffix}"))
            used_names.add(arcname)
            zf.writestr(arcname, raw_bytes)
            written += 1
            manifest_items.append(
                {
                    "game": ver.game.name,
                    "platform": ver.game.platform,
                    "archive_path": arcname,
                    "relative_path": ver.relative_path,
                    "kind": ver.kind,
                    "size": ver.size,
                    "sha256": ver.sha256,
                    "modified_at": ver.modified_at.isoformat(),
                    "device": ver.device.name if ver.device else "",
                }
            )

        manifest = {
            "bundle": bundle_title,
            "generated_at": timezone.now().isoformat(),
            "files_count": written,
            "files": manifest_items,
        }
        zf.writestr(
            "memcard-manifest.json",
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )

    spooled.seek(0)
    return spooled, written


def build_conflict_zip_bundle(
    conflict: Conflict,
    candidates: list[SaveVersion],
) -> tuple[tempfile.SpooledTemporaryFile, int]:
    """Empacota todas as versões candidatas de um conflito em um .zip com LEIAME.txt comparativo."""
    spooled = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    lines = [
        f"MemCard — Conflito #{conflict.pk}: {conflict.game.name} ({conflict.game.platform})",
        f"Caminho ativo: {conflict.relative_path}",
        f"Motivo: {conflict.get_reason_display()}",
        "",
        "Versões incluídas:",
    ]
    written = 0

    with zipfile.ZipFile(spooled, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, ver in enumerate(candidates, start=1):
            raw_bytes = read_version_bytes(ver)
            if raw_bytes is None:
                continue
            stamp = timezone.localtime(ver.modified_at).strftime("%Y%m%d-%H%M%S")
            orig_name = Path(ver.canonical_target_path).name
            arcname = f"{idx:02d}_{stamp}_{ver.short_hash}_{orig_name}"
            zf.writestr(arcname, raw_bytes)
            written += 1
            lines.append(
                f"- {arcname} | modificado={ver.modified_at.isoformat()} | "
                f"tamanho={ver.size} B | dispositivo={ver.device.name if ver.device else 'WebDAV'} | "
                f"sha256={ver.sha256}"
            )

        zf.writestr("LEIAME.txt", "\n".join(lines) + "\n")

    spooled.seek(0)
    return spooled, written


def is_zip_version(version: SaveVersion) -> bool:
    """Retorna True se a versão aponta para um arquivo `.zip` (JKSV, Ludusavi, etc.)."""
    target = (version.relative_path or "").lower()
    return target.endswith(".zip")


def inspect_zip_entries(
    version: SaveVersion,
    *,
    max_entries: int = 500,
) -> list[dict] | None:
    """Lista os arquivos internos de uma SaveVersion `.zip` (nome, tamanho, mtime, CRC-32) sem extraí-lo."""
    raw_bytes = read_version_bytes(version)
    if not raw_bytes:
        return None
    buf = io.BytesIO(raw_bytes)
    if not zipfile.is_zipfile(buf):
        return None
    buf.seek(0)

    entries: list[dict] = []
    try:
        with zipfile.ZipFile(buf, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if len(entries) >= max_entries:
                    break
                try:
                    dt = info.date_time
                    mtime_str = (
                        f"{dt[0]:04d}-{dt[1]:02d}-{dt[2]:02d} "
                        f"{dt[3]:02d}:{dt[4]:02d}:{dt[5]:02d}"
                    )
                except Exception:
                    mtime_str = ""
                entries.append(
                    {
                        "name": info.filename.replace("\\", "/"),
                        "size": int(info.file_size),
                        "compressed_size": int(info.compress_size),
                        "crc32": f"{info.CRC:08x}",
                        "modified_at": mtime_str,
                    }
                )
    except (OSError, zipfile.BadZipFile):
        return None

    entries.sort(key=lambda e: e["name"].lower())
    return entries


def diff_zip_versions(ver_a: SaveVersion, ver_b: SaveVersion) -> dict | None:
    """Compara os arquivos internos de duas versões `.zip` (A -> B: adicionados, removidos, alterados, iguais)."""
    entries_a = inspect_zip_entries(ver_a)
    entries_b = inspect_zip_entries(ver_b)
    if entries_a is None or entries_b is None:
        return None

    map_a = {e["name"]: e for e in entries_a}
    map_b = {e["name"]: e for e in entries_b}
    all_names = sorted(set(map_a) | set(map_b), key=str.lower)

    added: list[dict] = []
    removed: list[dict] = []
    modified: list[dict] = []
    unchanged: list[dict] = []

    for name in all_names:
        in_a = map_a.get(name)
        in_b = map_b.get(name)
        if in_a is None and in_b is not None:
            added.append(in_b)
        elif in_b is None and in_a is not None:
            removed.append(in_a)
        elif in_a is not None and in_b is not None:
            if in_a["crc32"] != in_b["crc32"] or in_a["size"] != in_b["size"]:
                modified.append(
                    {
                        "name": name,
                        "size_before": in_a["size"],
                        "size_after": in_b["size"],
                        "size_delta": in_b["size"] - in_a["size"],
                        "crc_before": in_a["crc32"],
                        "crc_after": in_b["crc32"],
                        "modified_before": in_a["modified_at"],
                        "modified_after": in_b["modified_at"],
                    }
                )
            else:
                unchanged.append(in_b)

    return {
        "version_a": {
            "id": ver_a.pk,
            "filename": ver_a.filename,
            "short_hash": ver_a.short_hash,
            "modified_at": ver_a.modified_at.isoformat(),
            "total_files": len(entries_a),
        },
        "version_b": {
            "id": ver_b.pk,
            "filename": ver_b.filename,
            "short_hash": ver_b.short_hash,
            "modified_at": ver_b.modified_at.isoformat(),
            "total_files": len(entries_b),
        },
        "added": added,
        "removed": removed,
        "modified": modified,
        "unchanged_count": len(unchanged),
        "has_changes": bool(added or removed or modified),
    }
