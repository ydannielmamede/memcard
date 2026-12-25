use std::path::{Path, PathBuf};

use crate::domain::models::SyncOverlapWarningDto;
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_config_path, default_pc_agent_binary_path, default_pc_agent_state_dir,
    inspect_pc_agent_with_resources,
};
use crate::infrastructure::local::retroarch::detect_retroarch_saves_dir;
use crate::infrastructure::local::switch_agent::{
    default_switch_agent_binary_path, default_switch_agent_config_path,
    default_switch_agent_state_dir, inspect_switch_agent_with_resources,
};

#[derive(Debug, Clone)]
pub struct ConfiguredFolderEntry {
    pub client: String,
    pub label: String,
    pub path: PathBuf,
}

fn normalize_path(path: &Path) -> PathBuf {
    std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf())
}

fn paths_overlap(a: &Path, b: &Path) -> bool {
    a == b || a.starts_with(b) || b.starts_with(a)
}

pub fn find_overlaps(entries: &[ConfiguredFolderEntry]) -> Vec<SyncOverlapWarningDto> {
    let normalized: Vec<(ConfiguredFolderEntry, PathBuf)> = entries
        .iter()
        .filter(|e| !e.path.as_os_str().is_empty())
        .map(|e| (e.clone(), normalize_path(&e.path)))
        .collect();

    let mut warnings = Vec::new();
    for i in 0..normalized.len() {
        for j in (i + 1)..normalized.len() {
            let (left, left_norm) = &normalized[i];
            let (right, right_norm) = &normalized[j];
            if left.client == right.client && left.label == right.label {
                continue;
            }
            if paths_overlap(left_norm, right_norm) {
                warnings.push(SyncOverlapWarningDto {
                    client_a: left.client.clone(),
                    label_a: left.label.clone(),
                    path_a: left_norm.to_string_lossy().into_owned(),
                    client_b: right.client.clone(),
                    label_b: right.label.clone(),
                    path_b: right_norm.to_string_lossy().into_owned(),
                    message: format!(
                        "Possível sincronização duplicada: {} ({}) e {} ({}) apontam para pastas sobrepostas.",
                        left.client, left.label, right.client, right.label
                    ),
                });
            }
        }
    }
    warnings
}

pub fn detect_local_sync_overlaps(resource_dir: Option<&Path>) -> Vec<SyncOverlapWarningDto> {
    let mut entries = Vec::new();
    let pc = inspect_pc_agent_with_resources(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir(),
        &default_pc_agent_binary_path(),
        resource_dir,
    );
    for g in pc.games {
        if let Some(p) = g.path {
            if !p.trim().is_empty() {
                entries.push(ConfiguredFolderEntry {
                    client: "Windows / PC (Ludusavi)".to_string(),
                    label: g.name,
                    path: PathBuf::from(p),
                });
            }
        }
    }
    let sw = inspect_switch_agent_with_resources(
        &default_switch_agent_config_path(),
        &default_switch_agent_state_dir(),
        &default_switch_agent_binary_path(),
        resource_dir,
    );
    for g in sw.games {
        if !g.local_dir.trim().is_empty() {
            entries.push(ConfiguredFolderEntry {
                client: "Nativos / Recompilados".to_string(),
                label: g.name,
                path: PathBuf::from(g.local_dir),
            });
        }
    }
    for root in sw.emulator_save_roots {
        if root.enabled && !root.root_dir.trim().is_empty() {
            entries.push(ConfiguredFolderEntry {
                client: "Raiz de saves (Nativos / Recompilados)".to_string(),
                label: root.name,
                path: PathBuf::from(root.root_dir),
            });
        }
    }
    if let Some(ra_dir) = detect_retroarch_saves_dir(None) {
        entries.push(ConfiguredFolderEntry {
            client: "RetroArch".to_string(),
            label: "Saves".to_string(),
            path: ra_dir,
        });
    }
    find_overlaps(&entries)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_exact_and_nested_overlaps_but_ignores_disjoint() {
        let entries = vec![
            ConfiguredFolderEntry {
                client: "Windows / PC (Ludusavi)".to_string(),
                label: "GameA".to_string(),
                path: PathBuf::from("/tmp/memcard-overlap-test/shared"),
            },
            ConfiguredFolderEntry {
                client: "RetroArch".to_string(),
                label: "Saves".to_string(),
                path: PathBuf::from("/tmp/memcard-overlap-test/shared/sub"),
            },
            ConfiguredFolderEntry {
                client: "Nativos / Recompilados".to_string(),
                label: "GameB".to_string(),
                path: PathBuf::from("/tmp/memcard-overlap-test/other"),
            },
        ];
        let warnings = find_overlaps(&entries);
        assert_eq!(warnings.len(), 1);
        assert_eq!(warnings[0].client_a, "Windows / PC (Ludusavi)");
        assert_eq!(warnings[0].client_b, "RetroArch");
    }
}
