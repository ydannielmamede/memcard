use std::path::PathBuf;
use std::sync::Arc;

use tauri::{AppHandle, State};

use crate::application::state::AppState;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    AutomationSettingsSnapshotDto, AutomationSettingsUpdateDto, DesktopLauncherApplyResultDto,
    DetectedLibraryGameDto, GameCommitPipelineInputDto, GameCommitPipelineResultDto,
    GameExtractArchiveInputDto, GameExtractArchiveResultDto, GameInstallerRunResultDto,
    GameRunInstallerInputDto, GameSourceInspectionDto, GameUninstallInputDto,
    GameUninstallInspectDto, GameUninstallResultDto, LudusaviMatchDto, PendingSteamShortcutDto,
    RemovedLibraryGameDto, SgdbArtworkBundleDto, SteamQueueApplyResultDto,
    CREDENTIAL_REF_SGDB_API_KEY,
};
use crate::infrastructure::local::activity_monitor::scan_libraries_for_new_games;
use crate::infrastructure::local::game_installer::{
    extract_game_archive, inspect_game_source, pick_source_file, run_windows_installer_via_proton,
};
use crate::infrastructure::local::ludusavi_manifest::lookup_ludusavi_titles;
use crate::infrastructure::local::srm::{
    detect_steam_env, sync_desktop_launchers_with_options,
};
use crate::infrastructure::local::pc_agent::is_steam_running;
use crate::infrastructure::local::steam_shortcuts_engine::{
    backfill_missing_steam_grid_artwork, commit_game_pipeline, list_pending_steam_queue_dtos,
    shutdown_and_apply_steam_queue,
};
use crate::infrastructure::network::sgdb_client::{
    fetch_image_preview_data_url, search_sgdb_artwork, sgdb_auth_status,
};

fn default_desktop_dirs() -> (PathBuf, PathBuf) {
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/"));
    let data_home = std::env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home.join(".local/share"));
    let apps_dir = data_home.join("applications");
    let desktop_dir = std::env::var_os("XDG_DESKTOP_DIR")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home.join("Desktop"));
    (apps_dir, desktop_dir)
}

