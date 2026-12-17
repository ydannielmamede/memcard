"""Client telemetry and remote scan status providers."""

from saves.services.providers_legacy import (
    build_steam_cloud_game_map,
    get_switch_pc_sync_agent_info,
    read_all_client_statuses,
    read_pc_sync_status,
    trigger_remote_switch_scan,
)

__all__ = [
    "build_steam_cloud_game_map",
    "get_switch_pc_sync_agent_info",
    "read_all_client_statuses",
    "read_pc_sync_status",
    "trigger_remote_switch_scan",
]
