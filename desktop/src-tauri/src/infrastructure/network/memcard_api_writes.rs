use std::time::Duration;

use chrono::Utc;
use reqwest::header::CONTENT_DISPOSITION;
use reqwest::StatusCode;
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use url::Url;
use uuid::Uuid;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AuditEventDto, ConflictCandidateDto, ConflictDetailDto, ConflictDto, ConflictResolveResultDto,
    FavoriteResultDto, GameMediaFetchResultDto, PinUpdateResultDto, RetentionUpdateResultDto,
    SaveUploadResultDto, ServerDeviceDto, ServerTokenDto, ServerWhoAmIDto, SharedServerSettingsDto,
    StoragePruneResultDto, VersionRestoreResultDto,
};
use crate::domain::redaction::redact_secrets;
use crate::ports::server::{
    ConflictResolveOptions, DownloadedVersion, ServerDeleteSaveResponse, SharedSettingsUpdate,
};

use super::memcard_api::HttpMemCardServerAdapter;
use super::url_policy::{
    build_http_client, join_endpoint, map_reqwest_error, parse_retry_after_secs, read_body_limited,
    validate_base_url,
};

const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(30);
const TRANSFER_TIMEOUT: Duration = Duration::from_secs(120);
const MAX_JSON_RESPONSE_BYTES: usize = 8 * 1024 * 1024;
const MAX_DOWNLOAD_BYTES: usize = 256 * 1024 * 1024;
const MAX_UPLOAD_BYTES: usize = 64 * 1024 * 1024;

#[derive(Debug, Deserialize)]
struct RawApiError {
    error: Option<String>,
    detail: Option<String>,
}

fn map_status_error(status: StatusCode, body: &[u8], context: &str) -> DomainError {
    let parsed = serde_json::from_slice::<RawApiError>(body).ok();
    let code = parsed
        .as_ref()
        .and_then(|e| e.error.as_deref())
        .unwrap_or("");
    let detail = parsed
        .as_ref()
        .and_then(|e| e.detail.as_deref())
        .map(redact_secrets)
        .filter(|s| !s.trim().is_empty());

    if status == StatusCode::UNAUTHORIZED {
        if code == "token_revoked" {
            return DomainError::AuthRevoked(detail.unwrap_or_else(|| {
                "Este dispositivo foi revogado no painel. Remova a credencial local e pareie novamente."
                    .to_string()
            }));
        }
        return DomainError::AuthInvalidToken(detail.unwrap_or_else(|| {
            format!("Token inválido, expirado ou revogado em {context} (HTTP 401).")
        }));
    }
    if status == StatusCode::FORBIDDEN {
        if code == "insufficient_scope" {
            return DomainError::InsufficientScope(
                detail.unwrap_or_else(|| format!("Escopo insuficiente para acessar {context}.")),
            );
        }
        if code == "restore_disabled" {
            return DomainError::RestoreDisabled(detail.unwrap_or_else(|| {
                "Restauração ou upload direto está desativado no servidor (ALLOW_RESTORE=False)."
                    .to_string()
            }));
        }
        return DomainError::PermissionDenied(
            detail.unwrap_or_else(|| format!("Permissão negada em {context} (HTTP 403).")),
        );
    }
    if status == StatusCode::NOT_FOUND {
        return DomainError::NotFound(
            detail.unwrap_or_else(|| format!("Recurso não encontrado em {context}.")),
        );
    }
    if status == StatusCode::CONFLICT {
        return DomainError::Conflict(
            detail.unwrap_or_else(|| format!("Conflito reportado em {context}.")),
        );
    }
    if status == StatusCode::BAD_REQUEST || status == StatusCode::UNPROCESSABLE_ENTITY {
        return DomainError::Validation(detail.unwrap_or_else(|| {
            format!(
                "Requisição inválida em {context} (HTTP {}).",
                status.as_u16()
            )
        }));
    }
    DomainError::Network(
        detail.unwrap_or_else(|| format!("Erro HTTP {} em {context}.", status.as_u16())),
    )
}

fn ensure_token(token: &str) -> AppResult<&str> {
    let trimmed = token.trim();
    if trimmed.is_empty() {
        return Err(DomainError::AuthInvalidToken(
            "Token da API não informado.".to_string(),
        ));
    }
    Ok(trimmed)
}

