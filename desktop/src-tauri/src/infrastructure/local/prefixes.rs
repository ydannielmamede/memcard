use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::RwLock;
use std::time::{Duration, Instant};

use chrono::{Local, Utc};
use serde_json::Value;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    GameLibraryHintDto, GamePrefixBindingRecord, LibraryStatus, PrefixAssignInputDto,
    PrefixAssignResultDto, PrefixCloneInputDto, PrefixCreateInputDto, PrefixEntryDto,
    PrefixHubSnapshotDto, PrefixLinkedGameDto, PrefixRemoveInputDto, PrefixRemoveResultDto,
    PrefixRepairResultDto, PrefixSizeDto, ProtonToolDto, ProtonToolSetInputDto,
    ProtonToolSetResultDto, StorageLibraryDto,
};
use crate::infrastructure::filesystem::atomic::{atomic_write_string, create_timestamped_backup};
use crate::infrastructure::filesystem::path_safety::slugify;
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_config_path, default_pc_agent_state_dir, discover_steam_vdf_files,
    extract_localconfig_launch_options, find_matching_text_vdf_brace, find_text_vdf_child_block,
    home_dir, is_steam_running, iter_text_vdf_children, sanitize_std_command, skip_text_vdf_ws,
};
use crate::infrastructure::local::prefix_runtimes::{
    find_local_vcredist_x64_installer, install_vcredist_with_proton, is_vcrun2022_installed,
};
use crate::infrastructure::local::proton_health::{
    choose_preferred_healthy_tool, collect_prefix_user_files, discover_steam_libraries,
    extract_vdf_kv, inspect_steam_proton_health, inspect_windows_dir, parse_compat_tool_mappings,
    parse_quoted_token, set_compat_tool_mapping_in_config_vdf,
};
use crate::infrastructure::local::srm::{detect_steam_env, write_file_atomic};
use crate::infrastructure::local::storage_libraries::agent_sync::{
    sync_ludusavi_with_extra_prefixes, AgentConfigPaths,
};
use crate::infrastructure::local::storage_libraries::disks::{
    find_best_mount, parse_proc_mounts, supports_linux_prefixes, MountEntry,
};
use crate::infrastructure::local::storage_libraries::workflows::provision_isolated_prefix;
use crate::infrastructure::local::storage_libraries::{
    inspect_library_status, SUBDIR_PREFIXES,
};
use crate::infrastructure::local::vdf::{
    parse_shortcuts_file, update_shortcut_compat_data_path, upsert_steam_compat_data_path,
};
use crate::ports::repository::AppRepository;

const SIZE_CACHE_TTL: Duration = Duration::from_secs(300);

fn read_proc_mounts() -> Vec<MountEntry> {
    fs::read_to_string("/proc/mounts")
        .map(|s| parse_proc_mounts(&s))
        .unwrap_or_default()
}

pub fn make_game_key(launcher: &str, game_name: &str) -> String {
    format!(
        "{}::{}",
        launcher.trim().to_lowercase(),
        game_name.trim().to_lowercase()
    )
}

fn canonical_or_raw(path: &Path) -> PathBuf {
    fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf())
}

fn resolve_pfx_dir(prefix_root: &Path) -> PathBuf {
    let nested = prefix_root.join("pfx");
    if nested.is_dir() {
        nested
    } else {
        prefix_root.to_path_buf()
    }
}

fn resolve_drive_c_dir(prefix_root: &Path) -> Option<PathBuf> {
    let candidates = [
        prefix_root.join("pfx/drive_c"),
        prefix_root.join("drive_c"),
    ];
    candidates.into_iter().find(|p| p.is_dir())
}

fn map_official_steam_proton_id(folder_name: &str) -> Option<String> {
    let trimmed = folder_name.trim();
    match trimmed {
        "Proton - Experimental" => Some("proton_experimental".to_string()),
        "Proton Hotfix" => Some("proton_hotfix".to_string()),
        _ => {
            if let Some(rest) = trimmed.strip_prefix("Proton ") {
                let version_part = rest.split_whitespace().next().unwrap_or("");
                let major = version_part.split('.').next().unwrap_or("");
                if !major.is_empty() && major.bytes().all(|b| b.is_ascii_digit()) {
                    return Some(format!("proton_{major}"));
                }
            }
            None
        }
    }
}

fn parse_compatibility_tool_vdf(vdf_path: &Path) -> Option<(String, String)> {
    let text = fs::read_to_string(vdf_path).ok()?;
    let mut id: Option<String> = None;
    let mut display_name: Option<String> = None;
    let mut in_compat_tools = false;
    let mut depth = 0usize;

    for line in text.lines() {
        let trimmed = line.trim();
        if trimmed == "{" {
            depth += 1;
            continue;
        }
        if trimmed == "}" {
            depth = depth.saturating_sub(1);
            if depth <= 1 {
                in_compat_tools = false;
            }
            continue;
        }
        if trimmed.eq_ignore_ascii_case("\"compat_tools\"") {
            in_compat_tools = true;
            continue;
        }
        if in_compat_tools && depth == 2 && id.is_none() && trimmed.starts_with('"') {
            if let Some((tok, rest)) = parse_quoted_token(trimmed) {
                if rest.trim().is_empty() {
                    id = Some(tok);
                }
            }
        }
        if let Some(dn) = extract_vdf_kv(trimmed, "display_name") {
            if !dn.trim().is_empty() {
                display_name = Some(dn.trim().to_string());
            }
        }
    }

    match (id, display_name) {
        (Some(i), Some(d)) => Some((i, d)),
        (Some(i), None) => Some((i.clone(), i)),
        _ => None,
    }
}

fn inspect_proton_tool_health(tool_dir: &Path) -> (bool, Option<String>) {
    let proton_bin = tool_dir.join("proton");
    match fs::metadata(&proton_bin) {
        Ok(m) if m.is_file() && m.len() > 0 => {}
        Ok(_) => return (false, Some("Arquivo 'proton' tem 0 bytes".to_string())),
        Err(_) => return (false, Some("Arquivo 'proton' ausente".to_string())),
    }
    let default_win = tool_dir.join("files/share/default_pfx/drive_c/windows");
    let (reason, zero_bytes, broken_symlinks) = inspect_windows_dir(&default_win);
    if let Some(msg) = reason {
        return (
            false,
            Some(format!(
                "default_pfx corrompido ({msg}; {zero_bytes} 0-byte, {broken_symlinks} symlink quebrado)"
            )),
        );
    }
    (true, None)
}

/// Descobre versões de Proton / GE-Proton instaladas em `steamapps/common` e `compatibilitytools.d`.
pub fn list_installed_proton_tools(steam_roots: &[PathBuf]) -> Vec<ProtonToolDto> {
    let libraries = discover_steam_libraries(steam_roots);
    let preferred = choose_preferred_healthy_tool(steam_roots);
    let mut seen_dirs = BTreeSet::new();
    let mut seen_ids = BTreeSet::new();
    let mut tools = Vec::new();

    // 1. Proton oficiais em steamapps/common
    for lib in &libraries {
        let common = lib.join("steamapps/common");
        let Ok(entries) = fs::read_dir(&common) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let name = entry.file_name().to_string_lossy().into_owned();
            if !name.to_lowercase().starts_with("proton") || !path.join("proton").exists() {
                continue;
            }
            let canon = canonical_or_raw(&path);
            if !seen_dirs.insert(canon) {
                continue;
            }
            let (id, display_name) = parse_compatibility_tool_vdf(&path.join("compatibilitytool.vdf"))
                .unwrap_or_else(|| {
                    let mapped = map_official_steam_proton_id(&name)
                        .unwrap_or_else(|| slugify(&name).replace('-', "_"));
                    (mapped, name.clone())
                });
            if !seen_ids.insert(id.clone()) {
                continue;
            }
            let (healthy, health_reason) = inspect_proton_tool_health(&path);
            let is_default_recommended = healthy && id == preferred;
            tools.push(ProtonToolDto {
                id,
                display_name,
                source: "steam".to_string(),
                path: path.to_string_lossy().into_owned(),
                healthy,
                health_reason,
                is_default_recommended,
            });
        }
    }

    // 2. Ferramentas customizadas (GE-Proton, etc.) em compatibilitytools.d
    for root in steam_roots {
        let compat_tools = root.join("compatibilitytools.d");
        let Ok(entries) = fs::read_dir(&compat_tools) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let canon = canonical_or_raw(&path);
            if !seen_dirs.insert(canon) {
                continue;
            }
            let folder_name = entry.file_name().to_string_lossy().into_owned();
            let (id, display_name) = parse_compatibility_tool_vdf(&path.join("compatibilitytool.vdf"))
                .unwrap_or_else(|| (folder_name.clone(), folder_name.clone()));
            if !seen_ids.insert(id.clone()) {
                continue;
            }
            let (healthy, health_reason) = inspect_proton_tool_health(&path);
            let is_default_recommended = healthy && id == preferred;
            tools.push(ProtonToolDto {
                id,
                display_name,
                source: "custom".to_string(),
                path: path.to_string_lossy().into_owned(),
                healthy,
                health_reason,
                is_default_recommended,
            });
        }
    }

    tools.sort_by(|a, b| {
        b.is_default_recommended
            .cmp(&a.is_default_recommended)
            .then_with(|| a.source.cmp(&b.source))
            .then_with(|| b.healthy.cmp(&a.healthy))
            .then_with(|| a.display_name.to_lowercase().cmp(&b.display_name.to_lowercase()))
    });

    tools
}

fn count_user_save_files_any_layout(prefix_root: &Path) -> usize {
    let nested_users = prefix_root.join("pfx/drive_c/users");
    if nested_users.is_dir() {
        return collect_prefix_user_files(prefix_root).len();
    }
    let flat_users = prefix_root.join("drive_c/users");
    if !flat_users.is_dir() {
        return 0;
    }
    let mut count = 0usize;
    let mut stack = vec![flat_users];
    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            let Ok(meta) = fs::symlink_metadata(&path) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_dir() {
                stack.push(path);
                continue;
            }
            if !meta.is_file() || meta.len() == 0 {
                continue;
            }
            let parts_low: Vec<String> = path
                .components()
                .map(|c| c.as_os_str().to_string_lossy().to_lowercase())
                .collect();
            let has_appdata = parts_low.iter().any(|p| p == "appdata");
            if has_appdata && parts_low.iter().any(|p| p == "temp" || p == "microsoft") {
                continue;
            }
            count += 1;
        }
    }
    count
}

fn collect_prefix_user_files_any_layout(prefix_root: &Path) -> Vec<(PathBuf, PathBuf)> {
    let nested_users = prefix_root.join("pfx/drive_c/users");
    if nested_users.is_dir() {
        return collect_prefix_user_files(prefix_root);
    }
    let flat_users = prefix_root.join("drive_c/users");
    if !flat_users.is_dir() {
        return Vec::new();
    }
    let mut files = Vec::new();
    let mut stack = vec![flat_users.clone()];
    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            let Ok(meta) = fs::symlink_metadata(&path) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_dir() {
                stack.push(path);
                continue;
            }
            if !meta.is_file() || meta.len() == 0 {
                continue;
            }
            let Ok(rel) = path.strip_prefix(&flat_users) else {
                continue;
            };
            let rel_buf = rel.to_path_buf();
            let parts_low: Vec<String> = rel_buf
                .components()
                .map(|c| c.as_os_str().to_string_lossy().to_lowercase())
                .collect();
            let has_appdata = parts_low.iter().any(|p| p == "appdata");
            if has_appdata && parts_low.iter().any(|p| p == "temp" || p == "microsoft") {
                continue;
            }
            files.push((path, rel_buf));
        }
    }
    files.sort_by(|a, b| a.1.cmp(&b.1));
    files
}

fn inspect_prefix_health(prefix_root: &Path) -> (String, Option<String>) {
    if !prefix_root.is_dir() {
        return ("missing".to_string(), Some("Diretório não encontrado".to_string()));
    }
    let candidates = [
        prefix_root.join("pfx/drive_c/windows"),
        prefix_root.join("drive_c/windows"),
    ];
    for win_dir in candidates {
        if win_dir.is_dir() {
            let (reason, zero_bytes, broken_symlinks) = inspect_windows_dir(&win_dir);
            if let Some(msg) = reason {
                return (
                    "corrupted".to_string(),
                    Some(format!("{msg} ({zero_bytes} 0-byte, {broken_symlinks} symlink quebrado)")),
                );
            }
            return ("healthy".to_string(), None);
        }
    }
    // Prefixo vazio recém-criado ainda não inicializado pela Steam/Proton
    ("healthy".to_string(), None)
}

fn parse_external_heroic_prefixes(home: &Path) -> Vec<(String, PathBuf, Option<String>)> {
    let mut out = Vec::new();
    for cfg_dir in [
        home.join(".config/heroic/GamesConfig"),
        home.join(".var/app/com.heroicgameslauncher.hgl/config/heroic/GamesConfig"),
    ] {
        let Ok(entries) = fs::read_dir(cfg_dir) else { continue };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|s| s.to_str()) != Some("json") {
                continue;
            }
            let Ok(raw) = fs::read_to_string(&path) else {
                continue;
            };
            let Ok(val) = serde_json::from_str::<Value>(&raw) else {
                continue;
            };
            let Some(obj) = val.as_object() else {
                continue;
            };
            let stem = path
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("Heroic")
                .to_string();
            for (k, v) in obj {
                if k == "version" || k == "explicit" {
                    continue;
                }
                if let Some(pfx_str) = v.get("winePrefix").and_then(Value::as_str) {
                    let p = PathBuf::from(pfx_str.trim());
                    if p.is_dir() {
                        let wine_ver = v
                            .get("wineVersion")
                            .and_then(|w| w.get("name"))
                            .and_then(Value::as_str)
                            .map(str::to_string);
                        out.push((format!("Heroic / {stem}"), p, wine_ver));
                    }
                }
            }
        }
    }

    let default_heroic = home.join("Games/Heroic/Prefixes");
    if let Ok(entries) = fs::read_dir(&default_heroic) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                let name = entry.file_name().to_string_lossy().into_owned();
                if !name.starts_with('.') {
                    out.push((format!("Heroic / {name}"), p, None));
                }
            }
        }
    }
    out
}

