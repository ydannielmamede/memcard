use std::time::Duration;

use reqwest::header::AUTHORIZATION;
use serde::{Deserialize, Serialize};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::redaction::redact_secrets;

use super::url_policy::{build_http_client, join_endpoint, validate_base_url};

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DevicePairingStart {
    pub code: String,
    pub polling_secret: String,
    pub expires_at: String,
    pub approval_url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DevicePairingWebDav {
    #[serde(rename = "base_url", alias = "baseUrl")]
    pub base_url: String,
    pub username: String,
    pub password: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum DevicePairingPoll {
    Pending,
    Paired { webdav: DevicePairingWebDav },
}

#[derive(Serialize)]
struct StartRequest<'a> {
    device_name: &'a str,
}

#[derive(Deserialize)]
struct StartResponse {
    ok: bool,
    code: String,
    polling_secret: String,
    expires_at: String,
    approval_url: String,
    detail: Option<String>,
}

pub async fn start_pairing(
    base_url: &str,
    device_name: &str,
    allow_insecure_local_http: bool,
) -> AppResult<DevicePairingStart> {
    let base = validate_base_url(base_url, allow_insecure_local_http)?;
    let url = join_endpoint(&base, "/api/v1/device-pairings/")?;
    let client = build_http_client(
        &base,
        allow_insecure_local_http,
        Duration::from_secs(10),
        Duration::from_secs(20),
    )?;
    let response = client
        .post(url)
        .json(&StartRequest { device_name })
        .send()
        .await
        .map_err(|e| {
            DomainError::Network(format!(
                "Não foi possível iniciar pareamento: {}",
                redact_secrets(&e.to_string())
            ))
        })?;
    if response.status().as_u16() != 201 {
        return Err(DomainError::Network(format!(
            "Painel recusou iniciar pareamento (HTTP {}).",
            response.status().as_u16()
        )));
    }
    let raw: StartResponse = response.json().await.map_err(|e| {
        DomainError::ServerIncompatible(format!(
            "Resposta inválida do pareamento: {}",
            redact_secrets(&e.to_string())
        ))
    })?;
    if !raw.ok || raw.code.is_empty() || raw.polling_secret.len() < 32 {
        return Err(DomainError::ServerIncompatible(raw.detail.unwrap_or_else(
            || "Resposta incompleta do pareamento.".to_string(),
        )));
    }
    let approval = base
        .join(&raw.approval_url)
        .map_err(|_| DomainError::ServerIncompatible("URL de aprovação inválida.".to_string()))?;
    if approval.origin() != base.origin() || approval.scheme() != base.scheme() {
        return Err(DomainError::PermissionDenied(
            "Painel devolveu URL de aprovação fora da origem configurada.".to_string(),
        ));
    }
    Ok(DevicePairingStart {
        code: raw.code,
        polling_secret: raw.polling_secret,
        expires_at: raw.expires_at,
        approval_url: approval.to_string(),
    })
}

pub async fn poll_pairing(
    base_url: &str,
    secret: &str,
    allow_insecure_local_http: bool,
) -> AppResult<DevicePairingPoll> {
    let base = validate_base_url(base_url, allow_insecure_local_http)?;
    let url = join_endpoint(&base, "/api/v1/device-pairings/poll/")?;
    let client = build_http_client(
        &base,
        allow_insecure_local_http,
        Duration::from_secs(10),
        Duration::from_secs(20),
    )?;
    let response = client
        .get(url)
        .header(AUTHORIZATION, format!("Pairing {secret}"))
        .send()
        .await
        .map_err(|e| {
            DomainError::Network(format!(
                "Falha ao consultar pareamento: {}",
                redact_secrets(&e.to_string())
            ))
        })?;
    if response.status().as_u16() == 202 {
        return Ok(DevicePairingPoll::Pending);
    }
    if response.status().as_u16() == 410 {
        return Err(DomainError::Conflict(
            "Este pareamento expirou ou já foi consumido. Inicie outro.".to_string(),
        ));
    }
    if !response.status().is_success() {
        return Err(DomainError::Network(format!(
            "Consulta de pareamento falhou (HTTP {}).",
            response.status()
        )));
    }
    let raw: DevicePairingPoll = response.json().await.map_err(|e| {
        DomainError::ServerIncompatible(format!(
            "Resposta inválida do pareamento: {}",
            redact_secrets(&e.to_string())
        ))
    })?;
    Ok(raw)
}
