use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    DesktopLauncherApplyResultDto, DesktopLauncherPreviewDto, ParserApplyResultDto, ParserDiffDto,
    SrmDetectionDto, SrmParserSpecDto, SrmParsersListDto,
};

#[tauri::command]
pub fn srm_detect(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
    extra_srm_dir: Option<String>,
) -> Result<SrmDetectionDto, CommandErrorDto> {
    let roots = extra_steam_roots.unwrap_or_default();
    use_cases::srm_detect(&state, &roots, extra_srm_dir.as_deref()).map_err(Into::into)
}

#[tauri::command]
pub fn srm_list_parsers(
    state: State<'_, Arc<AppState>>,
    user_data_dir: Option<String>,
) -> Result<SrmParsersListDto, CommandErrorDto> {
    use_cases::srm_list_parsers(&state, user_data_dir.as_deref()).map_err(Into::into)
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
pub fn srm_preview_parser_diff(
    state: State<'_, Arc<AppState>>,
    user_data_dir: Option<String>,
    parsers: Option<Vec<SrmParserSpecDto>>,
) -> Result<ParserDiffDto, CommandErrorDto> {
    use_cases::srm_preview_parser_diff(&state, user_data_dir.as_deref(), parsers.as_deref())
        .map_err(Into::into)
}

#[tauri::command]
pub fn srm_apply_parser(
    state: State<'_, Arc<AppState>>,
    user_data_dir: Option<String>,
    parsers: Option<Vec<SrmParserSpecDto>>,
) -> Result<ParserApplyResultDto, CommandErrorDto> {
    use_cases::srm_apply_parser(&state, user_data_dir.as_deref(), parsers.as_deref())
        .map_err(Into::into)
}

#[tauri::command]
pub fn srm_preview_desktop_launchers(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<DesktopLauncherPreviewDto, CommandErrorDto> {
    let roots = extra_steam_roots.unwrap_or_default();
    use_cases::srm_preview_desktop_launchers(&state, &roots).map_err(Into::into)
}

#[tauri::command]
pub fn srm_apply_desktop_launchers(
    state: State<'_, Arc<AppState>>,
    extra_steam_roots: Option<Vec<String>>,
) -> Result<DesktopLauncherApplyResultDto, CommandErrorDto> {
    let roots = extra_steam_roots.unwrap_or_default();
    use_cases::srm_apply_desktop_launchers(&state, &roots).map_err(Into::into)
}
