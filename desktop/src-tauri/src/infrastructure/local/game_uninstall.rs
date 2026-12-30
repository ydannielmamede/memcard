use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde_json::Value;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::game_name::canonical_game_key;
use crate::domain::models::{
    GameUninstallInputDto, GameUninstallInspectDto, GameUninstallResultDto,
    PrefixRemoveInputDto, RemovedLibraryGameDto, StorageLibraryRecord,
};
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_config_path, is_steam_running, remove_game_from_pc_agent_config,
    sanitize_std_command,
};
use crate::infrastructure::local::prefixes::{build_prefix_hub_snapshot, remove_prefix_command};
use crate::infrastructure::local::srm::{
    clean_orphan_desktop_launchers, detect_steam_env, extract_managed_app_id,
    is_managed_desktop_content,
};
use crate::infrastructure::local::vdf::{
    parse_shortcuts_file, remove_shortcut_from_vdf, ShortcutEntry,
};

const MAX_DIR_SIZE_ENTRIES: usize = 50_000;

fn parse_xdg_desktop_dir_from_content(content: &str, home: &Path) -> Option<PathBuf> {
    for line in content.lines() {
        let trimmed = line.trim();
        if trimmed.starts_with('#') {
            continue;
        }
        let Some(rest) = trimmed.strip_prefix("XDG_DESKTOP_DIR=") else {
            continue;
        };
        let raw = rest.trim().trim_matches('"').trim_matches('\'').trim();
        if raw.is_empty() {
            continue;
        }
        if let Some(sub) = raw.strip_prefix("$HOME/") {
            if !sub.trim().is_empty() {
                return Some(home.join(sub.trim()));
            }
        } else if raw == "$HOME" {
            return Some(home.to_path_buf());
        } else if let Some(sub) = raw.strip_prefix("~/") {
            if !sub.trim().is_empty() {
                return Some(home.join(sub.trim()));
            }
        } else {
            let p = PathBuf::from(raw);
            if p.is_absolute() {
                return Some(p);
            }
        }
    }
    None
}

fn default_desktop_dirs() -> Vec<PathBuf> {
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/"));
    let data_home = std::env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home.join(".local/share"));
    let config_home = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home.join(".config"));

    let mut dirs = vec![data_home.join("applications")];
    if let Some(env_desk) = std::env::var_os("XDG_DESKTOP_DIR").filter(|v| !v.is_empty()) {
        dirs.push(PathBuf::from(env_desk));
    }
    if let Ok(user_dirs) = fs::read_to_string(config_home.join("user-dirs.dirs")) {
        if let Some(parsed) = parse_xdg_desktop_dir_from_content(&user_dirs, &home) {
            dirs.push(parsed);
        }
    }
    for fallback in ["Desktop", "Área de Trabalho"] {
        let p = home.join(fallback);
        if p.is_dir() {
            dirs.push(p);
        }
    }

    let mut seen = BTreeSet::new();
    let mut out = Vec::new();
    for d in dirs {
        if seen.insert(d.clone()) {
            out.push(d);
        }
    }
    out
}

fn clean_path_str(raw: &str) -> String {
    raw.trim().trim_matches('"').trim().to_string()
}

/// Se `target` estiver dentro de `<lib.root_path>/{pc-games,recomps}/<folder>`,
/// retorna `(library_label, folder_path)` garantindo `depth >= 1` abaixo do subdir.
fn match_library_game_folder(
    target: &Path,
    online_libs: &[StorageLibraryRecord],
) -> Option<(String, PathBuf)> {
    for lib in online_libs {
        let root = Path::new(&lib.root_path);
        for (enabled, subdir) in [
            (lib.subdirs.pc_games, "pc-games"),
            (lib.subdirs.recomps, "recomps"),
        ] {
            if !enabled {
                continue;
            }
            let base = root.join(subdir);
            if !base.is_dir() {
                continue;
            }
            let Ok(rel) = target.strip_prefix(&base) else {
                continue;
            };
            let mut comps = rel.components();
            let Some(Component::Normal(first)) = comps.next() else {
                continue;
            };
            let folder_name = first.to_string_lossy();
            if folder_name.is_empty() || folder_name.starts_with('.') {
                continue;
            }
            return Some((lib.label.clone(), base.join(first)));
        }
    }
    None
}

