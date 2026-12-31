use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime};

use tauri::{AppHandle, Emitter, Runtime};

use crate::application::state::AppState;
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_config_path, default_pc_agent_state_dir, discover_all_steam_vdf_paths,
    is_steam_running, reconcile_managed_agents_and_tools, send_native_notification,
};
use crate::infrastructure::local::tray::update_tray_state;

pub const AUTOSYNC_EVENT_NAME: &str = "memcard://autosync-event";
pub const GAME_DETECTED_EVENT_NAME: &str = "memcard://game-detected";

fn quick_folder_signature(path: &Path) -> (i64, i64) {
    let Ok(meta) = fs::metadata(path) else {
        return (0, 0);
    };
    let mtime = meta
        .modified()
        .ok()
        .and_then(|t| t.duration_since(SystemTime::UNIX_EPOCH).ok())
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let mut size = 0i64;
    if let Ok(entries) = fs::read_dir(path) {
        for entry in entries.flatten().take(64) {
            if let Ok(m) = entry.metadata() {
                if m.is_file() {
                    size = size.saturating_add(m.len() as i64);
                }
            }
        }
    }
    (mtime, size)
}

/// Faz varredura leve nível 1 nas pastas `pc-games/` e `recomps/` das bibliotecas online.
/// Com `require_stability = true`, exige 2 leituras consecutivas com mesmo `(mtime, size)` para evitar falsos positivos durante cópia/extração externa.
pub fn scan_libraries_for_new_games(
    state: &AppState,
    stability_tracker: Option<&mut HashMap<String, ((i64, i64), u8)>>,
) -> Vec<crate::domain::models::DetectedLibraryGameRecord> {
    let Ok(libs) = state.repo.list_storage_libraries() else {
        return Vec::new();
    };
    if libs.is_empty() {
        return Vec::new();
    }

    let det = crate::infrastructure::local::srm::detect_steam_env(&[]);
    let mut known_paths: HashSet<String> = HashSet::new();
    for sc_file in det.shortcuts_files {
        if let Ok(entries) = crate::infrastructure::local::vdf::parse_shortcuts_file(Path::new(&sc_file)) {
            for e in entries {
                if !e.start_dir.trim().is_empty() {
                    known_paths.insert(e.start_dir.trim().trim_end_matches('/').to_lowercase());
                }
                if let Some(parent) = Path::new(&e.exe).parent() {
                    known_paths.insert(parent.to_string_lossy().trim_end_matches('/').to_lowercase());
                }
            }
        }
    }
    if let Ok(pending) = state.repo.list_pending_steam_shortcuts(Some("pending")) {
        for rec in pending {
            if let Ok(val) = serde_json::from_str::<serde_json::Value>(&rec.payload_json) {
                if let Some(sd) = val.get("start_dir").and_then(|v| v.as_str()) {
                    known_paths.insert(sd.trim().trim_end_matches('/').to_lowercase());
                }
            }
        }
    }
    let pc_cfg_path = default_pc_agent_config_path();
    if let Ok(raw) = fs::read_to_string(&pc_cfg_path) {
        if let Ok(doc) = serde_json::from_str::<serde_json::Value>(&raw) {
            if let Some(games) = doc.get("games").and_then(|v| v.as_array()) {
                for g in games {
                    if let Some(root) = g.pointer("/heroic/install_path").and_then(|v| v.as_str()) {
                        known_paths.insert(root.trim_end_matches('/').to_lowercase());
                    }
                    if let Some(exe) = g.get("exe_path").and_then(|v| v.as_str()) {
                        let clean = exe.trim().trim_matches('"').trim();
                        if !clean.is_empty() {
                            if let Some(parent) = Path::new(clean).parent() {
                                known_paths.insert(
                                    parent
                                        .to_string_lossy()
                                        .trim_end_matches('/')
                                        .to_lowercase(),
                                );
                            }
                        }
                    }
                }
            }
        }
    }

    let mut newly_detected = Vec::new();
    let mut tracker = stability_tracker;

    for lib in libs {
        let root = PathBuf::from(&lib.root_path);
        if !root.is_dir() {
            continue;
        }
        let checks = [
            (lib.subdirs.pc_games, "pc-games", "windows"),
            (lib.subdirs.recomps, "recomps", "native_recomp"),
        ];
        for (enabled, subdir, kind) in checks {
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
                let folder_name = entry.file_name().to_string_lossy().into_owned();
                if folder_name.starts_with('.') {
                    continue;
                }
                let path_str = path.to_string_lossy().into_owned();
                let path_low = path_str.trim_end_matches('/').to_lowercase();
                if known_paths.contains(&path_low) {
                    continue;
                }
                if let Ok(Some(existing)) = state.repo.get_detected_library_game_by_path(&path_str) {
                    if existing.status == "configured" || existing.status == "ignored" {
                        continue;
                    }
                    // Already recorded as detected.
                    continue;
                }

                let sig = quick_folder_signature(&path);
                if let Some(ref mut map) = tracker {
                    if let Some(entry_state) = map.get_mut(&path_str) {
                        if entry_state.0 == sig {
                            entry_state.1 = entry_state.1.saturating_add(1);
                        } else {
                            *entry_state = (sig, 0);
                        }
                        if entry_state.1 < 1 {
                            continue;
                        }
                    } else {
                        map.insert(path_str.clone(), (sig, 0));
                        continue;
                    }
                }

                let (cands, ignored_aux, _) =
                    crate::infrastructure::local::game_installer::rank_game_executables(
                        &path,
                        Some(kind),
                    );
                let Some(best) = cands.first() else {
                    continue;
                };
                let suggested_name =
                    crate::infrastructure::local::game_installer::clean_game_name_from_filename(
                        &folder_name,
                    );
                let ludusavi_title = if kind == "windows" {
                    crate::infrastructure::local::ludusavi_manifest::lookup_ludusavi_titles(
                        &suggested_name,
                        state.resource_dir().as_deref(),
                    )
                    .first()
                    .map(|m| m.title.clone())
                } else {
                    None
                };
                let now = chrono::Utc::now().to_rfc3339();
                let record = crate::domain::models::DetectedLibraryGameRecord {
                    id: uuid::Uuid::new_v4().to_string(),
                    library_id: lib.id.clone(),
                    library_label: lib.label.clone(),
                    subdir: subdir.to_string(),
                    folder_name,
                    folder_path: path_str,
                    game_kind: best.kind.clone(),
                    candidate_exe: Some(best.path.clone()),
                    candidate_score: best.score,
                    ignored_aux_count: ignored_aux as i64,
                    ludusavi_title,
                    status: "detected".to_string(),
                    folder_mtime_secs: sig.0,
                    folder_size_bytes: sig.1,
                    detected_at: now.clone(),
                    updated_at: now,
                };
                if state.repo.upsert_detected_library_game(&record).is_ok() {
                    newly_detected.push(record);
                }
            }
        }
    }
    newly_detected
}