fn extract_filename_from_disposition(header_val: Option<&str>, fallback_id: i64) -> String {
    if let Some(raw) = header_val {
        for part in raw.split(';') {
            let trimmed = part.trim();
            if let Some(val) = trimmed.strip_prefix("filename=") {
                let cleaned = val.trim_matches('"').trim_matches('\'');
                let safe = std::path::Path::new(cleaned)
                    .file_name()
                    .and_then(|n| n.to_str())
                    .filter(|s| !s.is_empty());
                if let Some(name) = safe {
                    return name.to_string();
                }
            }
        }
    }
    format!("save-version-{fallback_id}.bin")
}

fn build_multipart_upload(
    target_path: &str,
    filename: &str,
    file_bytes: &[u8],
    force_corrupt: bool,
    base_sha256: Option<&str>,
) -> (String, Vec<u8>) {
    let boundary = format!("----MemCardBoundary{}", Uuid::new_v4().simple());
    let safe_name: String = filename
        .chars()
        .filter(|c| !matches!(c, '"' | '\r' | '\n' | '\\' | '/'))
        .collect();
    let final_name = if safe_name.is_empty() {
        "save.bin".to_string()
    } else {
        safe_name
    };

    let mut body = Vec::with_capacity(file_bytes.len() + 512);
    // target_path
    body.extend_from_slice(format!("--{boundary}\r\n").as_bytes());
    body.extend_from_slice(b"Content-Disposition: form-data; name=\"target_path\"\r\n\r\n");
    body.extend_from_slice(target_path.as_bytes());
    body.extend_from_slice(b"\r\n");
    if let Some(base) = base_sha256 {
        body.extend_from_slice(format!("--{boundary}\r\n").as_bytes());
        body.extend_from_slice(b"Content-Disposition: form-data; name=\"base_sha256\"\r\n\r\n");
        body.extend_from_slice(base.as_bytes());
        body.extend_from_slice(b"\r\n");
    }
    // force_corrupt
    if force_corrupt {
        body.extend_from_slice(format!("--{boundary}\r\n").as_bytes());
        body.extend_from_slice(
            b"Content-Disposition: form-data; name=\"force_corrupt\"\r\n\r\n1\r\n",
        );
    }
    // save_file
    body.extend_from_slice(format!("--{boundary}\r\n").as_bytes());
    body.extend_from_slice(
        format!(
            "Content-Disposition: form-data; name=\"save_file\"; filename=\"{final_name}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
        )
        .as_bytes(),
    );
    body.extend_from_slice(file_bytes);
    body.extend_from_slice(format!("\r\n--{boundary}--\r\n").as_bytes());

    (format!("multipart/form-data; boundary={boundary}"), body)
}

#[derive(Debug, Deserialize)]
struct RawMeResponse {
    api: Option<String>,
    auth_type: Option<String>,
    user_name: Option<String>,
    user_role: Option<String>,
    #[serde(default)]
    scopes: Vec<String>,
    #[serde(default)]
    allow_restore: bool,
    #[serde(default)]
    token_prefix: String,
}

#[derive(Debug, Deserialize)]
struct RawConflictInner {
    id: i64,
    game_id: i64,
    game_name: String,
    platform: String,
    relative_path: String,
    reason: String,
    reason_label: String,
    is_open: bool,
    detected_at: String,
    resolved_at: Option<String>,
    chosen_version_id: Option<i64>,
    #[serde(default)]
    resolution_note: String,
    #[serde(default)]
    resolution_reason: String,
}

#[derive(Debug, Deserialize)]
struct RawConflictDetailResponse {
    conflict: RawConflictInner,
    #[serde(default)]
    allow_restore: bool,
    #[serde(default)]
    convergence_status: String,
    #[serde(default)]
    can_undo: bool,
    #[serde(default)]
    converged_at: Option<String>,
    #[serde(default)]
    game_conflict_policy: String,
    #[serde(default)]
    candidates: Vec<ConflictCandidateDtoRaw>,
}

#[derive(Debug, Deserialize)]
struct ConflictCandidateDtoRaw {
    id: i64,
    filename: String,
    relative_path: String,
    sha256: String,
    size: i64,
    device: Option<String>,
    kind: String,
    #[serde(default)]
    is_deleted_copy: bool,
    #[serde(default)]
    pinned: bool,
    #[serde(default)]
    note: String,
    #[serde(default)]
    integrity_status: String,
    #[serde(default)]
    integrity_detail: String,
    modified_at: Option<String>,
    detected_at: Option<String>,
    #[serde(default)]
    profile: Option<String>,
}

