use std::path::{Path, PathBuf};
use std::time::Duration;

use chrono::Utc;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AppSettingsDto, AppStatusDto, ConflictsListDto, ConnectionStatus, ConnectionTestResultDto,
    DesktopLauncherApplyResultDto, DesktopLauncherPreviewDto, GameDetailDto, GamesPageDto,
    LocalAutomationDto, OperationRecordDto, OverviewSnapshotDto, ParserApplyResultDto,
    ParserDiffDto, PcAgentStatusDto, RetroArchScanResultDto, ServerProfileDto, SrmDetectionDto,
    SrmParserSpecDto, SrmParsersListDto, StorageSnapshotDto, WebDavProfileDto, WebDavTestResultDto,
    CREDENTIAL_REF_MEMCARD_TOKEN, CREDENTIAL_REF_WEBDAV_PASSWORD,
};
use crate::infrastructure::filesystem::ensure_within_root;
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_binary_path, default_pc_agent_config_path, default_pc_agent_state_dir,
    inspect_pc_agent_with_resources, install_persistent_pc_agent, is_steam_running,
    run_pc_agent_command, run_pc_agent_resolved, set_watch_service_enabled,
};
use crate::infrastructure::local::retroarch::{
    detect_retroarch_saves_dir, scan_retroarch_saves_readonly,
};
use crate::infrastructure::local::srm::{
    apply_desktop_launchers, apply_parser, detect_steam_and_srm, list_memcard_parsers,
    pick_game_directory, pick_save_file, preview_desktop_launchers, preview_parser_diff,
};
use crate::infrastructure::network::url_policy::{canonical_base_url, validate_base_url};
use crate::infrastructure::network::webdav::test_and_list_webdav;
use crate::ports::server::{GamesQuery, ScanTriggerOptions};

use super::state::{AppState, APP_VERSION};

const CACHE_OVERVIEW: &str = "overview";
const CACHE_GAMES_DEFAULT: &str = "games:default";
const CACHE_GAMES_RECENT: &str = "games:recent";
const CACHE_CONFLICTS_PREFIX: &str = "conflicts:";
const CACHE_STORAGE: &str = "storage";
const MAX_EXTRA_STEAM_ROOTS: usize = 10;
const MAX_PICKED_SAVE_BYTES: u64 = 64 * 1024 * 1024;

pub(super) async fn blocking<T, F>(f: F) -> AppResult<T>
where
    T: Send + 'static,
    F: FnOnce() -> AppResult<T> + Send + 'static,
{
    tokio::task::spawn_blocking(f).await.map_err(|err| {
        DomainError::Unexpected(format!("Falha interna em tarefa bloqueante: {err}"))
    })?
}

pub(super) fn ensure_allowed_path(
    state: &AppState,
    candidate: &Path,
    discovered_roots: &[PathBuf],
) -> AppResult<PathBuf> {
    let mut allowed: Vec<PathBuf> = discovered_roots.to_vec();
    for raw in state.repo.list_authorized_roots()? {
        allowed.push(PathBuf::from(raw));
    }
    for root in &allowed {
        if let Ok(resolved) = ensure_within_root(root, candidate) {
            return Ok(resolved);
        }
    }
    Err(DomainError::PermissionDenied(
        "Caminho fora dos diretórios detectados ou explicitamente autorizados.".to_string(),
    ))
}

fn validate_extra_steam_roots(state: &AppState, extra: &[String]) -> AppResult<Vec<String>> {
    if extra.len() > MAX_EXTRA_STEAM_ROOTS {
        return Err(DomainError::Validation(format!(
            "Número máximo de raízes Steam extras excedido (máx. {MAX_EXTRA_STEAM_ROOTS})."
        )));
    }
    let mut validated = Vec::with_capacity(extra.len());
    for raw in extra {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            continue;
        }
        let resolved = ensure_allowed_path(state, Path::new(trimmed), &[])?;
        validated.push(resolved.to_string_lossy().into_owned());
    }
    Ok(validated)
}

fn effective_insecure_http(state: &AppState, requested: bool) -> AppResult<bool> {
    if !requested {
        return Ok(false);
    }
    let settings = state.repo.get_settings()?;
    Ok(settings.allow_insecure_local_http)
}

pub fn persist_allow_insecure_http_if_needed(
    state: &AppState,
    allow_http: bool,
    target_url: &str,
) -> AppResult<()> {
    if allow_http && target_url.trim().starts_with("http://") {
        let mut settings = state.repo.get_settings()?;
        if !settings.allow_insecure_local_http {
            settings.allow_insecure_local_http = true;
            state.repo.save_settings(&settings)?;
        }
    }
    Ok(())
}

fn is_offline_fallback_error(err: &DomainError) -> bool {
    matches!(err, DomainError::Network(_) | DomainError::Timeout(_))
}

pub fn get_app_status(state: &AppState) -> AppResult<AppStatusDto> {
    let keyring = state.credentials.status();
    let server = state.repo.get_server_profile()?;
    let has_cached_overview = state.repo.get_cache(CACHE_OVERVIEW)?.is_some();
    let res_dir = state.resource_dir();
    let pc = inspect_pc_agent_with_resources(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir(),
        &default_pc_agent_binary_path(),
        res_dir.as_deref(),
    );
    let srm = detect_steam_and_srm(&[], None);
    let retroarch_detected = detect_retroarch_saves_dir(None).is_some();
    let webdav_configured = state.repo.get_webdav_profile()?.is_some();

    let tools = crate::infrastructure::local::tools_manager::inspect_tools_diagnostics(
        res_dir.as_deref(),
    );

    Ok(AppStatusDto {
        app_version: APP_VERSION.to_string(),
        data_dir: state.data_dir.to_string_lossy().to_string(),
        log_path: state.logger.path().to_string_lossy().to_string(),
        db_path: state.db_path.to_string_lossy().to_string(),
        keyring,
        server,
        has_cached_overview,
        pc_agent_installed: pc.installed,
        srm_detected: !srm.srm_user_data_dirs.is_empty(),
        retroarch_detected,
        webdav_configured,
        tools,
    })
}

pub fn get_settings(state: &AppState) -> AppResult<AppSettingsDto> {
    state.repo.get_settings()
}

pub fn update_settings(state: &AppState, settings: AppSettingsDto) -> AppResult<AppSettingsDto> {
    if settings.theme != "system" && settings.theme != "dark" && settings.theme != "light" {
        return Err(DomainError::Validation(
            "Tema inválido; use 'system', 'dark' ou 'light'.".to_string(),
        ));
    }
    state.repo.save_settings(&settings)?;
    Ok(settings)
}

pub async fn server_test_connection(
    state: &AppState,
    base_url: &str,
    token: &str,
    allow_insecure_local_http: bool,
) -> AppResult<ConnectionTestResultDto> {
    let repo = state.repo.clone();
    let effective_http = blocking(move || {
        if !allow_insecure_local_http {
            return Ok(false);
        }
        Ok(repo.get_settings()?.allow_insecure_local_http)
    })
    .await?;

    let url = validate_base_url(base_url, effective_http)?;
    if token.trim().is_empty() {
        return Err(DomainError::Validation(
            "Informe o token de API do servidor MemCard.".to_string(),
        ));
    }
    state
        .server
        .test_connection(&canonical_base_url(&url), token.trim(), effective_http)
        .await
}

pub async fn server_connect(
    state: &AppState,
    base_url: &str,
    token: &str,
    allow_insecure_local_http: bool,
) -> AppResult<ServerProfileDto> {
    let result = server_test_connection(state, base_url, token, allow_insecure_local_http).await?;
    if !result.ok {
        return Err(DomainError::ServerIncompatible(
            "O servidor respondeu como indisponível ou degradado; conexão não salva.".to_string(),
        ));
    }

    let allow_http = effective_insecure_http(state, allow_insecure_local_http)?;
    let creds = state.credentials.clone();
    let token_owned = token.trim().to_string();
    blocking(move || creds.store(CREDENTIAL_REF_MEMCARD_TOKEN, &token_owned)).await?;

    let profile = ServerProfileDto {
        base_url: result.base_url,
        credential_ref: CREDENTIAL_REF_MEMCARD_TOKEN.to_string(),
        allow_insecure_local_http: allow_http,
        api_version: result.api_version,
        user_name: result.user_name,
        user_role: result.user_role,
        scopes: result.scopes,
        allow_restore: result.allow_restore,
        status: ConnectionStatus::Connected,
        last_tested_at: Some(result.checked_at),
        last_synced_at: None,
    };

    let repo = state.repo.clone();
    let profile_clone = profile.clone();
    if let Err(err) = blocking(move || repo.save_server_profile(&profile_clone)).await {
        let creds_rb = state.credentials.clone();
        let _ = blocking(move || creds_rb.delete(CREDENTIAL_REF_MEMCARD_TOKEN)).await;
        return Err(err);
    }
    state
        .logger
        .info(None, "Servidor MemCard conectado com sucesso.");
    Ok(profile)
}

