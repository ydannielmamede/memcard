from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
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


def select_versions_to_keep_gfs(
    versions_desc: list[SaveVersion],
    *,
    recent_keep: int,
    daily_days: int = 14,
    weekly_weeks: int = 12,
    now: datetime | None = None,
) -> set[int]:
    """Seleciona IDs a preservar segundo política GFS (Grandfather-Father-Son).

    - Mantém as `recent_keep` versões mais recentes.
    - Mantém 1 versão por dia nos últimos `daily_days` dias.
    - Mantém 1 versão por semana ISO nas últimas `weekly_weeks` semanas.
    """
    if not versions_desc:
        return set()
    ref_now = now or timezone.now()
    daily_cutoff = ref_now - timedelta(days=max(0, daily_days))
    weekly_cutoff = ref_now - timedelta(weeks=max(0, weekly_weeks))

    kept_ids: set[int] = set()
    seen_days: set[tuple[int, int, int]] = set()
    seen_weeks: set[tuple[int, int]] = set()

    for idx, ver in enumerate(versions_desc):
        ts = ver.modified_at or ver.detected_at or ref_now
        day_key = (ts.year, ts.month, ts.day)
        iso = ts.isocalendar()
        week_key = (iso[0], iso[1])

        if idx < recent_keep:
            kept_ids.add(ver.pk)
            seen_days.add(day_key)
            seen_weeks.add(week_key)
            continue

        if daily_days > 0 and ts >= daily_cutoff and day_key not in seen_days:
            kept_ids.add(ver.pk)
            seen_days.add(day_key)
            seen_weeks.add(week_key)
            continue

        if weekly_weeks > 0 and ts >= weekly_cutoff and week_key not in seen_weeks:
            kept_ids.add(ver.pk)
            seen_weeks.add(week_key)
            continue

    return kept_ids


def prune_old_versions(
    *,
    keep_saves: int | None = None,
    keep_states: int | None = None,
    keep_other: int | None = None,
    policy: str | None = None,
    daily_days: int | None = None,
    weekly_weeks: int | None = None,
    dry_run: bool = False,
    gc_orphans: bool = False,
) -> PruneReport:
    """Remove snapshots antigos além do limite de retenção (linear ou GFS + override por jogo).

    - Nunca apaga arquivos em `/saves` (apenas snapshots arquivados do painel).
    - Nunca poda versões fixadas (`pinned=True`) ou associadas a um conflito ainda aberto.
    - Só apaga o arquivo físico do snapshot se nenhuma outra versão ativa referenciar o mesmo SHA-256.
    """
    active_policy = (
        (policy or str(get_setting("RETENTION_POLICY", "gfs") or "gfs"))
        .strip()
        .lower()
    )
    if active_policy not in {"gfs", "linear"}:
        active_policy = "gfs"

    gfs_daily = (
        daily_days
        if daily_days is not None
        else int(get_setting("RETENTION_GFS_DAILY_DAYS", 14))
    )
    gfs_weekly = (
        weekly_weeks
        if weekly_weeks is not None
        else int(get_setting("RETENTION_GFS_WEEKLY_WEEKS", 12))
    )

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

    now = timezone.now()
    candidate_prune: list[SaveVersion] = []
    for rel_path, kind in paths:
        versions = list(
            SaveVersion.objects.filter(
                relative_path=rel_path,
                kind=kind,
                pruned_at__isnull=True,
            )
            .exclude(archived_path="")
            .select_related("game")
            .order_by("-modified_at", "-detected_at")
        )
        if not versions:
            continue

        game_override = versions[0].game.retention_keep_override if versions[0].game_id else None
        keep_n = (
            int(game_override)
            if game_override is not None and int(game_override) > 0
            else limits.get(kind, default_keep)
        )
        if keep_n <= 0:
            continue

        if active_policy == "gfs" and kind != SaveVersion.Kind.STATE:
            kept_ids = select_versions_to_keep_gfs(
                versions,
                recent_keep=keep_n,
                daily_days=gfs_daily,
                weekly_weeks=gfs_weekly,
                now=now,
            )
            for ver in versions:
                if ver.pk in kept_ids or ver.pk in protected_ids:
                    continue
                candidate_prune.append(ver)
        else:
            for ver in versions[keep_n:]:
                if ver.pk in protected_ids:
                    continue
                candidate_prune.append(ver)

    if candidate_prune:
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
