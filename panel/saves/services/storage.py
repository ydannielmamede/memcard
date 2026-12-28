from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Sum

from saves.models import Game, SaveVersion

STORAGE_SUMMARY_CACHE_TTL_SECONDS = 120


@dataclass
class DirUsage:
    path: str
    exists: bool
    files_count: int
    total_bytes: int


def measure_directory(path: Path) -> DirUsage:
    resolved = path.resolve()
    if not resolved.exists():
        return DirUsage(path=str(resolved), exists=False, files_count=0, total_bytes=0)
    if resolved.is_file():
        try:
            size = resolved.stat().st_size
        except OSError:
            size = 0
        return DirUsage(path=str(resolved), exists=True, files_count=1, total_bytes=size)

    files_count = 0
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(resolved):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fname in filenames:
            if fname.startswith("."):
                continue
            full = Path(dirpath) / fname
            if full.is_symlink():
                continue
            try:
                total_bytes += full.stat().st_size
                files_count += 1
            except OSError:
                continue
    return DirUsage(
        path=str(resolved),
        exists=True,
        files_count=files_count,
        total_bytes=total_bytes,
    )


def get_disk_usage(path: Path) -> dict[str, int | float] | None:
    target = path if path.exists() else path.parent
    try:
        du = shutil.disk_usage(target)
    except OSError:
        return None
    used_pct = round((du.used / du.total) * 100, 1) if du.total else 0.0
    return {
        "total": du.total,
        "used": du.used,
        "free": du.free,
        "used_pct": used_pct,
    }


def _storage_summary_cache_key() -> str:
    return (
        f"memcard:storage_summary:"
        f"{settings.SAVES_ROOT}:{settings.SNAPSHOT_ARCHIVE_DIR}:{settings.MEDIA_ROOT}:{settings.DB_PATH}"
    )


def invalidate_storage_summary_cache() -> None:
    cache.delete(_storage_summary_cache_key())


def compute_storage_summary(*, use_cache: bool = True) -> dict:
    cache_key = _storage_summary_cache_key()
    if use_cache:
        cached = cache.get(cache_key)
        if isinstance(cached, dict):
            return cached
    saves_usage = measure_directory(Path(settings.SAVES_ROOT))
    snapshots_usage = measure_directory(Path(settings.SNAPSHOT_ARCHIVE_DIR))
    media_usage = measure_directory(Path(settings.MEDIA_ROOT))
    db_usage = measure_directory(Path(settings.DB_PATH))

    top_games = list(
        Game.objects.annotate(
            total_size=Sum("versions__size"),
            version_count=Count("versions", distinct=True),
        )
        .filter(total_size__gt=0)
        .order_by("-total_size", "name")[:12]
    )

    by_platform = list(
        SaveVersion.objects.values("game__platform")
        .annotate(
            total_size=Sum("size"),
            version_count=Count("id"),
            game_count=Count("game_id", distinct=True),
        )
        .order_by("-total_size")
    )

    result = {
        "saves_usage": saves_usage,
        "snapshots_usage": snapshots_usage,
        "media_usage": media_usage,
        "db_usage": db_usage,
        "saves_disk": get_disk_usage(Path(settings.SAVES_ROOT)),
        "data_disk": get_disk_usage(Path(settings.DATA_DIR)),
        "top_games": top_games,
        "by_platform": by_platform,
    }
    cache.set(cache_key, result, timeout=STORAGE_SUMMARY_CACHE_TTL_SECONDS)
    return result