pub fn server_disconnect(state: &AppState) -> AppResult<()> {
    state.credentials.delete(CREDENTIAL_REF_MEMCARD_TOKEN)?;
    state.repo.clear_server_profile()?;
    state.repo.clear_cache()?;
    let media_dir = state.data_dir.join("media-cache");
    if media_dir.is_dir() {
        let _ = std::fs::remove_dir_all(&media_dir);
    }
    state.logger.info(
        None,
        "Servidor MemCard desconectado; credencial e cache removidos.",
    );
    Ok(())
}

pub(crate) async fn load_active_server(state: &AppState) -> AppResult<(ServerProfileDto, String)> {
    let repo = state.repo.clone();
    let creds = state.credentials.clone();
    blocking(move || {
        let profile = repo.get_server_profile()?.ok_or_else(|| {
            DomainError::NotFound("Nenhum servidor MemCard configurado.".to_string())
        })?;
        if profile.credential_ref != CREDENTIAL_REF_MEMCARD_TOKEN {
            return Err(DomainError::Validation(
                "Referência de credencial inválida no perfil do servidor.".to_string(),
            ));
        }
        let token = creds.get(&profile.credential_ref)?.ok_or_else(|| {
            DomainError::AuthExpired(
                "Token do servidor não encontrado no cofre do sistema. Reconecte-se.".to_string(),
            )
        })?;
        Ok((profile, token))
    })
    .await
}

pub async fn server_get_overview(
    state: &AppState,
    _force_refresh: bool,
    cache_only: bool,
) -> AppResult<OverviewSnapshotDto> {
    if cache_only {
        let repo = state.repo.clone();
        if let Some((raw, fetched_at)) = blocking(move || repo.get_cache(CACHE_OVERVIEW)).await? {
            if let Ok(mut cached) = serde_json::from_str::<OverviewSnapshotDto>(&raw) {
                cached.from_cache = true;
                cached.fetched_at = fetched_at;
                return Ok(cached);
            }
        }
        return Err(DomainError::NotFound(
            "Cache local de visão geral ausente.".to_string(),
        ));
    }

    let (mut active, token) = load_active_server(state).await?;
    match state
        .server
        .fetch_overview(&active.base_url, &token, active.allow_insecure_local_http)
        .await
    {
        Ok(mut overview) => {
            overview.from_cache = false;
            let json = serde_json::to_string(&overview).ok();
            let fetched_at = overview.fetched_at.clone();
            active.status = ConnectionStatus::Connected;
            active.last_synced_at = Some(fetched_at.clone());
            let repo = state.repo.clone();
            let active_save = active.clone();
            blocking(move || {
                if let Some(payload) = json {
                    repo.put_cache(CACHE_OVERVIEW, &payload, &fetched_at)?;
                }
                repo.save_server_profile(&active_save)
            })
            .await?;
            Ok(overview)
        }
        Err(err) => {
            if matches!(err, DomainError::AuthRevoked(_)) {
                active.status = ConnectionStatus::Revoked;
                let repo = state.repo.clone();
                let active_save = active.clone();
                let _ = blocking(move || repo.save_server_profile(&active_save)).await;
                return Err(err);
            }
            if matches!(
                err,
                DomainError::AuthInvalidToken(_) | DomainError::AuthExpired(_)
            ) {
                active.status = ConnectionStatus::Expired;
                let repo = state.repo.clone();
                let active_save = active.clone();
                let _ = blocking(move || repo.save_server_profile(&active_save)).await;
                return Err(err);
            }
            if is_offline_fallback_error(&err) {
                let repo = state.repo.clone();
                if let Some((raw, fetched_at)) =
                    blocking(move || repo.get_cache(CACHE_OVERVIEW)).await?
                {
                    if let Ok(mut cached) = serde_json::from_str::<OverviewSnapshotDto>(&raw) {
                        cached.from_cache = true;
                        cached.fetched_at = fetched_at;
                        cached.status = ConnectionStatus::Disconnected;
                        return Ok(cached);
                    }
                }
            }
            Err(err)
        }
    }
}

pub async fn server_list_games(state: &AppState, params: GamesQuery) -> AppResult<GamesPageDto> {
    let sort_trimmed = params.sort.as_deref().unwrap_or("").trim();
    let is_base_filter = params.query.as_deref().unwrap_or("").is_empty()
        && params.platform.as_deref().unwrap_or("").is_empty()
        && !params.favorites_only
        && params.page <= 1;
    let cache_key: Option<&'static str> = if is_base_filter && sort_trimmed.is_empty() {
        Some(CACHE_GAMES_DEFAULT)
    } else if is_base_filter && sort_trimmed.eq_ignore_ascii_case("recent") {
        Some(CACHE_GAMES_RECENT)
    } else {
        None
    };

    let (profile, token) = load_active_server(state).await?;
    match state
        .server
        .fetch_games(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            &params,
        )
        .await
    {
        Ok(page) => {
            if let Some(key) = cache_key {
                let json = serde_json::to_string(&page).ok();
                let fetched_at = page.fetched_at.clone();
                let repo = state.repo.clone();
                blocking(move || {
                    if let Some(payload) = json {
                        repo.put_cache(key, &payload, &fetched_at)?;
                    }
                    Ok(())
                })
                .await?;
            }
            Ok(page)
        }
        Err(err) => {
            if let Some(key) = cache_key {
                if is_offline_fallback_error(&err) {
                    let repo = state.repo.clone();
                    if let Some((raw, fetched_at)) =
                        blocking(move || repo.get_cache(key)).await?
                    {
                        if let Ok(mut cached) = serde_json::from_str::<GamesPageDto>(&raw) {
                            cached.from_cache = true;
                            cached.fetched_at = fetched_at;
                            return Ok(cached);
                        }
                    }
                }
            }
            Err(err)
        }
    }
}

pub async fn server_get_game_detail(state: &AppState, game_id: i64) -> AppResult<GameDetailDto> {
    if game_id <= 0 {
        return Err(DomainError::Validation(
            "ID de jogo inválido; deve ser maior que zero.".to_string(),
        ));
    }
    let cache_key = format!("game:{game_id}");
    let (profile, token) = load_active_server(state).await?;
    match state
        .server
        .fetch_game_detail(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            game_id,
        )
        .await
    {
        Ok(detail) => {
            let json = serde_json::to_string(&detail).ok();
            let fetched_at = detail.fetched_at.clone();
            let repo = state.repo.clone();
            let key_owned = cache_key.clone();
            blocking(move || {
                if let Some(payload) = json {
                    repo.put_cache(&key_owned, &payload, &fetched_at)?;
                }
                Ok(())
            })
            .await?;
            Ok(detail)
        }
        Err(err) => {
            if is_offline_fallback_error(&err) {
                let repo = state.repo.clone();
                if let Some((raw, fetched_at)) =
                    blocking(move || repo.get_cache(&cache_key)).await?
                {
                    if let Ok(mut cached) = serde_json::from_str::<GameDetailDto>(&raw) {
                        cached.from_cache = true;
                        cached.fetched_at = fetched_at;
                        return Ok(cached);
                    }
                }
            }
            Err(err)
        }
    }
}

pub async fn server_list_conflicts(state: &AppState, status: &str) -> AppResult<ConflictsListDto> {
    let normalized = match status.trim().to_ascii_lowercase().as_str() {
        "open" => "open",
        "resolved" => "resolved",
        "all" => "all",
        other => {
            return Err(DomainError::Validation(format!(
                "Filtro de status de conflito inválido: '{other}'. Use 'open', 'resolved' ou 'all'."
            )));
        }
    };
    let cache_key = format!("{CACHE_CONFLICTS_PREFIX}{normalized}");

    let (profile, token) = load_active_server(state).await?;
    match state
        .server
        .fetch_conflicts(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            normalized,
        )
        .await
    {
        Ok(list) => {
            let json = serde_json::to_string(&list).ok();
            let fetched_at = list.fetched_at.clone();
            let repo = state.repo.clone();
            let key_owned = cache_key.clone();
            blocking(move || {
                if let Some(payload) = json {
                    repo.put_cache(&key_owned, &payload, &fetched_at)?;
                }
                Ok(())
            })
            .await?;
            Ok(list)
        }
        Err(err) => {
            if is_offline_fallback_error(&err) {
                let repo = state.repo.clone();
                if let Some((raw, fetched_at)) =
                    blocking(move || repo.get_cache(&cache_key)).await?
                {
                    if let Ok(mut cached) = serde_json::from_str::<ConflictsListDto>(&raw) {
                        cached.from_cache = true;
                        cached.fetched_at = fetched_at;
                        return Ok(cached);
                    }
                }
            }
            Err(err)
        }
    }
}

