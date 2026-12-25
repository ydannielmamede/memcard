"""Device and WebDAV credential views."""

from saves.views_legacy import (
    device_create,
    device_delete,
    device_list,
    device_revoke_access,
    device_update,
    device_webdav_revoke,
    device_webdav_upsert,
    webdav_user_delete,
    webdav_user_upsert,
)

__all__ = [
    "device_create",
    "device_delete",
    "device_list",
    "device_revoke_access",
    "device_update",
    "device_webdav_revoke",
    "device_webdav_upsert",
    "webdav_user_delete",
    "webdav_user_upsert",
]
