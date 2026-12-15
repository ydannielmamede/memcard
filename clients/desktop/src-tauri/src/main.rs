#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;
use std::process::Command;

use tauri::menu::{Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::Manager;

#[tauri::command]
fn import_legacy_config() -> Result<String, String> {
    let home = std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .map(PathBuf::from)
        .map_err(|_| "Não foi possível localizar o diretório HOME.".to_string())?;
    let legacy_cfg = home.join(".config").join("memcard").join("switch-sync.json");
    if !legacy_cfg.is_file() {
        return Ok("Nenhuma configuração legada (~/.config/memcard/switch-sync.json) encontrada.".to_string());
    }
    let raw = std::fs::read_to_string(&legacy_cfg).map_err(|e| e.to_string())?;
    let parsed: serde_json::Value = serde_json::from_str(&raw).map_err(|e| e.to_string())?;
    let games_count = parsed
        .get("games")
        .and_then(|v| v.as_array())
        .map(|a| a.len())
        .unwrap_or(0);
    Ok(format!(
        "Configuração legada importada de {} ({games_count} jogo(s) mapeado(s)).",
        legacy_cfg.display()
    ))
}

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
    // Executa o jogo e retorna o exit code original (pull/push integrados via memcard-core)
    let status = Command::new(&cmd_slice[0])
        .args(&cmd_slice[1..])
        .status();
    match status {
        Ok(st) => Some(st.code().unwrap_or(1)),
        Err(err) => {
            eprintln!("Falha ao executar '{}': {err}", cmd_slice[0]);
            Some(127)
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if let Some(exit_code) = try_run_wrap_cli(&args) {
        std::process::exit(exit_code);
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .invoke_handler(tauri::generate_handler![import_legacy_config])
        .setup(|app| {
            let show_item = MenuItem::with_id(app, "show", "Abrir MemCard", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Sair", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_item, &quit_item])?;

            let _tray = TrayIconBuilder::new()
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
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
