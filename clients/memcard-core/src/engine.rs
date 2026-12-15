use std::collections::BTreeMap;
use std::path::Path;

use chrono::Utc;
use serde::{Deserialize, Serialize};

use crate::error::CoreResult;

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum SyncDecision {
    UpToDate,
    Pull,
    Push,
    Conflict,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum InitialConflictPolicy {
    Newest,
    Switch,
    Pc,
    Conflict,
}

impl Default for InitialConflictPolicy {
    fn default() -> Self {
        Self::Newest
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct GameSyncState {
    #[serde(default)]
    pub last_synced_hash: String,
    #[serde(default)]
    pub last_remote_zip: String,
    #[serde(default)]
    pub last_remote_mtime: String,
    #[serde(default)]
    pub last_profile: String,
    #[serde(default)]
    pub last_conflict_resolved_at: String,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SyncStateFile {
    #[serde(default)]
    pub games: BTreeMap<String, GameSyncState>,
    #[serde(default)]
    pub title_ids: BTreeMap<String, String>,
}

impl SyncStateFile {
    pub fn load(path: &Path) -> CoreResult<Self> {
        if !path.is_file() {
            return Ok(Self::default());
        }
        let raw = std::fs::read_to_string(path)?;
        Ok(serde_json::from_str(&raw).unwrap_or_default())
    }

    pub fn save_atomic(&self, path: &Path) -> CoreResult<()> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let tmp = path.with_extension("json.tmp");
        let body = serde_json::to_string_pretty(self)?;
        std::fs::write(&tmp, format!("{body}\n"))?;
        std::fs::rename(tmp, path)?;
        Ok(())
    }
}

/// Decisão 3 vias pura (`local_hash` vs `remote_hash` vs `last_synced_hash`).
pub fn decide_three_way(
    local_hash: &str,
    remote_hash: &str,
    last_synced_hash: &str,
    initial_policy: InitialConflictPolicy,
    local_is_newer: Option<bool>,
) -> SyncDecision {
    if local_hash == remote_hash {
        return SyncDecision::UpToDate;
    }
    if local_hash.is_empty() && !remote_hash.is_empty() {
        return SyncDecision::Pull;
    }
    if !local_hash.is_empty() && remote_hash.is_empty() {
        return SyncDecision::Push;
    }

    // Sem histórico anterior (1ª sincronização): aplica initial_conflict_policy
    if last_synced_hash.is_empty() {
        return match initial_policy {
            InitialConflictPolicy::Switch => SyncDecision::Pull,
            InitialConflictPolicy::Pc => SyncDecision::Push,
            InitialConflictPolicy::Conflict => SyncDecision::Conflict,
            InitialConflictPolicy::Newest => match local_is_newer {
                Some(true) => SyncDecision::Push,
                Some(false) => SyncDecision::Pull,
                None => SyncDecision::Conflict,
            },
        };
    }

    let local_changed = local_hash != last_synced_hash;
    let remote_changed = remote_hash != last_synced_hash;

    match (local_changed, remote_changed) {
        (false, false) => SyncDecision::UpToDate,
        (false, true) => SyncDecision::Pull,
        (true, false) => SyncDecision::Push,
        (true, true) => SyncDecision::Conflict,
    }
}

/// Cria backup local com timestamp antes de sobrescrever saves (mantendo no máximo `max_keep`).
pub fn backup_local_payload(
    state_dir: &Path,
    game_slug: &str,
    payload: &BTreeMap<String, Vec<u8>>,
    max_keep: usize,
) -> CoreResult<Option<std::path::PathBuf>> {
    if payload.is_empty() {
        return Ok(None);
    }
    let stamp = Utc::now().format("%Y%m%d-%H%M%S").to_string();
    let root = state_dir.join("backups").join(game_slug);
    let dest = root.join(&stamp);
    std::fs::create_dir_all(&dest)?;
    for (rel, bytes) in payload {
        let out = dest.join(rel);
        if let Some(parent) = out.parent() {
            std::fs::create_dir_all(parent)?;
        }
        std::fs::write(out, bytes)?;
    }
    if max_keep > 0 {
        if let Ok(rd) = std::fs::read_dir(&root) {
            let mut dirs: Vec<std::path::PathBuf> = rd
                .filter_map(|e| e.ok().map(|d| d.path()))
                .filter(|p| p.is_dir())
                .collect();
            dirs.sort();
            while dirs.len() > max_keep {
                let oldest = dirs.remove(0);
                let _ = std::fs::remove_dir_all(oldest);
            }
        }
    }
    Ok(Some(dest))
}
