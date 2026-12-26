use std::collections::HashSet;
use std::fs;
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, SystemTime};

use tauri::{AppHandle, Emitter, Runtime};

use crate::application::state::AppState;
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_binary_path, default_pc_agent_config_path, default_pc_agent_state_dir,
    is_steam_running, run_pc_agent_resolved, send_native_notification,
};
use crate::infrastructure::local::tray::update_tray_state;

pub const AUTOSYNC_EVENT_NAME: &str = "memcard://autosync-event";

fn file_mtime(path: &Path) -> Option<SystemTime> {
    fs::metadata(path).ok().and_then(|m| m.modified().ok())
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

fn load_configured_process_names(config_path: &Path) -> Vec<(String, Vec<String>)> {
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
                    let wrapped = g.get("wrapped").and_then(|v| v.as_bool()).unwrap_or(false);
                    // Wrapped games are handled deterministically by the wrapper itself.
                    if wrapped {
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
/// - Watches `status.json` / `events.jsonl` mtime for live UI + tray updates.
/// - Applies `pending_wrapper_ops` automatically as soon as Steam closes.
/// - Detects unwrapped game process exit via `/proc/<pid>/comm` to trigger post-exit sync.
pub fn spawn_activity_monitor<R: Runtime>(app: AppHandle<R>, state: Arc<AppState>) {
    tauri::async_runtime::spawn(async move {
        let state_dir = default_pc_agent_state_dir();
        let status_path = state_dir.join("status.json");
        let events_path = state_dir.join("events.jsonl");
        let config_path = default_pc_agent_config_path();

        let mut last_status_mtime = file_mtime(&status_path);
        let mut last_events_mtime = file_mtime(&events_path);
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

            // 2. Apply pending Steam wrapper ops when Steam transitions running -> stopped.
            let mut steam_now = is_steam_running();
            if was_steam_running && !steam_now {
                tokio::time::sleep(Duration::from_millis(1500)).await;
                steam_now = is_steam_running();
            }
            if was_steam_running && !steam_now {
                if let Ok(pending) = state.repo.list_pending_wrapper_ops() {
                    if !pending.is_empty() {
                        let binary = default_pc_agent_binary_path();
                        let res_dir = state.resource_dir();
                        let mut applied = 0usize;
                        for op in pending {
                            let flag = if op.enabled { "--install-wrappers" } else { "--unwrap" };
                            let cancel = tokio_util::sync::CancellationToken::new();
                            let ok = run_pc_agent_resolved(
                                &binary,
                                res_dir.as_deref(),
                                &["--game", &op.game_name, flag],
                                Duration::from_secs(30),
                                cancel,
                            )
                            .await
                            .is_ok();
                            if ok {
                                let _ = state.repo.remove_pending_wrapper_op(&op.game_name);
                                applied += 1;
                            }
                        }
                        if applied > 0 {
                            let notify = state
                                .repo
                                .get_settings()
                                .map(|s| s.notify_on_game_sync)
                                .unwrap_or(true);
                            if notify {
                                send_native_notification(
                                    "Auto sync ativado",
                                    &format!("{applied} jogo(s) atualizado(s) após o Steam fechar."),
                                    false,
                                );
                            }
                            let _ = app.emit(
                                AUTOSYNC_EVENT_NAME,
                                serde_json::json!({ "appliedPending": applied }),
                            );
                        }
                    }
                }

                // Auto-reparo seguro de ferramentas/prefixos Proton corrompidos ao fechar a Steam
                let det = crate::infrastructure::local::srm::detect_steam_and_srm(&[], None);
                let steam_roots: Vec<std::path::PathBuf> = det
                    .steam_roots
                    .into_iter()
                    .map(std::path::PathBuf::from)
                    .collect();
                let srm_dir = det.srm_user_data_dirs.first().map(std::path::PathBuf::from);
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
            }
            was_steam_running = steam_now;

            // 3. Lightweight `/proc/<pid>/comm` check for unwrapped games (zero save I/O while running).
            let detect_outside = state
                .repo
                .get_settings()
                .map(|s| s.detect_games_outside_wrapper)
                .unwrap_or(true);
            if detect_outside {
                let candidates = load_configured_process_names(&config_path);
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