pub async fn server_get_storage(state: &AppState) -> AppResult<StorageSnapshotDto> {
    let (profile, token) = load_active_server(state).await?;
    match state
        .server
        .fetch_storage(&profile.base_url, &token, profile.allow_insecure_local_http)
        .await
    {
        Ok(mut snap) => {
            if let Ok((alive, jobs)) = state
                .server
                .fetch_jobs(&profile.base_url, &token, profile.allow_insecure_local_http)
                .await
            {
                snap.scanner_alive = alive;
                snap.jobs = jobs;
            }
            let json = serde_json::to_string(&snap).ok();
            let fetched_at = snap.fetched_at.clone();
            let repo = state.repo.clone();
            blocking(move || {
                if let Some(payload) = json {
                    repo.put_cache(CACHE_STORAGE, &payload, &fetched_at)?;
                }
                Ok(())
            })
            .await?;
            Ok(snap)
        }
        Err(err) => {
            if is_offline_fallback_error(&err) {
                let repo = state.repo.clone();
                if let Some((raw, fetched_at)) =
                    blocking(move || repo.get_cache(CACHE_STORAGE)).await?
                {
                    if let Ok(mut cached) = serde_json::from_str::<StorageSnapshotDto>(&raw) {
                        cached.from_cache = true;
                        cached.fetched_at = fetched_at;
                        return Ok(cached);
                    }
                }
            }
            Err(err)
        }
    }
}

pub async fn server_trigger_scan(
    state: &AppState,
    options: ScanTriggerOptions,
) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "server_scan",
            Some("server-scan"),
            "Solicitando varredura ao servidor",
        )
    })
    .await?;

    let (profile, token) = match load_active_server(state).await {
        Ok(pair) => pair,
        Err(err) => {
            guard.fail(&err);
            return Err(err);
        }
    };

    match state
        .server
        .trigger_scan(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            &options,
        )
        .await
    {
        Ok(res) if res.accepted => Ok(guard.complete("Solicitada", Some(res.message))),
        Ok(res) => {
            let err = DomainError::Conflict(res.message);
            guard.fail(&err);
            Err(err)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn pc_agent_status(state: &AppState) -> PcAgentStatusDto {
    let res_dir = state.resource_dir();
    let mut dto = inspect_pc_agent_with_resources(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir(),
        &default_pc_agent_binary_path(),
        res_dir.as_deref(),
    );
    let pending_ops = state.repo.list_pending_wrapper_ops().unwrap_or_default();
    let pending_map: std::collections::HashMap<String, bool> = pending_ops
        .into_iter()
        .map(|op| (op.game_name.to_lowercase(), op.enabled))
        .collect();
    for g in &mut dto.games {
        if let Some(&pending_enabled) = pending_map.get(&g.name.to_lowercase()) {
            if pending_enabled {
                g.wrapper_state = "pending_steam_close".to_string();
                g.auto_sync_disabled = false;
            } else {
                g.wrapper_state = "pending_disable".to_string();
                g.auto_sync_disabled = true;
            }
        }
        if let Some(ev) = dto
            .recent_events
            .iter()
            .find(|ev| ev.game.eq_ignore_ascii_case(&g.name))
        {
            g.last_sync_at = Some(ev.ts.clone());
            if ev.status == "error" && ev.phase != "test" && !ev.last_error.is_empty() {
                g.last_error = Some(ev.last_error.clone());
                if g.wrapper_state != "pending_steam_close"
                    && g.wrapper_state != "pending_disable"
                {
                    g.wrapper_state = "error".to_string();
                }
            }
        }
    }
    dto.pending_count = dto.pending_count.max(pending_map.len());
    dto
}

pub async fn pc_agent_run_scan(state: &AppState) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_scan",
            Some("pc-agent"),
            "Executando scan manual local",
        )
    })
    .await?;
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    match run_pc_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &["--scan", "--no-auto-wrap"],
        Duration::from_secs(60),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => {
            // Keep Auto Sync enabled automatically for newly discovered games (or queue if Steam is open).
            let _ = reconcile_autosync_wrappers(state, false).await;
            Ok(guard.complete("Concluído", Some(output)))
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn pc_agent_run_sync(
    state: &AppState,
    game_name: Option<&str>,
) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_sync",
            Some("pc-agent"),
            "Sincronizando agente local",
        )
    })
    .await?;
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    let args: Vec<&str> = match game_name.map(str::trim).filter(|s| !s.is_empty()) {
        Some(name) => vec!["--game", name, "--mode", "sync", "--no-auto-wrap"],
        None => vec!["--mode", "sync", "--no-auto-wrap"],
    };
    match run_pc_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &args,
        Duration::from_secs(120),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn pc_agent_install_persistent(state: &AppState) -> AppResult<PcAgentStatusDto> {
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    let msg = install_persistent_pc_agent(&binary, res_dir.as_deref())?;
    state.logger.info(None, &msg);
    Ok(pc_agent_status(state))
}