fn parse_external_lutris_prefixes(home: &Path) -> Vec<(String, PathBuf, Option<String>)> {
    let mut out = Vec::new();
    let cfg_dir = home.join(".config/lutris/games");
    let Ok(entries) = fs::read_dir(&cfg_dir) else {
        return out;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let ext = path.extension().and_then(|s| s.to_str()).unwrap_or("");
        if ext != "yml" && ext != "yaml" {
            continue;
        }
        let Ok(text) = fs::read_to_string(&path) else {
            continue;
        };
        let mut prefix_path: Option<String> = None;
        let mut runner_ver: Option<String> = None;
        for line in text.lines() {
            let trimmed = line.trim();
            if let Some(rest) = trimmed.strip_prefix("prefix:") {
                let val = rest.trim().trim_matches(|c| c == '"' || c == '\'');
                if !val.is_empty() {
                    prefix_path = Some(val.to_string());
                }
            } else if let Some(rest) = trimmed.strip_prefix("version:") {
                let val = rest.trim().trim_matches(|c| c == '"' || c == '\'');
                if !val.is_empty() && runner_ver.is_none() {
                    runner_ver = Some(val.to_string());
                }
            }
        }
        if let Some(pfx_str) = prefix_path {
            let p = PathBuf::from(pfx_str);
            if p.is_dir() {
                let stem = path
                    .file_stem()
                    .and_then(|s| s.to_str())
                    .unwrap_or("Lutris")
                    .to_string();
                out.push((format!("Lutris / {stem}"), p, runner_ver));
            }
        }
    }
    out
}

fn parse_external_bottles_prefixes(home: &Path) -> Vec<(String, PathBuf)> {
    let mut out = Vec::new();
    for root in [
        home.join(".local/share/bottles/bottles"),
        home.join(".var/app/com.usebottles.bottles/data/bottles/bottles"),
    ] {
        let Ok(entries) = fs::read_dir(&root) else {
            continue;
        };
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() && (p.join("drive_c").is_dir() || p.join("pfx/drive_c").is_dir()) {
                let name = entry.file_name().to_string_lossy().into_owned();
                out.push((format!("Bottles / {name}"), p));
            }
        }
    }
    out
}

fn parse_external_hydra_prefixes(home: &Path) -> Vec<(String, PathBuf)> {
    let mut out = Vec::new();
    for root in [
        home.join("Games/Hydra"),
        home.join(".config/hydralauncher/prefixes"),
        home.join(".local/share/hydralauncher/prefixes"),
    ] {
        let Ok(entries) = fs::read_dir(&root) else {
            continue;
        };
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() && (p.join("drive_c").is_dir() || p.join("pfx/drive_c").is_dir()) {
                let name = entry.file_name().to_string_lossy().into_owned();
                out.push((format!("Hydra / {name}"), p));
            }
        }
    }
    out
}

fn extract_compat_data_path_from_launch_options(lo: &str) -> Option<String> {
    let marker = "STEAM_COMPAT_DATA_PATH=";
    let pos = lo.find(marker)?;
    let after = &lo[pos + marker.len()..];
    if let Some(inner) = after.strip_prefix("\\\"") {
        let end = inner.find("\\\"")?;
        let val = inner[..end].trim();
        return (!val.is_empty()).then(|| val.to_string());
    }
    if let Some(inner) = after.strip_prefix('"') {
        let end = inner.find('"')?;
        let val = inner[..end].trim();
        return (!val.is_empty()).then(|| val.to_string());
    }
    if let Some(inner) = after.strip_prefix('\'') {
        let end = inner.find('\'')?;
        let val = inner[..end].trim();
        return (!val.is_empty()).then(|| val.to_string());
    }
    let val = after.split_whitespace().next()?.trim();
    (!val.is_empty()).then(|| val.to_string())
}

fn cached_dir_size(
    cache: Option<&RwLock<HashMap<PathBuf, (u64, Instant)>>>,
    path: &Path,
) -> Option<u64> {
    let cache = cache?;
    let canon = canonical_or_raw(path);
    let guard = cache.read().ok()?;
    let (bytes, ts) = guard.get(&canon)?;
    if ts.elapsed() <= SIZE_CACHE_TTL {
        Some(*bytes)
    } else {
        None
    }
}

fn dir_size_bytes(root: &Path) -> u64 {
    if !root.is_dir() {
        return 0;
    }
    let mut total = 0u64;
    let mut stack = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let p = entry.path();
            let Ok(meta) = fs::symlink_metadata(&p) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_dir() {
                stack.push(p);
            } else if meta.is_file() {
                total = total.saturating_add(meta.len());
            }
        }
    }
    total
}

fn build_steam_metadata_maps(
    steam_roots: &[PathBuf],
    libraries: &[PathBuf],
) -> (
    BTreeMap<String, String>,
    BTreeMap<String, (String, String)>,
    BTreeMap<String, String>,
) {
    let mut app_names: BTreeMap<String, String> = BTreeMap::new();
    let mut launch_opts: BTreeMap<String, (String, String)> = BTreeMap::new();
    let mut compat_map: BTreeMap<String, String> = BTreeMap::new();

    for root in steam_roots {
        let userdata = root.join("userdata");
        if let Ok(entries) = fs::read_dir(&userdata) {
            for entry in entries.flatten() {
                let sc = entry.path().join("config/shortcuts.vdf");
                if sc.is_file() {
                    if let Ok(shortcuts) = parse_shortcuts_file(&sc) {
                        for s in shortcuts {
                            let clean_name = s.name.trim().to_string();
                            if !clean_name.is_empty() {
                                app_names.entry(s.app_id.clone()).or_insert(clean_name);
                            }
                            if !s.launch_options.is_empty() {
                                launch_opts
                                    .entry(s.app_id)
                                    .or_insert((s.launch_options, "shortcuts.vdf".to_string()));
                            }
                        }
                    }
                }
                let lc = entry.path().join("config/localconfig.vdf");
                if lc.is_file() {
                    if let Ok(text) = fs::read_to_string(&lc) {
                        for aid in app_names.keys().cloned().collect::<Vec<_>>() {
                            if launch_opts.contains_key(&aid) {
                                continue;
                            }
                            if let Some(lo) = extract_localconfig_launch_options(&text, &aid) {
                                if !lo.is_empty() {
                                    launch_opts.insert(aid, (lo, "localconfig.vdf".to_string()));
                                }
                            }
                        }
                    }
                }
            }
        }

        let cfg_vdf = root.join("config/config.vdf");
        if cfg_vdf.is_file() {
            for (app_id, tool_name) in parse_compat_tool_mappings(&cfg_vdf) {
                compat_map.entry(app_id).or_insert(tool_name);
            }
        }
    }

    for lib in libraries {
        let steamapps = lib.join("steamapps");
        let Ok(entries) = fs::read_dir(&steamapps) else {
            continue;
        };
        for entry in entries.flatten() {
            let fname = entry.file_name().to_string_lossy().into_owned();
            if let Some(app_id) = fname
                .strip_prefix("appmanifest_")
                .and_then(|r| r.strip_suffix(".acf"))
            {
                if let Ok(text) = fs::read_to_string(entry.path()) {
                    for line in text.lines() {
                        if let Some(name) = extract_vdf_kv(line, "name") {
                            if !name.is_empty() {
                                app_names.entry(app_id.to_string()).or_insert(name);
                                break;
                            }
                        }
                    }
                }
            }
        }
    }

    (app_names, launch_opts, compat_map)
}

fn build_tool_lookup(tools: &[ProtonToolDto]) -> HashMap<String, &ProtonToolDto> {
    let mut map = HashMap::new();
    for t in tools {
        map.insert(t.id.clone(), t);
    }
    map
}

/// Descobre todos os prefixos unificados (MemCardLibrary, Steam compatdata, externos somente-leitura e custom).
pub fn discover_all_prefixes(
    steam_roots: &[PathBuf],
    libraries: &[StorageLibraryDto],
    bindings: &[GamePrefixBindingRecord],
    mounts: &[MountEntry],
    home: &Path,
    size_cache: Option<&RwLock<HashMap<PathBuf, (u64, Instant)>>>,
) -> (Vec<PrefixEntryDto>, Vec<ProtonToolDto>) {
    let steam_libs = discover_steam_libraries(steam_roots);
    let proton_tools = list_installed_proton_tools(steam_roots);
    let tool_lookup = build_tool_lookup(&proton_tools);
    let (steam_app_names, steam_launch_opts, steam_compat_map) =
        build_steam_metadata_maps(steam_roots, &steam_libs);

    let mut seen_canon: BTreeSet<PathBuf> = BTreeSet::new();
    let mut entries: Vec<PrefixEntryDto> = Vec::new();

    // Indexa bindings por caminho canônico
    let mut bindings_by_path: HashMap<PathBuf, Vec<&GamePrefixBindingRecord>> = HashMap::new();
    for b in bindings {
        if let Some(ref p) = b.prefix_path {
            let pb = PathBuf::from(p);
            bindings_by_path
                .entry(canonical_or_raw(&pb))
                .or_default()
                .push(b);
        }
    }

    // Indexa app_ids apontando para prefixo externo via STEAM_COMPAT_DATA_PATH
    let mut steam_compat_override_apps: HashMap<PathBuf, Vec<String>> = HashMap::new();
    for (app_id, (lo, _)) in &steam_launch_opts {
        if let Some(p_str) = extract_compat_data_path_from_launch_options(lo) {
            let pb = PathBuf::from(p_str);
            steam_compat_override_apps
                .entry(canonical_or_raw(&pb))
                .or_default()
                .push(app_id.clone());
        }
    }

    let make_entry = |name: String,
                      path: PathBuf,
                      origin: &str,
                      origin_label: String,
                      read_only: bool,
                      library_id: Option<String>,
                      library_label: Option<String>,
                      filesystem: Option<String>,
                      supports_posix: bool,
                      mut linked_games: Vec<PrefixLinkedGameDto>,
                      fallback_proton: Option<String>,
                      fallback_proton_source: &str,
                      force_not_orphan: bool,
                      seen_canon: &mut BTreeSet<PathBuf>|
     -> Option<PrefixEntryDto> {
        let canon = canonical_or_raw(&path);
        if !seen_canon.insert(canon.clone()) {
            return None;
        }
        let pfx_dir = resolve_pfx_dir(&path);

        // Adiciona bindings explícitos (deduplicação simétrica por app_id ou game_name)
        if let Some(b_list) = bindings_by_path.get(&canon) {
            for b in b_list {
                let trimmed = b.game_name.trim();
                if trimmed.is_empty() {
                    continue;
                }
                let already = linked_games.iter().any(|g| {
                    g.game_name.trim().eq_ignore_ascii_case(trimmed)
                        || (b.app_id.is_some()
                            && g.app_id.as_deref() == b.app_id.as_deref())
                });
                if !already {
                    linked_games.push(PrefixLinkedGameDto {
                        game_name: trimmed.to_string(),
                        launcher: b.launcher.clone(),
                        app_id: b.app_id.clone(),
                        mode: b.mode.clone(),
                        is_active: true,
                        pending_apply: b.pending_apply,
                    });
                }
            }
        }

        // Adiciona atalhos Steam que usam STEAM_COMPAT_DATA_PATH apontando para este prefixo
        if let Some(app_ids) = steam_compat_override_apps.get(&canon) {
            for aid in app_ids {
                let gname = steam_app_names
                    .get(aid)
                    .map(|s| s.trim().to_string())
                    .filter(|s| !s.is_empty())
                    .unwrap_or_else(|| format!("AppID {aid}"));
                let already = linked_games.iter().any(|g| {
                    g.app_id.as_deref() == Some(aid.as_str())
                        || g.game_name.trim().eq_ignore_ascii_case(&gname)
                });
                if !already {
                    linked_games.push(PrefixLinkedGameDto {
                        game_name: gname,
                        launcher: "steam".to_string(),
                        app_id: Some(aid.clone()),
                        mode: if origin == "memcard_library" {
                            "isolated_library".to_string()
                        } else {
                            "shared_existing".to_string()
                        },
                        is_active: true,
                        pending_apply: false,
                    });
                }
            }
        }

        // Resolve Proton efetivo e origem
        let explicit_binding_proton = bindings_by_path
            .get(&canon)
            .and_then(|list| list.iter().find_map(|b| b.proton_tool.clone()));
        let app_mapping_proton = linked_games
            .iter()
            .filter_map(|g| g.app_id.as_ref())
            .find_map(|aid| steam_compat_map.get(aid).cloned());

        let (proton_tool, proton_source) = if let Some(bt) = explicit_binding_proton {
            if bt.trim().is_empty() {
                (None, "steam_default".to_string())
            } else {
                (Some(bt), "override".to_string())
            }
        } else if let Some(am) = app_mapping_proton {
            (Some(am), "override".to_string())
        } else if let Some(fp) = fallback_proton {
            (Some(fp), fallback_proton_source.to_string())
        } else if origin == "memcard_library" {
            (None, "steam_default".to_string())
        } else {
            (None, "unknown".to_string())
        };

        let (proton_display_name, proton_healthy) = match proton_tool.as_deref() {
            Some(tid) => match tool_lookup.get(tid) {
                Some(t) => (Some(t.display_name.clone()), Some(t.healthy)),
                None => (Some(tid.to_string()), None),
            },
            None => (None, None),
        };

        let (health, health_reason) = inspect_prefix_health(&path);
        let save_file_count = count_user_save_files_any_layout(&path);
        let size_bytes = cached_dir_size(size_cache, &path);

        let (launch_options_preview, launch_options_source) = linked_games
            .iter()
            .filter_map(|g| g.app_id.as_ref())
            .find_map(|aid| steam_launch_opts.get(aid).cloned())
            .map(|(lo, src)| (Some(lo), Some(src)))
            .unwrap_or((None, None));

        let is_orphan = !read_only && !force_not_orphan && linked_games.is_empty();

        Some(PrefixEntryDto {
            id: canon.to_string_lossy().into_owned(),
            name,
            path: path.to_string_lossy().into_owned(),
            pfx_path: pfx_dir.to_string_lossy().into_owned(),
            origin: origin.to_string(),
            origin_label,
            read_only,
            library_id,
            library_label,
            filesystem,
            supports_posix,
            linked_games,
            is_orphan,
            proton_tool,
            proton_display_name,
            proton_source,
            proton_healthy,
            health,
            health_reason,
            save_file_count,
            size_bytes,
            launch_options_preview,
            launch_options_source,
        })
    };

    // 1. MemCardLibrary/prefixes/<slug>
    for lib in libraries {
        if lib.status != LibraryStatus::Online || !lib.subdirs.prefixes {
            continue;
        }
        let prefixes_root = Path::new(&lib.root_path).join(SUBDIR_PREFIXES);
        let Ok(dir_entries) = fs::read_dir(&prefixes_root) else {
            continue;
        };
        for entry in dir_entries.flatten() {
            let p = entry.path();
            let slug = entry.file_name().to_string_lossy().into_owned();
            if slug.starts_with('.') || !p.is_dir() {
                continue;
            }
            let fs_tag = lib.filesystem.as_deref().unwrap_or("POSIX");
            let origin_label = format!("MemCardLibrary · {fs_tag}");
            if let Some(dto) = make_entry(
                slug,
                p,
                "memcard_library",
                origin_label,
                false,
                Some(lib.id.clone()),
                Some(lib.label.clone()),
                lib.filesystem.clone(),
                lib.supports_linux_prefixes,
                Vec::new(),
                None,
                "steam_default",
                false,
                &mut seen_canon,
            ) {
                entries.push(dto);
            }
        }
    }

    // 2. Steam steamapps/compatdata/<appId>
    for slib in &steam_libs {
        let compat_root = slib.join("steamapps/compatdata");
        let Ok(dir_entries) = fs::read_dir(&compat_root) else {
            continue;
        };
        for entry in dir_entries.flatten() {
            let p = entry.path();
            let app_id = entry.file_name().to_string_lossy().into_owned();
            if app_id.starts_with('.') || !p.is_dir() {
                continue;
            }
            let fs_type = find_best_mount(&p, mounts).map(|m| m.filesystem.clone());
            let posix = fs_type
                .as_deref()
                .map(supports_linux_prefixes)
                .unwrap_or(true);
            let mut linked = Vec::new();
            let is_global_steam = app_id == "0";
            let force_not_orphan = is_global_steam;
            if let Some(gname) = steam_app_names.get(&app_id) {
                if !gname.trim().is_empty() {
                    linked.push(PrefixLinkedGameDto {
                        game_name: gname.trim().to_string(),
                        launcher: "steam".to_string(),
                        app_id: Some(app_id.clone()),
                        mode: "steam_auto".to_string(),
                        is_active: true,
                        pending_apply: false,
                    });
                }
            }
            let label = if is_global_steam {
                "compatdata/0 (Global)".to_string()
            } else {
                format!("compatdata/{app_id}")
            };
            let origin_label = if is_global_steam {
                "Sistema · Steam".to_string()
            } else {
                "Steam compatdata".to_string()
            };
            let fallback_proton = steam_compat_map.get(&app_id).cloned();
            if let Some(dto) = make_entry(
                label,
                p,
                "steam_compatdata",
                origin_label,
                is_global_steam,
                None,
                None,
                fs_type,
                posix,
                linked,
                fallback_proton,
                "steam_default",
                force_not_orphan,
                &mut seen_canon,
            ) {
                entries.push(dto);
            }
        }
    }

    // 3. Launchers externos (somente-leitura)
    for (name, p, ver) in parse_external_heroic_prefixes(home) {
        let fs_type = find_best_mount(&p, mounts).map(|m| m.filesystem.clone());
        let posix = fs_type.as_deref().map(supports_linux_prefixes).unwrap_or(true);
        if let Some(dto) = make_entry(
            name,
            p,
            "heroic",
            "Heroic · Somente leitura".to_string(),
            true,
            None,
            None,
            fs_type,
            posix,
            Vec::new(),
            ver,
            "external",
            true,
            &mut seen_canon,
        ) {
            entries.push(dto);
        }
    }
    for (name, p, ver) in parse_external_lutris_prefixes(home) {
        let fs_type = find_best_mount(&p, mounts).map(|m| m.filesystem.clone());
        let posix = fs_type.as_deref().map(supports_linux_prefixes).unwrap_or(true);
        if let Some(dto) = make_entry(
            name,
            p,
            "lutris",
            "Lutris · Somente leitura".to_string(),
            true,
            None,
            None,
            fs_type,
            posix,
            Vec::new(),
            ver,
            "external",
            true,
            &mut seen_canon,
        ) {
            entries.push(dto);
        }
    }
    for (name, p) in parse_external_bottles_prefixes(home) {
        let fs_type = find_best_mount(&p, mounts).map(|m| m.filesystem.clone());
        let posix = fs_type.as_deref().map(supports_linux_prefixes).unwrap_or(true);
        if let Some(dto) = make_entry(
            name,
            p,
            "bottles",
            "Bottles · Somente leitura".to_string(),
            true,
            None,
            None,
            fs_type,
            posix,
            Vec::new(),
            None,
            "external",
            true,
            &mut seen_canon,
        ) {
            entries.push(dto);
        }
    }
    for (name, p) in parse_external_hydra_prefixes(home) {
        let fs_type = find_best_mount(&p, mounts).map(|m| m.filesystem.clone());
        let posix = fs_type.as_deref().map(supports_linux_prefixes).unwrap_or(true);
        if let Some(dto) = make_entry(
            name,
            p,
            "hydra",
            "Hydra · Somente leitura".to_string(),
            true,
            None,
            None,
            fs_type,
            posix,
            Vec::new(),
            None,
            "external",
            true,
            &mut seen_canon,
        ) {
            entries.push(dto);
        }
    }
    let default_wine = home.join(".wine");
    if default_wine.is_dir() && default_wine.join("drive_c").is_dir() {
        let fs_type =
            find_best_mount(&default_wine, mounts).map(|m| m.filesystem.clone());
        let posix = fs_type.as_deref().map(supports_linux_prefixes).unwrap_or(true);
        if let Some(dto) = make_entry(
            "~/.wine".to_string(),
            default_wine,
            "wine_default",
            "Wine padrão · Somente leitura".to_string(),
            true,
            None,
            None,
            fs_type,
            posix,
            Vec::new(),
            None,
            "external",
            true,
            &mut seen_canon,
        ) {
            entries.push(dto);
        }
    }

    // 4. Caminhos customizados vinculados no SQLite
    for b in bindings {
        if let Some(ref p_str) = b.prefix_path {
            let p = PathBuf::from(p_str);
            let name = p
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("custom")
                .to_string();
            let fs_type = find_best_mount(&p, mounts).map(|m| m.filesystem.clone());
            let posix = fs_type.as_deref().map(supports_linux_prefixes).unwrap_or(true);
            if let Some(dto) = make_entry(
                name,
                p,
                "custom",
                "Pasta personalizada".to_string(),
                false,
                b.library_id.clone(),
                None,
                fs_type,
                posix,
                Vec::new(),
                b.proton_tool.clone(),
                "override",
                false,
                &mut seen_canon,
            ) {
                entries.push(dto);
            }
        }
    }

    entries.sort_by(|a, b| {
        let rank = |e: &PrefixEntryDto| -> u8 {
            if e.health == "corrupted" {
                0
            } else if e.origin == "memcard_library" {
                1
            } else if e.origin == "steam_compatdata" && !e.is_orphan {
                2
            } else if e.is_orphan {
                3
            } else {
                4
            }
        };
        rank(a)
            .cmp(&rank(b))
            .then_with(|| a.name.to_lowercase().cmp(&b.name.to_lowercase()))
    });

    (entries, proton_tools)
}

