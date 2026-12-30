use std::time::Duration;

use async_trait::async_trait;
use chrono::Utc;
use reqwest::StatusCode;
use serde::Deserialize;
use url::Url;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AgentEntryDto, AuditEventDto, BackgroundJobDto, ConflictDetailDto, ConflictDto,
    ConflictResolveResultDto, ConflictsListDto, ConnectionStatus, ConnectionTestResultDto,
    FavoriteResultDto, GameDetailDto, GameMediaFetchResultDto, GameSummaryDto, GamesPageDto,
    OverviewSnapshotDto, PinUpdateResultDto, RetentionUpdateResultDto, SaveUploadResultDto,
    SaveVersionDto, ServerDeviceDto, ServerTokenDto, ServerWhoAmIDto, SharedServerSettingsDto,
    StoragePruneResultDto, StorageSnapshotDto, UsageBucketDto, VersionRestoreResultDto,
};
use crate::domain::redaction::redact_secrets;
use crate::ports::server::{
    ConflictResolveOptions, DownloadedVersion, GamesQuery, MemCardServerPort, ScanTriggerOptions,
    ScanTriggerResult, ServerDeleteSaveResponse, SharedSettingsUpdate,
};

use super::url_policy::{
    build_http_client, canonical_base_url, join_endpoint, map_reqwest_error,
    parse_retry_after_secs, read_body_limited, validate_base_url,
};

const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(20);
const MAX_API_RESPONSE_BYTES: usize = 8 * 1024 * 1024;
const MAX_GET_RETRIES: usize = 2;
const RETRY_BACKOFF_BASE_MS: u64 = 150;
const EXPECTED_API_ID: &str = "memcard-v1";

#[derive(Debug, Default, Clone)]
pub struct HttpMemCardServerAdapter;

impl HttpMemCardServerAdapter {
    pub fn new() -> Self {
        Self
    }

    async fn get_bytes(
        &self,
        base_url: &Url,
        allow_insecure_local_http: bool,
        url: Url,
        token: Option<&str>,
        allow_503_json_body: bool,
        context: &str,
    ) -> AppResult<(StatusCode, Vec<u8>)> {
        let client = build_http_client(
            base_url,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            REQUEST_TIMEOUT,
        )?;

        let mut last_err: Option<DomainError> = None;

        for attempt in 0..=MAX_GET_RETRIES {
            let mut req = client.get(url.clone());
            if let Some(tok) = token {
                req = req.bearer_auth(tok);
            }

            match req.send().await {
                Ok(resp) => {
                    let status = resp.status();

                    if status == StatusCode::UNAUTHORIZED || status == StatusCode::FORBIDDEN {
                        if status == StatusCode::UNAUTHORIZED {
                            if let Ok(body_bytes) = resp.bytes().await {
                                if let Ok(json_val) =
                                    serde_json::from_slice::<serde_json::Value>(&body_bytes)
                                {
                                    if json_val.get("error").and_then(|v| v.as_str())
                                        == Some("token_revoked")
                                    {
                                        return Err(DomainError::AuthRevoked(
                                            "Este dispositivo foi revogado no painel. Remova a credencial local e pareie novamente."
                                                .to_string(),
                                        ));
                                    }
                                }
                            }
                        }
                        return Err(DomainError::AuthInvalidToken(format!(
                            "Token inválido, expirado ou sem permissão em {context} (HTTP {}).",
                            status.as_u16()
                        )));
                    }

                    if status == StatusCode::TOO_MANY_REQUESTS {
                        let retry_after_secs = parse_retry_after_secs(resp.headers());
                        return Err(DomainError::RateLimited {
                            message: format!("Limite de requisições atingido em {context}."),
                            retry_after_secs,
                        });
                    }

                    if status == StatusCode::NOT_FOUND {
                        return Err(DomainError::NotFound(format!(
                            "Recurso não encontrado em {context}."
                        )));
                    }

                    if allow_503_json_body && status == StatusCode::SERVICE_UNAVAILABLE {
                        let body = read_body_limited(resp, MAX_API_RESPONSE_BYTES, context).await?;
                        return Ok((status, body));
                    }

                    if is_retryable_status(status) {
                        let err = DomainError::Network(format!(
                            "Servidor temporariamente indisponível em {context} (HTTP {}).",
                            status.as_u16()
                        ));
                        if attempt < MAX_GET_RETRIES {
                            last_err = Some(err);
                            tokio::time::sleep(Duration::from_millis(
                                RETRY_BACKOFF_BASE_MS * (attempt as u64 + 1),
                            ))
                            .await;
                            continue;
                        }
                        return Err(err);
                    }

                    if !status.is_success() {
                        return Err(DomainError::Network(format!(
                            "Erro HTTP {} em {context}.",
                            status.as_u16()
                        )));
                    }

                    let body = read_body_limited(resp, MAX_API_RESPONSE_BYTES, context).await?;
                    return Ok((status, body));
                }
                Err(err) => {
                    let retryable = !err.is_redirect()
                        && (err.is_connect() || err.is_timeout() || err.is_request());
                    let mapped = map_reqwest_error(err, context);
                    if retryable
                        && !matches!(mapped, DomainError::TlsRequired(_))
                        && attempt < MAX_GET_RETRIES
                    {
                        last_err = Some(mapped);
                        tokio::time::sleep(Duration::from_millis(
                            RETRY_BACKOFF_BASE_MS * (attempt as u64 + 1),
                        ))
                        .await;
                        continue;
                    }
                    return Err(mapped);
                }
            }
        }

        Err(last_err.unwrap_or_else(|| {
            DomainError::Network(format!("Falha persistente de rede em {context}."))
        }))
    }

