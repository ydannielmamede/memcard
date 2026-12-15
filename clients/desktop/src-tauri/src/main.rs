#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod config;
mod watcher;

use std::path::Path;
use std::process::Command;

use memcard_core::engine::SyncStateFile;
use memcard_core::orchestrator::{sync_all_games, sync_single_game, SyncRunSummary};
use memcard_core::storage::LocalFsAdapter;
use memcard_core::webdav::WebDavClient;
use serde::{Deserialize, Serialize};
use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::Manager;

use crate::config::{
    import_legacy_switch_sync, load_api_token, load_config, load_webdav_password, redact_logs,
    save_config, save_credentials, to_core_sync_config, DesktopConfig, DesktopGameEntry,
};

#[derive(Debug, Deserialize)]
struct PairingSavePayload {
    device_id: String,
    panel_url: String,
    webdav_urls: Vec<String>,
    webdav_user: String,
    webdav_pass: String,
    api_token: String,
    jksv_profile: String,
}

#[derive(Debug, Serialize)]
struct DesktopStatusResponse {
    config: DesktopConfig,
    has_credentials: bool,
    api_token_present: bool,
}

#[tauri::command]
fn load_desktop_status() -> DesktopStatusResponse {
    let cfg = load_config();
    let has_pass = !load_webdav_password().is_empty();
    let has_tok = !load_api_token().is_empty();
    DesktopStatusResponse {
        config: cfg,
        has_credentials: has_pass,
        api_token_present: has_tok,
    }
}

#[tauri::command]
fn save_paired_account(payload: PairingSavePayload) -> Result<String, String> {
    let mut cfg = load_config();
    cfg.device_id = payload.device_id.clone();
    cfg.panel_url = payload.panel_url.trim_end_matches('/').to_string();
    cfg.webdav_urls = payload.webdav_urls;
    cfg.webdav_user = payload.webdav_user;
    if !payload.jksv_profile.trim().is_empty() {
        cfg.jksv_profile = payload.jksv_profile.trim().to_string();
    }
    save_config(&cfg)?;
    let _ = save_credentials(&payload.webdav_pass, &payload.api_token);
    Ok(format!("Conta pareada como {} (credenciais no Keyring).", payload.device_id))
}

#[tauri::command]
fn import_legacy_config() -> Result<String, String> {
    import_legacy_switch_sync()
}

#[tauri::command]
fn link_game_folder(name: String, jksv_folder: String, local_dir: String) -> Result<String, String> {
    let mut cfg = load_config();
    cfg.games
        .retain(|g| !g.jksv_folder.eq_ignore_ascii_case(&jksv_folder));
    cfg.games.push(DesktopGameEntry {
        name: name.clone(),
        jksv_folder,
        local_dir: local_dir.clone(),
        jksv_profile: cfg.jksv_profile.clone(),
        process_names: Vec::new(),
        enabled: true,
    });
    save_config(&cfg)?;
    Ok(format!("✓ {name} vinculado a {local_dir}"))
}

#[tauri::command]
fn set_sync_paused(paused: bool) -> Result<bool, String> {
    let mut cfg = load_config();
    cfg.paused = paused;
    save_config(&cfg)?;
    Ok(paused)
}

