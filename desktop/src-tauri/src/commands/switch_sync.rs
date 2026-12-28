use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases_switch;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    OperationRecordDto, SwitchAgentConfigInputDto, SwitchAgentStatusDto,
};

#[tauri::command]
pub async fn switch_agent_status(
    state: State<'_, Arc<AppState>>,
) -> Result<SwitchAgentStatusDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || Ok(use_cases_switch::switch_agent_status(&state)))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn switch_agent_set_watcher_controls(
    paused: bool,
    pause_minutes: Option<u64>,
    pause_during_gameplay: bool,
    sync_on_game_close: bool,
) -> Result<crate::domain::models::WatcherControlStatusDto, CommandErrorDto> {
    tokio::task::spawn_blocking(move || {
        let state_dir =
            crate::infrastructure::local::switch_agent::default_switch_agent_state_dir();
        crate::infrastructure::local::pc_agent::set_watcher_controls(
            &state_dir,
            paused,
            pause_minutes,
            pause_during_gameplay,
            sync_on_game_close,
        )
        .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(e.to_string()).to_dto())?
}

#[tauri::command]
pub fn switch_agent_install_persistent(
    state: State<'_, Arc<AppState>>,
) -> Result<SwitchAgentStatusDto, CommandErrorDto> {
    use_cases_switch::switch_agent_install_persistent(&state).map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_configure(
    state: State<'_, Arc<AppState>>,
    config: SwitchAgentConfigInputDto,
) -> Result<SwitchAgentStatusDto, CommandErrorDto> {
    use_cases_switch::switch_agent_configure(&state, config)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_run_scan(
    state: State<'_, Arc<AppState>>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_run_scan(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_run_sync(
    state: State<'_, Arc<AppState>>,
    game_name: Option<String>,
    mode: Option<String>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_run_sync(&state, game_name.as_deref(), mode.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_force_pull(
    state: State<'_, Arc<AppState>>,
    game_name: String,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_force_pull(&state, &game_name)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_force_push(
    state: State<'_, Arc<AppState>>,
    game_name: String,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_force_push(&state, &game_name)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_install_wrappers(
    state: State<'_, Arc<AppState>>,
    include_emulators: bool,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_install_wrappers(&state, include_emulators)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_remove_wrappers(
    state: State<'_, Arc<AppState>>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_remove_wrappers(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_set_watch_service(
    state: State<'_, Arc<AppState>>,
    enabled: bool,
) -> Result<SwitchAgentStatusDto, CommandErrorDto> {
    use_cases_switch::switch_agent_set_watch_service(&state, enabled)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_list_game_profiles(
    state: State<'_, Arc<AppState>>,
    jksv_folder: String,
) -> Result<Vec<String>, CommandErrorDto> {
    use_cases_switch::switch_agent_list_game_profiles(&state, &jksv_folder)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn switch_agent_set_game_profile(
    state: State<'_, Arc<AppState>>,
    jksv_folder: String,
    profile: String,
    sync_now: Option<bool>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases_switch::switch_agent_set_game_profile(
        &state,
        &jksv_folder,
        &profile,
        sync_now.unwrap_or(true),
    )
    .await
    .map_err(Into::into)
}
