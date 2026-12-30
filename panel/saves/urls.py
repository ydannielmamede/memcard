from django.urls import path

from . import api_save_sets, api_v1, api_v1_writes
from .views import catalog as dashboard_views
from .views import conflicts as conflict_views
from .views import connect as connect_views
from .views import device_pairing as pairing_views
from .views import devices as device_views
from .views import operations as operations_views
from .views import panel_settings as settings_views
from .views import security as security_views
from .views import storage as storage_views
from .views import versions as version_views

app_name = "saves"

SET_PATH = "api/v1/games/<int:game_id>/save-sets/<slug:player>/<slug:profile>/<slug:format_id>/"
REVISION_PATH = SET_PATH + "revisions/<uuid:revision_id>/"

urlpatterns = [
    path(SET_PATH, api_save_sets.save_set, name="api_v1_save_set"),
    path(SET_PATH + "revisions/", api_save_sets.revision_history, name="api_v1_set_history"),
    path(REVISION_PATH, api_save_sets.revision_detail, name="api_v1_set_revision"),
    path(REVISION_PATH + "payload/", api_save_sets.revision_payload, name="api_v1_set_payload"),
    path(REVISION_PATH + "confirm/", api_save_sets.revision_confirm, name="api_v1_set_confirm"),
    path("healthz/", operations_views.healthz, name="healthz"),
    path("operations/", operations_views.operations_dashboard, name="operations_dashboard"),
    path("api/diagnostics/", operations_views.diagnostics_api, name="diagnostics_api"),
    path("metrics", api_v1.metrics_prometheus, name="metrics_prometheus"),
    path("metrics/", api_v1.metrics_prometheus, name="metrics_prometheus_slash"),
    path("accounts/2fa/", security_views.totp_verify, name="totp_verify"),
    path("manifest.webmanifest", operations_views.pwa_manifest, name="pwa_manifest"),
    path("sw.js", operations_views.pwa_service_worker, name="pwa_service_worker"),
    path("api/scan/", operations_views.api_trigger_scan, name="api_trigger_scan"),
    path("api/quick-search/", dashboard_views.api_quick_search, name="api_quick_search"),
    path("api/v1/", api_v1.api_v1_index, name="api_v1_index"),
    path("api/v1/me/", api_v1_writes.api_v1_me, name="api_v1_me"),
    path("api/v1/device-pairings/", pairing_views.device_pairing_start, name="device_pairing_start"),
    path("api/v1/device-pairings/approve/", pairing_views.device_pairing_approve, name="device_pairing_approve"),
    path("api/v1/device-pairings/cancel/", pairing_views.device_pairing_cancel, name="device_pairing_cancel"),
    path("api/v1/device-pairings/poll/", pairing_views.device_pairing_poll, name="device_pairing_poll"),
    path("api/v1/device-pairings/claim/", pairing_views.device_pairing_claim, name="device_pairing_claim"),
    path("api/v1/device-pairings/webdav/", pairing_views.device_pairing_webdav, name="device_pairing_webdav"),
    path("device-pairing/", pairing_views.device_pairing_page, name="device_pairing_page"),
    path("api/v1/games/", api_v1.api_v1_games, name="api_v1_games"),
    path("api/v1/games/index/", api_v1.api_v1_games_index, name="api_v1_games_index"),
    path("api/v1/presets/android/", api_v1.api_v1_android_presets, name="api_v1_android_presets"),
    path("api/v1/releases/", api_v1.api_v1_releases, name="api_v1_releases"),
    path(
        "api/v1/releases/<str:platform>/download/",
        api_v1.api_v1_release_download,
        name="api_v1_release_download",
    ),
    path("api/v1/sgdb/search/", api_v1.api_v1_sgdb_search, name="api_v1_sgdb_search"),
    path(
        "api/v1/sgdb/assets/<int:sgdb_game_id>/",
        api_v1.api_v1_sgdb_assets,
        name="api_v1_sgdb_assets",
    ),
    path(
        "api/v1/games/<int:game_id>/",
        api_v1.api_v1_game_detail,
        name="api_v1_game_detail",
    ),
    path(
        "api/v1/games/<int:game_id>/cover/",
        api_v1_writes.api_v1_game_cover,
        name="api_v1_game_cover",
    ),
    path(
        "api/v1/games/<int:game_id>/banner/",
        api_v1_writes.api_v1_game_banner,
        name="api_v1_game_banner",
    ),
    path(
        "api/v1/games/<int:game_id>/fetch-cover/",
        api_v1_writes.api_v1_game_fetch_cover,
        name="api_v1_game_fetch_cover",
    ),
    path(
        "api/v1/games/<int:game_id>/fetch-banner/",
        api_v1_writes.api_v1_game_fetch_banner,
        name="api_v1_game_fetch_banner",
    ),
    path(
        "api/v1/games/<int:game_id>/favorite/",
        api_v1_writes.api_v1_game_favorite,
        name="api_v1_game_favorite",
    ),
    path(
        "api/v1/games/<int:game_id>/retention/",
        api_v1_writes.api_v1_game_retention,
        name="api_v1_game_retention",
    ),
    path(
        "api/v1/games/<int:game_id>/upload-save/",
        api_v1_writes.api_v1_game_upload_save,
        name="api_v1_game_upload_save",
    ),
    path(
        "api/v1/games/<int:game_id>/delete/",
        api_v1_writes.api_v1_game_delete,
        name="api_v1_game_delete",
    ),
    path(
        "api/v1/versions/<int:version_id>/download/",
        api_v1_writes.api_v1_version_download,
        name="api_v1_version_download",
    ),
    path(
        "api/v1/versions/<int:version_id>/pin/",
        api_v1_writes.api_v1_version_pin,
        name="api_v1_version_pin",
    ),
    path(
        "api/v1/versions/<int:version_id>/restore/",
        api_v1_writes.api_v1_version_restore,
        name="api_v1_version_restore",
    ),
    path(
        "api/v1/versions/<int:version_id>/delete/",
        api_v1_writes.api_v1_version_delete,
        name="api_v1_version_delete",
    ),
    path("api/v1/conflicts/", api_v1.api_v1_conflicts, name="api_v1_conflicts"),
    path(
        "api/v1/conflicts/<int:conflict_id>/",
        api_v1_writes.api_v1_conflict_detail,
        name="api_v1_conflict_detail",
    ),
    path(
        "api/v1/conflicts/<int:conflict_id>/resolve/",
        api_v1_writes.api_v1_conflict_resolve,
        name="api_v1_conflict_resolve",
    ),
    path(
        "api/v1/conflicts/<int:conflict_id>/confirm-convergence/",
        api_v1_writes.api_v1_conflict_confirm_convergence,
        name="api_v1_conflict_confirm_convergence",
    ),
    path(
        "api/v1/conflicts/<int:conflict_id>/undo/",
        api_v1_writes.api_v1_conflict_undo,
        name="api_v1_conflict_undo",
    ),
    path(
        "api/v1/games/<int:game_id>/conflict-policy/",
        api_v1_writes.api_v1_game_conflict_policy,
        name="api_v1_game_conflict_policy",
    ),
    path("api/v1/diagnostics/", api_v1.api_v1_diagnostics, name="api_v1_diagnostics"),
    path("api/v1/storage/", api_v1.api_v1_storage, name="api_v1_storage"),
    path(
        "api/v1/storage/prune/",
        api_v1_writes.api_v1_storage_prune,
        name="api_v1_storage_prune",
    ),
    path("api/v1/agents/", api_v1.api_v1_agents, name="api_v1_agents"),
    path("api/v1/jobs/", api_v1.api_v1_jobs, name="api_v1_jobs"),
    path("api/v1/devices/", api_v1_writes.api_v1_devices, name="api_v1_devices"),
    path(
        "api/v1/devices/<int:device_id>/revoke/",
        api_v1_writes.api_v1_device_revoke,
        name="api_v1_device_revoke",
    ),
    path("api/v1/tokens/", api_v1_writes.api_v1_tokens, name="api_v1_tokens"),
    path(
        "api/v1/tokens/<int:token_id>/revoke/",
        api_v1_writes.api_v1_token_revoke,
        name="api_v1_token_revoke",
    ),
    path(
        "api/v1/settings/shared/",
        api_v1_writes.api_v1_shared_settings,
        name="api_v1_shared_settings",
    ),
    path("api/v1/audit/", api_v1_writes.api_v1_audit, name="api_v1_audit"),
    path("", dashboard_views.dashboard, name="dashboard"),
    path("activity/", operations_views.activity_feed, name="activity_feed"),
    path("export/zip/", version_views.export_saves_zip, name="export_saves_zip"),
    path("scan/", operations_views.trigger_scan, name="trigger_scan"),
    path("scans/status/", operations_views.scan_status, name="scan_status"),
    path("scans/jobs/", operations_views.jobs_status, name="jobs_status"),
    path("games/bulk/", dashboard_views.games_bulk_action, name="games_bulk_action"),
    path("games/<int:game_id>/", dashboard_views.game_detail, name="game_detail"),
    path(
        "games/<int:game_id>/favorite/",
        dashboard_views.game_toggle_favorite,
        name="game_toggle_favorite",
    ),
    path(
        "games/<int:game_id>/retention/",
        dashboard_views.game_set_retention,
        name="game_set_retention",
    ),
    path("games/<int:game_id>/rename/", dashboard_views.game_rename, name="game_rename"),
    path("games/<int:game_id>/merge/", dashboard_views.game_merge, name="game_merge"),
    path(
        "games/<int:game_id>/banner/",
        dashboard_views.game_banner,
        name="game_banner",
    ),
    path(
        "games/<int:game_id>/fetch-banner/",
        dashboard_views.game_fetch_banner,
        name="game_fetch_banner",
    ),
    path(
        "games/<int:game_id>/upload-save/",
        version_views.game_upload_save,
        name="game_upload_save",
    ),
    path(
        "games/<int:game_id>/download-zip/",
        version_views.game_download_zip,
        name="game_download_zip",
    ),
    path("games/<int:game_id>/cover/", dashboard_views.game_cover, name="game_cover"),
    path(
        "games/<int:game_id>/fetch-cover/",
        dashboard_views.game_fetch_cover,
        name="game_fetch_cover",
    ),
    path(
        "games/<int:game_id>/covers/search/",
        dashboard_views.game_cover_search,
        name="game_cover_search",
    ),
    path(
        "games/<int:game_id>/covers/select/",
        dashboard_views.game_cover_select,
        name="game_cover_select",
    ),
    path(
        "games/<int:game_id>/covers/upload/",
        dashboard_views.game_cover_upload,
        name="game_cover_upload",
    ),
    path(
        "versions/<int:version_id>/download/",
        version_views.version_download,
        name="version_download",
    ),
    path(
        "versions/<int:version_id>/screenshot/",
        version_views.version_screenshot,
        name="version_screenshot",
    ),
    path(
        "versions/<int:version_id>/restore/",
        version_views.version_restore,
        name="version_restore",
    ),
    path(
        "versions/<int:version_id>/device/",
        version_views.version_set_device,
        name="version_set_device",
    ),
    path(
        "versions/<int:version_id>/pin/",
        version_views.version_update_pin,
        name="version_update_pin",
    ),
    path(
        "versions/<int:version_id>/inspect-zip/",
        version_views.version_inspect_zip,
        name="version_inspect_zip",
    ),
    path(
        "versions/diff-zip/",
        version_views.version_diff_zip,
        name="version_diff_zip",
    ),
    path(
        "versions/<int:version_id>/convert/",
        version_views.version_convert_download,
        name="version_convert_download",
    ),
    path(
        "tools/convert/",
        version_views.tools_convert_upload,
        name="tools_convert_upload",
    ),
    path("conflicts/", conflict_views.conflict_list, name="conflict_list"),
    path(
        "conflicts/bulk-resolve/",
        conflict_views.conflicts_bulk_resolve,
        name="conflicts_bulk_resolve",
    ),
    path(
        "conflicts/<int:conflict_id>/",
        conflict_views.conflict_detail,
        name="conflict_detail",
    ),
    path(
        "conflicts/<int:conflict_id>/download-all/",
        conflict_views.conflict_download_bundle,
        name="conflict_download_bundle",
    ),
    path(
        "conflicts/<int:conflict_id>/resolve/",
        conflict_views.conflict_resolve,
        name="conflict_resolve",
    ),
    path("scans/", operations_views.scan_history, name="scan_history"),
    path("settings/updates/", operations_views.updates_hub, name="updates_hub"),
    path("settings/", settings_views.settings_hub, name="settings_hub"),
    path("settings/ignore-rules/add/", settings_views.ignore_rule_add, name="ignore_rule_add"),
    path(
        "settings/ignore-rules/<int:rule_id>/toggle/",
        settings_views.ignore_rule_toggle,
        name="ignore_rule_toggle",
    ),
    path(
        "settings/ignore-rules/<int:rule_id>/delete/",
        settings_views.ignore_rule_delete,
        name="ignore_rule_delete",
    ),
    path(
        "settings/cleanup-ignored/",
        settings_views.cleanup_ignored,
        name="cleanup_ignored",
    ),
    path("settings/serials/add/", settings_views.title_serial_add, name="title_serial_add"),
    path(
        "settings/serials/import/",
        settings_views.title_serial_import,
        name="title_serial_import",
    ),
    path(
        "settings/serials/<int:serial_id>/delete/",
        settings_views.title_serial_delete,
        name="title_serial_delete",
    ),
    path(
        "settings/reprocess-serials/",
        settings_views.reprocess_serials,
        name="reprocess_serials",
    ),
    path(
        "settings/test-notification/",
        settings_views.test_notification,
        name="test_notification",
    ),
    path("devices/", device_views.device_list, name="device_list"),
    path("devices/create/", device_views.device_create, name="device_create"),
    path("devices/<int:device_id>/update/", device_views.device_update, name="device_update"),
    path("devices/<int:device_id>/delete/", device_views.device_delete, name="device_delete"),
    path(
        "devices/<int:device_id>/revoke/",
        device_views.device_revoke_access,
        name="device_revoke_access",
    ),
    path(
        "devices/<int:device_id>/webdav/",
        device_views.device_webdav_upsert,
        name="device_webdav_upsert",
    ),
    path(
        "devices/<int:device_id>/webdav/revoke/",
        device_views.device_webdav_revoke,
        name="device_webdav_revoke",
    ),
    path(
        "devices/webdav/upsert/",
        device_views.webdav_user_upsert,
        name="webdav_user_upsert",
    ),
    path(
        "devices/webdav/delete/",
        device_views.webdav_user_delete,
        name="webdav_user_delete",
    ),
    path("security/", security_views.security_hub, name="security_hub"),
    path("security/totp/setup/", security_views.totp_setup, name="totp_setup"),
    path("security/totp/enable/", security_views.totp_enable, name="totp_enable"),
    path("security/totp/disable/", security_views.totp_disable, name="totp_disable"),
    path("security/tokens/create/", security_views.api_token_create, name="api_token_create"),
    path(
        "security/tokens/<int:token_id>/revoke/",
        security_views.api_token_revoke,
        name="api_token_revoke",
    ),
    path("security/users/create/", security_views.panel_user_create, name="panel_user_create"),
    path(
        "security/users/<int:user_id>/role/",
        security_views.panel_user_set_role,
        name="panel_user_set_role",
    ),
    path(
        "security/users/<int:user_id>/delete/",
        security_views.panel_user_delete,
        name="panel_user_delete",
    ),
    path(
        "security/reencrypt-secrets/",
        security_views.security_reencrypt_secrets,
        name="security_reencrypt_secrets",
    ),
    path("backup/", storage_views.backup_hub, name="backup_hub"),
    path("backup/test/", storage_views.backup_test_dest, name="backup_test_dest"),
    path("backup/inspect/", storage_views.backup_inspect_remote, name="backup_inspect_remote"),
    path("backup/verify/", storage_views.backup_verify_now, name="backup_verify_now"),
    path("backup/download-full/", storage_views.backup_download_full_zip, name="backup_download_full_zip"),
    path("backup/pc-script/", storage_views.backup_download_pc_script, name="backup_download_pc_script"),
    path("storage/", storage_views.storage_dashboard, name="storage_dashboard"),
    path("storage/prune/", storage_views.storage_prune, name="storage_prune"),
    path(
        "storage/compress-snapshots/",
        storage_views.storage_compress_snapshots,
        name="storage_compress_snapshots",
    ),
    path(
        "storage/verify-snapshots/",
        storage_views.storage_verify_snapshots,
        name="storage_verify_snapshots",
    ),
    path(
        "storage/run-backup/",
        storage_views.storage_run_backup,
        name="storage_run_backup",
    ),
    path("connect/", connect_views.connect_hub, name="connect_hub"),
    path(
        "connect/desktop-deep-link/",
        pairing_views.connect_desktop_deep_link,
        name="connect_desktop_deep_link",
    ),
    path(
        "connect/download-app/<str:platform>/",
        connect_views.connect_download_app,
        name="connect_download_app",
    ),
    path(
        "connect/agent/switch-pc-sync.py",
        connect_views.connect_switch_sync_agent,
        name="connect_switch_sync_agent",
    ),
    path(
        "connect/agent/pc-save-sync.py",
        connect_views.connect_pc_save_sync_agent,
        name="connect_pc_save_sync_agent",
    ),
    path(
        "connect/reveal-password/",
        connect_views.connect_reveal_password,
        name="connect_reveal_password",
    ),
    path(
        "connect/download/<str:artifact>/",
        connect_views.connect_download,
        name="connect_download",
    ),
    path(
        "connect/test-webdav/",
        connect_views.connect_test_webdav,
        name="connect_test_webdav",
    ),
    path(
        "connect/create-folders/",
        connect_views.connect_create_folders,
        name="connect_create_folders",
    ),
    path(
        "connect/switch-sync/save/",
        connect_views.connect_save_switch_sync,
        name="connect_save_switch_sync",
    ),
    path(
        "connect/switch-sync/remote-scan/",
        connect_views.connect_trigger_remote_scan,
        name="connect_trigger_remote_scan",
    ),
]