fn file_mtime(path: &Path) -> Option<SystemTime> {
    fs::metadata(path).ok().and_then(|m| m.modified().ok())
}

fn snapshot_mtimes(config_path: &Path) -> HashMap<PathBuf, Option<SystemTime>> {
    let mut map = HashMap::new();
    map.insert(config_path.to_path_buf(), file_mtime(config_path));
    for p in discover_all_steam_vdf_paths() {
        let m = file_mtime(&p);
        map.insert(p, m);
    }
    map
}

fn collect_running_proc_names() -> (bool, HashSet<String>) {
    let mut steam_running = false;
    let mut names: HashSet<String> = HashSet::new();
    let Ok(entries) = fs::read_dir("/proc") else {
        return (false, names);
    };
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        if !name_str.bytes().all(|b| b.is_ascii_digit()) {
            continue;
        }
        let proc_dir = entry.path();
        if let Ok(comm) = fs::read_to_string(proc_dir.join("comm")) {
            let trimmed = comm.trim().to_lowercase();
            if !trimmed.is_empty() {
                if trimmed == "steam" || trimmed == "steamwebhelper" {
                    steam_running = true;
                }
                names.insert(trimmed.clone());
                // Kernel truncates /proc/<pid>/comm to 15 bytes; fall back to cmdline basename
                if trimmed.len() >= 15 {
                    if let Ok(cmdline) = fs::read(proc_dir.join("cmdline")) {
                        for arg in cmdline.split(|b| *b == 0) {
                            if arg.is_empty() {
                                continue;
                            }
                            let arg_str = String::from_utf8_lossy(arg);
                            let base = arg_str
                                .rsplit(['/', '\\'])
                                .next()
                                .unwrap_or("")
                                .trim()
                                .to_lowercase();
                            if !base.is_empty() {
                                names.insert(base);
                            }
                        }
                    }
                }
            }
        }
    }
    (steam_running, names)
}