pub async fn pc_agent_set_game_wrapper(
    state: &AppState,
    game_name: &str,
    enabled: bool,
) -> AppResult<OperationRecordDto> {
    let clean_name = game_name.trim().to_string();
    crate::infrastructure::local::pc_agent::validate_game_name_arg(&clean_name)?;
    let ops = state.operations.clone();
    let operation_name = clean_name.clone();
    let verb = if enabled { "Ativando" } else { "Desativando" };
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_wrappers",
            Some("pc-agent"),
            &format!("{verb} sincronização automática de {operation_name}"),
        )
    })
    .await?;

    let config_path = default_pc_agent_config_path();
    let cfg_clone = config_path.clone();
    let name_for_cfg = clean_name.clone();
    let launcher_opt = blocking(move || {
        crate::infrastructure::local::pc_agent::set_pc_game_auto_sync_disabled(
            &cfg_clone,
            &name_for_cfg,
            !enabled,
        )
    })
    .await?;
    let is_steam_game = launcher_opt
        .as_deref()
        .map(|l| l == "steam")
        .unwrap_or(true);

    // Honest queue when Steam is running for Steam games: never touch shortcuts.vdf/localconfig.vdf while Steam holds them.
    if is_steam_running() && is_steam_game {
        if let Some(probe) = crate::infrastructure::local::pc_agent::probe_configured_steam_game_wrapper(
            &config_path,
            &clean_name,
        ) {
            if enabled
                && probe.is_non_steam
                && !probe.matched
                && !crate::infrastructure::local::pc_agent::configured_game_has_existing_exe(
                    &config_path,
                    &clean_name,
                )
            {
                let cfg_rb = config_path.clone();
                let name_rb = clean_name.clone();
                let _ = blocking(move || {
                    crate::infrastructure::local::pc_agent::set_pc_game_auto_sync_disabled(
                        &cfg_rb, &name_rb, true,
                    )
                })
                .await;
                let _ = state.repo.remove_pending_wrapper_op(&clean_name);
                let err = DomainError::Validation(format!(
                    "Não foi possível ativar o Auto sync de '{clean_name}': o atalho não foi encontrado na Steam (shortcuts.vdf) e o executável não existe no disco."
                ));
                guard.fail(&err);
                return Err(err);
            }
            if enabled && probe.active {
                let _ = state.repo.remove_pending_wrapper_op(&clean_name);
                return Ok(guard.complete(
                    "Concluído",
                    Some(format!("Auto sync de {clean_name} já está ativo.")),
                ));
            }
            if !enabled && !probe.active {
                let _ = state.repo.remove_pending_wrapper_op(&clean_name);
                return Ok(guard.complete(
                    "Concluído",
                    Some(format!("Auto sync de {clean_name} desativado.")),
                ));
            }
        }
        state.repo.upsert_pending_wrapper_op(&clean_name, enabled)?;
        let pending_msg = if enabled {
            "Pendente — será ativado automaticamente assim que o Steam fechar."
        } else {
            "Pendente — será desativado automaticamente assim que o Steam fechar."
        };
        crate::infrastructure::local::pc_agent::append_auto_sync_event(
            &default_pc_agent_state_dir(),
            &clean_name,
            "wrapper",
            "ok",
            "monitor",
            pending_msg,
            0,
        );
        return Ok(guard.complete(
            "Pendente — feche o Steam",
            Some(format!(
                "Auto sync de {clean_name} salvo como pendente. Feche o Steam ou clique em 'Fechar Steam e aplicar'."
            )),
        ));
    }

    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    let bin_clone = binary.clone();
    let res_clone = res_dir.clone();
    let _ = blocking(move || {
        crate::infrastructure::local::pc_agent::reconcile_managed_agents_and_tools(
            res_clone.as_deref(),
        );
        if !bin_clone.is_file() {
            let _ = install_persistent_pc_agent(&bin_clone, res_clone.as_deref());
        }
        Ok(())
    })
    .await;

    if enabled && is_steam_game {
        let binding = state
            .repo
            .get_game_prefix_binding(&crate::infrastructure::local::prefixes::make_game_key(
                "steam",
                &clean_name,
            ))
            .ok()
            .flatten();
        let binding_prefix = binding.as_ref().and_then(|b| b.prefix_path.clone());
        let binding_proton = binding.as_ref().and_then(|b| b.proton_tool.clone());
        let cfg_ensure = config_path.clone();
        let name_ensure = clean_name.clone();
        let _ = blocking(move || {
            crate::infrastructure::local::pc_agent::ensure_configured_non_steam_shortcut(
                &cfg_ensure,
                &name_ensure,
                binding_prefix.as_deref(),
                binding_proton.as_deref(),
            )
        })
        .await;
    }

    let args: Vec<&str> = if enabled {
        vec!["--game", &clean_name, "--install-wrappers"]
    } else {
        vec!["--game", &clean_name, "--unwrap"]
    };
    match run_pc_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &args,
        Duration::from_secs(60),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => {
            if is_steam_game {
                let probe =
                    crate::infrastructure::local::pc_agent::probe_configured_steam_game_wrapper(
                        &config_path,
                        &clean_name,
                    );
                if enabled && !probe.as_ref().is_some_and(|p| p.active) {
                    let cfg_rb = config_path.clone();
                    let name_rb = clean_name.clone();
                    let _ = blocking(move || {
                        crate::infrastructure::local::pc_agent::set_pc_game_auto_sync_disabled(
                            &cfg_rb, &name_rb, true,
                        )
                    })
                    .await;
                    let _ = state.repo.remove_pending_wrapper_op(&clean_name);
                    let err = DomainError::Validation(format!(
                        "Não foi possível ativar o Auto sync de '{clean_name}': o atalho não foi encontrado na Steam (shortcuts.vdf). Adicione o jogo novamente na Central Steam e tente de novo."
                    ));
                    guard.fail(&err);
                    return Err(err);
                }
                if !enabled && probe.as_ref().is_some_and(|p| p.active) {
                    let err = DomainError::Unexpected(format!(
                        "O wrapper de '{clean_name}' continuou ativo na Steam após a remoção. Feche a Steam completamente e tente novamente."
                    ));
                    guard.fail(&err);
                    return Err(err);
                }
            }
            let _ = state.repo.remove_pending_wrapper_op(&clean_name);
            Ok(guard.complete("Concluído", Some(output)))
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

/// Ensures Auto Sync remains enabled for every game not explicitly opted out (`auto_sync_disabled`),
/// applies any queued `pending_wrapper_ops` when Steam is closed, and queues unwrapped Steam games
/// while Steam is running. Returns `(applied_count, queued_count)`.
pub async fn reconcile_autosync_wrappers(state: &AppState, notify: bool) -> (usize, usize) {
    let config_path = default_pc_agent_config_path();
    if !config_path.is_file() {
        return (0, 0);
    }
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    let bin_clone = binary.clone();
    let res_clone = res_dir.clone();
    let _ = blocking(move || {
        crate::infrastructure::local::pc_agent::reconcile_managed_agents_and_tools(
            res_clone.as_deref(),
        );
        if !bin_clone.is_file() {
            let _ = install_persistent_pc_agent(&bin_clone, res_clone.as_deref());
        }
        Ok(())
    })
    .await;

    let mut applied = 0usize;
    let mut queued = 0usize;

    if !is_steam_running() {
        // 1. Apply any pending wrapper operations first.
        if let Ok(pending) = state.repo.list_pending_wrapper_ops() {
            for op in pending {
                // Re-check before invoking agent in case Steam just started.
                if is_steam_running() {
                    break;
                }
                if op.enabled {
                    let binding = state
                        .repo
                        .get_game_prefix_binding(
                            &crate::infrastructure::local::prefixes::make_game_key(
                                "steam",
                                &op.game_name,
                            ),
                        )
                        .ok()
                        .flatten();
                    let binding_prefix = binding.as_ref().and_then(|b| b.prefix_path.clone());
                    let binding_proton = binding.as_ref().and_then(|b| b.proton_tool.clone());
                    let cfg_ensure = config_path.clone();
                    let name_ensure = op.game_name.clone();
                    let _ = blocking(move || {
                        crate::infrastructure::local::pc_agent::ensure_configured_non_steam_shortcut(
                            &cfg_ensure,
                            &name_ensure,
                            binding_prefix.as_deref(),
                            binding_proton.as_deref(),
                        )
                    })
                    .await;
                }
                let flag = if op.enabled {
                    "--install-wrappers"
                } else {
                    "--unwrap"
                };
                let cancel = tokio_util::sync::CancellationToken::new();
                let ok = run_pc_agent_resolved(
                    &binary,
                    res_dir.as_deref(),
                    &["--game", &op.game_name, flag],
                    Duration::from_secs(45),
                    cancel,
                )
                .await
                .is_ok();
                if ok {
                    let _ = state.repo.remove_pending_wrapper_op(&op.game_name);
                    applied += 1;
                }
            }
        }

        // 2. Re-check all configured games and restore wrappers for any non-opted-out game.
        if !is_steam_running() {
            let status = inspect_pc_agent_with_resources(
                &config_path,
                &default_pc_agent_state_dir(),
                &binary,
                res_dir.as_deref(),
            );
            let mut needs_bulk_wrap = false;
            for g in &status.games {
                if !g.enabled || g.auto_sync_disabled || g.wrapped {
                    continue;
                }
                if g.launcher == "steam" {
                    if let Some(probe) =
                        crate::infrastructure::local::pc_agent::probe_configured_steam_game_wrapper(
                            &config_path,
                            &g.name,
                        )
                    {
                        if !probe.active {
                            needs_bulk_wrap = true;
                            break;
                        }
                    }
                } else if matches!(g.launcher.as_str(), "heroic" | "lutris") || g.accessible {
                    needs_bulk_wrap = true;
                    break;
                }
            }
            if needs_bulk_wrap && !is_steam_running() {
                let before_wrapped = status.wrapped_count;
                let cancel = tokio_util::sync::CancellationToken::new();
                if run_pc_agent_resolved(
                    &binary,
                    res_dir.as_deref(),
                    &["--install-wrappers"],
                    Duration::from_secs(60),
                    cancel,
                )
                .await
                .is_ok()
                {
                    let after = inspect_pc_agent_with_resources(
                        &config_path,
                        &default_pc_agent_state_dir(),
                        &binary,
                        res_dir.as_deref(),
                    );
                    if after.wrapped_count > before_wrapped {
                        applied += after.wrapped_count - before_wrapped;
                    }
                }
            }
        }

        if notify && applied > 0 {
            let should_notify = state
                .repo
                .get_settings()
                .map(|s| s.notify_on_game_sync)
                .unwrap_or(true);
            if should_notify {
                crate::infrastructure::local::pc_agent::send_native_notification(
                    "Auto sync ativo",
                    &format!("{applied} jogo(s) atualizado(s)."),
                    false,
                );
            }
        }
        return (applied, queued);
    }

    // Steam IS running: never touch shortcuts.vdf or localconfig.vdf.
    // Clean up stale pending ops and queue any unwrapped non-opted-out Steam games.
    let status = inspect_pc_agent_with_resources(
        &config_path,
        &default_pc_agent_state_dir(),
        &binary,
        res_dir.as_deref(),
    );
    let pending = state.repo.list_pending_wrapper_ops().unwrap_or_default();
    let pending_set: std::collections::HashSet<String> = pending
        .iter()
        .map(|op| op.game_name.to_lowercase())
        .collect();
    for op in &pending {
        if let Some(probe) =
            crate::infrastructure::local::pc_agent::probe_configured_steam_game_wrapper(
                &config_path,
                &op.game_name,
            )
        {
            if (op.enabled && probe.active) || (!op.enabled && !probe.active) {
                let _ = state.repo.remove_pending_wrapper_op(&op.game_name);
            }
        }
    }
    for g in &status.games {
        if !g.enabled || g.auto_sync_disabled || g.wrapped {
            continue;
        }
        if g.launcher == "steam" {
            if pending_set.contains(&g.name.to_lowercase()) {
                continue;
            }
            if let Some(probe) =
                crate::infrastructure::local::pc_agent::probe_configured_steam_game_wrapper(
                    &config_path,
                    &g.name,
                )
            {
                if !probe.active
                    && (probe.matched
                        || crate::infrastructure::local::pc_agent::configured_game_has_existing_exe(
                            &config_path,
                            &g.name,
                        ))
                    && state.repo.upsert_pending_wrapper_op(&g.name, true).is_ok()
                {
                    queued += 1;
                }
            }
        } else if matches!(g.launcher.as_str(), "heroic" | "lutris") {
            let cancel = tokio_util::sync::CancellationToken::new();
            if run_pc_agent_resolved(
                &binary,
                res_dir.as_deref(),
                &["--game", &g.name, "--install-wrappers"],
                Duration::from_secs(45),
                cancel,
            )
            .await
            .is_ok()
            {
                applied += 1;
            }
        }
    }
    (applied, queued)
}

pub async fn steam_close_and_apply_wrappers(state: &AppState) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_wrappers",
            Some("pc-agent"),
            "Fechando Steam e aplicando wrappers pendentes",
        )
    })
    .await?;

    // Request graceful Steam shutdown
    let _ = blocking(|| {
        let mut cmd = std::process::Command::new("steam");
        cmd.arg("-shutdown")
            .env_remove("LD_PRELOAD")
            .env_remove("LD_LIBRARY_PATH")
            .env_remove("APPIMAGE")
            .env_remove("APPDIR")
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null());
        let _ = cmd.spawn();
        Ok(())
    })
    .await;

    let mut closed = false;
    for _ in 0..60 {
        if !is_steam_running() {
            closed = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
    }
    if closed {
        tokio::time::sleep(Duration::from_millis(1500)).await;
        if is_steam_running() {
            closed = false;
        }
    }
    if !closed {
        let err = DomainError::Validation(
            "A Steam ainda está em execução. Feche-a manualmente e tente novamente.".to_string(),
        );
        guard.fail(&err);
        return Err(err);
    }

    let (applied, _queued) = reconcile_autosync_wrappers(state, true).await;
    let prefix_applied =
        crate::infrastructure::local::prefixes::apply_pending_prefix_bindings(state);
    Ok(guard.complete(
        "Concluído",
        Some(format!(
            "{} jogo(s) atualizado(s) com sucesso.",
            applied + prefix_applied
        )),
    ))
}

