use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::CommandErrorDto;
use crate::domain::models::{
    ConflictsListDto, ConnectionTestResultDto, GameDetailDto, GamesPageDto, OperationRecordDto,
    OverviewSnapshotDto, ServerPairingPollResultDto, ServerProfileDto, StorageSnapshotDto,
};
use crate::infrastructure::network::device_pairing::{
    cancel_pairing, poll_pairing, start_pairing, DevicePairingPoll, DevicePairingStart,
};
use crate::ports::server::{GamesQuery, ScanTriggerOptions};

#[tauri::command]
pub async fn server_test_connection(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    token: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<ConnectionTestResultDto, CommandErrorDto> {
    use_cases::server_test_connection(
        &state,
        &base_url,
        &token,
        allow_insecure_local_http.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_connect(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    token: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<ServerProfileDto, CommandErrorDto> {
    use_cases::server_connect(
        &state,
        &base_url,
        &token,
        allow_insecure_local_http.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_disconnect(state: State<'_, Arc<AppState>>) -> Result<(), CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || use_cases::server_disconnect(&state).map_err(Into::into))
        .await
        .map_err(|e| crate::domain::errors::DomainError::Unexpected(e.to_string()).to_dto())?
}

#[tauri::command]
pub async fn server_pairing_start(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    device_name: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<DevicePairingStart, CommandErrorDto> {
    let allow_http = allow_insecure_local_http.unwrap_or(false);
    use_cases::persist_allow_insecure_http_if_needed(&state, allow_http, &base_url)
        .map_err(CommandErrorDto::from)?;
    let pairing = start_pairing(&base_url, &device_name, "desktop", allow_http)
        .await
        .map_err(CommandErrorDto::from)?;
    let _ = std::process::Command::new("xdg-open")
        .arg(&pairing.approval_url)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn();
    Ok(pairing)
}

#[tauri::command]
pub async fn server_pairing_poll(
    state: State<'_, Arc<AppState>>,
    base_url: String,
    polling_secret: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<ServerPairingPollResultDto, CommandErrorDto> {
    let allow_http = allow_insecure_local_http.unwrap_or(false);
    match poll_pairing(&base_url, &polling_secret, allow_http)
        .await
        .map_err(CommandErrorDto::from)?
    {
        DevicePairingPoll::Pending => Ok(ServerPairingPollResultDto {
            paired: false,
            profile: None,
            webdav_available: false,
        }),
        DevicePairingPoll::PairedDesktop {
            api_token,
            webdav_available,
            ..
        } => {
            use_cases::persist_allow_insecure_http_if_needed(&state, allow_http, &base_url)
                .map_err(CommandErrorDto::from)?;
            let profile =
                use_cases::server_connect(&state, &base_url, &api_token.token, allow_http)
                    .await
                    .map_err(CommandErrorDto::from)?;
            Ok(ServerPairingPollResultDto {
                paired: true,
                profile: Some(profile),
                webdav_available,
            })
        }
        DevicePairingPoll::PairedWebDav { .. } => Err(CommandErrorDto::from(
            crate::domain::errors::DomainError::ServerIncompatible(
                "Resposta inesperada: pareamento retornou apenas WebDAV.".to_string(),
            ),
        )),
    }
}

#[tauri::command]
pub async fn server_pairing_cancel(
    base_url: String,
    polling_secret: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<(), CommandErrorDto> {
    cancel_pairing(
        &base_url,
        &polling_secret,
        allow_insecure_local_http.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_claim_deep_link_pairing(
    state: State<'_, Arc<AppState>>,
    server_url: String,
    code: String,
    device_name: String,
    allow_insecure_local_http: Option<bool>,
) -> Result<ServerPairingPollResultDto, CommandErrorDto> {
    let allow_http = allow_insecure_local_http.unwrap_or(false);
    let validated = crate::infrastructure::network::url_policy::validate_base_url(
        &server_url,
        allow_http,
    )
    .map_err(CommandErrorDto::from)?;
    let clean_url = validated.as_str().trim_end_matches('/').to_string();
    let claim_url = validated
        .join("api/v1/device-pairings/claim/")
        .map_err(|e| {
            CommandErrorDto::from(crate::domain::errors::DomainError::Validation(format!(
                "URL de pareamento inválida: {e}"
            )))
        })?;
    let client = crate::infrastructure::network::url_policy::build_http_client(
        &validated,
        allow_http,
        std::time::Duration::from_secs(6),
        std::time::Duration::from_secs(12),
    )
    .map_err(CommandErrorDto::from)?;

    let resp = client
        .post(claim_url)
        .json(&serde_json::json!({
            "code": code.trim().to_ascii_uppercase().replace('-', ""),
            "device_name": device_name.trim(),
        }))
        .send()
        .await
        .map_err(|e| {
            CommandErrorDto::from(crate::infrastructure::network::url_policy::map_reqwest_error(
                e,
                "pareamento por link",
            ))
        })?;

    let status = resp.status();
    let body_bytes = crate::infrastructure::network::url_policy::read_body_limited(
        resp,
        1024 * 1024,
        "/api/v1/device-pairings/claim/",
    )
        .await
        .map_err(CommandErrorDto::from)?;
    let payload: serde_json::Value = serde_json::from_slice(&body_bytes).map_err(|e| {
        CommandErrorDto::from(crate::domain::errors::DomainError::ServerIncompatible(format!(
            "Resposta inválida: {e}"
        )))
    })?;

    if !status.is_success() || !payload.get("ok").and_then(|v| v.as_bool()).unwrap_or(false) {
        let msg = payload
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("Código inválido ou expirado.");
        return Err(CommandErrorDto::from(crate::domain::errors::DomainError::Validation(format!(
            "Não foi possível concluir o pareamento: {msg}"
        ))));
    }

    let token = payload
        .pointer("/api_token/token")
        .and_then(|v| v.as_str())
        .ok_or_else(|| {
            CommandErrorDto::from(crate::domain::errors::DomainError::ServerIncompatible(
                "Token ausente na resposta de pareamento.".to_string(),
            ))
        })?
        .to_string();
    let webdav_available = payload
        .get("webdav_available")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);

    use_cases::persist_allow_insecure_http_if_needed(&state, allow_http, &clean_url)
        .map_err(CommandErrorDto::from)?;
    let profile = use_cases::server_connect(&state, &clean_url, &token, allow_http)
        .await
        .map_err(CommandErrorDto::from)?;
    Ok(ServerPairingPollResultDto {
        paired: true,
        profile: Some(profile),
        webdav_available,
    })
}

#[tauri::command]
pub async fn server_get_overview(
    state: State<'_, Arc<AppState>>,
    force_refresh: Option<bool>,
    cache_only: Option<bool>,
) -> Result<OverviewSnapshotDto, CommandErrorDto> {
    use_cases::server_get_overview(
        &state,
        force_refresh.unwrap_or(false),
        cache_only.unwrap_or(false),
    )
    .await
    .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_games(
    state: State<'_, Arc<AppState>>,
    query: Option<String>,
    platform: Option<String>,
    sort: Option<String>,
    favorites_only: Option<bool>,
    page: Option<i64>,
    per_page: Option<i64>,
) -> Result<GamesPageDto, CommandErrorDto> {
    let params = GamesQuery {
        query,
        platform,
        sort,
        favorites_only: favorites_only.unwrap_or(false),
        page: page.unwrap_or(1),
        per_page: per_page.unwrap_or(30),
    };
    use_cases::server_list_games(&state, params)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_game_detail(
    state: State<'_, Arc<AppState>>,
    game_id: i64,
) -> Result<GameDetailDto, CommandErrorDto> {
    use_cases::server_get_game_detail(&state, game_id)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_list_conflicts(
    state: State<'_, Arc<AppState>>,
    status: Option<String>,
) -> Result<ConflictsListDto, CommandErrorDto> {
    use_cases::server_list_conflicts(&state, status.as_deref().unwrap_or("open"))
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_get_storage(
    state: State<'_, Arc<AppState>>,
) -> Result<StorageSnapshotDto, CommandErrorDto> {
    use_cases::server_get_storage(&state)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn server_trigger_scan(
    state: State<'_, Arc<AppState>>,
    full: Option<bool>,
    notify: Option<bool>,
    prune: Option<bool>,
    fetch_covers: Option<bool>,
) -> Result<OperationRecordDto, CommandErrorDto> {
    let options = ScanTriggerOptions {
        full: full.unwrap_or(false),
        notify: notify.unwrap_or(true),
        prune: prune.unwrap_or(false),
        fetch_covers: fetch_covers.unwrap_or(false),
    };
    use_cases::server_trigger_scan(&state, options)
        .await
        .map_err(Into::into)
}