/// Verifica se `folder` é estritamente uma subpasta de jogo dentro de alguma biblioteca online (`{pc-games,recomps}/<nome>`).
pub(crate) fn is_safe_library_game_folder(folder: &Path, libs: &[StorageLibraryRecord]) -> bool {
    if folder
        .components()
        .any(|c| matches!(c, Component::ParentDir))
    {
        return false;
    }
    for lib in libs {
        let root = Path::new(&lib.root_path);
        if !root.is_dir() {
            continue;
        }
        for (enabled, subdir) in [
            (lib.subdirs.pc_games, "pc-games"),
            (lib.subdirs.recomps, "recomps"),
        ] {
            if !enabled {
                continue;
            }
            let base = root.join(subdir);
            if !base.is_dir() {
                continue;
            }
            let Ok(base_canon) = fs::canonicalize(&base) else {
                continue;
            };
            let Ok(folder_canon) = fs::canonicalize(folder) else {
                continue;
            };
            if let Ok(rel) = folder_canon.strip_prefix(&base_canon) {
                let mut comps = rel.components();
                if let Some(Component::Normal(first)) = comps.next() {
                    if !first.to_string_lossy().starts_with('.') {
                        return true;
                    }
                }
            }
        }
    }
    false
}

fn compute_dir_size_bounded(root: &Path) -> u64 {
    if !root.is_dir() {
        return 0;
    }
    let mut total: u64 = 0;
    let mut seen: usize = 0;
    let mut stack = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            seen += 1;
            if seen > MAX_DIR_SIZE_ENTRIES {
                return total;
            }
            let Ok(meta) = entry.metadata() else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_file() {
                total = total.saturating_add(meta.len());
            } else if meta.is_dir() {
                stack.push(entry.path());
            }
        }
    }
    total
}

fn value_to_app_id(v: &Value) -> Option<String> {
    if let Some(s) = v.as_str() {
        let t = s.trim();
        if !t.is_empty() && t != "0" {
            return Some(t.to_string());
        }
    } else if let Some(n) = v.as_u64() {
        if n > 0 {
            return Some(n.to_string());
        }
    } else if let Some(n) = v.as_i64() {
        if n > 0 {
            return Some(n.to_string());
        }
    }
    None
}

fn load_pc_config_games(config_path: &Path) -> Vec<(String, Option<String>, Option<String>)> {
    let Ok(raw) = fs::read_to_string(config_path) else {
        return Vec::new();
    };
    let Ok(root) = serde_json::from_str::<Value>(&raw) else {
        return Vec::new();
    };
    let Some(arr) = root.get("games").and_then(Value::as_array) else {
        return Vec::new();
    };
    arr.iter()
        .filter_map(|g| {
            let name = g.get("name")?.as_str()?.trim().to_string();
            if name.is_empty() {
                return None;
            }
            let app_id = g
                .get("app_id")
                .and_then(value_to_app_id)
                .or_else(|| {
                    g.get("app_ids")
                        .and_then(Value::as_array)
                        .and_then(|ids| ids.iter().find_map(value_to_app_id))
                });
            let exe = g
                .get("exe_path")
                .and_then(Value::as_str)
                .map(clean_path_str)
                .filter(|s| !s.is_empty());
            Some((name, app_id, exe))
        })
        .collect()
}

fn extract_desktop_name(content: &str) -> Option<String> {
    let mut in_entry = false;
    for line in content.lines() {
        let trimmed = line.trim();
        if trimmed.starts_with('[') && trimmed.ends_with(']') {
            in_entry = trimmed == "[Desktop Entry]";
            continue;
        }
        if !in_entry {
            continue;
        }
        if let Some(rest) = trimmed.strip_prefix("Name=") {
            let name = rest.trim();
            if !name.is_empty() {
                return Some(name.to_string());
            }
        }
    }
    None
}

