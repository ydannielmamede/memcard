from django.urls import path

from . import views

app_name = "saves"

urlpatterns = [
    path("healthz/", views.healthz, name="healthz"),
    path("accounts/2fa/", views.totp_verify, name="totp_verify"),
    path("manifest.webmanifest", views.pwa_manifest, name="pwa_manifest"),
    path("sw.js", views.pwa_service_worker, name="pwa_service_worker"),
    path("api/scan/", views.api_trigger_scan, name="api_trigger_scan"),
    path("api/quick-search/", views.api_quick_search, name="api_quick_search"),
    path("", views.dashboard, name="dashboard"),
    path("activity/", views.activity_feed, name="activity_feed"),
    path("export/zip/", views.export_saves_zip, name="export_saves_zip"),
    path("scan/", views.trigger_scan, name="trigger_scan"),
    path("scans/status/", views.scan_status, name="scan_status"),
    path("games/bulk/", views.games_bulk_action, name="games_bulk_action"),
    path("games/<int:game_id>/", views.game_detail, name="game_detail"),
    path(
        "games/<int:game_id>/favorite/",
        views.game_toggle_favorite,
        name="game_toggle_favorite",
    ),
    path(
        "games/<int:game_id>/retention/",
        views.game_set_retention,
        name="game_set_retention",
    ),
    path(
        "games/<int:game_id>/jksv-profile/",
        views.game_set_jksv_profile,
        name="game_set_jksv_profile",
    ),
    path(
        "games/<int:game_id>/jksv-profile/status/",
        views.game_jksv_profile_status,
        name="game_jksv_profile_status",
    ),
    path("games/<int:game_id>/rename/", views.game_rename, name="game_rename"),
    path("games/<int:game_id>/merge/", views.game_merge, name="game_merge"),
    path(
        "games/<int:game_id>/upload-save/",
        views.game_upload_save,
        name="game_upload_save",
    ),
    path(
        "games/<int:game_id>/download-zip/",
        views.game_download_zip,
        name="game_download_zip",
    ),
    path("games/<int:game_id>/cover/", views.game_cover, name="game_cover"),
    path(
        "games/<int:game_id>/fetch-cover/",
        views.game_fetch_cover,
        name="game_fetch_cover",
    ),
    path(
        "games/<int:game_id>/covers/search/",
        views.game_cover_search,
        name="game_cover_search",
    ),
    path(
        "games/<int:game_id>/covers/select/",
        views.game_cover_select,
        name="game_cover_select",
    ),
    path(
        "games/<int:game_id>/covers/upload/",
        views.game_cover_upload,
        name="game_cover_upload",
    ),
    path(
        "versions/<int:version_id>/download/",
        views.version_download,
        name="version_download",
    ),
    path(
        "versions/<int:version_id>/screenshot/",
        views.version_screenshot,
        name="version_screenshot",
    ),
    path(
        "versions/<int:version_id>/restore/",
        views.version_restore,
        name="version_restore",
    ),
    path(
        "versions/<int:version_id>/device/",
        views.version_set_device,
        name="version_set_device",
    ),
    path(
        "versions/<int:version_id>/pin/",
        views.version_update_pin,
        name="version_update_pin",
    ),
    path(
        "versions/<int:version_id>/inspect-zip/",
        views.version_inspect_zip,
        name="version_inspect_zip",
    ),
    path(
        "versions/diff-zip/",
        views.version_diff_zip,
        name="version_diff_zip",
    ),
    path(
        "versions/<int:version_id>/convert/",
        views.version_convert_download,
        name="version_convert_download",
    ),
    path(
        "tools/convert/",
        views.tools_convert_upload,
        name="tools_convert_upload",
    ),
    path("conflicts/", views.conflict_list, name="conflict_list"),
    path(
        "conflicts/bulk-resolve/",
        views.conflicts_bulk_resolve,
        name="conflicts_bulk_resolve",
    ),
    path(
        "conflicts/<int:conflict_id>/",
        views.conflict_detail,
        name="conflict_detail",
    ),
    path(
        "conflicts/<int:conflict_id>/download-all/",
        views.conflict_download_bundle,
        name="conflict_download_bundle",
    ),
    path(
        "conflicts/<int:conflict_id>/resolve/",
        views.conflict_resolve,
        name="conflict_resolve",
    ),
    path("scans/", views.scan_history, name="scan_history"),
    path("settings/", views.settings_hub, name="settings_hub"),
    path("settings/ignore-rules/add/", views.ignore_rule_add, name="ignore_rule_add"),
    path(
        "settings/ignore-rules/<int:rule_id>/toggle/",
        views.ignore_rule_toggle,
        name="ignore_rule_toggle",
    ),
    path(
        "settings/ignore-rules/<int:rule_id>/delete/",
        views.ignore_rule_delete,
        name="ignore_rule_delete",
    ),
    path(
        "settings/cleanup-ignored/",
        views.cleanup_ignored,
        name="cleanup_ignored",
    ),
    path("settings/serials/add/", views.title_serial_add, name="title_serial_add"),
    path(
        "settings/serials/import/",
        views.title_serial_import,
        name="title_serial_import",
    ),
    path(
        "settings/serials/<int:serial_id>/delete/",
        views.title_serial_delete,
        name="title_serial_delete",
    ),
    path(
        "settings/reprocess-serials/",
        views.reprocess_serials,
        name="reprocess_serials",
    ),
    path(
        "settings/test-notification/",
        views.test_notification,
        name="test_notification",
    ),
    path("devices/", views.device_list, name="device_list"),
    path("devices/create/", views.device_create, name="device_create"),
    path("devices/<int:device_id>/update/", views.device_update, name="device_update"),
    path("devices/<int:device_id>/delete/", views.device_delete, name="device_delete"),
    path(
        "devices/<int:device_id>/webdav/",
        views.device_webdav_upsert,
        name="device_webdav_upsert",
    ),
    path(
        "devices/<int:device_id>/webdav/revoke/",
        views.device_webdav_revoke,
        name="device_webdav_revoke",
    ),
    path(
        "devices/webdav/upsert/",
        views.webdav_user_upsert,
        name="webdav_user_upsert",
    ),
    path(
        "devices/webdav/delete/",
        views.webdav_user_delete,
        name="webdav_user_delete",
    ),
    path("security/", views.security_hub, name="security_hub"),
    path("security/totp/setup/", views.totp_setup, name="totp_setup"),
    path("security/totp/enable/", views.totp_enable, name="totp_enable"),
    path("security/totp/disable/", views.totp_disable, name="totp_disable"),
    path("security/tokens/create/", views.api_token_create, name="api_token_create"),
    path(
        "security/tokens/<int:token_id>/revoke/",
        views.api_token_revoke,
        name="api_token_revoke",
    ),
    path("security/users/create/", views.panel_user_create, name="panel_user_create"),
    path(
        "security/users/<int:user_id>/role/",
        views.panel_user_set_role,
        name="panel_user_set_role",
    ),
    path(
        "security/users/<int:user_id>/delete/",
        views.panel_user_delete,
        name="panel_user_delete",
    ),
    path(
        "security/reencrypt-secrets/",
        views.security_reencrypt_secrets,
        name="security_reencrypt_secrets",
    ),
    path("storage/", views.storage_dashboard, name="storage_dashboard"),
    path("storage/prune/", views.storage_prune, name="storage_prune"),
    path(
        "storage/compress-snapshots/",
        views.storage_compress_snapshots,
        name="storage_compress_snapshots",
    ),
    path("connect/", views.connect_hub, name="connect_hub"),
    path(
        "connect/agent/switch-pc-sync.py",
        views.connect_switch_sync_agent,
        name="connect_switch_sync_agent",
    ),
    path(
        "connect/reveal-password/",
        views.connect_reveal_password,
        name="connect_reveal_password",
    ),
    path(
        "connect/download/<str:artifact>/",
        views.connect_download,
        name="connect_download",
    ),
    path(
        "connect/test-webdav/",
        views.connect_test_webdav,
        name="connect_test_webdav",
    ),
    path(
        "connect/create-folders/",
        views.connect_create_folders,
        name="connect_create_folders",
    ),
    path(
        "connect/switch-sync/save/",
        views.connect_save_switch_sync,
        name="connect_save_switch_sync",
    ),
    path(
        "connect/switch-sync/remote-scan/",
        views.connect_trigger_remote_scan,
        name="connect_trigger_remote_scan",
    ),
]
