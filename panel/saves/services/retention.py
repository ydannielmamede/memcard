from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from saves.models import Conflict, SaveVersion
from saves.services.runtime_settings import get_setting


@dataclass
class GcReport:
    blobs_scanned: int = 0
    blobs_deleted: int = 0
    bytes_freed: int = 0
    empty_dirs_removed: int = 0


@dataclass
class PruneReport:
    versions_pruned: int = 0
    blobs_deleted: int = 0
    bytes_freed: int = 0
    orphan_blobs_deleted: int = 0
    orphan_bytes_freed: int = 0


def gc_orphan_snapshots(*, dry_run: bool = False) -> GcReport:
    """Remove blobs físicos em SNAPSHOT_ARCHIVE_DIR sem nenhuma SaveVersion apontando para eles.

    Útil após migrations de limpeza (ex.: 0003/0005) ou deleções manuais no banco.
    Ignora arquivos temporários ocultos (`.snap-*`) que podem estar em escrita.
    """
    report = GcReport()
    archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR).resolve()
    if not archive_root.is_dir():
        return report

    referenced = {
        rel.replace("\\", "/").lstrip("/")
        for rel in SaveVersion.objects.exclude(archived_path="").values_list(
            "archived_path", flat=True
        )
        if rel
    }
    referenced.update(
        rel.replace("\\", "/").lstrip("/")
        for rel in SaveVersion.objects.exclude(screenshot_path="").values_list(
            "screenshot_path", flat=True
        )
        if rel
    )

    for dirpath, dirnames, filenames in os.walk(archive_root, topdown=False):
        current_dir = Path(dirpath)
        for fname in filenames:
            if fname.startswith("."):
                continue
            full_path = current_dir / fname
            if not full_path.is_file() or full_path.is_symlink():
                continue
            rel_posix = full_path.relative_to(archive_root).as_posix()
            report.blobs_scanned += 1
            if rel_posix in referenced:
                continue
            try:
                size = full_path.stat().st_size
            except OSError:
                continue
            report.blobs_deleted += 1
            report.bytes_freed += size
            if not dry_run:
                full_path.unlink(missing_ok=True)

        # Limpa subdiretórios hex vazios
        if current_dir != archive_root:
            try:
                if not any(current_dir.iterdir()):
                    report.empty_dirs_removed += 1
                    if not dry_run:
                        current_dir.rmdir()
            except OSError:
                pass

    return report


def prune_old_versions(
    *,
    keep_saves: int | None = None,
    keep_states: int | None = None,
    keep_other: int | None = None,
    dry_run: bool = False,
    gc_orphans: bool = False,
) -> PruneReport:
    """Remove snapshots antigos além do limite de retenção (Fase 9).

    - Nunca apaga arquivos em `/saves` (apenas snapshots arquivados do painel).
    - Nunca poda versões associadas a um conflito ainda aberto.
    - Só apaga o arquivo físico do snapshot se nenhuma outra versão ativa referenciar o mesmo SHA-256.
    """
    limits = {
        SaveVersion.Kind.SRM: keep_saves
        if keep_saves is not None
        else int(get_setting("RETENTION_KEEP_SAVES", 20)),
        SaveVersion.Kind.STATE: keep_states
        if keep_states is not None
        else int(get_setting("RETENTION_KEEP_STATES", 5)),
    }
    default_keep = (
        keep_other
        if keep_other is not None
        else int(get_setting("RETENTION_KEEP_OTHER", 15))
    )

    protected_ids = set(
        Conflict.objects.filter(resolved_at__isnull=True).values_list(
            "versions__id", flat=True
        )
    )
    protected_ids.update(
        SaveVersion.objects.filter(pinned=True).values_list("id", flat=True)
    )

    report = PruneReport()
    paths = (
        SaveVersion.objects.filter(pruned_at__isnull=True)
        .exclude(archived_path="")
        .order_by()
        .values_list("relative_path", "kind")
        .distinct()
    )

    candidate_prune: list[SaveVersion] = []
    for rel_path, kind in paths:
        keep_n = limits.get(kind, default_keep)
        if keep_n <= 0:
            continue
        versions = list(
            SaveVersion.objects.filter(
                relative_path=rel_path,
                kind=kind,
                pruned_at__isnull=True,
            )
            .exclude(archived_path="")
            .order_by("-modified_at", "-detected_at")
        )
        for ver in versions[keep_n:]:
            if ver.pk in protected_ids:
                continue
            candidate_prune.append(ver)

    if candidate_prune:
        now = timezone.now()
        archive_root = Path(settings.SNAPSHOT_ARCHIVE_DIR).resolve()
        pruning_ids = {v.pk for v in candidate_prune}
        touched_blobs = {v.archived_path for v in candidate_prune if v.archived_path}

        report.versions_pruned = len(candidate_prune)
        if not dry_run:
            SaveVersion.objects.filter(pk__in=pruning_ids).update(
                pruned_at=now, archived_path=""
            )

        for blob_rel in touched_blobs:
            still_referenced = (
                SaveVersion.objects.filter(
                    archived_path=blob_rel, pruned_at__isnull=True
                )
                .exclude(pk__in=pruning_ids)
                .exists()
            )
            if still_referenced:
                continue

            blob_path = (archive_root / blob_rel).resolve()
            try:
                blob_path.relative_to(archive_root)
            except ValueError:
                continue

            if blob_path.is_file():
                size = blob_path.stat().st_size
                report.blobs_deleted += 1
                report.bytes_freed += size
                if not dry_run:
                    blob_path.unlink(missing_ok=True)

    if gc_orphans:
        gc_rep = gc_orphan_snapshots(dry_run=dry_run)
        report.orphan_blobs_deleted = gc_rep.blobs_deleted
        report.orphan_bytes_freed = gc_rep.bytes_freed

    return report
