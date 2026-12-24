use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{WebDavProfileDto, WebDavTestResultDto};
use crate::infrastructure::network::device_pairing::{DevicePairingPoll, DevicePairingStart};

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
pub async fn webdav_pairing_start(
    state: State<'_, Arc<AppState>>,
    device_name: String,
) -> Result<DevicePairingStart, CommandErrorDto> {
    let profile = state
        .repo
        .get_server_profile()
        .map_err(CommandErrorDto::from)?
        .ok_or_else(|| {
            crate::domain::errors::DomainError::Validation(
                "Conecte primeiro ao painel MemCard.".to_string(),
            )
        })?;
    let pairing = crate::infrastructure::network::device_pairing::start_pairing(
        &profile.base_url,
        &device_name,
        profile.allow_insecure_local_http,
    )
    .await
    .map_err(CommandErrorDto::from)?;
    let _ = std::process::Command::new("xdg-open")
        .arg(&pairing.approval_url)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn(); // UI também oferece link manual caso xdg-open esteja indisponível.
    Ok(pairing)
}

#[tauri::command]
pub async fn webdav_pairing_poll(
    state: State<'_, Arc<AppState>>,
    polling_secret: String,
) -> Result<bool, CommandErrorDto> {
    let profile = state
        .repo
        .get_server_profile()
        .map_err(CommandErrorDto::from)?
        .ok_or_else(|| {
            crate::domain::errors::DomainError::Validation(
                "Conecte primeiro ao painel MemCard.".to_string(),
            )
        })?;
    let result = crate::infrastructure::network::device_pairing::poll_pairing(
        &profile.base_url,
        &polling_secret,
        profile.allow_insecure_local_http,
    )
    .await
    .map_err(CommandErrorDto::from)?;
    if let DevicePairingPoll::Paired { webdav } = &result {
        crate::application::use_cases::webdav_save_and_test(
            &state,
            &webdav.base_url,
            &webdav.username,
            &webdav.password,
            profile.allow_insecure_local_http,
        )
        .await
        .map_err(CommandErrorDto::from)?;
        return Ok(true);
    }
    Ok(false)
}

#[tauri::command]
pub fn webdav_disconnect(state: State<'_, Arc<AppState>>) -> Result<(), CommandErrorDto> {
    use_cases::webdav_disconnect(&state).map_err(Into::into)
}
