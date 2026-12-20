"""Storage, backup, verification and retention views."""

from saves.views_legacy import (
    backup_download_full_zip,
    backup_download_pc_script,
    backup_hub,
    backup_inspect_remote,
    backup_test_dest,
    backup_verify_now,
    storage_compress_snapshots,
    storage_dashboard,
    storage_prune,
    storage_run_backup,
    storage_verify_snapshots,
)

__all__ = [
    "backup_download_full_zip",
    "backup_download_pc_script",
    "backup_hub",
    "backup_inspect_remote",
    "backup_test_dest",
    "backup_verify_now",
    "storage_compress_snapshots",
    "storage_dashboard",
    "storage_prune",
    "storage_run_backup",
    "storage_verify_snapshots",
]
