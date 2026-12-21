use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases_writes;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    AuditEventDto, ConflictDetailDto, ConflictResolveResultDto, DeleteSaveResultDto,
    FavoriteResultDto, GameMediaFetchResultDto, PinUpdateResultDto, RetentionUpdateResultDto,
    SaveUploadResultDto, ServerDeviceDto, ServerTokenDto, ServerWhoAmIDto, SharedServerSettingsDto,
    StoragePruneResultDto, VersionDownloadResultDto, VersionRestoreResultDto,
};
use crate::ports::server::{ConflictResolveOptions, SharedSettingsUpdate};

#[tauri::command]
pub async fn server_fetch_me(
    state: State<'_, Arc<AppState>>,
) -> Result<ServerWhoAmIDto, CommandErrorDto> {
    use_cases_writes::server_fetch_me(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_conflict_detail(
    state: State<'_, Arc<AppState>>,
    conflict_id: i64,
) -> Result<ConflictDetailDto, CommandErrorDto> {
    use_cases_writes::server_get_conflict_detail(&state, conflict_id)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_download_version(
    state: State<'_, Arc<AppState>>,
    version_id: i64,
    game_name: String,
    expected_sha256: Option<String>,
) -> Result<VersionDownloadResultDto, CommandErrorDto> {
    use_cases_writes::server_download_version(
        &state,
        version_id,
        &game_name,
        expected_sha256.as_deref(),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_toggle_game_favorite(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    is_favorite: Option<bool>,
) -> Result<FavoriteResultDto, CommandErrorDto> {
    use_cases_writes::server_toggle_game_favorite(&state, game_id, is_favorite)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_set_game_retention(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    retention_keep_override: Option<i64>,
) -> Result<RetentionUpdateResultDto, CommandErrorDto> {
    use_cases_writes::server_set_game_retention(&state, game_id, retention_keep_override)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_upload_game_save(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    target_path: String,
    local_file_path: String,
    force_corrupt: Option<bool>,
) -> Result<SaveUploadResultDto, CommandErrorDto> {
    use_cases_writes::server_upload_game_save(
        &state,
        game_id,
        &target_path,
        &local_file_path,
        force_corrupt.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_update_version_pin(
    state: State<'_, Arc<AppState>>,
    version_id: i64,
    pinned: Option<bool>,
    note: Option<String>,
) -> Result<PinUpdateResultDto, CommandErrorDto> {
    use_cases_writes::server_update_version_pin(&state, version_id, pinned, note.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_restore_version(
    state: State<'_, Arc<AppState>>,
    version_id: i64,
    confirm_text: String,
) -> Result<VersionRestoreResultDto, CommandErrorDto> {
    use_cases_writes::server_restore_version(&state, version_id, &confirm_text)
        .await
        .map_err(Into::into)
}

#[tauri::command]
#[allow(clippy::too_many_arguments)]
pub async fn server_resolve_conflict(
    state: State<'_, Arc<AppState>>,
    conflict_id: i64,
    chosen_version_id: i64,
    action: String,
    note: Option<String>,
    resolution_reason: Option<String>,
    cleanup_sync_conflicts: Option<bool>,
    confirm_text: Option<String>,
) -> Result<ConflictResolveResultDto, CommandErrorDto> {
    let options = ConflictResolveOptions {
        chosen_version_id,
        action,
        note,
        resolution_reason,
        cleanup_sync_conflicts: cleanup_sync_conflicts.unwrap_or(false),
        confirm_text,
    };
    use_cases_writes::server_resolve_conflict(&state, conflict_id, options)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_prune_storage(
    state: State<'_, Arc<AppState>>,
    dry_run: Option<bool>,
    confirm_text: Option<String>,
) -> Result<StoragePruneResultDto, CommandErrorDto> {
    use_cases_writes::server_prune_storage(&state, dry_run.unwrap_or(true), confirm_text.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_devices(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<ServerDeviceDto>, CommandErrorDto> {
    use_cases_writes::server_list_devices(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_create_device(
    state: State<'_, Arc<AppState>>,
    name: String,
    notes: Option<String>,
) -> Result<ServerDeviceDto, CommandErrorDto> {
    use_cases_writes::server_create_device(&state, &name, notes.as_deref().unwrap_or(""))
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_tokens(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<ServerTokenDto>, CommandErrorDto> {
    use_cases_writes::server_list_tokens(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_revoke_token(
    state: State<'_, Arc<AppState>>,
    token_id: i64,
) -> Result<(), CommandErrorDto> {
    use_cases_writes::server_revoke_token(&state, token_id)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_shared_settings(
    state: State<'_, Arc<AppState>>,
) -> Result<SharedServerSettingsDto, CommandErrorDto> {
    use_cases_writes::server_get_shared_settings(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
#[allow(clippy::too_many_arguments)]
pub async fn server_update_shared_settings(
    state: State<'_, Arc<AppState>>,
    retention_policy: Option<String>,
    retention_keep_saves: Option<i64>,
    retention_keep_states: Option<i64>,
    retention_keep_other: Option<i64>,
    retention_gfs_daily_days: Option<i64>,
    retention_gfs_weekly_weeks: Option<i64>,
    conflict_window_minutes: Option<i64>,
) -> Result<SharedServerSettingsDto, CommandErrorDto> {
    let update = SharedSettingsUpdate {
        retention_policy,
        retention_keep_saves,
        retention_keep_states,
        retention_keep_other,
        retention_gfs_daily_days,
        retention_gfs_weekly_weeks,
        conflict_window_minutes,
    };
    use_cases_writes::server_update_shared_settings(&state, update)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_audit_events(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<AuditEventDto>, CommandErrorDto> {
    use_cases_writes::server_list_audit_events(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_game_media(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    kind: String,
) -> Result<Option<String>, CommandErrorDto> {
    use_cases_writes::server_get_game_media(&state, game_id, &kind)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_fetch_game_media_sgdb(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    kind: String,
    force: Option<bool>,
) -> Result<GameMediaFetchResultDto, CommandErrorDto> {
    use_cases_writes::server_fetch_game_media_sgdb(&state, game_id, &kind, force.unwrap_or(false))
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_delete_version(
    state: State<'_, Arc<AppState>>,
    version_id: i64,
    confirm_text: String,
) -> Result<DeleteSaveResultDto, CommandErrorDto> {
    use_cases_writes::server_delete_version(&state, version_id, &confirm_text)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_delete_game(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    confirm_text: String,
) -> Result<DeleteSaveResultDto, CommandErrorDto> {
    use_cases_writes::server_delete_game(&state, game_id, &confirm_text)
        .await
        .map_err(Into::into)
}