#[derive(Debug, Deserialize)]
struct RawFavoriteResponse {
    game_id: i64,
    is_favorite: bool,
}

#[derive(Debug, Deserialize)]
struct RawRetentionResponse {
    game_id: i64,
    retention_keep_override: Option<i64>,
}

#[derive(Debug, Deserialize)]
struct RawPinResponse {
    version_id: i64,
    pinned: bool,
    #[serde(default)]
    note: String,
}

#[derive(Debug, Deserialize)]
struct RawRestoreResponse {
    version_id: i64,
    game_id: i64,
    restored_path: String,
    short_hash: String,
}

#[derive(Debug, Deserialize)]
struct RawUploadResponse {
    #[serde(default)]
    sha256: Option<String>,
    game_id: i64,
    target_path: String,
    integrity_status: String,
    integrity_detail: String,
}

#[derive(Debug, Deserialize)]
struct RawConflictResolveResponse {
    conflict_id: i64,
    chosen_version_id: i64,
    action: String,
    resolved_at: String,
    #[serde(default)]
    cleaned_count: i64,
    #[serde(default)]
    directive_published: bool,
}

#[derive(Debug, Deserialize)]
struct RawPruneResponse {
    dry_run: bool,
    #[serde(default)]
    versions_pruned: i64,
    #[serde(default)]
    snapshots_removed: i64,
    #[serde(default)]
    bytes_reclaimed: i64,
}

#[derive(Debug, Deserialize)]
struct RawDevice {
    id: i64,
    name: String,
    slug: String,
    #[serde(default)]
    notes: String,
    #[serde(default)]
    webdav_username: String,
    created_at: String,
}

#[derive(Debug, Deserialize)]
struct RawDevicesResponse {
    #[serde(default)]
    devices: Vec<RawDevice>,
}

#[derive(Debug, Deserialize)]
struct RawDeviceCreateResponse {
    device: RawDevice,
}

#[derive(Debug, Deserialize)]
struct RawToken {
    id: i64,
    name: String,
    prefix: String,
    #[serde(default)]
    scopes: Vec<String>,
    is_active: bool,
    last_used_at: Option<String>,
    revoked_at: Option<String>,
    created_at: String,
}

#[derive(Debug, Deserialize)]
struct RawTokensResponse {
    #[serde(default)]
    tokens: Vec<RawToken>,
}

#[derive(Debug, Deserialize)]
struct RawSharedSettingsResponse {
    retention_policy: String,
    retention_keep_saves: i64,
    retention_keep_states: i64,
    retention_keep_other: i64,
    retention_gfs_daily_days: i64,
    retention_gfs_weekly_weeks: i64,
    conflict_window_minutes: i64,
    #[serde(default)]
    allow_restore: bool,
}

#[derive(Debug, Deserialize)]
struct RawAuditEvent {
    id: i64,
    actor: String,
    action: String,
    action_label: String,
    target: String,
    detail: String,
    created_at: String,
}

#[derive(Debug, Deserialize)]
struct RawAuditResponse {
    #[serde(default)]
    events: Vec<RawAuditEvent>,
}

impl HttpMemCardServerAdapter {
    async fn post_json<B: Serialize, T: DeserializeOwned>(
        &self,
        base_url: &Url,
        allow_insecure_local_http: bool,
        path: &str,
        token: &str,
        payload: &B,
    ) -> AppResult<T> {
        let client = build_http_client(
            base_url,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            REQUEST_TIMEOUT,
        )?;
        let url = join_endpoint(base_url, path)?;
        let resp = client
            .post(url)
            .bearer_auth(token)
            .json(payload)
            .send()
            .await
            .map_err(|err| map_reqwest_error(err, path))?;

        let status = resp.status();
        if status == StatusCode::TOO_MANY_REQUESTS {
            let retry_after_secs = parse_retry_after_secs(resp.headers());
            return Err(DomainError::RateLimited {
                message: format!("Limite de requisições atingido em {path}."),
                retry_after_secs,
            });
        }
        let body = read_body_limited(resp, MAX_JSON_RESPONSE_BYTES, path).await?;
        if !status.is_success() {
            return Err(map_status_error(status, &body, path));
        }
        serde_json::from_slice::<T>(&body).map_err(|err| {
            DomainError::ServerIncompatible(format!(
                "Resposta JSON inesperada em {path}: {}",
                redact_secrets(&err.to_string())
            ))
        })
    }