/// Atualiza `LaunchOptions` de um jogo Steam nativo em `localconfig.vdf` preservando wrapper e flags.
pub fn update_localconfig_compat_data_path(
    localconfig_vdf: &Path,
    app_id: &str,
    compat_data_path: Option<&str>,
) -> AppResult<bool> {
    let clean_id = app_id.trim();
    if !localconfig_vdf.is_file() || clean_id.is_empty() || !clean_id.bytes().all(|b| b.is_ascii_digit()) {
        return Ok(false);
    }
    let text = fs::read_to_string(localconfig_vdf).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler {}: {err}", localconfig_vdf.display()))
    })?;
    let bytes = text.as_bytes();
    let len = bytes.len();

    // Localiza bloco canônico do app_id
    let mut app_span: Option<(usize, usize)> = None;
    if let Some(store) = find_text_vdf_child_block(bytes, 0, len, "UserLocalConfigStore") {
        let mut cur = Some(store);
        for part in ["Software", "Valve", "Steam", "apps"] {
            cur = cur.and_then(|(s, e)| find_text_vdf_child_block(bytes, s, e, part));
        }
        app_span = cur.and_then(|(s, e)| find_text_vdf_child_block(bytes, s, e, clean_id));
    }
    if app_span.is_none() {
        if let Some((as_, ae)) = find_text_vdf_child_block(bytes, 0, len, "apps") {
            app_span = find_text_vdf_child_block(bytes, as_, ae, clean_id);
        }
    }
    if app_span.is_none() {
        let needle = format!("\"{clean_id}\"");
        if let Some(rel) = text.find(&needle) {
            let mut i = rel + needle.len();
            skip_text_vdf_ws(bytes, &mut i);
            if i < len && bytes[i] == b'{' {
                if let Some(close_pos) = find_matching_text_vdf_brace(bytes, i) {
                    app_span = Some((i + 1, close_pos));
                }
            }
        }
    }

    let Some((body_start, body_end)) = app_span else {
        return Ok(false);
    };

    let lo_child = iter_text_vdf_children(bytes, body_start, body_end)
        .into_iter()
        .find(|(is_block, key, _, _)| !*is_block && key.eq_ignore_ascii_case("launchoptions"));

    let updated = if let Some((_, _, val_start, val_end)) = lo_child {
        let existing = &text[val_start..val_end];
        let next_val = upsert_steam_compat_data_path(existing, compat_data_path, true);
        if next_val == existing {
            return Ok(false);
        }
        let mut buf = String::with_capacity(text.len() + 64);
        buf.push_str(&text[..val_start]);
        buf.push_str(&next_val);
        buf.push_str(&text[val_end..]);
        buf
    } else {
        let next_val = upsert_steam_compat_data_path("", compat_data_path, true);
        if next_val.is_empty() {
            return Ok(false);
        }
        let body = &text[body_start..body_end];
        let indent = body
            .lines()
            .find(|l| l.trim_start().starts_with('"'))
            .map(|l| l.chars().take_while(|c| c.is_whitespace()).collect::<String>())
            .unwrap_or_else(|| "\t\t\t\t\t\t".to_string());
        let insert = format!("\n{indent}\"LaunchOptions\"\t\t\"{next_val}\"");
        let mut buf = String::with_capacity(text.len() + insert.len());
        buf.push_str(&text[..body_start]);
        buf.push_str(&insert);
        buf.push_str(&text[body_start..]);
        buf
    };

    let backup = localconfig_vdf.with_file_name("localconfig.vdf.memcard.bak");
    if !backup.exists() {
        let _ = fs::copy(localconfig_vdf, &backup);
    }
    write_file_atomic(localconfig_vdf, updated.as_bytes(), Some(0o644))?;
    Ok(true)
}

/// Atualiza `preferred_prefix_path` no `config.json` do `pc-save-sync`.
pub fn update_pc_sync_preferred_prefix(
    config_path: &Path,
    game_name: &str,
    prefix_path: Option<&str>,
) -> AppResult<bool> {
    if !config_path.is_file() {
        return Ok(false);
    }
    let raw = fs::read_to_string(config_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler memcard-pc-sync/config.json: {err}"
        ))
    })?;
    let mut doc: Value = serde_json::from_str(&raw).map_err(|err| {
        DomainError::Validation(format!("memcard-pc-sync/config.json inválido: {err}"))
    })?;
    let Some(games) = doc.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(false);
    };
    let mut changed = false;
    for g in games {
        let Some(obj) = g.as_object_mut() else {
            continue;
        };
        let is_match = obj
            .get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| n.trim().eq_ignore_ascii_case(game_name.trim()));
        if !is_match {
            continue;
        }
        match prefix_path.map(str::trim).filter(|s| !s.is_empty()) {
            Some(p) => {
                if obj.get("preferred_prefix_path").and_then(Value::as_str) != Some(p) {
                    obj.insert(
                        "preferred_prefix_path".to_string(),
                        Value::String(p.to_string()),
                    );
                    changed = true;
                }
            }
            None => {
                if obj.remove("preferred_prefix_path").is_some() {
                    changed = true;
                }
            }
        }
    }
    if !changed {
        return Ok(false);
    }
    let _ = create_timestamped_backup(config_path, "memcard.bak")?;
    let serialized = serde_json::to_string_pretty(&doc).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao serializar config.json: {err}"))
    })? + "\n";
    atomic_write_string(config_path, &serialized, true)?;
    Ok(true)
}

/// Copia saves de `old_prefix` para `new_prefix` com backup automático em `safety_root`.
/// Nunca apaga o prefixo antigo.
pub fn migrate_prefix_saves(
    old_prefix: &Path,
    new_prefix: &Path,
    safety_root: &Path,
    label_slug: &str,
) -> AppResult<(usize, Option<PathBuf>)> {
    let files = collect_prefix_user_files_any_layout(old_prefix);
    if files.is_empty() {
        return Ok((0, None));
    }
    let stamp = Local::now().format("%Y%m%d-%H%M%S");
    let backup_dir = safety_root.join(format!("pfx-migrate-{label_slug}-{stamp}"));
    for (src, rel) in &files {
        let bak_dst = backup_dir.join(rel);
        if let Some(parent) = bak_dst.parent() {
            fs::create_dir_all(parent).map_err(|err| {
                DomainError::Unexpected(format!("Falha ao criar backup {}: {err}", parent.display()))
            })?;
        }
        fs::copy(src, &bak_dst).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao copiar backup {}: {err}", src.display()))
        })?;
    }

    let dest_users = if new_prefix.join("pfx").is_dir() {
        new_prefix.join("pfx/drive_c/users")
    } else if new_prefix.join("drive_c").is_dir() {
        new_prefix.join("drive_c/users")
    } else {
        new_prefix.join("pfx/drive_c/users")
    };

    let mut copied = 0usize;
    for (src, rel) in &files {
        let dst = dest_users.join(rel);
        if let Some(parent) = dst.parent() {
            fs::create_dir_all(parent).map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao preparar destino de save {}: {err}",
                    parent.display()
                ))
            })?;
        }
        let tmp = dst.with_file_name(format!(
            ".{}.memcard-tmp",
            dst.file_name().and_then(|n| n.to_str()).unwrap_or("save")
        ));
        fs::copy(src, &tmp).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao copiar save {}: {err}", src.display()))
        })?;
        fs::rename(&tmp, &dst).map_err(|err| {
            let _ = fs::remove_file(&tmp);
            DomainError::Unexpected(format!("Falha ao finalizar cópia de save {}: {err}", dst.display()))
        })?;
        copied += 1;
    }

    Ok((copied, Some(backup_dir)))
}

