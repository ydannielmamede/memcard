use serde::{Deserialize, Serialize};

pub const CREDENTIAL_REF_MEMCARD_TOKEN: &str = "memcard-server-token";
pub const CREDENTIAL_REF_WEBDAV_PASSWORD: &str = "webdav-password";
pub const CREDENTIAL_REF_SGDB_API_KEY: &str = "sgdb-api-key";

pub const AUTOMATION_SAVE_MONITORING: &str = "save_monitoring";
pub const AUTOMATION_PERIODIC_DISCOVERY: &str = "periodic_discovery";
pub const AUTOMATION_AGENT_AUTO_UPDATE: &str = "agent_auto_update";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AppSettingsDto {
    pub theme: String,
    pub compact: bool,
    pub allow_insecure_local_http: bool,
    #[serde(default)]
    pub telemetry_opt_in: bool,
    #[serde(default = "default_true")]
    pub minimize_to_tray: bool,
    #[serde(default = "default_true")]
    pub notify_on_game_sync: bool,
    #[serde(default = "default_true")]
    pub detect_games_outside_wrapper: bool,
    #[serde(default = "default_true")]
    pub auto_check_updates: bool,
    #[serde(default)]
    pub auto_import_detected_games: bool,
    #[serde(default = "default_true")]
    pub auto_sync_desktop_launchers: bool,
    #[serde(default = "default_true")]
    pub create_desktop_icons_on_desktop: bool,
    #[serde(default = "default_true")]
    pub clean_orphan_desktop_launchers: bool,
}