fn desktop_matches_game(content: &str, app_id: Option<&str>, game_name: &str) -> bool {
    if !is_managed_desktop_content(content) {
        return false;
    }
    if let Some(want_id) = app_id.map(str::trim).filter(|s| !s.is_empty()) {
        if extract_managed_app_id(content).as_deref() == Some(want_id) {
            return true;
        }
    }
    let clean_game = game_name.trim();
    if clean_game.is_empty() {
        return false;
    }
    let want_canon = canonical_game_key(clean_game);
    if let Some(desktop_name) = extract_desktop_name(content) {
        if desktop_name.eq_ignore_ascii_case(clean_game) {
            return true;
        }
        if !want_canon.is_empty() && canonical_game_key(&desktop_name) == want_canon {
            return true;
        }
    }
    false
}

fn has_managed_desktop_for_game(app_id: Option<&str>, game_name: &str, dirs: &[PathBuf]) -> bool {
    for dir in dirs {
        let Ok(entries) = fs::read_dir(dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|s| s.to_str()) != Some("desktop") {
                continue;
            }
            let Ok(content) = fs::read_to_string(&path) else {
                continue;
            };
            if desktop_matches_game(&content, app_id, game_name) {
                return true;
            }
        }
    }
    false
}

fn remove_managed_desktop_for_game(
    app_id: Option<&str>,
    game_name: &str,
    dirs: &[PathBuf],
) -> usize {
    let mut removed = 0usize;
    for dir in dirs {
        let Ok(entries) = fs::read_dir(dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|s| s.to_str()) != Some("desktop") {
                continue;
            }
            let Ok(content) = fs::read_to_string(&path) else {
                continue;
            };
            if desktop_matches_game(&content, app_id, game_name) && fs::remove_file(&path).is_ok() {
                removed += 1;
            }
        }
    }
    removed
}

fn collect_all_shortcuts(shortcut_files: &[PathBuf]) -> Vec<ShortcutEntry> {
    let mut out = Vec::new();
    for file in shortcut_files {
        if let Ok(entries) = parse_shortcuts_file(file) {
            out.extend(entries);
        }
    }
    out
}

fn lookup_prefix_for_game(
    state: &AppState,
    game_name: &str,
    app_id: Option<&str>,
) -> (Option<String>, Option<u64>) {
    let want_canon = canonical_game_key(game_name);
    let want_id = app_id.map(str::trim).filter(|s| !s.is_empty());

    if let Ok(snap) = build_prefix_hub_snapshot(state) {
        for pfx in snap.prefixes {
            let matched = pfx.linked_games.iter().any(|lg| {
                if let Some(id) = want_id {
                    if lg.app_id.as_deref() == Some(id) {
                        return true;
                    }
                }
                lg.game_name.eq_ignore_ascii_case(game_name)
                    || (!want_canon.is_empty()
                        && canonical_game_key(&lg.game_name) == want_canon)
            });
            if matched {
                return (Some(pfx.path), pfx.size_bytes);
            }
        }
    }
    if let Ok(bindings) = state.repo.list_game_prefix_bindings() {
        for b in bindings {
            let matched = want_id
                .is_some_and(|id| b.app_id.as_deref() == Some(id))
                || b.game_name.eq_ignore_ascii_case(game_name)
                || (!want_canon.is_empty() && canonical_game_key(&b.game_name) == want_canon);
            if matched {
                if let Some(p) = b.prefix_path {
                    return (Some(p), None);
                }
            }
        }
    }
    (None, None)
}

