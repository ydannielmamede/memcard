from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import time
import zipfile

from django.conf import settings
from django.utils import timezone

from saves.models import Conflict, Game, SaveVersion, TrackedFile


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


def upload_save_to_active(
    game: Game,
    target_rel: str,
    uploaded_file,
    *,
    max_bytes: int = 64 * 1024 * 1024,
) -> Path:
    """Grava um save enviado manualmente no caminho ativo de um jogo, arquivando o anterior antes."""
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Upload direto de save está desativado (ALLOW_RESTORE=False)."
        )
    if uploaded_file is None:
        raise ValueError("Selecione um arquivo de save para enviar.")

    norm_rel = (target_rel or "").replace("\\", "/").lstrip("/")
    allowed_targets = {
        v.canonical_target_path
        for v in game.versions.only("relative_path", "origin_path")
    }
    if not norm_rel or norm_rel not in allowed_targets:
        raise ValueError("Caminho de destino inválido para este jogo.")

    if getattr(uploaded_file, "size", 0) > max_bytes:
        raise ValueError("O arquivo enviado excede o limite de 64 MB.")

    data = uploaded_file.read(max_bytes + 1)
    if not data:
        raise ValueError("Arquivo de save vazio.")
    if len(data) > max_bytes:
        raise ValueError("O arquivo enviado excede o limite de 64 MB.")

    target = safe_resolve_under(Path(settings.SAVES_ROOT), norm_rel)
    if target is None:
        raise ValueError("Caminho de destino fora de SAVES_ROOT.")

    # Garante snapshot imutável do arquivo ativo atual antes de sobrescrever
    prev_mtime = None
    if target.is_file():
        prev_mtime = target.stat().st_mtime
        prev_sha = compute_sha256(target)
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
            file_path = resolve_download_path(ver)
            if not file_path or not file_path.is_file():
                continue
            arcname = ver.relative_path.replace("\\", "/").lstrip("/")
            if arcname in used_names:
                p = PurePosixPath(arcname)
                arcname = str(p.with_name(f"{p.stem}_{ver.short_hash}{p.suffix}"))
            used_names.add(arcname)
            zf.write(file_path, arcname=arcname)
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
            file_path = resolve_download_path(ver)
            if not file_path or not file_path.is_file():
                continue
            stamp = timezone.localtime(ver.modified_at).strftime("%Y%m%d-%H%M%S")
            orig_name = Path(ver.canonical_target_path).name
            arcname = f"{idx:02d}_{stamp}_{ver.short_hash}_{orig_name}"
            zf.write(file_path, arcname=arcname)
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
    file_path = resolve_download_path(version)
    if not file_path or not file_path.is_file():
        return None
    if not zipfile.is_zipfile(file_path):
        return None

    entries: list[dict] = []
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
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
