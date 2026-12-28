use std::io;
use std::time::Duration;

use reqwest::header::{HeaderMap, RETRY_AFTER};
use reqwest::{redirect, Client, Response};
use url::{Host, Url};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::redaction::redact_secrets;

pub const MAX_REDIRECTS: usize = 5;
pub const USER_AGENT: &str = "MemCardDesktop/0.1.0";

/// Valida e normaliza a URL base de um servidor remoto (MemCard ou WebDAV).
///
/// Regras de segurança:
/// - Rejeita string vazia, URL inválida, credenciais embutidas (`user:pass@`) e esquemas fora de `http`/`https`.
/// - Exige `https://` por padrão.
/// - `http://` só é aceito quando `allow_insecure_local_http == true` E o host é estritamente local/privado
///   (`localhost`, `*.local`, `*.home.arpa`, loopback ou RFC1918).
/// - Remove barras finais redundantes do path.
pub fn validate_base_url(raw: &str, allow_insecure_local_http: bool) -> AppResult<Url> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "A URL do servidor não pode estar vazia.".to_string(),
        ));
    }

    let mut parsed = Url::parse(trimmed).map_err(|err| {
        DomainError::Validation(format!(
            "URL do servidor inválida: {}",
            redact_secrets(&err.to_string())
        ))
    })?;

    if !parsed.username().is_empty() || parsed.password().is_some() {
        return Err(DomainError::Validation(
            "A URL não deve conter usuário ou senha embutidos. Use os campos próprios de credencial."
                .to_string(),
        ));
    }

    if parsed.host().is_none() {
        return Err(DomainError::Validation(
            "A URL do servidor precisa informar um host válido.".to_string(),
        ));
    }

    if parsed.query().is_some() || parsed.fragment().is_some() {
        return Err(DomainError::Validation(
            "A URL base do servidor não deve conter query string ou fragmento.".to_string(),
        ));
    }

    match parsed.scheme() {
        "https" => {}
        "http" => {
            if !allow_insecure_local_http {
                return Err(DomainError::TlsRequired(
                    "Conexões HTTP sem TLS estão bloqueadas por padrão. Use https:// ou ative explicitamente a permissão para rede local."
                        .to_string(),
                ));
            }
            if !is_local_or_private_host(&parsed) {
                return Err(DomainError::TlsRequired(
                    "HTTP sem TLS só é permitido para endereços locais ou privados (localhost, *.local, *.home.arpa, loopback ou RFC1918)."
                        .to_string(),
                ));
            }
        }
        other => {
            return Err(DomainError::Validation(format!(
                "Esquema de URL não suportado: '{other}'. Use https:// ou http:// local."
            )));
        }
    }

    let cleaned_path = parsed.path().trim_end_matches('/').to_string();
    parsed.set_path(&cleaned_path);

    Ok(parsed)
}

/// Retorna a representação canônica da URL base sem barras finais.
pub fn canonical_base_url(url: &Url) -> String {
    url.as_str().trim_end_matches('/').to_string()
}

/// Monta uma URL de endpoint garantindo que não haja barras duplicadas nem perda do prefixo de path.
pub(crate) fn join_endpoint(base: &Url, path: &str) -> AppResult<Url> {
    let base_str = canonical_base_url(base);
    let suffix = path.trim_start_matches('/');
    let joined = if suffix.is_empty() {
        base_str
    } else {
        format!("{base_str}/{suffix}")
    };
    Url::parse(&joined).map_err(|err| {
        DomainError::Validation(format!(
            "Falha ao compor URL do endpoint: {}",
            redact_secrets(&err.to_string())
        ))
    })
}

/// Verifica se o host da URL é estritamente local ou privado (loopback, RFC1918, `localhost`, `*.local`, `*.home.arpa`).
pub fn is_local_or_private_host(url: &Url) -> bool {
    match url.host() {
        Some(Host::Domain(domain)) => {
            let normalized = domain.trim_end_matches('.').to_ascii_lowercase();
            normalized == "localhost"
                || normalized.ends_with(".local")
                || normalized.ends_with(".home.arpa")
        }
        Some(Host::Ipv4(ip)) => ip.is_loopback() || ip.is_private(),
        Some(Host::Ipv6(ip)) => {
            let is_ula = (ip.segments()[0] & 0xfe00) == 0xfc00;
            ip.is_loopback()
                || is_ula
                || ip
                    .to_ipv4_mapped()
                    .map(|v4| v4.is_loopback() || v4.is_private())
                    .unwrap_or(false)
        }
        None => false,
    }
}

