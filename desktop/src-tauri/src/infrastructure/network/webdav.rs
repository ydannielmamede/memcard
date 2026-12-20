use std::time::Duration;

use chrono::Utc;
use quick_xml::events::Event;
use quick_xml::reader::Reader;
use reqwest::header::{ALLOW, CONTENT_TYPE};
use reqwest::{Method, StatusCode};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::WebDavTestResultDto;
use crate::domain::redaction::redact_secrets;

use super::url_policy::{
    build_http_client, canonical_base_url, map_reqwest_error, parse_retry_after_secs,
    read_body_limited, validate_base_url,
};

const WEBDAV_CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
const WEBDAV_TIMEOUT: Duration = Duration::from_secs(15);
const MAX_WEBDAV_RESPONSE_BYTES: usize = 4 * 1024 * 1024;

const PROPFIND_BODY: &str = r#"<?xml version="1.0" encoding="utf-8" ?>
<d:propfind xmlns:d="DAV:">
  <d:prop>
    <d:displayname/>
    <d:resourcetype/>
  </d:prop>
</d:propfind>"#;

/// Testa conectividade WebDAV com `OPTIONS` e lista entradas de primeiro nível via `PROPFIND` (`Depth: 1`).
pub async fn test_and_list_webdav(
    base_url: &str,
    username: &str,
    password: &str,
    allow_insecure_local_http: bool,
) -> AppResult<WebDavTestResultDto> {
    let base = validate_base_url(base_url, allow_insecure_local_http)?;
    let canonical = canonical_base_url(&base);

    let client = build_http_client(
        &base,
        allow_insecure_local_http,
        WEBDAV_CONNECT_TIMEOUT,
        WEBDAV_TIMEOUT,
    )?;

    let user = username.trim();
    let use_auth = !user.is_empty() || !password.is_empty();

    // 1. OPTIONS para inspecionar métodos suportados.
    let mut opt_req = client.request(Method::OPTIONS, base.clone());
    if use_auth {
        opt_req = opt_req.basic_auth(user, Some(password));
    }

    let opt_resp = opt_req
        .send()
        .await
        .map_err(|err| map_reqwest_error(err, "WebDAV OPTIONS"))?;

    let opt_status = opt_resp.status();
    check_webdav_status(opt_status, opt_resp.headers(), "WebDAV OPTIONS")?;

    let methods = parse_allow_header(opt_resp.headers());

    // 2. PROPFIND Depth: 1 para validar suporte real a listagem WebDAV.
    let propfind_method = Method::from_bytes(b"PROPFIND")
        .map_err(|_| DomainError::Unexpected("Falha ao construir método PROPFIND.".to_string()))?;

    let mut prop_req = client
        .request(propfind_method, base.clone())
        .header("Depth", "1")
        .header(CONTENT_TYPE, "application/xml; charset=utf-8")
        .body(PROPFIND_BODY);
    if use_auth {
        prop_req = prop_req.basic_auth(user, Some(password));
    }

    let prop_resp = prop_req
        .send()
        .await
        .map_err(|err| map_reqwest_error(err, "WebDAV PROPFIND"))?;

    let prop_status = prop_resp.status();
    check_webdav_status(prop_status, prop_resp.headers(), "WebDAV PROPFIND")?;

    if prop_status.as_u16() != 207 && !prop_status.is_success() {
        return Err(DomainError::Network(format!(
            "Servidor WebDAV retornou HTTP {} em PROPFIND.",
            prop_status.as_u16()
        )));
    }

    let body_bytes =
        read_body_limited(prop_resp, MAX_WEBDAV_RESPONSE_BYTES, "WebDAV PROPFIND").await?;
    let xml = std::str::from_utf8(&body_bytes).map_err(|_| {
        DomainError::ServerIncompatible(
            "Resposta XML WebDAV contém encoding UTF-8 inválido.".to_string(),
        )
    })?;

    let entry_count = count_webdav_responses(xml)?;

    Ok(WebDavTestResultDto {
        ok: true,
        base_url: canonical,
        methods,
        entry_count: Some(entry_count),
        message: format!("WebDAV respondeu com {entry_count} entrada(s) em Depth: 1."),
        checked_at: Utc::now().to_rfc3339(),
    })
}

fn check_webdav_status(
    status: StatusCode,
    headers: &reqwest::header::HeaderMap,
    context: &str,
) -> AppResult<()> {
    if status == StatusCode::UNAUTHORIZED || status == StatusCode::FORBIDDEN {
        return Err(DomainError::AuthInvalidToken(format!(
            "Credenciais WebDAV inválidas ou sem permissão em {context} (HTTP {}).",
            status.as_u16()
        )));
    }
    if status == StatusCode::TOO_MANY_REQUESTS {
        let retry_after_secs = parse_retry_after_secs(headers);
        return Err(DomainError::RateLimited {
            message: format!("Limite de requisições atingido em {context}."),
            retry_after_secs,
        });
    }
    if context == "WebDAV OPTIONS" && status == StatusCode::METHOD_NOT_ALLOWED {
        return Ok(());
    }
    if status.is_server_error() {
        return Err(DomainError::Network(format!(
            "Erro interno no servidor WebDAV em {context} (HTTP {}).",
            status.as_u16()
        )));
    }
    if !status.is_success() && status.as_u16() != 207 {
        return Err(DomainError::Network(format!(
            "Servidor WebDAV retornou HTTP {} em {context}.",
            status.as_u16()
        )));
    }
    Ok(())
}