pub async fn pc_agent_test_game_autosync(
    state: &AppState,
    game_name: &str,
) -> AppResult<crate::domain::models::AutoSyncTestResultDto> {
    let clean_name = game_name.trim().to_string();
    crate::infrastructure::local::pc_agent::validate_game_name_arg(&clean_name)?;
    let started = std::time::Instant::now();
    let res_dir = state.resource_dir();
    let state_dir = default_pc_agent_state_dir();
    let binary = default_pc_agent_binary_path();
    let config_path = default_pc_agent_config_path();

    let mut details: Vec<String> = Vec::new();
    let mut wrapper_ok = false;
    let mut wrapper_target = "Não verificado".to_string();

    // 1. Check wrapper presence in the right file (`shortcuts.vdf` vs `localconfig.vdf` vs config)
    let raw_cfg = std::fs::read_to_string(&config_path).unwrap_or_default();
    if let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw_cfg) {
        if let Some(game) = val
            .get("games")
            .and_then(|v| v.as_array())
            .and_then(|arr| {
                arr.iter().find(|g| {
                    g.get("name")
                        .and_then(|n| n.as_str())
                        .map(|n| n.eq_ignore_ascii_case(&clean_name))
                        .unwrap_or(false)
                })
            })
        {
            let launcher = game
                .get("launcher")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim()
                .to_ascii_lowercase();
            let is_non_steam = game
                .get("is_non_steam")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let wrapped = game.get("wrapped").and_then(|v| v.as_bool()).unwrap_or(false);
            let sc_path = game
                .get("shortcuts_vdf_path")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            if launcher == "steam" {
                let mut app_ids: Vec<String> = Vec::new();
                if let Some(id) = game.get("app_id").and_then(|v| v.as_str()).map(str::trim) {
                    if !id.is_empty() {
                        app_ids.push(id.to_string());
                    }
                }
                if let Some(arr) = game.get("app_ids").and_then(|v| v.as_array()) {
                    for item in arr {
                        if let Some(s) = item.as_str().map(str::trim) {
                            if !s.is_empty() && !app_ids.iter().any(|x| x == s) {
                                app_ids.push(s.to_string());
                            }
                        }
                    }
                }
                if let Some(probe) = crate::infrastructure::local::pc_agent::probe_steam_game_wrapper(
                    &app_ids,
                    is_non_steam,
                    sc_path,
                ) {
                    wrapper_target = probe.target_label;
                    wrapper_ok = probe.active;
                } else {
                    wrapper_target = if is_non_steam {
                        "shortcuts.vdf (Non-Steam / SRM)".to_string()
                    } else {
                        "localconfig.vdf (Steam nativo)".to_string()
                    };
                    wrapper_ok = wrapped;
                }
            } else {
                wrapper_target = "launcher / config.json".to_string();
                wrapper_ok = wrapped;
            }
        }
    }
    if wrapper_ok {
        details.push(format!("Wrapper confirmado em {wrapper_target}."));
    } else {
        details.push(format!(
            "Wrapper ainda não está ativo em {wrapper_target} — ative o toggle Auto sync e feche a Steam para gravar."
        ));
    }

    // 2. Check persistent managed tools & agent (never `/tmp/.mount_*`)
    let rclone_res = crate::infrastructure::local::tools_manager::resolve_persistent_tool(
        "rclone",
        res_dir.as_deref(),
    );
    let ludusavi_res = crate::infrastructure::local::tools_manager::resolve_persistent_tool(
        "ludusavi",
        res_dir.as_deref(),
    );
    let rclone_ok = rclone_res
        .path
        .as_ref()
        .map(|p| !p.to_string_lossy().contains("/.mount_"))
        .unwrap_or(false);
    let ludusavi_ok = ludusavi_res
        .path
        .as_ref()
        .map(|p| !p.to_string_lossy().contains("/.mount_"))
        .unwrap_or(false);
    let agent_ok = binary.is_file() && !binary.to_string_lossy().contains("/.mount_");
    let tools_ok = rclone_ok && ludusavi_ok && agent_ok;
    if tools_ok {
        details.push("Ferramentas persistentes (agente, rclone e ludusavi) prontas em ~/.local/share/memcard-desktop/.".to_string());
    } else {
        details.push(format!(
            "Ferramentas incompletas (agente={agent_ok}, rclone={rclone_ok}, ludusavi={ludusavi_ok})."
        ));
    }

    // 3. Quick WebDAV dry-run connectivity check via rclone lsd (8s timeout)
    let mut webdav_ok = false;
    if let Some(rclone_bin) = rclone_res.path {
        let mut cmd = tokio::process::Command::new(rclone_bin);
        cmd.args(["lsd", "memcard-pc:", "--max-depth", "1", "--contimeout", "5s", "--timeout", "7s"])
            .env_remove("LD_PRELOAD")
            .env_remove("LD_LIBRARY_PATH")
            .env_remove("APPIMAGE")
            .env_remove("APPDIR")
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null());
        if let Ok(Ok(status)) = tokio::time::timeout(Duration::from_secs(8), cmd.status()).await {
            webdav_ok = status.success();
        }
    }
    if webdav_ok {
        details.push("Conectividade WebDAV (memcard-pc:) verificada.".to_string());
    } else {
        details.push("WebDAV não respondeu no teste rápido.".to_string());
    }

    // 4. Send sanitized desktop notification test
    let ok = wrapper_ok && tools_ok && webdav_ok;
    let notif_body = if ok {
        format!("Wrapper, rclone e WebDAV verificados para {clean_name}.")
    } else {
        format!("Verificação concluída com avisos para {clean_name}.")
    };
    let notification_ok = crate::infrastructure::local::pc_agent::send_native_notification(
        &format!("Auto sync de {clean_name}"),
        &notif_body,
        !ok,
    );
    details.push(if notification_ok {
        "Notificação nativa enviada no desktop.".to_string()
    } else {
        "Notificação nativa indisponível nesta sessão.".to_string()
    });

    crate::infrastructure::local::pc_agent::append_auto_sync_event(
        &state_dir,
        &clean_name,
        "test",
        if ok { "ok" } else { "error" },
        "test",
        &notif_body,
        started.elapsed().as_millis() as u64,
    );

    Ok(crate::domain::models::AutoSyncTestResultDto {
        ok,
        game_name: clean_name,
        wrapper_ok,
        wrapper_target,
        tools_ok,
        webdav_ok,
        notification_ok,
        details,
        checked_at: chrono::Utc::now().to_rfc3339(),
    })
}

