use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    ConflictsListDto, ConnectionTestResultDto, GameDetailDto, GamesPageDto, OperationRecordDto,
    OverviewSnapshotDto, ServerProfileDto, StorageSnapshotDto,
};
use crate::ports::server::{GamesQuery, ScanTriggerOptions};

#[tauri::command]
pub async fn server_test_connection(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    token: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<ConnectionTestResultDto, CommandErrorDto> {
    use_cases::server_test_connection(
        &state,
        &base_url,
        &token,
        allow_insecure_local_http.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_connect(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    token: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<ServerProfileDto, CommandErrorDto> {
    use_cases::server_connect(
        &state,
        &base_url,
        &token,
        allow_insecure_local_http.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub fn server_disconnect(state: State<'_, Arc<AppState>>) -> Result<(), CommandErrorDto> {
    use_cases::server_disconnect(&state).map_err(Into::into)
}

#[tauri::command]
pub async fn server_sync_catalog(
    state: State<'_, Arc<AppState>>,
) -> Result<OverviewSnapshotDto, CommandErrorDto> {
    use_cases::server_get_overview(&state, true)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_overview(
    state: State<'_, Arc<AppState>>,
    force_refresh: Option<bool>,
) -> Result<OverviewSnapshotDto, CommandErrorDto> {
    use_cases::server_get_overview(&state, force_refresh.unwrap_or(false))
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_games(
    state: State<'_, Arc<AppState>>,
    query: Option<String>,
    platform: Option<String>,
    favorites_only: Option<bool>,
    page: Option<i64>,
    per_page: Option<i64>,
) -> Result<GamesPageDto, CommandErrorDto> {
    let params = GamesQuery {
        query,
        platform,
        favorites_only: favorites_only.unwrap_or(false),
        page: page.unwrap_or(1),
        per_page: per_page.unwrap_or(30),
    };
    use_cases::server_list_games(&state, params)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_game_detail(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
) -> Result<GameDetailDto, CommandErrorDto> {
    use_cases::server_get_game_detail(&state, game_id)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_conflicts(
    state: State<'_, Arc<AppState>>,
    status: Option<String>,
) -> Result<ConflictsListDto, CommandErrorDto> {
    use_cases::server_list_conflicts(&state, status.as_deref().unwrap_or("open"))
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_storage(
    state: State<'_, Arc<AppState>>,
) -> Result<StorageSnapshotDto, CommandErrorDto> {
    use_cases::server_get_storage(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_trigger_scan(
    state: State<'_, Arc<AppState>>,
    full: Option<bool>,
    notify: Option<bool>,
    prune: Option<bool>,
    fetch_covers: Option<bool>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    let options = ScanTriggerOptions {
        full: full.unwrap_or(false),
        notify: notify.unwrap_or(true),
        prune: prune.unwrap_or(false),
        fetch_covers: fetch_covers.unwrap_or(false),
    };
    use_cases::server_trigger_scan(&state, options)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub fn server_write_capability_notice(action: String) -> Result<(), CommandErrorDto> {
    Err(use_cases::server_write_capability_notice(&action).into())
}
