use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use chrono::{DateTime, Utc};
use serde_json::Value;

use crate::domain::models::{
    GameSyncComparisonDto, GameSyncProbeInputDto, LocalSaveSnapshotDto, RetroArchSaveFileDto,
    SaveSyncOriginState, ServerSaveSnapshotDto,
};
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_config_path, default_pc_agent_state_dir, expand_tilde,
};
use crate::infrastructure::local::retroarch::scan_retroarch_saves_readonly;
use crate::infrastructure::local::switch_agent::{
    default_switch_agent_config_path, default_switch_agent_state_dir,
};

const MAX_LOCAL_DIR_ENTRIES: usize = 500;
const MAX_JSON_BYTES: u64 = 8 * 1024 * 1024;
const MTIME_TOLERANCE_SECS: i64 = 5;

#[derive(Debug, Clone)]
pub struct LocalGameRecord {
    pub name: String,
    pub jksv_folder: Option<String>,
    pub path: Option<String>,
    pub paths: Vec<String>,
    pub manual_paths: Vec<String>,
    pub resolved_dirs: Vec<String>,
    pub resolved_stage_files: Vec<(String, String)>,
    pub last_synced_at: Option<String>,
    pub last_synced_hash: Option<String>,
    pub last_remote_zip: Option<String>,
}

#[derive(Debug, Clone, Default)]
pub struct SaveComparisonContext {
    pub pc_games: Vec<LocalGameRecord>,
    pub switch_games: Vec<LocalGameRecord>,
    pub retroarch_files: Vec<(PathBuf, RetroArchSaveFileDto)>,
    pub retroarch_saves_dir: Option<PathBuf>,
}

fn slugify(raw: &str) -> String {
    let mut out = String::new();
    let mut prev_dash = false;
    for ch in raw.trim().to_lowercase().chars() {
        if ch.is_ascii_alphanumeric() {
            out.push(ch);
            prev_dash = false;
        } else if !prev_dash && !out.is_empty() {
            out.push('-');
            prev_dash = true;
        }
    }
    while out.ends_with('-') {
        out.pop();
    }
    if out.is_empty() {
        "game".to_string()
    } else {
        out
    }
}

fn read_json_bounded(path: &Path) -> Option<Value> {
    let meta = fs::metadata(path).ok()?;
    if meta.len() > MAX_JSON_BYTES {
        return None;
    }
    let raw = fs::read_to_string(path).ok()?;
    serde_json::from_str(&raw).ok()
}

fn extract_state_map(state_val: &Option<Value>) -> BTreeMap<String, Value> {
    let mut out = BTreeMap::new();
    if let Some(games) = state_val
        .as_ref()
        .and_then(|v| v.get("games"))
        .and_then(Value::as_object)
    {
        for (k, v) in games {
            out.insert(k.to_lowercase(), v.clone());
        }
    }
    out
}

fn lookup_state_entry<'a>(
    state_map: &'a BTreeMap<String, Value>,
    keys: &[&str],
) -> Option<&'a serde_json::Map<String, Value>> {
    for raw in keys {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            continue;
        }
        let lower = trimmed.to_lowercase();
        let slug = slugify(trimmed);
        if let Some(v) = state_map.get(&lower).or_else(|| state_map.get(&slug)) {
            if let Some(obj) = v.as_object() {
                return Some(obj);
            }
        }
    }
    None
}

fn str_field(obj: &serde_json::Map<String, Value>, key: &str) -> Option<String> {
    obj.get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
}

fn str_array_field(obj: &serde_json::Map<String, Value>, key: &str) -> Vec<String> {
    obj.get(key)
        .and_then(Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default()
}

fn collect_pc_paths(obj: &serde_json::Map<String, Value>) -> Vec<String> {
    let mut paths: Vec<String> = Vec::new();
    for p in str_array_field(obj, "save_dirs")
        .into_iter()
        .chain(str_array_field(obj, "custom_save_paths"))
    {
        if !paths.iter().any(|existing| existing == &p) {
            paths.push(p);
        }
    }
    if paths.is_empty() {
        if let Some(p) = str_field(obj, "save_path")
            .or_else(|| str_field(obj, "path"))
            .or_else(|| str_field(obj, "config_path"))
        {
            paths.push(p);
        }
    }
    paths
}

fn extract_stage_files(obj: &serde_json::Map<String, Value>) -> Vec<(String, String)> {
    obj.get("ludusavi_stage_files")
        .and_then(Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(|item| {
                    let o = item.as_object()?;
                    let rel = o.get("rel")?.as_str()?.trim().to_string();
                    let path = o.get("path")?.as_str()?.trim().to_string();
                    if rel.is_empty() || path.is_empty() {
                        return None;
                    }
                    Some((rel, path))
                })
                .take(64)
                .collect()
        })
        .unwrap_or_default()
}

fn is_ignored_local_noise(path: &Path) -> bool {
    let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
        return false;
    };
    let low = name.to_ascii_lowercase();
    low.starts_with(".memcard-")
        || low == "mapping.yaml"
        || low == "custom_mapping.json"
        || low.ends_with(".tmp")
        || low.ends_with(".bak")
        || low.ends_with(".log")
}

fn hash_resolved_stage_files(files: &[(String, String)]) -> Option<String> {
    use sha2::{Digest, Sha256};
    use std::io::Read;

    if files.is_empty() {
        return None;
    }
    let mut sorted: Vec<(&str, &str)> = files
        .iter()
        .map(|(rel, p)| (rel.as_str(), p.as_str()))
        .collect();
    sorted.sort_by(|a, b| a.0.cmp(b.0));

    let mut hasher = Sha256::new();
    let mut hashed_any = false;
    let mut buf = [0u8; 64 * 1024];
    for (rel, raw_path) in sorted {
        let p = expand_tilde(raw_path);
        if is_ignored_local_noise(&p) || !p.is_file() {
            continue;
        }
        let mut f = fs::File::open(&p).ok()?;
        hasher.update(rel.as_bytes());
        hasher.update([0u8]);
        loop {
            let n = f.read(&mut buf).ok()?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
        }
        hasher.update([0u8]);
        hashed_any = true;
    }
    if !hashed_any {
        return None;
    }
    Some(hex::encode(hasher.finalize()))
}

pub fn load_pc_records(config_path: &Path, state_path: &Path) -> Vec<LocalGameRecord> {
    let cfg = read_json_bounded(config_path);
    let state = read_json_bounded(state_path);
    let state_map = extract_state_map(&state);

    let mut out = Vec::new();
    let mut seen_slugs = std::collections::HashSet::new();
    let mut seen_canon = std::collections::HashSet::new();

    if let Some(games) = cfg
        .as_ref()
        .and_then(|v| v.get("games"))
        .and_then(Value::as_array)
    {
        for entry in games {
            let Some(obj) = entry.as_object() else {
                continue;
            };
            let Some(name) = str_field(obj, "name") else {
                continue;
            };
            let manual_paths = collect_pc_paths(obj);
            let gs = lookup_state_entry(&state_map, &[&name]);
            let resolved_dirs = gs
                .map(|g| str_array_field(g, "ludusavi_resolved_dirs"))
                .unwrap_or_default();
            let resolved_stage_files = gs.map(extract_stage_files).unwrap_or_default();
            let paths = if !manual_paths.is_empty() {
                manual_paths.clone()
            } else {
                resolved_dirs.clone()
            };
            let path = paths.first().cloned();
            let last_synced_at = gs
                .and_then(|g| str_field(g, "last_synced_at"))
                .or_else(|| gs.and_then(|g| str_field(g, "last_sync_at")));
            let last_synced_hash = gs.and_then(|g| str_field(g, "last_synced_hash"));
            let last_remote_zip = gs.and_then(|g| str_field(g, "last_remote_zip"));
            seen_slugs.insert(slugify(&name));
            let canon = crate::domain::game_name::canonical_game_key(&name);
            if !canon.is_empty() && !seen_canon.insert(canon) {
                continue;
            }
            out.push(LocalGameRecord {
                name,
                jksv_folder: None,
                path,
                paths,
                manual_paths,
                resolved_dirs,
                resolved_stage_files,
                last_synced_at,
                last_synced_hash,
                last_remote_zip,
            });
        }
    }

    // Also include games present only in state.json (e.g. discovered via Ludusavi).
    for (slug, val) in &state_map {
        if seen_slugs.contains(slug) {
            continue;
        }
        let Some(gs) = val.as_object() else {
            continue;
        };
        let display_name = str_field(gs, "name").unwrap_or_else(|| slug.clone());
        let canon = crate::domain::game_name::canonical_game_key(&display_name);
        if !canon.is_empty() && !seen_canon.insert(canon) {
            continue;
        }
        let last_synced_at =
            str_field(gs, "last_synced_at").or_else(|| str_field(gs, "last_sync_at"));
        let last_synced_hash = str_field(gs, "last_synced_hash");
        let last_remote_zip = str_field(gs, "last_remote_zip");
        let mut resolved_dirs = str_array_field(gs, "ludusavi_resolved_dirs");
        let resolved_stage_files = extract_stage_files(gs);
        let paths = collect_pc_paths(gs);
        let fallback_path = str_field(gs, "local_dir");
        if resolved_dirs.is_empty() {
            if let Some(p) = fallback_path.clone() {
                resolved_dirs.push(p);
            }
        }
        let mut final_paths = paths;
        if final_paths.is_empty() {
            final_paths = resolved_dirs.clone();
        }
        if final_paths.is_empty() && resolved_stage_files.is_empty() {
            continue;
        }
        let path = final_paths.first().cloned();
        out.push(LocalGameRecord {
            name: display_name,
            jksv_folder: None,
            path,
            paths: final_paths,
            manual_paths: Vec::new(),
            resolved_dirs,
            resolved_stage_files,
            last_synced_at,
            last_synced_hash,
            last_remote_zip,
        });
    }

    out
}