pub async fn pc_agent_install_wrappers(state: &AppState) -> AppResult<OperationRecordDto> {
    if is_steam_running() {
        return Err(DomainError::Validation(
            "A Steam está aberta. Feche a Steam antes de ativar os wrappers em localconfig.vdf."
                .to_string(),
        ));
    }
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_wrappers",
            Some("pc-agent"),
            "Ativando wrappers nos launchers",
        )
    })
    .await?;
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    let status = inspect_pc_agent_with_resources(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir(),
        &binary,
        res_dir.as_deref(),
    );
    if status.needs_install_or_update {
        let bin_clone = binary.clone();
        let res_clone = res_dir.clone();
        if let Err(err) = blocking(move || {
            install_persistent_pc_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
        })
        .await
        {
            guard.fail(&err);
            return Err(err);
        }
    }
    match run_pc_agent_command(
        &binary,
        &["--install-wrappers"],
        Duration::from_secs(60),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn pc_agent_remove_wrappers(state: &AppState) -> AppResult<OperationRecordDto> {
    if is_steam_running() {
        return Err(DomainError::Validation(
            "A Steam está aberta. Feche a Steam antes de remover os wrappers em localconfig.vdf."
                .to_string(),
        ));
    }
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_wrappers",
            Some("pc-agent"),
            "Removendo wrappers dos launchers",
        )
    })
    .await?;
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    if !binary.is_file() {
        let bin_clone = binary.clone();
        let res_clone = res_dir.clone();
        if let Err(err) = blocking(move || {
            install_persistent_pc_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
        })
        .await
        {
            guard.fail(&err);
            return Err(err);
        }
    }
    match run_pc_agent_command(
        &binary,
        &["--unwrap"],
        Duration::from_secs(60),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn pc_agent_set_watch_service(
    state: &AppState,
    enabled: bool,
) -> AppResult<PcAgentStatusDto> {
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    if enabled {
        let status = inspect_pc_agent_with_resources(
            &default_pc_agent_config_path(),
            &default_pc_agent_state_dir(),
            &binary,
            res_dir.as_deref(),
        );
        if status.needs_install_or_update {
            let bin_clone = binary.clone();
            let res_clone = res_dir.clone();
            blocking(move || {
                install_persistent_pc_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
            })
            .await?;
        }
    }
    let bin_clone = binary.clone();
    let msg = blocking(move || set_watch_service_enabled(&bin_clone, enabled)).await?;
    let _ = state.repo.set_automation("save_monitoring", enabled);
    state.logger.info(None, &msg);
    Ok(pc_agent_status(state))
}

pub async fn pc_agent_force_pull(
    state: &AppState,
    game_name: &str,
    archive_name: Option<&str>,
) -> AppResult<OperationRecordDto> {
    let trimmed = game_name.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Informe o nome do jogo para carregar o save neste PC.".to_string(),
        ));
    }
    let archive_clean = archive_name.map(str::trim).filter(|s| !s.is_empty());
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "pc_agent_sync",
            Some("pc-agent"),
            "Carregando save do servidor para este PC",
        )
    })
    .await?;
    let binary = default_pc_agent_binary_path();
    let res_dir = state.resource_dir();
    let args: Vec<&str> = match archive_clean {
        Some(arch) => vec![
            "--game",
            trimmed,
            "--force-pull",
            "--archive",
            arch,
            "--no-auto-wrap",
        ],
        None => vec!["--game", trimmed, "--force-pull", "--no-auto-wrap"],
    };
    match run_pc_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &args,
        Duration::from_secs(120),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn automations_list(state: &AppState) -> AppResult<Vec<LocalAutomationDto>> {
    state.repo.list_automations()
}

pub fn automation_set(state: &AppState, key: &str, enabled: bool) -> AppResult<LocalAutomationDto> {
    let updated = state.repo.set_automation(key, enabled)?;
    state.logger.info(
        None,
        &format!("Automação local '{key}' alterada para enabled={enabled}"),
    );
    Ok(updated)
}

pub fn retroarch_scan_local(
    state: &AppState,
    custom_path: Option<&str>,
) -> AppResult<RetroArchScanResultDto> {
    if let Some(raw) = custom_path.map(str::trim).filter(|s| !s.is_empty()) {
        let discovered = detect_retroarch_saves_dir(None)
            .into_iter()
            .collect::<Vec<_>>();
        let safe = ensure_allowed_path(state, Path::new(raw), &discovered)?;
        return scan_retroarch_saves_readonly(Some(&safe.to_string_lossy()), 200);
    }
    scan_retroarch_saves_readonly(None, 200)
}

pub fn srm_detect(
    state: &AppState,
    extra_steam_roots: &[String],
    extra_srm_dir: Option<&str>,
) -> AppResult<SrmDetectionDto> {
    let safe_steam = validate_extra_steam_roots(state, extra_steam_roots)?;
    let safe_srm = match extra_srm_dir.map(str::trim).filter(|s| !s.is_empty()) {
        Some(raw) => {
            let discovered: Vec<PathBuf> = detect_steam_and_srm(&[], None)
                .srm_user_data_dirs
                .into_iter()
                .map(PathBuf::from)
                .collect();
            Some(
                ensure_allowed_path(state, Path::new(raw), &discovered)?
                    .to_string_lossy()
                    .into_owned(),
            )
        }
        None => None,
    };
    Ok(detect_steam_and_srm(&safe_steam, safe_srm.as_deref()))
}

fn validate_srm_user_data_dir(
    state: &AppState,
    user_data_dir: Option<&str>,
) -> AppResult<Option<String>> {
    match user_data_dir.map(str::trim).filter(|s| !s.is_empty()) {
        Some(raw) => {
            let discovered: Vec<PathBuf> = detect_steam_and_srm(&[], None)
                .srm_user_data_dirs
                .into_iter()
                .map(PathBuf::from)
                .collect();
            Ok(Some(
                ensure_allowed_path(state, Path::new(raw), &discovered)?
                    .to_string_lossy()
                    .into_owned(),
            ))
        }
        None => Ok(None),
    }
}

pub fn srm_list_parsers(
    state: &AppState,
    user_data_dir: Option<&str>,
) -> AppResult<SrmParsersListDto> {
    let safe_dir = validate_srm_user_data_dir(state, user_data_dir)?;
    list_memcard_parsers(safe_dir.as_deref())
}

pub async fn srm_pick_directory(initial_dir: Option<&str>) -> AppResult<Option<String>> {
    pick_game_directory(initial_dir).await
}

pub fn authorize_picked_save_file(state: &AppState, raw_path: &str) -> AppResult<String> {
    let trimmed = raw_path.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Nenhum arquivo selecionado.".to_string(),
        ));
    }
    let path = Path::new(trimmed);
    let meta = std::fs::symlink_metadata(path).map_err(|err| {
        DomainError::NotFound(format!("Arquivo selecionado não encontrado: {err}"))
    })?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(DomainError::PermissionDenied(
            "Apenas arquivos regulares podem ser selecionados para envio.".to_string(),
        ));
    }
    if meta.len() > MAX_PICKED_SAVE_BYTES {
        return Err(DomainError::Validation(
            "O arquivo selecionado excede o limite de 64 MiB.".to_string(),
        ));
    }
    let canon = std::fs::canonicalize(path).map_err(|err| {
        DomainError::PermissionDenied(format!("Falha ao resolver caminho do arquivo: {err}"))
    })?;
    let canon_str = canon.to_string_lossy().into_owned();
    // Menor privilégio: autoriza exclusivamente o arquivo exato escolhido pelo usuário.
    state
        .repo
        .add_authorized_root(&canon_str, "picked-save-file")?;
    Ok(canon_str)
}

pub async fn local_pick_save_file(
    state: &AppState,
    initial_dir: Option<&str>,
) -> AppResult<Option<String>> {
    let Some(selected) = pick_save_file(initial_dir).await? else {
        return Ok(None);
    };
    let repo = state.repo.clone();
    let creds = state.credentials.clone();
    let server = state.server.clone();
    let data_dir = state.data_dir.clone();
    let res_dir = state.resource_dir();
    let canon = blocking(move || {
        let tmp_state = AppState::from_components(repo, creds, server, &data_dir);
        if let Some(d) = res_dir {
            tmp_state.set_resource_dir(d);
        }
        authorize_picked_save_file(&tmp_state, &selected)
    })
    .await?;
    Ok(Some(canon))
}

