use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

pub const REMOTE_CLIENTS_DIR: &str = ".memcard-clients";
pub const REMOTE_STATUS_FILENAME: &str = ".memcard-pc-status.json";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ClientGameTelemetry {
    pub game: String,
    pub jksv_folder: String,
    pub local_dir: String,
    pub profile: String,
    pub action: String,
    pub remote_zip: String,
    pub detail: String,
    pub wrapped: bool,
    pub desktop_entry: String,
    pub synced_at: String,
    pub config_updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ClientTelemetryPayload {
    pub device_id: String,
    pub hostname: String,
    pub os: String,
    pub platform_detail: String,
    pub agent_version: String,
    pub pc_prefix: String,
    pub updated_at: String,
    pub config_updated_at: String,
    pub wrapped_games: Vec<String>,
    pub games: BTreeMap<String, ClientGameTelemetry>,
}