pub fn load_switch_records(config_path: &Path, state_path: &Path) -> Vec<LocalGameRecord> {
    let cfg = read_json_bounded(config_path);
    let state = read_json_bounded(state_path);
    let state_map = extract_state_map(&state);

    let mut out = Vec::new();
    let mut seen_slugs = std::collections::HashSet::new();

    if let Some(games) = cfg
        .as_ref()
        .and_then(|v| v.get("games"))
        .and_then(Value::as_array)
    {
        for entry in games {
            let Some(obj) = entry.as_object() else {
                continue;
            };
            let jksv_folder = str_field(obj, "jksv_folder");
            let name = str_field(obj, "name").or_else(|| jksv_folder.clone());
            let Some(name) = name else {
                continue;
            };
            let path = str_field(obj, "local_dir").or_else(|| str_field(obj, "path"));
            let lookup_keys: Vec<&str> = match jksv_folder.as_deref() {
                Some(folder) => vec![folder, &name],
                None => vec![&name],
            };
            let gs = lookup_state_entry(&state_map, &lookup_keys);
            let last_synced_at = gs
                .and_then(|g| str_field(g, "last_sync_at"))
                .or_else(|| gs.and_then(|g| str_field(g, "last_synced_at")));
            let last_synced_hash = gs.and_then(|g| str_field(g, "last_synced_hash"));
            let last_remote_zip = gs.and_then(|g| str_field(g, "last_remote_zip"));
            seen_slugs.insert(slugify(&name));
            if let Some(ref f) = jksv_folder {
                seen_slugs.insert(slugify(f));
            }
            out.push(LocalGameRecord {
                name,
                jksv_folder,
                paths: path.clone().into_iter().collect(),
                manual_paths: path.clone().into_iter().collect(),
                resolved_dirs: Vec::new(),
                resolved_stage_files: Vec::new(),
                path,
                last_synced_at,
                last_synced_hash,
                last_remote_zip,
            });
        }
    }

    for (slug, val) in &state_map {
        if seen_slugs.contains(slug) {
            continue;
        }
        let Some(gs) = val.as_object() else {
            continue;
        };
        let jksv_folder = str_field(gs, "jksv_folder");
        let name = str_field(gs, "name")
            .or_else(|| jksv_folder.clone())
            .unwrap_or_else(|| slug.clone());
        let last_synced_at =
            str_field(gs, "last_sync_at").or_else(|| str_field(gs, "last_synced_at"));
        let last_synced_hash = str_field(gs, "last_synced_hash");
        let last_remote_zip = str_field(gs, "last_remote_zip");
        let sw_path = str_field(gs, "local_dir");
        out.push(LocalGameRecord {
            name,
            jksv_folder,
            paths: sw_path.clone().into_iter().collect(),
            manual_paths: Vec::new(),
            resolved_dirs: sw_path.clone().into_iter().collect(),
            resolved_stage_files: Vec::new(),
            path: sw_path,
            last_synced_at,
            last_synced_hash,
            last_remote_zip,
        });
    }

    out
}

pub fn build_context_for_games(games: &[GameSyncProbeInputDto]) -> SaveComparisonContext {
    let pc_games = load_pc_records(
        &default_pc_agent_config_path(),
        &default_pc_agent_state_dir().join("state.json"),
    );
    let switch_games = load_switch_records(
        &default_switch_agent_config_path(),
        &default_switch_agent_state_dir().join("state.json"),
    );

    let needs_retroarch = games.iter().any(|g| {
        let p = g.platform.trim().to_ascii_lowercase();
        p.contains("retroarch")
            || p.contains("snes")
            || p.contains("nes")
            || p.contains("gba")
            || p.contains("gb")
            || p.contains("psx")
            || p.contains("ps1")
            || p.contains("n64")
            || p.contains("nds")
            || p.contains("megadrive")
            || p.contains("genesis")
            || (!p.contains("pc")
                && !p.contains("windows")
                && !p.contains("switch")
                && !p.contains("recomp")
                && !p.contains("nativ"))
    });

    let mut retroarch_files = Vec::new();
    let mut retroarch_saves_dir = None;
    if needs_retroarch {
        if let Ok(scan) = scan_retroarch_saves_readonly(None, 2000) {
            if scan.found {
                let root = scan.saves_dir.as_deref().map(PathBuf::from);
                for f in scan.files {
                    let full = root
                        .as_deref()
                        .map(|r| r.join(&f.relative_path))
                        .unwrap_or_else(|| PathBuf::from(&f.relative_path));
                    retroarch_files.push((full, f));
                }
                if let Some(states_dir) = root
                    .as_deref()
                    .and_then(|r| r.parent())
                    .map(|p| p.join("states"))
                    .filter(|d| d.is_dir())
                {
                    if let Ok(states_scan) =
                        scan_retroarch_saves_readonly(states_dir.to_str(), 2000)
                    {
                        if states_scan.found {
                            let states_root = states_scan
                                .saves_dir
                                .as_deref()
                                .map(PathBuf::from)
                                .unwrap_or_else(|| states_dir.clone());
                            for f in states_scan.files {
                                let full = states_root.join(&f.relative_path);
                                retroarch_files.push((
                                    full,
                                    RetroArchSaveFileDto {
                                        relative_path: format!("states/{}", f.relative_path),
                                        bytes: f.bytes,
                                        sha256: f.sha256,
                                    },
                                ));
                            }
                        }
                    }
                }
                retroarch_saves_dir = root;
            }
        }
    }

    SaveComparisonContext {
        pc_games,
        switch_games,
        retroarch_files,
        retroarch_saves_dir,
    }
}

fn system_time_to_rfc3339(ts: SystemTime) -> Option<String> {
    let dur = ts.duration_since(UNIX_EPOCH).ok()?;
    let dt = DateTime::<Utc>::from_timestamp(dur.as_secs() as i64, dur.subsec_nanos())?;
    Some(dt.to_rfc3339())
}

fn parse_rfc3339_secs(raw: Option<&str>) -> Option<i64> {
    let s = raw?.trim();
    if s.is_empty() {
        return None;
    }
    DateTime::parse_from_rfc3339(s)
        .ok()
        .map(|dt| dt.timestamp())
}

fn file_mtime_rfc3339(path: &Path) -> Option<String> {
    let meta = fs::metadata(path).ok()?;
    let modified = meta.modified().ok()?;
    system_time_to_rfc3339(modified)
}