impl Default for AppSettingsDto {
    fn default() -> Self {
        Self {
            theme: "system".to_string(),
            compact: false,
            allow_insecure_local_http: false,
            telemetry_opt_in: false,
            minimize_to_tray: true,
            notify_on_game_sync: true,
            detect_games_outside_wrapper: true,
            auto_check_updates: true,
            auto_import_detected_games: false,
            auto_sync_desktop_launchers: true,
            create_desktop_icons_on_desktop: true,
            clean_orphan_desktop_launchers: true,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AutoSyncEventDto {
    pub ts: String,
    pub game: String,
    pub phase: String,
    pub status: String,
    pub origin: String,
    pub message: String,
    #[serde(default)]
    pub duration_ms: u64,
    #[serde(default)]
    pub bytes_transferred: u64,
    #[serde(default)]
    pub last_error: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PendingWrapperOpDto {
    pub game_name: String,
    pub enabled: bool,
    pub requested_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AutoSyncTestResultDto {
    pub ok: bool,
    pub game_name: String,
    pub wrapper_ok: bool,
    pub wrapper_target: String,
    pub tools_ok: bool,
    pub webdav_ok: bool,
    pub notification_ok: bool,
    pub details: Vec<String>,
    pub checked_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DeepLinkPairPayloadDto {
    pub server: String,
    pub code: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AppUpdateStatusDto {
    pub current_version: String,
    pub latest_version: Option<String>,
    pub update_available: bool,
    pub asset_name: Option<String>,
    pub asset_url: Option<String>,
    pub sha256: Option<String>,
    pub size_bytes: u64,
    pub published_at: Option<String>,
    pub can_self_update: bool,
    pub status: String, // "up_to_date" | "available" | "downloaded" | "error" | "unavailable"
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct WatcherControlStatusDto {
    pub state: String,
    pub paused: bool,
    pub paused_until: Option<String>,
    pub pause_during_gameplay: bool,
    pub sync_on_game_close: bool,
    pub queue_len: usize,
    pub deferred_games: Vec<String>,
    pub sync_success_count: u64,
    pub sync_error_count: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SyncOverlapWarningDto {
    pub client_a: String,
    pub label_a: String,
    pub path_a: String,
    pub client_b: String,
    pub label_b: String,
    pub path_b: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DiagnosticsExportResultDto {
    pub path: String,
    pub bytes: u64,
    pub redacted: bool,
    pub generated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct CredentialStoreStatusDto {
    pub available: bool,
    pub backend: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ConnectionStatus {
    Disconnected,
    Connecting,
    Connected,
    Expired,
    Revoked,
    Error,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServerPairingPollResultDto {
    pub paired: bool,
    pub profile: Option<ServerProfileDto>,
    pub webdav_available: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServerProfileDto {
    pub base_url: String,
    pub credential_ref: String,
    pub allow_insecure_local_http: bool,
    pub api_version: Option<String>,
    pub user_name: Option<String>,
    pub user_role: Option<String>,
    pub scopes: Vec<String>,
    #[serde(default)]
    pub allow_restore: bool,
    pub status: ConnectionStatus,
    pub last_tested_at: Option<String>,
    pub last_synced_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConnectionTestResultDto {
    pub ok: bool,
    pub base_url: String,
    pub https_valid: bool,
    pub api_version: Option<String>,
    pub db_ok: bool,
    pub scanner_alive: bool,
    pub user_name: Option<String>,
    pub user_role: Option<String>,
    pub scopes: Vec<String>,
    #[serde(default)]
    pub allow_restore: bool,
    pub checked_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServerWhoAmIDto {
    pub api_version: String,
    pub auth_type: String,
    pub user_name: String,
    pub user_role: String,
    pub scopes: Vec<String>,
    pub allow_restore: bool,
    pub token_prefix: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConflictCandidateDto {
    pub id: i64,
    pub filename: String,
    pub relative_path: String,
    pub sha256: String,
    pub size: i64,
    pub device: Option<String>,
    pub kind: String,
    pub is_deleted_copy: bool,
    pub pinned: bool,
    pub note: String,
    pub integrity_status: String,
    pub integrity_detail: String,
    pub modified_at: Option<String>,
    pub detected_at: Option<String>,
    #[serde(default)]
    pub profile: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConflictDetailDto {
    pub conflict: ConflictDto,
    pub resolution_note: String,
    pub resolution_reason: String,
    pub allow_restore: bool,
    #[serde(default)]
    pub convergence_status: String,
    #[serde(default)]
    pub can_undo: bool,
    #[serde(default)]
    pub converged_at: Option<String>,
    #[serde(default)]
    pub game_conflict_policy: String,
    pub candidates: Vec<ConflictCandidateDto>,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct FavoriteResultDto {
    pub game_id: i64,
    pub is_favorite: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct RetentionUpdateResultDto {
    pub game_id: i64,
    pub retention_keep_override: Option<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PinUpdateResultDto {
    pub version_id: i64,
    pub pinned: bool,
    pub note: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct VersionRestoreResultDto {
    pub version_id: i64,
    pub game_id: i64,
    pub restored_path: String,
    pub short_hash: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DeleteSaveResultDto {
    pub game_id: i64,
    pub game_name: String,
    pub platform: String,
    pub game_deleted: bool,
    pub deleted_version_ids: Vec<i64>,
    pub deleted_active_files: Vec<String>,
    pub deleted_snapshots: i64,
    pub bytes_freed: i64,
    pub manifest_updated: bool,
    pub tombstone_written: bool,
    pub remaining_versions: i64,
    pub local_cleaned: bool,
    pub local_details: Vec<String>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct VersionDownloadResultDto {
    pub version_id: i64,
    pub destination_path: String,
    pub bytes: u64,
    pub sha256: String,
    pub verified: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SaveUploadResultDto {
    pub game_id: i64,
    pub target_path: String,
    pub integrity_status: String,
    pub integrity_detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConflictResolveResultDto {
    pub conflict_id: i64,
    pub chosen_version_id: i64,
    pub action: String,
    pub resolved_at: String,
    pub cleaned_count: i64,
    pub directive_published: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StoragePruneResultDto {
    pub dry_run: bool,
    pub versions_pruned: i64,
    pub snapshots_removed: i64,
    pub bytes_reclaimed: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServerDeviceDto {
    pub id: i64,
    pub name: String,
    pub slug: String,
    pub notes: String,
    pub webdav_username: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServerTokenDto {
    pub id: i64,
    pub name: String,
    pub prefix: String,
    pub scopes: Vec<String>,
    pub is_active: bool,
    pub last_used_at: Option<String>,
    pub revoked_at: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SharedServerSettingsDto {
    pub retention_policy: String,
    pub retention_keep_saves: i64,
    pub retention_keep_states: i64,
    pub retention_keep_other: i64,
    pub retention_gfs_daily_days: i64,
    pub retention_gfs_weekly_weeks: i64,
    pub conflict_window_minutes: i64,
    pub allow_restore: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AuditEventDto {
    pub id: i64,
    pub actor: String,
    pub action: String,
    pub action_label: String,
    pub target: String,
    pub detail: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameSummaryDto {
    pub id: i64,
    pub name: String,
    pub canonical_key: String,
    pub platform: String,
    pub core: String,
    pub is_favorite: bool,
    pub retention_keep_override: Option<i64>,
    pub version_count: i64,
    pub open_conflicts: i64,
    #[serde(default)]
    pub has_cover: bool,
    #[serde(default)]
    pub has_banner: bool,
    pub last_modified: Option<String>,
    #[serde(default)]
    pub latest_version_id: Option<i64>,
    #[serde(default)]
    pub latest_device: Option<String>,
    #[serde(default)]
    pub latest_sha256: Option<String>,
    #[serde(default)]
    pub latest_size: Option<i64>,
    #[serde(default)]
    pub latest_filename: Option<String>,
    #[serde(default)]
    pub latest_relative_path: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GamesPageDto {
    pub page: i64,
    pub num_pages: i64,
    pub total: i64,
    pub games: Vec<GameSummaryDto>,
    pub from_cache: bool,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SaveVersionDto {
    pub id: i64,
    pub filename: String,
    pub relative_path: String,
    pub kind: String,
    pub size: i64,
    pub sha256: String,
    pub device: Option<String>,
    pub pinned: bool,
    pub note: String,
    pub integrity_status: String,
    pub integrity_detail: String,
    pub modified_at: Option<String>,
    pub detected_at: Option<String>,
    pub pruned: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameDetailDto {
    pub id: i64,
    pub name: String,
    pub platform: String,
    pub core: String,
    pub is_favorite: bool,
    pub retention_keep_override: Option<i64>,
    #[serde(default)]
    pub has_cover: bool,
    #[serde(default)]
    pub has_banner: bool,
    #[serde(default)]
    pub cover_checked: bool,
    #[serde(default)]
    pub banner_checked: bool,
    #[serde(default)]
    pub steamgriddb_configured: bool,
    pub versions: Vec<SaveVersionDto>,
    pub from_cache: bool,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameMediaFetchResultDto {
    pub game_id: i64,
    pub kind: String,
    pub updated: bool,
    pub has_media: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConflictDto {
    pub id: i64,
    pub game_id: i64,
    pub game_name: String,
    pub platform: String,
    pub relative_path: String,
    pub reason: String,
    pub reason_label: String,
    pub is_open: bool,
    pub detected_at: String,
    pub resolved_at: Option<String>,
    pub chosen_version_id: Option<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ConflictsListDto {
    pub count: usize,
    pub conflicts: Vec<ConflictDto>,
    pub from_cache: bool,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct UsageBucketDto {
    pub files: i64,
    pub bytes: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BackgroundJobDto {
    pub id: i64,
    pub job_type: String,
    pub label: String,
    pub status: String,
    pub progress_pct: Option<i64>,
    pub progress_message: String,
    pub result_summary: String,
    pub error_message: String,
    pub created_at: String,
    pub started_at: Option<String>,
    pub finished_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageSnapshotDto {
    pub saves: UsageBucketDto,
    pub snapshots: UsageBucketDto,
    pub media: UsageBucketDto,
    pub db_bytes: i64,
    pub disk: serde_json::Value,
    pub backup_status: serde_json::Value,
    pub snapshot_verify_status: serde_json::Value,
    pub scanner_alive: bool,
    pub jobs: Vec<BackgroundJobDto>,
    pub from_cache: bool,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AgentEntryDto {
    pub raw: serde_json::Value,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct OverviewSnapshotDto {
    pub server_url: Option<String>,
    pub api_version: Option<String>,
    pub status: ConnectionStatus,
    pub db_ok: bool,
    pub scanner_alive: bool,
    pub scanner_heartbeat_age_s: Option<f64>,
    #[serde(default)]
    pub scanner_version: Option<String>,
    #[serde(default)]
    pub webdav_health: Option<String>,
    #[serde(default)]
    pub last_backup_status: Option<String>,
    pub games_count: i64,
    pub versions_count: i64,
    pub open_conflicts: i64,
    pub pending_jobs: i64,
    pub disk_free_bytes: Option<i64>,
    pub saves_bytes: i64,
    pub agents_total: usize,
    pub agents_online: usize,
    pub agents: Vec<AgentEntryDto>,
    pub jobs: Vec<BackgroundJobDto>,
    pub from_cache: bool,
    pub fetched_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct LocalAutomationDto {
    pub key: String,
    pub label: String,
    pub enabled: bool,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum OperationStatus {
    Queued,
    Running,
    Completed,
    Failed,
    Cancelled,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct OperationRecordDto {
    pub operation_id: String,
    pub kind: String,
    pub status: OperationStatus,
    pub progress_pct: Option<u8>,
    pub stage: String,
    pub message: Option<String>,
    pub error_code: Option<String>,
    pub created_at: String,
    pub started_at: Option<String>,
    pub finished_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct OperationProgressEventDto {
    pub operation_id: String,
    pub kind: String,
    pub status: OperationStatus,
    pub progress_pct: Option<u8>,
    pub stage: String,
    pub message: Option<String>,
    pub error_code: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PcConfiguredGameDto {
    pub name: String,
    pub enabled: bool,
    pub wrapped: bool,
    pub launcher: String,
    pub path: Option<String>,
    pub accessible: bool,
    #[serde(default)]
    pub conflict_policy: String,
    #[serde(default)]
    pub auto_sync_disabled: bool,
    #[serde(default)]
    pub wrapper_state: String, // "active" | "pending_steam_close" | "pending_disable" | "inactive" | "error"
    #[serde(default)]
    pub is_non_steam: bool,
    #[serde(default)]
    pub last_sync_at: Option<String>,
    #[serde(default)]
    pub last_error: Option<String>,
    #[serde(default)]
    pub pre_registered: bool,
    #[serde(default)]
    pub custom_save_paths: Vec<String>,
    #[serde(default)]
    pub app_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ToolDiagnosticDto {
    pub name: String,
    pub available: bool,
    pub origin: String, // "bundled" | "managed" | "host_path" | "missing"
    pub version: Option<String>,
    pub expected_version: Option<String>,
    pub license: Option<String>,
    pub path: Option<String>,
    pub installable: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PcAgentStatusDto {
    pub installed: bool,
    #[serde(default)]
    pub source: String, // "installed" | "bundled" | "missing"
    #[serde(default)]
    pub agent_version: Option<String>,
    pub binary_path: Option<String>,
    pub config_path: String,
    pub config_exists: bool,
    pub state_dir: String,
    pub games: Vec<PcConfiguredGameDto>,
    #[serde(default)]
    pub last_sync_at: Option<String>,
    #[serde(default)]
    pub pending_count: usize,
    #[serde(default)]
    pub last_error: Option<String>,
    #[serde(default)]
    pub active_game: Option<String>,
    #[serde(default)]
    pub recent_events: Vec<AutoSyncEventDto>,
    #[serde(default)]
    pub python3_available: bool,
    #[serde(default)]
    pub ludusavi_available: bool,
    #[serde(default)]
    pub rclone_available: bool,
    #[serde(default)]
    pub persistent_installed: bool,
    #[serde(default)]
    pub installed_version: Option<String>,
    #[serde(default)]
    pub needs_install_or_update: bool,
    #[serde(default)]
    pub steam_running: bool,
    #[serde(default)]
    pub wrapped_count: usize,
    #[serde(default)]
    pub systemd_available: bool,
    #[serde(default)]
    pub watch_service_active: bool,
    #[serde(default)]
    pub watcher_status: Option<WatcherControlStatusDto>,
    #[serde(default)]
    pub tools: Vec<ToolDiagnosticDto>,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchEmulatorRootDto {
    pub name: String,
    pub root_dir: String,
    #[serde(default)]
    pub process_names: Vec<String>,
    #[serde(default)]
    pub create_missing: bool,
    #[serde(default = "default_true")]
    pub enabled: bool,
    #[serde(default)]
    pub exists: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchEmulatorPresetDto {
    pub name: String,
    pub root_dir: String,
    #[serde(default)]
    pub process_names: Vec<String>,
    #[serde(default)]
    pub exists: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchGameDto {
    pub name: String,
    pub jksv_folder: String,
    pub source: String,
    pub profile: String,
    pub local_dir: String,
    pub exists: bool,
    pub wrapped: bool,
    #[serde(default)]
    pub last_sync_at: Option<String>,
    #[serde(default)]
    pub last_remote_zip: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchAgentStatusDto {
    pub installed: bool,
    #[serde(default)]
    pub source: String,
    #[serde(default)]
    pub agent_version: Option<String>,
    #[serde(default)]
    pub installed_version: Option<String>,
    #[serde(default)]
    pub persistent_installed: bool,
    #[serde(default)]
    pub needs_install_or_update: bool,
    pub binary_path: Option<String>,
    pub config_path: String,
    pub config_exists: bool,
    pub state_dir: String,
    pub remote_name: String,
    #[serde(default)]
    pub rclone_remote_configured: bool,
    #[serde(default)]
    pub rclone_remote_url: Option<String>,
    #[serde(default)]
    pub jksv_profile: String,
    #[serde(default)]
    pub game_profiles: std::collections::BTreeMap<String, String>,
    #[serde(default)]
    pub auto_discover_recomps: bool,
    #[serde(default)]
    pub wrap_emulators: bool,
    #[serde(default)]
    pub initial_conflict_policy: String,
    #[serde(default)]
    pub emulator_save_roots: Vec<SwitchEmulatorRootDto>,
    #[serde(default)]
    pub detected_emulators: Vec<SwitchEmulatorPresetDto>,
    #[serde(default)]
    pub games: Vec<SwitchGameDto>,
    #[serde(default)]
    pub wrapped_count: usize,
    #[serde(default)]
    pub python3_available: bool,
    #[serde(default)]
    pub rclone_available: bool,
    #[serde(default)]
    pub systemd_available: bool,
    #[serde(default)]
    pub watch_service_active: bool,
    #[serde(default)]
    pub watcher_status: Option<WatcherControlStatusDto>,
    #[serde(default)]
    pub tools: Vec<ToolDiagnosticDto>,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchEmulatorRootInputDto {
    pub name: String,
    pub root_dir: String,
    #[serde(default)]
    pub process_names: Vec<String>,
    #[serde(default)]
    pub create_missing: bool,
    #[serde(default = "default_true")]
    pub enabled: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchManualGameInputDto {
    pub name: String,
    pub jksv_folder: String,
    pub local_dir: String,
    #[serde(default)]
    pub jksv_profile: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SwitchAgentConfigInputDto {
    #[serde(default)]
    pub jksv_profile: String,
    #[serde(default)]
    pub auto_discover_recomps: bool,
    #[serde(default)]
    pub wrap_emulators: bool,
    #[serde(default)]
    pub initial_conflict_policy: String,
    #[serde(default)]
    pub emulator_save_roots: Vec<SwitchEmulatorRootInputDto>,
    #[serde(default)]
    pub games: Vec<SwitchManualGameInputDto>,
    #[serde(default)]
    pub provision_rclone_remote: bool,
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SrmDetectionDto {
    pub steam_roots: Vec<String>,
    pub srm_user_data_dirs: Vec<String>,
    pub srm_config_exists: bool,
    pub srm_running: bool,
    pub shortcuts_files: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BrokenProtonToolDto {
    pub name: String,
    pub path: String,
    pub reason: String,
    pub zero_byte_count: usize,
    pub broken_symlink_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct CorruptedProtonPrefixDto {
    pub app_id: String,
    pub game_name: String,
    pub compat_path: String,
    pub reason: String,
    pub has_user_files: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct BrokenCompatMappingDto {
    pub source: String, // "steam_config" | "srm_parser"
    pub target_id: String,
    pub tool_name: String,
    pub config_path: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ProtonHealthReportDto {
    pub healthy: bool,
    pub steam_running: bool,
    pub srm_running: bool,
    pub broken_tools: Vec<BrokenProtonToolDto>,
    pub corrupted_prefixes: Vec<CorruptedProtonPrefixDto>,
    pub broken_tool_mappings: Vec<BrokenCompatMappingDto>,
    pub preferred_healthy_tool: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ProtonHealthRepairResultDto {
    pub quarantined_tools: Vec<String>,
    pub remapped_steam_entries: usize,
    pub remapped_srm_parsers: usize,
    pub repaired_prefixes: Vec<String>,
    pub preserved_user_files: usize,
    pub warnings: Vec<String>,
    pub report_after: ProtonHealthReportDto,
}

fn default_srm_parser_kind() -> String {
    "windows".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SrmParserEntryDto {
    pub parser_id: String,
    pub config_title: String,
    pub rom_directory: String,
    #[serde(default = "default_srm_parser_kind")]
    pub parser_kind: String,
    pub compat_tool_name: String,
    pub disabled: bool,
    pub directory_exists: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SrmParsersListDto {
    pub config_path: String,
    pub config_exists: bool,
    pub srm_running: bool,
    pub parsers: Vec<SrmParserEntryDto>,
    pub external_parsers_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SrmParserSpecDto {
    #[serde(default)]
    pub parser_id: Option<String>,
    pub config_title: String,
    pub rom_directory: String,
    #[serde(default)]
    pub parser_kind: Option<String>,
    #[serde(default)]
    pub compat_tool_name: Option<String>,
    #[serde(default)]
    pub disabled: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ParserDiffLineDto {
    pub op: String, // "+", "~", "-", "="
    pub field: String,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ParserDiffDto {
    pub config_path: String,
    pub backup_preview_path: Option<String>,
    pub action: String, // "create" | "update" | "noop" | "sync"
    pub parser_title: String,
    pub srm_running: bool,
    pub lines: Vec<ParserDiffLineDto>,
    #[serde(default)]
    pub parsers_count: usize,
    #[serde(default)]
    pub created_count: usize,
    #[serde(default)]
    pub updated_count: usize,
    #[serde(default)]
    pub removed_count: usize,
    #[serde(default)]
    pub unchanged_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ParserApplyResultDto {
    pub config_path: String,
    pub backup_path: Option<String>,
    pub action: String,
    pub parser_title: String,
    #[serde(default)]
    pub parsers_count: usize,
    #[serde(default)]
    pub created_count: usize,
    #[serde(default)]
    pub updated_count: usize,
    #[serde(default)]
    pub removed_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DesktopLauncherItemDto {
    pub app_id: String,
    #[serde(default)]
    pub launch_id: String,
    pub name: String,
    pub icon_status: String, // "local" | "missing"
    pub icon_path: Option<String>,
    pub desktop_path: String,
    pub action: String, // "create" | "update" | "preserve_external"
    #[serde(default)]
    pub icon_source: String, // "grid" | "librarycache" | "sgdb_cache" | "missing"
    #[serde(default)]
    pub target_label: String, // "Menu + Desktop" | "Menu"
    #[serde(default)]
    pub pending_steam: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DesktopLauncherPreviewDto {
    pub items: Vec<DesktopLauncherItemDto>,
    pub total_found: usize,
    pub managed_count: usize,
    pub preserved_external_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DesktopLauncherApplyResultDto {
    pub created: usize,
    pub updated: usize,
    pub preserved_external: usize,
    pub icons_missing: usize,
    #[serde(default)]
    pub orphans_removed: usize,
    pub items: Vec<DesktopLauncherItemDto>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct WebDavProfileDto {
    pub base_url: String,
    pub username: String,
    pub credential_ref: String,
    pub allow_insecure_local_http: bool,
    pub status: String,
    pub last_checked_at: Option<String>,
    pub last_message: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct WebDavTestResultDto {
    pub ok: bool,
    pub base_url: String,
    pub methods: Vec<String>,
    pub entry_count: Option<usize>,
    pub message: String,
    pub checked_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct RetroArchSaveFileDto {
    pub relative_path: String,
    pub bytes: u64,
    pub sha256: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct RetroArchScanResultDto {
    pub saves_dir: Option<String>,
    pub found: bool,
    pub file_count: usize,
    pub total_bytes: u64,
    pub files: Vec<RetroArchSaveFileDto>,
    pub truncated: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AppStatusDto {
    pub app_version: String,
    pub data_dir: String,
    pub log_path: String,
    pub db_path: String,
    pub keyring: CredentialStoreStatusDto,
    pub server: Option<ServerProfileDto>,
    pub has_cached_overview: bool,
    pub pc_agent_installed: bool,
    pub srm_detected: bool,
    pub retroarch_detected: bool,
    pub webdav_configured: bool,
    #[serde(default)]
    pub tools: Vec<ToolDiagnosticDto>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum DiskKind {
    Ssd,
    Hdd,
    Removable,
    Unknown,
}

impl DiskKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Ssd => "ssd",
            Self::Hdd => "hdd",
            Self::Removable => "removable",
            Self::Unknown => "unknown",
        }
    }

    pub fn from_str_lossy(raw: &str) -> Self {
        match raw.trim().to_ascii_lowercase().as_str() {
            "ssd" => Self::Ssd,
            "hdd" => Self::Hdd,
            "removable" => Self::Removable,
            _ => Self::Unknown,
        }
    }
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum LibraryStatus {
    Online,
    Offline,
    Degraded,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibrarySubdirsDto {
    pub pc_games: bool,
    pub recomps: bool,
    pub prefixes: bool,
    pub roms: bool,
    pub staging: bool,
}

impl Default for StorageLibrarySubdirsDto {
    fn default() -> Self {
        Self {
            pc_games: true,
            recomps: true,
            prefixes: true,
            roms: false,
            staging: false,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibraryRecord {
    pub id: String,
    pub label: String,
    pub root_path: String,
    pub mount_point: Option<String>,
    pub filesystem: Option<String>,
    pub disk_kind: DiskKind,
    pub is_default: bool,
    pub subdirs: StorageLibrarySubdirsDto,
    pub created_at: String,
    pub updated_at: String,
    pub last_scanned_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct SystemDiskDto {
    pub device: String,
    pub mount_point: String,
    pub label: String,
    pub filesystem: String,
    pub disk_kind: DiskKind,
    pub total_bytes: u64,
    pub free_bytes: u64,
    pub used_pct: f64,
    pub writable: bool,
    #[serde(default)]
    pub suggested_path: Option<String>,
    pub supports_linux_prefixes: bool,
    pub low_space_warning: bool,
    pub existing_library_path: Option<String>,
    pub steam_library_paths: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibraryDto {
    pub id: String,
    pub label: String,
    pub root_path: String,
    pub mount_point: Option<String>,
    pub filesystem: Option<String>,
    pub disk_kind: DiskKind,
    pub status: LibraryStatus,
    pub is_default: bool,
    pub subdirs: StorageLibrarySubdirsDto,
    pub total_bytes: Option<u64>,
    pub free_bytes: Option<u64>,
    pub used_pct: Option<f64>,
    pub supports_linux_prefixes: bool,
    pub low_space_warning: bool,
    pub issues: Vec<String>,
    pub created_at: String,
    pub updated_at: String,
    pub last_scanned_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibraryCreateInputDto {
    pub parent_path: String,
    #[serde(default)]
    pub label: Option<String>,
    #[serde(default)]
    pub is_default: Option<bool>,
    #[serde(default)]
    pub subdirs: StorageLibrarySubdirsDto,
    #[serde(default)]
    pub allow_incompatible_prefixes: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibraryUpdateInputDto {
    pub id: String,
    pub label: String,
    pub subdirs: StorageLibrarySubdirsDto,
    #[serde(default)]
    pub allow_incompatible_prefixes: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibrarySyncResultDto {
    pub ludusavi_updated: bool,
    pub ludusavi_roots_added: usize,
    pub switch_sync_updated: bool,
    pub pc_sync_staging_updated: bool,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StorageLibraryScanResultDto {
    pub library_id: String,
    pub pc_games_found: Vec<String>,
    pub recomps_found: Vec<String>,
    pub prefixes_found: Vec<String>,
    pub rom_folders_found: Vec<String>,
    pub duration_ms: u64,
    pub scanned_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct StoragePrefixProvisionResultDto {
    pub library_id: String,
    pub game_name: String,
    pub slug: String,
    pub prefix_path: String,
    pub pfx_path: String,
    pub created: bool,
    pub ludusavi_updated: bool,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SrmLibrarySuggestionDto {
    pub library_id: String,
    pub library_label: String,
    pub config_title: String,
    pub rom_directory: String,
    pub parser_kind: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct LegacyGameDirDto {
    pub path: String,
    pub suggested_subdir: String,
    pub entry_count: usize,
    pub sample_entries: Vec<String>,
    pub reason: String,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum SaveSyncOriginState {
    Synced,
    LocalAhead,
    ServerAhead,
    Diverged,
    ServerOnly,
    LocalOnly,
    Untracked,
    Unverified,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct LocalSaveSnapshotDto {
    pub exists: bool,
    pub source: String, // "pc_agent" | "switch_agent" | "retroarch"
    pub path: Option<String>,
    pub file_count: usize,
    pub total_bytes: u64,
    pub modified_at: Option<String>,
    pub last_synced_at: Option<String>,
    pub last_synced_hash: Option<String>,
    pub last_remote_zip: Option<String>,
    pub sha256: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServerSaveSnapshotDto {
    pub latest_version_id: Option<i64>,
    pub filename: Option<String>,
    pub modified_at: Option<String>,
    pub size: Option<i64>,
    pub sha256: Option<String>,
    pub device: Option<String>,
    pub open_conflicts: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameSyncComparisonDto {
    pub game_id: i64,
    pub state: SaveSyncOriginState,
    pub recommended_action: String, // "none" | "push" | "pull" | "resolve_conflict"
    pub reason: String,
    pub local: Option<LocalSaveSnapshotDto>,
    pub server: Option<ServerSaveSnapshotDto>,
    pub confidence: String, // "exact_hash" | "state_and_mtime" | "server_only"
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameSyncProbeInputDto {
    pub game_id: i64,
    pub name: String,
    pub platform: String,
    #[serde(default)]
    pub open_conflicts: i64,
    #[serde(default)]
    pub latest_version_id: Option<i64>,
    #[serde(default)]
    pub latest_filename: Option<String>,
    #[serde(default)]
    pub latest_relative_path: Option<String>,
    #[serde(default)]
    pub latest_modified_at: Option<String>,
    #[serde(default)]
    pub latest_size: Option<i64>,
    #[serde(default)]
    pub latest_sha256: Option<String>,
    #[serde(default)]
    pub latest_device: Option<String>,
}

// ---------------------------------------------------------------------------
// Sistema de Prefixos e Compatibilidade (Proton/Wine)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GamePrefixBindingRecord {
    pub game_key: String,
    pub game_name: String,
    pub launcher: String,
    #[serde(default)]
    pub app_id: Option<String>,
    pub mode: String, // "steam_auto" | "isolated_library" | "shared_existing"
    #[serde(default)]
    pub prefix_path: Option<String>,
    #[serde(default)]
    pub library_id: Option<String>,
    #[serde(default)]
    pub proton_tool: Option<String>, // None = herdar parser/Steam; Some("") = padrão global Steam
    pub pending_apply: bool,
    pub updated_at: String,
}

pub type GamePrefixBindingDto = GamePrefixBindingRecord;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ProtonToolDto {
    pub id: String,
    pub display_name: String,
    pub source: String, // "steam" | "custom"
    pub path: String,
    pub healthy: bool,
    #[serde(default)]
    pub health_reason: Option<String>,
    pub is_default_recommended: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixLinkedGameDto {
    pub game_name: String,
    pub launcher: String,
    #[serde(default)]
    pub app_id: Option<String>,
    pub mode: String,
    pub is_active: bool,
    pub pending_apply: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixEntryDto {
    pub id: String,
    pub name: String,
    pub path: String,
    pub pfx_path: String,
    pub origin: String, // "memcard_library" | "steam_compatdata" | "heroic" | "lutris" | "bottles" | "hydra" | "wine_default" | "custom"
    pub origin_label: String,
    pub read_only: bool,
    #[serde(default)]
    pub library_id: Option<String>,
    #[serde(default)]
    pub library_label: Option<String>,
    #[serde(default)]
    pub filesystem: Option<String>,
    pub supports_posix: bool,
    #[serde(default)]
    pub linked_games: Vec<PrefixLinkedGameDto>,
    pub is_orphan: bool,
    #[serde(default)]
    pub proton_tool: Option<String>,
    #[serde(default)]
    pub proton_display_name: Option<String>,
    pub proton_source: String, // "override" | "srm_default" | "steam_default" | "external" | "unknown"
    #[serde(default)]
    pub proton_healthy: Option<bool>,
    pub health: String, // "healthy" | "corrupted" | "missing"
    #[serde(default)]
    pub health_reason: Option<String>,
    pub save_file_count: usize,
    #[serde(default)]
    pub size_bytes: Option<u64>,
    #[serde(default)]
    pub launch_options_preview: Option<String>,
    #[serde(default)]
    pub launch_options_source: Option<String>, // "shortcuts.vdf" | "localconfig.vdf"
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameLibraryHintDto {
    pub game_name: String,
    #[serde(default)]
    pub app_id: Option<String>,
    pub install_path: String,
    #[serde(default)]
    pub library_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixHubSnapshotDto {
    pub prefixes: Vec<PrefixEntryDto>,
    pub proton_tools: Vec<ProtonToolDto>,
    pub libraries: Vec<StorageLibraryDto>,
    pub bindings: Vec<GamePrefixBindingDto>,
    pub steam_running: bool,
    pub pending_apply_count: usize,
    pub health_report: ProtonHealthReportDto,
    #[serde(default)]
    pub srm_default_proton: Option<String>,
    #[serde(default)]
    pub game_library_hints: Vec<GameLibraryHintDto>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ProtonToolSetInputDto {
    pub game_name: String,
    pub launcher: String,
    #[serde(default)]
    pub app_id: Option<String>,
    #[serde(default)]
    pub proton_tool: Option<String>,
    #[serde(default)]
    pub close_steam_first: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ProtonToolSetResultDto {
    pub binding: GamePrefixBindingDto,
    pub applied_immediately: bool,
    pub queued_for_steam_close: bool,
    #[serde(default)]
    pub effective_proton_tool: Option<String>,
    #[serde(default)]
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixSizeDto {
    pub path: String,
    pub size_bytes: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixCreateInputDto {
    pub library_id: String,
    pub name: String,
    #[serde(default)]
    pub bind_game_name: Option<String>,
    #[serde(default)]
    pub bind_launcher: Option<String>,
    #[serde(default)]
    pub bind_app_id: Option<String>,
    #[serde(default)]
    pub proton_tool: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixAssignInputDto {
    pub game_name: String,
    pub launcher: String,
    #[serde(default)]
    pub app_id: Option<String>,
    #[serde(default)]
    pub is_non_steam: bool,
    pub mode: String, // "steam_auto" | "isolated_library" | "shared_existing" | "cloned"
    #[serde(default)]
    pub target_library_id: Option<String>,
    #[serde(default)]
    pub target_prefix_path: Option<String>,
    #[serde(default)]
    pub source_prefix_path: Option<String>,
    #[serde(default)]
    pub custom_slug: Option<String>,
    #[serde(default)]
    pub proton_tool: Option<String>,
    pub save_strategy: String, // "copy_with_backup" | "point_only" | "pull_from_server"
    #[serde(default)]
    pub close_steam_first: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixAssignResultDto {
    pub binding: GamePrefixBindingDto,
    pub applied_immediately: bool,
    pub queued_for_steam_close: bool,
    pub copied_save_files: usize,
    #[serde(default)]
    pub backup_dir: Option<String>,
    pub ludusavi_updated: bool,
    pub pc_sync_config_updated: bool,
    pub pulled_from_server: bool,
    #[serde(default)]
    pub runtime_provisioned: bool,
    #[serde(default)]
    pub runtime_status: Option<String>,
    #[serde(default)]
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixCloneInputDto {
    pub source_prefix_path: String,
    pub target_library_id: String,
    pub new_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixRepairResultDto {
    pub prefix_path: String,
    pub preserved_files: usize,
    #[serde(default)]
    pub backup_dir: Option<String>,
    #[serde(default)]
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixRemoveInputDto {
    pub prefix_path: String,
    pub action: String, // "quarantine" | "delete"
    #[serde(default)]
    pub acknowledge_saves: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PrefixRemoveResultDto {
    pub action: String,
    pub original_path: String,
    #[serde(default)]
    pub quarantine_path: Option<String>,
    #[serde(default)]
    pub backup_dir: Option<String>,
    pub backed_up_files: usize,
}

// ===========================================================================
// Instalação automática, engine Steam nativa e automação de atalhos .desktop
// ===========================================================================

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct DetectedLibraryGameRecord {
    pub id: String,
    pub library_id: String,
    pub library_label: String,
    pub subdir: String,
    pub folder_name: String,
    pub folder_path: String,
    pub game_kind: String, // "windows" | "native_recomp"
    #[serde(default)]
    pub candidate_exe: Option<String>,
    pub candidate_score: i64,
    pub ignored_aux_count: i64,
    #[serde(default)]
    pub ludusavi_title: Option<String>,
    pub status: String, // "detected" | "configured" | "ignored"
    pub folder_mtime_secs: i64,
    pub folder_size_bytes: i64,
    pub detected_at: String,
    pub updated_at: String,
}

pub type DetectedLibraryGameDto = DetectedLibraryGameRecord;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PendingSteamShortcutRecord {
    pub id: String,
    pub game_key: String,
    pub game_name: String,
    pub app_id: String,
    pub game_kind: String,
    pub payload_json: String,
    pub status: String, // "pending" | "applied" | "failed"
    #[serde(default)]
    pub last_error: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct PendingSteamShortcutDto {
    pub id: String,
    pub game_key: String,
    pub game_name: String,
    pub app_id: String,
    pub launch_id: String,
    pub game_kind: String,
    pub status: String,
    #[serde(default)]
    pub last_error: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ExecutableCandidateDto {
    pub path: String,
    pub relative_path: String,
    pub kind: String, // "windows" | "native_recomp"
    pub score: i64,
    pub size_bytes: u64,
    pub is_recommended: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameSourceInspectionDto {
    pub source_type: String, // "folder" | "archive" | "installer" | "native_binary"
    pub source_path: String,
    pub suggested_name: String,
    pub suggested_kind: String, // "windows" | "native_recomp"
    pub size_bytes: u64,
    #[serde(default)]
    pub archive_format: Option<String>,
    pub extractor_available: bool,
    pub candidates: Vec<ExecutableCandidateDto>,
    pub ignored_aux_count: usize,
    #[serde(default)]
    pub ignored_aux_samples: Vec<String>,
    #[serde(default)]
    pub computed_app_id: Option<String>,
    #[serde(default)]
    pub computed_launch_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct InstallProgressEventDto {
    pub operation_id: String,
    pub stage: String,
    pub pct: u8,
    pub bytes_done: u64,
    pub bytes_total: u64,
    #[serde(default)]
    pub eta_secs: Option<u64>,
    pub message: String,
    pub done: bool,
    pub cancelled: bool,
    #[serde(default)]
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameExtractArchiveInputDto {
    pub archive_path: String,
    pub library_id: String,
    pub game_kind: String, // "windows" | "native_recomp"
    pub folder_name: String,
    #[serde(default)]
    pub delete_archive_after: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameExtractArchiveResultDto {
    pub operation_id: String,
    pub destination_dir: String,
    pub deleted_archive: bool,
    pub inspection: GameSourceInspectionDto,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameRunInstallerInputDto {
    pub installer_path: String,
    pub library_id: String,
    pub game_name: String,
    #[serde(default)]
    pub proton_tool_id: Option<String>,
    #[serde(default)]
    pub ensure_vcredist: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameInstallerRunResultDto {
    pub operation_id: String,
    pub prefix_path: String,
    pub target_dir: String,
    pub vcredist_installed: bool,
    #[serde(default)]
    pub warnings: Vec<String>,
    pub new_candidates: Vec<ExecutableCandidateDto>,
    pub inspection: GameSourceInspectionDto,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct LudusaviMatchDto {
    pub title: String,
    pub exact: bool,
    pub score: i64,
    pub source: String, // "ludusavi_cli" | "manifest_cache"
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SgdbAssetOptionDto {
    pub url: String,
    pub thumb: String,
    #[serde(default)]
    pub width: Option<u32>,
    #[serde(default)]
    pub height: Option<u32>,
    #[serde(default)]
    pub mime: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SgdbArtworkBundleDto {
    pub source: String, // "keyring" | "server_proxy" | "srm_local" | "none"
    #[serde(default)]
    pub sgdb_game_id: Option<String>,
    #[serde(default)]
    pub sgdb_game_name: Option<String>,
    #[serde(default)]
    pub vertical_grids: Vec<SgdbAssetOptionDto>,
    #[serde(default)]
    pub horizontal_grids: Vec<SgdbAssetOptionDto>,
    #[serde(default)]
    pub heroes: Vec<SgdbAssetOptionDto>,
    #[serde(default)]
    pub logos: Vec<SgdbAssetOptionDto>,
    #[serde(default)]
    pub icons: Vec<SgdbAssetOptionDto>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameCommitPipelineInputDto {
    pub game_name: String,
    pub game_kind: String, // "windows" | "native_recomp"
    pub exe_path: String,
    #[serde(default)]
    pub start_dir: Option<String>,
    #[serde(default)]
    pub move_to_library_id: Option<String>,
    pub prefix_mode: String, // "isolated_library" | "steam_auto" | "shared_existing" | "none"
    #[serde(default)]
    pub prefix_library_id: Option<String>,
    #[serde(default)]
    pub existing_prefix_path: Option<String>,
    #[serde(default)]
    pub proton_tool_id: Option<String>,
    #[serde(default)]
    pub ludusavi_title: Option<String>,
    #[serde(default)]
    pub custom_save_paths: Vec<String>,
    #[serde(default)]
    pub switch_jksv_folder: Option<String>,
    #[serde(default = "default_true")]
    pub arm_auto_sync: bool,
    #[serde(default)]
    pub cover_url: Option<String>,
    #[serde(default)]
    pub hero_url: Option<String>,
    #[serde(default)]
    pub logo_url: Option<String>,
    #[serde(default)]
    pub horizontal_grid_url: Option<String>,
    #[serde(default)]
    pub icon_url: Option<String>,
    #[serde(default)]
    pub local_cover_path: Option<String>,
    #[serde(default)]
    pub local_icon_path: Option<String>,
    #[serde(default)]
    pub detected_game_id: Option<String>,
    #[serde(default)]
    pub close_steam_first: bool,
    #[serde(default)]
    pub reopen_steam: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GameCommitPipelineResultDto {
    pub app_id: String,
    pub launch_id: String,
    pub game_name: String,
    pub game_kind: String,
    pub exe_path: String,
    #[serde(default)]
    pub prefix_path: Option<String>,
    pub queued_for_steam_close: bool,
    pub shortcuts_updated: usize,
    pub compat_mapping_updated: usize,
    pub grid_files_written: usize,
    pub desktop_launchers_synced: usize,
    pub orphans_removed: usize,
    #[serde(default)]
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct SteamQueueApplyResultDto {
    pub applied_shortcuts: usize,
    pub applied_wrappers: usize,
    pub applied_prefixes: usize,
    pub desktop_launchers_synced: usize,
    pub orphans_removed: usize,
    pub steam_reopened: bool,
    #[serde(default)]
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AutomationSettingsSnapshotDto {
    pub auto_import_detected_games: bool,
    pub auto_sync_desktop_launchers: bool,
    pub create_desktop_icons_on_desktop: bool,
    pub clean_orphan_desktop_launchers: bool,
    pub sgdb_has_keyring_key: bool,
    pub sgdb_has_server_proxy: bool,
    pub sgdb_has_srm_key: bool,
    pub sgdb_active_source: String, // "keyring" | "server_proxy" | "srm_local" | "none"
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct AutomationSettingsUpdateDto {
    #[serde(default)]
    pub auto_import_detected_games: Option<bool>,
    #[serde(default)]
    pub auto_sync_desktop_launchers: Option<bool>,
    #[serde(default)]
    pub create_desktop_icons_on_desktop: Option<bool>,
    #[serde(default)]
    pub clean_orphan_desktop_launchers: Option<bool>,
}
