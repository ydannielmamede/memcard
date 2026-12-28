use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    DesktopLauncherApplyResultDto, DesktopLauncherPreviewDto, ProtonHealthRepairResultDto,
    ProtonHealthReportDto, SteamDetectionDto,
};

#[tauri::command]
pub async fn steam_detect(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<SteamDetectionDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || use_cases::steam_detect(&state, &roots).map_err(Into::into))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn local_pick_directory(
    initial_dir: Option<String>,
) -> Result<Option<String>, CommandErrorDto> {
    use_cases::local_pick_directory(initial_dir.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn steam_preview_desktop_launchers(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<DesktopLauncherPreviewDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::steam_preview_desktop_launchers(&state, &roots).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_apply_desktop_launchers(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<DesktopLauncherApplyResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::steam_apply_desktop_launchers(&state, &roots).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_inspect_proton_health(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<ProtonHealthReportDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::steam_inspect_proton_health(&state, &roots).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_repair_proton_health(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<ProtonHealthRepairResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    let roots = extra_steam_roots.unwrap_or_default();
    tokio::task::spawn_blocking(move || {
        use_cases::steam_repair_proton_health(&state, &roots).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}
