pub mod conflicts;
pub mod discovery;
pub mod engine;
pub mod error;
pub mod jksv;
pub mod orchestrator;
pub mod storage;
pub mod telemetry;
pub mod webdav;

use std::collections::BTreeMap;

use crate::engine::InitialConflictPolicy;
use crate::orchestrator::{CoreSyncConfig, GameMappingConfig};
use crate::storage::LocalFsAdapter;
use crate::webdav::WebDavClient;

#[cfg(feature = "uniffi")]
uniffi::setup_scaffolding!();

#[derive(Debug, Clone)]
#[cfg_attr(feature = "uniffi", derive(uniffi::Record))]
pub struct FfiGameMapping {
    pub name: String,
    pub jksv_folder: String,
    pub local_dir: String,
    pub jksv_profile: String,
    pub enabled: bool,
}

#[derive(Debug, Clone)]
#[cfg_attr(feature = "uniffi", derive(uniffi::Record))]
pub struct FfiSyncConfig {
    pub webdav_urls: Vec<String>,
    pub username: String,
    pub password: String,
    pub device_id: String,
    pub hostname: String,
    pub os: String,
    pub device_prefix: String,
    pub state_dir: String,
    pub jksv_profile: String,
    pub initial_conflict_policy: String,
    pub games: Vec<FfiGameMapping>,
}

#[derive(Debug, Clone)]
#[cfg_attr(feature = "uniffi", derive(uniffi::Record))]
pub struct FfiGameOutcome {
    pub game: String,
    pub jksv_folder: String,
    pub action: String,
    pub remote_zip: String,
    pub detail: String,
    pub profile: String,
}

#[derive(Debug, Clone)]
#[cfg_attr(feature = "uniffi", derive(uniffi::Record))]
pub struct FfiSyncSummary {
    pub ok: bool,
    pub active_origin: String,
    pub error_message: String,
    pub conflicts_opened: u32,
    pub telemetry_published: bool,
    pub outcomes: Vec<FfiGameOutcome>,
}

fn parse_policy(raw: &str) -> InitialConflictPolicy {
    match raw.trim().to_ascii_lowercase().as_str() {
        "switch" => InitialConflictPolicy::Switch,
        "pc" | "android" => InitialConflictPolicy::Pc,
        "conflict" => InitialConflictPolicy::Conflict,
        _ => InitialConflictPolicy::Newest,
    }
}

/// Extrai Title ID (16 hex maiúsculos) de `.nx_save_meta.bin`.
#[cfg_attr(feature = "uniffi", uniffi::export)]
pub fn core_extract_title_id(nx_meta_bytes: Vec<u8>) -> Option<String> {
    jksv::extract_title_id_from_nx_meta(&nx_meta_bytes)
}

/// Gera slug compatível com o painel MemCard.
#[cfg_attr(feature = "uniffi", uniffi::export)]
pub fn core_slugify(name: String) -> String {
    jksv::slugify_name(&name)
}

/// Testa qual URL WebDAV (LAN -> Tailscale -> HTTPS) está acessível.
#[cfg_attr(feature = "uniffi", uniffi::export)]
pub fn core_probe_server(
    webdav_urls: Vec<String>,
    username: String,
    password: String,
) -> Option<String> {
    let rt = tokio::runtime::Runtime::new().ok()?;
    rt.block_on(async move {
        let mut dav = WebDavClient::new(webdav_urls, &username, &password).ok()?;
        dav.resolve_reachable_origin().await.ok()
    })
}

/// Executa sincronização completa de todos os jogos (chamada única para Kotlin/Android e Tauri).
#[cfg_attr(feature = "uniffi", uniffi::export)]
pub fn core_sync_all_games(cfg: FfiSyncConfig) -> FfiSyncSummary {
    let core_cfg = CoreSyncConfig {
        webdav_urls: cfg.webdav_urls,
        username: cfg.username,
        password: cfg.password,
        device_id: cfg.device_id,
        hostname: cfg.hostname,
        os: cfg.os,
        device_prefix: cfg.device_prefix,
        state_dir: cfg.state_dir,
        jksv_profile: cfg.jksv_profile,
        game_profiles: BTreeMap::new(),
        initial_conflict_policy: parse_policy(&cfg.initial_conflict_policy),
        fixed_zip_mode: true,
        cleanup_old_zips: true,
        games: cfg
            .games
            .into_iter()
            .map(|g| GameMappingConfig {
                name: g.name,
                jksv_folder: g.jksv_folder,
                local_dir: g.local_dir,
                jksv_profile: g.jksv_profile,
                ignore_patterns: Vec::new(),
                enabled: g.enabled,
            })
            .collect(),
    };

    let rt = match tokio::runtime::Runtime::new() {
        Ok(r) => r,
        Err(err) => {
            return FfiSyncSummary {
                ok: false,
                active_origin: String::new(),
                error_message: err.to_string(),
                conflicts_opened: 0,
                telemetry_published: false,
                outcomes: Vec::new(),
            };
        }
    };

    let storage = LocalFsAdapter;
    match rt.block_on(orchestrator::sync_all_games(&core_cfg, &storage)) {
        Ok(summary) => FfiSyncSummary {
            ok: true,
            active_origin: summary.active_origin,
            error_message: String::new(),
            conflicts_opened: summary.conflicts_opened,
            telemetry_published: summary.telemetry_published,
            outcomes: summary
                .outcomes
                .into_iter()
                .map(|o| FfiGameOutcome {
                    game: o.game,
                    jksv_folder: o.jksv_folder,
                    action: o.action,
                    remote_zip: o.remote_zip,
                    detail: o.detail,
                    profile: o.profile,
                })
                .collect(),
        },
        Err(err) => FfiSyncSummary {
            ok: false,
            active_origin: String::new(),
            error_message: err.to_string(),
            conflicts_opened: 0,
            telemetry_published: false,
            outcomes: Vec::new(),
        },
    }
}
