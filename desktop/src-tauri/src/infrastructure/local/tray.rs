use std::sync::{Arc, Mutex, OnceLock};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, Runtime};

use crate::application::state::AppState;

const TRAY_ID: &str = "memcard-tray";
const MENU_STATUS: &str = "tray-status";
const MENU_OPEN: &str = "tray-open";
const MENU_SYNC: &str = "tray-sync";
const MENU_PAUSE: &str = "tray-pause";
const MENU_QUIT: &str = "tray-quit";

static STATUS_LABEL: OnceLock<Mutex<String>> = OnceLock::new();

fn last_status_slot() -> &'static Mutex<String> {
    STATUS_LABEL.get_or_init(|| Mutex::new("Sem verificação".to_string()))
}

pub fn show_main_window<R: Runtime>(app: &AppHandle<R>) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn build_memcard_tray_icon() -> tauri::image::Image<'static> {
    // Crisp 28x28 RGBA icon matching brand-memory.svg (#b9f478 lime + #182810 memory card silhouette).
    let size: u32 = 28;
    let mut rgba = vec![0u8; (size * size * 4) as usize];
    let set_px = |buf: &mut [u8], x: u32, y: u32, c: [u8; 4]| {
        if x < size && y < size {
            let idx = ((y * size + x) * 4) as usize;
            buf[idx..idx + 4].copy_from_slice(&c);
        }
    };
    let lime = [0xb9, 0xf4, 0x78, 0xff];
    let dark = [0x18, 0x28, 0x10, 0xff];
    let label = [0x4f, 0x7a, 0x28, 0xff];
    for y in 0..size {
        for x in 0..size {
            // Rounded square radius 6
            let dx = if x < 6 { 6 - x } else if x > size - 7 { x - (size - 7) } else { 0 };
            let dy = if y < 6 { 6 - y } else if y > size - 7 { y - (size - 7) } else { 0 };
            if dx * dx + dy * dy <= 36 {
                set_px(&mut rgba, x, y, lime);
            }
        }
    }
    for y in 6..23 {
        for x in 7..21 {
            set_px(&mut rgba, x, y, dark);
        }
    }
    for y in 8..13 {
        for x in 10..18 {
            set_px(&mut rgba, x, y, lime);
        }
    }
    for y in 9..12 {
        for x in [11u32, 13, 15] {
            set_px(&mut rgba, x, y, dark);
        }
    }
    for y in 15..20 {
        for x in 10..18 {
            set_px(&mut rgba, x, y, label);
        }
    }
    tauri::image::Image::new_owned(rgba, size, size)
}

pub fn init_tray<R: Runtime>(app: &AppHandle<R>, state: Arc<AppState>) -> tauri::Result<()> {
    let status_item = MenuItem::with_id(app, MENU_STATUS, "Status: Sem verificação", false, None::<&str>)?;
    let open_item = MenuItem::with_id(app, MENU_OPEN, "Abrir MemCard", true, None::<&str>)?;
    let sync_item = MenuItem::with_id(app, MENU_SYNC, "Sincronizar jogos de PC", true, None::<&str>)?;
    let pause_item = MenuItem::with_id(app, MENU_PAUSE, "Ativar/desativar detecção fora do atalho", true, None::<&str>)?;
    let sep = PredefinedMenuItem::separator(app)?;
    let quit_item = MenuItem::with_id(app, MENU_QUIT, "Sair do MemCard", true, None::<&str>)?;

    let menu = Menu::with_items(
        app,
        &[&status_item, &open_item, &sync_item, &pause_item, &sep, &quit_item],
    )?;

    let icon = build_memcard_tray_icon();

    let state_for_menu = Arc::clone(&state);
    TrayIconBuilder::with_id(TRAY_ID)
        .icon(icon)
        .tooltip("MemCard Desktop — Sem verificação")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main_window(tray.app_handle());
            }
        })
        .on_menu_event(move |app_handle, event| {
            match event.id().as_ref() {
                MENU_OPEN => show_main_window(app_handle),
                MENU_SYNC => {
                    let st = Arc::clone(&state_for_menu);
                    let app = app_handle.clone();
                    update_tray_state(&app, "Sincronizando jogos de PC…");
                    tauri::async_runtime::spawn(async move {
                        let result = crate::application::use_cases::pc_agent_run_sync(&st, None).await;
                        update_tray_state(&app, if result.is_ok() { "Verificação do PC concluída" } else { "Verifique as pendências do PC" });
                    });
                }
                MENU_PAUSE => {
                    let st = Arc::clone(&state_for_menu);
                    let saved = st.repo.get_settings().and_then(|mut settings| {
                        settings.detect_games_outside_wrapper = !settings.detect_games_outside_wrapper;
                        st.repo.save_settings(&settings)?;
                        Ok(settings.detect_games_outside_wrapper)
                    });
                    let label = match saved {
                        Ok(true) => "Detecção fora do atalho ativa",
                        Ok(false) => "Detecção fora do atalho pausada",
                        Err(_) => "Falha ao alterar detecção",
                    };
                    update_tray_state(app_handle, label);
                }
                MENU_QUIT => {
                    app_handle.exit(0);
                }
                _ => {}
            }
        })
        .build(app)?;

    Ok(())
}

pub fn update_tray_state<R: Runtime>(app: &AppHandle<R>, label: &str) {
    if let Ok(mut prev) = last_status_slot().lock() {
        if *prev == label {
            return;
        }
        *prev = label.to_string();
    }
    if let Some(tray) = app.tray_by_id(TRAY_ID) {
        let _ = tray.set_tooltip(Some(&format!("MemCard Desktop — {label}")));
        if let (Ok(status_item), Ok(open_item), Ok(sync_item), Ok(pause_item), Ok(sep), Ok(quit_item)) = (
            MenuItem::with_id(app, MENU_STATUS, format!("Status: {label}"), false, None::<&str>),
            MenuItem::with_id(app, MENU_OPEN, "Abrir MemCard", true, None::<&str>),
            MenuItem::with_id(app, MENU_SYNC, "Sincronizar jogos de PC", true, None::<&str>),
            MenuItem::with_id(app, MENU_PAUSE, "Ativar/desativar detecção fora do atalho", true, None::<&str>),
            PredefinedMenuItem::separator(app),
            MenuItem::with_id(app, MENU_QUIT, "Sair do MemCard", true, None::<&str>),
        ) {
            if let Ok(menu) = Menu::with_items(
                app,
                &[&status_item, &open_item, &sync_item, &pause_item, &sep, &quit_item],
            ) {
                let _ = tray.set_menu(Some(menu));
            }
        }
    }
}
