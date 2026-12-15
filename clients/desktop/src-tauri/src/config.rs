use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use keyring::Entry;
use memcard_core::engine::InitialConflictPolicy;
use memcard_core::orchestrator::{CoreSyncConfig, GameMappingConfig};
use serde::{Deserialize, Serialize};

const KEYRING_SERVICE: &str = "dev.memcard.desktop";
const KEYRING_WEBDAV_PASS: &str = "webdav_password";
const KEYRING_API_TOKEN: &str = "api_token";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopGameEntry {
    pub name: String,
    pub jksv_folder: String,
    pub local_dir: String,
    #[serde(default)]
    pub jksv_profile: String,
    #[serde(default)]
    pub process_names: Vec<String>,
    #[serde(default = "default_true")]
    pub enabled: bool,
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopConfig {
    #[serde(default)]
    pub device_id: String,
    #[serde(default)]
    pub panel_url: String,
    #[serde(default)]
    pub webdav_urls: Vec<String>,
    #[serde(default)]
    pub webdav_user: String,
    #[serde(default)]
    pub jksv_profile: String,
    #[serde(default)]
    pub game_profiles: BTreeMap<String, String>,
    #[serde(default)]
    pub games: Vec<DesktopGameEntry>,
    #[serde(default)]
    pub paused: bool,
    #[serde(default)]
    pub state_dir: String,
}

impl Default for DesktopConfig {
    fn default() -> Self {
        Self {
            device_id: "desktop".to_string(),
            panel_url: String::new(),
            webdav_urls: Vec::new(),
            webdav_user: String::new(),
            jksv_profile: String::new(),
            game_profiles: BTreeMap::new(),
            games: Vec::new(),
            paused: false,
            state_dir: default_state_dir().to_string_lossy().to_string(),
        }
    }
}

pub fn home_dir() -> PathBuf {
    std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."))
}

pub fn config_file_path() -> PathBuf {
    home_dir()
        .join(".config")
        .join("memcard")
        .join("desktop-config.json")
}

pub fn default_state_dir() -> PathBuf {
    home_dir()
        .join(".local")
        .join("state")
        .join("memcard")
        .join("desktop")
}

pub fn load_config() -> DesktopConfig {
    let path = config_file_path();
    if let Ok(raw) = std::fs::read_to_string(&path) {
        if let Ok(mut cfg) = serde_json::from_str::<DesktopConfig>(&raw) {
            if cfg.state_dir.trim().is_empty() {
                cfg.state_dir = default_state_dir().to_string_lossy().to_string();
            }
            return cfg;
        }
    }
    DesktopConfig::default()
}

pub fn save_config(cfg: &DesktopConfig) -> Result<(), String> {
    let path = config_file_path();
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let body = serde_json::to_string_pretty(cfg).map_err(|e| e.to_string())?;
    std::fs::write(&path, format!("{body}\n")).map_err(|e| e.to_string())
}

pub fn save_secret(key: &str, value: &str) -> Result<(), String> {
    let entry = Entry::new(KEYRING_SERVICE, key).map_err(|e| e.to_string())?;
    entry.set_password(value).map_err(|e| e.to_string())
}

pub fn load_secret(key: &str) -> Option<String> {
    let entry = Entry::new(KEYRING_SERVICE, key).ok()?;
    entry.get_password().ok()
}

pub fn save_credentials(webdav_pass: &str, api_token: &str) -> Result<(), String> {
    save_secret(KEYRING_WEBDAV_PASS, webdav_pass)?;
    save_secret(KEYRING_API_TOKEN, api_token)?;
    Ok(())
}

pub fn load_webdav_password() -> String {
    load_secret(KEYRING_WEBDAV_PASS).unwrap_or_default()
}

pub fn load_api_token() -> String {
    load_secret(KEYRING_API_TOKEN).unwrap_or_default()
}

pub fn to_core_sync_config(cfg: &DesktopConfig) -> CoreSyncConfig {
    let os = if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "macos") {
        "macos"
    } else {
        "linux"
    };
    let hostname = std::env::var("HOSTNAME")
        .or_else(|_| std::env::var("COMPUTERNAME"))
        .unwrap_or_else(|_| "desktop".to_string());

    CoreSyncConfig {
        webdav_urls: cfg.webdav_urls.clone(),
        username: cfg.webdav_user.clone(),
        password: load_webdav_password(),
        device_id: cfg.device_id.clone(),
        hostname,
        os: os.to_string(),
        device_prefix: "PC - ".to_string(),
        state_dir: if cfg.state_dir.is_empty() {
            default_state_dir().to_string_lossy().to_string()
        } else {
            cfg.state_dir.clone()
        },
        jksv_profile: cfg.jksv_profile.clone(),
        game_profiles: cfg.game_profiles.clone(),
        initial_conflict_policy: InitialConflictPolicy::Newest,
        fixed_zip_mode: true,
        cleanup_old_zips: true,
        games: cfg
            .games
            .iter()
            .map(|g| GameMappingConfig {
                name: g.name.clone(),
                jksv_folder: g.jksv_folder.clone(),
                local_dir: g.local_dir.clone(),
                jksv_profile: g.jksv_profile.clone(),
                ignore_patterns: Vec::new(),
                enabled: g.enabled,
            })
            .collect(),
    }
}