fn find_running_game_names_from_set(
    games: &[(String, Vec<String>)],
    procs_seen: &HashSet<String>,
) -> HashSet<String> {
    let mut running = HashSet::new();
    if games.is_empty() || procs_seen.is_empty() {
        return running;
    }
    for (game_name, procs) in games {
        if procs.iter().any(|p| {
            let low = p.to_lowercase();
            procs_seen.contains(&low)
                || low.strip_suffix(".exe").is_some_and(|s| procs_seen.contains(s))
        }) {
            running.insert(game_name.clone());
        }
    }
    running
}

fn load_configured_process_names(
    config_path: &Path,
    pending_enable_names: &HashSet<String>,
) -> Vec<(String, Vec<String>)> {
    let Ok(raw) = fs::read_to_string(config_path) else {
        return Vec::new();
    };
    let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw) else {
        return Vec::new();
    };
    val.get("games")
        .and_then(|v| v.as_array())
        .map(|arr| {
            arr.iter()
                .filter_map(|g| {
                    let name = g.get("name")?.as_str()?.trim().to_string();
                    let enabled = g.get("enabled").and_then(|v| v.as_bool()).unwrap_or(true);
                    let auto_sync_disabled = g
                        .get("auto_sync_disabled")
                        .and_then(|v| v.as_bool())
                        .unwrap_or(false);
                    if !enabled || auto_sync_disabled || g.get("heroic").is_some() {
                        return None;
                    }
                    let wrapped = g.get("wrapped").and_then(|v| v.as_bool()).unwrap_or(false);
                    let pending_enable = pending_enable_names.contains(&name.to_lowercase());
                    // Wrapped games are handled deterministically by the wrapper itself,
                    // unless they are queued pending Steam close.
                    if wrapped && !pending_enable {
                        return None;
                    }
                    let procs: Vec<String> = g
                        .get("process_names")
                        .and_then(|v| v.as_array())
                        .map(|pa| {
                            pa.iter()
                                .filter_map(|x| x.as_str().map(|s| s.trim().to_string()))
                                .filter(|s| !s.is_empty())
                                .collect()
                        })
                        .unwrap_or_default();
                    if procs.is_empty() {
                        None
                    } else {
                        Some((name, procs))
                    }
                })
                .collect()
        })
        .unwrap_or_default()
}