    async fn get_json_authed<T: DeserializeOwned>(
        &self,
        base_url: &Url,
        allow_insecure_local_http: bool,
        path: &str,
        token: &str,
    ) -> AppResult<T> {
        let client = build_http_client(
            base_url,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            REQUEST_TIMEOUT,
        )?;
        let url = join_endpoint(base_url, path)?;
        let resp = client
            .get(url)
            .bearer_auth(token)
            .send()
            .await
            .map_err(|err| map_reqwest_error(err, path))?;

        let status = resp.status();
        if status == StatusCode::TOO_MANY_REQUESTS {
            let retry_after_secs = parse_retry_after_secs(resp.headers());
            return Err(DomainError::RateLimited {
                message: format!("Limite de requisições atingido em {path}."),
                retry_after_secs,
            });
        }
        let body = read_body_limited(resp, MAX_JSON_RESPONSE_BYTES, path).await?;
        if !status.is_success() {
            return Err(map_status_error(status, &body, path));
        }
        serde_json::from_slice::<T>(&body).map_err(|err| {
            DomainError::ServerIncompatible(format!(
                "Resposta JSON inesperada em {path}: {}",
                redact_secrets(&err.to_string())
            ))
        })
    }

    pub(crate) async fn do_fetch_me(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<ServerWhoAmIDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let raw: RawMeResponse = self
            .get_json_authed(&base, allow_insecure_local_http, "/api/v1/me/", tok)
            .await?;
        Ok(ServerWhoAmIDto {
            api_version: raw.api.unwrap_or_else(|| "memcard-v1".to_string()),
            auth_type: raw.auth_type.unwrap_or_else(|| "token".to_string()),
            user_name: raw.user_name.unwrap_or_else(|| "API Token".to_string()),
            user_role: raw.user_role.unwrap_or_else(|| "readonly".to_string()),
            scopes: raw.scopes,
            allow_restore: raw.allow_restore,
            token_prefix: raw.token_prefix,
        })
    }