#[derive(Debug, Default)]
pub struct LocalDirStats {
    pub exists: bool,
    pub file_count: usize,
    pub total_bytes: u64,
    pub modified_at: Option<String>,
}

pub fn inspect_local_path_stats(raw_path: Option<&str>) -> LocalDirStats {
    let Some(raw) = raw_path.map(str::trim).filter(|s| !s.is_empty()) else {
        return LocalDirStats::default();
    };
    let path = expand_tilde(raw);
    let Ok(meta) = fs::metadata(&path) else {
        return LocalDirStats::default();
    };
    if meta.is_file() {
        return LocalDirStats {
            exists: true,
            file_count: 1,
            total_bytes: meta.len(),
            modified_at: meta.modified().ok().and_then(system_time_to_rfc3339),
        };
    }
    if !meta.is_dir() {
        return LocalDirStats::default();
    }

    let mut stack = vec![path];
    let mut file_count = 0usize;
    let mut total_bytes = 0u64;
    let mut max_mtime: Option<SystemTime> = None;
    let mut visited = 0usize;

    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            if visited >= MAX_LOCAL_DIR_ENTRIES {
                break;
            }
            visited += 1;
            let p = entry.path();
            let Ok(m) = fs::symlink_metadata(&p) else {
                continue;
            };
            if m.file_type().is_symlink() {
                continue;
            }
            if m.is_dir() {
                stack.push(p);
            } else if m.is_file() {
                if is_ignored_local_noise(&p) {
                    continue;
                }
                file_count += 1;
                total_bytes = total_bytes.saturating_add(m.len());
                if let Ok(mt) = m.modified() {
                    if max_mtime.map(|cur| mt > cur).unwrap_or(true) {
                        max_mtime = Some(mt);
                    }
                }
            }
        }
    }

    LocalDirStats {
        exists: true,
        file_count,
        total_bytes,
        modified_at: max_mtime.and_then(system_time_to_rfc3339),
    }
}

pub fn inspect_local_paths_stats(paths: &[String]) -> LocalDirStats {
    if paths.is_empty() {
        return LocalDirStats::default();
    }
    let mut seen_canon = std::collections::HashSet::<PathBuf>::new();
    let mut exists = false;
    let mut file_count = 0usize;
    let mut total_bytes = 0u64;
    let mut max_mtime_secs: Option<i64> = None;
    let mut max_mtime_iso: Option<String> = None;

    for raw in paths {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            continue;
        }
        let expanded = expand_tilde(trimmed);
        let canon = fs::canonicalize(&expanded).unwrap_or(expanded);
        if !seen_canon.insert(canon) {
            continue;
        }
        let st = inspect_local_path_stats(Some(trimmed));
        if st.exists {
            exists = true;
            file_count = file_count.saturating_add(st.file_count);
            total_bytes = total_bytes.saturating_add(st.total_bytes);
            if let Some(ref iso) = st.modified_at {
                if let Some(secs) = parse_rfc3339_secs(Some(iso)) {
                    if max_mtime_secs.map(|cur| secs > cur).unwrap_or(true) {
                        max_mtime_secs = Some(secs);
                        max_mtime_iso = Some(iso.clone());
                    }
                } else if max_mtime_iso.is_none() {
                    max_mtime_iso = Some(iso.clone());
                }
            }
        }
    }

    LocalDirStats {
        exists,
        file_count,
        total_bytes,
        modified_at: max_mtime_iso,
    }
}

fn names_match(a: &str, b: &str) -> bool {
    let ta = a.trim();
    let tb = b.trim();
    if ta.is_empty() || tb.is_empty() {
        return false;
    }
    if ta.eq_ignore_ascii_case(tb) || slugify(ta) == slugify(tb) {
        return true;
    }
    let ca = crate::domain::game_name::canonical_game_key(ta);
    let cb = crate::domain::game_name::canonical_game_key(tb);
    !ca.is_empty() && ca == cb
}

fn classify_by_state_and_mtime(
    local_exists: bool,
    local_mtime: Option<&str>,
    last_synced_at: Option<&str>,
    last_remote_zip: Option<&str>,
    server_exists: bool,
    server_mtime: Option<&str>,
    server_filename: Option<&str>,
) -> (SaveSyncOriginState, &'static str, String) {
    if !server_exists && local_exists {
        return (
            SaveSyncOriginState::LocalOnly,
            "push",
            "Save encontrado apenas neste PC — envie para proteger no servidor.".to_string(),
        );
    }
    if server_exists && !local_exists {
        if last_synced_at.is_some() || last_remote_zip.is_some() {
            return (
                SaveSyncOriginState::ServerOnly,
                "pull",
                "Pasta local não encontrada neste PC. Puxe a versão do servidor.".to_string(),
            );
        }
        return (
            SaveSyncOriginState::ServerOnly,
            "pull",
            "Save disponível apenas no servidor. Baixe para jogar neste PC.".to_string(),
        );
    }
    if !server_exists && !local_exists {
        return (
            SaveSyncOriginState::Untracked,
            "none",
            "Sem save local nem no servidor ainda.".to_string(),
        );
    }

    let local_ts = parse_rfc3339_secs(local_mtime);
    let server_ts = parse_rfc3339_secs(server_mtime);
    let sync_ts = parse_rfc3339_secs(last_synced_at);

    // Se temos last_remote_zip + last_sync_at (típico Switch/JKSV), checar ambos os lados.
    if let (Some(rem_zip), Some(srv_file)) = (
        last_remote_zip.map(str::trim).filter(|s| !s.is_empty()),
        server_filename.map(str::trim).filter(|s| !s.is_empty()),
    ) {
        let remote_changed = rem_zip != srv_file;
        let local_changed = match (local_ts, sync_ts) {
            (Some(l), Some(s)) => l > s + MTIME_TOLERANCE_SECS,
            _ => false,
        };
        return match (local_changed, remote_changed) {
            (false, false) => (
                SaveSyncOriginState::Synced,
                "none",
                "Save local coincide com o último zip sincronizado no servidor.".to_string(),
            ),
            (true, false) => (
                SaveSyncOriginState::LocalAhead,
                "push",
                "Save local foi modificado após a última sincronização.".to_string(),
            ),
            (false, true) => (
                SaveSyncOriginState::ServerAhead,
                "pull",
                "O servidor recebeu um arquivo mais recente que o último sincronizado neste PC."
                    .to_string(),
            ),
            (true, true) => (
                SaveSyncOriginState::Diverged,
                "resolve_conflict",
                "Este PC e o servidor foram alterados desde a última sincronização.".to_string(),
            ),
        };
    }

    // Fallback: comparar mtime local e do servidor com base em last_synced_at (PC/Ludusavi).
    if let Some(s_ts) = sync_ts {
        let server_changed = server_ts
            .map(|r| r > s_ts + MTIME_TOLERANCE_SECS)
            .unwrap_or(false);
        let Some(l_ts) = local_ts else {
            if server_changed {
                return (
                    SaveSyncOriginState::ServerAhead,
                    "pull",
                    "Versão mais recente disponível no servidor.".to_string(),
                );
            }
            return (
                SaveSyncOriginState::Unverified,
                "view_details",
                "Não foi possível verificar a data dos arquivos locais neste PC.".to_string(),
            );
        };
        let local_changed = l_ts > s_ts + MTIME_TOLERANCE_SECS;
        return match (local_changed, server_changed) {
            (false, false) => (
                SaveSyncOriginState::Synced,
                "none",
                "Nenhuma alteração local ou no servidor desde a última sincronização.".to_string(),
            ),
            (true, false) => (
                SaveSyncOriginState::LocalAhead,
                "push",
                "Save local mais recente que a última versão sincronizada.".to_string(),
            ),
            (false, true) => (
                SaveSyncOriginState::ServerAhead,
                "pull",
                "Versão mais recente disponível no servidor.".to_string(),
            ),
            (true, true) => (
                SaveSyncOriginState::Diverged,
                "resolve_conflict",
                "Ambos os lados mudaram desde a última sincronização.".to_string(),
            ),
        };
    }

    // Sem histórico de sincronização: comparar timestamps brutos se ambos existirem.
    match (local_ts, server_ts) {
        (Some(l), Some(r)) if l > r + MTIME_TOLERANCE_SECS => (
            SaveSyncOriginState::LocalAhead,
            "push",
            "Arquivo local mais recente que a última versão no servidor.".to_string(),
        ),
        (Some(l), Some(r)) if r > l + MTIME_TOLERANCE_SECS => (
            SaveSyncOriginState::ServerAhead,
            "pull",
            "Versão no servidor mais recente que o arquivo local.".to_string(),
        ),
        (Some(_), Some(_)) => (
            SaveSyncOriginState::Synced,
            "none",
            "Timestamps local e do servidor estão próximos.".to_string(),
        ),
        _ => (
            SaveSyncOriginState::Unverified,
            "view_details",
            "Agente local rastreia este jogo, mas sem data local verificada para comparar.".to_string(),
        ),
    }
}

