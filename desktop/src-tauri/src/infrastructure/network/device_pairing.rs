use std::time::Duration;

use reqwest::header::AUTHORIZATION;
use serde::{Deserialize, Serialize};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::redaction::redact_secrets;

use super::url_policy::{build_http_client, join_endpoint, validate_base_url};

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DevicePairingStart {
    pub kind: String,
    pub device_name: String,
    pub code: String,
    pub polling_secret: String,
    pub expires_at: String,
    pub approval_url: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PairedDeviceInfo {
    pub id: i64,
    pub name: String,
    pub slug: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PairedApiTokenInfo {
    pub token: String,
    pub prefix: String,
    pub scopes: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DevicePairingWebDav {
    #[serde(rename = "base_url", alias = "baseUrl")]
    pub base_url: String,
    pub username: String,
    pub password: String,
    #[serde(default)]
    pub mode: Option<String>,
}

#[derive(Debug, Clone)]
pub enum DevicePairingPoll {
    Pending,
    PairedDesktop {
        device: PairedDeviceInfo,
        api_token: PairedApiTokenInfo,
        webdav_available: bool,
    },
    PairedWebDav {
        webdav: DevicePairingWebDav,
    },
}

#[derive(Serialize)]
struct StartRequest<'a> {
    device_name: &'a str,
    kind: &'a str,
}

#[derive(Deserialize)]
struct StartResponse {
    ok: bool,
    #[serde(default)]
    kind: Option<String>,
    #[serde(default)]
    device_name: Option<String>,
    code: String,
    polling_secret: String,
    expires_at: String,
    approval_url: String,
    detail: Option<String>,
}

#[derive(Deserialize)]
struct PollPairedResponse {
    status: String,
    #[serde(default)]
    kind: Option<String>,
    #[serde(default)]
    device: Option<PairedDeviceInfo>,
    #[serde(default)]
    api_token: Option<PairedApiTokenInfo>,
    #[serde(default)]
    webdav_available: bool,
    #[serde(default)]
    webdav: Option<DevicePairingWebDav>,
}

#[derive(Deserialize)]
struct ErrorPayload {
    #[serde(default)]
    error: Option<String>,
}

#[derive(Deserialize)]
struct WebDavPairResponse {
    ok: bool,
    webdav: DevicePairingWebDav,
}

pub async fn start_pairing(
    base_url: &str,
    device_name: &str,
    kind: &str,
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
    let clean_name = if device_name.trim().is_empty() {
        "MemCard Desktop"
    } else {
        device_name.trim()
    };
    let clean_kind = if kind.trim().eq_ignore_ascii_case("webdav") {
        "webdav"
    } else {
        "desktop"
    };
    let response = client
        .post(url)
        .json(&StartRequest {
            device_name: clean_name,
            kind: clean_kind,
        })
        .send()
        .await
        .map_err(|e| {
            DomainError::Network(format!(
                "Não foi possível iniciar pareamento: {}",
                redact_secrets(&e.to_string())
            ))
        })?;
    if response.status().as_u16() == 429 {
        return Err(DomainError::RateLimited {
            message: "Muitas tentativas de pareamento. Aguarde um minuto e tente novamente."
                .to_string(),
            retry_after_secs: Some(60),
        });
    }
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
        kind: raw.kind.unwrap_or_else(|| clean_kind.to_string()),
        device_name: raw
            .device_name
            .unwrap_or_else(|| clean_name.to_string()),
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
    let status = response.status().as_u16();
    if status == 202 {
        return Ok(DevicePairingPoll::Pending);
    }
    if status == 410 {
        let err_code = response
            .json::<ErrorPayload>()
            .await
            .ok()
            .and_then(|p| p.error)
            .unwrap_or_default();
        let message = match err_code.as_str() {
            "cancelled" => "Este pareamento foi cancelado. Inicie um novo para conectar.",
            "consumed" => "Este pareamento já foi concluído anteriormente. Inicie outro se necessário.",
            _ => "Este pareamento expirou ou é inválido. Inicie outro para tentar novamente.",
        };
        return Err(DomainError::Conflict(message.to_string()));
    }
    if status == 429 {
        return Err(DomainError::RateLimited {
            message: "Muitas consultas de pareamento. Aguarde alguns segundos.".to_string(),
            retry_after_secs: Some(5),
        });
    }
    if status == 503 {
        return Err(DomainError::Network(
            "Serviço WebDAV ainda não está pronto no painel. A aprovação foi preservada; tente novamente."
                .to_string(),
        ));
    }
    if !response.status().is_success() {
        return Err(DomainError::Network(format!(
            "Consulta de pareamento falhou (HTTP {status})."
        )));
    }
    let raw: PollPairedResponse = response.json().await.map_err(|e| {
        DomainError::ServerIncompatible(format!(
            "Resposta inválida do pareamento: {}",
            redact_secrets(&e.to_string())
        ))
    })?;
    if raw.status != "paired" {
        return Ok(DevicePairingPoll::Pending);
    }
    if let (Some(device), Some(api_token)) = (raw.device, raw.api_token) {
        return Ok(DevicePairingPoll::PairedDesktop {
            device,
            api_token,
            webdav_available: raw.webdav_available,
        });
    }
    if let Some(webdav) = raw.webdav {
        return Ok(DevicePairingPoll::PairedWebDav { webdav });
    }
    let _ = raw.kind;
    Err(DomainError::ServerIncompatible(
        "Resposta de pareamento sem credencial emitida.".to_string(),
    ))
}

pub async fn cancel_pairing(
    base_url: &str,
    secret: &str,
    allow_insecure_local_http: bool,
) -> AppResult<()> {
    let base = validate_base_url(base_url, allow_insecure_local_http)?;
    let url = join_endpoint(&base, "/api/v1/device-pairings/cancel/")?;
    let client = build_http_client(
        &base,
        allow_insecure_local_http,
        Duration::from_secs(10),
        Duration::from_secs(15),
    )?;
    let response = client
        .post(url)
        .header(AUTHORIZATION, format!("Pairing {secret}"))
        .send()
        .await
        .map_err(|e| {
            DomainError::Network(format!(
                "Falha ao cancelar pareamento: {}",
                redact_secrets(&e.to_string())
            ))
        })?;
    let status = response.status().as_u16();
    if status == 200 || status == 410 {
        return Ok(());
    }
    Err(DomainError::Network(format!(
        "Não foi possível cancelar pareamento (HTTP {status})."
    )))
}

pub async fn pair_webdav_with_token(
    base_url: &str,
    api_token: &str,
    allow_insecure_local_http: bool,
) -> AppResult<DevicePairingWebDav> {
    let base = validate_base_url(base_url, allow_insecure_local_http)?;
    let url = join_endpoint(&base, "/api/v1/device-pairings/webdav/")?;
    let client = build_http_client(
        &base,
        allow_insecure_local_http,
        Duration::from_secs(10),
        Duration::from_secs(20),
    )?;
    let response = client
        .post(url)
        .bearer_auth(api_token.trim())
        .send()
        .await
        .map_err(|e| {
            DomainError::Network(format!(
                "Falha ao parear arquivos WebDAV: {}",
                redact_secrets(&e.to_string())
            ))
        })?;
    let status = response.status().as_u16();
    if status == 401 {
        let code = response
            .json::<ErrorPayload>()
            .await
            .ok()
            .and_then(|p| p.error)
            .unwrap_or_default();
        if code == "token_revoked" {
            return Err(DomainError::AuthRevoked(
                "Este dispositivo foi revogado no painel.".to_string(),
            ));
        }
        return Err(DomainError::AuthInvalidToken(
            "Token não autorizado para parear WebDAV.".to_string(),
        ));
    }
    if status == 503 {
        return Err(DomainError::Network(
            "WebDAV não está configurado no painel. Seu acesso ao painel permanece ativo; tente novamente após configurar o servidor."
                .to_string(),
        ));
    }
    if !response.status().is_success() {
        return Err(DomainError::Network(format!(
            "Pareamento WebDAV falhou (HTTP {status})."
        )));
    }
    let parsed: WebDavPairResponse = response.json().await.map_err(|e| {
        DomainError::ServerIncompatible(format!(
            "Resposta inválida do pareamento WebDAV: {}",
            redact_secrets(&e.to_string())
        ))
    })?;
    if !parsed.ok || parsed.webdav.base_url.trim().is_empty() {
        return Err(DomainError::ServerIncompatible(
            "Resposta WebDAV incompleta.".to_string(),
        ));
    }
    Ok(parsed.webdav)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    async fn spawn_mock_server(responses: Vec<(u16, String)>) -> (String, tokio::task::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").await.expect("bind");
        let addr = listener.local_addr().expect("addr");
        let handle = tokio::spawn(async move {
            for (status, body) in responses {
                let Ok((mut stream, _)) = listener.accept().await else {
                    break;
                };
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf).await;
                let reason = match status {
                    200 => "OK",
                    201 => "Created",
                    202 => "Accepted",
                    401 => "Unauthorized",
                    410 => "Gone",
                    503 => "Service Unavailable",
                    _ => "Error",
                };
                let reply = format!(
                    "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                let _ = stream.write_all(reply.as_bytes()).await;
                let _ = stream.shutdown().await;
            }
        });
        (format!("http://{addr}"), handle)
    }

    #[tokio::test]
    async fn start_pairing_rejects_cross_origin_approval_url() {
        let body = serde_json::json!({
            "ok": true,
            "kind": "desktop",
            "device_name": "Linux",
            "code": "ABCD2345",
            "polling_secret": "s".repeat(40),
            "expires_at": "2026-12-25T12:00:00Z",
            "approval_url": "https://evil.example/steal"
        })
        .to_string();
        let (url, _h) = spawn_mock_server(vec![(201, body)]).await;
        let err = start_pairing(&url, "Linux", "desktop", true)
            .await
            .expect_err("must reject cross-origin");
        assert!(matches!(err, DomainError::PermissionDenied(_)));
    }

    #[tokio::test]
    async fn desktop_pairing_full_poll_and_cancel_states() {
        let secret = "x".repeat(40);
        let start_body = serde_json::json!({
            "ok": true,
            "kind": "desktop",
            "device_name": "MyPC",
            "code": "WXYZ6789",
            "polling_secret": secret,
            "expires_at": "2026-12-25T12:05:00Z",
            "approval_url": "/device-pairing/?code=WXYZ6789"
        })
        .to_string();
        let paired_body = serde_json::json!({
            "ok": true,
            "status": "paired",
            "kind": "desktop",
            "device": {"id": 7, "name": "MyPC", "slug": "mypc"},
            "api_token": {"token": "mc_test_secret_token_1234", "prefix": "mc_test_secr", "scopes": ["readonly", "scan", "write", "agent"]},
            "webdav_available": true
        })
        .to_string();
        let (url, _h) = spawn_mock_server(vec![
            (201, start_body),
            (202, r#"{"ok":true,"status":"pending"}"#.to_string()),
            (200, paired_body),
            (410, r#"{"ok":false,"error":"cancelled"}"#.to_string()),
            (200, r#"{"ok":true,"status":"cancelled"}"#.to_string()),
        ])
        .await;

        let started = start_pairing(&url, "MyPC", "desktop", true)
            .await
            .expect("start");
        assert_eq!(started.code, "WXYZ6789");
        assert!(started.approval_url.starts_with(&url));

        let p1 = poll_pairing(&url, &started.polling_secret, true)
            .await
            .expect("pending");
        assert!(matches!(p1, DevicePairingPoll::Pending));

        let p2 = poll_pairing(&url, &started.polling_secret, true)
            .await
            .expect("paired");
        match p2 {
            DevicePairingPoll::PairedDesktop {
                device,
                api_token,
                webdav_available,
            } => {
                assert_eq!(device.id, 7);
                assert_eq!(api_token.scopes, vec!["readonly", "scan", "write", "agent"]);
                assert!(webdav_available);
            }
            _ => panic!("expected PairedDesktop"),
        }

        let err = poll_pairing(&url, &started.polling_secret, true)
            .await
            .expect_err("cancelled");
        assert!(matches!(err, DomainError::Conflict(_)));
        assert!(err.to_string().contains("cancelado"));

        cancel_pairing(&url, &started.polling_secret, true)
            .await
            .expect("cancel ok");
    }

    #[tokio::test]
    async fn pair_webdav_with_token_handles_success_and_revoked() {
        let ok_body = serde_json::json!({
            "ok": true,
            "webdav": {
                "base_url": "http://127.0.0.1:8080",
                "username": "desktop-mypc",
                "password": "secret",
                "mode": "per_device"
            }
        })
        .to_string();
        let (url, _h) = spawn_mock_server(vec![
            (200, ok_body),
            (401, r#"{"ok":false,"error":"token_revoked"}"#.to_string()),
        ])
        .await;

        let dav = pair_webdav_with_token(&url, "mc_tok", true)
            .await
            .expect("webdav pair");
        assert_eq!(dav.username, "desktop-mypc");
        assert_eq!(dav.mode.as_deref(), Some("per_device"));

        let err = pair_webdav_with_token(&url, "mc_tok", true)
            .await
            .expect_err("revoked");
        assert!(matches!(err, DomainError::AuthRevoked(_)));
    }
}
