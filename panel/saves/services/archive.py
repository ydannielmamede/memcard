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
from django.utils import timezone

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
    if name_low.endswith(".zst") and _zstd is not None:
        dctx = _zstd.ZstdDecompressor()
        with path.open("rb") as fh:
            return dctx.decompress(fh.read())
    return path.read_bytes()


def is_compressed_blob(path: Path | str) -> bool:
    low = str(path).lower()
    return low.endswith((".gz", ".zst"))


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


def restore_version_to_active(version: SaveVersion) -> Path:
    """Copia os bytes da versão escolhida de volta para o caminho ativo em SAVES_ROOT.

    Requer `ALLOW_RESTORE=True` e permissão de escrita em SAVES_ROOT.
    Para saves de PC (`.zip` sob `pc/`), gera um novo `.zip` datado mais recente
    para que o agente `pc_save_sync.py` sempre selecione a versão restaurada.
    Atualiza automaticamente `retroarch/manifest.server` quando aplicável.
    """
    if not settings.ALLOW_RESTORE:
        raise PermissionError(
            "Restauração direta está desativada (ALLOW_RESTORE=False)."
        )

    raw_bytes = read_version_bytes(version)
    if raw_bytes is None:
        raise FileNotFoundError(
            f"Arquivo fonte da versão {version.short_hash} não encontrado."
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

    prev_mtime = target.stat().st_mtime if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=".restore-", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out_fh:
            out_fh.write(raw_bytes)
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

    update_retroarch_manifest(norm_rel, data)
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