fn copy_dir_recursive_safe(src: &Path, dst: &Path) -> AppResult<()> {
    copy_dir_recursive_inner(src, dst, None)
}

fn copy_dir_recursive_inner(
    src: &Path,
    dst: &Path,
    skip_exact_dir: Option<&Path>,
) -> AppResult<()> {
    if let Some(skip) = skip_exact_dir {
        if src == skip {
            return Ok(());
        }
    }
    fs::create_dir_all(dst).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao criar diretório {}: {err}", dst.display()))
    })?;
    let entries = fs::read_dir(src).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler diretório {}: {err}", src.display()))
    })?;
    for entry in entries.flatten() {
        let s = entry.path();
        if let Some(skip) = skip_exact_dir {
            if s == skip {
                continue;
            }
        }
        let d = dst.join(entry.file_name());
        let meta = match fs::symlink_metadata(&s) {
            Ok(m) => m,
            Err(_) => continue,
        };
        let ft = meta.file_type();
        if ft.is_symlink() {
            #[cfg(unix)]
            {
                if let Ok(target) = fs::read_link(&s) {
                    let _ = std::os::unix::fs::symlink(target, &d);
                }
            }
        } else if ft.is_dir() {
            copy_dir_recursive_inner(&s, &d, skip_exact_dir)?;
        } else if ft.is_file() {
            fs::copy(&s, &d).map_err(|err| {
                DomainError::Unexpected(format!("Falha ao copiar {}: {err}", s.display()))
            })?;
        }
        // Ignora sockets, FIFOs e arquivos de dispositivo com segurança.
    }
    Ok(())
}

/// Resolve `app_id` e pasta do jogo a partir de argumento explícito, `shortcuts.vdf`, `appmanifest_*.acf` e `config.json`.
pub fn resolve_game_steam_context(
    game_name: &str,
    explicit_app_id: Option<&str>,
    steam_roots: &[PathBuf],
    pc_sync_config_path: Option<&Path>,
) -> (Option<String>, Option<PathBuf>) {
    let clean_name = game_name.trim();
    let mut resolved_app_id = explicit_app_id
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string);
    let mut resolved_game_dir: Option<PathBuf> = None;

    // 1. shortcuts.vdf (Non-Steam / SRM)
    for root in steam_roots {
        let userdata = root.join("userdata");
        let Ok(entries) = fs::read_dir(&userdata) else {
            continue;
        };
        for entry in entries.flatten() {
            let sc = entry.path().join("config/shortcuts.vdf");
            if !sc.is_file() {
                continue;
            }
            if let Ok(shortcuts) = parse_shortcuts_file(&sc) {
                for s in shortcuts {
                    let id_match = resolved_app_id
                        .as_deref()
                        .is_some_and(|aid| s.app_id == aid || s.raw_app_id == aid);
                    let name_match = !clean_name.is_empty() && s.name.trim().eq_ignore_ascii_case(clean_name);
                    if id_match || name_match {
                        if resolved_app_id.is_none() {
                            resolved_app_id = Some(s.app_id.clone());
                        }
                        if resolved_game_dir.is_none() {
                            let sd = PathBuf::from(&s.start_dir);
                            if !s.start_dir.is_empty() && sd.is_dir() {
                                resolved_game_dir = Some(sd);
                            } else if !s.exe.is_empty() {
                                if let Some(parent) = Path::new(&s.exe).parent() {
                                    if parent.is_dir() {
                                        resolved_game_dir = Some(parent.to_path_buf());
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // 2. appmanifest_*.acf nas bibliotecas Steam
    if resolved_app_id.is_none() || resolved_game_dir.is_none() {
        for lib in discover_steam_libraries(steam_roots) {
            let steamapps = lib.join("steamapps");
            let Ok(entries) = fs::read_dir(&steamapps) else {
                continue;
            };
            for entry in entries.flatten() {
                let fname = entry.file_name().to_string_lossy().into_owned();
                let Some(aid) = fname
                    .strip_prefix("appmanifest_")
                    .and_then(|r| r.strip_suffix(".acf"))
                else {
                    continue;
                };
                let Ok(text) = fs::read_to_string(entry.path()) else {
                    continue;
                };
                let mut acf_name: Option<String> = None;
                let mut install_dir: Option<String> = None;
                for line in text.lines() {
                    if acf_name.is_none() {
                        acf_name = extract_vdf_kv(line, "name");
                    }
                    if install_dir.is_none() {
                        install_dir = extract_vdf_kv(line, "installdir");
                    }
                }
                let id_match = resolved_app_id.as_deref() == Some(aid);
                let name_match = acf_name
                    .as_deref()
                    .is_some_and(|n| n.trim().eq_ignore_ascii_case(clean_name));
                if id_match || name_match {
                    if resolved_app_id.is_none() {
                        resolved_app_id = Some(aid.to_string());
                    }
                    if resolved_game_dir.is_none() {
                        if let Some(id_name) = install_dir {
                            let p = steamapps.join("common").join(id_name);
                            if p.is_dir() {
                                resolved_game_dir = Some(p);
                            }
                        }
                    }
                }
            }
        }
    }

    // 3. Fallback em memcard-pc-sync/config.json
    if resolved_app_id.is_none() {
        if let Some(cfg_path) = pc_sync_config_path {
            if let Ok(raw) = fs::read_to_string(cfg_path) {
                if let Ok(doc) = serde_json::from_str::<Value>(&raw) {
                    if let Some(games) = doc.get("games").and_then(Value::as_array) {
                        for g in games {
                            let matches = g
                                .get("name")
                                .and_then(Value::as_str)
                                .is_some_and(|n| n.trim().eq_ignore_ascii_case(clean_name));
                            if !matches {
                                continue;
                            }
                            if let Some(aid) = g
                                .get("app_id")
                                .and_then(Value::as_str)
                                .map(str::trim)
                                .filter(|s| !s.is_empty())
                            {
                                resolved_app_id = Some(aid.to_string());
                            } else if let Some(first_aid) = g
                                .get("app_ids")
                                .and_then(Value::as_array)
                                .and_then(|arr| arr.iter().find_map(Value::as_str))
                                .map(str::trim)
                                .filter(|s| !s.is_empty())
                            {
                                resolved_app_id = Some(first_aid.to_string());
                            }
                            break;
                        }
                    }
                }
            }
        }
    }

    (resolved_app_id, resolved_game_dir)
}

/// Resolve `(prefix_root, proton_tool_dir, steam_client_root)` efetivos para provisionamento de runtime.
pub fn resolve_effective_prefix_and_proton(
    binding: &GamePrefixBindingRecord,
    steam_roots: &[PathBuf],
) -> (Option<PathBuf>, Option<PathBuf>, Option<PathBuf>) {
    let steam_client_root = steam_roots.first().cloned();
    let effective_prefix = if let Some(ref p) = binding.prefix_path {
        let pb = PathBuf::from(p);
        Some(pb)
    } else if let Some(ref aid) = binding.app_id {
        let libs = discover_steam_libraries(steam_roots);
        libs.iter()
            .map(|l| l.join("steamapps/compatdata").join(aid))
            .find(|p| p.is_dir())
            .or_else(|| steam_client_root.as_ref().map(|sr| sr.join("steamapps/compatdata").join(aid)))
    } else {
        None
    };

    let installed_tools = list_installed_proton_tools(steam_roots);
    let desired_tool_id = binding
        .proton_tool
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .unwrap_or_else(|| choose_preferred_healthy_tool(steam_roots));

    let proton_dir = installed_tools
        .iter()
        .find(|t| t.id == desired_tool_id && t.healthy)
        .or_else(|| installed_tools.iter().find(|t| t.id == desired_tool_id))
        .or_else(|| installed_tools.iter().find(|t| t.is_default_recommended))
        .or_else(|| installed_tools.iter().find(|t| t.healthy))
        .map(|t| PathBuf::from(&t.path));

    (effective_prefix, proton_dir, steam_client_root)
}

fn copy_prefix_runtime_base_into(
    old_prefix: &Path,
    new_prefix: &Path,
    include_users: bool,
) -> AppResult<bool> {
    let src_pfx = resolve_pfx_dir(old_prefix);
    let has_base =
        src_pfx.join("system.reg").is_file() || src_pfx.join("drive_c/windows").is_dir();
    if !has_base {
        return Ok(false);
    }
    let dst_pfx = new_prefix.join("pfx");
    let skip_users = src_pfx.join("drive_c/users");
    let skip_opt = if include_users {
        None
    } else {
        Some(skip_users.as_path())
    };
    copy_dir_recursive_inner(&src_pfx, &dst_pfx, skip_opt)?;
    if let Ok(entries) = fs::read_dir(old_prefix) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_file() {
                let _ = fs::copy(&p, new_prefix.join(entry.file_name()));
            }
        }
    }
    Ok(true)
}

/// Clona um prefixo para `<target_lib>/prefixes/<slug>` validando POSIX/NTFS e não-sobreposição.
pub fn clone_prefix_to_library(
    source_prefix: &Path,
    target_lib: &crate::domain::models::StorageLibraryRecord,
    new_name: &str,
    mounts: &[MountEntry],
    sys_block_root: &Path,
) -> AppResult<(String, PathBuf, PathBuf)> {
    if !source_prefix.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Prefixo de origem não encontrado: {}",
            source_prefix.display()
        )));
    }
    let (slug, dest_prefix, dest_pfx, _) =
        provision_isolated_prefix(target_lib, new_name, mounts, sys_block_root)?;

    let src_canon = canonical_or_raw(source_prefix);
    let dst_canon = canonical_or_raw(&dest_prefix);
    if dst_canon.starts_with(&src_canon) || src_canon == dst_canon {
        return Err(DomainError::Validation(
            "O prefixo de destino não pode ficar dentro da origem.".to_string(),
        ));
    }

    let src_pfx = source_prefix.join("pfx");
    if src_pfx.is_dir() {
        copy_dir_recursive_safe(&src_pfx, &dest_pfx)?;
        // Copia metadados da raiz do compatdata se existirem (ex.: version, config_info)
        if let Ok(entries) = fs::read_dir(source_prefix) {
            for entry in entries.flatten() {
                let p = entry.path();
                if p.is_file() {
                    let _ = fs::copy(&p, dest_prefix.join(entry.file_name()));
                }
            }
        }
    } else {
        copy_dir_recursive_safe(source_prefix, &dest_pfx)?;
    }

    Ok((slug, dest_prefix, dest_pfx))
}

/// Repara um único prefixo corrompido preservando arquivos de usuário/saves.
pub fn repair_single_prefix(
    prefix_path: &Path,
    safety_root: &Path,
    allow_when_running_for_test: bool,
) -> AppResult<PrefixRepairResultDto> {
    if !allow_when_running_for_test && is_steam_running() {
        return Err(DomainError::Validation(
            "A Steam está aberta. Feche a Steam antes de reparar este prefixo.".to_string(),
        ));
    }
    if !prefix_path.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Prefixo não encontrado: {}",
            prefix_path.display()
        )));
    }
    let user_files = collect_prefix_user_files_any_layout(prefix_path);
    let mut backup_dir: Option<PathBuf> = None;
    let mut warnings = Vec::new();
    let stamp = Local::now().format("%Y%m%d-%H%M%S");
    let slug = slugify(
        prefix_path
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("prefix"),
    );

    if !user_files.is_empty() {
        let bdir = safety_root.join(format!("pfx-repair-{slug}-{stamp}"));
        for (src, rel) in &user_files {
            let dst = bdir.join(rel);
            if let Some(parent) = dst.parent() {
                fs::create_dir_all(parent).map_err(|err| {
                    DomainError::Unexpected(format!(
                        "Falha ao preparar backup {}: {err}",
                        parent.display()
                    ))
                })?;
            }
            fs::copy(src, &dst).map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao salvar backup {}: {err}",
                    src.display()
                ))
            })?;
        }
        backup_dir = Some(bdir);
    }

    fs::remove_dir_all(prefix_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao remover prefixo corrompido {}: {err}",
            prefix_path.display()
        ))
    })?;

    let mut preserved = 0usize;
    if let Some(ref bdir) = backup_dir {
        let users_dest = prefix_path.join("pfx/drive_c/users");
        for (_, rel) in &user_files {
            let src_bak = bdir.join(rel);
            let dst = users_dest.join(rel);
            if let Some(parent) = dst.parent() {
                let _ = fs::create_dir_all(parent);
            }
            if fs::copy(&src_bak, &dst).is_ok() {
                preserved += 1;
            } else {
                warnings.push(format!(
                    "Não foi possível restaurar {} (backup salvo em {}).",
                    dst.display(),
                    bdir.display()
                ));
            }
        }
    }

    Ok(PrefixRepairResultDto {
        prefix_path: prefix_path.to_string_lossy().into_owned(),
        preserved_files: preserved,
        backup_dir: backup_dir.map(|p| p.to_string_lossy().into_owned()),
        warnings,
    })
}

