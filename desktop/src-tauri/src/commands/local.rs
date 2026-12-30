use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    AutoSyncTestResultDto, GameDetailDto, GameSyncComparisonDto, GameSyncProbeInputDto,
    LocalAutomationDto, OperationRecordDto, PcAgentStatusDto, RetroArchScanResultDto,
    SyncOverlapWarningDto, WatcherControlStatusDto,
};

#[tauri::command]
pub async fn pc_agent_status(
    state: State<'_, Arc<AppState>>,
) -> Result<PcAgentStatusDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || Ok(use_cases::pc_agent_status(&state)))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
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
    expected: Option<crate::domain::models::PcConfiguredGameDto>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::pc_agent_set_game_wrapper(&state, &game_name, enabled, expected)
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
pub async fn retroarch_scan_local(
    state: State<'_, Arc<AppState>>,
    custom_path: Option<String>,
) -> Result<RetroArchScanResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases::retroarch_scan_local(&state, custom_path.as_deref()).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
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
pub async fn pc_agent_set_watcher_controls(
    paused: bool,
    pause_minutes: Option<u64>,
    pause_during_gameplay: bool,
    sync_on_game_close: bool,
) -> Result<WatcherControlStatusDto, CommandErrorDto> {
    tokio::task::spawn_blocking(move || {
        use crate::infrastructure::local::pc_agent::{default_pc_agent_state_dir, set_watcher_controls};
        set_watcher_controls(
            &default_pc_agent_state_dir(),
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
pub async fn sync_detect_overlaps(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<SyncOverlapWarningDto>, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        let res_dir = state.resource_dir();
        Ok(
            crate::infrastructure::local::overlap_detector::detect_local_sync_overlaps(
                res_dir.as_deref(),
            ),
        )
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_local_sync_status(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
    game: Option<GameSyncProbeInputDto>,
) -> Result<GameSyncComparisonDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        let probe = match game {
            Some(p) => p,
            None => {
                let cache_key = format!("game_detail:{game_id}");
                if let Ok(Some((raw, _))) = state.repo.get_cache(&cache_key) {
                    if let Ok(detail) = serde_json::from_str::<GameDetailDto>(&raw) {
                        let latest = detail.versions.first();
                        GameSyncProbeInputDto {
                            game_id: detail.id,
                            name: detail.name,
                            platform: detail.platform,
                            open_conflicts: 0,
                            latest_version_id: latest.map(|v| v.id),
                            latest_filename: latest.map(|v| v.filename.clone()),
                            latest_relative_path: latest.map(|v| v.relative_path.clone()),
                            latest_modified_at: latest.and_then(|v| v.modified_at.clone()),
                            latest_size: latest.map(|v| v.size),
                            latest_sha256: latest.map(|v| v.sha256.clone()),
                            latest_device: latest.and_then(|v| v.device.clone()),
                        }
                    } else {
                        return Err(DomainError::NotFound(
                            "Detalhes do jogo indisponíveis para comparação.".to_string(),
                        )
                        .to_dto());
                    }
                } else {
                    return Err(DomainError::NotFound(
                        "Detalhes do jogo indisponíveis para comparação.".to_string(),
                    )
                    .to_dto());
                }
            }
        };
        let results =
            crate::infrastructure::local::save_comparison::compare_games_local_vs_server(&[probe]);
        results
            .into_iter()
            .next()
            .ok_or_else(|| DomainError::Unexpected("Comparação vazia.".to_string()).to_dto())
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn games_local_sync_statuses(
    games: Vec<GameSyncProbeInputDto>,
) -> Result<Vec<GameSyncComparisonDto>, CommandErrorDto> {
    tokio::task::spawn_blocking(move || {
        Ok(crate::infrastructure::local::save_comparison::compare_games_local_vs_server(&games))
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_close_and_apply_wrappers(
    state: State<'_, Arc<AppState>>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    use_cases::steam_close_and_apply_wrappers(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn pc_agent_test_game_autosync(
    state: State<'_, Arc<AppState>>,
    game_name: String,
) -> Result<AutoSyncTestResultDto, CommandErrorDto> {
    use_cases::pc_agent_test_game_autosync(&state, &game_name)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn local_pick_save_file(
    state: State<'_, Arc<AppState>>,
    initial_dir: Option<String>,
) -> Result<Option<String>, CommandErrorDto> {
    use_cases::local_pick_save_file(&state, initial_dir.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn local_open_save_dir(
    state: State<'_, Arc<AppState>>,
    path: String,
) -> Result<(), CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases::local_open_save_dir(&state, &path).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}
