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
    base_sha256: Option<String>,
) -> Result<SaveUploadResultDto, CommandErrorDto> {
    use_cases_writes::server_upload_game_save(
        &state,
        game_id,
        &target_path,
        &local_file_path,
        force_corrupt.unwrap_or(false),
        base_sha256.as_deref(),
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
pub async fn server_confirm_conflict_convergence(
    state: State<'_, Arc<AppState>>,
    conflict_id: i64,
) -> Result<serde_json::Value, CommandErrorDto> {
    let (profile, token) = crate::application::use_cases::load_active_server(&state)
        .await
        .map_err(CommandErrorDto::from)?;
    let url = crate::infrastructure::network::url_policy::join_endpoint(
        &crate::infrastructure::network::url_policy::validate_base_url(
            &profile.base_url,
            profile.allow_insecure_local_http,
        )
        .map_err(CommandErrorDto::from)?,
        &format!("/api/v1/conflicts/{conflict_id}/confirm-convergence/"),
    )
    .map_err(CommandErrorDto::from)?;
    let base = crate::infrastructure::network::url_policy::validate_base_url(
        &profile.base_url,
        profile.allow_insecure_local_http,
    )
    .map_err(CommandErrorDto::from)?;
    let client = crate::infrastructure::network::url_policy::build_http_client(
        &base,
        profile.allow_insecure_local_http,
        std::time::Duration::from_secs(10),
        std::time::Duration::from_secs(20),
    )
    .map_err(CommandErrorDto::from)?;
    let resp = client
        .post(url)
        .bearer_auth(token)
        .send()
        .await
        .map_err(|e| CommandErrorDto::from(crate::domain::errors::DomainError::Network(e.to_string())))?;
    let status = resp.status();
    let val: serde_json::Value = resp.json().await.unwrap_or_default();
    if !status.is_success() {
        return Err(CommandErrorDto::from(crate::domain::errors::DomainError::Unexpected(
            val.get("detail")
                .and_then(|v| v.as_str())
                .unwrap_or("Falha ao confirmar convergência.")
                .to_string(),
        )));
    }
    Ok(val)
}

#[tauri::command]
pub async fn server_undo_conflict_resolution(
    state: State<'_, Arc<AppState>>,
    conflict_id: i64,
    confirm_text: String,
) -> Result<serde_json::Value, CommandErrorDto> {
    let (profile, token) = crate::application::use_cases::load_active_server(&state)
        .await
        .map_err(CommandErrorDto::from)?;
    let base = crate::infrastructure::network::url_policy::validate_base_url(
        &profile.base_url,
        profile.allow_insecure_local_http,
    )
    .map_err(CommandErrorDto::from)?;
    let url = crate::infrastructure::network::url_policy::join_endpoint(
        &base,
        &format!("/api/v1/conflicts/{conflict_id}/undo/"),
    )
    .map_err(CommandErrorDto::from)?;
    let client = crate::infrastructure::network::url_policy::build_http_client(
        &base,
        profile.allow_insecure_local_http,
        std::time::Duration::from_secs(10),
        std::time::Duration::from_secs(30),
    )
    .map_err(CommandErrorDto::from)?;
    let resp = client
        .post(url)
        .bearer_auth(token)
        .json(&serde_json::json!({ "confirm_text": confirm_text }))
        .send()
        .await
        .map_err(|e| CommandErrorDto::from(crate::domain::errors::DomainError::Network(e.to_string())))?;
    let status = resp.status();
    let val: serde_json::Value = resp.json().await.unwrap_or_default();
    if !status.is_success() {
        return Err(CommandErrorDto::from(crate::domain::errors::DomainError::Unexpected(
            val.get("detail")
                .and_then(|v| v.as_str())
                .unwrap_or("Falha ao desfazer restauração.")
                .to_string(),
        )));
    }
    Ok(val)
}

#[tauri::command]
pub async fn server_set_game_conflict_policy(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    policy: String,
) -> Result<serde_json::Value, CommandErrorDto> {
    let (profile, token) = crate::application::use_cases::load_active_server(&state)
        .await
        .map_err(CommandErrorDto::from)?;
    let base = crate::infrastructure::network::url_policy::validate_base_url(
        &profile.base_url,
        profile.allow_insecure_local_http,
    )
    .map_err(CommandErrorDto::from)?;
    let url = crate::infrastructure::network::url_policy::join_endpoint(
        &base,
        &format!("/api/v1/games/{game_id}/conflict-policy/"),
    )
    .map_err(CommandErrorDto::from)?;
    let client = crate::infrastructure::network::url_policy::build_http_client(
        &base,
        profile.allow_insecure_local_http,
        std::time::Duration::from_secs(10),
        std::time::Duration::from_secs(20),
    )
    .map_err(CommandErrorDto::from)?;
    let resp = client
        .post(url)
        .bearer_auth(token)
        .json(&serde_json::json!({ "conflict_policy": policy }))
        .send()
        .await
        .map_err(|e| CommandErrorDto::from(crate::domain::errors::DomainError::Network(e.to_string())))?;
    let status = resp.status();
    let val: serde_json::Value = resp.json().await.unwrap_or_default();
    if !status.is_success() {
        return Err(CommandErrorDto::from(crate::domain::errors::DomainError::Unexpected(
            val.get("detail")
                .and_then(|v| v.as_str())
                .unwrap_or("Falha ao atualizar política de conflito do jogo.")
                .to_string(),
        )));
    }
    Ok(val)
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