fn is_switch_or_recomp_platform(platform: &str) -> bool {
    let p = platform.trim().to_lowercase();
    p.is_empty()
        || p.contains("switch")
        || p.contains("recomp")
        || p.contains("nativ")
        || p.contains("jksv")
}

fn is_pc_platform(platform: &str) -> bool {
    let p = platform.trim().to_lowercase();
    p.is_empty()
        || p == "pc"
        || p.starts_with("pc ")
        || p.starts_with("pc(")
        || p.contains("windows")
        || p.contains("proton")
        || p.contains("steam")
        || p.contains("wine")
}

fn is_strict_pc_platform(platform: &str) -> bool {
    !platform.trim().is_empty() && is_pc_platform(platform)
}

fn is_retroarch_state_path(path_lower: &str) -> bool {
    path_lower.starts_with("states/")
        || path_lower.starts_with("state/")
        || path_lower.contains("/states/")
        || path_lower.contains("/state/")
        || path_lower.contains(".state")
}

fn path_ext_lower(path_str: &str) -> Option<String> {
    Path::new(path_str)
        .extension()
        .map(|e| e.to_string_lossy().to_lowercase())
}

fn pick_best_retroarch_match<'a>(
    matches: Vec<&'a (PathBuf, RetroArchSaveFileDto)>,
    server_sha: Option<&str>,
) -> Option<&'a (PathBuf, RetroArchSaveFileDto)> {
    if let Some(sha) = server_sha {
        if let Some(exact) = matches
            .iter()
            .copied()
            .find(|(_, f)| f.sha256.eq_ignore_ascii_case(sha))
        {
            return Some(exact);
        }
    }
    matches.into_iter().next()
}

fn find_retroarch_match<'a>(
    ctx: &'a SaveComparisonContext,
    game: &GameSyncProbeInputDto,
) -> Option<&'a (PathBuf, RetroArchSaveFileDto)> {
    let fname = game.latest_filename.as_deref().map(str::trim).unwrap_or("");
    let rel = game
        .latest_relative_path
        .as_deref()
        .map(str::trim)
        .unwrap_or("");
    let rel_lower = rel.to_lowercase();
    let fname_lower = fname.to_lowercase();
    let game_slug = slugify(&game.name);
    let server_sha = game
        .latest_sha256
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty());
    let has_server_hint = !rel_lower.is_empty() || !fname_lower.is_empty();
    let server_is_state =
        is_retroarch_state_path(&rel_lower) || is_retroarch_state_path(&fname_lower);
    let kind_matches = |f: &RetroArchSaveFileDto| -> bool {
        if !has_server_hint {
            return true;
        }
        is_retroarch_state_path(&f.relative_path.to_lowercase()) == server_is_state
    };

    // 1a. Exato por relative_path
    if !rel_lower.is_empty() {
        let matches: Vec<_> = ctx
            .retroarch_files
            .iter()
            .filter(|(_, f)| {
                if !kind_matches(f) {
                    return false;
                }
                let fl = f.relative_path.to_lowercase();
                fl == rel_lower || rel_lower.ends_with(&format!("/{fl}")) || rel_lower.ends_with(&fl)
            })
            .collect();
        if let Some(best) = pick_best_retroarch_match(matches, server_sha) {
            return Some(best);
        }
    }
    // 1b. Exato por nome de arquivo
    if !fname_lower.is_empty() {
        let matches: Vec<_> = ctx
            .retroarch_files
            .iter()
            .filter(|(_, f)| {
                if !kind_matches(f) {
                    return false;
                }
                Path::new(&f.relative_path)
                    .file_name()
                    .map(|n| n.to_string_lossy().to_lowercase() == fname_lower)
                    .unwrap_or(false)
            })
            .collect();
        if let Some(best) = pick_best_retroarch_match(matches, server_sha) {
            return Some(best);
        }
    }
    // 2. Fallback por stem slugificado igual ao nome do jogo (mesmo tipo e extensão)
    if !game_slug.is_empty() {
        let expected_ext = path_ext_lower(&fname_lower);
        let matches: Vec<_> = ctx
            .retroarch_files
            .iter()
            .filter(|(_, f)| {
                if !kind_matches(f) {
                    return false;
                }
                if let Some(ref ext) = expected_ext {
                    if path_ext_lower(&f.relative_path).as_deref() != Some(ext.as_str()) {
                        return false;
                    }
                }
                Path::new(&f.relative_path)
                    .file_stem()
                    .map(|s| slugify(&s.to_string_lossy()) == game_slug)
                    .unwrap_or(false)
            })
            .collect();
        if let Some(best) = pick_best_retroarch_match(matches, server_sha) {
            return Some(best);
        }
    }
    None
}

