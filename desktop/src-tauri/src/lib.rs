pub mod application;
pub mod commands;
pub mod domain;
pub mod infrastructure;
pub mod ports;

use std::sync::Arc;

use tauri::Emitter;

use application::state::AppState;

const OPERATION_EVENT_NAME: &str = "memcard://operation-progress";

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app_state = Arc::new(
        AppState::init_production().expect("falha ao inicializar estado do MemCard Desktop"),
    );

    tauri::Builder::default()
        .manage(Arc::clone(&app_state))
        .setup(move |app| {
            let handle = app.handle().clone();
            app_state.operations.set_emitter(Arc::new(move |event| {
                let _ = handle.emit(OPERATION_EVENT_NAME, &event);
            }));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            // app
            commands::app::app_get_status,
            commands::app::settings_get,
            commands::app::settings_update,
            commands::app::operations_list,
            commands::app::operation_cancel,
            // server
            commands::server::server_test_connection,
            commands::server::server_connect,
            commands::server::server_disconnect,
            commands::server::server_sync_catalog,
            commands::server::server_get_overview,
            commands::server::server_list_games,
            commands::server::server_get_game_detail,
            commands::server::server_list_conflicts,
            commands::server::server_get_storage,
            commands::server::server_trigger_scan,
            commands::server::server_write_capability_notice,
            // local
            commands::local::credentials_status,
            commands::local::pc_agent_status,
            commands::local::pc_agent_run_scan,
            commands::local::pc_agent_run_sync,
            commands::local::automations_list,
            commands::local::automation_set,
            commands::local::conflict_download_copy,
            commands::local::retroarch_scan_local,
            // srm
            commands::srm::srm_detect,
            commands::srm::srm_preview_parser_diff,
            commands::srm::srm_apply_parser,
            commands::srm::srm_preview_desktop_launchers,
            commands::srm::srm_apply_desktop_launchers,
            // webdav
            commands::webdav::webdav_get_profile,
            commands::webdav::webdav_save_and_test,
            commands::webdav::webdav_disconnect,
        ])
        .run(tauri::generate_context!())
        .expect("erro ao executar o MemCard Desktop");
}