/// Move para quarentena reversível (padrão) ou exclui um prefixo gerenciado com guarda de saves.
pub fn remove_prefix_safe(
    prefix_path: &Path,
    action: &str,
    acknowledge_saves: bool,
    safety_root: &Path,
    read_only: bool,
) -> AppResult<PrefixRemoveResultDto> {
    if read_only {
        return Err(DomainError::Validation(
            "Prefixos de launchers externos são somente leitura e não podem ser removidos pelo MemCard.".to_string(),
        ));
    }
    let name = prefix_path
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or("");
    if name == "0"
        && prefix_path
            .parent()
            .and_then(|p| p.file_name())
            .and_then(|n| n.to_str())
            == Some("compatdata")
    {
        return Err(DomainError::Validation(
            "O prefixo global da Steam (compatdata/0) não pode ser removido.".to_string(),
        ));
    }
    if !prefix_path.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Prefixo não encontrado: {}",
            prefix_path.display()
        )));
    }
    if action != "quarantine" && action != "delete" {
        return Err(DomainError::Validation(
            "Ação inválida. Use 'quarantine' ou 'delete'.".to_string(),
        ));
    }

    let user_files = collect_prefix_user_files_any_layout(prefix_path);
    if !user_files.is_empty() && !acknowledge_saves {
        return Err(DomainError::Validation(format!(
            "Este prefixo contém {} arquivo(s) de usuário/save. Confirme explicitamente antes de continuar.",
            user_files.len()
        )));
    }

    let stamp = Local::now().format("%Y%m%d-%H%M%S");
    let slug = slugify(if name.is_empty() { "prefix" } else { name });
    let mut backup_dir: Option<PathBuf> = None;
    let mut backed_up = 0usize;

    if !user_files.is_empty() {
        let bdir = safety_root.join(format!("pfx-remove-{slug}-{stamp}"));
        for (src, rel) in &user_files {
            let dst = bdir.join(rel);
            if let Some(parent) = dst.parent() {
                fs::create_dir_all(parent).map_err(|err| {
                    DomainError::Unexpected(format!(
                        "Falha ao criar backup {}: {err}",
                        parent.display()
                    ))
                })?;
            }
            fs::copy(src, &dst).map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao copiar save para backup {}: {err}",
                    src.display()
                ))
            })?;
            backed_up += 1;
        }
        backup_dir = Some(bdir);
    }

    let quarantine_path = if action == "quarantine" {
        let parent = prefix_path.parent().ok_or_else(|| {
            DomainError::Validation("Caminho de prefixo inválido.".to_string())
        })?;
        let q_root = parent.join(".memcard-quarantine");
        fs::create_dir_all(&q_root).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao criar pasta de quarentena {}: {err}",
                q_root.display()
            ))
        })?;
        let mut target = q_root.join(format!("{name}-{stamp}"));
        if target.exists() {
            target = q_root.join(format!("{name}-{stamp}-{}", Utc::now().timestamp_subsec_millis()));
        }
        fs::rename(prefix_path, &target).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao mover prefixo para quarentena: {err}"
            ))
        })?;
        Some(target.to_string_lossy().into_owned())
    } else {
        fs::remove_dir_all(prefix_path).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao excluir prefixo: {err}"))
        })?;
        None
    };

    Ok(PrefixRemoveResultDto {
        action: action.to_string(),
        original_path: prefix_path.to_string_lossy().into_owned(),
        quarantine_path,
        backup_dir: backup_dir.map(|p| p.to_string_lossy().into_owned()),
        backed_up_files: backed_up,
    })
}

fn is_external_read_only_path(path: &Path, home: &Path) -> bool {
    let canon = canonical_or_raw(path);
    for ( _, p, _) in parse_external_heroic_prefixes(home) {
        if canonical_or_raw(&p) == canon {
            return true;
        }
    }
    for (_, p, _) in parse_external_lutris_prefixes(home) {
        if canonical_or_raw(&p) == canon {
            return true;
        }
    }
    for (_, p) in parse_external_bottles_prefixes(home) {
        if canonical_or_raw(&p) == canon {
            return true;
        }
    }
    for (_, p) in parse_external_hydra_prefixes(home) {
        if canonical_or_raw(&p) == canon {
            return true;
        }
    }
    let wine = home.join(".wine");
    wine.is_dir() && canonical_or_raw(&wine) == canon
}

fn apply_binding_to_steam_files(
    binding: &GamePrefixBindingRecord,
    steam_roots: &[PathBuf],
    shortcuts_files: &[PathBuf],
    localconfig_files: &[PathBuf],
) -> (bool, Vec<String>) {
    let mut warnings = Vec::new();
    let mut touched = false;
    let compat_arg = if binding.mode == "steam_auto" {
        None
    } else {
        binding.prefix_path.as_deref()
    };

    // 1. Atualiza shortcuts.vdf (Non-Steam / SRM)
    for sc in shortcuts_files {
        match update_shortcut_compat_data_path(
            sc,
            binding.app_id.as_deref(),
            Some(&binding.game_name),
            compat_arg,
        ) {
            Ok(true) => touched = true,
            Ok(false) => {}
            Err(err) => warnings.push(format!("shortcuts.vdf: {err}")),
        }
    }

    // 2. Atualiza localconfig.vdf (jogos Steam nativos)
    if let Some(ref aid) = binding.app_id {
        for lc in localconfig_files {
            match update_localconfig_compat_data_path(lc, aid, compat_arg) {
                Ok(true) => touched = true,
                Ok(false) => {}
                Err(err) => warnings.push(format!("localconfig.vdf: {err}")),
            }
        }
    }

    // 3. Atualiza CompatToolMapping em config.vdf quando proton_tool foi definido explicitamente
    if let (Some(ref aid), Some(ref tool)) = (&binding.app_id, &binding.proton_tool) {
        let tool_opt = if tool.trim().is_empty() {
            None
        } else {
            Some(tool.trim())
        };
        for root in steam_roots {
            let cfg_vdf = root.join("config/config.vdf");
            if !cfg_vdf.is_file() {
                continue;
            }
            match set_compat_tool_mapping_in_config_vdf(&cfg_vdf, aid, tool_opt) {
                Ok(true) => touched = true,
                Ok(false) => {}
                Err(err) => warnings.push(format!("config.vdf: {err}")),
            }
        }
    }

    (touched, warnings)
}

/// Aplica todos os bindings de prefixo pendentes quando a Steam está fechada.
pub fn apply_pending_prefix_bindings(state: &AppState) -> usize {
    if is_steam_running() {
        return 0;
    }
    let pending: Vec<GamePrefixBindingRecord> = state
        .repo
        .list_game_prefix_bindings()
        .unwrap_or_default()
        .into_iter()
        .filter(|b| b.pending_apply)
        .collect();
    if pending.is_empty() {
        return 0;
    }
    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    let sc_files = discover_steam_vdf_files("shortcuts.vdf", None);
    let lc_files = discover_steam_vdf_files("localconfig.vdf", None);

    let mut applied = 0usize;
    for b in pending {
        let (_touched, warnings) =
            apply_binding_to_steam_files(&b, &steam_roots, &sc_files, &lc_files);
        if !warnings.is_empty() {
            state.logger.warn(
                Some("prefixes"),
                &format!(
                    "Avisos ao aplicar prefixo pendente de {}: {}",
                    b.game_name,
                    warnings.join(" | ")
                ),
            );
        }

        // Provisiona VC++ 2015-2022 se ausente e houver instalador local em cache/Steam/jogo.
        let (eff_pfx, proton_dir, steam_client) =
            resolve_effective_prefix_and_proton(&b, &steam_roots);
        if let (Some(pfx_dir), Some(pdir), Some(sc_root)) = (eff_pfx, proton_dir, steam_client) {
            if !is_vcrun2022_installed(&pfx_dir) {
                let (_, gdir) = resolve_game_steam_context(
                    &b.game_name,
                    b.app_id.as_deref(),
                    &steam_roots,
                    Some(&default_pc_agent_config_path()),
                );
                if let Some(installer) =
                    find_local_vcredist_x64_installer(&state.data_dir, &steam_roots, gdir.as_deref())
                {
                    let _ = install_vcredist_with_proton(
                        &pfx_dir,
                        &pdir,
                        &sc_root,
                        b.app_id.as_deref(),
                        &installer,
                    );
                }
            }
        }

        if state
            .repo
            .mark_game_prefix_binding_applied(&b.game_key)
            .is_ok()
        {
            applied += 1;
        }
    }
    applied
}

pub(crate) fn load_enriched_libraries(state: &AppState) -> Vec<StorageLibraryDto> {
    let mounts = read_proc_mounts();
    let sys_block = Path::new("/sys/block");
    state
        .repo
        .list_storage_libraries()
        .unwrap_or_default()
        .into_iter()
        .map(|rec| inspect_library_status(&rec, &mounts, sys_block))
        .collect()
}

/// Retorna o `library_id` cujo `root_path` corresponde ao prefixo mais longo de `path`.
pub fn match_library_id_for_path(path: &Path, libraries: &[StorageLibraryDto]) -> Option<String> {
    let target = canonical_or_raw(path);
    let mut best: Option<(usize, String)> = None;
    for lib in libraries {
        let lib_root = canonical_or_raw(Path::new(&lib.root_path));
        if target.starts_with(&lib_root) {
            let depth = lib_root.as_os_str().len();
            if best.as_ref().is_none_or(|(best_len, _)| depth > *best_len) {
                best = Some((depth, lib.id.clone()));
            }
        }
    }
    best.map(|(_, id)| id)
}

fn collect_game_library_hints(
    state: &AppState,
    steam_roots: &[PathBuf],
    libraries: &[StorageLibraryDto],
) -> Vec<GameLibraryHintDto> {
    let mut hints: Vec<GameLibraryHintDto> = Vec::new();
    let mut seen: BTreeSet<(String, String)> = BTreeSet::new();

    let mut push_hint = |game_name: String, app_id: Option<String>, install_path: String, lib_id: Option<String>| {
        let clean_name = game_name.trim().to_string();
        let clean_path = install_path.trim().to_string();
        if clean_name.is_empty() || clean_path.is_empty() {
            return;
        }
        let clean_app_id = app_id.map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
        let resolved_lib_id = lib_id
            .filter(|s| !s.trim().is_empty())
            .or_else(|| match_library_id_for_path(Path::new(&clean_path), libraries));
        let key = (
            clean_app_id.clone().unwrap_or_default(),
            slugify(&clean_name),
        );
        if let Some(existing_idx) = hints.iter().position(|h| {
            (h.app_id.as_deref().unwrap_or(""), slugify(&h.game_name))
                == (key.0.as_str(), key.1.clone())
        }) {
            if hints[existing_idx].library_id.is_none() && resolved_lib_id.is_some() {
                hints[existing_idx].library_id = resolved_lib_id;
                hints[existing_idx].install_path = clean_path;
            }
            return;
        }
        if seen.insert(key) {
            hints.push(GameLibraryHintDto {
                game_name: clean_name,
                app_id: clean_app_id,
                install_path: clean_path,
                library_id: resolved_lib_id,
            });
        }
    };

    // 1. Jogos detectados nas MemCardLibraries (já trazem library_id direto)
    if let Ok(detected) = state.repo.list_detected_library_games(None) {
        for g in detected {
            let folder_path = g.folder_path;
            let library_id = g.library_id;
            if let Some(lud_title) = g.ludusavi_title.filter(|t| !t.trim().is_empty()) {
                push_hint(lud_title, None, folder_path.clone(), Some(library_id.clone()));
            }
            push_hint(g.folder_name, None, folder_path, Some(library_id));
        }
    }

    // 2. Atalhos Steam (shortcuts.vdf)
    for root in steam_roots {
        let userdata = root.join("userdata");
        let Ok(entries) = fs::read_dir(&userdata) else {
            continue;
        };
        for entry in entries.flatten() {
            let sc = entry.path().join("config/shortcuts.vdf");
            if !sc.is_file() {
                continue;
            }
            if let Ok(shortcuts) = parse_shortcuts_file(&sc) {
                for s in shortcuts {
                    let install = if !s.exe.trim().is_empty() {
                        s.exe
                    } else {
                        s.start_dir
                    };
                    push_hint(s.name, Some(s.app_id), install, None);
                }
            }
        }
    }

    // 3. Jogos registrados no memcard-pc-sync/config.json com exe_path
    let cfg_path = default_pc_agent_config_path();
    if let Ok(raw) = fs::read_to_string(&cfg_path) {
        if let Ok(doc) = serde_json::from_str::<Value>(&raw) {
            if let Some(games) = doc.get("games").and_then(Value::as_array) {
                for g in games {
                    let Some(exe) = g.get("exe_path").and_then(Value::as_str) else {
                        continue;
                    };
                    if exe.trim().is_empty() {
                        continue;
                    }
                    let name = g.get("name").and_then(Value::as_str).unwrap_or("");
                    let app_id = g
                        .get("app_id")
                        .and_then(Value::as_str)
                        .map(str::to_string);
                    push_hint(name.to_string(), app_id, exe.to_string(), None);
                }
            }
        }
    }

    hints
}

fn validate_proton_tool_id(raw: Option<&str>) -> AppResult<Option<String>> {
    let Some(trimmed) = raw.map(str::trim).filter(|s| !s.is_empty()) else {
        return Ok(None);
    };
    if trimmed
        .chars()
        .any(|c| c.is_control() || c == '"' || c == '\n' || c == '\r')
    {
        return Err(DomainError::Validation(
            "Identificador de versão do Proton inválido.".to_string(),
        ));
    }
    Ok(Some(trimmed.to_string()))
}

fn set_game_proton_tool_with(
    repo: &dyn AppRepository,
    input: ProtonToolSetInputDto,
    steam_roots: &[PathBuf],
    pc_sync_config_path: Option<&Path>,
    steam_open: bool,
) -> AppResult<ProtonToolSetResultDto> {
    let clean_name = input.game_name.trim();
    if clean_name.is_empty() {
        return Err(DomainError::Validation(
            "Nome do jogo é obrigatório.".to_string(),
        ));
    }
    let normalized_tool = validate_proton_tool_id(input.proton_tool.as_deref())?;

    let (resolved_app_id, _) = resolve_game_steam_context(
        clean_name,
        input.app_id.as_deref(),
        steam_roots,
        pc_sync_config_path,
    );
    let Some(app_id) = resolved_app_id else {
        return Err(DomainError::Validation(
            "Não foi possível localizar o AppID Steam deste jogo para alterar o Proton."
                .to_string(),
        ));
    };

    // Procura binding existente pela chave exata ou pelo app_id para nunca perder modo/prefixo.
    let game_key = make_game_key(&input.launcher, clean_name);
    let existing = repo.get_game_prefix_binding(&game_key)?.or_else(|| {
        repo.list_game_prefix_bindings()
            .unwrap_or_default()
            .into_iter()
            .find(|b| b.app_id.as_deref() == Some(app_id.as_str()))
    });

    let mut warnings = Vec::new();
    if let Some(ref tool_id) = normalized_tool {
        let tools = list_installed_proton_tools(steam_roots);
        if let Some(found) = tools.iter().find(|t| t.id == *tool_id) {
            if !found.healthy {
                warnings.push(format!(
                    "A ferramenta '{}' apresentou alerta de saúde ({}).",
                    found.display_name,
                    found.health_reason.as_deref().unwrap_or("verifique a instalação")
                ));
            }
        }
    }

    let binding = GamePrefixBindingRecord {
        game_key: existing
            .as_ref()
            .map(|b| b.game_key.clone())
            .unwrap_or(game_key),
        game_name: existing
            .as_ref()
            .map(|b| b.game_name.clone())
            .unwrap_or_else(|| clean_name.to_string()),
        launcher: existing
            .as_ref()
            .map(|b| b.launcher.clone())
            .unwrap_or_else(|| input.launcher.clone()),
        app_id: Some(app_id.clone()),
        mode: existing
            .as_ref()
            .map(|b| b.mode.clone())
            .unwrap_or_else(|| "steam_auto".to_string()),
        prefix_path: existing.as_ref().and_then(|b| b.prefix_path.clone()),
        library_id: existing.as_ref().and_then(|b| b.library_id.clone()),
        proton_tool: normalized_tool.clone(),
        pending_apply: steam_open,
        updated_at: Utc::now().to_rfc3339(),
    };

    let mut applied_immediately = false;
    if !steam_open {
        for root in steam_roots {
            let cfg_vdf = root.join("config/config.vdf");
            if !cfg_vdf.is_file() {
                continue;
            }
            if let Err(err) =
                set_compat_tool_mapping_in_config_vdf(&cfg_vdf, &app_id, normalized_tool.as_deref())
            {
                warnings.push(format!("config.vdf: {err}"));
            }
        }
        applied_immediately = true;
    }

    repo.upsert_game_prefix_binding(&binding)?;

    Ok(ProtonToolSetResultDto {
        binding,
        applied_immediately,
        queued_for_steam_close: steam_open,
        effective_proton_tool: normalized_tool,
        warnings,
    })
}