    pub(crate) async fn do_fetch_conflict_detail(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        conflict_id: i64,
    ) -> AppResult<ConflictDetailDto> {
        if conflict_id <= 0 {
            return Err(DomainError::Validation("ID de conflito inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/conflicts/{conflict_id}/");
        let raw: RawConflictDetailResponse = self
            .get_json_authed(&base, allow_insecure_local_http, &path, tok)
            .await?;
        let c = raw.conflict;
        Ok(ConflictDetailDto {
            conflict: ConflictDto {
                id: c.id,
                game_id: c.game_id,
                game_name: c.game_name,
                platform: c.platform,
                relative_path: c.relative_path,
                reason: c.reason,
                reason_label: c.reason_label,
                is_open: c.is_open,
                detected_at: c.detected_at,
                resolved_at: c.resolved_at,
                chosen_version_id: c.chosen_version_id,
            },
            resolution_note: c.resolution_note,
            resolution_reason: c.resolution_reason,
            allow_restore: raw.allow_restore,
            convergence_status: raw.convergence_status,
            can_undo: raw.can_undo,
            converged_at: raw.converged_at,
            game_conflict_policy: raw.game_conflict_policy,
            candidates: raw
                .candidates
                .into_iter()
                .map(|v| ConflictCandidateDto {
                    id: v.id,
                    filename: v.filename,
                    relative_path: v.relative_path,
                    sha256: v.sha256,
                    size: v.size,
                    device: v.device,
                    kind: v.kind,
                    is_deleted_copy: v.is_deleted_copy,
                    pinned: v.pinned,
                    note: v.note,
                    integrity_status: v.integrity_status,
                    integrity_detail: v.integrity_detail,
                    modified_at: v.modified_at,
                    detected_at: v.detected_at,
                    profile: v.profile,
                })
                .collect(),
            fetched_at: Utc::now().to_rfc3339(),
        })
    }

    pub(crate) async fn do_download_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
    ) -> AppResult<DownloadedVersion> {
        if version_id <= 0 {
            return Err(DomainError::Validation("ID de versão inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/versions/{version_id}/download/");
        let client = build_http_client(
            &base,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            TRANSFER_TIMEOUT,
        )?;
        let url = join_endpoint(&base, &path)?;
        let resp = client
            .get(url)
            .bearer_auth(tok)
            .send()
            .await
            .map_err(|err| map_reqwest_error(err, &path))?;

        let status = resp.status();
        let sha256_header = resp
            .headers()
            .get("x-memcard-sha256")
            .and_then(|v| v.to_str().ok())
            .map(|s| s.trim().to_ascii_lowercase());
        let filename = extract_filename_from_disposition(
            resp.headers()
                .get(CONTENT_DISPOSITION)
                .and_then(|v| v.to_str().ok()),
            version_id,
        );
        let bytes = read_body_limited(resp, MAX_DOWNLOAD_BYTES, &path).await?;
        if !status.is_success() {
            return Err(map_status_error(status, &bytes, &path));
        }
        Ok(DownloadedVersion {
            bytes,
            sha256_header,
            filename,
        })
    }

    pub(crate) async fn do_toggle_game_favorite(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        is_favorite: Option<bool>,
    ) -> AppResult<FavoriteResultDto> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/games/{game_id}/favorite/");
        let payload = serde_json::json!({ "is_favorite": is_favorite });
        let raw: RawFavoriteResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &payload)
            .await?;
        Ok(FavoriteResultDto {
            game_id: raw.game_id,
            is_favorite: raw.is_favorite,
        })
    }

    pub(crate) async fn do_set_game_retention(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        retention_keep_override: Option<i64>,
    ) -> AppResult<RetentionUpdateResultDto> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/games/{game_id}/retention/");
        let payload = serde_json::json!({ "retention_keep_override": retention_keep_override });
        let raw: RawRetentionResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &payload)
            .await?;
        Ok(RetentionUpdateResultDto {
            game_id: raw.game_id,
            retention_keep_override: raw.retention_keep_override,
        })
    }

    #[allow(clippy::too_many_arguments)]
    pub(crate) async fn do_upload_game_save(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        target_path: &str,
        filename: &str,
        file_bytes: Vec<u8>,
        force_corrupt: bool,
        base_sha256: Option<&str>,
    ) -> AppResult<SaveUploadResultDto> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".into()));
        }
        if file_bytes.is_empty() {
            return Err(DomainError::Validation("Arquivo de save vazio.".into()));
        }
        if file_bytes.len() > MAX_UPLOAD_BYTES {
            return Err(DomainError::Validation(
                "Arquivo excede o limite de 64 MiB.".into(),
            ));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/games/{game_id}/upload-save/");
        if let Some(revision) = base_sha256 {
            if revision.len() != 64 || !revision.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) {
                return Err(DomainError::Validation("Revisão de origem inválida.".into()));
            }
        }
        let expected = base_sha256.map(|_| {
            use sha2::{Digest, Sha256};
            hex::encode(Sha256::digest(&file_bytes))
        });
        let (content_type, body) =
            build_multipart_upload(target_path, filename, &file_bytes, force_corrupt, base_sha256);
        drop(file_bytes);
        let client = build_http_client(
            &base,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            TRANSFER_TIMEOUT,
        )?;
        let url = join_endpoint(&base, &path)?;
        let resp = client
            .post(url)
            .bearer_auth(tok)
            .header(reqwest::header::CONTENT_TYPE, content_type)
            .body(body)
            .send()
            .await
            .map_err(|err| map_reqwest_error(err, &path))?;
        let status = resp.status();
        let resp_bytes = read_body_limited(resp, MAX_JSON_RESPONSE_BYTES, &path).await?;
        if !status.is_success() {
            return Err(map_status_error(status, &resp_bytes, &path));
        }
        let raw: RawUploadResponse = serde_json::from_slice(&resp_bytes).map_err(|err| {
            DomainError::ServerIncompatible(format!(
                "Resposta JSON inesperada em {path}: {}",
                redact_secrets(&err.to_string())
            ))
        })?;
        if raw.game_id != game_id || raw.target_path != target_path.trim_start_matches('/')
            || (expected.is_some() && expected != raw.sha256)
        {
            return Err(DomainError::ServerIncompatible(
                "O servidor não confirmou o conteúdo enviado. Confira o histórico antes de repetir.".into(),
            ));
        }
        Ok(SaveUploadResultDto {
            game_id: raw.game_id,
            target_path: raw.target_path,
            integrity_status: raw.integrity_status,
            integrity_detail: raw.integrity_detail,
        })
    }

    pub(crate) async fn do_update_version_pin(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        pinned: Option<bool>,
        note: Option<&str>,
    ) -> AppResult<PinUpdateResultDto> {
        if version_id <= 0 {
            return Err(DomainError::Validation("ID de versão inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/versions/{version_id}/pin/");
        let mut map = serde_json::Map::new();
        if let Some(p) = pinned {
            map.insert("pinned".to_string(), serde_json::Value::Bool(p));
        }
        if let Some(n) = note {
            map.insert("note".to_string(), serde_json::Value::String(n.to_string()));
        }
        let raw: RawPinResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &map)
            .await?;
        Ok(PinUpdateResultDto {
            version_id: raw.version_id,
            pinned: raw.pinned,
            note: raw.note,
        })
    }

    pub(crate) async fn do_restore_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<VersionRestoreResultDto> {
        if version_id <= 0 {
            return Err(DomainError::Validation("ID de versão inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/versions/{version_id}/restore/");
        let payload = serde_json::json!({ "confirm_text": confirm_text });
        let raw: RawRestoreResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &payload)
            .await?;
        Ok(VersionRestoreResultDto {
            version_id: raw.version_id,
            game_id: raw.game_id,
            restored_path: raw.restored_path,
            short_hash: raw.short_hash,
        })
    }

    pub(crate) async fn do_resolve_conflict(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        conflict_id: i64,
        options: &ConflictResolveOptions,
    ) -> AppResult<ConflictResolveResultDto> {
        if conflict_id <= 0 {
            return Err(DomainError::Validation("ID de conflito inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/conflicts/{conflict_id}/resolve/");
        let payload = serde_json::json!({
            "chosen_version_id": options.chosen_version_id,
            "action": options.action,
            "note": options.note.as_deref().unwrap_or(""),
            "resolution_reason": options.resolution_reason.as_deref().unwrap_or("manual"),
            "cleanup_sync_conflicts": options.cleanup_sync_conflicts,
            "confirm_text": options.confirm_text.as_deref().unwrap_or(""),
        });
        let raw: RawConflictResolveResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &payload)
            .await?;
        Ok(ConflictResolveResultDto {
            conflict_id: raw.conflict_id,
            chosen_version_id: raw.chosen_version_id,
            action: raw.action,
            resolved_at: raw.resolved_at,
            cleaned_count: raw.cleaned_count,
            directive_published: raw.directive_published,
        })
    }

    pub(crate) async fn do_prune_storage(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        dry_run: bool,
        confirm_text: Option<&str>,
    ) -> AppResult<StoragePruneResultDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let payload = serde_json::json!({
            "dry_run": dry_run,
            "confirm_text": confirm_text.unwrap_or(""),
        });
        let raw: RawPruneResponse = self
            .post_json(
                &base,
                allow_insecure_local_http,
                "/api/v1/storage/prune/",
                tok,
                &payload,
            )
            .await?;
        Ok(StoragePruneResultDto {
            dry_run: raw.dry_run,
            versions_pruned: raw.versions_pruned,
            snapshots_removed: raw.snapshots_removed,
            bytes_reclaimed: raw.bytes_reclaimed,
        })
    }

    pub(crate) async fn do_fetch_devices(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerDeviceDto>> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let raw: RawDevicesResponse = self
            .get_json_authed(&base, allow_insecure_local_http, "/api/v1/devices/", tok)
            .await?;
        Ok(raw
            .devices
            .into_iter()
            .map(|d| ServerDeviceDto {
                id: d.id,
                name: d.name,
                slug: d.slug,
                notes: d.notes,
                webdav_username: d.webdav_username,
                created_at: d.created_at,
            })
            .collect())
    }

    pub(crate) async fn do_create_device(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        name: &str,
        notes: &str,
    ) -> AppResult<ServerDeviceDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let payload = serde_json::json!({ "name": name, "notes": notes });
        let raw: RawDeviceCreateResponse = self
            .post_json(
                &base,
                allow_insecure_local_http,
                "/api/v1/devices/",
                tok,
                &payload,
            )
            .await?;
        let d = raw.device;
        Ok(ServerDeviceDto {
            id: d.id,
            name: d.name,
            slug: d.slug,
            notes: d.notes,
            webdav_username: d.webdav_username,
            created_at: d.created_at,
        })
    }

    pub(crate) async fn do_fetch_tokens(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerTokenDto>> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let raw: RawTokensResponse = self
            .get_json_authed(&base, allow_insecure_local_http, "/api/v1/tokens/", tok)
            .await?;
        Ok(raw
            .tokens
            .into_iter()
            .map(|t| ServerTokenDto {
                id: t.id,
                name: t.name,
                prefix: t.prefix,
                scopes: t.scopes,
                is_active: t.is_active,
                last_used_at: t.last_used_at,
                revoked_at: t.revoked_at,
                created_at: t.created_at,
            })
            .collect())
    }

    pub(crate) async fn do_revoke_token(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        token_id: i64,
    ) -> AppResult<()> {
        if token_id <= 0 {
            return Err(DomainError::Validation("ID de token inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/tokens/{token_id}/revoke/");
        let _: serde_json::Value = self
            .post_json(
                &base,
                allow_insecure_local_http,
                &path,
                tok,
                &serde_json::json!({}),
            )
            .await?;
        Ok(())
    }

    pub(crate) async fn do_fetch_shared_settings(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<SharedServerSettingsDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let raw: RawSharedSettingsResponse = self
            .get_json_authed(
                &base,
                allow_insecure_local_http,
                "/api/v1/settings/shared/",
                tok,
            )
            .await?;
        Ok(SharedServerSettingsDto {
            retention_policy: raw.retention_policy,
            retention_keep_saves: raw.retention_keep_saves,
            retention_keep_states: raw.retention_keep_states,
            retention_keep_other: raw.retention_keep_other,
            retention_gfs_daily_days: raw.retention_gfs_daily_days,
            retention_gfs_weekly_weeks: raw.retention_gfs_weekly_weeks,
            conflict_window_minutes: raw.conflict_window_minutes,
            allow_restore: raw.allow_restore,
        })
    }

    pub(crate) async fn do_update_shared_settings(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        update: &SharedSettingsUpdate,
    ) -> AppResult<SharedServerSettingsDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let mut map = serde_json::Map::new();
        if let Some(ref v) = update.retention_policy {
            map.insert(
                "retention_policy".into(),
                serde_json::Value::String(v.clone()),
            );
        }
        if let Some(v) = update.retention_keep_saves {
            map.insert("retention_keep_saves".into(), serde_json::json!(v));
        }
        if let Some(v) = update.retention_keep_states {
            map.insert("retention_keep_states".into(), serde_json::json!(v));
        }
        if let Some(v) = update.retention_keep_other {
            map.insert("retention_keep_other".into(), serde_json::json!(v));
        }
        if let Some(v) = update.retention_gfs_daily_days {
            map.insert("retention_gfs_daily_days".into(), serde_json::json!(v));
        }
        if let Some(v) = update.retention_gfs_weekly_weeks {
            map.insert("retention_gfs_weekly_weeks".into(), serde_json::json!(v));
        }
        if let Some(v) = update.conflict_window_minutes {
            map.insert("conflict_window_minutes".into(), serde_json::json!(v));
        }
        let raw: RawSharedSettingsResponse = self
            .post_json(
                &base,
                allow_insecure_local_http,
                "/api/v1/settings/shared/",
                tok,
                &map,
            )
            .await?;
        Ok(SharedServerSettingsDto {
            retention_policy: raw.retention_policy,
            retention_keep_saves: raw.retention_keep_saves,
            retention_keep_states: raw.retention_keep_states,
            retention_keep_other: raw.retention_keep_other,
            retention_gfs_daily_days: raw.retention_gfs_daily_days,
            retention_gfs_weekly_weeks: raw.retention_gfs_weekly_weeks,
            conflict_window_minutes: raw.conflict_window_minutes,
            allow_restore: raw.allow_restore,
        })
    }

    pub(crate) async fn do_fetch_audit_events(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<AuditEventDto>> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let raw: RawAuditResponse = self
            .get_json_authed(&base, allow_insecure_local_http, "/api/v1/audit/", tok)
            .await?;
        Ok(raw
            .events
            .into_iter()
            .map(|e| AuditEventDto {
                id: e.id,
                actor: e.actor,
                action: e.action,
                action_label: e.action_label,
                target: e.target,
                detail: e.detail,
                created_at: e.created_at,
            })
            .collect())
    }

    pub(crate) async fn do_fetch_game_media(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
    ) -> AppResult<Option<(String, Vec<u8>)>> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".into()));
        }
        let media_kind = match kind.trim().to_ascii_lowercase().as_str() {
            "cover" => "cover",
            "banner" => "banner",
            other => {
                return Err(DomainError::Validation(format!(
                    "Tipo de mídia inválido: '{other}'. Use 'cover' ou 'banner'."
                )));
            }
        };
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/games/{game_id}/{media_kind}/");
        let client = build_http_client(
            &base,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            REQUEST_TIMEOUT,
        )?;
        let url = join_endpoint(&base, &path)?;
        let resp = client
            .get(url)
            .bearer_auth(tok)
            .send()
            .await
            .map_err(|err| map_reqwest_error(err, &path))?;

        let status = resp.status();
        if status == StatusCode::NOT_FOUND {
            return Ok(None);
        }
        let body = read_body_limited(resp, MAX_JSON_RESPONSE_BYTES, &path).await?;
        if !status.is_success() {
            return Err(map_status_error(status, &body, &path));
        }

        let mime = detect_image_mime(&body).ok_or_else(|| {
            DomainError::ServerIncompatible(format!(
                "Conteúdo de imagem inválido recebido em {path}."
            ))
        })?;
        Ok(Some((mime.to_string(), body)))
    }

    pub(crate) async fn do_fetch_game_media_from_sgdb(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
        force: bool,
    ) -> AppResult<GameMediaFetchResultDto> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".into()));
        }
        let media_kind = match kind.trim().to_ascii_lowercase().as_str() {
            "cover" => "cover",
            "banner" => "banner",
            other => {
                return Err(DomainError::Validation(format!(
                    "Tipo de mídia inválido: '{other}'. Use 'cover' ou 'banner'."
                )));
            }
        };
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/games/{game_id}/fetch-{media_kind}/");
        let raw: RawMediaFetchResponse = self
            .post_json(
                &base,
                allow_insecure_local_http,
                &path,
                tok,
                &serde_json::json!({ "force": force }),
            )
            .await?;
        Ok(GameMediaFetchResultDto {
            game_id: raw.game_id,
            kind: raw.kind,
            updated: raw.updated,
            has_media: raw.has_media,
        })
    }

    pub(crate) async fn do_delete_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse> {
        if version_id <= 0 {
            return Err(DomainError::Validation("ID de versão inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/versions/{version_id}/delete/");
        let payload = serde_json::json!({ "confirm_text": confirm_text });
        let raw: RawDeleteSaveResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &payload)
            .await?;
        Ok(raw.into())
    }

    pub(crate) async fn do_delete_game(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".into()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_token(token)?;
        let path = format!("/api/v1/games/{game_id}/delete/");
        let payload = serde_json::json!({ "confirm_text": confirm_text });
        let raw: RawDeleteSaveResponse = self
            .post_json(&base, allow_insecure_local_http, &path, tok, &payload)
            .await?;
        Ok(raw.into())
    }
}

