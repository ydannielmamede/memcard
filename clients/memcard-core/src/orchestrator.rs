use std::collections::BTreeMap;
use std::path::Path;

use chrono::Utc;
use serde::{Deserialize, Serialize};

use crate::conflicts::{ConflictDescriptor, ConflictResolution, REMOTE_CONFLICTS_DIR};
use crate::engine::{
    backup_local_payload, decide_three_way, InitialConflictPolicy, SyncDecision, SyncStateFile,
};
use crate::error::{CoreError, CoreResult};
use crate::jksv::{
    build_device_zip_name, check_payload_sanity, hash_payload_map, is_jksv_auto_backup,
    is_old_device_zip_for_profile, read_jksv_zip_bytes, slugify_name, write_jksv_zip_bytes,
    zip_matches_profile, DEFAULT_IGNORE_PATTERNS, META_FILENAMES,
};
use crate::storage::StorageAdapter;
use crate::telemetry::{
    ClientGameTelemetry, ClientTelemetryPayload, REMOTE_CLIENTS_DIR, REMOTE_STATUS_FILENAME,
};
use crate::webdav::WebDavClient;

pub const CORE_AGENT_VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GameMappingConfig {
    pub name: String,
    pub jksv_folder: String,
    pub local_dir: String,
    #[serde(default)]
    pub jksv_profile: String,
    #[serde(default)]
    pub ignore_patterns: Vec<String>,
    #[serde(default = "default_true")]
    pub enabled: bool,
}

fn default_true() -> bool {
    true
}

impl GameMappingConfig {
    pub fn slug(&self) -> String {
        slugify_name(&self.name)
    }

