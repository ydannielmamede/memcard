use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    DesktopLauncherApplyResultDto, DesktopLauncherPreviewDto, ParserApplyResultDto, ParserDiffDto,
    ProtonHealthRepairResultDto, ProtonHealthReportDto, SrmDetectionDto, SrmParserSpecDto,
    SrmParsersListDto,
};

#[tauri::command]
pub async fn srm_detect(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
    extra_srm_dir: Option<String>,
) -> Result<SrmDetectionDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::srm_detect(&state, &roots, extra_srm_dir.as_deref()).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_list_parsers(
    state: State<'_, Arc<AppState>>,
    user_data_dir: Option<String>,
) -> Result<SrmParsersListDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases::srm_list_parsers(&state, user_data_dir.as_deref()).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_pick_directory(
    initial_dir: Option<String>,
) -> Result<Option<String>, CommandErrorDto> {
    use_cases::srm_pick_directory(initial_dir.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn srm_preview_parser_diff(
    state: State<'_, Arc<AppState>>,
    user_data_dir: Option<String>,
    parsers: Option<Vec<SrmParserSpecDto>>,
) -> Result<ParserDiffDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases::srm_preview_parser_diff(&state, user_data_dir.as_deref(), parsers.as_deref())
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_apply_parser(
    state: State<'_, Arc<AppState>>,
    user_data_dir: Option<String>,
    parsers: Option<Vec<SrmParserSpecDto>>,
) -> Result<ParserApplyResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases::srm_apply_parser(&state, user_data_dir.as_deref(), parsers.as_deref())
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_preview_desktop_launchers(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<DesktopLauncherPreviewDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::srm_preview_desktop_launchers(&state, &roots).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_apply_desktop_launchers(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<DesktopLauncherApplyResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::srm_apply_desktop_launchers(&state, &roots).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_inspect_proton_health(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
    extra_srm_dir: Option<String>,
) -> Result<ProtonHealthReportDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::srm_inspect_proton_health(&state, &roots, extra_srm_dir.as_deref())
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn srm_repair_proton_health(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
    extra_srm_dir: Option<String>,
) -> Result<ProtonHealthRepairResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::srm_repair_proton_health(&state, &roots, extra_srm_dir.as_deref())
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}