/// Atualiza exclusivamente o `CompatToolMapping` (versão do Proton) sem tocar em prefixos ou saves.
pub fn set_game_proton_tool_sync(
    state: &AppState,
    input: ProtonToolSetInputDto,
) -> AppResult<ProtonToolSetResultDto> {
    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    let cfg_path = default_pc_agent_config_path();
    set_game_proton_tool_with(
        state.repo.as_ref(),
        input,
        &steam_roots,
        Some(&cfg_path),
        is_steam_running(),
    )
}

pub fn build_prefix_hub_snapshot(state: &AppState) -> AppResult<PrefixHubSnapshotDto> {
    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    let libraries = load_enriched_libraries(state);
    let bindings = state.repo.list_game_prefix_bindings()?;
    let mounts = read_proc_mounts();
    let home = home_dir();

    let (prefixes, proton_tools) = discover_all_prefixes(
        &steam_roots,
        &libraries,
        &bindings,
        &mounts,
        &home,
        Some(&state.prefix_size_cache),
    );
    let game_library_hints = collect_game_library_hints(state, &steam_roots, &libraries);
    let health_report = inspect_steam_proton_health(&steam_roots);
    let pending_apply_count = bindings.iter().filter(|b| b.pending_apply).count();

    Ok(PrefixHubSnapshotDto {
        prefixes,
        proton_tools,
        libraries,
        bindings,
        steam_running: is_steam_running(),
        pending_apply_count,
        health_report,
        game_library_hints,
    })
}

pub fn compute_and_cache_prefix_sizes(
    state: &AppState,
    paths: Option<&[String]>,
) -> AppResult<Vec<PrefixSizeDto>> {
    let target_paths: Vec<PathBuf> = match paths {
        Some(list) if !list.is_empty() => list.iter().map(PathBuf::from).collect(),
        _ => build_prefix_hub_snapshot(state)?
            .prefixes
            .into_iter()
            .map(|p| PathBuf::from(p.path))
            .collect(),
    };

    let mut out = Vec::with_capacity(target_paths.len());
    let now = Instant::now();
    for p in target_paths {
        let size = dir_size_bytes(&p);
        let canon = canonical_or_raw(&p);
        if let Ok(mut guard) = state.prefix_size_cache.write() {
            guard.insert(canon, (size, now));
        }
        out.push(PrefixSizeDto {
            path: p.to_string_lossy().into_owned(),
            size_bytes: size,
        });
    }
    Ok(out)
}

pub fn create_prefix_command(
    state: &AppState,
    input: PrefixCreateInputDto,
) -> AppResult<PrefixEntryDto> {
    let record = state
        .repo
        .get_storage_library(&input.library_id)?
        .ok_or_else(|| DomainError::NotFound("Biblioteca não encontrada.".to_string()))?;
    let mounts = read_proc_mounts();
    let sys_block = Path::new("/sys/block");
    let (_slug, prefix_path, _pfx_path, _created) =
        provision_isolated_prefix(&record, &input.name, &mounts, sys_block)?;

    let libraries = load_enriched_libraries(state);
    let paths = AgentConfigPaths::from_env();
    let extra = vec![prefix_path.to_string_lossy().into_owned()];
    let _ = sync_ludusavi_with_extra_prefixes(&libraries, &extra, &paths.ludusavi_config);

    if let Some(ref gname) = input.bind_game_name.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        let launcher = input
            .bind_launcher
            .as_deref()
            .unwrap_or("steam")
            .to_string();
        let binding = GamePrefixBindingRecord {
            game_key: make_game_key(&launcher, gname),
            game_name: (*gname).to_string(),
            launcher,
            app_id: input.bind_app_id.clone(),
            mode: "isolated_library".to_string(),
            prefix_path: Some(prefix_path.to_string_lossy().into_owned()),
            library_id: Some(record.id.clone()),
            proton_tool: input.proton_tool.clone(),
            pending_apply: is_steam_running(),
            updated_at: Utc::now().to_rfc3339(),
        };
        if !binding.pending_apply {
            let det = detect_steam_env(&[]);
            let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
            let sc_files = discover_steam_vdf_files("shortcuts.vdf", None);
            let lc_files = discover_steam_vdf_files("localconfig.vdf", None);
            let _ = apply_binding_to_steam_files(&binding, &steam_roots, &sc_files, &lc_files);
        }
        state.repo.upsert_game_prefix_binding(&binding)?;
        let _ = update_pc_sync_preferred_prefix(
            &default_pc_agent_config_path(),
            gname,
            Some(&prefix_path.to_string_lossy()),
        );
    }

    let snapshot = build_prefix_hub_snapshot(state)?;
    let canon_target = canonical_or_raw(&prefix_path);
    snapshot
        .prefixes
        .into_iter()
        .find(|p| canonical_or_raw(Path::new(&p.path)) == canon_target)
        .ok_or_else(|| DomainError::Unexpected("Prefixo criado, mas não localizado após recarga.".to_string()))
}

pub fn assign_game_prefix_sync(
    state: &AppState,
    input: PrefixAssignInputDto,
) -> AppResult<PrefixAssignResultDto> {
    let clean_name = input.game_name.trim();
    if clean_name.is_empty() {
        return Err(DomainError::Validation("Nome do jogo é obrigatório.".to_string()));
    }
    let game_key = make_game_key(&input.launcher, clean_name);
    let previous_binding = state.repo.get_game_prefix_binding(&game_key)?;
    let mounts = read_proc_mounts();
    let sys_block = Path::new("/sys/block");
    let safety_root = default_pc_agent_state_dir().join("safety");
    let mut warnings = Vec::new();
    let det_ctx = detect_steam_env(&[]);
    let steam_roots_ctx: Vec<PathBuf> = det_ctx.steam_roots.into_iter().map(PathBuf::from).collect();
    let pc_cfg_path = default_pc_agent_config_path();
    let (resolved_app_id, _game_dir) = resolve_game_steam_context(
        clean_name,
        input.app_id.as_deref().or_else(|| previous_binding.as_ref().and_then(|b| b.app_id.as_deref())),
        &steam_roots_ctx,
        Some(&pc_cfg_path),
    );

    // Determina prefixo anterior para eventual cópia de runtime/saves
    let old_prefix_path: Option<PathBuf> = previous_binding
        .as_ref()
        .and_then(|b| b.prefix_path.as_deref())
        .map(PathBuf::from)
        .or_else(|| {
            let aid = resolved_app_id.as_deref()?;
            for lib in discover_steam_libraries(&steam_roots_ctx) {
                let candidate = lib.join("steamapps/compatdata").join(aid);
                if candidate.is_dir() {
                    return Some(candidate);
                }
            }
            None
        });

    let (resolved_mode, resolved_prefix_path, resolved_library_id) = match input.mode.as_str() {
        "steam_auto" => ("steam_auto".to_string(), None, None),
        "isolated_library" => {
            let lib_id = input.target_library_id.as_deref().ok_or_else(|| {
                DomainError::Validation("Selecione a biblioteca de destino.".to_string())
            })?;
            let lib = state
                .repo
                .get_storage_library(lib_id)?
                .ok_or_else(|| DomainError::NotFound("Biblioteca selecionada não encontrada.".to_string()))?;
            let label_for_slug = input
                .custom_slug
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or(clean_name);
            let (_slug, pfx_root, _pfx_inner, _created) =
                provision_isolated_prefix(&lib, label_for_slug, &mounts, sys_block)?;
            (
                "isolated_library".to_string(),
                Some(pfx_root),
                Some(lib.id),
            )
        }
        "shared_existing" => {
            let raw = input.target_prefix_path.as_deref().ok_or_else(|| {
                DomainError::Validation("Selecione um prefixo existente ou pasta.".to_string())
            })?;
            let p = PathBuf::from(raw.trim());
            if !p.is_dir() {
                return Err(DomainError::NotFound(format!(
                    "Prefixo selecionado não existe: {}",
                    p.display()
                )));
            }
            if let Some(m) = find_best_mount(&p, &mounts) {
                if !supports_linux_prefixes(&m.filesystem) {
                    return Err(DomainError::Validation(format!(
                        "O filesystem '{}' não suporta prefixos Proton/Wine.",
                        m.filesystem
                    )));
                }
            }
            ("shared_existing".to_string(), Some(p), None)
        }
        "cloned" => {
            let src = input
                .source_prefix_path
                .as_deref()
                .map(PathBuf::from)
                .or_else(|| old_prefix_path.clone())
                .ok_or_else(|| {
                    DomainError::Validation("Selecione o prefixo de origem para clonar.".to_string())
                })?;
            let lib_id = input.target_library_id.as_deref().ok_or_else(|| {
                DomainError::Validation("Selecione a biblioteca de destino para o clone.".to_string())
            })?;
            let lib = state
                .repo
                .get_storage_library(lib_id)?
                .ok_or_else(|| DomainError::NotFound("Biblioteca de destino não encontrada.".to_string()))?;
            let label_for_slug = input
                .custom_slug
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or(clean_name);
            let (_slug, pfx_root, _pfx_inner) =
                clone_prefix_to_library(&src, &lib, label_for_slug, &mounts, sys_block)?;
            (
                "isolated_library".to_string(),
                Some(pfx_root),
                Some(lib.id),
            )
        }
        other => {
            return Err(DomainError::Validation(format!(
                "Modo de prefixo inválido: {other}"
            )));
        }
    };

    // Migração segura de runtime + saves quando solicitado
    let mut copied_save_files = 0usize;
    let mut backup_dir: Option<PathBuf> = None;
    let mut cloned_base_for_isolated = false;

    if input.mode == "isolated_library" {
        if let (Some(ref old_p), Some(ref new_p)) = (&old_prefix_path, &resolved_prefix_path) {
            let target_uninitialized = !new_p.join("pfx/system.reg").is_file();
            if target_uninitialized && canonical_or_raw(old_p) != canonical_or_raw(new_p) {
                if input.save_strategy == "copy_with_backup" {
                    // Backup explícito dos saves antes de clonar a base completa (DLLs, VC++, registro + saves)
                    let (files_count, bdir) =
                        migrate_prefix_saves(old_p, new_p, &safety_root, &slugify(clean_name))?;
                    copied_save_files = files_count;
                    backup_dir = bdir;
                    if copy_prefix_runtime_base_into(old_p, new_p, true)? {
                        cloned_base_for_isolated = true;
                    }
                } else if copy_prefix_runtime_base_into(old_p, new_p, false)? {
                    // Preserva VC++/DirectX/registro sem misturar saves indesejados
                    cloned_base_for_isolated = true;
                }
            }
        }
    }

    if !cloned_base_for_isolated && input.save_strategy == "copy_with_backup" && input.mode != "cloned" {
        if let (Some(ref old_p), Some(ref new_p)) = (&old_prefix_path, &resolved_prefix_path) {
            if canonical_or_raw(old_p) != canonical_or_raw(new_p) {
                let (copied, bdir) =
                    migrate_prefix_saves(old_p, new_p, &safety_root, &slugify(clean_name))?;
                copied_save_files = copied;
                backup_dir = bdir;
            }
        }
    }

    let steam_open = is_steam_running();
    let pending_apply = steam_open;
    let binding = GamePrefixBindingRecord {
        game_key,
        game_name: clean_name.to_string(),
        launcher: input.launcher.clone(),
        app_id: resolved_app_id,
        mode: resolved_mode,
        prefix_path: resolved_prefix_path
            .as_ref()
            .map(|p| p.to_string_lossy().into_owned()),
        library_id: resolved_library_id,
        proton_tool: input.proton_tool.clone(),
        pending_apply,
        updated_at: Utc::now().to_rfc3339(),
    };

    let mut applied_immediately = false;
    if !steam_open {
        let det = detect_steam_env(&[]);
        let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
        let sc_files = discover_steam_vdf_files("shortcuts.vdf", None);
        let lc_files = discover_steam_vdf_files("localconfig.vdf", None);
        let (_touched, w) =
            apply_binding_to_steam_files(&binding, &steam_roots, &sc_files, &lc_files);
        warnings.extend(w);
        applied_immediately = true;
    }

    state.repo.upsert_game_prefix_binding(&binding)?;

    // Sincroniza Ludusavi e pc-save-sync/config.json
    let libraries = load_enriched_libraries(state);
    let paths = AgentConfigPaths::from_env();
    let extra_vec: Vec<String> = binding.prefix_path.iter().cloned().collect();
    let ludusavi_updated =
        sync_ludusavi_with_extra_prefixes(&libraries, &extra_vec, &paths.ludusavi_config)
            .map(|(updated, _, _)| updated)
            .unwrap_or(false);

    let pc_sync_config_updated = update_pc_sync_preferred_prefix(
        &default_pc_agent_config_path(),
        clean_name,
        binding.prefix_path.as_deref(),
    )
    .unwrap_or(false);

    Ok(PrefixAssignResultDto {
        binding,
        applied_immediately,
        queued_for_steam_close: pending_apply,
        copied_save_files,
        backup_dir: backup_dir.map(|p| p.to_string_lossy().into_owned()),
        ludusavi_updated,
        pc_sync_config_updated,
        pulled_from_server: false,
        runtime_provisioned: false,
        runtime_status: if pending_apply {
            Some("deferred".to_string())
        } else {
            None
        },
        warnings,
    })
}