/// Core testável para listar jogos cujas pastas em bibliotecas **online** (`pc-games/` ou `recomps/`) foram apagadas.
pub(crate) fn list_removed_library_games_from_sources(
    libs: &[StorageLibraryRecord],
    shortcuts: &[ShortcutEntry],
    pc_games: &[(String, Option<String>, Option<String>)],
    desktop_dirs: &[PathBuf],
    prefix_lookup: impl Fn(&str, Option<&str>) -> (Option<String>, Option<u64>),
) -> Vec<RemovedLibraryGameDto> {
    let online_libs: Vec<StorageLibraryRecord> = libs
        .iter()
        .filter(|lib| {
            let root = Path::new(&lib.root_path);
            root.is_dir()
                && ((lib.subdirs.pc_games && root.join("pc-games").is_dir())
                    || (lib.subdirs.recomps && root.join("recomps").is_dir()))
        })
        .cloned()
        .collect();
    if online_libs.is_empty() {
        return Vec::new();
    }

    let mut pc_by_key: BTreeMap<String, (String, Option<String>, Option<String>)> = BTreeMap::new();
    for g in pc_games {
        let key = canonical_game_key(&g.0);
        if !key.is_empty() {
            pc_by_key.entry(key).or_insert_with(|| g.clone());
        }
    }

    let mut found: BTreeMap<String, RemovedLibraryGameDto> = BTreeMap::new();

    for sc in shortcuts {
        let exe_clean = clean_path_str(&sc.exe);
        let sd_clean = clean_path_str(&sc.start_dir);
        let candidate_path = if !sd_clean.is_empty() {
            PathBuf::from(&sd_clean)
        } else if !exe_clean.is_empty() {
            PathBuf::from(&exe_clean)
        } else {
            continue;
        };
        let Some((lib_label, folder_path)) =
            match_library_game_folder(&candidate_path, &online_libs)
        else {
            continue;
        };
        if folder_path.exists() {
            continue;
        }
        let key = canonical_game_key(&sc.name);
        if key.is_empty() {
            continue;
        }
        let app_id_opt = if sc.app_id.trim().is_empty() {
            None
        } else {
            Some(sc.app_id.trim().to_string())
        };
        let has_desktop = has_managed_desktop_for_game(app_id_opt.as_deref(), &sc.name, desktop_dirs);
        let (prefix_path, prefix_size_bytes) = prefix_lookup(&sc.name, app_id_opt.as_deref());
        let in_pc_config = pc_by_key.contains_key(&key);

        found.insert(
            key,
            RemovedLibraryGameDto {
                game_name: sc.name.clone(),
                app_id: app_id_opt,
                exe_path: if exe_clean.is_empty() {
                    None
                } else {
                    Some(exe_clean)
                },
                folder_path: folder_path.to_string_lossy().into_owned(),
                library_label: lib_label,
                has_steam_shortcut: true,
                has_desktop_launcher: has_desktop,
                prefix_path,
                prefix_size_bytes,
                in_pc_config,
            },
        );
    }

    for (name, app_id, exe_opt) in pc_games {
        let key = canonical_game_key(name);
        if key.is_empty() || found.contains_key(&key) {
            continue;
        }
        let Some(ref exe_str) = exe_opt else {
            continue;
        };
        let Some((lib_label, folder_path)) =
            match_library_game_folder(Path::new(exe_str), &online_libs)
        else {
            continue;
        };
        if folder_path.exists() {
            continue;
        }
        let has_desktop = has_managed_desktop_for_game(app_id.as_deref(), name, desktop_dirs);
        let (prefix_path, prefix_size_bytes) = prefix_lookup(name, app_id.as_deref());
        found.insert(
            key,
            RemovedLibraryGameDto {
                game_name: name.clone(),
                app_id: app_id.clone(),
                exe_path: Some(exe_str.clone()),
                folder_path: folder_path.to_string_lossy().into_owned(),
                library_label: lib_label,
                has_steam_shortcut: false,
                has_desktop_launcher: has_desktop,
                prefix_path,
                prefix_size_bytes,
                in_pc_config: true,
            },
        );
    }

    found.into_values().collect()
}

pub fn list_removed_library_games(state: &AppState) -> AppResult<Vec<RemovedLibraryGameDto>> {
    let libs = state.repo.list_storage_libraries().unwrap_or_default();
    let det = detect_steam_env(&[]);
    let sc_paths: Vec<PathBuf> = det.shortcuts_files.into_iter().map(PathBuf::from).collect();
    let shortcuts = collect_all_shortcuts(&sc_paths);
    let pc_games = load_pc_config_games(&default_pc_agent_config_path());
    let desk_dirs = default_desktop_dirs();
    Ok(list_removed_library_games_from_sources(
        &libs,
        &shortcuts,
        &pc_games,
        &desk_dirs,
        |name, app_id| lookup_prefix_for_game(state, name, app_id),
    ))
}