pub fn compare_game_with_context(
    game: &GameSyncProbeInputDto,
    ctx: &SaveComparisonContext,
) -> GameSyncComparisonDto {
    let server_exists = game.latest_version_id.is_some()
        || game.latest_filename.is_some()
        || game.latest_sha256.is_some();

    let server_snap = if server_exists {
        Some(ServerSaveSnapshotDto {
            latest_version_id: game.latest_version_id,
            filename: game.latest_filename.clone(),
            modified_at: game.latest_modified_at.clone(),
            size: game.latest_size,
            sha256: game.latest_sha256.clone(),
            device: game.latest_device.clone(),
            open_conflicts: game.open_conflicts,
        })
    } else {
        None
    };

    // 1. Conflito aberto no servidor sempre vence
    if game.open_conflicts > 0 {
        let local_snap = build_local_snapshot_if_any(game, ctx);
        return GameSyncComparisonDto {
            game_id: game.game_id,
            state: SaveSyncOriginState::Diverged,
            recommended_action: "resolve_conflict".to_string(),
            reason: format!(
                "{} conflito(s) em aberto — compare as versões antes de enviar ou baixar.",
                game.open_conflicts
            ),
            local: local_snap,
            server: server_snap,
            confidence: "state_and_mtime".to_string(),
        };
    }

    // 2. RetroArch (SHA-256 exato)
    if !is_strict_pc_platform(&game.platform) {
        if let Some((full_path, ra_file)) = find_retroarch_match(ctx, game) {
            let local_mtime = file_mtime_rfc3339(full_path);
            let local_snap = LocalSaveSnapshotDto {
                exists: true,
                source: "retroarch".to_string(),
                path: Some(full_path.to_string_lossy().into_owned()),
                file_count: 1,
                total_bytes: ra_file.bytes,
                modified_at: local_mtime.clone(),
                last_synced_at: None,
                last_synced_hash: None,
                last_remote_zip: None,
                sha256: Some(ra_file.sha256.clone()),
            };

            if let Some(server_sha) = game
                .latest_sha256
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                if ra_file.sha256.eq_ignore_ascii_case(server_sha) {
                    return GameSyncComparisonDto {
                        game_id: game.game_id,
                        state: SaveSyncOriginState::Synced,
                        recommended_action: "none".to_string(),
                        reason: "Hash SHA-256 idêntico entre este PC e o servidor.".to_string(),
                        local: Some(local_snap),
                        server: server_snap,
                        confidence: "exact_hash".to_string(),
                    };
                }
                let local_ts = parse_rfc3339_secs(local_mtime.as_deref());
                let server_ts = parse_rfc3339_secs(game.latest_modified_at.as_deref());
                let (state, action, reason) = match (local_ts, server_ts) {
                    (Some(l), Some(r)) if l > r + MTIME_TOLERANCE_SECS => (
                        SaveSyncOriginState::LocalAhead,
                        "push",
                        "Hash diferente — arquivo local é mais recente que o do servidor.",
                    ),
                    (Some(l), Some(r)) if r > l + MTIME_TOLERANCE_SECS => (
                        SaveSyncOriginState::ServerAhead,
                        "pull",
                        "Hash diferente — versão no servidor é mais recente.",
                    ),
                    _ => (
                        SaveSyncOriginState::Diverged,
                        "resolve_conflict",
                        "Hashes SHA-256 divergem entre este PC e o servidor.",
                    ),
                };
                return GameSyncComparisonDto {
                    game_id: game.game_id,
                    state,
                    recommended_action: action.to_string(),
                    reason: reason.to_string(),
                    local: Some(local_snap),
                    server: server_snap,
                    confidence: "exact_hash".to_string(),
                };
            }

            return GameSyncComparisonDto {
                game_id: game.game_id,
                state: SaveSyncOriginState::LocalOnly,
                recommended_action: "push".to_string(),
                reason: "Save RetroArch encontrado apenas neste PC.".to_string(),
                local: Some(local_snap),
                server: server_snap,
                confidence: "exact_hash".to_string(),
            };
        }
    }

    // 3. Switch / Nativos / Recompilados
    if is_switch_or_recomp_platform(&game.platform) {
        if let Some(rec) = ctx.switch_games.iter().find(|r| {
            names_match(&r.name, &game.name)
                || r.jksv_folder
                    .as_deref()
                    .map(|f| names_match(f, &game.name))
                    .unwrap_or(false)
        }) {
            let stats = inspect_local_path_stats(rec.path.as_deref());
            let local_snap = LocalSaveSnapshotDto {
                exists: stats.exists,
                source: "switch_agent".to_string(),
                path: rec.path.clone(),
                file_count: stats.file_count,
                total_bytes: stats.total_bytes,
                modified_at: stats.modified_at.clone(),
                last_synced_at: rec.last_synced_at.clone(),
                last_synced_hash: rec.last_synced_hash.clone(),
                last_remote_zip: rec.last_remote_zip.clone(),
                sha256: None,
            };
            let (state, action, reason) = classify_by_state_and_mtime(
                stats.exists,
                stats.modified_at.as_deref(),
                rec.last_synced_at.as_deref(),
                rec.last_remote_zip.as_deref(),
                server_exists,
                game.latest_modified_at.as_deref(),
                game.latest_filename.as_deref(),
            );
            return GameSyncComparisonDto {
                game_id: game.game_id,
                state,
                recommended_action: action.to_string(),
                reason,
                local: Some(local_snap),
                server: server_snap,
                confidence: "state_and_mtime".to_string(),
            };
        }
    }

    // 4. PC / Windows (Proton)
    if is_pc_platform(&game.platform) {
        if let Some(rec) = ctx.pc_games.iter().find(|r| names_match(&r.name, &game.name)) {
        let using_manual = !rec.manual_paths.is_empty();
        let using_stage_files = !using_manual && !rec.resolved_stage_files.is_empty();
        let stage_file_paths: Vec<String> = rec
            .resolved_stage_files
            .iter()
            .map(|(_, p)| p.clone())
            .collect();
        let stats = if using_manual {
            inspect_local_paths_stats(&rec.manual_paths)
        } else if using_stage_files {
            inspect_local_paths_stats(&stage_file_paths)
        } else if !rec.paths.is_empty() {
            inspect_local_paths_stats(&rec.paths)
        } else {
            inspect_local_path_stats(rec.path.as_deref())
        };
        let display_path = if using_manual {
            rec.manual_paths.first().cloned()
        } else if using_stage_files {
            rec.resolved_dirs
                .first()
                .cloned()
                .or_else(|| rec.path.clone())
        } else {
            rec.path.clone()
        };
        let local_snap = LocalSaveSnapshotDto {
            exists: stats.exists,
            source: "pc_agent".to_string(),
            path: display_path,
            file_count: stats.file_count,
            total_bytes: stats.total_bytes,
            modified_at: stats.modified_at.clone(),
            last_synced_at: rec.last_synced_at.clone(),
            last_synced_hash: rec.last_synced_hash.clone(),
            last_remote_zip: rec.last_remote_zip.clone(),
            sha256: None,
        };
        // Pasta configurada manualmente ausente ou ilegível -> ação direta "Configurar pasta…"
        if using_manual && !stats.exists {
            return GameSyncComparisonDto {
                game_id: game.game_id,
                state: SaveSyncOriginState::Unverified,
                recommended_action: "configure_path".to_string(),
                reason: "Pasta local configurada não encontrada ou ilegível neste PC.".to_string(),
                local: Some(local_snap),
                server: server_snap,
                confidence: "missing_path".to_string(),
            };
        }
        // Pastas auto-resolvidas pelo Ludusavi que deixaram de existir -> "Ver detalhes"
        if using_stage_files && !stats.exists {
            return GameSyncComparisonDto {
                game_id: game.game_id,
                state: SaveSyncOriginState::Unverified,
                recommended_action: "view_details".to_string(),
                reason: "Pasta do último sync não encontrada neste PC.".to_string(),
                local: Some(local_snap),
                server: server_snap,
                confidence: "agent_only".to_string(),
            };
        }
        // Nunca afirmar "Sincronizado" quando não há pasta local mensurável.
        if !stats.exists && rec.paths.is_empty() && !using_stage_files && rec.last_synced_at.is_some()
        {
            return GameSyncComparisonDto {
                game_id: game.game_id,
                state: SaveSyncOriginState::Unverified,
                recommended_action: "view_details".to_string(),
                reason: "Pasta local gerenciada dinamicamente — causa não verificável automaticamente."
                    .to_string(),
                local: Some(local_snap),
                server: server_snap,
                confidence: "agent_only".to_string(),
            };
        }
        let (mut state, mut action, mut reason) = classify_by_state_and_mtime(
            stats.exists,
            stats.modified_at.as_deref(),
            rec.last_synced_at.as_deref(),
            rec.last_remote_zip.as_deref(),
            server_exists,
            game.latest_modified_at.as_deref(),
            game.latest_filename.as_deref(),
        );
        // Salvaguarda Q14.1: se o mtime disparou LocalAhead/Diverged mas o SHA-256 exato dos arquivos
        // resolvidos pelo Ludusavi ainda bate com last_synced_hash, não houve alteração local real.
        let mut confidence = if state == SaveSyncOriginState::Unverified {
            "agent_only".to_string()
        } else {
            "state_and_mtime".to_string()
        };
        if using_stage_files
            && matches!(
                state,
                SaveSyncOriginState::LocalAhead | SaveSyncOriginState::Diverged
            )
        {
            if let Some(expected_hash) = rec
                .last_synced_hash
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                if let Some(current_hash) = hash_resolved_stage_files(&rec.resolved_stage_files) {
                    if current_hash.eq_ignore_ascii_case(expected_hash) {
                        confidence = "exact_hash".to_string();
                        if state == SaveSyncOriginState::LocalAhead {
                            state = SaveSyncOriginState::Synced;
                            action = "none";
                            reason = "Conteúdo local idêntico ao último hash sincronizado pelo Ludusavi.".to_string();
                        } else {
                            state = SaveSyncOriginState::ServerAhead;
                            action = "pull";
                            reason = "Save local inalterado (SHA-256 igual ao último sync); servidor tem versão mais recente.".to_string();
                        }
                    }
                }
            }
        }
        return GameSyncComparisonDto {
            game_id: game.game_id,
            state,
            recommended_action: action.to_string(),
            reason,
            local: Some(local_snap),
            server: server_snap,
            confidence,
        };
        }
    }

    // 5. Sem correspondência local
    if server_exists {
        return GameSyncComparisonDto {
            game_id: game.game_id,
            state: SaveSyncOriginState::ServerOnly,
            recommended_action: "pull".to_string(),
            reason: "Save disponível apenas no servidor — ainda não rastreado neste PC."
                .to_string(),
            local: None,
            server: server_snap,
            confidence: "server_only".to_string(),
        };
    }

    GameSyncComparisonDto {
        game_id: game.game_id,
        state: SaveSyncOriginState::Untracked,
        recommended_action: "none".to_string(),
        reason: "Jogo sem save local nem versão no servidor.".to_string(),
        local: None,
        server: None,
        confidence: "server_only".to_string(),
    }
}