/// Política estrita de redirecionamento:
/// - Máximo de 5 saltos.
/// - Bloqueia downgrade HTTPS → HTTP.
/// - Bloqueia HTTP quando não autorizado para host local/privado.
/// - Bloqueia redirecionamento para origem diferente (esquema/host/porta).
pub fn build_redirect_policy(
    expected_origin: &str,
    allow_insecure_local_http: bool,
) -> redirect::Policy {
    let normalized_expected = Url::parse(expected_origin)
        .map(|u| u.origin().ascii_serialization())
        .unwrap_or_else(|_| expected_origin.trim().trim_end_matches('/').to_string());

    redirect::Policy::custom(move |attempt| {
        if attempt.previous().len() >= MAX_REDIRECTS {
            return attempt.error(io::Error::new(
                io::ErrorKind::Other,
                format!("Limite de redirecionamentos excedido (máx. {MAX_REDIRECTS})."),
            ));
        }

        let target = attempt.url();
        let target_scheme = target.scheme();

        if target_scheme != "http" && target_scheme != "https" {
            return attempt.error(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "Redirecionamento para esquema não suportado bloqueado.",
            ));
        }

        let had_https = attempt
            .previous()
            .iter()
            .any(|prev| prev.scheme() == "https");
        if had_https && target_scheme == "http" {
            return attempt.error(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "Downgrade de redirecionamento HTTPS→HTTP bloqueado.",
            ));
        }

        if target_scheme == "http"
            && !(allow_insecure_local_http && is_local_or_private_host(target))
        {
            return attempt.error(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "Redirecionamento para HTTP inseguro bloqueado.",
            ));
        }

        if target.origin().ascii_serialization() != normalized_expected {
            return attempt.error(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "Redirecionamento para origem diferente bloqueado.",
            ));
        }

        attempt.follow()
    })
}

pub(crate) fn build_http_client(
    base_url: &Url,
    allow_insecure_local_http: bool,
    connect_timeout: Duration,
    request_timeout: Duration,
) -> AppResult<Client> {
    use std::collections::HashMap;
    use std::sync::{Mutex, OnceLock};

    static CLIENT_POOL: OnceLock<Mutex<HashMap<(String, bool, u64, u64), Client>>> =
        OnceLock::new();

    let origin = base_url.origin().ascii_serialization();
    let key = (
        origin.clone(),
        allow_insecure_local_http,
        connect_timeout.as_millis() as u64,
        request_timeout.as_millis() as u64,
    );
    let pool = CLIENT_POOL.get_or_init(|| Mutex::new(HashMap::new()));
    if let Ok(guard) = pool.lock() {
        if let Some(cached) = guard.get(&key) {
            return Ok(cached.clone());
        }
    }

    let policy = build_redirect_policy(&origin, allow_insecure_local_http);

    let client = Client::builder()
        .use_rustls_tls()
        .pool_max_idle_per_host(12)
        .connect_timeout(connect_timeout)
        .timeout(request_timeout)
        .user_agent(USER_AGENT)
        .redirect(policy)
        .build()
        .map_err(|err| {
            DomainError::Network(format!(
                "Falha ao inicializar cliente HTTP/TLS: {}",
                redact_secrets(&err.to_string())
            ))
        })?;

    if let Ok(mut guard) = pool.lock() {
        if guard.len() > 24 {
            guard.clear();
        }
        guard.insert(key, client.clone());
    }
    Ok(client)
}

pub(crate) fn parse_retry_after_secs(headers: &HeaderMap) -> Option<u64> {
    headers
        .get(RETRY_AFTER)
        .and_then(|val| val.to_str().ok())
        .and_then(|raw| raw.trim().parse::<u64>().ok())
}

pub(crate) fn map_reqwest_error(err: reqwest::Error, context: &str) -> DomainError {
    let mut full_msg = err.to_string();
    let mut src = std::error::Error::source(&err);
    while let Some(cause) = src {
        full_msg.push_str(": ");
        full_msg.push_str(&cause.to_string());
        src = cause.source();
    }
    let sanitized = redact_secrets(&full_msg);
    if err.is_timeout() {
        return DomainError::Timeout(format!("Tempo esgotado em {context}."));
    }
    if err.is_redirect() {
        let lower = sanitized.to_ascii_lowercase();
        if lower.contains("https→http") || lower.contains("http inseguro") || lower.contains("tls")
        {
            return DomainError::TlsRequired(format!(
                "Redirecionamento inseguro bloqueado em {context}."
            ));
        }
        return DomainError::Network(format!(
            "Redirecionamento bloqueado em {context}: {sanitized}"
        ));
    }
    let lower = sanitized.to_ascii_lowercase();
    if lower.contains("certificate") || lower.contains("tls") || lower.contains("ssl") {
        return DomainError::TlsRequired(format!(
            "Falha de verificação TLS/certificado em {context}: {sanitized}"
        ));
    }
    DomainError::Network(format!("Falha de rede em {context}: {sanitized}"))
}

