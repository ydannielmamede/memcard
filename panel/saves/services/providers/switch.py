"""Nintendo Switch sync agent payload, installers and conflict publishing."""

from saves.services.providers_legacy import (
    load_saved_switch_sync_payload,
    load_switch_pc_sync_script,
    publish_switch_conflict_resolution,
    render_jksv_pc_rclone_cmd,
    render_switch_sync_all_in_one_installer,
    render_switch_sync_android_installer,
    render_switch_sync_json,
    render_switch_sync_launch_options,
    render_switch_sync_macos_installer,
    render_switch_sync_systemd_install_cmd,
    render_switch_sync_systemd_service,
    render_switch_sync_systemd_timer,
    render_switch_sync_windows_installer,
    save_switch_sync_payload,
)

__all__ = [
    "load_saved_switch_sync_payload",
    "load_switch_pc_sync_script",
    "publish_switch_conflict_resolution",
    "render_jksv_pc_rclone_cmd",
    "render_switch_sync_all_in_one_installer",
    "render_switch_sync_android_installer",
    "render_switch_sync_json",
    "render_switch_sync_launch_options",
    "render_switch_sync_macos_installer",
    "render_switch_sync_systemd_install_cmd",
    "render_switch_sync_systemd_service",
    "render_switch_sync_systemd_timer",
    "render_switch_sync_windows_installer",
    "save_switch_sync_payload",
]
