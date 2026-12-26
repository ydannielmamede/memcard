"""Client connection, presets and agent distribution views."""

from saves.views_legacy import (
    connect_create_folders,
    connect_download,
    connect_download_app,
    connect_hub,
    connect_pc_save_sync_agent,
    connect_reveal_password,
    connect_save_switch_sync,
    connect_switch_sync_agent,
    connect_test_webdav,
    connect_trigger_remote_scan,
)

__all__ = [
    "connect_create_folders",
    "connect_download",
    "connect_download_app",
    "connect_hub",
    "connect_pc_save_sync_agent",
    "connect_reveal_password",
    "connect_save_switch_sync",
    "connect_switch_sync_agent",
    "connect_test_webdav",
    "connect_trigger_remote_scan",
]