pub(crate) async fn read_body_limited(
    mut response: Response,
    max_bytes: usize,
    context: &str,
) -> AppResult<Vec<u8>> {
    if let Some(content_len) = response.content_length() {
        if content_len > max_bytes as u64 {
            return Err(DomainError::ServerIncompatible(format!(
                "Resposta de {context} excede o limite de {} bytes.",
                max_bytes
            )));
        }
    }

    let initial_cap = response
        .content_length()
        .map(|len| (len as usize).min(max_bytes))
        .unwrap_or(0);
    let mut buf = Vec::with_capacity(initial_cap);

    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|err| map_reqwest_error(err, context))?
    {
        if buf.len().saturating_add(chunk.len()) > max_bytes {
            return Err(DomainError::ServerIncompatible(format!(
                "Resposta de {context} excede o limite de {} bytes.",
                max_bytes
            )));
        }
        buf.extend_from_slice(&chunk);
    }

    Ok(buf)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    #[test]
    fn rejects_public_http_even_with_opt_in() {
        let err_default = validate_base_url("http://example.com", false).unwrap_err();
        assert!(matches!(err_default, DomainError::TlsRequired(_)));

        let err_opt_in = validate_base_url("http://example.com", true).unwrap_err();
        assert!(matches!(err_opt_in, DomainError::TlsRequired(_)));
    }

    #[test]
    fn rejects_loopback_http_without_opt_in() {
        let err = validate_base_url("http://127.0.0.1:8000", false).unwrap_err();
        assert!(matches!(err, DomainError::TlsRequired(_)));
    }

    #[test]
    fn allows_local_and_private_http_with_opt_in() {
        let valid_local = [
            "http://127.0.0.1:8000/",
            "http://localhost:8000",
            "http://nas.local",
            "http://memcard.home.arpa",
            "http://10.0.0.5:8080",
            "http://172.16.10.2",
            "http://192.168.1.42/memcard///",
            "http://[::1]:8000",
        ];
        for raw in valid_local {
            let parsed = validate_base_url(raw, true)
                .unwrap_or_else(|e| panic!("deveria aceitar {raw}, mas falhou: {e}"));
            assert!(!canonical_base_url(&parsed).ends_with('/'));
        }
    }

    #[test]
    fn allows_https_home_arpa() {
        let url = validate_base_url("https://memcard.home.arpa///", false).unwrap();
        assert_eq!(url.scheme(), "https");
        assert_eq!(canonical_base_url(&url), "https://memcard.home.arpa");
    }

    #[test]
    fn rejects_embedded_credentials() {
        let err = validate_base_url("https://user:pass@memcard.home.arpa", false).unwrap_err();
        assert!(matches!(err, DomainError::Validation(_)));
        assert!(!err.to_string().contains("pass"));
    }

    #[test]
    fn rejects_empty_invalid_and_unsupported_schemes() {
        assert!(matches!(
            validate_base_url("   ", false),
            Err(DomainError::Validation(_))
        ));
        assert!(matches!(
            validate_base_url("not-a-url", false),
            Err(DomainError::Validation(_))
        ));
        assert!(matches!(
            validate_base_url("ftp://memcard.home.arpa", true),
            Err(DomainError::Validation(_))
        ));
    }

    #[tokio::test]
    async fn redirect_policy_blocks_cross_origin_redirect() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();

        let server = tokio::spawn(async move {
            let (mut socket, _) = listener.accept().await.unwrap();
            let mut req_buf = [0u8; 1024];
            let _ = socket.read(&mut req_buf).await;
            let resp = "HTTP/1.1 302 Found\r\nLocation: http://evil.example/steal\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
            socket.write_all(resp.as_bytes()).await.unwrap();
        });

        let base = validate_base_url(&format!("http://{addr}"), true).unwrap();
        let client =
            build_http_client(&base, true, Duration::from_secs(5), Duration::from_secs(5)).unwrap();
        let res = client
            .get(join_endpoint(&base, "/start").unwrap())
            .send()
            .await;
        let err = map_reqwest_error(res.unwrap_err(), "teste");
        assert!(matches!(
            err,
            DomainError::TlsRequired(_) | DomainError::Network(_)
        ));

        server.await.unwrap();
    }
}