fn build_local_snapshot_if_any(
    game: &GameSyncProbeInputDto,
    ctx: &SaveComparisonContext,
) -> Option<LocalSaveSnapshotDto> {
    if !is_strict_pc_platform(&game.platform) {
        if let Some((full_path, ra_file)) = find_retroarch_match(ctx, game) {
            return Some(LocalSaveSnapshotDto {
                exists: true,
                source: "retroarch".to_string(),
                path: Some(full_path.to_string_lossy().into_owned()),
                file_count: 1,
                total_bytes: ra_file.bytes,
                modified_at: file_mtime_rfc3339(full_path),
                last_synced_at: None,
                last_synced_hash: None,
                last_remote_zip: None,
                sha256: Some(ra_file.sha256.clone()),
            });
        }
    }
    if is_switch_or_recomp_platform(&game.platform) {
        if let Some(rec) = ctx.switch_games.iter().find(|r| {
            names_match(&r.name, &game.name)
                || r.jksv_folder
                    .as_deref()
                    .map(|f| names_match(f, &game.name))
                    .unwrap_or(false)
        }) {
            let stats = inspect_local_path_stats(rec.path.as_deref());
            return Some(LocalSaveSnapshotDto {
                exists: stats.exists,
                source: "switch_agent".to_string(),
                path: rec.path.clone(),
                file_count: stats.file_count,
                total_bytes: stats.total_bytes,
                modified_at: stats.modified_at,
                last_synced_at: rec.last_synced_at.clone(),
                last_synced_hash: rec.last_synced_hash.clone(),
                last_remote_zip: rec.last_remote_zip.clone(),
                sha256: None,
            });
        }
    }
    if is_pc_platform(&game.platform) {
        if let Some(rec) = ctx.pc_games.iter().find(|r| names_match(&r.name, &game.name)) {
            let stats = if !rec.paths.is_empty() {
                inspect_local_paths_stats(&rec.paths)
            } else {
                inspect_local_path_stats(rec.path.as_deref())
            };
            return Some(LocalSaveSnapshotDto {
                exists: stats.exists,
                source: "pc_agent".to_string(),
                path: rec.path.clone(),
                file_count: stats.file_count,
                total_bytes: stats.total_bytes,
                modified_at: stats.modified_at,
                last_synced_at: rec.last_synced_at.clone(),
                last_synced_hash: rec.last_synced_hash.clone(),
                last_remote_zip: rec.last_remote_zip.clone(),
                sha256: None,
            });
        }
    }
    None
}

