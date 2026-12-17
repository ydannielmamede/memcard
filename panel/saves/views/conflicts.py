"""Conflict discovery, preview, resolution and batch views."""

from saves.views_legacy import (
    conflict_detail,
    conflict_download_bundle,
    conflict_list,
    conflict_resolve,
    conflicts_bulk_resolve,
)

__all__ = [
    "conflict_detail",
    "conflict_download_bundle",
    "conflict_list",
    "conflict_resolve",
    "conflicts_bulk_resolve",
]