/// Lightweight background monitor (zero save I/O, hashing, or uploads during gameplay).
/// - Reconciles Auto Sync wrappers on MemCard startup, Steam open/close, and config/VDF changes
///   while respecting per-game explicit opt-out (`auto_sync_disabled`).
/// - Watches `status.json` / `events.jsonl` mtime for live UI + tray updates.
/// - Detects unwrapped (or pending-enable) game process exit via `/proc/<pid>/comm` to trigger post-exit sync.
pub fn spawn_activity_monitor<R: Runtime>(app: AppHandle<R>, state: Arc<AppState>) {
    tauri::async_runtime::spawn(async move {
        let state_dir = default_pc_agent_state_dir();
        let status_path = state_dir.join("status.json");
        let events_path = state_dir.join("events.jsonl");
        let config_path = default_pc_agent_config_path();

        // Ensure managed agents/tools exist and heal duplicate config entries / install-dir saves before reconciliation.
        let res_dir = state.resource_dir();
        let cfg_for_dedup = config_path.clone();
        let (dedup_merged, hydrated_saves, shortcuts_removed) = tokio::task::spawn_blocking(move || {
            reconcile_managed_agents_and_tools(res_dir.as_deref());
            let merged =
                crate::infrastructure::local::pc_agent::deduplicate_pc_agent_config(&cfg_for_dedup)
                    .unwrap_or(0);
            let hydrated =
                crate::infrastructure::local::pc_agent::hydrate_install_dir_save_paths_in_config(
                    &cfg_for_dedup,
                )
                .unwrap_or(0);
            let mut sc_removed = 0usize;
            if !is_steam_running() {
                let det = crate::infrastructure::local::srm::detect_steam_env(&[]);
                for sc in det.shortcuts_files {
                    if let Ok(list) =
                        crate::infrastructure::local::vdf::deduplicate_shortcuts_in_vdf(Path::new(&sc))
                    {
                        sc_removed += list.len();
                    }
                }
            }
            (merged, hydrated, sc_removed)
        })
        .await
        .unwrap_or((0, 0, 0));
        let bindings_removed =
            crate::infrastructure::local::prefixes::cleanup_stale_duplicate_prefix_bindings(&state);
        if dedup_merged > 0 {
            state.logger.info(
                Some("pc-agent-dedup"),
                &format!("Autocura: {dedup_merged} entrada(s) duplicada(s) mesclada(s) em config.json."),
            );
        }
        if hydrated_saves > 0 {
            state.logger.info(
                Some("pc-agent-hydrate"),
                &format!("Autocura: pasta de saves detectada para {hydrated_saves} jogo(s) Non-Steam."),
            );
        }
        if shortcuts_removed > 0 || bindings_removed > 0 {
            state.logger.info(
                Some("steam-dedup"),
                &format!("Autocura: {shortcuts_removed} atalho(s) Steam e {bindings_removed} binding(s) de prefixo duplicados removidos."),
            );
        }
        if state
            .repo
            .get_settings()
            .map(|s| s.clean_orphan_desktop_launchers)
            .unwrap_or(true)
        {
            let det = crate::infrastructure::local::srm::detect_steam_env(&[]);
            let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
            let home = std::env::var_os("HOME")
                .map(PathBuf::from)
                .unwrap_or_else(|| PathBuf::from("/"));
            let apps_dir = std::env::var_os("XDG_DATA_HOME")
                .filter(|v| !v.is_empty())
                .map(PathBuf::from)
                .unwrap_or_else(|| home.join(".local/share"))
                .join("applications");
            let desktop_dir = std::env::var_os("XDG_DESKTOP_DIR")
                .filter(|v| !v.is_empty())
                .map(PathBuf::from)
                .unwrap_or_else(|| home.join("Desktop"));
            if let Ok(preview) = crate::infrastructure::local::srm::preview_desktop_launchers(
                &steam_roots,
                &apps_dir,
                &desktop_dir,
            ) {
                let mut active_ids: std::collections::BTreeSet<String> =
                    preview.items.into_iter().map(|i| i.app_id).collect();
                for p in state
                    .repo
                    .list_pending_steam_shortcuts(Some("pending"))
                    .unwrap_or_default()
                {
                    active_ids.insert(p.app_id);
                }
                let mut orphans =
                    crate::infrastructure::local::srm::clean_orphan_desktop_launchers(
                        &apps_dir,
                        &active_ids,
                    );
                if desktop_dir != apps_dir {
                    orphans += crate::infrastructure::local::srm::clean_orphan_desktop_launchers(
                        &desktop_dir,
                        &active_ids,
                    );
                }
                if orphans > 0 {
                    state.logger.info(
                        Some("desktop-orphans"),
                        &format!("Autocura: {orphans} atalho(s) .desktop órfão(s) removido(s)."),
                    );
                }
            }
        }

        let (startup_applied, startup_queued) =
            crate::application::use_cases::reconcile_autosync_wrappers(&state, false).await;
        let startup_prefix_applied =
            crate::infrastructure::local::prefixes::apply_pending_prefix_bindings(&state);
        if startup_applied > 0 || startup_queued > 0 || startup_prefix_applied > 0 {
            let _ = app.emit(
                AUTOSYNC_EVENT_NAME,
                serde_json::json!({
                    "reconciled": true,
                    "appliedPending": startup_applied + startup_prefix_applied,
                    "queuedPending": startup_queued,
                }),
            );
        }

        let mut last_status_mtime = file_mtime(&status_path);
        let mut last_events_mtime = file_mtime(&events_path);
        let mut last_config_mtime: Option<SystemTime> = None;
        let mut cached_candidates: Vec<(String, Vec<String>)> = Vec::new();
        let mut cached_pending_names: HashSet<String> = HashSet::new();
        let mut last_vdf_mtimes = snapshot_mtimes(&config_path);
        let mut last_reconcile_at = Instant::now();
        let mut last_library_scan_at = Instant::now();
        let mut stability_tracker: HashMap<String, ((i64, i64), u8)> = HashMap::new();
        let mut was_steam_running = is_steam_running();
        let mut heroic = super::heroic::Monitor::default();
        if heroic.refresh(&state, was_steam_running, false).await {
            let _ = app.emit(AUTOSYNC_EVENT_NAME, serde_json::json!({ "heroic": true }));
        }
        let mut active_unwrapped: HashSet<String> = HashSet::new();

        loop {
            tokio::time::sleep(Duration::from_secs(5)).await;

            // 1. Live status/events mtime check (tiny stat syscall only).
            let cur_status_mtime = file_mtime(&status_path);
            let cur_events_mtime = file_mtime(&events_path);
            if cur_status_mtime != last_status_mtime || cur_events_mtime != last_events_mtime {
                last_status_mtime = cur_status_mtime;
                last_events_mtime = cur_events_mtime;
                let status_label = derive_tray_label_from_status(&status_path);
                update_tray_state(&app, &status_label);
                let _ = app.emit(AUTOSYNC_EVENT_NAME, serde_json::json!({ "status": status_label }));
            }

            // 2. Single unified /proc pass (steam + unwrapped games) offloaded to spawn_blocking.
            let (mut steam_now, proc_names) = tokio::task::spawn_blocking(collect_running_proc_names)
                .await
                .unwrap_or_else(|_| (false, HashSet::new()));
            if was_steam_running && !steam_now {
                tokio::time::sleep(Duration::from_millis(1500)).await;
                let (steam_recheck, _) = tokio::task::spawn_blocking(collect_running_proc_names)
                    .await
                    .unwrap_or_else(|_| (false, HashSet::new()));
                steam_now = steam_recheck;
            }
            if was_steam_running && !steam_now {
                let (applied_shortcuts, _) =
                    crate::infrastructure::local::steam_shortcuts_engine::apply_pending_steam_shortcuts(&state);
                let det = crate::infrastructure::local::srm::detect_steam_env(&[]);
                for sc in &det.shortcuts_files {
                    let _ = crate::infrastructure::local::vdf::deduplicate_shortcuts_in_vdf(
                        Path::new(sc),
                    );
                }
                let _ = crate::infrastructure::local::prefixes::cleanup_stale_duplicate_prefix_bindings(&state);
                let (applied, queued) =
                    crate::application::use_cases::reconcile_autosync_wrappers(&state, true).await;
                let prefix_applied =
                    crate::infrastructure::local::prefixes::apply_pending_prefix_bindings(&state);
                let settings = state.repo.get_settings().unwrap_or_default();
                if settings.auto_sync_desktop_launchers
                    && (applied_shortcuts > 0 || applied > 0 || prefix_applied > 0)
                {
                    let steam_roots: Vec<PathBuf> =
                        det.steam_roots.into_iter().map(PathBuf::from).collect();
                    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/"));
                    let apps_dir = std::env::var_os("XDG_DATA_HOME")
                        .filter(|v| !v.is_empty())
                        .map(PathBuf::from)
                        .unwrap_or_else(|| home.join(".local/share"))
                        .join("applications");
                    let desktop_dir = std::env::var_os("XDG_DESKTOP_DIR")
                        .filter(|v| !v.is_empty())
                        .map(PathBuf::from)
                        .unwrap_or_else(|| home.join("Desktop"));
                    let _ = crate::infrastructure::local::srm::sync_desktop_launchers_with_options(
                        &state,
                        &steam_roots,
                        &apps_dir,
                        &desktop_dir,
                        settings.create_desktop_icons_on_desktop,
                        settings.clean_orphan_desktop_launchers,
                        &[],
                        true,
                    )
                    .await;
                }
                last_vdf_mtimes = snapshot_mtimes(&config_path);
                last_reconcile_at = Instant::now();
                if applied_shortcuts > 0 || applied > 0 || queued > 0 || prefix_applied > 0 {
                    let _ = app.emit(
                        AUTOSYNC_EVENT_NAME,
                        serde_json::json!({
                            "appliedPending": applied_shortcuts + applied + prefix_applied,
                            "appliedShortcuts": applied_shortcuts,
                            "queuedPending": queued,
                            "appliedPrefixes": prefix_applied,
                        }),
                    );
                }

                // Auto-reparo seguro de ferramentas/prefixos Proton corrompidos ao fechar a Steam
                let det = crate::infrastructure::local::srm::detect_steam_env(&[]);
                let steam_roots: Vec<PathBuf> = det
                    .steam_roots
                    .into_iter()
                    .map(PathBuf::from)
                    .collect();
                if !steam_roots.is_empty() {
                    let safety_root = default_pc_agent_state_dir().join("safety");
                    let report = crate::infrastructure::local::proton_health::inspect_steam_proton_health(
                        &steam_roots,
                    );
                    if !report.healthy {
                        if let Ok(repaired) =
                            crate::infrastructure::local::proton_health::repair_steam_proton_health(
                                &steam_roots,
                                &safety_root,
                                false,
                            )
                        {
                            let fixed_count = repaired.quarantined_tools.len()
                                + repaired.repaired_prefixes.len()
                                + repaired.remapped_steam_entries;
                            if fixed_count > 0 {
                                state.logger.info(
                                    Some("proton-health"),
                                    &format!(
                                        "Auto-reparo Proton concluído: {} ferramenta(s) quarentenada(s), {} prefixo(s) reparado(s), {} mapeamento(s) corrigido(s).",
                                        repaired.quarantined_tools.len(),
                                        repaired.repaired_prefixes.len(),
                                        repaired.remapped_steam_entries
                                    ),
                                );
                                let notify = state
                                    .repo
                                    .get_settings()
                                    .map(|s| s.notify_on_game_sync)
                                    .unwrap_or(true);
                                if notify {
                                    send_native_notification(
                                        "Proton reparado automaticamente",
                                        &format!(
                                            "{} prefixo(s) e {} ferramenta(s) corrompida(s) corrigido(s) (saves preservados).",
                                            repaired.repaired_prefixes.len(),
                                            repaired.quarantined_tools.len()
                                        ),
                                        false,
                                    );
                                }
                                let _ = app.emit(
                                    AUTOSYNC_EVENT_NAME,
                                    serde_json::json!({ "repairedProton": fixed_count }),
                                );
                            }
                        }
                    }
                }
            } else if !was_steam_running && steam_now {
                // Steam just opened: queue any unwrapped non-opted-out Steam games (never writes VDF while Steam runs)
                // and wrap non-Steam launchers immediately.
                let (applied, queued) =
                    crate::application::use_cases::reconcile_autosync_wrappers(&state, false).await;
                last_reconcile_at = Instant::now();
                if applied > 0 || queued > 0 {
                    let _ = app.emit(
                        AUTOSYNC_EVENT_NAME,
                        serde_json::json!({
                            "appliedPending": applied,
                            "queuedPending": queued,
                        }),
                    );
                }
            } else if !steam_now && last_reconcile_at.elapsed() >= Duration::from_secs(10) {
                // Lightweight stat-only check when Steam is closed (e.g. SRM rewrote shortcuts.vdf or config.json changed).
                let cur_mtimes = snapshot_mtimes(&config_path);
                if cur_mtimes != last_vdf_mtimes {
                    let (applied, queued) =
                        crate::application::use_cases::reconcile_autosync_wrappers(&state, false)
                            .await;
                    last_vdf_mtimes = snapshot_mtimes(&config_path);
                    last_reconcile_at = Instant::now();
                    if applied > 0 || queued > 0 {
                        let _ = app.emit(
                            AUTOSYNC_EVENT_NAME,
                            serde_json::json!({
                                "reconciled": true,
                                "appliedPending": applied,
                                "queuedPending": queued,
                            }),
                        );
                    }
                }
            }
            if heroic.refresh(&state, steam_now, was_steam_running && !steam_now).await {
                let _ = app.emit(AUTOSYNC_EVENT_NAME, serde_json::json!({ "heroic": true }));
            }
            was_steam_running = steam_now;

            // 2b. Lightweight level-1 detection of new games in MemCardLibrary/{pc-games,recomps}.
            if last_library_scan_at.elapsed() >= Duration::from_secs(12) {
                last_library_scan_at = Instant::now();
                let st_scan = Arc::clone(&state);
                let mut tracker_copy = stability_tracker.clone();
                let scan_res = tokio::task::spawn_blocking(move || {
                    let found = scan_libraries_for_new_games(&st_scan, Some(&mut tracker_copy));
                    (found, tracker_copy)
                })
                .await;
                if let Ok((newly_found, updated_tracker)) = scan_res {
                    stability_tracker = updated_tracker;
                    if !newly_found.is_empty() {
                        let settings = state.repo.get_settings().unwrap_or_default();
                        for game in newly_found {
                            if settings.auto_import_detected_games {
                                if let Some(ref exe) = game.candidate_exe {
                                    let suggested = crate::infrastructure::local::game_installer::clean_game_name_from_filename(&game.folder_name);
                                    let input = crate::domain::models::GameCommitPipelineInputDto {
                                        game_name: suggested,
                                        game_kind: game.game_kind.clone(),
                                        exe_path: exe.clone(),
                                        start_dir: Some(game.folder_path.clone()),
                                        move_to_library_id: None,
                                        prefix_mode: if game.game_kind == "windows" {
                                            "isolated_library".to_string()
                                        } else {
                                            "none".to_string()
                                        },
                                        prefix_library_id: Some(game.library_id.clone()),
                                        existing_prefix_path: None,
                                        proton_tool_id: None,
                                        ludusavi_title: game.ludusavi_title.clone(),
                                        custom_save_paths: vec![],
                                        switch_jksv_folder: None,
                                        arm_auto_sync: true,
                                        cover_url: None,
                                        hero_url: None,
                                        logo_url: None,
                                        horizontal_grid_url: None,
                                        icon_url: None,
                                        local_cover_path: None,
                                        local_icon_path: None,
                                        detected_game_id: Some(game.id.clone()),
                                        close_steam_first: false,
                                        reopen_steam: false,
                                    };
                                    let log_name = input.game_name.clone();
                                    match crate::infrastructure::local::steam_shortcuts_engine::commit_game_pipeline(
                                        &state,
                                        Some(app.clone()),
                                        input,
                                    )
                                    .await
                                    {
                                        Ok(res) => {
                                            if !res.warnings.is_empty() || res.grid_files_written == 0 {
                                                state.logger.warn(
                                                    Some("auto-import"),
                                                    &format!(
                                                        "Auto-import '{}' concluído com {} arte(s) gravada(s). Avisos: {}",
                                                        res.game_name,
                                                        res.grid_files_written,
                                                        if res.warnings.is_empty() {
                                                            "nenhum".to_string()
                                                        } else {
                                                            res.warnings.join(" | ")
                                                        }
                                                    ),
                                                );
                                            }
                                        }
                                        Err(err) => {
                                            state.logger.warn(
                                                Some("auto-import"),
                                                &format!("Auto-import '{}' falhou: {err}", log_name),
                                            );
                                        }
                                    }
                                }
                            } else {
                                let _ = app.emit(GAME_DETECTED_EVENT_NAME, &game);
                                if settings.notify_on_game_sync {
                                    send_native_notification(
                                        "Novo jogo detectado",
                                        &format!(
                                            "{} encontrado em {} — configure em 1 clique no MemCard.",
                                            game.folder_name, game.library_label
                                        ),
                                        false,
                                    );
                                }
                            }
                        }
                    }
                }
            }

            // 3. Reuses the unified /proc pass and mtime-cached config.json (zero save I/O while running).
            let detect_outside = state
                .repo
                .get_settings()
                .map(|s| s.detect_games_outside_wrapper)
                .unwrap_or(true);
            if detect_outside {
                let pending_enable_names: HashSet<String> = state
                    .repo
                    .list_pending_wrapper_ops()
                    .unwrap_or_default()
                    .into_iter()
                    .filter(|op| op.enabled)
                    .map(|op| op.game_name.to_lowercase())
                    .collect();
                let cur_cfg_mtime = file_mtime(&config_path);
                if cur_cfg_mtime != last_config_mtime || pending_enable_names != cached_pending_names
                {
                    last_config_mtime = cur_cfg_mtime;
                    cached_pending_names = pending_enable_names.clone();
                    cached_candidates =
                        load_configured_process_names(&config_path, &pending_enable_names);
                }
                let running_now =
                    find_running_game_names_from_set(&cached_candidates, &proc_names);
                for started in running_now.difference(&active_unwrapped) {
                    update_tray_state(&app, &format!("Jogando: {started}"));
                }
                let exited: Vec<String> = active_unwrapped
                    .difference(&running_now)
                    .cloned()
                    .collect();
                active_unwrapped = running_now;
                for game_name in exited {
                    update_tray_state(&app, &format!("Sincronizando {game_name}…"));
                    let st = Arc::clone(&state);
                    let app_clone = app.clone();
                    tauri::async_runtime::spawn(async move {
                        let result = crate::application::use_cases::pc_agent_run_sync(
                            &st,
                            Some(&game_name),
                        )
                        .await;
                        update_tray_state(&app_clone, if result.is_ok() { "Verificação do PC concluída" } else { "Verifique as pendências do PC" });
                        let _ = app_clone.emit(
                            AUTOSYNC_EVENT_NAME,
                            serde_json::json!({ "postExitGame": game_name }),
                        );
                    });
                }
            }
        }
    });
}

