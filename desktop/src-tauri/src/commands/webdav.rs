use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    CREDENTIAL_REF_MEMCARD_TOKEN, WebDavProfileDto, WebDavTestResultDto,
};
use crate::infrastructure::network::device_pairing::{
    pair_webdav_with_token, start_pairing, poll_pairing, DevicePairingPoll, DevicePairingStart,
};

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
    let pairing = start_pairing(
        &profile.base_url,
        &device_name,
        "webdav",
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
    let result = poll_pairing(
        &profile.base_url,
        &polling_secret,
        profile.allow_insecure_local_http,
    )
    .await
    .map_err(CommandErrorDto::from)?;
    if let DevicePairingPoll::PairedWebDav { webdav } = &result {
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
pub async fn webdav_pair_from_panel(
    state: State<'_, Arc<AppState>>,
) -> Result<WebDavTestResultDto, CommandErrorDto> {
    let profile = state
        .repo
        .get_server_profile()
        .map_err(CommandErrorDto::from)?
        .ok_or_else(|| {
            crate::domain::errors::DomainError::Validation(
                "Conecte primeiro ao painel MemCard.".to_string(),
            )
        })?;
    let token = state
        .credentials
        .get(CREDENTIAL_REF_MEMCARD_TOKEN)
        .map_err(CommandErrorDto::from)?
        .ok_or_else(|| {
            crate::domain::errors::DomainError::AuthInvalidToken(
                "Token local não encontrado no chaveiro.".to_string(),
            )
        })?;
    let webdav = pair_webdav_with_token(
        &profile.base_url,
        &token,
        profile.allow_insecure_local_http,
    )
    .await
    .map_err(CommandErrorDto::from)?;
    use_cases::webdav_save_and_test(
        &state,
        &webdav.base_url,
        &webdav.username,
        &webdav.password,
        profile.allow_insecure_local_http,
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub fn webdav_disconnect(state: State<'_, Arc<AppState>>) -> Result<(), CommandErrorDto> {
    use_cases::webdav_disconnect(&state).map_err(Into::into)
}

#[tauri::command]
pub async fn webdav_test_subpath(
    state: State<'_, Arc<AppState>>,
    subpath: String,
) -> Result<WebDavTestResultDto, CommandErrorDto> {
    let profile = state
        .repo
        .get_webdav_profile()
        .map_err(CommandErrorDto::from)?
        .ok_or_else(|| {
            crate::domain::errors::DomainError::Validation(
                "Configure o WebDAV primeiro para testar a pasta.".to_string(),
            )
        })?;
    let password = state
        .credentials
        .get(crate::domain::models::CREDENTIAL_REF_WEBDAV_PASSWORD)
        .map_err(CommandErrorDto::from)?
        .unwrap_or_default();
    let clean_sub = subpath.trim().trim_matches('/');
    let url = if clean_sub.is_empty() {
        profile.base_url.clone()
    } else {
        format!("{}/{clean_sub}/", profile.base_url.trim_end_matches('/'))
    };
    crate::infrastructure::network::webdav::test_and_list_webdav(
        &url,
        &profile.username,
        &password,
        profile.allow_insecure_local_http,
    )
    .await
    .map_err(Into::into)
}
