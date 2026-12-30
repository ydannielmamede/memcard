pub mod application;
pub mod commands;
pub mod domain;
pub mod infrastructure;
pub mod ports;

use std::sync::Arc;

use tauri::{Emitter, Manager, WindowEvent};

use application::state::AppState;

const OPERATION_EVENT_NAME: &str = "memcard://operation-progress";

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // Single-instance check + deep link forwarding (`memcard://pair?...`).
    if let Some(uri) = infrastructure::local::desktop_integration::extract_pair_uri_from_args() {
        if infrastructure::local::desktop_integration::try_forward_to_existing_instance(&uri) {
            return;
        }
        if let Some(payload) = infrastructure::local::desktop_integration::parse_memcard_pair_uri(&uri) {
            infrastructure::local::desktop_integration::set_pending_deep_link(payload);
        }
    }

    let app_state = Arc::new(
        AppState::init_production().expect("falha ao inicializar estado do MemCard Desktop"),
    );

    let state_for_close = Arc::clone(&app_state);
    tauri::Builder::default()
        .manage(Arc::clone(&app_state))
        .on_window_event(move |window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let minimize = state_for_close
                    .repo
                    .get_settings()
                    .map(|s| s.minimize_to_tray)
                    .unwrap_or(true);
                if minimize {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .setup(move |app| {
            let handle = app.handle().clone();
            let res_dir_opt = app.path().resource_dir().ok();
            if let Some(res_dir) = res_dir_opt.clone() {
                app_state.set_resource_dir(res_dir.clone());
                // Internal path only; used to resolve AppImage-bundled helper tools.
                std::env::set_var("MEMCARD_RESOURCE_DIR", res_dir);
            }
            app_state.operations.set_emitter(Arc::new(move |event| {
                let _ = handle.emit(OPERATION_EVENT_NAME, &event);
            }));

            // Silent background reconciliation of managed agents/tools + x-scheme-handler/memcard.
            let reconcile_res = res_dir_opt.clone();
            std::thread::Builder::new()
                .name("memcard-reconcile".to_string())
                .spawn(move || {
                    let _ = infrastructure::local::pc_agent::reconcile_managed_agents_and_tools(
                        reconcile_res.as_deref(),
                    );
                    infrastructure::local::desktop_integration::ensure_linux_desktop_entry();
                })
                .ok();

            // System Tray + single-instance socket + lightweight activity monitor.
            let _ = infrastructure::local::tray::init_tray(app.handle(), Arc::clone(&app_state));
            infrastructure::local::desktop_integration::start_single_instance_listener(
                app.handle().clone(),
            );
            infrastructure::local::activity_monitor::spawn_activity_monitor(
                app.handle().clone(),
                Arc::clone(&app_state),
            );

            #[cfg(target_os = "linux")]
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.with_webview(|webview| {
                    use webkit2gtk::{HardwareAccelerationPolicy, SettingsExt, WebViewExt};
                    if let Some(settings) = webview.inner().settings() {
                        settings.set_hardware_acceleration_policy(
                            HardwareAccelerationPolicy::Always,
                        );
                        settings.set_enable_smooth_scrolling(true);
                    }
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            // app
            commands::app::app_get_status,
            commands::app::settings_get,
            commands::app::settings_update,
            commands::app::operations_list,
            commands::app::operation_cancel,
            commands::app::app_export_diagnostics,
            commands::app::app_consume_pending_deep_link,
            commands::app::app_check_update,
            commands::app::app_apply_update,
            // server
            commands::server::server_test_connection,
            commands::server::server_connect,
            commands::server::server_disconnect,
            commands::server::server_pairing_start,
            commands::server::server_pairing_poll,
            commands::server::server_pairing_cancel,
            commands::server::server_claim_deep_link_pairing,
            commands::server::server_get_overview,
            commands::server::server_list_games,
            commands::server::server_get_game_detail,
            commands::server::server_list_conflicts,
            commands::server::server_get_storage,
            commands::server::server_trigger_scan,
            // server writes & admin (API v1)
            commands::server_writes::server_fetch_me,
            commands::server_writes::server_get_conflict_detail,
            commands::server_writes::server_download_version,
            commands::server_writes::server_toggle_game_favorite,
            commands::server_writes::server_set_game_retention,
            commands::server_writes::server_upload_game_save,
            commands::server_writes::server_update_version_pin,
            commands::server_writes::server_restore_version,
            commands::server_writes::server_resolve_conflict,
            commands::server_writes::server_prune_storage,
            commands::server_writes::server_list_devices,
            commands::server_writes::server_create_device,
            commands::server_writes::server_list_tokens,
            commands::server_writes::server_revoke_token,
            commands::server_writes::server_get_shared_settings,
            commands::server_writes::server_update_shared_settings,
            commands::server_writes::server_list_audit_events,
            commands::server_writes::server_get_game_media,
            commands::server_writes::server_fetch_game_media_sgdb,
            commands::server_writes::server_delete_version,
            commands::server_writes::server_delete_game,
            commands::server_writes::server_confirm_conflict_convergence,
            commands::server_writes::server_undo_conflict_resolution,
            commands::server_writes::server_set_game_conflict_policy,
            // local
            commands::local::pc_agent_status,
            commands::save_sets::list_save_sets,
            commands::save_sets::link_save_set,
            commands::save_sets::review_save_set,
            commands::local::pc_agent_run_scan,
            commands::local::pc_agent_run_sync,
            commands::local::pc_agent_install_persistent,
            commands::local::pc_agent_set_game_wrapper,
            commands::local::pc_agent_install_wrappers,
            commands::local::pc_agent_remove_wrappers,
            commands::local::pc_agent_set_watch_service,
            commands::local::pc_agent_force_pull,
            commands::local::automations_list,
            commands::local::automation_set,
            commands::local::retroarch_scan_local,
            commands::local::tools_install_or_repair,
            commands::local::pc_agent_set_watcher_controls,
            commands::local::pc_agent_set_conflict_policy,
            commands::local::sync_detect_overlaps,
            commands::local::game_local_sync_status,
            commands::local::games_local_sync_statuses,
            commands::local::steam_close_and_apply_wrappers,
            commands::local::pc_agent_test_game_autosync,
            commands::local::local_pick_save_file,
            commands::local::local_open_save_dir,
            // switch-jksv
            commands::switch_sync::switch_agent_status,
            commands::switch_sync::switch_agent_set_watcher_controls,
            commands::switch_sync::switch_agent_install_persistent,
            commands::switch_sync::switch_agent_configure,
            commands::switch_sync::switch_agent_run_scan,
            commands::switch_sync::switch_agent_run_sync,
            commands::switch_sync::switch_agent_force_pull,
            commands::switch_sync::switch_agent_force_push,
            commands::switch_sync::switch_agent_install_wrappers,
            commands::switch_sync::switch_agent_remove_wrappers,
            commands::switch_sync::switch_agent_set_watch_service,
            commands::switch_sync::switch_agent_list_game_profiles,
            commands::switch_sync::switch_agent_set_game_profile,
            // steam & local environment (engine nativa, sem SRM)
            commands::srm::steam_detect,
            commands::srm::local_pick_directory,
            commands::srm::steam_preview_desktop_launchers,
            commands::srm::steam_apply_desktop_launchers,
            commands::srm::steam_inspect_proton_health,
            commands::srm::steam_repair_proton_health,
            // webdav
            commands::webdav::webdav_get_profile,
            commands::webdav::webdav_save_and_test,
            commands::webdav::webdav_disconnect,
            commands::webdav::webdav_pairing_start,
            commands::webdav::webdav_pairing_poll,
            commands::webdav::webdav_pair_from_panel,
            commands::webdav::webdav_test_subpath,
            // storage libraries
            commands::storage_libraries::storage_list_system_disks,
            commands::storage_libraries::storage_list_libraries,
            commands::storage_libraries::storage_add_library,
            commands::storage_libraries::storage_update_library,
            commands::storage_libraries::storage_remove_library,
            commands::storage_libraries::storage_set_default_library,
            commands::storage_libraries::storage_sync_agent_roots,
            commands::storage_libraries::storage_scan_library,
            commands::storage_libraries::storage_open_library_dir,
            commands::storage_libraries::storage_provision_prefix,
            commands::storage_libraries::storage_detect_legacy_dirs,
            // prefixes & compatibility
            commands::prefixes::prefix_list_all,
            commands::prefixes::prefix_compute_sizes,
            commands::prefixes::prefix_list_proton_tools,
            commands::prefixes::prefix_create,
            commands::prefixes::prefix_assign_game,
            commands::prefixes::prefix_set_proton_tool,
            commands::prefixes::prefix_clone,
            commands::prefixes::prefix_repair,
            commands::prefixes::prefix_remove,
            commands::prefixes::prefix_open_dir,
            // game installation & steam automation engine
            commands::game_automation::game_pick_source_file,
            commands::game_automation::game_inspect_source,
            commands::game_automation::game_extract_archive,
            commands::game_automation::game_run_windows_installer,
            commands::game_automation::game_lookup_ludusavi_titles,
            commands::game_automation::game_search_sgdb_artwork,
            commands::game_automation::game_fetch_image_preview,
            commands::game_automation::game_commit_pipeline,
            commands::game_automation::game_list_detected,
            commands::game_automation::game_scan_detected_now,
            commands::game_automation::game_dismiss_detected,
            commands::game_automation::steam_list_pending_queue,
            commands::game_automation::steam_remove_pending_queue_item,
            commands::game_automation::steam_shutdown_and_apply_queue,
            commands::game_automation::desktop_launchers_sync_now,
            commands::game_automation::automation_settings_get,
            commands::game_automation::automation_settings_set,
            commands::game_automation::sgdb_key_set,
            commands::game_automation::sgdb_key_clear,
            commands::game_automation::game_list_removed_folders,
            commands::game_automation::game_inspect_uninstall,
            commands::game_automation::game_uninstall_from_pc,
        ])
        .run(tauri::generate_context!())
        .expect("erro ao executar o MemCard Desktop");
}
