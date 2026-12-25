use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    LocalAutomationDto, OperationRecordDto, PcAgentStatusDto, RetroArchScanResultDto,
    SyncOverlapWarningDto, WatcherControlStatusDto,
};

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
pub async fn pc_agent_set_game_wrapper(
    state: State<'_, Arc<AppState>>,
    game_name: String,
    enabled: bool,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_set_game_wrapper(&state, &game_name, enabled)
        .await
        .map_err(Into::into)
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
pub fn retroarch_scan_local(
    state: State<'_, Arc<AppState>>,
    custom_path: Option<String>,
) -> Result<RetroArchScanResultDto, CommandErrorDto> {
    use_cases::retroarch_scan_local(&state, custom_path.as_deref()).map_err(Into::into)
}

#[tauri::command]
pub async fn tools_install_or_repair(
    state: State<'_, Arc<AppState>>,
    tool_name: String,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::tools_install_or_repair(&state, &tool_name)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub fn pc_agent_set_watcher_controls(
    paused: bool,
    pause_minutes: Option<u64>,
    pause_during_gameplay: bool,
    sync_on_game_close: bool,
) -> Result<WatcherControlStatusDto, CommandErrorDto> {
    use crate::infrastructure::local::pc_agent::{default_pc_agent_state_dir, set_watcher_controls};
    set_watcher_controls(
        &default_pc_agent_state_dir(),
        paused,
        pause_minutes,
        pause_during_gameplay,
        sync_on_game_close,
    )
    .map_err(Into::into)
}

#[tauri::command]
pub fn pc_agent_set_conflict_policy(
    game_name: String,
    policy: String,
) -> Result<(), CommandErrorDto> {
    use crate::infrastructure::local::pc_agent::{
        default_pc_agent_config_path, set_pc_game_conflict_policy,
    };
    set_pc_game_conflict_policy(&default_pc_agent_config_path(), &game_name, &policy)
        .map_err(Into::into)
}

#[tauri::command]
pub fn sync_detect_overlaps(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<SyncOverlapWarningDto>, CommandErrorDto> {
    let res_dir = state.resource_dir();
    Ok(crate::infrastructure::local::overlap_detector::detect_local_sync_overlaps(
        res_dir.as_deref(),
    ))
}
