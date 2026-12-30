use async_trait::async_trait;

use crate::domain::errors::AppResult;
use crate::domain::models::{
    AuditEventDto, BackgroundJobDto, ConflictDetailDto, ConflictResolveResultDto, ConflictsListDto,
    ConnectionTestResultDto, FavoriteResultDto, GameDetailDto, GameMediaFetchResultDto,
    GamesPageDto, OverviewSnapshotDto, PinUpdateResultDto, RetentionUpdateResultDto,
    SaveUploadResultDto, ServerDeviceDto, ServerTokenDto, ServerWhoAmIDto, SharedServerSettingsDto,
    StoragePruneResultDto, StorageSnapshotDto, VersionRestoreResultDto,
};

#[derive(Debug, Clone, Default)]
pub struct GamesQuery {
    pub query: Option<String>,
    pub platform: Option<String>,
    pub sort: Option<String>,
    pub favorites_only: bool,
    pub page: i64,
    pub per_page: i64,
}

#[derive(Debug, Clone)]
pub struct ScanTriggerOptions {
    pub full: bool,
    pub notify: bool,
    pub prune: bool,
    pub fetch_covers: bool,
}

#[derive(Debug, Clone)]
pub struct ScanTriggerResult {
    pub accepted: bool,
    pub status: String,
    pub message: String,
}

#[derive(Debug, Clone)]
pub struct ConflictResolveOptions {
    pub chosen_version_id: i64,
    pub action: String, // "mark" | "restore"
    pub note: Option<String>,
    pub resolution_reason: Option<String>,
    pub cleanup_sync_conflicts: bool,
    pub confirm_text: Option<String>,
}

#[derive(Debug, Clone, Default)]
pub struct SharedSettingsUpdate {
    pub retention_policy: Option<String>,
    pub retention_keep_saves: Option<i64>,
    pub retention_keep_states: Option<i64>,
    pub retention_keep_other: Option<i64>,
    pub retention_gfs_daily_days: Option<i64>,
    pub retention_gfs_weekly_weeks: Option<i64>,
    pub conflict_window_minutes: Option<i64>,
}

#[derive(Debug, Clone)]
pub struct DownloadedVersion {
    pub bytes: Vec<u8>,
    pub sha256_header: Option<String>,
    pub filename: String,
}

#[derive(Debug, Clone)]
pub struct ServerDeleteSaveResponse {
    pub game_id: i64,
    pub game_name: String,
    pub platform: String,
    pub game_deleted: bool,
    pub deleted_version_ids: Vec<i64>,
    pub deleted_relative_paths: Vec<String>,
    pub deleted_active_files: Vec<String>,
    pub deleted_sha256s: Vec<String>,
    pub deleted_snapshots: i64,
    pub bytes_freed: i64,
    pub manifest_updated: bool,
    pub tombstone_written: bool,
    pub remaining_versions: i64,
}

/// Contrato do servidor pessoal MemCard (REST API v1 + healthz + scan).
#[async_trait]
pub trait MemCardServerPort: Send + Sync {
    async fn test_connection(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<ConnectionTestResultDto>;

    async fn fetch_me(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<ServerWhoAmIDto>;

    async fn fetch_overview(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<OverviewSnapshotDto>;

    async fn fetch_games(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        params: &GamesQuery,
    ) -> AppResult<GamesPageDto>;

    async fn fetch_game_detail(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
    ) -> AppResult<GameDetailDto>;

    async fn fetch_conflicts(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        status: &str,
    ) -> AppResult<ConflictsListDto>;

    async fn fetch_conflict_detail(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        conflict_id: i64,
    ) -> AppResult<ConflictDetailDto>;

    async fn fetch_storage(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<StorageSnapshotDto>;

    async fn fetch_jobs(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<(bool, Vec<BackgroundJobDto>)>;

    async fn trigger_scan(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        options: &ScanTriggerOptions,
    ) -> AppResult<ScanTriggerResult>;

    async fn download_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
    ) -> AppResult<DownloadedVersion>;

    async fn toggle_game_favorite(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        is_favorite: Option<bool>,
    ) -> AppResult<FavoriteResultDto>;

    async fn set_game_retention(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        retention_keep_override: Option<i64>,
    ) -> AppResult<RetentionUpdateResultDto>;

    async fn upload_game_save(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        target_path: &str,
        filename: &str,
        file_bytes: Vec<u8>,
        force_corrupt: bool,
        base_sha256: Option<&str>,
    ) -> AppResult<SaveUploadResultDto>;

    async fn update_version_pin(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        pinned: Option<bool>,
        note: Option<&str>,
    ) -> AppResult<PinUpdateResultDto>;

    async fn restore_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<VersionRestoreResultDto>;

    async fn delete_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse>;

    async fn delete_game(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse>;

    async fn resolve_conflict(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        conflict_id: i64,
        options: &ConflictResolveOptions,
    ) -> AppResult<ConflictResolveResultDto>;

    async fn prune_storage(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        dry_run: bool,
        confirm_text: Option<&str>,
    ) -> AppResult<StoragePruneResultDto>;

    async fn fetch_devices(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerDeviceDto>>;

    async fn create_device(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        name: &str,
        notes: &str,
    ) -> AppResult<ServerDeviceDto>;

    async fn fetch_tokens(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerTokenDto>>;

    async fn revoke_token(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        token_id: i64,
    ) -> AppResult<()>;

    async fn fetch_shared_settings(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<SharedServerSettingsDto>;

    async fn update_shared_settings(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        update: &SharedSettingsUpdate,
    ) -> AppResult<SharedServerSettingsDto>;

    async fn fetch_audit_events(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<AuditEventDto>>;

    async fn fetch_game_media(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
    ) -> AppResult<Option<(String, Vec<u8>)>>;

    async fn fetch_game_media_from_sgdb(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
        force: bool,
    ) -> AppResult<GameMediaFetchResultDto>;
}
