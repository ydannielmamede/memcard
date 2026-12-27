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

fn find_running_game_names_light(games: &[(String, Vec<String>)]) -> HashSet<String> {
    let mut running = HashSet::new();
    if games.is_empty() {
        return running;
    }
    let Ok(entries) = fs::read_dir("/proc") else {
        return running;
    };
    let mut comms: HashSet<String> = HashSet::new();
    for entry in entries.flatten() {
        let name = entry.file_name();
        let name_str = name.to_string_lossy();
        if !name_str.bytes().all(|b| b.is_ascii_digit()) {
            continue;
        }
        if let Ok(comm) = fs::read_to_string(entry.path().join("comm")) {
            let trimmed = comm.trim().to_lowercase();
            if !trimmed.is_empty() {
                comms.insert(trimmed);
            }
        }
    }
    for (game_name, procs) in games {
        if procs.iter().any(|p| comms.contains(&p.to_lowercase())) {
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
                    if !enabled || auto_sync_disabled {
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

        // Ensure managed agents/tools exist before startup reconciliation.
        let res_dir = state.resource_dir();
        let _ = tokio::task::spawn_blocking(move || {
            reconcile_managed_agents_and_tools(res_dir.as_deref());
        })
        .await;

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
        let mut last_vdf_mtimes = snapshot_mtimes(&config_path);
        let mut last_reconcile_at = Instant::now();
        let mut was_steam_running = is_steam_running();
        let mut active_unwrapped: HashSet<String> = HashSet::new();

        loop {
            tokio::time::sleep(Duration::from_secs(4)).await;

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

            // 2. Reconcile Auto Sync wrappers on Steam state transitions and VDF changes.
            let mut steam_now = is_steam_running();
            if was_steam_running && !steam_now {
                tokio::time::sleep(Duration::from_millis(1500)).await;
                steam_now = is_steam_running();
            }
            if was_steam_running && !steam_now {
                let (applied, queued) =
                    crate::application::use_cases::reconcile_autosync_wrappers(&state, true).await;
                let prefix_applied =
                    crate::infrastructure::local::prefixes::apply_pending_prefix_bindings(&state);
                last_vdf_mtimes = snapshot_mtimes(&config_path);
                last_reconcile_at = Instant::now();
                if applied > 0 || queued > 0 || prefix_applied > 0 {
                    let _ = app.emit(
                        AUTOSYNC_EVENT_NAME,
                        serde_json::json!({
                            "appliedPending": applied + prefix_applied,
                            "queuedPending": queued,
                            "appliedPrefixes": prefix_applied,
                        }),
                    );
                }

                // Auto-reparo seguro de ferramentas/prefixos Proton corrompidos ao fechar a Steam
                let det = crate::infrastructure::local::srm::detect_steam_and_srm(&[], None);
                let steam_roots: Vec<PathBuf> = det
                    .steam_roots
                    .into_iter()
                    .map(PathBuf::from)
                    .collect();
                let srm_dir = det.srm_user_data_dirs.first().map(PathBuf::from);
                if !steam_roots.is_empty() {
                    let safety_root = default_pc_agent_state_dir().join("safety");
                    let report = crate::infrastructure::local::proton_health::inspect_steam_proton_health(
                        &steam_roots,
                        srm_dir.as_deref(),
                    );
                    if !report.healthy {
                        if let Ok(repaired) =
                            crate::infrastructure::local::proton_health::repair_steam_proton_health(
                                &steam_roots,
                                srm_dir.as_deref(),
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
                                        repaired.remapped_steam_entries + repaired.remapped_srm_parsers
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
            was_steam_running = steam_now;

            // 3. Lightweight `/proc/<pid>/comm` check for unwrapped (or pending-enable) games (zero save I/O while running).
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
                let candidates = load_configured_process_names(&config_path, &pending_enable_names);
                let running_now = find_running_game_names_light(&candidates);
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
                        let _ = crate::application::use_cases::pc_agent_run_sync(
                            &st,
                            Some(&game_name),
                        )
                        .await;
                        update_tray_state(&app_clone, "Em dia");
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
        return "Em dia".to_string();
    };
    let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw) else {
        return "Em dia".to_string();
    };
    if let Some(active) = val.get("active_game").and_then(|v| v.as_str()).filter(|s| !s.trim().is_empty()) {
        return format!("Jogando: {active}");
    }
    match val.get("status").and_then(|v| v.as_str()).unwrap_or("ok") {
        "syncing" => "Sincronizando…".to_string(),
        "conflict" => "Conflito pendente".to_string(),
        "error" => "Erro no último sync".to_string(),
        _ => "Em dia".to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