fn parse_allow_header(headers: &reqwest::header::HeaderMap) -> Vec<String> {
    let mut methods: Vec<String> = Vec::new();
    for value in headers.get_all(ALLOW) {
        if let Ok(raw) = value.to_str() {
            for item in raw.split(',') {
                let m = item.trim().to_ascii_uppercase();
                if !m.is_empty() && !methods.contains(&m) {
                    methods.push(m);
                }
            }
        }
    }
    methods
}

fn count_webdav_responses(xml: &str) -> AppResult<usize> {
    let mut reader = Reader::from_str(xml);
    reader.config_mut().trim_text(true);

    let mut count = 0usize;
    loop {
        match reader.read_event() {
            Ok(Event::Start(e)) | Ok(Event::Empty(e)) => {
                if e.name()
                    .local_name()
                    .into_inner()
                    .eq_ignore_ascii_case("response")
                {
                    count += 1;
                }
            }
            Ok(Event::Eof) => break,
            Ok(_) => {}
            Err(err) => {
                return Err(DomainError::ServerIncompatible(format!(
                    "XML WebDAV inválido: {}",
                    redact_secrets(&err.to_string())
                )));
            }
        }
    }
    Ok(count)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    type DavHandler = Arc<
        dyn Fn(&str) -> (u16, &'static str, Vec<(&'static str, &'static str)>, String)
            + Send
            + Sync,
    >;

    async fn spawn_dav_server(handler: DavHandler) -> (String, tokio::task::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();

        let task = tokio::spawn(async move {
            loop {
                let Ok((mut socket, _)) = listener.accept().await else {
                    break;
                };
                let handler = Arc::clone(&handler);
                tokio::spawn(async move {
                    let mut buf = vec![0u8; 8192];
                    let n = match socket.read(&mut buf).await {
                        Ok(n) if n > 0 => n,
                        _ => return,
                    };
                    let raw = String::from_utf8_lossy(&buf[..n]);
                    let first_line = raw.lines().next().unwrap_or("");
                    let method = first_line.split_whitespace().next().unwrap_or("GET");

                    let (status, reason, headers, body) = handler(method);
                    let mut resp = format!(
                        "HTTP/1.1 {status} {reason}\r\nContent-Length: {}\r\nConnection: close\r\n",
                        body.len()
                    );
                    for (k, v) in headers {
                        resp.push_str(&format!("{k}: {v}\r\n"));
                    }
                    resp.push_str("\r\n");
                    resp.push_str(&body);
                    let _ = socket.write_all(resp.as_bytes()).await;
                });
            }
        });

        (format!("http://{addr}/dav"), task)
    }

    #[tokio::test]
    async fn options_and_propfind_count_three_responses() {
        let handler: DavHandler = Arc::new(|method| match method {
            "OPTIONS" => (
                200,
                "OK",
                vec![("Allow", "OPTIONS, PROPFIND, GET, PUT")],
                String::new(),
            ),
            "PROPFIND" => (
                207,
                "Multi-Status",
                vec![("Content-Type", "application/xml; charset=utf-8")],
                r#"<?xml version="1.0" encoding="utf-8"?>
<d:multistatus xmlns:d="DAV:">
  <d:response><d:href>/dav/</d:href></d:response>
  <d:response><d:href>/dav/snes/</d:href></d:response>
  <d:response><d:href>/dav/gba/</d:href></d:response>
</d:multistatus>"#
                    .to_string(),
            ),
            _ => (405, "Method Not Allowed", vec![], String::new()),
        });

        let (base_url, handle) = spawn_dav_server(handler).await;
        let result = test_and_list_webdav(&base_url, "memcard", "super_secret_pw", true)
            .await
            .unwrap();

        assert!(result.ok);
        assert_eq!(result.entry_count, Some(3));
        assert!(result.methods.contains(&"PROPFIND".to_string()));
        assert!(result.methods.contains(&"OPTIONS".to_string()));

        handle.abort();
    }

    #[tokio::test]
    async fn unauthorized_webdav_does_not_leak_password() {
        let handler: DavHandler = Arc::new(|_| {
            (
                401,
                "Unauthorized",
                vec![("WWW-Authenticate", "Basic realm=\"WebDAV\"")],
                "Denied".to_string(),
            )
        });

        let (base_url, handle) = spawn_dav_server(handler).await;
        let secret_pw = "ultra_secret_dav_password_42";

        let err = test_and_list_webdav(&base_url, "memcard", secret_pw, true)
            .await
            .unwrap_err();
        assert!(matches!(err, DomainError::AuthInvalidToken(_)));
        let msg = err.to_dto().message;
        assert!(!msg.contains(secret_pw));
        assert!(!msg.to_ascii_lowercase().contains("authorization"));

        handle.abort();
    }
}