pub fn inspect_game_for_uninstall(
    state: &AppState,
    game_name: &str,
    app_id_hint: Option<&str>,
) -> AppResult<GameUninstallInspectDto> {
    let clean_name = game_name.trim();
    if clean_name.is_empty() {
        return Err(DomainError::Validation("Nome do jogo inválido.".into()));
    }
    let want_canon = canonical_game_key(clean_name);
    let want_id = app_id_hint.map(str::trim).filter(|s| !s.is_empty());

    let libs = state.repo.list_storage_libraries().unwrap_or_default();
    let online_libs: Vec<StorageLibraryRecord> = libs
        .iter()
        .filter(|lib| Path::new(&lib.root_path).is_dir())
        .cloned()
        .collect();
    let det = detect_steam_env(&[]);
    let sc_paths: Vec<PathBuf> = det.shortcuts_files.into_iter().map(PathBuf::from).collect();
    let shortcuts = collect_all_shortcuts(&sc_paths);
    let pc_games = load_pc_config_games(&default_pc_agent_config_path());

    let matched_sc = shortcuts.iter().find(|sc| {
        if let Some(id) = want_id {
            if sc.app_id.trim() == id {
                return true;
            }
        }
        sc.name.trim().eq_ignore_ascii_case(clean_name)
            || (!want_canon.is_empty() && canonical_game_key(&sc.name) == want_canon)
    });

    let matched_pc = pc_games.iter().find(|(n, id, _)| {
        if let Some(wid) = want_id {
            if id.as_deref() == Some(wid) {
                return true;
            }
        }
        n.eq_ignore_ascii_case(clean_name)
            || (!want_canon.is_empty() && canonical_game_key(n) == want_canon)
    });

    let resolved_app_id = want_id
        .map(ToOwned::to_owned)
        .or_else(|| matched_sc.map(|s| s.app_id.trim().to_string()).filter(|s| !s.is_empty()))
        .or_else(|| matched_pc.and_then(|p| p.1.clone()));

    let mut folder_path: Option<PathBuf> = None;
    for candidate in [
        matched_sc.map(|s| clean_path_str(&s.start_dir)),
        matched_sc.map(|s| clean_path_str(&s.exe)),
        matched_pc.and_then(|p| p.2.clone()),
    ]
    .into_iter()
    .flatten()
    {
        if candidate.is_empty() {
            continue;
        }
        if let Some((_, fp)) = match_library_game_folder(Path::new(&candidate), &online_libs) {
            folder_path = Some(fp);
            break;
        }
    }

    if folder_path.is_none() && !want_canon.is_empty() {
        'scan: for lib in &online_libs {
            let root = Path::new(&lib.root_path);
            for (enabled, subdir) in [
                (lib.subdirs.pc_games, "pc-games"),
                (lib.subdirs.recomps, "recomps"),
            ] {
                if !enabled {
                    continue;
                }
                let base = root.join(subdir);
                let Ok(entries) = fs::read_dir(&base) else {
                    continue;
                };
                for entry in entries.flatten() {
                    let path = entry.path();
                    if !path.is_dir() {
                        continue;
                    }
                    let dir_name = entry.file_name().to_string_lossy().into_owned();
                    if dir_name.starts_with('.') {
                        continue;
                    }
                    if canonical_game_key(&dir_name) == want_canon {
                        folder_path = Some(path);
                        break 'scan;
                    }
                }
            }
        }
    }

    let folder_exists = folder_path.as_ref().is_some_and(|p| p.is_dir());
    let folder_size_bytes = if folder_exists {
        folder_path
            .as_deref()
            .map(compute_dir_size_bounded)
            .unwrap_or(0)
    } else {
        0
    };

    let desk_dirs = default_desktop_dirs();
    let has_desktop_launcher =
        has_managed_desktop_for_game(resolved_app_id.as_deref(), clean_name, &desk_dirs);
    let (prefix_path, prefix_size_bytes) =
        lookup_prefix_for_game(state, clean_name, resolved_app_id.as_deref());

    Ok(GameUninstallInspectDto {
        game_name: clean_name.to_string(),
        folder_path: folder_path.map(|p| p.to_string_lossy().into_owned()),
        folder_exists,
        folder_size_bytes,
        app_id: resolved_app_id,
        has_steam_shortcut: matched_sc.is_some(),
        has_desktop_launcher,
        prefix_path,
        prefix_size_bytes,
        in_pc_config: matched_pc.is_some(),
        steam_running: is_steam_running(),
    })
}

