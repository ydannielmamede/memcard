use serde::{Deserialize, Serialize};

pub const REMOTE_CONFLICTS_DIR: &str = ".memcard-conflicts";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ConflictDescriptor {
    pub slug: String,
    pub game: String,
    pub jksv_folder: String,
    pub device_id: String,
    pub hostname: String,
    pub profile: String,
    pub remote_zip: String,
    pub remote_hash: String,
    pub local_hash: String,
    pub pc_conflict_zip: String,
    pub detected_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ConflictResolution {
    pub conflict_id: i64,
    pub jksv_folder: String,
    pub chosen_side: String, // "switch" | "pc"
    pub chosen_zip: String,
    pub resolved_at: String,
}

impl ConflictResolution {
    pub fn normalized_side(&self) -> Option<&'static str> {
        match self.chosen_side.trim().to_ascii_lowercase().as_str() {
            "switch" => Some("switch"),
            "pc" | "android" => Some("pc"),
            _ => None,
        }
    }
}