pub fn local_open_save_dir(state: &AppState, raw_path: &str) -> AppResult<()> {
    let trimmed = raw_path.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Caminho local do save não informado.".to_string(),
        ));
    }
    let candidate = Path::new(trimmed);
    let target_dir = if candidate.is_file() {
        candidate.parent().unwrap_or(candidate)
    } else {
        candidate
    };
    if !target_dir.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Pasta local do save não encontrada: {}",
            target_dir.display()
        )));
    }

    let res_dir = state.resource_dir();
    let mut discovered = vec![state.downloads_dir.clone()];
    if let Some(ra_dir) = detect_retroarch_saves_dir(None) {
        discovered.push(ra_dir);
    }
    let pc = inspect_pc_agent_with_resources(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir(),
        &default_pc_agent_binary_path(),
        res_dir.as_deref(),
    );
    for g in pc.games {
        if let Some(p) = g.path {
            let gp = PathBuf::from(p);
            if gp.is_file() {
                if let Some(parent) = gp.parent() {
                    discovered.push(parent.to_path_buf());
                }
            } else {
                discovered.push(gp);
            }
        }
    }
    let sw = crate::infrastructure::local::switch_agent::inspect_switch_agent_with_resources(
        &crate::infrastructure::local::switch_agent::default_switch_agent_config_path(),
        &crate::infrastructure::local::switch_agent::default_switch_agent_state_dir(),
        &crate::infrastructure::local::switch_agent::default_switch_agent_binary_path(),
        res_dir.as_deref(),
    );
    for g in sw.games {
        let gp = PathBuf::from(g.local_dir);
        if gp.is_file() {
            if let Some(parent) = gp.parent() {
                discovered.push(parent.to_path_buf());
            }
        } else {
            discovered.push(gp);
        }
    }
    if let Ok(libs) = state.repo.list_storage_libraries() {
        for lib in libs {
            discovered.push(PathBuf::from(lib.root_path));
        }
    }

    let safe_dir = ensure_allowed_path(state, target_dir, &discovered)?;
    let mut cmd = std::process::Command::new("xdg-open");
    cmd.arg(&safe_dir)
        .env_remove("LD_PRELOAD")
        .env_remove("LD_LIBRARY_PATH")
        .env_remove("APPIMAGE")
        .env_remove("APPDIR")
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    cmd.spawn().map_err(|err| {
        DomainError::Unexpected(format!(
            "Não foi possível abrir o gerenciador de arquivos ({}): {err}",
            safe_dir.display()
        ))
    })?;
    Ok(())
}

pub fn srm_preview_parser_diff(
    state: &AppState,
    user_data_dir: Option<&str>,
    parsers: Option<&[SrmParserSpecDto]>,
) -> AppResult<ParserDiffDto> {
    let safe_dir = validate_srm_user_data_dir(state, user_data_dir)?;
    preview_parser_diff(safe_dir.as_deref(), parsers)
}

