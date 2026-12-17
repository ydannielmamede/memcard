"""Storage, backup, verification and retention views."""

from saves.views_legacy import (
    backup_hub,
    storage_compress_snapshots,
    storage_dashboard,
    storage_prune,
    storage_run_backup,
    storage_verify_snapshots,
)

__all__ = [
    "backup_hub",
    "storage_compress_snapshots",
    "storage_dashboard",
    "storage_prune",
    "storage_run_backup",
    "storage_verify_snapshots",
]