pub fn compare_games_local_vs_server(games: &[GameSyncProbeInputDto]) -> Vec<GameSyncComparisonDto> {
    if games.is_empty() {
        return Vec::new();
    }
    let ctx = build_context_for_games(games);
    games
        .iter()
        .map(|g| compare_game_with_context(g, &ctx))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn base_probe(id: i64, name: &str, platform: &str) -> GameSyncProbeInputDto {
        GameSyncProbeInputDto {
            game_id: id,
            name: name.to_string(),
            platform: platform.to_string(),
            open_conflicts: 0,
            latest_version_id: Some(100 + id),
            latest_filename: Some("save-v1.zip".to_string()),
            latest_relative_path: Some(format!("{platform}/{name}/save-v1.zip")),
            latest_modified_at: Some("2026-12-25T12:00:00Z".to_string()),
            latest_size: Some(2048),
            latest_sha256: Some("aaaa1111".to_string()),
            latest_device: Some("PC".to_string()),
        }
    }

    #[test]
    fn retroarch_exact_hash_matches_and_diverges() {
        let tmp = tempfile::tempdir().unwrap();
        let srm = tmp.path().join("Chrono Trigger.srm");
        fs::write(&srm, b"save-bytes").unwrap();

        let ctx = SaveComparisonContext {
            retroarch_files: vec![(
                srm.clone(),
                RetroArchSaveFileDto {
                    relative_path: "Chrono Trigger.srm".to_string(),
                    bytes: 10,
                    sha256: "deadbeef".to_string(),
                },
            )],
            ..Default::default()
        };

        let mut synced_probe = base_probe(1, "Chrono Trigger", "RetroArch");
        synced_probe.latest_filename = Some("Chrono Trigger.srm".to_string());
        synced_probe.latest_sha256 = Some("deadbeef".to_string());
        let res_ok = compare_game_with_context(&synced_probe, &ctx);
        assert_eq!(res_ok.state, SaveSyncOriginState::Synced);
        assert_eq!(res_ok.confidence, "exact_hash");
        assert_eq!(res_ok.recommended_action, "none");

        let mut diff_probe = synced_probe.clone();
        diff_probe.latest_sha256 = Some("cafebabe".to_string());
        diff_probe.latest_modified_at = Some("2020-01-01T00:00:00Z".to_string());
        let res_ahead = compare_game_with_context(&diff_probe, &ctx);
        assert_eq!(res_ahead.state, SaveSyncOriginState::LocalAhead);
        assert_eq!(res_ahead.confidence, "exact_hash");
        assert_eq!(res_ahead.recommended_action, "push");

        let mut conflict_probe = diff_probe.clone();
        conflict_probe.open_conflicts = 2;
        let res_conf = compare_game_with_context(&conflict_probe, &ctx);
        assert_eq!(res_conf.state, SaveSyncOriginState::Diverged);
        assert_eq!(res_conf.recommended_action, "resolve_conflict");
    }

    #[test]
    fn switch_state_and_remote_zip_classify_all_directions() {
        let tmp = tempfile::tempdir().unwrap();
        let save_dir = tmp.path().join("zelda");
        fs::create_dir_all(&save_dir).unwrap();
        fs::write(save_dir.join("game.sav"), b"data").unwrap();

        // Synced: same remote zip, local mtime <= last_sync_at (future sync time)
        let synced_ctx = SaveComparisonContext {
            switch_games: vec![LocalGameRecord {
                name: "Zelda TotK".to_string(),
                jksv_folder: Some("Zelda TotK".to_string()),
                path: Some(save_dir.to_string_lossy().into_owned()),
                paths: vec![save_dir.to_string_lossy().into_owned()],
                manual_paths: Vec::new(),
                resolved_dirs: Vec::new(),
                resolved_stage_files: Vec::new(),
                last_synced_at: Some("2099-01-01T00:00:00Z".to_string()),
                last_synced_hash: Some("h1".to_string()),
                last_remote_zip: Some("Main - 2026.zip".to_string()),
            }],
            ..Default::default()
        };
        let mut probe = base_probe(2, "Zelda TotK", "Switch");
        probe.latest_filename = Some("Main - 2026.zip".to_string());
        assert_eq!(
            compare_game_with_context(&probe, &synced_ctx).state,
            SaveSyncOriginState::Synced
        );

        // Server ahead: remote zip changed, local unchanged
        probe.latest_filename = Some("Main - 2027.zip".to_string());
        let r_srv = compare_game_with_context(&probe, &synced_ctx);
        assert_eq!(r_srv.state, SaveSyncOriginState::ServerAhead);
        assert_eq!(r_srv.recommended_action, "pull");

        // Local ahead: same zip, local modified after last_sync_at
        let ahead_ctx = SaveComparisonContext {
            switch_games: vec![LocalGameRecord {
                name: "Zelda TotK".to_string(),
                jksv_folder: Some("Zelda TotK".to_string()),
                path: Some(save_dir.to_string_lossy().into_owned()),
                paths: vec![save_dir.to_string_lossy().into_owned()],
                manual_paths: Vec::new(),
                resolved_dirs: Vec::new(),
                resolved_stage_files: Vec::new(),
                last_synced_at: Some("2020-01-01T00:00:00Z".to_string()),
                last_synced_hash: Some("h1".to_string()),
                last_remote_zip: Some("Main - 2027.zip".to_string()),
            }],
            ..Default::default()
        };
        let r_loc = compare_game_with_context(&probe, &ahead_ctx);
        assert_eq!(r_loc.state, SaveSyncOriginState::LocalAhead);
        assert_eq!(r_loc.recommended_action, "push");

        // Diverged: both local and remote changed
        probe.latest_filename = Some("Main - 2028.zip".to_string());
        let r_div = compare_game_with_context(&probe, &ahead_ctx);
        assert_eq!(r_div.state, SaveSyncOriginState::Diverged);
        assert_eq!(r_div.recommended_action, "resolve_conflict");
    }

    #[test]
    fn handles_server_only_local_only_and_untracked() {
        let tmp = tempfile::tempdir().unwrap();
        let pc_dir = tmp.path().join("stardew");
        fs::create_dir_all(&pc_dir).unwrap();
        fs::write(pc_dir.join("farm"), b"123").unwrap();

        let ctx = SaveComparisonContext {
            pc_games: vec![LocalGameRecord {
                name: "Stardew Valley".to_string(),
                jksv_folder: None,
                path: Some(pc_dir.to_string_lossy().into_owned()),
                paths: vec![pc_dir.to_string_lossy().into_owned()],
                manual_paths: Vec::new(),
                resolved_dirs: Vec::new(),
                resolved_stage_files: Vec::new(),
                last_synced_at: None,
                last_synced_hash: None,
                last_remote_zip: None,
            }],
            ..Default::default()
        };

        // Server only
        let srv_only = base_probe(3, "Hades II", "PC");
        let r1 = compare_game_with_context(&srv_only, &ctx);
        assert_eq!(r1.state, SaveSyncOriginState::ServerOnly);
        assert_eq!(r1.confidence, "server_only");
        assert_eq!(r1.recommended_action, "pull");

        // Local only
        let mut loc_only = base_probe(4, "Stardew Valley", "PC");
        loc_only.latest_version_id = None;
        loc_only.latest_filename = None;
        loc_only.latest_sha256 = None;
        let r2 = compare_game_with_context(&loc_only, &ctx);
        assert_eq!(r2.state, SaveSyncOriginState::LocalOnly);
        assert_eq!(r2.recommended_action, "push");

        // Untracked
        let mut untracked = base_probe(5, "Unknown Game", "PC");
        untracked.latest_version_id = None;
        untracked.latest_filename = None;
        untracked.latest_sha256 = None;
        let r3 = compare_game_with_context(&untracked, &ctx);
        assert_eq!(r3.state, SaveSyncOriginState::Untracked);
        assert_eq!(r3.recommended_action, "none");
    }

    #[test]
    fn pc_records_aggregate_save_dirs_and_never_fake_synced_without_local_proof() {
        let tmp = tempfile::tempdir().unwrap();
        let d1 = tmp.path().join("dir1");
        let d2 = tmp.path().join("dir2");
        fs::create_dir_all(&d1).unwrap();
        fs::create_dir_all(&d2).unwrap();
        fs::write(d1.join("a.sav"), b"12345").unwrap();
        fs::write(d2.join("b.sav"), b"6789012").unwrap();

        let cfg = tmp.path().join("config.json");
        let state = tmp.path().join("state.json");
        fs::write(
            &cfg,
            serde_json::json!({
                "games": [
                    {
                        "name": "MultiDir Game",
                        "save_dirs": [d1.to_string_lossy()],
                        "custom_save_paths": [d2.to_string_lossy(), d1.to_string_lossy()]
                    },
                    {
                        "name": "Dynamic Game",
                        "save_dirs": [],
                        "custom_save_paths": []
                    }
                ]
            })
            .to_string(),
        )
        .unwrap();
        fs::write(
            &state,
            serde_json::json!({
                "games": {
                    "dynamic-game": {
                        "name": "Dynamic Game",
                        "last_synced_at": "2026-12-27T19:00:00Z"
                    }
                }
            })
            .to_string(),
        )
        .unwrap();

        let pc_games = load_pc_records(&cfg, &state);
        let multi = pc_games.iter().find(|g| g.name == "MultiDir Game").unwrap();
        let stats = inspect_local_paths_stats(&multi.paths);
        assert!(stats.exists);
        assert_eq!(stats.file_count, 2);
        assert_eq!(stats.total_bytes, 12);

        let ctx = SaveComparisonContext {
            pc_games,
            ..Default::default()
        };
        let dyn_probe = base_probe(9, "Dynamic Game", "PC");
        let res = compare_game_with_context(&dyn_probe, &ctx);
        assert_eq!(res.state, SaveSyncOriginState::Unverified);
        assert_eq!(res.confidence, "agent_only");
        assert!(res.local.as_ref().is_some_and(|l| !l.exists));
    }

    #[test]
    fn names_match_and_load_pc_records_dedup_by_canonical_key() {
        assert!(names_match("ULTRAKILL SteamRIP com", "Ultrakill"));
        assert!(!names_match("Portal", "Portal 2"));

        let tmp = tempfile::tempdir().unwrap();
        let cfg = tmp.path().join("config.json");
        let state = tmp.path().join("state.json");
        fs::write(
            &cfg,
            serde_json::json!({
                "games": [
                    { "name": "ULTRAKILL SteamRIP com", "save_dirs": [] },
                    { "name": "Ultrakill", "save_dirs": [] }
                ]
            })
            .to_string(),
        )
        .unwrap();
        fs::write(
            &state,
            serde_json::json!({
                "games": {
                    "ultrakill-steamrip-com": { "name": "ULTRAKILL SteamRIP com" }
                }
            })
            .to_string(),
        )
        .unwrap();

        let records = load_pc_records(&cfg, &state);
        assert_eq!(records.len(), 1);
    }

    #[test]
    fn unverified_action_distinguishes_missing_manual_path_vs_agent_only_and_guards_hash() {
        let tmp = tempfile::tempdir().unwrap();
        let missing_dir = tmp.path().join("does-not-exist");
        let resolved_dir = tmp.path().join("resolved");
        fs::create_dir_all(&resolved_dir).unwrap();
        let resolved_file = resolved_dir.join("save.dat");
        fs::write(&resolved_file, b"exact-save-content").unwrap();
        let rel = format!(
            "drive-0/{}",
            resolved_file.to_string_lossy().trim_start_matches('/')
        );
        let stage_files = vec![(rel.clone(), resolved_file.to_string_lossy().into_owned())];
        let expected_hash = hash_resolved_stage_files(&stage_files).unwrap();

        let cfg = tmp.path().join("config.json");
        let state = tmp.path().join("state.json");
        fs::write(
            &cfg,
            serde_json::json!({
                "games": [
                    { "name": "Missing Manual", "save_dirs": [missing_dir.to_string_lossy()] },
                    { "name": "Dynamic Unknown", "save_dirs": [] },
                    { "name": "Ludusavi Resolved", "save_dirs": [] }
                ]
            })
            .to_string(),
        )
        .unwrap();
        fs::write(
            &state,
            serde_json::json!({
                "games": {
                    "dynamic-unknown": {
                        "name": "Dynamic Unknown",
                        "last_synced_at": "2026-12-27T00:57:00Z"
                    },
                    "ludusavi-resolved": {
                        "name": "Ludusavi Resolved",
                        "last_synced_at": "2020-01-01T00:00:00Z",
                        "last_synced_hash": expected_hash,
                        "ludusavi_resolved_dirs": [resolved_dir.to_string_lossy()],
                        "ludusavi_stage_files": [
                            { "rel": rel, "path": resolved_file.to_string_lossy() }
                        ]
                    }
                }
            })
            .to_string(),
        )
        .unwrap();

        let ctx = SaveComparisonContext {
            pc_games: load_pc_records(&cfg, &state),
            ..Default::default()
        };

        // 1. Pasta manual ausente -> configure_path
        let res_missing = compare_game_with_context(&base_probe(1, "Missing Manual", "PC"), &ctx);
        assert_eq!(res_missing.state, SaveSyncOriginState::Unverified);
        assert_eq!(res_missing.recommended_action, "configure_path");
        assert_eq!(res_missing.confidence, "missing_path");

        // 2. Agente sem caminho conhecido -> view_details
        let res_dyn = compare_game_with_context(&base_probe(2, "Dynamic Unknown", "PC"), &ctx);
        assert_eq!(res_dyn.state, SaveSyncOriginState::Unverified);
        assert_eq!(res_dyn.recommended_action, "view_details");
        assert_eq!(res_dyn.confidence, "agent_only");

        // 3a. Salvaguarda Q14.1: mtime local mais novo e servidor igual, SHA-256 exato igual ao last_synced_hash -> Synced
        let mut same_server_probe = base_probe(3, "Ludusavi Resolved", "PC");
        same_server_probe.latest_modified_at = Some("2020-01-01T00:00:00Z".to_string());
        let res_hash_synced = compare_game_with_context(&same_server_probe, &ctx);
        assert_eq!(res_hash_synced.state, SaveSyncOriginState::Synced);
        assert_eq!(res_hash_synced.confidence, "exact_hash");

        // 3b. Salvaguarda Q14.1: mtime local mais novo e servidor também mais novo, porém SHA-256 local inalterado -> ServerAhead (sem falso conflito!)
        let mut newer_server_probe = base_probe(3, "Ludusavi Resolved", "PC");
        newer_server_probe.latest_modified_at = Some("2026-12-29T01:00:00Z".to_string());
        let res_hash_server = compare_game_with_context(&newer_server_probe, &ctx);
        assert_eq!(res_hash_server.state, SaveSyncOriginState::ServerAhead);
        assert_eq!(res_hash_server.confidence, "exact_hash");

        // 4. Se os arquivos resolvidos sumirem depois -> Unverified com view_details (sem falso configure_path)
        fs::remove_file(&resolved_file).unwrap();
        let res_vanished =
            compare_game_with_context(&base_probe(3, "Ludusavi Resolved", "PC"), &ctx);
        assert_eq!(res_vanished.state, SaveSyncOriginState::Unverified);
        assert_eq!(res_vanished.recommended_action, "view_details");
    }

    #[test]
    fn cross_platform_same_title_does_not_leak_pc_record_to_switch_game() {
        let ctx = SaveComparisonContext {
            pc_games: vec![LocalGameRecord {
                name: "Vampire Survivors".to_string(),
                jksv_folder: None,
                path: None,
                paths: Vec::new(),
                manual_paths: Vec::new(),
                resolved_dirs: Vec::new(),
                resolved_stage_files: Vec::new(),
                last_synced_at: Some("2026-12-29T00:57:00Z".to_string()),
                last_synced_hash: Some("hash-pc".to_string()),
                last_remote_zip: None,
            }],
            switch_games: vec![LocalGameRecord {
                name: "Zelda TotK".to_string(),
                jksv_folder: Some("Zelda TotK".to_string()),
                path: None,
                paths: Vec::new(),
                manual_paths: Vec::new(),
                resolved_dirs: Vec::new(),
                resolved_stage_files: Vec::new(),
                last_synced_at: Some("2026-12-28T15:20:00Z".to_string()),
                last_synced_hash: None,
                last_remote_zip: None,
            }],
            ..Default::default()
        };

        let vs_switch = compare_game_with_context(
            &base_probe(101, "Vampire Survivors", "Switch"),
            &ctx,
        );
        assert_eq!(vs_switch.state, SaveSyncOriginState::ServerOnly);
        assert!(vs_switch.local.is_none());

        let vs_nintendo_switch = compare_game_with_context(
            &base_probe(102, "Vampire Survivors", "Nintendo Switch"),
            &ctx,
        );
        assert_eq!(vs_nintendo_switch.state, SaveSyncOriginState::ServerOnly);
        assert!(vs_nintendo_switch.local.is_none());

        let vs_pc = compare_game_with_context(
            &base_probe(103, "Vampire Survivors", "PC"),
            &ctx,
        );
        assert_eq!(vs_pc.state, SaveSyncOriginState::Unverified);
        assert!(vs_pc.local.is_some());

        let zelda_pc = compare_game_with_context(
            &base_probe(104, "Zelda TotK", "PC"),
            &ctx,
        );
        assert_eq!(zelda_pc.state, SaveSyncOriginState::ServerOnly);
        assert!(zelda_pc.local.is_none());
    }

    #[test]
    fn retroarch_matches_state_file_and_never_compares_srm_against_state() {
        let tmp = tempfile::tempdir().unwrap();
        let srm = tmp.path().join("Mother 3.srm");
        let state_file = tmp.path().join("Mother 3 (BR).state.auto");
        fs::write(&srm, b"srm-data").unwrap();
        fs::write(&state_file, b"state-data").unwrap();

        let mut probe = base_probe(53, "Mother 3", "GBA");
        probe.latest_filename = Some("Mother 3 (BR).state.auto".to_string());
        probe.latest_relative_path =
            Some("retroarch/states/mGBA/Mother 3 (BR).state.auto".to_string());
        probe.latest_sha256 = Some("ff00640ef6fd".to_string());

        let ctx_with_state = SaveComparisonContext {
            retroarch_files: vec![
                (
                    srm.clone(),
                    RetroArchSaveFileDto {
                        relative_path: "gpSP/Mother 3.srm".to_string(),
                        bytes: 8,
                        sha256: "816f9bcabe95".to_string(),
                    },
                ),
                (
                    state_file,
                    RetroArchSaveFileDto {
                        relative_path: "states/mGBA/Mother 3 (BR).state.auto".to_string(),
                        bytes: 10,
                        sha256: "ff00640ef6fd".to_string(),
                    },
                ),
            ],
            ..Default::default()
        };
        let res_synced = compare_game_with_context(&probe, &ctx_with_state);
        assert_eq!(res_synced.state, SaveSyncOriginState::Synced);
        assert_eq!(res_synced.confidence, "exact_hash");

        let ctx_srm_only = SaveComparisonContext {
            retroarch_files: vec![(
                srm,
                RetroArchSaveFileDto {
                    relative_path: "gpSP/Mother 3.srm".to_string(),
                    bytes: 8,
                    sha256: "816f9bcabe95".to_string(),
                },
            )],
            ..Default::default()
        };
        let res_server_only = compare_game_with_context(&probe, &ctx_srm_only);
        assert_eq!(res_server_only.state, SaveSyncOriginState::ServerOnly);
        assert!(res_server_only.local.is_none());
    }

    #[test]
    fn load_pc_records_skips_orphan_state_only_entry_without_paths() {
        let tmp = tempfile::tempdir().unwrap();
        let resolved_dir = tmp.path().join("tracked-save");
        fs::create_dir_all(&resolved_dir).unwrap();
        let cfg = tmp.path().join("config.json");
        let state = tmp.path().join("state.json");
        fs::write(&cfg, serde_json::json!({ "games": [] }).to_string()).unwrap();
        fs::write(
            &state,
            serde_json::json!({
                "games": {
                    "vampire-survivors": {
                        "last_synced_at": "2026-12-29T03:57:52Z",
                        "last_synced_hash": "66cfe0d4e21a"
                    },
                    "tracked-only": {
                        "name": "Tracked Only",
                        "last_synced_at": "2026-12-29T03:57:52Z",
                        "ludusavi_resolved_dirs": [resolved_dir.to_string_lossy()]
                    }
                }
            })
            .to_string(),
        )
        .unwrap();

        let records = load_pc_records(&cfg, &state);
        assert_eq!(records.len(), 1);
        assert_eq!(records[0].name, "Tracked Only");

        let ctx = SaveComparisonContext {
            pc_games: records,
            ..Default::default()
        };
        let vs_res = compare_game_with_context(&base_probe(200, "Vampire Survivors", "PC"), &ctx);
        assert_eq!(vs_res.state, SaveSyncOriginState::ServerOnly);
        assert!(vs_res.local.is_none());
    }
}