pub fn clone_prefix_command(
    state: &AppState,
    input: PrefixCloneInputDto,
) -> AppResult<PrefixEntryDto> {
    let lib = state
        .repo
        .get_storage_library(&input.target_library_id)?
        .ok_or_else(|| DomainError::NotFound("Biblioteca de destino não encontrada.".to_string()))?;
    let mounts = read_proc_mounts();
    let sys_block = Path::new("/sys/block");
    let (_slug, dest_prefix, _) = clone_prefix_to_library(
        Path::new(&input.source_prefix_path),
        &lib,
        &input.new_name,
        &mounts,
        sys_block,
    )?;

    let libraries = load_enriched_libraries(state);
    let paths = AgentConfigPaths::from_env();
    let extra = vec![dest_prefix.to_string_lossy().into_owned()];
    let _ = sync_ludusavi_with_extra_prefixes(&libraries, &extra, &paths.ludusavi_config);

    let snapshot = build_prefix_hub_snapshot(state)?;
    let canon_target = canonical_or_raw(&dest_prefix);
    snapshot
        .prefixes
        .into_iter()
        .find(|p| canonical_or_raw(Path::new(&p.path)) == canon_target)
        .ok_or_else(|| DomainError::Unexpected("Clone criado, mas não localizado após recarga.".to_string()))
}

pub fn repair_prefix_command(prefix_path: &str) -> AppResult<PrefixRepairResultDto> {
    let p = PathBuf::from(prefix_path.trim());
    if is_external_read_only_path(&p, &home_dir()) {
        return Err(DomainError::Validation(
            "Prefixos de launchers externos são somente leitura e não podem ser alterados pelo MemCard.".to_string(),
        ));
    }
    let safety_root = default_pc_agent_state_dir().join("safety");
    repair_single_prefix(&p, &safety_root, false)
}

pub fn remove_prefix_command(
    state: &AppState,
    input: PrefixRemoveInputDto,
) -> AppResult<PrefixRemoveResultDto> {
    let p = PathBuf::from(input.prefix_path.trim());
    let read_only = is_external_read_only_path(&p, &home_dir());
    let safety_root = default_pc_agent_state_dir().join("safety");
    let res = remove_prefix_safe(&p, &input.action, input.acknowledge_saves, &safety_root, read_only)?;

    // Limpa bindings apontando para o prefixo removido
    let canon = canonical_or_raw(&p);
    if let Ok(bindings) = state.repo.list_game_prefix_bindings() {
        for b in bindings {
            if b.prefix_path
                .as_deref()
                .is_some_and(|bp| canonical_or_raw(Path::new(bp)) == canon)
            {
                let _ = state.repo.delete_game_prefix_binding(&b.game_key);
                let _ = update_pc_sync_preferred_prefix(
                    &default_pc_agent_config_path(),
                    &b.game_name,
                    None,
                );
            }
        }
    }
    Ok(res)
}

pub fn open_prefix_dir(prefix_path: &str) -> AppResult<()> {
    let root = Path::new(prefix_path.trim());
    if !root.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Pasta do prefixo não encontrada: {}",
            root.display()
        )));
    }
    let target = resolve_drive_c_dir(root).unwrap_or_else(|| root.to_path_buf());
    let mut cmd = std::process::Command::new("xdg-open");
    cmd.arg(&target)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    cmd.spawn().map_err(|err| {
        DomainError::Unexpected(format!(
            "Não foi possível abrir o gerenciador de arquivos ({}): {err}",
            target.display()
        ))
    })?;
    Ok(())
}

/// Remove bindings duplicados/obsoletos por chave canônica (mantendo o prefixo existente/nome limpo)
/// e ressincroniza as entradas `# memcard-managed` do Ludusavi se algo for removido.
pub fn cleanup_stale_duplicate_prefix_bindings_with(
    repo: &dyn AppRepository,
    ludusavi_config_path: &Path,
) -> usize {
    let Ok(bindings) = repo.list_game_prefix_bindings() else {
        return 0;
    };
    if bindings.len() <= 1 {
        return 0;
    }

    let mut groups: BTreeMap<String, Vec<&GamePrefixBindingRecord>> = BTreeMap::new();
    for b in &bindings {
        let canon = crate::domain::game_name::canonical_game_key(&b.game_name);
        if !canon.is_empty() {
            groups.entry(canon).or_default().push(b);
        }
    }

    let score = |b: &GamePrefixBindingRecord| -> (i64, String) {
        let mut s = 0i64;
        if b.prefix_path
            .as_deref()
            .is_some_and(|p| !p.trim().is_empty() && Path::new(p.trim()).is_dir())
        {
            s += 2000;
        }
        if !b.game_name.trim().is_empty()
            && !crate::domain::game_name::has_release_noise(&b.game_name)
        {
            s += 1000;
        }
        (s, b.updated_at.clone())
    };

    let mut removed = 0usize;
    for (_canon, mut group) in groups {
        if group.len() <= 1 {
            continue;
        }
        group.sort_by(|a, b| score(b).cmp(&score(a)));
        for loser in &group[1..] {
            let prefix_exists = loser
                .prefix_path
                .as_deref()
                .is_some_and(|p| !p.trim().is_empty() && Path::new(p.trim()).is_dir());
            let noisy = crate::domain::game_name::has_release_noise(&loser.game_name);
            if !prefix_exists || noisy {
                if repo.delete_game_prefix_binding(&loser.game_key).is_ok() {
                    removed += 1;
                }
            }
        }
    }

    if removed > 0 {
        let mounts = read_proc_mounts();
        let libraries: Vec<StorageLibraryDto> = repo
            .list_storage_libraries()
            .unwrap_or_default()
            .into_iter()
            .map(|lib| inspect_library_status(&lib, &mounts, Path::new("/sys/block")))
            .collect();
        let extra_prefixes: Vec<String> = repo
            .list_game_prefix_bindings()
            .unwrap_or_default()
            .into_iter()
            .filter_map(|b| b.prefix_path)
            .collect();
        let _ = sync_ludusavi_with_extra_prefixes(&libraries, &extra_prefixes, ludusavi_config_path);
    }

    removed
}