fn shutdown_steam_for_uninstall() -> bool {
    if !is_steam_running() {
        return true;
    }
    let mut cmd = std::process::Command::new("steam");
    cmd.arg("-shutdown")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    let _ = cmd.spawn();
    for _ in 0..30 {
        if !is_steam_running() {
            std::thread::sleep(Duration::from_millis(800));
            return true;
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    !is_steam_running()
}

pub fn uninstall_game_from_pc(
    state: &AppState,
    input: GameUninstallInputDto,
) -> AppResult<GameUninstallResultDto> {
    let info = inspect_game_for_uninstall(state, &input.game_name, input.app_id.as_deref())?;
    let libs = state.repo.list_storage_libraries().unwrap_or_default();

    let mut folder_deleted = false;
    let mut bytes_freed = 0u64;
    let mut shortcuts_removed = 0usize;
    let mut desktop_launchers_removed = 0usize;
    let mut prefix_quarantined = false;
    let mut pc_config_removed = false;
    let mut warnings = Vec::new();

    // 1. Apaga pasta do jogo se existir e estiver estritamente dentro de <biblioteca>/{pc-games,recomps}/<jogo>
    if input.delete_game_folder && info.folder_exists {
        if let Some(ref fp_str) = info.folder_path {
            let fp = Path::new(fp_str);
            if !is_safe_library_game_folder(fp, &libs) {
                return Err(DomainError::Validation(format!(
                    "Recusado por segurança: '{}' não é uma pasta de jogo dentro de pc-games/ ou recomps/.",
                    fp.display()
                )));
            }
            let size = info.folder_size_bytes;
            fs::remove_dir_all(fp).map_err(|err| {
                DomainError::Unexpected(format!("Falha ao remover pasta {}: {err}", fp.display()))
            })?;
            folder_deleted = true;
            bytes_freed = size;
        }
    }

    // 2. Remove atalho Non-Steam da Steam (shortcuts.vdf)
    if input.remove_steam_shortcut {
        if let Some(ref app_id) = info.app_id {
            let mut steam_closed = !is_steam_running();
            if !steam_closed && input.close_steam_first {
                steam_closed = shutdown_steam_for_uninstall();
            }
            if !steam_closed {
                warnings.push(
                    "Steam está aberta: feche a Steam para concluir a remoção do atalho em shortcuts.vdf."
                        .to_string(),
                );
            } else {
                let det = detect_steam_env(&[]);
                for sc_file in det.shortcuts_files {
                    match remove_shortcut_from_vdf(Path::new(&sc_file), app_id) {
                        Ok(true) => shortcuts_removed += 1,
                        Ok(false) => {}
                        Err(err) => warnings.push(format!("Falha ao atualizar {sc_file}: {err}")),
                    }
                }
            }
        }
    }

    // 3. Remove atalhos .desktop gerenciados
    if input.remove_desktop_launchers {
        let desk_dirs = default_desktop_dirs();
        desktop_launchers_removed +=
            remove_managed_desktop_for_game(info.app_id.as_deref(), &info.game_name, &desk_dirs);
        if shortcuts_removed > 0 {
            let det = detect_steam_env(&[]);
            let sc_paths: Vec<PathBuf> =
                det.shortcuts_files.into_iter().map(PathBuf::from).collect();
            let active_ids: BTreeSet<String> = collect_all_shortcuts(&sc_paths)
                .into_iter()
                .map(|s| s.app_id)
                .collect();
            for dir in &desk_dirs {
                desktop_launchers_removed += clean_orphan_desktop_launchers(dir, &active_ids);
            }
        }
    }

    // 4. Move prefixo Proton para quarentena (recuperável)
    if input.quarantine_prefix {
        if let Some(ref pfx) = info.prefix_path {
            match remove_prefix_command(
                state,
                PrefixRemoveInputDto {
                    prefix_path: pfx.clone(),
                    action: "quarantine".to_string(),
                    acknowledge_saves: true,
                },
            ) {
                Ok(_) => prefix_quarantined = true,
                Err(err) => {
                    warnings.push(format!("Não foi possível quarentenar o prefixo: {err}"));
                }
            }
        }
    }

    // 5. Remove entrada do monitoramento local (config.json)
    if input.remove_from_pc_config {
        match remove_game_from_pc_agent_config(&default_pc_agent_config_path(), &info.game_name) {
            Ok(removed) => pc_config_removed = removed,
            Err(err) => warnings.push(format!("Falha ao limpar config.json: {err}")),
        }
    }

    Ok(GameUninstallResultDto {
        game_name: info.game_name,
        folder_deleted,
        bytes_freed,
        shortcuts_removed,
        desktop_launchers_removed,
        prefix_quarantined,
        pc_config_removed,
        warnings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::models::StorageLibrarySubdirsDto;

    fn make_lib(root: &Path, label: &str) -> StorageLibraryRecord {
        StorageLibraryRecord {
            id: "lib-1".into(),
            label: label.into(),
            root_path: root.to_string_lossy().into_owned(),
            mount_point: None,
            filesystem: Some("ext4".into()),
            disk_kind: crate::domain::models::DiskKind::Ssd,
            is_default: true,
            subdirs: StorageLibrarySubdirsDto {
                pc_games: true,
                recomps: true,
                prefixes: true,
                roms: false,
                staging: false,
            },
            created_at: "2026-12-29T00:00:00Z".into(),
            updated_at: "2026-12-29T00:00:00Z".into(),
            last_scanned_at: None,
        }
    }

    #[test]
    fn detects_removed_folder_only_in_online_library() {
        let dir = tempfile::tempdir().unwrap();
        let online_root = dir.path().join("OnlineLib");
        fs::create_dir_all(online_root.join("pc-games/ExistingGame")).unwrap();

        let offline_root = dir.path().join("OfflineLib");
        let desk_dir = dir.path().join("applications");
        fs::create_dir_all(&desk_dir).unwrap();
        fs::write(
            desk_dir.join("memcard-srm-111.desktop"),
            "[Desktop Entry]\nName=DeletedGame\nX-MemCard-Managed=true\nX-MemCard-AppId=111\n",
        )
        .unwrap();

        let libs = vec![
            make_lib(&online_root, "Online"),
            make_lib(&offline_root, "Offline"),
        ];
        let shortcuts = vec![
            ShortcutEntry {
                app_id: "111".into(),
                raw_app_id: "111".into(),
                name: "DeletedGame".into(),
                exe: online_root.join("pc-games/DeletedGame/Game.exe").to_string_lossy().into_owned(),
                start_dir: online_root.join("pc-games/DeletedGame").to_string_lossy().into_owned(),
                icon: String::new(),
                launch_options: String::new(),
            },
            ShortcutEntry {
                app_id: "222".into(),
                raw_app_id: "222".into(),
                name: "ExistingGame".into(),
                exe: online_root.join("pc-games/ExistingGame/Game.exe").to_string_lossy().into_owned(),
                start_dir: online_root.join("pc-games/ExistingGame").to_string_lossy().into_owned(),
                icon: String::new(),
                launch_options: String::new(),
            },
            ShortcutEntry {
                app_id: "333".into(),
                raw_app_id: "333".into(),
                name: "OfflineDiskGame".into(),
                exe: offline_root.join("pc-games/OfflineDiskGame/Game.exe").to_string_lossy().into_owned(),
                start_dir: offline_root.join("pc-games/OfflineDiskGame").to_string_lossy().into_owned(),
                icon: String::new(),
                launch_options: String::new(),
            },
        ];
        let pc_games = vec![(
            "DeletedGame".into(),
            Some("111".into()),
            Some(online_root.join("pc-games/DeletedGame/Game.exe").to_string_lossy().into_owned()),
        )];

        let removed = list_removed_library_games_from_sources(
            &libs,
            &shortcuts,
            &pc_games,
            &[desk_dir],
            |_, _| (Some("/tmp/pfx".into()), Some(420_000_000)),
        );
        assert_eq!(removed.len(), 1);
        assert_eq!(removed[0].game_name, "DeletedGame");
        assert!(removed[0].has_steam_shortcut);
        assert!(removed[0].has_desktop_launcher);
        assert!(removed[0].in_pc_config);
        assert_eq!(removed[0].prefix_size_bytes, Some(420_000_000));
    }

    #[test]
    fn rejects_deletion_outside_pc_games_or_recomps() {
        let dir = tempfile::tempdir().unwrap();
        let lib_root = dir.path().join("Lib");
        fs::create_dir_all(lib_root.join("pc-games/ValidGame")).unwrap();
        let outside = dir.path().join("ImportantUserFolder");
        fs::create_dir_all(&outside).unwrap();

        let libs = vec![make_lib(&lib_root, "Main")];
        assert!(is_safe_library_game_folder(&lib_root.join("pc-games/ValidGame"), &libs));
        assert!(!is_safe_library_game_folder(&lib_root.join("pc-games"), &libs));
        assert!(!is_safe_library_game_folder(&outside, &libs));
    }

    #[test]
    fn removes_managed_desktop_file_only_for_matching_app_id() {
        let dir = tempfile::tempdir().unwrap();
        let target = dir.path().join("memcard-srm-777.desktop");
        let other = dir.path().join("memcard-srm-888.desktop");
        let unmanaged = dir.path().join("custom-777.desktop");
        fs::write(&target, "[Desktop Entry]\nX-MemCard-Managed=true\nX-MemCard-AppId=777\n").unwrap();
        fs::write(&other, "[Desktop Entry]\nX-MemCard-Managed=true\nX-MemCard-AppId=888\n").unwrap();
        fs::write(&unmanaged, "[Desktop Entry]\nName=Custom\n").unwrap();

        let removed =
            remove_managed_desktop_for_game(Some("777"), "NonMatching", &[dir.path().to_path_buf()]);
        assert_eq!(removed, 1);
        assert!(!target.exists());
        assert!(other.exists());
        assert!(unmanaged.exists());
    }

    #[test]
    fn parses_xdg_desktop_dir_from_user_dirs_content() {
        let home = Path::new("/home/tester");
        let content = "# comment\nXDG_DESKTOP_DIR=\"$HOME/Área de Trabalho\"\nXDG_DOWNLOAD_DIR=\"$HOME/Downloads\"\n";
        assert_eq!(
            parse_xdg_desktop_dir_from_content(content, home),
            Some(PathBuf::from("/home/tester/Área de Trabalho"))
        );
    }

    #[test]
    fn finds_and_removes_managed_desktop_by_name_without_app_id_and_preserves_external() {
        let dir = tempfile::tempdir().unwrap();
        let managed = dir.path().join("memcard-srm-999.desktop");
        let external = dir.path().join("stardew-user.desktop");
        fs::write(
            &managed,
            "[Desktop Entry]\nName=Stardew Valley\nX-MemCard-Managed=true\n",
        )
        .unwrap();
        fs::write(
            &external,
            "[Desktop Entry]\nName=Stardew Valley\nExec=/usr/bin/stardew\n",
        )
        .unwrap();

        assert!(has_managed_desktop_for_game(
            None,
            "Stardew Valley",
            &[dir.path().to_path_buf()]
        ));
        let removed =
            remove_managed_desktop_for_game(None, "Stardew Valley", &[dir.path().to_path_buf()]);
        assert_eq!(removed, 1);
        assert!(!managed.exists());
        assert!(external.exists());
    }
}
