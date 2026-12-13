from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import time

from django.conf import settings

from saves.models import SaveVersion


def compute_sha256(file_path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def snapshot_relpath_for_hash(sha256: str) -> str:
    return f"{sha256[:2]}/{sha256}"


def store_snapshot(source_path: Path, sha256: str) -> str:
    """Guarda uma cópia imutável content-addressed em SNAPSHOT_ARCHIVE_DIR.

    Isso garante que versões antigas continuem baixáveis mesmo depois que o
    arquivo ativo em `/saves` (montado em :ro) for sobrescrito pelo WebDAV.
    """
    archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR)
    rel = snapshot_relpath_for_hash(sha256)
    dest = archive_root / rel
    if dest.exists():
        return rel

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".snap-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh, source_path.open("rb") as in_fh:
            shutil.copyfileobj(in_fh, out_fh, length=65536)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return rel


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


def restore_version_to_active(version: SaveVersion) -> Path:
    """Copia os bytes da versão escolhida de volta para o caminho ativo em SAVES_ROOT.

    Requer `ALLOW_RESTORE=True` e permissão de escrita em SAVES_ROOT.
    """
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Restauração direta está desativada (ALLOW_RESTORE=False)."
        )

    source = resolve_download_path(version)
    if not source or not source.is_file():
        raise FileNotFoundError(
            f"Arquivo fonte da versão {version.short_hash} não encontrado."
        )

    target_rel = version.canonical_target_path
    target = safe_resolve_under(Path(settings.SAVES_ROOT), target_rel)
    if target is None:
        raise ValueError(f"Caminho de destino inválido: {target_rel}")

    target.parent.mkdir(parents=True, exist_ok=True)
    prev_mtime = target.stat().st_mtime if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=".restore-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh, source.open("rb") as in_fh:
            shutil.copyfileobj(in_fh, out_fh, length=65536)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    if prev_mtime is not None:
        current_mtime = target.stat().st_mtime
        if current_mtime <= prev_mtime:
            bumped = max(time.time(), prev_mtime + 1.0)
            os.utime(target, (bumped, bumped))

    return target