pub fn cleanup_stale_duplicate_prefix_bindings(state: &AppState) -> usize {
    cleanup_stale_duplicate_prefix_bindings_with(
        state.repo.as_ref(),
        &AgentConfigPaths::from_env().ludusavi_config,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::models::{DiskKind, StorageLibraryRecord, StorageLibrarySubdirsDto};

    #[test]
    fn discovers_healthy_and_corrupted_proton_tools() {
        let tmp = tempfile::tempdir().unwrap();
        let steam_root = tmp.path().join("Steam");

        let ok_dir = steam_root.join("steamapps/common/Proton - Experimental");
        fs::create_dir_all(ok_dir.join("files/share/default_pfx/drive_c/windows/system32")).unwrap();
        fs::write(ok_dir.join("proton"), "#!/bin/sh\n").unwrap();
        fs::write(
            ok_dir.join("files/share/default_pfx/drive_c/windows/system32/kernel32.dll"),
            vec![1u8; 32],
        )
        .unwrap();
        fs::write(
            ok_dir.join("files/share/default_pfx/drive_c/windows/system32/ntdll.dll"),
            vec![1u8; 32],
        )
        .unwrap();

        let bad_dir = steam_root.join("compatibilitytools.d/Custom-Broken");
        fs::create_dir_all(bad_dir.join("files/share/default_pfx/drive_c/windows/system32")).unwrap();
        fs::write(bad_dir.join("proton"), "#!/bin/sh\n").unwrap();
        fs::write(
            bad_dir.join("files/share/default_pfx/drive_c/windows/system32/kernel32.dll"),
            b"",
        )
        .unwrap();

        let tools = list_installed_proton_tools(&[steam_root]);
        assert_eq!(tools.len(), 2);
        let ok = tools.iter().find(|t| t.id == "proton_experimental").unwrap();
        assert!(ok.healthy);
        assert!(ok.is_default_recommended);
        let bad = tools.iter().find(|t| t.id == "Custom-Broken").unwrap();
        assert!(!bad.healthy);
        assert!(bad.health_reason.is_some());
    }

    #[test]
    fn detects_heroic_flatpak_custom_prefix() {
        let home = tempfile::tempdir().unwrap();
        let config = home.path().join(".var/app/com.heroicgameslauncher.hgl/config/heroic/GamesConfig");
        let prefix = home.path().join("Custom Prefix");
        fs::create_dir_all(&config).unwrap();
        fs::create_dir_all(&prefix).unwrap();
        fs::write(
            config.join("nile-test.json"),
            serde_json::json!({"nile-test":{"winePrefix":prefix}, "version":"v0"}).to_string(),
        ).unwrap();
        let found = parse_external_heroic_prefixes(home.path());
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].1, prefix);
    }

    #[test]
    fn discovers_prefixes_orphans_and_read_only_external_prefixes() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let steam_root = home.join(".local/share/Steam");
        let lib_root = tmp.path().join("MemCardLibrary");

        // MemCardLibrary prefix
        let mc_pfx = lib_root.join("prefixes/sample-isolated/pfx/drive_c/users/steamuser/Documents");
        fs::create_dir_all(&mc_pfx).unwrap();
        fs::write(mc_pfx.join("save.dat"), b"abc").unwrap();

        // Steam orphan compatdata
        let orphan_pfx = steam_root.join("steamapps/compatdata/987654/pfx/drive_c/windows/system32");
        fs::create_dir_all(&orphan_pfx).unwrap();
        fs::write(orphan_pfx.join("kernel32.dll"), vec![1u8; 16]).unwrap();
        fs::write(orphan_pfx.join("ntdll.dll"), vec![1u8; 16]).unwrap();

        // External Heroic prefix (read-only)
        let heroic_pfx = home.join("Games/Heroic/Prefixes/TestExt");
        fs::create_dir_all(heroic_pfx.join("drive_c")).unwrap();

        let libs = vec![StorageLibraryDto {
            id: "lib-1".into(),
            label: "Test SSD".into(),
            root_path: lib_root.to_string_lossy().into_owned(),
            mount_point: None,
            filesystem: Some("ext4".into()),
            disk_kind: DiskKind::Ssd,
            status: LibraryStatus::Online,
            is_default: true,
            subdirs: StorageLibrarySubdirsDto::default(),
            total_bytes: None,
            free_bytes: None,
            used_pct: None,
            supports_linux_prefixes: true,
            low_space_warning: false,
            issues: vec![],
            created_at: "".into(),
            updated_at: "".into(),
            last_scanned_at: None,
        }];

        let (entries, _) = discover_all_prefixes(
            &[steam_root],
            &libs,
            &[],
            &[],
            &home,
            None,
        );

        let mc = entries.iter().find(|e| e.origin == "memcard_library").unwrap();
        assert_eq!(mc.save_file_count, 1);
        assert!(mc.is_orphan);
        assert!(!mc.read_only);

        let steam = entries.iter().find(|e| e.origin == "steam_compatdata").unwrap();
        assert!(steam.is_orphan);
        assert_eq!(steam.health, "healthy");

        let ext = entries.iter().find(|e| e.origin == "heroic").unwrap();
        assert!(ext.read_only);
        assert!(!ext.is_orphan);
    }

    #[test]
    fn compatdata_zero_is_protected_and_bindings_dedupe_symmetrically() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let steam_root = home.join(".local/share/Steam");
        let c0 = steam_root.join("steamapps/compatdata/0/pfx");
        fs::create_dir_all(&c0).unwrap();

        let lib_root = tmp.path().join("MemCardLibrary");
        let shared = lib_root.join("prefixes/shared-pfx/pfx");
        fs::create_dir_all(&shared).unwrap();
        fs::write(steam_root.join("steamapps/appmanifest_555.acf"), "\"AppState\"\n{\n\t\"name\"\t\t\"LEGO® Harry Potter\"\n}\n").unwrap();
        let sc_dir = steam_root.join("userdata/1/config");
        fs::create_dir_all(&sc_dir).unwrap();
        let lo = format!("STEAM_COMPAT_DATA_PATH=\"{}\" %command%", lib_root.join("prefixes/shared-pfx").display());
        let sc_vdf = format!(
            "\"UserLocalConfigStore\"\n{{\n\t\"Software\"\n\t{{\n\t\t\"Valve\"\n\t\t{{\n\t\t\t\"Steam\"\n\t\t\t{{\n\t\t\t\t\"apps\"\n\t\t\t\t{{\n\t\t\t\t\t\"555\"\n\t\t\t\t\t{{\n\t\t\t\t\t\t\"LaunchOptions\"\t\t\"{}\"\n\t\t\t\t\t}}\n\t\t\t\t}}\n\t\t\t}}\n\t\t}}\n\t}}\n}}\n",
            lo.replace('"', "\\\"")
        );
        fs::write(sc_dir.join("localconfig.vdf"), sc_vdf).unwrap();

        let libs = vec![StorageLibraryDto {
            id: "lib-1".into(),
            label: "SSD".into(),
            root_path: lib_root.to_string_lossy().into_owned(),
            mount_point: None,
            filesystem: Some("ext4".into()),
            disk_kind: DiskKind::Ssd,
            is_default: true,
            status: LibraryStatus::Online,
            supports_linux_prefixes: true,
            total_bytes: None,
            free_bytes: None,
            used_pct: None,
            low_space_warning: false,
            subdirs: StorageLibrarySubdirsDto {
                pc_games: true,
                recomps: true,
                prefixes: true,
                roms: false,
                staging: true,
            },
            issues: Vec::new(),
            created_at: "".into(),
            updated_at: "".into(),
            last_scanned_at: None,
        }];
        let bindings = vec![GamePrefixBindingRecord {
            game_key: "steam:lego-harry-potter".into(),
            game_name: "LEGO® Harry Potter".into(),
            launcher: "steam".into(),
            app_id: None,
            prefix_path: Some(lib_root.join("prefixes/shared-pfx").to_string_lossy().into_owned()),
            library_id: Some("lib-1".into()),
            mode: "isolated_library".into(),
            proton_tool: None,
            pending_apply: false,
            updated_at: "".into(),
        }];

        let (entries, _) = discover_all_prefixes(
            &[steam_root],
            &libs,
            &bindings,
            &[],
            &home,
            None,
        );

        let g0 = entries.iter().find(|e| e.name.contains("compatdata/0")).unwrap();
        assert!(g0.read_only);
        assert!(!g0.is_orphan);
        assert_eq!(g0.origin_label, "Sistema · Steam");

        let sp = entries.iter().find(|e| e.origin == "memcard_library").unwrap();
        assert_eq!(sp.linked_games.len(), 1);
        assert_eq!(sp.linked_games[0].game_name, "LEGO® Harry Potter");
    }

    #[test]
    fn migrate_saves_copies_with_backup_and_preserves_old_prefix() {
        let tmp = tempfile::tempdir().unwrap();
        let old_p = tmp.path().join("old");
        let new_p = tmp.path().join("new");
        let safety = tmp.path().join("safety");

        let old_save = old_p.join("pfx/drive_c/users/steamuser/Saved Games/slot1.sav");
        fs::create_dir_all(old_save.parent().unwrap()).unwrap();
        fs::write(&old_save, b"progress-data").unwrap();
        fs::create_dir_all(new_p.join("pfx")).unwrap();

        let (copied, bdir) = migrate_prefix_saves(&old_p, &new_p, &safety, "test-game").unwrap();
        assert_eq!(copied, 1);
        assert!(bdir.unwrap().is_dir());
        assert!(old_save.is_file());
        assert_eq!(
            fs::read(new_p.join("pfx/drive_c/users/steamuser/Saved Games/slot1.sav")).unwrap(),
            b"progress-data"
        );
    }

    #[test]
    fn clone_prefix_blocks_ntfs_and_remove_guards_saves_and_quarantines() {
        let tmp = tempfile::tempdir().unwrap();
        let src = tmp.path().join("src");
        let save = src.join("pfx/drive_c/users/steamuser/Documents/data.sav");
        fs::create_dir_all(save.parent().unwrap()).unwrap();
        fs::write(&save, b"save123").unwrap();

        let ntfs_mounts = vec![MountEntry {
            device: "/dev/sdb1".into(),
            mount_point: tmp.path().to_string_lossy().into_owned(),
            filesystem: "ntfs3".into(),
            options: "rw".into(),
        }];
        let rec = StorageLibraryRecord {
            id: "lib-ntfs".into(),
            label: "NTFS Disk".into(),
            root_path: tmp.path().join("MemCardLibrary").to_string_lossy().into_owned(),
            mount_point: Some(tmp.path().to_string_lossy().into_owned()),
            filesystem: Some("ntfs3".into()),
            disk_kind: DiskKind::Hdd,
            is_default: false,
            subdirs: StorageLibrarySubdirsDto::default(),
            created_at: "".into(),
            updated_at: "".into(),
            last_scanned_at: None,
        };
        fs::create_dir_all(&rec.root_path).unwrap();
        assert!(clone_prefix_to_library(&src, &rec, "Cloned", &ntfs_mounts, tmp.path()).is_err());

        // Guarda de saves em remove_prefix_safe
        let safety = tmp.path().join("safety");
        assert!(remove_prefix_safe(&src, "quarantine", false, &safety, false).is_err());
        let res = remove_prefix_safe(&src, "quarantine", true, &safety, false).unwrap();
        assert_eq!(res.backed_up_files, 1);
        assert!(PathBuf::from(res.quarantine_path.unwrap()).is_dir());
        assert!(!src.exists());
    }

    #[test]
    fn update_localconfig_compat_data_path_preserves_wrapper_and_creates_backup() {
        let tmp = tempfile::tempdir().unwrap();
        let lc = tmp.path().join("localconfig.vdf");
        fs::write(
            &lc,
            "\"UserLocalConfigStore\"\n{\n\t\"Software\"\n\t{\n\t\t\"Valve\"\n\t\t{\n\t\t\t\"Steam\"\n\t\t\t{\n\t\t\t\t\"apps\"\n\t\t\t\t{\n\t\t\t\t\t\"12345\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"LaunchOptions\"\t\t\"MANGOHUD=1 \\\"/bin/memcard-pc-sync\\\" --game \\\"Demo\\\" --wrap -- %command%\"\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n",
        )
        .unwrap();

        let changed =
            update_localconfig_compat_data_path(&lc, "12345", Some("/mnt/ssd/prefixes/demo"))
                .unwrap();
        assert!(changed);
        assert!(tmp.path().join("localconfig.vdf.memcard.bak").is_file());
        let text = fs::read_to_string(&lc).unwrap();
        assert!(text.contains(r#"STEAM_COMPAT_DATA_PATH=\"/mnt/ssd/prefixes/demo\""#));
        assert!(text.contains("memcard-pc-sync"));
        assert!(text.contains("MANGOHUD=1"));

        let cleared = update_localconfig_compat_data_path(&lc, "12345", None).unwrap();
        assert!(cleared);
        let text_after = fs::read_to_string(&lc).unwrap();
        assert!(!text_after.contains("STEAM_COMPAT_DATA_PATH="));
        assert!(text_after.contains("memcard-pc-sync"));
    }

    #[test]
    fn copy_prefix_runtime_base_preserves_registry_and_optionally_skips_users() {
        let tmp = tempfile::tempdir().unwrap();
        let old_pfx = tmp.path().join("old");
        let new_with_users = tmp.path().join("new_with_users");
        let new_no_users = tmp.path().join("new_no_users");

        fs::create_dir_all(old_pfx.join("pfx/drive_c/windows/system32")).unwrap();
        fs::create_dir_all(old_pfx.join("pfx/drive_c/users/steamuser/Documents")).unwrap();
        fs::write(old_pfx.join("pfx/system.reg"), "WINE REGISTRY").unwrap();
        fs::write(old_pfx.join("pfx/drive_c/windows/system32/vcruntime140_1.dll"), b"dll").unwrap();
        fs::write(old_pfx.join("pfx/drive_c/users/steamuser/Documents/save.dat"), b"save").unwrap();

        assert!(copy_prefix_runtime_base_into(&old_pfx, &new_with_users, true).unwrap());
        assert!(new_with_users.join("pfx/system.reg").is_file());
        assert!(new_with_users.join("pfx/drive_c/windows/system32/vcruntime140_1.dll").is_file());
        assert!(new_with_users.join("pfx/drive_c/users/steamuser/Documents/save.dat").is_file());

        assert!(copy_prefix_runtime_base_into(&old_pfx, &new_no_users, false).unwrap());
        assert!(new_no_users.join("pfx/system.reg").is_file());
        assert!(new_no_users.join("pfx/drive_c/windows/system32/vcruntime140_1.dll").is_file());
        assert!(!new_no_users.join("pfx/drive_c/users/steamuser/Documents/save.dat").exists());
    }

    #[test]
    fn resolve_game_steam_context_finds_app_id_and_dir_from_appmanifest() {
        let tmp = tempfile::tempdir().unwrap();
        let steam_root = tmp.path().join("Steam");
        let game_dir = steam_root.join("steamapps/common/Sample Game");
        fs::create_dir_all(&game_dir).unwrap();
        fs::write(
            steam_root.join("steamapps/appmanifest_777888.acf"),
            "\"AppState\"\n{\n\t\"appid\"\t\t\"777888\"\n\t\"name\"\t\t\"Sample Game\"\n\t\"installdir\"\t\t\"Sample Game\"\n}\n",
        )
        .unwrap();

        let (aid, gdir) = resolve_game_steam_context("Sample Game", None, &[steam_root], None);
        assert_eq!(aid.as_deref(), Some("777888"));
        assert_eq!(gdir, Some(game_dir));
    }

    #[test]
    fn match_library_id_for_path_picks_longest_matching_library() {
        let make_lib = |id: &str, root: &str| StorageLibraryDto {
            id: id.into(),
            label: id.into(),
            root_path: root.into(),
            mount_point: Some("/".into()),
            filesystem: Some("ext4".into()),
            disk_kind: crate::domain::models::DiskKind::Ssd,
            status: LibraryStatus::Online,
            is_default: false,
            subdirs: crate::domain::models::StorageLibrarySubdirsDto::default(),
            total_bytes: None,
            free_bytes: None,
            used_pct: None,
            supports_linux_prefixes: true,
            low_space_warning: false,
            issues: vec![],
            created_at: "2026-12-27T00:00:00Z".into(),
            updated_at: "2026-12-27T00:00:00Z".into(),
            last_scanned_at: None,
        };
        let libs = vec![
            make_lib("home", "/home/u/MemCardLibrary"),
            make_lib("hd500", "/home/u/hd500/MemCardLibrary"),
        ];
        assert_eq!(
            match_library_id_for_path(
                Path::new("/home/u/MemCardLibrary/pc-games/Silksong/Silksong.exe"),
                &libs
            )
            .as_deref(),
            Some("home")
        );
        assert_eq!(
            match_library_id_for_path(
                Path::new("/home/u/hd500/MemCardLibrary/pc-games/Batman/Batman.exe"),
                &libs
            )
            .as_deref(),
            Some("hd500")
        );
        assert_eq!(
            match_library_id_for_path(Path::new("/home/u/MemCardLibrary2/Other/game.exe"), &libs),
            None
        );
    }

    #[test]
    fn set_game_proton_tool_updates_only_compat_mapping_and_preserves_binding() {
        let tmp = tempfile::tempdir().unwrap();
        let steam_root = tmp.path().join("Steam");
        let cfg_vdf = steam_root.join("config/config.vdf");
        fs::create_dir_all(cfg_vdf.parent().unwrap()).unwrap();
        fs::write(
            &cfg_vdf,
            "\"InstallConfigStore\"\n{\n\t\"Software\"\n\t{\n\t\t\"Valve\"\n\t\t{\n\t\t\t\"Steam\"\n\t\t\t{\n\t\t\t\t\"CompatToolMapping\"\n\t\t\t\t{\n\t\t\t\t\t\"2219794449\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"name\"\t\t\"proton_experimental\"\n\t\t\t\t\t\t\"config\"\t\t\"\"\n\t\t\t\t\t\t\"priority\"\t\t\"250\"\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n",
        )
        .unwrap();

        let repo = crate::infrastructure::db::sqlite_repo::SqliteRepository::open_in_memory().unwrap();
        repo.upsert_game_prefix_binding(&GamePrefixBindingRecord {
                game_key: make_game_key("steam", "LEGO Batman"),
                game_name: "LEGO Batman".into(),
                launcher: "steam".into(),
                app_id: Some("2219794449".into()),
                mode: "isolated_library".into(),
                prefix_path: Some("/mnt/ssd/prefixes/lego-batman".into()),
                library_id: Some("lib-ssd".into()),
                proton_tool: Some("proton_experimental".into()),
                pending_apply: false,
                updated_at: Utc::now().to_rfc3339(),
            })
            .unwrap();

        let res = set_game_proton_tool_with(
            &repo,
            ProtonToolSetInputDto {
                game_name: "LEGO Batman".into(),
                launcher: "steam".into(),
                app_id: Some("2219794449".into()),
                proton_tool: Some("proton_11".into()),
                close_steam_first: false,
            },
            &[steam_root.clone()],
            None,
            false,
        )
        .unwrap();
        assert!(res.applied_immediately);
        assert!(!res.queued_for_steam_close);
        assert_eq!(res.binding.mode, "isolated_library");
        assert_eq!(
            res.binding.prefix_path.as_deref(),
            Some("/mnt/ssd/prefixes/lego-batman")
        );
        assert_eq!(res.binding.library_id.as_deref(), Some("lib-ssd"));
        assert_eq!(res.binding.proton_tool.as_deref(), Some("proton_11"));
        assert!(fs::read_to_string(&cfg_vdf).unwrap().contains("proton_11"));

        let cleared = set_game_proton_tool_with(
            &repo,
            ProtonToolSetInputDto {
                game_name: "LEGO Batman".into(),
                launcher: "steam".into(),
                app_id: Some("2219794449".into()),
                proton_tool: None,
                close_steam_first: false,
            },
            &[steam_root],
            None,
            false,
        )
        .unwrap();
        assert_eq!(cleared.binding.proton_tool, None);
        assert_eq!(cleared.binding.mode, "isolated_library");
        assert_eq!(
            cleared.binding.prefix_path.as_deref(),
            Some("/mnt/ssd/prefixes/lego-batman")
        );
        assert!(!fs::read_to_string(&cfg_vdf).unwrap().contains("proton_11"));
    }

    #[test]
    fn cleanup_stale_duplicate_prefix_bindings_removes_noisy_missing_and_syncs_ludusavi() {
        let dir = tempfile::tempdir().unwrap();
        let db_path = dir.path().join("memcard.db");
        let repo = crate::infrastructure::db::sqlite_repo::SqliteRepository::open(&db_path).unwrap();

        let valid_pfx = dir.path().join("prefixes/ultrakill");
        fs::create_dir_all(valid_pfx.join("pfx")).unwrap();
        let missing_pfx = dir.path().join("prefixes/ultrakill-steamrip-com");

        repo.upsert_game_prefix_binding(&GamePrefixBindingRecord {
            game_key: "steam::ultrakill steamrip com".into(),
            game_name: "ULTRAKILL SteamRIP com".into(),
            launcher: "steam".into(),
            app_id: Some("3400058245".into()),
            mode: "isolated_library".into(),
            prefix_path: Some(missing_pfx.to_string_lossy().into_owned()),
            library_id: None,
            proton_tool: Some("proton_experimental".into()),
            pending_apply: false,
            updated_at: "2026-12-28T10:00:00Z".into(),
        })
        .unwrap();
        repo.upsert_game_prefix_binding(&GamePrefixBindingRecord {
            game_key: "steam::ultrakill".into(),
            game_name: "ULTRAKILL".into(),
            launcher: "steam".into(),
            app_id: Some("2288937755".into()),
            mode: "isolated_library".into(),
            prefix_path: Some(valid_pfx.to_string_lossy().into_owned()),
            library_id: None,
            proton_tool: Some("proton_experimental".into()),
            pending_apply: false,
            updated_at: "2026-12-28T10:05:00Z".into(),
        })
        .unwrap();

        let lud_cfg = dir.path().join("config.yaml");
        fs::write(
            &lud_cfg,
            format!(
                "roots:\n  - path: '{}' # memcard-managed\n    store: otherWine\n  - path: '{}' # memcard-managed\n    store: otherWine\n",
                missing_pfx.join("pfx").to_string_lossy(),
                valid_pfx.join("pfx").to_string_lossy(),
            ),
        )
        .unwrap();

        let removed = cleanup_stale_duplicate_prefix_bindings_with(&repo, &lud_cfg);
        assert_eq!(removed, 1);

        let left = repo.list_game_prefix_bindings().unwrap();
        assert_eq!(left.len(), 1);
        assert_eq!(left[0].game_key, "steam::ultrakill");

        let lud_text = fs::read_to_string(&lud_cfg).unwrap();
        assert!(!lud_text.contains("ultrakill-steamrip-com"));
        assert!(lud_text.contains("prefixes/ultrakill/pfx"));
    }
}
