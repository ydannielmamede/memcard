use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{WebDavProfileDto, WebDavTestResultDto};

#[tauri::command]
pub fn webdav_get_profile(
    state: State<'_, Arc<AppState>>,
) -> Result<Option<WebDavProfileDto>, CommandErrorDto> {
    use_cases::webdav_get_profile(&state).map_err(Into::into)
}

#[tauri::command]
pub async fn webdav_save_and_test(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    username: String,
    password: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<WebDavTestResultDto, CommandErrorDto> {
    use_cases::webdav_save_and_test(
        &state,
        &base_url,
        &username,
        &password,
        allow_insecure_local_http.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub fn webdav_disconnect(state: State<'_, Arc<AppState>>) -> Result<(), CommandErrorDto> {
    use_cases::webdav_disconnect(&state).map_err(Into::into)
}
