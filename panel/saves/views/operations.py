"""Operational health, diagnostics and activity views."""

from saves.views_legacy import (
    activity_feed,
    api_trigger_scan,
    diagnostics_api,
    healthz,
    jobs_status,
    operations_dashboard,
    pwa_manifest,
    pwa_service_worker,
    scan_history,
    scan_status,
    trigger_scan,
    updates_hub,
)

__all__ = [
    "activity_feed",
    "api_trigger_scan",
    "diagnostics_api",
    "healthz",
    "jobs_status",
    "operations_dashboard",
    "pwa_manifest",
    "pwa_service_worker",
    "scan_history",
    "scan_status",
    "trigger_scan",
    "updates_hub",
]
