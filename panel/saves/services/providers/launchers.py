"""Desktop/launcher and standalone install renderers."""

from saves.services.providers_legacy import (
    render_pc_sync_launch_options,
    render_standalone_rclone_cmd,
    render_switch_sync_launch_options,
)

__all__ = [
    "render_pc_sync_launch_options",
    "render_standalone_rclone_cmd",
    "render_switch_sync_launch_options",
]
