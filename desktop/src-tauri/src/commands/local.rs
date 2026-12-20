use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    CredentialStoreStatusDto, DownloadCopyResultDto, LocalAutomationDto, OperationRecordDto,
    PcAgentStatusDto, RetroArchScanResultDto,
};

#[tauri::command]
pub fn credentials_status(
    state: State<'_, Arc<AppState>>,
) -> Result<CredentialStoreStatusDto, CommandErrorDto> {
    Ok(state.credentials.status())
}

#[tauri::command]
pub fn pc_agent_status(
    state: State<'_, Arc<AppState>>,
) -> Result<PcAgentStatusDto, CommandErrorDto> {
    Ok(use_cases::pc_agent_status(&state))
}

#[tauri::command]
pub async fn pc_agent_run_scan(
    state: State<'_, Arc<AppState>>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_run_scan(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn pc_agent_run_sync(
    state: State<'_, Arc<AppState>>,
    game_name: Option<String>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_run_sync(&state, game_name.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub fn pc_agent_install_persistent(
    state: State<'_, Arc<AppState>>,
) -> Result<PcAgentStatusDto, CommandErrorDto> {
    use_cases::pc_agent_install_persistent(&state).map_err(Into::into)
}

#[tauri::command]
pub async fn pc_agent_install_wrappers(
    state: State<'_, Arc<AppState>>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_install_wrappers(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn pc_agent_remove_wrappers(
    state: State<'_, Arc<AppState>>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_remove_wrappers(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn pc_agent_set_watch_service(
    state: State<'_, Arc<AppState>>,
    enabled: bool,
) -> Result<PcAgentStatusDto, CommandErrorDto> {
    use_cases::pc_agent_set_watch_service(&state, enabled)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn pc_agent_force_pull(
    state: State<'_, Arc<AppState>>,
    game_name: String,
    archive_name: Option<String>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_force_pull(&state, &game_name, archive_name.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub fn automations_list(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<LocalAutomationDto>, CommandErrorDto> {
    use_cases::automations_list(&state).map_err(Into::into)
}

#[tauri::command]
pub fn automation_set(
    state: State<'_, Arc<AppState>>,
    key: String,
    enabled: bool,
) -> Result<LocalAutomationDto, CommandErrorDto> {
    use_cases::automation_set(&state, &key, enabled).map_err(Into::into)
}

#[tauri::command]
pub fn conflict_download_copy(
    state: State<'_, Arc<AppState>>,
    source_path: String,
    game_name: String,
    expected_sha256: Option<String>,
) -> Result<DownloadCopyResultDto, CommandErrorDto> {
    use_cases::conflict_download_copy(&state, &source_path, &game_name, expected_sha256.as_deref())
        .map_err(Into::into)
}

#[tauri::command]
pub fn retroarch_scan_local(
    state: State<'_, Arc<AppState>>,
    custom_path: Option<String>,
) -> Result<RetroArchScanResultDto, CommandErrorDto> {
    use_cases::retroarch_scan_local(&state, custom_path.as_deref()).map_err(Into::into)
}