#[tauri::command]
async fn run_sync_now() -> Result<SyncRunSummary, String> {
    let cfg = load_config();
    if cfg.webdav_urls.is_empty() {
        return Err("Configure ou pareie o servidor primeiro.".to_string());
    }
    let core_cfg = to_core_sync_config(&cfg);
    sync_all_games(&core_cfg, &LocalFsAdapter)
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
async fn probe_routes() -> Result<String, String> {
    let cfg = load_config();
    let mut dav = WebDavClient::new(cfg.webdav_urls, &cfg.webdav_user, &load_webdav_password())
        .map_err(|e| e.to_string())?;
    dav.resolve_reachable_origin()
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn export_redacted_logs(raw_log: String) -> String {
    redact_logs(&raw_log)
}

/// Modo CLI estilo Steam Cloud: `memcard wrap --game "<Nome>" -- <comando...>`
fn try_run_wrap_cli(args: &[String]) -> Option<i32> {
    if args.get(1).map(String::as_str) != Some("wrap") {
        return None;
    }
    let sep_idx = args.iter().position(|a| a == "--")?;
    let cmd_slice = args.get(sep_idx + 1..)?;
    if cmd_slice.is_empty() {
        eprintln!("Uso: memcard wrap --game <Nome> -- <comando...>");
        return Some(2);
    }

    let mut game_filter: Option<String> = None;
    let mut i = 2;
    while i < sep_idx {
        if args[i] == "--game" && i + 1 < sep_idx {
            game_filter = Some(args[i + 1].clone());
            i += 2;
        } else {
            i += 1;
        }
    }

    let desktop_cfg = load_config();
    let core_cfg = to_core_sync_config(&desktop_cfg);
    let target_games: Vec<_> = core_cfg
        .games
        .iter()
        .filter(|g| match &game_filter {
            Some(wanted) => {
                g.name.eq_ignore_ascii_case(wanted) || g.jksv_folder.eq_ignore_ascii_case(wanted)
            }
            None => true,
        })
        .cloned()
        .collect();

    // 1. Pull pré-jogo (resiliente a modo offline)
    if let Ok(rt) = tokio::runtime::Runtime::new() {
        let _ = rt.block_on(async {
            if let Ok(mut dav) = WebDavClient::new(
                core_cfg.webdav_urls.clone(),
                &core_cfg.username,
                &core_cfg.password,
            ) {
                if dav.resolve_reachable_origin().await.is_ok() {
                    let state_path = Path::new(&core_cfg.state_dir).join("state.json");
                    if let Ok(mut state) = SyncStateFile::load(&state_path) {
                        for g in &target_games {
                            let _ =
                                sync_single_game(&dav, &core_cfg, g, &LocalFsAdapter, &mut state)
                                    .await;
                        }
                        let _ = state.save_atomic(&state_path);
                    }
                }
            }
        });
    }

    // 2. Executa o jogo/emulador
    let exit_code = match Command::new(&cmd_slice[0]).args(&cmd_slice[1..]).status() {
        Ok(st) => st.code().unwrap_or(1),
        Err(err) => {
            eprintln!("Falha ao executar '{}': {err}", cmd_slice[0]);
            return Some(127);
        }
    };

    // 3. Push pós-jogo + telemetria
    if let Ok(rt) = tokio::runtime::Runtime::new() {
        let _ = rt.block_on(sync_all_games(&core_cfg, &LocalFsAdapter));
    }

    Some(exit_code)
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if let Some(exit_code) = try_run_wrap_cli(&args) {
        std::process::exit(exit_code);
    }

    watcher::spawn_background_watcher();

    tauri::Builder::default()
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            load_desktop_status,
            save_paired_account,
            import_legacy_config,
            link_game_folder,
            set_sync_paused,
            run_sync_now,
            probe_routes,
            export_redacted_logs,
        ])
        .setup(|app| {
            let sync_item =
                MenuItem::with_id(app, "sync", "Sincronizar agora", true, None::<&str>)?;
            let show_item = MenuItem::with_id(app, "show", "Abrir MemCard", true, None::<&str>)?;
            let pause_item =
                MenuItem::with_id(app, "pause", "Pausar / Retomar sync", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Sair", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&sync_item, &show_item, &pause_item, &quit_item])?;

            let _tray = TrayIconBuilder::new()
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                    "sync" => {
                        tauri::async_runtime::spawn(async {
                            let _ = run_sync_now().await;
                        });
                    }
                    "pause" => {
                        let cur = load_config();
                        let _ = set_sync_paused(!cur.paused);
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("erro ao iniciar MemCard Desktop");
}