#[tauri::command]
pub async fn game_pick_source_file(
    mode: String,
    initial_dir: Option<String>,
) -> Result<Option<String>, CommandErrorDto> {
    pick_source_file(&mode, initial_dir.as_deref())
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn game_inspect_source(
    path: String,
    kind_hint: Option<String>,
) -> Result<GameSourceInspectionDto, CommandErrorDto> {
    tokio::task::spawn_blocking(move || {
        inspect_game_source(&path, kind_hint.as_deref()).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_extract_archive(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    input: GameExtractArchiveInputDto,
) -> Result<GameExtractArchiveResultDto, CommandErrorDto> {
    extract_game_archive(&state, Some(app), input)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn game_run_windows_installer(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    input: GameRunInstallerInputDto,
) -> Result<GameInstallerRunResultDto, CommandErrorDto> {
    run_windows_installer_via_proton(&state, Some(app), input)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn game_lookup_ludusavi_titles(
    state: State<'_, Arc<AppState>>,
    query: String,
) -> Result<Vec<LudusaviMatchDto>, CommandErrorDto> {
    let res_dir = state.resource_dir();
    tokio::task::spawn_blocking(move || Ok(lookup_ludusavi_titles(&query, res_dir.as_deref())))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_search_sgdb_artwork(
    state: State<'_, Arc<AppState>>,
    query: String,
) -> Result<SgdbArtworkBundleDto, CommandErrorDto> {
    search_sgdb_artwork(&state, &query).await.map_err(Into::into)
}

#[tauri::command]
pub async fn game_fetch_image_preview(source: String) -> Result<String, CommandErrorDto> {
    fetch_image_preview_data_url(&source)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn game_commit_pipeline(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
    input: GameCommitPipelineInputDto,
) -> Result<GameCommitPipelineResultDto, CommandErrorDto> {
    commit_game_pipeline(&state, Some(app), input)
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn game_list_detected(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<DetectedLibraryGameDto>, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        st.repo
            .list_detected_library_games(Some("detected"))
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_scan_detected_now(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<DetectedLibraryGameDto>, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        let _ = scan_libraries_for_new_games(&st, None);
        st.repo
            .list_detected_library_games(Some("detected"))
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_dismiss_detected(
    state: State<'_, Arc<AppState>>,
    id: String,
) -> Result<(), CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        st.repo
            .set_detected_library_game_status(&id, "ignored")
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_list_pending_queue(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<PendingSteamShortcutDto>, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || list_pending_steam_queue_dtos(&st).map_err(Into::into))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_remove_pending_queue_item(
    state: State<'_, Arc<AppState>>,
    id: String,
) -> Result<(), CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        st.repo.remove_pending_steam_shortcut(&id).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn steam_shutdown_and_apply_queue(
    state: State<'_, Arc<AppState>>,
    reopen_steam: Option<bool>,
) -> Result<SteamQueueApplyResultDto, CommandErrorDto> {
    shutdown_and_apply_steam_queue(&state, reopen_steam.unwrap_or(false))
        .await
        .map_err(Into::into)
}

#[tauri::command]
pub async fn desktop_launchers_sync_now(
    state: State<'_, Arc<AppState>>,
) -> Result<DesktopLauncherApplyResultDto, CommandErrorDto> {
    let settings = state.repo.get_settings().unwrap_or_default();
    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    let (apps_dir, desktop_dir) = default_desktop_dirs();
    let pending_ids: Vec<String> = state
        .repo
        .list_pending_steam_shortcuts(Some("pending"))
        .unwrap_or_default()
        .into_iter()
        .map(|r| r.app_id)
        .collect();
    if !steam_roots.is_empty() {
        let _ = backfill_missing_steam_grid_artwork(&state, &steam_roots, !is_steam_running()).await;
    }
    sync_desktop_launchers_with_options(
        &state,
        &steam_roots,
        &apps_dir,
        &desktop_dir,
        settings.create_desktop_icons_on_desktop,
        settings.clean_orphan_desktop_launchers,
        &pending_ids,
        true,
    )
    .await
    .map_err(Into::into)
}

fn build_automation_settings_snapshot(state: &AppState) -> Result<AutomationSettingsSnapshotDto, CommandErrorDto> {
    let settings = state.repo.get_settings().map_err(CommandErrorDto::from)?;
    let sgdb = sgdb_auth_status(state);
    Ok(AutomationSettingsSnapshotDto {
        auto_import_detected_games: settings.auto_import_detected_games,
        auto_sync_desktop_launchers: settings.auto_sync_desktop_launchers,
        create_desktop_icons_on_desktop: settings.create_desktop_icons_on_desktop,
        clean_orphan_desktop_launchers: settings.clean_orphan_desktop_launchers,
        sgdb_has_keyring_key: sgdb.has_keyring_key,
        sgdb_has_server_proxy: sgdb.has_server_proxy,
        sgdb_active_source: sgdb.active_source,
    })
}

#[tauri::command]
pub async fn automation_settings_get(
    state: State<'_, Arc<AppState>>,
) -> Result<AutomationSettingsSnapshotDto, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || build_automation_settings_snapshot(&st))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn automation_settings_set(
    state: State<'_, Arc<AppState>>,
    update: AutomationSettingsUpdateDto,
) -> Result<AutomationSettingsSnapshotDto, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        let mut settings = st.repo.get_settings().map_err(CommandErrorDto::from)?;
        if let Some(v) = update.auto_import_detected_games {
            settings.auto_import_detected_games = v;
        }
        if let Some(v) = update.auto_sync_desktop_launchers {
            settings.auto_sync_desktop_launchers = v;
        }
        if let Some(v) = update.create_desktop_icons_on_desktop {
            settings.create_desktop_icons_on_desktop = v;
        }
        if let Some(v) = update.clean_orphan_desktop_launchers {
            settings.clean_orphan_desktop_launchers = v;
        }
        st.repo.save_settings(&settings).map_err(CommandErrorDto::from)?;
        build_automation_settings_snapshot(&st)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn sgdb_key_set(
    state: State<'_, Arc<AppState>>,
    api_key: String,
) -> Result<AutomationSettingsSnapshotDto, CommandErrorDto> {
    let clean = api_key.trim().to_string();
    if clean.is_empty() {
        return Err(DomainError::Validation("Informe uma chave API do SteamGridDB válida.".into()).to_dto());
    }
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        st.credentials
            .store(CREDENTIAL_REF_SGDB_API_KEY, &clean)
            .map_err(CommandErrorDto::from)?;
        build_automation_settings_snapshot(&st)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn sgdb_key_clear(
    state: State<'_, Arc<AppState>>,
) -> Result<AutomationSettingsSnapshotDto, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        st.credentials
            .delete(CREDENTIAL_REF_SGDB_API_KEY)
            .map_err(CommandErrorDto::from)?;
        build_automation_settings_snapshot(&st)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_list_removed_folders(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<RemovedLibraryGameDto>, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        crate::infrastructure::local::game_uninstall::list_removed_library_games(&st)
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_inspect_uninstall(
    state: State<'_, Arc<AppState>>,
    game_name: String,
    app_id: Option<String>,
) -> Result<GameUninstallInspectDto, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        crate::infrastructure::local::game_uninstall::inspect_game_for_uninstall(
            &st,
            &game_name,
            app_id.as_deref(),
        )
        .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}

#[tauri::command]
pub async fn game_uninstall_from_pc(
    state: State<'_, Arc<AppState>>,
    input: GameUninstallInputDto,
) -> Result<GameUninstallResultDto, CommandErrorDto> {
    let st = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        crate::infrastructure::local::game_uninstall::uninstall_game_from_pc(&st, input)
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna: {e}")).to_dto())?
}