    pub fn effective_ignore_patterns(&self) -> Vec<String> {
        if self.ignore_patterns.is_empty() {
            DEFAULT_IGNORE_PATTERNS.iter().map(|s| s.to_string()).collect()
        } else {
            self.ignore_patterns.clone()
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CoreSyncConfig {
    pub webdav_urls: Vec<String>,
    pub username: String,
    pub password: String,
    pub device_id: String,
    pub hostname: String,
    pub os: String,
    pub device_prefix: String,
    pub state_dir: String,
    #[serde(default)]
    pub jksv_profile: String,
    #[serde(default)]
    pub game_profiles: BTreeMap<String, String>,
    #[serde(default)]
    pub initial_conflict_policy: InitialConflictPolicy,
    #[serde(default = "default_true")]
    pub fixed_zip_mode: bool,
    #[serde(default = "default_true")]
    pub cleanup_old_zips: bool,
    #[serde(default)]
    pub games: Vec<GameMappingConfig>,
}

impl CoreSyncConfig {
    pub fn profile_for_folder(&self, jksv_folder: &str) -> String {
        let target = jksv_folder.trim().to_lowercase();
        for (k, v) in &self.game_profiles {
            if k.trim().to_lowercase() == target && !v.trim().is_empty() {
                return v.trim().to_string();
            }
        }
        self.jksv_profile.trim().to_string()
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct GameSyncOutcome {
    pub game: String,
    pub jksv_folder: String,
    pub action: String,
    pub remote_zip: String,
    pub detail: String,
    pub profile: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SyncRunSummary {
    pub active_origin: String,
    pub outcomes: Vec<GameSyncOutcome>,
    pub conflicts_opened: u32,
    pub telemetry_published: bool,
}

fn cache_meta_files(state_dir: &Path, slug: &str, meta: &BTreeMap<String, Vec<u8>>) -> CoreResult<()> {
    if meta.is_empty() {
        return Ok(());
    }
    let dir = state_dir.join("meta").join(slug);
    std::fs::create_dir_all(&dir)?;
    for (name, bytes) in meta {
        std::fs::write(dir.join(name), bytes)?;
    }
    Ok(())
}

fn load_cached_meta(state_dir: &Path, slug: &str) -> BTreeMap<String, Vec<u8>> {
    let mut out = BTreeMap::new();
    let dir = state_dir.join("meta").join(slug);
    let Ok(rd) = std::fs::read_dir(&dir) else {
        return out;
    };
    for entry in rd.flatten() {
        let path = entry.path();
        if !path.is_file() {
            continue;
        }
        let Some(name) = path.file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        if META_FILENAMES.contains(&name.to_ascii_lowercase().as_str()) {
            if let Ok(bytes) = std::fs::read(&path) {
                out.insert(name.to_string(), bytes);
            }
        }
    }
    out
}

async fn check_panel_conflict_resolution(
    dav: &WebDavClient,
    slug: &str,
    last_resolved_at: &str,
) -> Option<ConflictResolution> {
    let rel = format!("jksv/{REMOTE_CONFLICTS_DIR}/{slug}.resolved.json");
    let raw = dav.download_bytes(&rel).await.ok().flatten()?;
    let res: ConflictResolution = serde_json::from_slice(&raw).ok()?;
    res.normalized_side()?;
    if res.resolved_at.trim().is_empty() || res.resolved_at.trim() == last_resolved_at {
        return None;
    }
    Some(res)
}

async fn publish_conflict(
    dav: &WebDavClient,
    config: &CoreSyncConfig,
    game: &GameMappingConfig,
    local_payload: &BTreeMap<String, Vec<u8>>,
    cached_meta: &BTreeMap<String, Vec<u8>>,
    remote_zip: &str,
    remote_hash: &str,
    local_hash: &str,
    effective_profile: &str,
) -> CoreResult<()> {
    let slug = game.slug();
    let stamp = Utc::now().format("%Y%m%d-%H%M%S").to_string();
    let pc_zip_name = format!("CONFLICT-{slug}-{}-{stamp}.zip", config.device_id);
    let zip_bytes = write_jksv_zip_bytes(local_payload, cached_meta)?;

    let conflicts_root = format!("jksv/{REMOTE_CONFLICTS_DIR}");
    let _ = dav.mkcol(&conflicts_root).await;
    dav.upload_bytes(&format!("{conflicts_root}/{pc_zip_name}"), zip_bytes)
        .await?;

    let desc = ConflictDescriptor {
        slug: slug.clone(),
        game: game.name.clone(),
        jksv_folder: game.jksv_folder.clone(),
        device_id: config.device_id.clone(),
        hostname: config.hostname.clone(),
        profile: effective_profile.to_string(),
        remote_zip: remote_zip.to_string(),
        remote_hash: remote_hash.to_string(),
        local_hash: local_hash.to_string(),
        pc_conflict_zip: pc_zip_name,
        detected_at: Utc::now().to_rfc3339(),
    };
    let json_bytes = format!("{}\n", serde_json::to_string_pretty(&desc)?).into_bytes();
    dav.upload_bytes(&format!("{conflicts_root}/{slug}.json"), json_bytes)
        .await?;
    Ok(())
}

pub async fn sync_single_game(
    dav: &WebDavClient,
    config: &CoreSyncConfig,
    game: &GameMappingConfig,
    storage: &dyn StorageAdapter,
    state: &mut SyncStateFile,
) -> CoreResult<GameSyncOutcome> {
    if !game.enabled {
        return Ok(GameSyncOutcome {
            game: game.name.clone(),
            jksv_folder: game.jksv_folder.clone(),
            action: "skipped_disabled".to_string(),
            remote_zip: String::new(),
            detail: "Jogo desativado.".to_string(),
            profile: String::new(),
        });
    }

    let state_dir = Path::new(&config.state_dir);
    let slug = game.slug();
    let ignore = game.effective_ignore_patterns();
    let effective_profile = if !game.jksv_profile.trim().is_empty() {
        game.jksv_profile.trim().to_string()
    } else {
        config.profile_for_folder(&game.jksv_folder)
    };

    let mut gstate = state.games.get(&slug).cloned().unwrap_or_default();

    // 1. Checa resolução de conflito publicada pelo painel/API v1
    let mut forced_decision: Option<SyncDecision> = None;
    let mut applied_resolution_ts: Option<String> = None;
    if let Some(res) =
        check_panel_conflict_resolution(dav, &slug, &gstate.last_conflict_resolved_at).await
    {
        if let Some(side) = res.normalized_side() {
            forced_decision = Some(if side == "switch" {
                SyncDecision::Pull
            } else {
                SyncDecision::Push
            });
            applied_resolution_ts = Some(res.resolved_at);
        }
    }

    // 2. Lista zips remotos em jksv/<jksv_folder>/ filtrados pelo perfil
    let remote_folder = format!("jksv/{}", game.jksv_folder.trim_matches('/'));
    let entries = dav.list_dir(&remote_folder).await?;
    let mut matching_zips: Vec<_> = entries
        .into_iter()
        .filter(|e| {
            !e.is_dir
                && e.name.to_ascii_lowercase().ends_with(".zip")
                && !is_jksv_auto_backup(&e.name)
                && zip_matches_profile(&e.name, &effective_profile, &config.device_prefix)
        })
        .collect();
    matching_zips.sort_by(|a, b| a.mod_time.cmp(&b.mod_time).then_with(|| a.name.cmp(&b.name)));

    let latest_remote = matching_zips.last().cloned();
    let mut remote_payload = BTreeMap::new();
    let mut remote_zip_name = String::new();
    let mut remote_mtime = String::new();

    if let Some(ref latest) = latest_remote {
        remote_zip_name = latest.name.clone();
        remote_mtime = latest.mod_time.clone();
        let rel = format!("{remote_folder}/{}", latest.name);
        if let Some(bytes) = dav.download_bytes(&rel).await? {
            let (saves, meta) = read_jksv_zip_bytes(&bytes, &ignore)?;
            let _ = cache_meta_files(state_dir, &slug, &meta);
            remote_payload = saves;
        }
    }

    // 3. Lê payload local e calcula hashes determinísticos
    let local_payload = storage.read_payload(&game.local_dir, &ignore)?;
    let local_hash = hash_payload_map(&local_payload);
    let remote_hash = hash_payload_map(&remote_payload);

    let decision = forced_decision.unwrap_or_else(|| {
        decide_three_way(
            &local_hash,
            &remote_hash,
            &gstate.last_synced_hash,
            config.initial_conflict_policy,
            None,
        )
    });

    match decision {
        SyncDecision::UpToDate => {
            gstate.last_synced_hash = local_hash;
            gstate.last_remote_zip = remote_zip_name.clone();
            gstate.last_remote_mtime = remote_mtime;
            gstate.last_profile = effective_profile.clone();
            state.games.insert(slug, gstate);
            Ok(GameSyncOutcome {
                game: game.name.clone(),
                jksv_folder: game.jksv_folder.clone(),
                action: "up_to_date".to_string(),
                remote_zip: remote_zip_name,
                detail: "Saves já estão sincronizados.".to_string(),
                profile: effective_profile,
            })
        }
        SyncDecision::Pull => {
            if !local_payload.is_empty() {
                let _ = backup_local_payload(state_dir, &slug, &local_payload, 10);
            }
            storage.write_payload(&game.local_dir, &remote_payload)?;
            gstate.last_synced_hash = remote_hash;
            gstate.last_remote_zip = remote_zip_name.clone();
            gstate.last_remote_mtime = remote_mtime;
            gstate.last_profile = effective_profile.clone();
            if let Some(ts) = applied_resolution_ts {
                gstate.last_conflict_resolved_at = ts;
            }
            state.games.insert(slug, gstate);
            Ok(GameSyncOutcome {
                game: game.name.clone(),
                jksv_folder: game.jksv_folder.clone(),
                action: "pulled".to_string(),
                remote_zip: remote_zip_name,
                detail: "Save baixado da nuvem.".to_string(),
                profile: effective_profile,
            })
        }
        SyncDecision::Push => {
            if let Some(reason) = check_payload_sanity(&local_payload) {
                return Err(CoreError::SanityBlocked(reason));
            }
            let cached_meta = load_cached_meta(state_dir, &slug);
            let stamp = Utc::now().format("%Y-%m-%d_%H-%M-%S").to_string();
            let target_zip = build_device_zip_name(
                &config.device_prefix,
                &effective_profile,
                &stamp,
                config.fixed_zip_mode,
            );
            let zip_bytes = write_jksv_zip_bytes(&local_payload, &cached_meta)?;

            let _ = dav.mkcol(&remote_folder).await;
            dav.upload_bytes(&format!("{remote_folder}/{target_zip}"), zip_bytes)
                .await?;

            if config.cleanup_old_zips {
                for old in &matching_zips {
                    if is_old_device_zip_for_profile(
                        &old.name,
                        &target_zip,
                        &config.device_prefix,
                        &effective_profile,
                    ) {
                        let _ = dav.delete(&format!("{remote_folder}/{}", old.name)).await;
                    }
                }
            }

            gstate.last_synced_hash = local_hash;
            gstate.last_remote_zip = target_zip.clone();
            gstate.last_remote_mtime = Utc::now().to_rfc3339();
            gstate.last_profile = effective_profile.clone();
            if let Some(ts) = applied_resolution_ts {
                gstate.last_conflict_resolved_at = ts;
            }
            state.games.insert(slug, gstate);
            Ok(GameSyncOutcome {
                game: game.name.clone(),
                jksv_folder: game.jksv_folder.clone(),
                action: "pushed".to_string(),
                remote_zip: target_zip,
                detail: "Save enviado para a nuvem.".to_string(),
                profile: effective_profile,
            })
        }
        SyncDecision::Conflict => {
            let cached_meta = load_cached_meta(state_dir, &slug);
            let _ = publish_conflict(
                dav,
                config,
                game,
                &local_payload,
                &cached_meta,
                &remote_zip_name,
                &remote_hash,
                &local_hash,
                &effective_profile,
            )
            .await;
            Ok(GameSyncOutcome {
                game: game.name.clone(),
                jksv_folder: game.jksv_folder.clone(),
                action: "conflict".to_string(),
                remote_zip: remote_zip_name,
                detail: "Conflito detectado: ambos os lados foram alterados.".to_string(),
                profile: effective_profile,
            })
        }
    }
}

/// Orquestra failover LAN/Tailscale/HTTPS, sync de todos os jogos, estado atômico e telemetria.
pub async fn sync_all_games(
    config: &CoreSyncConfig,
    storage: &dyn StorageAdapter,
) -> CoreResult<SyncRunSummary> {
    let mut dav = WebDavClient::new(
        config.webdav_urls.clone(),
        &config.username,
        &config.password,
    )?;
    let active_origin = dav.resolve_reachable_origin().await?;

    let state_path = Path::new(&config.state_dir).join("state.json");
    let mut state = SyncStateFile::load(&state_path)?;

    let mut outcomes = Vec::new();
    let mut conflicts_opened: u32 = 0;

    for game in &config.games {
        let outcome = match sync_single_game(&dav, config, game, storage, &mut state).await {
            Ok(o) => o,
            Err(err) => GameSyncOutcome {
                game: game.name.clone(),
                jksv_folder: game.jksv_folder.clone(),
                action: "error".to_string(),
                remote_zip: String::new(),
                detail: err.to_string(),
                profile: config.profile_for_folder(&game.jksv_folder),
            },
        };
        if outcome.action == "conflict" {
            conflicts_opened += 1;
        }
        outcomes.push(outcome);
    }

    state.save_atomic(&state_path)?;

    // Publica telemetria multi-cliente em jksv/.memcard-clients/<device_id>.json
    let now_iso = Utc::now().to_rfc3339();
    let mut games_map = BTreeMap::new();
    for (game, out) in config.games.iter().zip(outcomes.iter()) {
        games_map.insert(
            game.jksv_folder.to_lowercase(),
            ClientGameTelemetry {
                game: game.name.clone(),
                jksv_folder: game.jksv_folder.clone(),
                local_dir: game.local_dir.clone(),
                profile: out.profile.clone(),
                action: out.action.clone(),
                remote_zip: out.remote_zip.clone(),
                detail: out.detail.clone(),
                wrapped: false,
                desktop_entry: String::new(),
                synced_at: now_iso.clone(),
                config_updated_at: String::new(),
            },
        );
    }

    let telemetry = ClientTelemetryPayload {
        device_id: config.device_id.clone(),
        hostname: config.hostname.clone(),
        os: config.os.clone(),
        platform_detail: format!("memcard-core/{}", config.os),
        agent_version: CORE_AGENT_VERSION.to_string(),
        pc_prefix: config.device_prefix.clone(),
        updated_at: now_iso,
        config_updated_at: String::new(),
        wrapped_games: Vec::new(),
        games: games_map,
    };

    let mut telemetry_published = false;
    if let Ok(json_str) = serde_json::to_string_pretty(&telemetry) {
        let payload = format!("{json_str}\n").into_bytes();
        let clients_dir = format!("jksv/{REMOTE_CLIENTS_DIR}");
        let _ = dav.mkcol(&clients_dir).await;
        if dav
            .upload_bytes(&format!("{clients_dir}/{}.json", config.device_id), payload.clone())
            .await
            .is_ok()
        {
            telemetry_published = true;
        }
        let _ = dav
            .upload_bytes(&format!("jksv/{REMOTE_STATUS_FILENAME}"), payload)
            .await;
    }

    Ok(SyncRunSummary {
        active_origin,
        outcomes,
        conflicts_opened,
        telemetry_published,
    })
}
