"""WebDAV presets and RetroArch/rclone rendering helpers."""

from saves.services.providers_legacy import (
    DEFAULT_WEBDAV_USER,
    PASSWORD_PLACEHOLDER,
    build_webdav_presets,
    normalize_origin,
    render_curl_test_cmd,
    render_retroarch_cfg,
    render_standalone_rclone_cmd,
)

__all__ = [
    "DEFAULT_WEBDAV_USER",
    "PASSWORD_PLACEHOLDER",
    "build_webdav_presets",
    "normalize_origin",
    "render_curl_test_cmd",
    "render_retroarch_cfg",
    "render_standalone_rclone_cmd",
]