fn derive_tray_label_from_status(status_path: &Path) -> String {
    let Ok(raw) = fs::read_to_string(status_path) else {
        return "Sem verificação".to_string();
    };
    let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw) else {
        return "Sem verificação".to_string();
    };
    if let Some(active) = val.get("active_game").and_then(|v| v.as_str()).filter(|s| !s.trim().is_empty()) {
        return format!("Jogando: {active}");
    }
    match val.get("status").and_then(|v| v.as_str()).unwrap_or_default() {
        "syncing" => "Sincronizando…".to_string(),
        "conflict" => "Conflito pendente".to_string(),
        "error" => "Erro no último sync".to_string(),
        "ok" => "Última operação concluída".to_string(),
        _ => "Sem verificação".to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tray_requires_explicit_status() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("status.json");
        assert_eq!(derive_tray_label_from_status(&file), "Sem verificação");
        for value in ["invalid", "{}", r#"{"status":"unknown"}"#] {
            fs::write(&file, value).unwrap();
            assert_eq!(derive_tray_label_from_status(&file), "Sem verificação");
        }
        for (status, label) in [
            ("ok", "Última operação concluída"),
            ("error", "Erro no último sync"),
            ("conflict", "Conflito pendente"),
        ] {
            fs::write(&file, serde_json::json!({"status": status}).to_string()).unwrap();
            assert_eq!(derive_tray_label_from_status(&file), label);
        }
    }

    #[test]
    fn load_configured_process_names_skips_opted_out_and_includes_pending_enable() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("config.json");
        let cfg = serde_json::json!({
            "games": [
                {
                    "name": "Opted Out",
                    "enabled": true,
                    "wrapped": false,
                    "auto_sync_disabled": true,
                    "process_names": ["optedout.exe"]
                },
                {
                    "name": "Pending Enable",
                    "enabled": true,
                    "wrapped": true,
                    "auto_sync_disabled": false,
                    "process_names": ["pending.exe"]
                },
                {
                    "name": "Already Wrapped",
                    "enabled": true,
                    "wrapped": true,
                    "auto_sync_disabled": false,
                    "process_names": ["wrapped.exe"]
                },
                {
                    "name": "Unwrapped Enabled",
                    "enabled": true,
                    "wrapped": false,
                    "process_names": ["unwrapped.exe"]
                }
            ]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&cfg).unwrap()).unwrap();

        let mut pending = HashSet::new();
        pending.insert("pending enable".to_string());

        let result = load_configured_process_names(&cfg_path, &pending);
        let names: Vec<String> = result.into_iter().map(|(n, _)| n).collect();
        assert_eq!(names, vec!["Pending Enable", "Unwrapped Enabled"]);
    }
}