pub fn srm_apply_parser(
    state: &AppState,
    user_data_dir: Option<&str>,
    parsers: Option<&[SrmParserSpecDto]>,
) -> AppResult<ParserApplyResultDto> {
    let safe_dir = validate_srm_user_data_dir(state, user_data_dir)?;
    let guard = state.operations.begin(
        "srm_apply_parser",
        Some("srm-parser"),
        "Aplicando parsers MemCard no SRM",
    )?;
    match apply_parser(safe_dir.as_deref(), parsers, false) {
        Ok(res) => {
            let needs_switch_bin = parsers.is_some_and(|list| {
                list.iter()
                    .any(|spec| spec.parser_kind.as_deref() == Some("switch_recomp"))
            });
            if needs_switch_bin {
                let res_dir = state.resource_dir();
                let bin =
                    crate::infrastructure::local::switch_agent::default_switch_agent_binary_path();
                let _ = crate::infrastructure::local::switch_agent::install_persistent_switch_agent(
                    &bin,
                    res_dir.as_deref(),
                );
            }
            guard.complete(
                "Concluído",
                Some(format!("Parser {} em {}", res.action, res.config_path)),
            );
            Ok(res)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn srm_preview_desktop_launchers(
    state: &AppState,
    extra_steam_roots: &[String],
) -> AppResult<DesktopLauncherPreviewDto> {
    let safe_extra = validate_extra_steam_roots(state, extra_steam_roots)?;
    let detection = detect_steam_and_srm(&safe_extra, None);
    let roots: Vec<PathBuf> = detection
        .steam_roots
        .into_iter()
        .map(PathBuf::from)
        .collect();
    preview_desktop_launchers(&roots, &state.applications_dir, &state.desktop_dir)
}

pub fn srm_apply_desktop_launchers(
    state: &AppState,
    extra_steam_roots: &[String],
) -> AppResult<DesktopLauncherApplyResultDto> {
    let safe_extra = validate_extra_steam_roots(state, extra_steam_roots)?;
    let guard = state.operations.begin(
        "srm_apply_desktop",
        Some("srm-desktop"),
        "Gerando atalhos .desktop gerenciados",
    )?;
    let detection = detect_steam_and_srm(&safe_extra, None);
    let roots: Vec<PathBuf> = detection
        .steam_roots
        .into_iter()
        .map(PathBuf::from)
        .collect();
    match apply_desktop_launchers(&roots, &state.applications_dir, &state.desktop_dir) {
        Ok(res) => {
            guard.complete(
                "Concluído",
                Some(format!(
                    "{} criados, {} atualizados, {} externos preservados",
                    res.created, res.updated, res.preserved_external
                )),
            );
            Ok(res)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn srm_inspect_proton_health(
    state: &AppState,
    extra_steam_roots: &[String],
    extra_srm_dir: Option<&str>,
) -> AppResult<crate::domain::models::ProtonHealthReportDto> {
    let safe_extra = validate_extra_steam_roots(state, extra_steam_roots)?;
    let safe_srm = validate_srm_user_data_dir(state, extra_srm_dir)?;
    let detection = detect_steam_and_srm(&safe_extra, safe_srm.as_deref());
    let roots: Vec<PathBuf> = detection
        .steam_roots
        .into_iter()
        .map(PathBuf::from)
        .collect();
    let srm_dir = safe_srm
        .map(PathBuf::from)
        .or_else(|| detection.srm_user_data_dirs.first().map(PathBuf::from));
    Ok(
        crate::infrastructure::local::proton_health::inspect_steam_proton_health(
            &roots,
            srm_dir.as_deref(),
        ),
    )
}

pub fn srm_repair_proton_health(
    state: &AppState,
    extra_steam_roots: &[String],
    extra_srm_dir: Option<&str>,
) -> AppResult<crate::domain::models::ProtonHealthRepairResultDto> {
    let safe_extra = validate_extra_steam_roots(state, extra_steam_roots)?;
    let safe_srm = validate_srm_user_data_dir(state, extra_srm_dir)?;
    let guard = state.operations.begin(
        "srm_repair_proton_health",
        Some("proton-health"),
        "Reparando ferramentas e prefixos Proton corrompidos",
    )?;
    let detection = detect_steam_and_srm(&safe_extra, safe_srm.as_deref());
    let roots: Vec<PathBuf> = detection
        .steam_roots
        .into_iter()
        .map(PathBuf::from)
        .collect();
    let srm_dir = safe_srm
        .map(PathBuf::from)
        .or_else(|| detection.srm_user_data_dirs.first().map(PathBuf::from));
    let safety_root = default_pc_agent_state_dir().join("safety");
    match crate::infrastructure::local::proton_health::repair_steam_proton_health(
        &roots,
        srm_dir.as_deref(),
        &safety_root,
        false,
    ) {
        Ok(res) => {
            guard.complete(
                "Concluído",
                Some(format!(
                    "{} ferramenta(s) quarentenada(s), {} prefixo(s) reparado(s), {} save(s) preservado(s)",
                    res.quarantined_tools.len(),
                    res.repaired_prefixes.len(),
                    res.preserved_user_files
                )),
            );
            state.logger.info(
                Some("proton-health"),
                &format!(
                    "Reparo manual Proton: {} ferramenta(s) quarentenada(s), {} prefixo(s) reparado(s), {} mapeamento(s) Steam / {} SRM.",
                    res.quarantined_tools.len(),
                    res.repaired_prefixes.len(),
                    res.remapped_steam_entries,
                    res.remapped_srm_parsers
                ),
            );
            Ok(res)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn webdav_get_profile(state: &AppState) -> AppResult<Option<WebDavProfileDto>> {
    state.repo.get_webdav_profile()
}

pub async fn webdav_save_and_test(
    state: &AppState,
    base_url: &str,
    username: &str,
    password: &str,
    allow_insecure_local_http: bool,
) -> AppResult<WebDavTestResultDto> {
    let repo = state.repo.clone();
    let effective_http = blocking(move || {
        if !allow_insecure_local_http {
            return Ok(false);
        }
        Ok(repo.get_settings()?.allow_insecure_local_http)
    })
    .await?;

    let result = test_and_list_webdav(base_url, username, password, effective_http).await?;
    let creds = state.credentials.clone();
    let pwd_owned = password.to_string();
    blocking(move || {
        if pwd_owned.is_empty() {
            creds.delete(CREDENTIAL_REF_WEBDAV_PASSWORD)
        } else {
            creds.store(CREDENTIAL_REF_WEBDAV_PASSWORD, &pwd_owned)
        }
    })
    .await?;

    let profile = WebDavProfileDto {
        base_url: result.base_url.clone(),
        username: username.trim().to_string(),
        credential_ref: CREDENTIAL_REF_WEBDAV_PASSWORD.to_string(),
        allow_insecure_local_http: effective_http,
        status: if result.ok {
            "connected".to_string()
        } else {
            "error".to_string()
        },
        last_checked_at: Some(Utc::now().to_rfc3339()),
        last_message: Some(result.message.clone()),
    };

    let repo_save = state.repo.clone();
    if let Err(err) = blocking(move || repo_save.save_webdav_profile(&profile)).await {
        if !password.is_empty() {
            let creds_rb = state.credentials.clone();
            let _ = blocking(move || creds_rb.delete(CREDENTIAL_REF_WEBDAV_PASSWORD)).await;
        }
        return Err(err);
    }
    if result.ok && !password.is_empty() {
        let base_url_clone = result.base_url.clone();
        let user_clone = username.to_string();
        let pass_clone = password.to_string();
        let res_dir_for_dav = state.resource_dir();
        let sync_res = blocking(move || {
            let cfg_path =
                crate::infrastructure::local::switch_agent::default_switch_agent_config_path();
            let remote_name =
                crate::infrastructure::local::switch_agent::read_switch_remote_name(&cfg_path);
            let switch_r = crate::infrastructure::local::switch_agent::provision_rclone_jksv_remote(
                &remote_name,
                &base_url_clone,
                &user_clone,
                &pass_clone,
            );
            let pc_r = crate::infrastructure::local::pc_agent::provision_rclone_pc_remote(
                &base_url_clone,
                &user_clone,
                &pass_clone,
                res_dir_for_dav.as_deref(),
            );
            switch_r.and(pc_r)
        })
        .await;
        if let Err(err) = sync_res {
            state.logger.warn(
                None,
                &format!(
                    "Servidor de arquivos salvo, mas a atualização automática do rclone foi ignorada: {}",
                    crate::domain::redaction::redact_secrets(&err.to_string())
                ),
            );
        }
    }
    Ok(result)
}

pub async fn tools_install_or_repair(
    state: &AppState,
    tool_name: &str,
) -> AppResult<OperationRecordDto> {
    let clean = tool_name.trim().to_ascii_lowercase();
    if clean != "rclone" && clean != "ludusavi" {
        return Err(DomainError::Validation(format!(
            "Ferramenta desconhecida ou não gerenciável: '{tool_name}'."
        )));
    }
    let mut guard = state.operations.begin(
        "tools_install",
        Some(&format!("tool:{clean}")),
        &format!("Preparando {clean}…"),
    )?;
    let cancel = guard.cancel.clone();
    let res_dir = state.resource_dir();
    let result = crate::infrastructure::local::tools_manager::install_or_repair_tool(
        &clean,
        res_dir.as_deref(),
        |pct, stage| {
            guard.update_progress(Some(pct), stage);
        },
        cancel,
    )
    .await;
    match result {
        Ok(info) => {
            let msg = format!(
                "{} pronto ({})",
                info.name,
                info.version
                    .unwrap_or_else(|| info.expected_version.unwrap_or_default())
            );
            state.logger.info(Some(&guard.record.operation_id), &msg);
            Ok(guard.complete("Concluído", Some(msg)))
        }
        Err(err) => {
            state.logger.warn(
                Some(&guard.record.operation_id),
                &format!("Falha ao instalar {clean}: {err}"),
            );
            guard.fail(&err);
            Err(err)
        }
    }
}

pub fn app_export_diagnostics(
    state: &AppState,
) -> AppResult<crate::domain::models::DiagnosticsExportResultDto> {
    let generated_at = Utc::now().to_rfc3339();
    let res_dir = state.resource_dir();
    let pc = inspect_pc_agent_with_resources(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir(),
        &default_pc_agent_binary_path(),
        res_dir.as_deref(),
    );
    let sw = crate::infrastructure::local::switch_agent::inspect_switch_agent_with_resources(
        &crate::infrastructure::local::switch_agent::default_switch_agent_config_path(),
        &crate::infrastructure::local::switch_agent::default_switch_agent_state_dir(),
        &crate::infrastructure::local::switch_agent::default_switch_agent_binary_path(),
        res_dir.as_deref(),
    );
    let overlaps = crate::infrastructure::local::overlap_detector::detect_local_sync_overlaps(
        res_dir.as_deref(),
    );
    let log_tail = std::fs::read_to_string(state.logger.path())
        .ok()
        .map(|s| {
            let lines: Vec<&str> = s.lines().collect();
            let start = lines.len().saturating_sub(100);
            lines[start..].join("\n")
        })
        .unwrap_or_default();
    let payload = serde_json::json!({
        "schema": 1,
        "generatedAt": generated_at,
        "appVersion": APP_VERSION,
        "serverConnected": state.repo.get_server_profile()?.is_some(),
        "webdavConfigured": state.repo.get_webdav_profile()?.is_some(),
        "telemetryOptIn": state.repo.get_settings()?.telemetry_opt_in,
        "tools": crate::infrastructure::local::tools_manager::inspect_tools_diagnostics(res_dir.as_deref()),
        "pcAgent": {
            "installed": pc.installed,
            "version": pc.agent_version,
            "source": pc.source,
            "watchServiceActive": pc.watch_service_active,
            "watcherStatus": pc.watcher_status,
            "pendingCount": pc.pending_count,
            "lastError": pc.last_error,
        },
        "switchAgent": {
            "installed": sw.installed,
            "version": sw.agent_version,
            "source": sw.source,
            "watchServiceActive": sw.watch_service_active,
            "watcherStatus": sw.watcher_status,
        },
        "overlaps": overlaps,
        "logTail": log_tail,
    });
    let raw_json = serde_json::to_string_pretty(&payload)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao gerar diagnóstico: {e}")))?;
    let redacted = crate::domain::redaction::redact_diagnostics_text(&raw_json);
    let diag_dir = state.data_dir.join("diagnostics");
    std::fs::create_dir_all(&diag_dir)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao criar pasta de diagnóstico: {e}")))?;
    let fname = format!("memcard-diagnostics-{}.json", Utc::now().format("%Y%m%d-%H%M%S"));
    let out_path = diag_dir.join(fname);
    let bytes = redacted.as_bytes();
    crate::infrastructure::filesystem::atomic::atomic_write_bytes(&out_path, bytes, false)?;
    Ok(crate::domain::models::DiagnosticsExportResultDto {
        path: out_path.to_string_lossy().into_owned(),
        bytes: bytes.len() as u64,
        redacted: true,
        generated_at,
    })
}

#[cfg(test)]
mod phase6_tests {
    use super::*;

    #[test]
    fn app_settings_dto_defaults_telemetry_opt_in_false_for_old_json() {
        let legacy = r#"{"theme":"dark","compact":true,"allowInsecureLocalHttp":false}"#;
        let parsed: AppSettingsDto = serde_json::from_str(legacy).expect("legacy parse");
        assert!(!parsed.telemetry_opt_in);
        assert!(parsed.compact);
    }

    #[test]
    fn diagnostic_redaction_removes_secrets_and_private_paths() {
        let raw = format!(
            "{{\"log\":\"Authorization: Bearer mc_super_secret_token_99 /home/someone/saves/slot.srm\"}}"
        );
        let clean = crate::domain::redaction::redact_diagnostics_text(&raw);
        assert!(!clean.contains("mc_super_secret_token_99"));
        assert!(!clean.contains("/home/someone/"));
    }
}

pub fn webdav_disconnect(state: &AppState) -> AppResult<()> {
    state.credentials.delete(CREDENTIAL_REF_WEBDAV_PASSWORD)?;
    state.repo.clear_webdav_profile()?;
    state
        .logger
        .info(None, "WebDAV desconectado; credencial removida.");
    Ok(())
}