#[derive(Debug, Deserialize)]
struct RawDeleteSaveResponse {
    game_id: i64,
    #[serde(default)]
    game_name: String,
    #[serde(default)]
    platform: String,
    #[serde(default)]
    game_deleted: bool,
    #[serde(default)]
    deleted_version_ids: Vec<i64>,
    #[serde(default)]
    deleted_relative_paths: Vec<String>,
    #[serde(default)]
    deleted_active_files: Vec<String>,
    #[serde(default)]
    deleted_sha256s: Vec<String>,
    #[serde(default)]
    deleted_snapshots: i64,
    #[serde(default)]
    bytes_freed: i64,
    #[serde(default)]
    manifest_updated: bool,
    #[serde(default)]
    tombstone_written: bool,
    #[serde(default)]
    remaining_versions: i64,
}

impl From<RawDeleteSaveResponse> for ServerDeleteSaveResponse {
    fn from(raw: RawDeleteSaveResponse) -> Self {
        Self {
            game_id: raw.game_id,
            game_name: raw.game_name,
            platform: raw.platform,
            game_deleted: raw.game_deleted,
            deleted_version_ids: raw.deleted_version_ids,
            deleted_relative_paths: raw.deleted_relative_paths,
            deleted_active_files: raw.deleted_active_files,
            deleted_sha256s: raw.deleted_sha256s,
            deleted_snapshots: raw.deleted_snapshots,
            bytes_freed: raw.bytes_freed,
            manifest_updated: raw.manifest_updated,
            tombstone_written: raw.tombstone_written,
            remaining_versions: raw.remaining_versions,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawMediaFetchResponse {
    game_id: i64,
    kind: String,
    #[serde(default)]
    updated: bool,
    #[serde(default)]
    has_media: bool,
}

fn detect_image_mime(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        Some("image/png")
    } else if bytes.starts_with(b"\xff\xd8\xff") {
        Some("image/jpeg")
    } else if bytes.starts_with(b"GIF87a") || bytes.starts_with(b"GIF89a") {
        Some("image/gif")
    } else if bytes.len() >= 12 && bytes.starts_with(b"RIFF") && &bytes[8..12] == b"WEBP" {
        Some("image/webp")
    } else {
        None
    }
}
