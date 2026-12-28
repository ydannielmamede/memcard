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
            let paths = collect_pc_paths(obj);
            let path = paths.first().cloned();
            let gs = lookup_state_entry(&state_map, &[&name]);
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
        let paths = collect_pc_paths(gs);
        let fallback_path = str_field(gs, "local_dir");
        let mut final_paths = paths;
        if final_paths.is_empty() {
            if let Some(p) = fallback_path {
                final_paths.push(p);
            }
        }
        let path = final_paths.first().cloned();
        out.push(LocalGameRecord {
            name: display_name,
            jksv_folder: None,
            path,
            paths: final_paths,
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
                "none",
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
            "none",
            "Agente local rastreia este jogo, mas sem data local verificada para comparar.".to_string(),
        ),
    }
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

    // 1. Exato por relative_path ou nome de arquivo
    if !rel_lower.is_empty() {
        if let Some(m) = ctx.retroarch_files.iter().find(|(_, f)| {
            let fl = f.relative_path.to_lowercase();
            fl == rel_lower || rel_lower.ends_with(&fl)
        }) {
            return Some(m);
        }
    }
    if !fname_lower.is_empty() {
        if let Some(m) = ctx.retroarch_files.iter().find(|(_, f)| {
            Path::new(&f.relative_path)
                .file_name()
                .map(|n| n.to_string_lossy().to_lowercase() == fname_lower)
                .unwrap_or(false)
        }) {
            return Some(m);
        }
    }
    // 2. Fallback por stem slugificado igual ao nome do jogo
    if !game_slug.is_empty() {
        if let Some(m) = ctx.retroarch_files.iter().find(|(_, f)| {
            Path::new(&f.relative_path)
                .file_stem()
                .map(|s| slugify(&s.to_string_lossy()) == game_slug)
                .unwrap_or(false)
        }) {
            return Some(m);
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

    // 3. Switch / Nativos / Recompilados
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

    // 4. PC / Windows (Proton)
    if let Some(rec) = ctx.pc_games.iter().find(|r| names_match(&r.name, &game.name)) {
        let stats = if !rec.paths.is_empty() {
            inspect_local_paths_stats(&rec.paths)
        } else {
            inspect_local_path_stats(rec.path.as_deref())
        };
        let local_snap = LocalSaveSnapshotDto {
            exists: stats.exists,
            source: "pc_agent".to_string(),
            path: rec.path.clone(),
            file_count: stats.file_count,
            total_bytes: stats.total_bytes,
            modified_at: stats.modified_at.clone(),
            last_synced_at: rec.last_synced_at.clone(),
            last_synced_hash: rec.last_synced_hash.clone(),
            last_remote_zip: rec.last_remote_zip.clone(),
            sha256: None,
        };
        // Nunca afirmar "Sincronizado" quando não há pasta local mensurável.
        if !stats.exists && rec.paths.is_empty() && rec.last_synced_at.is_some() {
            return GameSyncComparisonDto {
                game_id: game.game_id,
                state: SaveSyncOriginState::Unverified,
                recommended_action: "none".to_string(),
                reason: "Pasta local gerenciada dinamicamente — sem leitura direta dos arquivos neste PC.".to_string(),
                local: Some(local_snap),
                server: server_snap,
                confidence: "agent_only".to_string(),
            };
        }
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
            confidence: if state == SaveSyncOriginState::Unverified {
                "agent_only".to_string()
            } else {
                "state_and_mtime".to_string()
            },
        };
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
}