/// Migra `~/.config/memcard/switch-sync.json` e `state.json` (preservando `last_synced_hash` sem falsos conflitos).
pub fn import_legacy_switch_sync() -> Result<String, String> {
    let home = home_dir();
    let legacy_cfg = home.join(".config").join("memcard").join("switch-sync.json");
    if !legacy_cfg.is_file() {
        return Ok(
            "Nenhuma configuração legada (~/.config/memcard/switch-sync.json) encontrada."
                .to_string(),
        );
    }

    let raw = std::fs::read_to_string(&legacy_cfg).map_err(|e| e.to_string())?;
    let parsed: serde_json::Value = serde_json::from_str(&raw).map_err(|e| e.to_string())?;
    let mut cfg = load_config();

    if let Some(prof) = parsed.get("jksv_profile").and_then(|v| v.as_str()) {
        if !prof.trim().is_empty() {
            cfg.jksv_profile = prof.trim().to_string();
        }
    }
    if let Some(gp) = parsed.get("game_profiles").and_then(|v| v.as_object()) {
        for (k, v) in gp {
            if let Some(s) = v.as_str() {
                cfg.game_profiles.insert(k.clone(), s.to_string());
            }
        }
    }

    let mut imported_games = 0usize;
    if let Some(arr) = parsed.get("games").and_then(|v| v.as_array()) {
        for item in arr {
            let name = item.get("name").and_then(|v| v.as_str()).unwrap_or("").trim();
            let jksv_folder = item
                .get("jksv_folder")
                .and_then(|v| v.as_str())
                .unwrap_or(name)
                .trim();
            let local_dir = item
                .get("local_dir")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .trim();
            if name.is_empty() || local_dir.is_empty() {
                continue;
            }
            let expanded = expand_tilde(local_dir, &home);
            let procs: Vec<String> = item
                .get("process_names")
                .and_then(|v| v.as_array())
                .map(|a| {
                    a.iter()
                        .filter_map(|p| p.as_str().map(String::from))
                        .collect()
                })
                .unwrap_or_default();

            cfg.games.retain(|g| !g.jksv_folder.eq_ignore_ascii_case(jksv_folder));
            cfg.games.push(DesktopGameEntry {
                name: name.to_string(),
                jksv_folder: jksv_folder.to_string(),
                local_dir: expanded,
                jksv_profile: item
                    .get("jksv_profile")
                    .and_then(|v| v.as_str())
                    .unwrap_or("")
                    .to_string(),
                process_names: procs,
                enabled: item.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true),
            });
            imported_games += 1;
        }
    }

    save_config(&cfg)?;

    // Copia state.json legado para preservar last_synced_hash e evitar conflitos falsos
    let legacy_state = home
        .join(".local")
        .join("state")
        .join("memcard")
        .join("switch-sync")
        .join("state.json");
    let mut state_note = "";
    if legacy_state.is_file() {
        let dest_dir = Path::new(&cfg.state_dir);
        let _ = std::fs::create_dir_all(dest_dir);
        if std::fs::copy(&legacy_state, dest_dir.join("state.json")).is_ok() {
            state_note = " + state.json preservado (zero falsos conflitos)";
        }
    }

    Ok(format!(
        "Migração concluída: {imported_games} jogo(s) importado(s) de {}{state_note}.",
        legacy_cfg.display()
    ))
}

fn expand_tilde(raw: &str, home: &Path) -> String {
    if let Some(rest) = raw.strip_prefix("~/") {
        home.join(rest).to_string_lossy().to_string()
    } else {
        raw.to_string()
    }
}

pub fn redact_logs(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len());
    for line in raw.lines() {
        if line.contains("mc_") || line.to_lowercase().contains("password") || line.to_lowercase().contains("bearer ") {
            out.push_str("<linha redigida por segurança>\n");
        } else {
            out.push_str(line);
            out.push('\n');
        }
    }
    out
}
