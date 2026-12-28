use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    AppSettingsDto, AppStatusDto, AppUpdateStatusDto, DeepLinkPairPayloadDto,
    DiagnosticsExportResultDto, OperationRecordDto,
};

#[tauri::command]
pub async fn app_get_status(
    state: State<'_, Arc<AppState>>,
) -> Result<AppStatusDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || use_cases::get_app_status(&state).map_err(Into::into))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub fn settings_get(state: State<'_, Arc<AppState>>) -> Result<AppSettingsDto, CommandErrorDto> {
    use_cases::get_settings(&state).map_err(Into::into)
}

#[tauri::command]
pub fn settings_update(
    state: State<'_, Arc<AppState>>,
    settings: AppSettingsDto,
) -> Result<AppSettingsDto, CommandErrorDto> {
    use_cases::update_settings(&state, settings).map_err(Into::into)
}

#[tauri::command]
pub fn operations_list(
    state: State<'_, Arc<AppState>>,
    limit: Option<usize>,
) -> Result<Vec<OperationRecordDto>, CommandErrorDto> {
    state
        .repo
        .list_operations(limit.unwrap_or(50))
        .map_err(Into::into)
}

#[tauri::command]
pub fn operation_cancel(
    state: State<'_, Arc<AppState>>,
    operation_id: String,
) -> Result<bool, CommandErrorDto> {
    Ok(state.operations.cancel(&operation_id))
}

#[tauri::command]
pub async fn app_export_diagnostics(
    state: State<'_, Arc<AppState>>,
) -> Result<DiagnosticsExportResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || use_cases::app_export_diagnostics(&state).map_err(Into::into))
        .await
        .map_err(|e| crate::domain::errors::DomainError::Unexpected(e.to_string()).to_dto())?
}

#[tauri::command]
pub fn app_consume_pending_deep_link() -> Option<DeepLinkPairPayloadDto> {
    crate::infrastructure::local::desktop_integration::consume_pending_deep_link()
}

#[tauri::command]
pub async fn app_check_update(
    repo: Option<String>,
) -> Result<AppUpdateStatusDto, CommandErrorDto> {
    crate::infrastructure::local::app_updater::check_app_update(repo.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn app_apply_update(
    asset_url: String,
    expected_sha256: String,
) -> Result<AppUpdateStatusDto, CommandErrorDto> {
    crate::infrastructure::local::app_updater::download_and_apply_app_update(
        &asset_url,
        &expected_sha256,
    )
    .await
    .map_err(Into::into)
}