    async fn get_json<T: for<'de> Deserialize<'de>>(
        &self,
        base_url: &Url,
        allow_insecure_local_http: bool,
        url: Url,
        token: Option<&str>,
        allow_503_json_body: bool,
        context: &str,
    ) -> AppResult<(StatusCode, T)> {
        let (status, bytes) = self
            .get_bytes(
                base_url,
                allow_insecure_local_http,
                url,
                token,
                allow_503_json_body,
                context,
            )
            .await?;

        let parsed = serde_json::from_slice::<T>(&bytes).map_err(|err| {
            DomainError::ServerIncompatible(format!(
                "Resposta JSON inesperada em {context}: {}",
                redact_secrets(&err.to_string())
            ))
        })?;
        Ok((status, parsed))
    }

    async fn fetch_index(
        &self,
        base_url: &Url,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<RawApiIndex> {
        let url = join_endpoint(base_url, "/api/v1/")?;
        let (_, index): (_, RawApiIndex) = self
            .get_json(
                base_url,
                allow_insecure_local_http,
                url,
                Some(token),
                false,
                "/api/v1/",
            )
            .await?;

        if index.api.as_deref() != Some(EXPECTED_API_ID) {
            return Err(DomainError::ServerIncompatible(format!(
                "Servidor incompatível: esperado api='{EXPECTED_API_ID}'."
            )));
        }
        Ok(index)
    }

    async fn fetch_healthz(
        &self,
        base_url: &Url,
        allow_insecure_local_http: bool,
    ) -> AppResult<RawHealthz> {
        let url = join_endpoint(base_url, "/healthz/")?;
        let (_, healthz): (_, RawHealthz) = self
            .get_json(
                base_url,
                allow_insecure_local_http,
                url,
                None,
                true,
                "/healthz/",
            )
            .await?;
        Ok(healthz)
    }

    async fn fetch_agents(
        &self,
        base_url: &Url,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<RawAgentsResponse> {
        let url = join_endpoint(base_url, "/api/v1/agents/")?;
        let (_, agents): (_, RawAgentsResponse) = self
            .get_json(
                base_url,
                allow_insecure_local_http,
                url,
                Some(token),
                false,
                "/api/v1/agents/",
            )
            .await?;
        Ok(agents)
    }

    async fn fetch_storage_raw(
        &self,
        base_url: &Url,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<RawStorageResponse> {
        let url = join_endpoint(base_url, "/api/v1/storage/")?;
        let (_, storage): (_, RawStorageResponse) = self
            .get_json(
                base_url,
                allow_insecure_local_http,
                url,
                Some(token),
                false,
                "/api/v1/storage/",
            )
            .await?;
        Ok(storage)
    }

    async fn fetch_jobs_with_url(
        &self,
        base_url: &Url,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<(bool, Vec<BackgroundJobDto>)> {
        let url = join_endpoint(base_url, "/api/v1/jobs/")?;
        let (_, raw): (_, RawJobsResponse) = self
            .get_json(
                base_url,
                allow_insecure_local_http,
                url,
                Some(token),
                false,
                "/api/v1/jobs/",
            )
            .await?;
        let jobs = raw.jobs.into_iter().map(Into::into).collect();
        Ok((raw.scanner_alive, jobs))
    }
}

fn ensure_non_empty_token(token: &str) -> AppResult<&str> {
    let trimmed = token.trim();
    if trimmed.is_empty() {
        return Err(DomainError::AuthInvalidToken(
            "Token da API não informado.".to_string(),
        ));
    }
    Ok(trimmed)
}

fn is_retryable_status(status: StatusCode) -> bool {
    matches!(
        status,
        StatusCode::BAD_GATEWAY | StatusCode::SERVICE_UNAVAILABLE | StatusCode::GATEWAY_TIMEOUT
    )
}

fn normalize_conflict_status(status: &str) -> AppResult<&'static str> {
    match status.trim().to_ascii_lowercase().as_str() {
        "" | "open" => Ok("open"),
        "resolved" => Ok("resolved"),
        "all" => Ok("all"),
        other => Err(DomainError::Validation(format!(
            "Filtro de status de conflito inválido: '{other}'. Use open, resolved ou all."
        ))),
    }
}

#[async_trait]
impl MemCardServerPort for HttpMemCardServerAdapter {
    async fn test_connection(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<ConnectionTestResultDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;
        let https_valid = base.scheme() == "https";

        let health = self.fetch_healthz(&base, allow_insecure_local_http).await?;
        let index = self
            .fetch_index(&base, tok, allow_insecure_local_http)
            .await?;

        // Consulta /api/v1/me/ para obter usuário, papel, escopos e ALLOW_RESTORE reais.
        let me = match self
            .do_fetch_me(base_url, tok, allow_insecure_local_http)
            .await
        {
            Ok(info) => Some(info),
            Err(DomainError::NotFound(_)) => None,
            Err(err) => return Err(err),
        };

        Ok(ConnectionTestResultDto {
            ok: health.db_ok,
            base_url: canonical_base_url(&base),
            https_valid,
            api_version: me.as_ref().map(|m| m.api_version.clone()).or(index.api),
            db_ok: health.db_ok,
            scanner_alive: health.scanner_alive,
            user_name: me.as_ref().map(|m| m.user_name.clone()).or(index.user_name),
            user_role: me.as_ref().map(|m| m.user_role.clone()).or(index.user_role),
            scopes: me
                .as_ref()
                .map(|m| m.scopes.clone())
                .unwrap_or(index.scopes),
            allow_restore: me.as_ref().map(|m| m.allow_restore).unwrap_or(false),
            checked_at: Utc::now().to_rfc3339(),
        })
    }

    async fn fetch_me(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<ServerWhoAmIDto> {
        self.do_fetch_me(base_url, token, allow_insecure_local_http)
            .await
    }

    async fn fetch_overview(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<OverviewSnapshotDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;

        let health = self.fetch_healthz(&base, allow_insecure_local_http).await?;
        let index = self
            .fetch_index(&base, tok, allow_insecure_local_http)
            .await?;
        let storage = self
            .fetch_storage_raw(&base, tok, allow_insecure_local_http)
            .await?;
        let agents_resp = self
            .fetch_agents(&base, tok, allow_insecure_local_http)
            .await?;
        let (jobs_scanner_alive, jobs) = self
            .fetch_jobs_with_url(&base, tok, allow_insecure_local_http)
            .await?;

        let agents: Vec<AgentEntryDto> = agents_resp
            .agents
            .into_iter()
            .map(|raw| AgentEntryDto { raw })
            .collect();
        let agents_total = agents_resp.count.unwrap_or(agents.len());
        let agents_online = agents_resp.online_count.unwrap_or_else(|| {
            agents
                .iter()
                .filter(|a| a.raw.get("is_online").and_then(|v| v.as_bool()) == Some(true))
                .count()
        });

        Ok(OverviewSnapshotDto {
            server_url: Some(canonical_base_url(&base)),
            api_version: index.api,
            status: if health.db_ok {
                ConnectionStatus::Connected
            } else {
                ConnectionStatus::Error
            },
            db_ok: health.db_ok,
            scanner_alive: health.scanner_alive || jobs_scanner_alive,
            scanner_heartbeat_age_s: health.scanner_heartbeat_age_s,
            scanner_version: health.scanner_version,
            webdav_health: health.webdav_health,
            last_backup_status: storage
                .backup_status
                .get("status")
                .and_then(|v| v.as_str())
                .map(str::to_string),
            games_count: health.games,
            versions_count: health.versions,
            open_conflicts: health.open_conflicts,
            pending_jobs: health.pending_jobs,
            disk_free_bytes: health.disk_free_bytes,
            saves_bytes: storage.saves.bytes,
            agents_total,
            agents_online,
            agents,
            jobs,
            from_cache: false,
            fetched_at: Utc::now().to_rfc3339(),
        })
    }

    async fn fetch_games(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        params: &GamesQuery,
    ) -> AppResult<GamesPageDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;

        let mut url = join_endpoint(&base, "/api/v1/games/")?;
        {
            let mut pairs = url.query_pairs_mut();
            if let Some(ref q) = params.query {
                let q_trimmed = q.trim();
                if !q_trimmed.is_empty() {
                    pairs.append_pair("q", q_trimmed);
                }
            }
            if let Some(ref platform) = params.platform {
                let p_trimmed = platform.trim();
                if !p_trimmed.is_empty() {
                    pairs.append_pair("platform", p_trimmed);
                }
            }
            if let Some(ref sort) = params.sort {
                let s_trimmed = sort.trim();
                if !s_trimmed.is_empty() {
                    pairs.append_pair("sort", s_trimmed);
                }
            }
            if params.favorites_only {
                pairs.append_pair("favorite", "1");
            }
            let page = if params.page > 0 { params.page } else { 1 };
            let per_page = if params.per_page > 0 {
                params.per_page.clamp(1, 100)
            } else {
                30
            };
            pairs.append_pair("page", &page.to_string());
            pairs.append_pair("per_page", &per_page.to_string());
        }

        let (_, raw): (_, RawGamesResponse) = self
            .get_json(
                &base,
                allow_insecure_local_http,
                url,
                Some(tok),
                false,
                "/api/v1/games/",
            )
            .await?;

        Ok(GamesPageDto {
            page: raw.page,
            num_pages: raw.num_pages,
            total: raw.total,
            games: raw.games.into_iter().map(Into::into).collect(),
            from_cache: false,
            fetched_at: Utc::now().to_rfc3339(),
        })
    }

    async fn fetch_game_detail(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
    ) -> AppResult<GameDetailDto> {
        if game_id <= 0 {
            return Err(DomainError::Validation("ID de jogo inválido.".to_string()));
        }
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;

        let path = format!("/api/v1/games/{game_id}/");
        let url = join_endpoint(&base, &path)?;
        let (_, raw): (_, RawGameDetailResponse) = self
            .get_json(
                &base,
                allow_insecure_local_http,
                url,
                Some(tok),
                false,
                &path,
            )
            .await?;

        Ok(GameDetailDto {
            upload_bases: raw.upload_bases,
            id: raw.game.id,
            name: raw.game.name,
            platform: raw.game.platform,
            core: raw.game.core,
            is_favorite: raw.game.is_favorite,
            retention_keep_override: raw.game.retention_keep_override,
            has_cover: raw.game.has_cover,
            has_banner: raw.game.has_banner,
            cover_checked: raw.game.cover_checked,
            banner_checked: raw.game.banner_checked,
            steamgriddb_configured: raw.game.steamgriddb_configured,
            versions: raw.versions.into_iter().map(Into::into).collect(),
            from_cache: false,
            fetched_at: Utc::now().to_rfc3339(),
        })
    }

    async fn fetch_conflicts(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        status: &str,
    ) -> AppResult<ConflictsListDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;
        let normalized_status = normalize_conflict_status(status)?;

        let mut url = join_endpoint(&base, "/api/v1/conflicts/")?;
        url.query_pairs_mut()
            .append_pair("status", normalized_status);

        let (_, raw): (_, RawConflictsResponse) = self
            .get_json(
                &base,
                allow_insecure_local_http,
                url,
                Some(tok),
                false,
                "/api/v1/conflicts/",
            )
            .await?;

        let conflicts: Vec<ConflictDto> = raw.conflicts.into_iter().map(Into::into).collect();
        let count = raw.count.unwrap_or(conflicts.len());

        Ok(ConflictsListDto {
            count,
            conflicts,
            from_cache: false,
            fetched_at: Utc::now().to_rfc3339(),
        })
    }

    async fn fetch_storage(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<StorageSnapshotDto> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;

        let storage = self
            .fetch_storage_raw(&base, tok, allow_insecure_local_http)
            .await?;
        let (scanner_alive, jobs) = self
            .fetch_jobs_with_url(&base, tok, allow_insecure_local_http)
            .await?;

        Ok(StorageSnapshotDto {
            saves: storage.saves.into(),
            snapshots: storage.snapshots.into(),
            media: storage.media.into(),
            db_bytes: storage.db_bytes,
            disk: storage.disk,
            backup_status: storage.backup_status,
            snapshot_verify_status: storage.snapshot_verify_status,
            scanner_alive,
            jobs,
            from_cache: false,
            fetched_at: Utc::now().to_rfc3339(),
        })
    }

    async fn fetch_jobs(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<(bool, Vec<BackgroundJobDto>)> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;
        self.fetch_jobs_with_url(&base, tok, allow_insecure_local_http)
            .await
    }

    async fn trigger_scan(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        options: &ScanTriggerOptions,
    ) -> AppResult<ScanTriggerResult> {
        let base = validate_base_url(base_url, allow_insecure_local_http)?;
        let tok = ensure_non_empty_token(token)?;
        let url = join_endpoint(&base, "/api/scan/")?;

        let client = build_http_client(
            &base,
            allow_insecure_local_http,
            CONNECT_TIMEOUT,
            REQUEST_TIMEOUT,
        )?;

        let payload = serde_json::json!({
            "full": options.full,
            "notify": options.notify,
            "prune": options.prune,
            "fetch_covers": options.fetch_covers,
        });

        // POST /api/scan/ nunca é repetido automaticamente.
        let resp = client
            .post(url)
            .bearer_auth(tok)
            .json(&payload)
            .send()
            .await
            .map_err(|err| map_reqwest_error(err, "/api/scan/"))?;

        let status = resp.status();

        if status == StatusCode::UNAUTHORIZED || status == StatusCode::FORBIDDEN {
            return Err(DomainError::AuthInvalidToken(format!(
                "Token inválido ou sem escopo 'scan' em /api/scan/ (HTTP {}).",
                status.as_u16()
            )));
        }

        if status == StatusCode::TOO_MANY_REQUESTS {
            let retry_after_secs = parse_retry_after_secs(resp.headers());
            return Err(DomainError::RateLimited {
                message: "Limite de requisições atingido ao disparar varredura.".to_string(),
                retry_after_secs,
            });
        }

        let body_bytes = read_body_limited(resp, MAX_API_RESPONSE_BYTES, "/api/scan/").await?;
        let parsed: Option<RawScanResponse> = serde_json::from_slice(&body_bytes).ok();

        if status.is_success() {
            let resp_status = parsed
                .as_ref()
                .and_then(|p| p.status.clone())
                .unwrap_or_else(|| "accepted".to_string());
            let message = parsed
                .as_ref()
                .and_then(|p| p.detail.as_deref())
                .map(redact_secrets)
                .unwrap_or_else(|| "Varredura enfileirada no servidor.".to_string());
            return Ok(ScanTriggerResult {
                accepted: true,
                status: resp_status,
                message,
            });
        }

        if status == StatusCode::CONFLICT {
            let message = parsed
                .as_ref()
                .and_then(|p| p.detail.as_deref())
                .map(redact_secrets)
                .unwrap_or_else(|| "Já existe uma varredura em andamento.".to_string());
            return Ok(ScanTriggerResult {
                accepted: false,
                status: parsed
                    .and_then(|p| p.status)
                    .unwrap_or_else(|| "already_running".to_string()),
                message,
            });
        }

        if status == StatusCode::SERVICE_UNAVAILABLE
            && parsed.as_ref().and_then(|p| p.status.as_deref()) == Some("disabled")
        {
            let detail = parsed
                .and_then(|p| p.detail)
                .map(|d| redact_secrets(&d))
                .unwrap_or_else(|| "Webhook /api/scan/ desativado no servidor.".to_string());
            return Err(DomainError::ServerWriteApiUnavailable(detail));
        }

        let detail = parsed
            .and_then(|p| p.detail)
            .map(|d| format!(": {}", redact_secrets(&d)))
            .unwrap_or_default();
        Err(DomainError::Network(format!(
            "Falha ao disparar varredura (HTTP {}){detail}",
            status.as_u16()
        )))
    }

    async fn fetch_conflict_detail(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        conflict_id: i64,
    ) -> AppResult<ConflictDetailDto> {
        self.do_fetch_conflict_detail(base_url, token, allow_insecure_local_http, conflict_id)
            .await
    }

    async fn download_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
    ) -> AppResult<DownloadedVersion> {
        self.do_download_version(base_url, token, allow_insecure_local_http, version_id)
            .await
    }

    async fn toggle_game_favorite(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        is_favorite: Option<bool>,
    ) -> AppResult<FavoriteResultDto> {
        self.do_toggle_game_favorite(
            base_url,
            token,
            allow_insecure_local_http,
            game_id,
            is_favorite,
        )
        .await
    }

    async fn set_game_retention(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        retention_keep_override: Option<i64>,
    ) -> AppResult<RetentionUpdateResultDto> {
        self.do_set_game_retention(
            base_url,
            token,
            allow_insecure_local_http,
            game_id,
            retention_keep_override,
        )
        .await
    }

    async fn upload_game_save(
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
        self.do_upload_game_save(
            base_url,
            token,
            allow_insecure_local_http,
            game_id,
            target_path,
            filename,
            file_bytes,
            force_corrupt,
            base_sha256,
        )
        .await
    }

    async fn update_version_pin(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        pinned: Option<bool>,
        note: Option<&str>,
    ) -> AppResult<PinUpdateResultDto> {
        self.do_update_version_pin(
            base_url,
            token,
            allow_insecure_local_http,
            version_id,
            pinned,
            note,
        )
        .await
    }

    async fn restore_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<VersionRestoreResultDto> {
        self.do_restore_version(
            base_url,
            token,
            allow_insecure_local_http,
            version_id,
            confirm_text,
        )
        .await
    }

    async fn delete_version(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse> {
        self.do_delete_version(
            base_url,
            token,
            allow_insecure_local_http,
            version_id,
            confirm_text,
        )
        .await
    }

    async fn delete_game(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse> {
        self.do_delete_game(
            base_url,
            token,
            allow_insecure_local_http,
            game_id,
            confirm_text,
        )
        .await
    }

    async fn resolve_conflict(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        conflict_id: i64,
        options: &ConflictResolveOptions,
    ) -> AppResult<ConflictResolveResultDto> {
        self.do_resolve_conflict(
            base_url,
            token,
            allow_insecure_local_http,
            conflict_id,
            options,
        )
        .await
    }

    async fn prune_storage(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        dry_run: bool,
        confirm_text: Option<&str>,
    ) -> AppResult<StoragePruneResultDto> {
        self.do_prune_storage(
            base_url,
            token,
            allow_insecure_local_http,
            dry_run,
            confirm_text,
        )
        .await
    }

    async fn fetch_devices(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerDeviceDto>> {
        self.do_fetch_devices(base_url, token, allow_insecure_local_http)
            .await
    }

    async fn create_device(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        name: &str,
        notes: &str,
    ) -> AppResult<ServerDeviceDto> {
        self.do_create_device(base_url, token, allow_insecure_local_http, name, notes)
            .await
    }

    async fn fetch_tokens(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerTokenDto>> {
        self.do_fetch_tokens(base_url, token, allow_insecure_local_http)
            .await
    }

    async fn revoke_token(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        token_id: i64,
    ) -> AppResult<()> {
        self.do_revoke_token(base_url, token, allow_insecure_local_http, token_id)
            .await
    }

    async fn fetch_shared_settings(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<SharedServerSettingsDto> {
        self.do_fetch_shared_settings(base_url, token, allow_insecure_local_http)
            .await
    }

    async fn update_shared_settings(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        update: &SharedSettingsUpdate,
    ) -> AppResult<SharedServerSettingsDto> {
        self.do_update_shared_settings(base_url, token, allow_insecure_local_http, update)
            .await
    }

    async fn fetch_audit_events(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
    ) -> AppResult<Vec<AuditEventDto>> {
        self.do_fetch_audit_events(base_url, token, allow_insecure_local_http)
            .await
    }

    async fn fetch_game_media(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
    ) -> AppResult<Option<(String, Vec<u8>)>> {
        self.do_fetch_game_media(base_url, token, allow_insecure_local_http, game_id, kind)
            .await
    }

    async fn fetch_game_media_from_sgdb(
        &self,
        base_url: &str,
        token: &str,
        allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
        force: bool,
    ) -> AppResult<GameMediaFetchResultDto> {
        self.do_fetch_game_media_from_sgdb(
            base_url,
            token,
            allow_insecure_local_http,
            game_id,
            kind,
            force,
        )
        .await
    }
}

#[derive(Debug, Deserialize)]
struct RawHealthz {
    #[serde(default)]
    db_ok: bool,
    #[serde(default)]
    scanner_alive: bool,
    #[serde(default)]
    scanner_heartbeat_age_s: Option<f64>,
    #[serde(default)]
    scanner_version: Option<String>,
    #[serde(default)]
    webdav_health: Option<String>,
    #[serde(default)]
    games: i64,
    #[serde(default)]
    versions: i64,
    #[serde(default)]
    open_conflicts: i64,
    #[serde(default)]
    pending_jobs: i64,
    #[serde(default)]
    disk_free_bytes: Option<i64>,
}

#[derive(Debug, Deserialize)]
struct RawApiIndex {
    #[serde(default)]
    api: Option<String>,
    #[serde(default)]
    user_name: Option<String>,
    #[serde(default)]
    user_role: Option<String>,
    #[serde(default)]
    scopes: Vec<String>,
}

#[derive(Debug, Deserialize)]
struct RawGameSummary {
    id: i64,
    name: String,
    #[serde(default)]
    canonical_key: String,
    #[serde(default)]
    platform: String,
    #[serde(default)]
    core: String,
    #[serde(default)]
    is_favorite: bool,
    #[serde(default)]
    retention_keep_override: Option<i64>,
    #[serde(default)]
    version_count: i64,
    #[serde(default)]
    open_conflicts: i64,
    #[serde(default)]
    has_cover: bool,
    #[serde(default)]
    has_banner: bool,
    #[serde(default)]
    last_modified: Option<String>,
    #[serde(default)]
    latest_version_id: Option<i64>,
    #[serde(default)]
    latest_device: Option<String>,
    #[serde(default)]
    latest_sha256: Option<String>,
    #[serde(default)]
    latest_size: Option<i64>,
    #[serde(default)]
    latest_filename: Option<String>,
    #[serde(default)]
    latest_relative_path: Option<String>,
}

impl From<RawGameSummary> for GameSummaryDto {
    fn from(v: RawGameSummary) -> Self {
        Self {
            id: v.id,
            name: v.name,
            canonical_key: v.canonical_key,
            platform: v.platform,
            core: v.core,
            is_favorite: v.is_favorite,
            retention_keep_override: v.retention_keep_override,
            version_count: v.version_count,
            open_conflicts: v.open_conflicts,
            has_cover: v.has_cover,
            has_banner: v.has_banner,
            last_modified: v.last_modified,
            latest_version_id: v.latest_version_id,
            latest_device: v.latest_device,
            latest_sha256: v.latest_sha256,
            latest_size: v.latest_size,
            latest_filename: v.latest_filename,
            latest_relative_path: v.latest_relative_path,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawGamesResponse {
    #[serde(default)]
    page: i64,
    #[serde(default)]
    num_pages: i64,
    #[serde(default)]
    total: i64,
    #[serde(default)]
    games: Vec<RawGameSummary>,
}

#[derive(Debug, Deserialize)]
struct RawGameHeader {
    id: i64,
    name: String,
    #[serde(default)]
    platform: String,
    #[serde(default)]
    core: String,
    #[serde(default)]
    is_favorite: bool,
    #[serde(default)]
    retention_keep_override: Option<i64>,
    #[serde(default)]
    has_cover: bool,
    #[serde(default)]
    has_banner: bool,
    #[serde(default)]
    cover_checked: bool,
    #[serde(default)]
    banner_checked: bool,
    #[serde(default)]
    steamgriddb_configured: bool,
}

#[derive(Debug, Deserialize)]
struct RawSaveVersion {
    id: i64,
    #[serde(default)]
    filename: String,
    #[serde(default)]
    relative_path: String,
    #[serde(default)]
    kind: String,
    #[serde(default)]
    size: i64,
    #[serde(default)]
    sha256: String,
    #[serde(default)]
    device: Option<String>,
    #[serde(default)]
    pinned: bool,
    #[serde(default)]
    note: String,
    #[serde(default)]
    integrity_status: String,
    #[serde(default)]
    integrity_detail: String,
    #[serde(default)]
    modified_at: Option<String>,
    #[serde(default)]
    detected_at: Option<String>,
    #[serde(default)]
    pruned: bool,
}

impl From<RawSaveVersion> for SaveVersionDto {
    fn from(v: RawSaveVersion) -> Self {
        Self {
            id: v.id,
            filename: v.filename,
            relative_path: v.relative_path,
            kind: v.kind,
            size: v.size,
            sha256: v.sha256,
            device: v.device,
            pinned: v.pinned,
            note: v.note,
            integrity_status: v.integrity_status,
            integrity_detail: v.integrity_detail,
            modified_at: v.modified_at,
            detected_at: v.detected_at,
            pruned: v.pruned,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawGameDetailResponse {
    #[serde(default)]
    upload_bases: Option<std::collections::BTreeMap<String, String>>,
    game: RawGameHeader,
    #[serde(default)]
    versions: Vec<RawSaveVersion>,
}

#[derive(Debug, Deserialize)]
struct RawConflict {
    id: i64,
    game_id: i64,
    #[serde(default)]
    game_name: String,
    #[serde(default)]
    platform: String,
    #[serde(default)]
    relative_path: String,
    #[serde(default)]
    reason: String,
    #[serde(default)]
    reason_label: String,
    #[serde(default)]
    is_open: bool,
    #[serde(default)]
    detected_at: String,
    #[serde(default)]
    resolved_at: Option<String>,
    #[serde(default)]
    chosen_version_id: Option<i64>,
}

impl From<RawConflict> for ConflictDto {
    fn from(v: RawConflict) -> Self {
        Self {
            id: v.id,
            game_id: v.game_id,
            game_name: v.game_name,
            platform: v.platform,
            relative_path: v.relative_path,
            reason: v.reason,
            reason_label: v.reason_label,
            is_open: v.is_open,
            detected_at: v.detected_at,
            resolved_at: v.resolved_at,
            chosen_version_id: v.chosen_version_id,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawConflictsResponse {
    #[serde(default)]
    count: Option<usize>,
    #[serde(default)]
    conflicts: Vec<RawConflict>,
}

#[derive(Debug, Default, Deserialize)]
struct RawUsageBucket {
    #[serde(default)]
    files: i64,
    #[serde(default)]
    bytes: i64,
}

impl From<RawUsageBucket> for UsageBucketDto {
    fn from(v: RawUsageBucket) -> Self {
        Self {
            files: v.files,
            bytes: v.bytes,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawStorageResponse {
    #[serde(default)]
    saves: RawUsageBucket,
    #[serde(default)]
    snapshots: RawUsageBucket,
    #[serde(default)]
    media: RawUsageBucket,
    #[serde(default)]
    db_bytes: i64,
    #[serde(default)]
    disk: serde_json::Value,
    #[serde(default)]
    backup_status: serde_json::Value,
    #[serde(default)]
    snapshot_verify_status: serde_json::Value,
}

#[derive(Debug, Deserialize)]
struct RawAgentsResponse {
    #[serde(default)]
    count: Option<usize>,
    #[serde(default)]
    online_count: Option<usize>,
    #[serde(default)]
    agents: Vec<serde_json::Value>,
}

#[derive(Debug, Deserialize)]
struct RawBackgroundJob {
    id: i64,
    #[serde(default)]
    job_type: String,
    #[serde(default)]
    label: String,
    #[serde(default)]
    status: String,
    #[serde(default)]
    progress_pct: Option<i64>,
    #[serde(default)]
    progress_message: String,
    #[serde(default)]
    result_summary: String,
    #[serde(default)]
    error_message: String,
    #[serde(default)]
    created_at: String,
    #[serde(default)]
    started_at: Option<String>,
    #[serde(default)]
    finished_at: Option<String>,
}

impl From<RawBackgroundJob> for BackgroundJobDto {
    fn from(v: RawBackgroundJob) -> Self {
        Self {
            id: v.id,
            job_type: v.job_type,
            label: v.label,
            status: v.status,
            progress_pct: v.progress_pct,
            progress_message: v.progress_message,
            result_summary: v.result_summary,
            error_message: v.error_message,
            created_at: v.created_at,
            started_at: v.started_at,
            finished_at: v.finished_at,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawJobsResponse {
    #[serde(default)]
    scanner_alive: bool,
    #[serde(default)]
    jobs: Vec<RawBackgroundJob>,
}

#[derive(Debug, Deserialize)]
struct RawScanResponse {
    #[serde(default)]
    status: Option<String>,
    #[serde(default)]
    detail: Option<String>,
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    type MockHandler =
        Arc<dyn Fn(&str, &str, &str) -> (u16, String, Vec<(String, String)>) + Send + Sync>;

    async fn spawn_mock_server(handler: MockHandler) -> (String, tokio::task::JoinHandle<()>) {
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
                    let raw = String::from_utf8_lossy(&buf[..n]).to_string();
                    let mut lines = raw.split("\r\n");
                    let req_line = lines.next().unwrap_or("");
                    let mut parts = req_line.split_whitespace();
                    let method = parts.next().unwrap_or("GET");
                    let target = parts.next().unwrap_or("/");
                    let path_only = target.split('?').next().unwrap_or(target);

                    let (status, body, extra_headers) = handler(method, path_only, target);
                    let mut resp = format!(
                        "HTTP/1.1 {status} OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n",
                        body.len()
                    );
                    for (k, v) in extra_headers {
                        resp.push_str(&format!("{k}: {v}\r\n"));
                    }
                    resp.push_str("\r\n");
                    resp.push_str(&body);
                    let _ = socket.write_all(resp.as_bytes()).await;
                });
            }
        });

        (format!("http://{addr}"), task)
    }

    fn happy_handler() -> MockHandler {
        Arc::new(|method, path, _target| {
            match (method, path) {
            ("GET", "/healthz/") => (
                200,
                r#"{"status":"ok","db_ok":true,"scanner_alive":true,"scanner_heartbeat_age_s":4.2,"games":2,"versions":5,"open_conflicts":1,"pending_jobs":0,"disk_free_bytes":99999}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/") => (
                200,
                r#"{"ok":true,"api":"memcard-v1","auth":[],"endpoints":{}}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/games/") => (
                200,
                r#"{"ok":true,"page":1,"num_pages":1,"total":1,"games":[{"id":7,"name":"Chrono Trigger","canonical_key":"snes:chrono","platform":"SNES","core":"snes9x","is_favorite":true,"retention_keep_override":null,"version_count":3,"open_conflicts":1,"last_modified":"2026-12-01T12:00:00Z","latest_version_id":99,"latest_device":"Steam Deck","latest_sha256":"abc123","latest_size":8192,"latest_filename":"ct.srm","latest_relative_path":"SNES/ct.srm"}]}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/games/7/") => (
                200,
                r#"{"ok":true,"game":{"id":7,"name":"Chrono Trigger","platform":"SNES","core":"snes9x","is_favorite":true,"retention_keep_override":5},"versions":[{"id":99,"filename":"ct.srm","relative_path":"SNES/ct.srm","kind":"sram","size":8192,"sha256":"abc123","device":"Deck","pinned":true,"note":"ok","integrity_status":"ok","integrity_detail":"","modified_at":"2026-12-01T12:00:00Z","detected_at":"2026-12-01T12:01:00Z","pruned":false}]}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/conflicts/") => (
                200,
                r#"{"ok":true,"count":1,"conflicts":[{"id":3,"game_id":7,"game_name":"Chrono Trigger","platform":"SNES","relative_path":"SNES/ct.srm","reason":"diverged","reason_label":"Divergente","is_open":true,"detected_at":"2026-12-01T12:00:00Z","resolved_at":null,"chosen_version_id":null}]}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/storage/") => (
                200,
                r#"{"ok":true,"saves":{"files":5,"bytes":4096},"snapshots":{"files":2,"bytes":2048},"media":{"files":1,"bytes":1024},"db_bytes":512,"disk":{"free":99999},"backup_status":{"status":"ok"},"snapshot_verify_status":{"ok":true}}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/agents/") => (
                200,
                r#"{"ok":true,"count":2,"online_count":1,"agents":[{"name":"deck","is_online":true},{"name":"pc","is_online":false}]}"#.to_string(),
                vec![],
            ),
            ("GET", "/api/v1/jobs/") => (
                200,
                r#"{"ok":true,"scanner_alive":true,"jobs":[{"id":1,"job_type":"scan","label":"Varredura","status":"running","progress_pct":45,"progress_message":"Lendo saves","result_summary":"","error_message":"","created_at":"2026-12-01T12:00:00Z","started_at":"2026-12-01T12:00:05Z","finished_at":null}]}"#.to_string(),
                vec![],
            ),
            ("POST", "/api/scan/") => (
                202,
                r#"{"status":"accepted","detail":"Scan agendado."}"#.to_string(),
                vec![],
            ),
            _ => (404, r#"{"ok":false}"#.to_string(), vec![]),
        }
        })
    }

    #[tokio::test]
    async fn happy_path_all_memcard_server_port_methods() {
        let (base_url, handle) = spawn_mock_server(happy_handler()).await;
        let adapter = HttpMemCardServerAdapter::new();
        let token = "mc_test_token_123456";

        let conn = adapter
            .test_connection(&base_url, token, true)
            .await
            .unwrap();
        assert!(conn.ok);
        assert!(conn.db_ok);
        assert!(conn.scanner_alive);
        assert_eq!(conn.api_version.as_deref(), Some("memcard-v1"));

        let overview = adapter
            .fetch_overview(&base_url, token, true)
            .await
            .unwrap();
        assert_eq!(overview.games_count, 2);
        assert_eq!(overview.saves_bytes, 4096);
        assert_eq!(overview.agents_total, 2);
        assert_eq!(overview.agents_online, 1);
        assert_eq!(overview.jobs.len(), 1);

        let games = adapter
            .fetch_games(
                &base_url,
                token,
                true,
                &GamesQuery {
                    query: Some("Chrono".to_string()),
                    platform: Some("SNES".to_string()),
                    sort: Some("recent".to_string()),
                    favorites_only: true,
                    page: 1,
                    per_page: 20,
                },
            )
            .await
            .unwrap();
        assert_eq!(games.total, 1);
        assert_eq!(games.games[0].name, "Chrono Trigger");
        assert_eq!(games.games[0].latest_version_id, Some(99));
        assert_eq!(games.games[0].latest_device.as_deref(), Some("Steam Deck"));
        assert_eq!(games.games[0].latest_filename.as_deref(), Some("ct.srm"));

        let detail = adapter
            .fetch_game_detail(&base_url, token, true, 7)
            .await
            .unwrap();
        assert_eq!(detail.id, 7);
        assert_eq!(detail.versions.len(), 1);
        assert_eq!(detail.versions[0].sha256, "abc123");

        let conflicts = adapter
            .fetch_conflicts(&base_url, token, true, "open")
            .await
            .unwrap();
        assert_eq!(conflicts.count, 1);
        assert!(conflicts.conflicts[0].is_open);

        let storage = adapter.fetch_storage(&base_url, token, true).await.unwrap();
        assert_eq!(storage.saves.bytes, 4096);
        assert_eq!(storage.snapshots.files, 2);
        assert!(storage.scanner_alive);

        let (alive, jobs) = adapter.fetch_jobs(&base_url, token, true).await.unwrap();
        assert!(alive);
        assert_eq!(jobs[0].progress_pct, Some(45));

        let scan = adapter
            .trigger_scan(
                &base_url,
                token,
                true,
                &ScanTriggerOptions {
                    full: true,
                    notify: false,
                    prune: false,
                    fetch_covers: true,
                },
            )
            .await
            .unwrap();
        assert!(scan.accepted);
        assert_eq!(scan.status, "accepted");

        handle.abort();
    }

    #[tokio::test]
    async fn unauthorized_returns_auth_invalid_without_token_leak() {
        let handler: MockHandler = Arc::new(|_, _, _| {
            (
                401,
                r#"{"ok":false,"error":"unauthorized","detail":"mc_secret_should_not_leak"}"#
                    .to_string(),
                vec![],
            )
        });
        let (base_url, handle) = spawn_mock_server(handler).await;
        let adapter = HttpMemCardServerAdapter::new();
        let secret = "mc_super_secret_token_999";

        let err = adapter
            .fetch_games(&base_url, secret, true, &GamesQuery::default())
            .await
            .unwrap_err();
        assert!(matches!(err, DomainError::AuthInvalidToken(_)));
        let msg = err.to_dto().message;
        assert!(!msg.contains(secret));
        assert!(!msg.contains("mc_secret_should_not_leak"));

        handle.abort();
    }

    #[tokio::test]
    async fn wrong_api_version_returns_server_incompatible() {
        let handler: MockHandler = Arc::new(|_, path, _| match path {
            "/healthz/" => (
                200,
                r#"{"status":"ok","db_ok":true,"scanner_alive":true}"#.to_string(),
                vec![],
            ),
            _ => (200, r#"{"ok":true,"api":"other-v99"}"#.to_string(), vec![]),
        });
        let (base_url, handle) = spawn_mock_server(handler).await;
        let adapter = HttpMemCardServerAdapter::new();

        let err = adapter
            .test_connection(&base_url, "mc_valid_token_1234", true)
            .await
            .unwrap_err();
        assert!(matches!(err, DomainError::ServerIncompatible(_)));

        handle.abort();
    }

    #[tokio::test]
    async fn rate_limited_parses_retry_after_header() {
        let handler: MockHandler = Arc::new(|_, _, _| {
            (
                429,
                r#"{"ok":false,"detail":"too many requests"}"#.to_string(),
                vec![("Retry-After".to_string(), "12".to_string())],
            )
        });
        let (base_url, handle) = spawn_mock_server(handler).await;
        let adapter = HttpMemCardServerAdapter::new();

        let err = adapter
            .fetch_jobs(&base_url, "mc_valid_token_1234", true)
            .await
            .unwrap_err();
        assert!(matches!(
            err,
            DomainError::RateLimited {
                retry_after_secs: Some(12),
                ..
            }
        ));

        handle.abort();
    }

    #[tokio::test]
    async fn oversize_response_is_rejected() {
        let handler: MockHandler = Arc::new(|_, _, _| {
            let big = "a".repeat(MAX_API_RESPONSE_BYTES + 1024);
            (200, big, vec![])
        });
        let (base_url, handle) = spawn_mock_server(handler).await;
        let adapter = HttpMemCardServerAdapter::new();

        let err = adapter
            .fetch_jobs(&base_url, "mc_valid_token_1234", true)
            .await
            .unwrap_err();
        assert!(matches!(err, DomainError::ServerIncompatible(_)));

        handle.abort();
    }
}
