use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

use chrono::Utc;
use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Runtime};
use uuid::Uuid;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    GameCommitPipelineInputDto, GameCommitPipelineResultDto, GamePrefixBindingRecord,
    PendingSteamShortcutDto, PendingSteamShortcutRecord, SteamQueueApplyResultDto,
};
use crate::infrastructure::filesystem::path_safety::{ensure_within_root, slugify};
use crate::infrastructure::local::pc_agent::{
    default_pc_agent_binary_path, default_pc_agent_config_path, is_steam_running,
    sanitize_std_command, upsert_preregistered_pc_game, PreRegisteredPcGameSpec,
};
use crate::infrastructure::local::prefixes::{
    list_installed_proton_tools, make_game_key,
};
use crate::infrastructure::local::proton_health::set_compat_tool_mapping_in_config_vdf;
use crate::infrastructure::local::srm::{
    detect_steam_env, is_valid_image_magic, steam_rungameid_64,
    sync_desktop_launchers_with_options, write_file_atomic,
};
use crate::infrastructure::local::storage_libraries::agent_sync::sync_ludusavi_with_extra_prefixes;
use crate::infrastructure::local::storage_libraries::disks::parse_proc_mounts;
use crate::infrastructure::local::storage_libraries::workflows::provision_isolated_prefix;
use crate::infrastructure::local::storage_libraries::{SUBDIR_PC_GAMES, SUBDIR_RECOMPS};
use crate::infrastructure::local::switch_agent::{
    default_switch_agent_binary_path, default_switch_agent_config_path, upsert_native_recomp_game,
};
use crate::infrastructure::local::vdf::{
    compute_steam_shortcut_app_id, parse_shortcuts_file, update_shortcut_icon_in_vdf,
    upsert_shortcut_in_vdf, upsert_steam_compat_data_path, ShortcutUpsertSpec,
};
use crate::infrastructure::network::sgdb_client::{
    detect_image_extension_from_magic, download_and_validate_image, find_cached_sgdb_icon,
    icon_cache_dir, search_sgdb_artwork,
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PendingShortcutPayload {
    pub app_id: u32,
    pub game_name: String,
    pub game_kind: String, // "windows" | "native_recomp"
    pub exe_path: String,
    pub start_dir: String,
    pub prefix_path: Option<String>,
    pub proton_tool_id: Option<String>,
    pub arm_auto_sync: bool,
    pub icon_path: Option<String>,
    pub detected_game_id: Option<String>,
}

/// Descobre pastas `userdata/<numeric_id>/config` válidas (ignorando `0` e `anonymous`).
pub fn discover_steam_account_config_dirs(steam_roots: &[PathBuf]) -> Vec<PathBuf> {
    let mut out = Vec::new();
    for root in steam_roots {
        let userdata = root.join("userdata");
        let Ok(entries) = fs::read_dir(&userdata) else {
            continue;
        };
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if name == "0" || name.eq_ignore_ascii_case("anonymous") {
                continue;
            }
            if !name.bytes().all(|b| b.is_ascii_digit()) {
                continue;
            }
            let cfg_dir = entry.path().join("config");
            if cfg_dir.is_dir() {
                out.push(cfg_dir);
            }
        }
    }
    out
}

/// Monta `LaunchOptions` no formato exato reconhecido por `pc-save-sync` / `switch-pc-sync`.
pub fn compose_launch_options(
    game_name: &str,
    game_kind: &str,
    exe_path: &str,
    prefix_path: Option<&str>,
    arm_auto_sync: bool,
) -> (String, String, String) {
    let start_dir = Path::new(exe_path)
        .parent()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_default();

    if game_kind == "native_recomp" {
        let switch_bin = default_switch_agent_binary_path();
        if arm_auto_sync && switch_bin.is_file() {
            return (
                switch_bin.to_string_lossy().into_owned(),
                start_dir,
                format!("--wrap-auto -- \"{exe_path}\""),
            );
        }
        return (exe_path.to_string(), start_dir, String::new());
    }

    let mut launch_opts = String::new();
    if arm_auto_sync {
        let pc_bin = default_pc_agent_binary_path();
        let bin_str = pc_bin.to_string_lossy();
        let safe_name = game_name.replace('"', "\\\"");
        launch_opts = format!("\"{bin_str}\" --game \"{safe_name}\" --wrap -- %command%");
    }
    if let Some(pfx) = prefix_path.map(str::trim).filter(|s| !s.is_empty()) {
        launch_opts = upsert_steam_compat_data_path(&launch_opts, Some(pfx), false);
    }
    (exe_path.to_string(), start_dir, launch_opts)
}

fn read_local_image_validated(path_str: &str) -> AppResult<(Vec<u8>, String)> {
    let p = Path::new(path_str.trim());
    if !p.is_file() {
        return Err(DomainError::NotFound(format!(
            "Arquivo de imagem não encontrado: {}",
            p.display()
        )));
    }
    let bytes = fs::read(p)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao ler imagem local: {err}")))?;
    let ext = detect_image_extension_from_magic(&bytes).ok_or_else(|| {
        DomainError::Validation("Imagem local não possui assinatura válida (PNG/JPG/ICO/WebP).".into())
    })?;
    Ok((bytes, ext.to_string()))
}

async fn save_grid_artwork_for_accounts(
    account_dirs: &[PathBuf],
    app_id: &str,
    input: &GameCommitPipelineInputDto,
) -> (usize, Option<PathBuf>, Vec<String>) {
    let mut written = 0usize;
    let mut warnings = Vec::new();
    let mut resolved_icon: Option<PathBuf> = None;

    let mut assets: Vec<(&str, Option<(Vec<u8>, String)>)> = Vec::new();

    if let Some(ref local_cov) = input.local_cover_path {
        match read_local_image_validated(local_cov) {
            Ok(pair) => assets.push(("p", Some(pair))),
            Err(e) => warnings.push(format!("Capa local ignorada: {e}")),
        }
    } else if let Some(ref url) = input.cover_url {
        match download_and_validate_image(url).await {
            Ok(pair) => assets.push(("p", Some(pair))),
            Err(e) => warnings.push(format!("Falha ao baixar capa vertical: {e}")),
        }
    }

    if let Some(ref url) = input.horizontal_grid_url {
        match download_and_validate_image(url).await {
            Ok(pair) => assets.push(("", Some(pair))),
            Err(e) => warnings.push(format!("Falha ao baixar capa horizontal: {e}")),
        }
    }
    if let Some(ref url) = input.hero_url {
        match download_and_validate_image(url).await {
            Ok(pair) => assets.push(("_hero", Some(pair))),
            Err(e) => warnings.push(format!("Falha ao baixar hero: {e}")),
        }
    }
    if let Some(ref url) = input.logo_url {
        match download_and_validate_image(url).await {
            Ok(pair) => assets.push(("_logo", Some(pair))),
            Err(e) => warnings.push(format!("Falha ao baixar logo: {e}")),
        }
    }

    let icon_pair = if let Some(ref local_ico) = input.local_icon_path {
        match read_local_image_validated(local_ico) {
            Ok(pair) => Some(pair),
            Err(e) => {
                warnings.push(format!("Ícone local ignorado: {e}"));
                None
            }
        }
    } else if let Some(ref url) = input.icon_url {
        match download_and_validate_image(url).await {
            Ok(pair) => Some(pair),
            Err(e) => {
                warnings.push(format!("Falha ao baixar ícone real: {e}"));
                None
            }
        }
    } else {
        None
    };

    if let Some((ref bytes, ref ext)) = icon_pair {
        let cached = icon_cache_dir().join(format!("{app_id}_icon.{ext}"));
        if write_file_atomic(&cached, bytes, Some(0o644)).is_ok() {
            resolved_icon = Some(cached);
        }
        assets.push(("_icon", Some((bytes.clone(), ext.clone()))));
    }

    for cfg_dir in account_dirs {
        let grid_dir = cfg_dir.join("grid");
        for (suffix, data) in &assets {
            let Some((bytes, ext)) = data else { continue };
            let target = grid_dir.join(format!("{app_id}{suffix}.{ext}"));
            if write_file_atomic(&target, bytes, Some(0o644)).is_ok() {
                written += 1;
                if *suffix == "_icon" && resolved_icon.is_none() {
                    resolved_icon = Some(target);
                }
            }
        }
    }

    (written, resolved_icon, warnings)
}

fn apply_single_shortcut_payload(
    steam_roots: &[PathBuf],
    account_dirs: &[PathBuf],
    payload: &PendingShortcutPayload,
) -> AppResult<(usize, usize)> {
    let (final_exe, start_dir, launch_options) = compose_launch_options(
        &payload.game_name,
        &payload.game_kind,
        &payload.exe_path,
        payload.prefix_path.as_deref(),
        payload.arm_auto_sync,
    );

    let spec = ShortcutUpsertSpec {
        app_id: payload.app_id,
        app_name: payload.game_name.clone(),
        exe: final_exe,
        start_dir: if payload.start_dir.trim().is_empty() {
            start_dir
        } else {
            payload.start_dir.clone()
        },
        icon: payload.icon_path.clone().unwrap_or_default(),
        launch_options,
        tags: vec!["MemCard".to_string()],
    };

    let mut shortcuts_updated = 0usize;
    for cfg_dir in account_dirs {
        let sc_path = cfg_dir.join("shortcuts.vdf");
        if upsert_shortcut_in_vdf(&sc_path, &spec)? {
            shortcuts_updated += 1;
        }
    }

    let mut compat_updated = 0usize;
    if payload.game_kind == "windows" {
        let tool = payload
            .proton_tool_id
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty());
        if let Some(tool_id) = tool {
            let app_id_str = payload.app_id.to_string();
            for root in steam_roots {
                let cfg_vdf = root.join("config/config.vdf");
                if cfg_vdf.is_file() {
                    if set_compat_tool_mapping_in_config_vdf(&cfg_vdf, &app_id_str, Some(tool_id))?
                    {
                        compat_updated += 1;
                    }
                }
            }
        }
    }

    Ok((shortcuts_updated, compat_updated))
}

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

pub fn should_autofetch_sgdb_artwork(input: &GameCommitPipelineInputDto) -> bool {
    input.cover_url.is_none()
        && input.horizontal_grid_url.is_none()
        && input.hero_url.is_none()
        && input.logo_url.is_none()
        && input.icon_url.is_none()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MissingGridSlots {
    pub vertical: bool,
    pub horizontal: bool,
    pub hero: bool,
    pub logo: bool,
    pub icon: bool,
}

impl MissingGridSlots {
    pub fn any(&self) -> bool {
        self.vertical || self.horizontal || self.hero || self.logo || self.icon
    }
}

fn find_valid_grid_asset(grid_dir: &Path, app_id: &str, suffix: &str, exts: &[&str]) -> Option<PathBuf> {
    for ext in exts {
        let candidate = grid_dir.join(format!("{app_id}{suffix}.{ext}"));
        if candidate.is_file() && is_valid_image_magic(&candidate) {
            return Some(candidate);
        }
    }
    None
}

pub fn missing_grid_slots(grid_dir: &Path, app_id: &str) -> MissingGridSlots {
    let img_exts = ["png", "jpg", "jpeg", "webp"];
    let icon_exts = ["ico", "png", "jpg", "jpeg", "webp"];
    MissingGridSlots {
        vertical: find_valid_grid_asset(grid_dir, app_id, "p", &img_exts).is_none(),
        horizontal: find_valid_grid_asset(grid_dir, app_id, "", &img_exts).is_none(),
        hero: find_valid_grid_asset(grid_dir, app_id, "_hero", &img_exts).is_none(),
        logo: find_valid_grid_asset(grid_dir, app_id, "_logo", &img_exts).is_none(),
        icon: find_valid_grid_asset(grid_dir, app_id, "_icon", &icon_exts).is_none(),
    }
}

/// Faz backfill somente de artes ausentes em `config/grid/` e opcionalmente preenche `icon` vazio em `shortcuts.vdf`.
/// Nunca sobrescreve imagens válidas existentes. Retorna `(grid_files_written, icons_updated_in_vdf)`.
pub async fn backfill_missing_steam_grid_artwork(
    state: &AppState,
    steam_roots: &[PathBuf],
    allow_vdf_icon_write: bool,
) -> (usize, usize) {
    let account_dirs = discover_steam_account_config_dirs(steam_roots);
    if account_dirs.is_empty() {
        return (0, 0);
    }

    let mut grid_written = 0usize;
    let mut icons_updated = 0usize;
    let mut search_cache: std::collections::HashMap<
        String,
        Option<crate::domain::models::SgdbArtworkBundleDto>,
    > = std::collections::HashMap::new();

    for cfg_dir in &account_dirs {
        let sc_path = cfg_dir.join("shortcuts.vdf");
        let Ok(entries) = parse_shortcuts_file(&sc_path) else {
            continue;
        };
        let grid_dir = cfg_dir.join("grid");
        let can_write_vdf = allow_vdf_icon_write && !is_steam_running();

        for entry in entries {
            let missing = missing_grid_slots(&grid_dir, &entry.app_id);
            let icon_field_missing = entry.icon.trim().is_empty()
                || !Path::new(entry.icon.trim()).is_file();

            if !missing.any() && (!icon_field_missing || !can_write_vdf) {
                continue;
            }

            let mut resolved_icon_path = find_cached_sgdb_icon(&entry.app_id)
                .or_else(|| find_valid_grid_asset(&grid_dir, &entry.app_id, "_icon", &["ico", "png", "jpg", "jpeg", "webp"]));

            if missing.any() {
                let cache_key = entry.name.trim().to_ascii_lowercase();
                let bundle_opt = if let Some(cached) = search_cache.get(&cache_key) {
                    cached.clone()
                } else {
                    let fetched = search_sgdb_artwork(state, &entry.name).await.ok();
                    search_cache.insert(cache_key, fetched.clone());
                    fetched
                };

                if let Some(bundle) = bundle_opt {
                    let slots: [(&str, bool, Option<&str>); 5] = [
                        (
                            "p",
                            missing.vertical,
                            bundle.vertical_grids.first().map(|a| a.url.as_str()),
                        ),
                        (
                            "",
                            missing.horizontal,
                            bundle.horizontal_grids.first().map(|a| a.url.as_str()),
                        ),
                        (
                            "_hero",
                            missing.hero,
                            bundle.heroes.first().map(|a| a.url.as_str()),
                        ),
                        (
                            "_logo",
                            missing.logo,
                            bundle.logos.first().map(|a| a.url.as_str()),
                        ),
                        (
                            "_icon",
                            missing.icon,
                            bundle.icons.first().map(|a| a.url.as_str()),
                        ),
                    ];

                    for (suffix, is_missing, url_opt) in slots {
                        if !is_missing {
                            continue;
                        }
                        if suffix == "_icon" {
                            if let Some(existing_cached) = find_cached_sgdb_icon(&entry.app_id) {
                                if let Ok(bytes) = fs::read(&existing_cached) {
                                    if let Some(ext) = detect_image_extension_from_magic(&bytes) {
                                        let target = grid_dir.join(format!("{}_icon.{ext}", entry.app_id));
                                        if write_file_atomic(&target, &bytes, Some(0o644)).is_ok() {
                                            grid_written += 1;
                                            resolved_icon_path = Some(existing_cached);
                                            continue;
                                        }
                                    }
                                }
                            }
                        }
                        let Some(url) = url_opt else {
                            continue;
                        };
                        if let Ok((bytes, ext)) = download_and_validate_image(url).await {
                            let target = grid_dir.join(format!("{}{suffix}.{ext}", entry.app_id));
                            if write_file_atomic(&target, &bytes, Some(0o644)).is_ok() {
                                grid_written += 1;
                            }
                            if suffix == "_icon" {
                                let cached = icon_cache_dir().join(format!("{}_icon.{ext}", entry.app_id));
                                if write_file_atomic(&cached, &bytes, Some(0o644)).is_ok() {
                                    resolved_icon_path = Some(cached);
                                } else if resolved_icon_path.is_none() {
                                    resolved_icon_path = Some(target);
                                }
                            }
                        }
                    }
                }
            }

            if can_write_vdf && icon_field_missing {
                if let Some(icon_p) = resolved_icon_path {
                    let icon_str = icon_p.to_string_lossy();
                    if update_shortcut_icon_in_vdf(&sc_path, &entry.app_id, &icon_str).unwrap_or(false) {
                        icons_updated += 1;
                    }
                }
            }
        }
    }

    (grid_written, icons_updated)
}

/// Orquestra o pipeline completo de 1 clique:
/// (movimentação opcional) -> prefixo isolado -> pré-registro Auto Sync -> artes grid -> Steam/fila -> .desktop.
pub async fn commit_game_pipeline<R: Runtime>(
    state: &AppState,
    _app: Option<AppHandle<R>>,
    mut input: GameCommitPipelineInputDto,
) -> AppResult<GameCommitPipelineResultDto> {
    let game_name = input.game_name.trim().to_string();
    if game_name.is_empty() {
        return Err(DomainError::Validation("Informe o nome do jogo na Steam.".into()));
    }
    let game_kind = if input.game_kind == "native_recomp" {
        "native_recomp".to_string()
    } else {
        "windows".to_string()
    };

    let mut exe_path = PathBuf::from(input.exe_path.trim());
    if !exe_path.is_file() {
        return Err(DomainError::NotFound(format!(
            "Executável não encontrado: {}",
            exe_path.display()
        )));
    }
    let mut warnings = Vec::new();

    // 1. Movimentação opcional para MemCardLibrary
    if let Some(ref move_lib_id) = input.move_to_library_id.as_deref().filter(|s| !s.trim().is_empty()) {
        if let Some(lib) = state.repo.get_storage_library(move_lib_id)? {
            let subdir = if game_kind == "native_recomp" {
                SUBDIR_RECOMPS
            } else {
                SUBDIR_PC_GAMES
            };
            let lib_root = PathBuf::from(&lib.root_path);
            if let Some(src_dir) = exe_path.parent().map(Path::to_path_buf) {
                let target_dir = ensure_within_root(
                    &lib_root,
                    &lib_root.join(subdir).join(slugify(&game_name)),
                )?;
                if !src_dir.starts_with(&lib_root) && !target_dir.exists() {
                    if let Some(parent) = target_dir.parent() {
                        let _ = fs::create_dir_all(parent);
                    }
                    match fs::rename(&src_dir, &target_dir) {
                        Ok(()) => {
                            if let Some(fname) = exe_path.file_name() {
                                exe_path = target_dir.join(fname);
                            }
                        }
                        Err(e) => warnings.push(format!(
                            "Não foi possível mover a pasta (mantida no local atual): {e}"
                        )),
                    }
                }
            }
        }
    }

    let exe_str = exe_path.to_string_lossy().into_owned();
    let start_dir = input
        .start_dir
        .clone()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| {
            exe_path
                .parent()
                .map(|p| p.to_string_lossy().into_owned())
                .unwrap_or_default()
        });

    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.iter().map(PathBuf::from).collect();
    let account_dirs = discover_steam_account_config_dirs(&steam_roots);

    // 2. Prefixo isolado (quando Windows/Proton)
    let mut prefix_path_opt: Option<String> = None;
    let mut chosen_proton: Option<String> = input
        .proton_tool_id
        .clone()
        .filter(|s| !s.trim().is_empty());

    if game_kind == "windows" {
        if chosen_proton.is_none() {
            let tools = list_installed_proton_tools(&steam_roots);
            chosen_proton = tools
                .iter()
                .find(|t| t.is_default_recommended)
                .or_else(|| tools.iter().find(|t| t.healthy))
                .map(|t| t.id.clone());
        }

        match input.prefix_mode.as_str() {
            "isolated_library" => {
                let target_lib = if let Some(ref lib_id) = input.prefix_library_id {
                    state.repo.get_storage_library(lib_id)?
                } else {
                    state
                        .repo
                        .list_storage_libraries()?
                        .into_iter()
                        .find(|l| l.is_default && l.subdirs.prefixes)
                };
                if let Some(lib) = target_lib {
                    let mounts = fs::read_to_string("/proc/mounts")
                        .map(|s| parse_proc_mounts(&s))
                        .unwrap_or_default();
                    match provision_isolated_prefix(&lib, &game_name, &mounts, Path::new("/sys/block")) {
                        Ok((_slug, pfx_root, _pfx, _created)) => {
                            let pfx_str = pfx_root.to_string_lossy().into_owned();
                            prefix_path_opt = Some(pfx_str.clone());
                            let libraries =
                                crate::infrastructure::local::prefixes::load_enriched_libraries(
                                    state,
                                );
                            let mut extra_prefixes: Vec<String> = state
                                .repo
                                .list_game_prefix_bindings()
                                .unwrap_or_default()
                                .into_iter()
                                .filter_map(|b| b.prefix_path)
                                .collect();
                            extra_prefixes.push(pfx_str);
                            let _ = sync_ludusavi_with_extra_prefixes(
                                &libraries,
                                &extra_prefixes,
                                &crate::infrastructure::local::storage_libraries::agent_sync::AgentConfigPaths::from_env().ludusavi_config,
                            );
                        }
                        Err(e) => warnings.push(format!("Prefixo isolado não criado: {e}")),
                    }
                }
            }
            "shared_existing" => {
                if let Some(ref existing) = input.existing_prefix_path {
                    if !existing.trim().is_empty() {
                        prefix_path_opt = Some(existing.trim().to_string());
                    }
                }
            }
            _ => {}
        }
    }

    // 3. Cálculo oficial AppID CRC32 e LaunchID64
    let (launch_exe_for_id, _, _) = compose_launch_options(
        &game_name,
        &game_kind,
        &exe_str,
        prefix_path_opt.as_deref(),
        input.arm_auto_sync,
    );
    let app_id_u32 = compute_steam_shortcut_app_id(&launch_exe_for_id, &game_name);
    let app_id_str = app_id_u32.to_string();
    let launch_id_str = steam_rungameid_64(&app_id_str)
        .map(|id| id.to_string())
        .unwrap_or_else(|| app_id_str.clone());

    // 4. Artes SteamGridDB / locais -> grid/
    if should_autofetch_sgdb_artwork(&input) {
        match search_sgdb_artwork(state, &game_name).await {
            Ok(bundle) => {
                if input.local_cover_path.is_none() && input.cover_url.is_none() {
                    input.cover_url = bundle.vertical_grids.first().map(|a| a.url.clone());
                }
                if input.horizontal_grid_url.is_none() {
                    input.horizontal_grid_url =
                        bundle.horizontal_grids.first().map(|a| a.url.clone());
                }
                if input.hero_url.is_none() {
                    input.hero_url = bundle.heroes.first().map(|a| a.url.clone());
                }
                if input.logo_url.is_none() {
                    input.logo_url = bundle.logos.first().map(|a| a.url.clone());
                }
                if input.local_icon_path.is_none() && input.icon_url.is_none() {
                    input.icon_url = bundle.icons.first().map(|a| a.url.clone());
                }
                if bundle.source == "none"
                    || (input.cover_url.is_none()
                        && input.horizontal_grid_url.is_none()
                        && input.hero_url.is_none()
                        && input.logo_url.is_none()
                        && input.icon_url.is_none())
                {
                    warnings.push(format!(
                        "Nenhuma arte SteamGridDB encontrada automaticamente para '{game_name}' (fonte: {}).",
                        bundle.source
                    ));
                }
            }
            Err(e) => warnings.push(format!(
                "Busca automática de artes SteamGridDB falhou para '{game_name}': {e}"
            )),
        }
    }

    let (grid_files_written, resolved_icon, art_warnings) =
        save_grid_artwork_for_accounts(&account_dirs, &app_id_str, &input).await;
    warnings.extend(art_warnings);

    // 5. Pré-registro imediato no agente correto
    let first_sc_path = account_dirs
        .first()
        .map(|d| d.join("shortcuts.vdf").to_string_lossy().into_owned())
        .unwrap_or_default();

    if game_kind == "native_recomp" {
        let jksv = input
            .switch_jksv_folder
            .as_deref()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or(&game_name);
        let custom_dir = input.custom_save_paths.first().map(String::as_str);
        if let Err(e) = upsert_native_recomp_game(
            &default_switch_agent_config_path(),
            &game_name,
            jksv,
            &exe_str,
            custom_dir,
        ) {
            warnings.push(format!("Pré-registro Switch/JKSV falhou: {e}"));
        }
    } else {
        let lud_name = input
            .ludusavi_title
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or(&game_name);
        if let Err(e) = upsert_preregistered_pc_game(
            &default_pc_agent_config_path(),
            &PreRegisteredPcGameSpec {
                name: lud_name.to_string(),
                app_id: app_id_str.clone(),
                exe_path: exe_str.clone(),
                shortcuts_vdf_path: first_sc_path,
                preferred_prefix_path: prefix_path_opt.clone(),
                custom_save_paths: input.custom_save_paths.clone(),
                wrapped: input.arm_auto_sync,
            },
        ) {
            warnings.push(format!("Pré-registro Auto Sync falhou: {e}"));
        }
    }

    // 6. Grava binding de prefixo no SQLite
    let game_key = make_game_key(
        if game_kind == "native_recomp" {
            "recomp"
        } else {
            "steam"
        },
        &game_name,
    );
    let steam_open = is_steam_running();
    if game_kind == "windows" {
        let _ = state.repo.upsert_game_prefix_binding(&GamePrefixBindingRecord {
            game_key: game_key.clone(),
            game_name: game_name.clone(),
            launcher: "steam".to_string(),
            app_id: Some(app_id_str.clone()),
            mode: input.prefix_mode.clone(),
            prefix_path: prefix_path_opt.clone(),
            library_id: input.prefix_library_id.clone(),
            proton_tool: chosen_proton.clone(),
            pending_apply: steam_open,
            updated_at: Utc::now().to_rfc3339(),
        });
    }

    let payload = PendingShortcutPayload {
        app_id: app_id_u32,
        game_name: game_name.clone(),
        game_kind: game_kind.clone(),
        exe_path: exe_str.clone(),
        start_dir,
        prefix_path: prefix_path_opt.clone(),
        proton_tool_id: chosen_proton,
        arm_auto_sync: input.arm_auto_sync,
        icon_path: resolved_icon.map(|p| p.to_string_lossy().into_owned()),
        detected_game_id: input.detected_game_id.clone(),
    };

    let mut queued_for_steam_close = false;
    let mut shortcuts_updated = 0usize;
    let mut compat_mapping_updated = 0usize;
    let mut desktop_launchers_synced = 0usize;
    let mut orphans_removed = 0usize;

    if steam_open && !input.close_steam_first {
        let now = Utc::now().to_rfc3339();
        let payload_json = serde_json::to_string(&payload).map_err(|e| {
            DomainError::Unexpected(format!("Falha ao serializar atalho pendente: {e}"))
        })?;
        state.repo.upsert_pending_steam_shortcut(&PendingSteamShortcutRecord {
            id: Uuid::new_v4().to_string(),
            game_key: game_key.clone(),
            game_name: game_name.clone(),
            app_id: app_id_str.clone(),
            game_kind: game_kind.clone(),
            payload_json,
            status: "pending".to_string(),
            last_error: None,
            created_at: now.clone(),
            updated_at: now,
        })?;
        queued_for_steam_close = true;
    } else if steam_open && input.close_steam_first {
        let now = Utc::now().to_rfc3339();
        let payload_json = serde_json::to_string(&payload).map_err(|e| {
            DomainError::Unexpected(format!("Falha ao serializar atalho pendente: {e}"))
        })?;
        state.repo.upsert_pending_steam_shortcut(&PendingSteamShortcutRecord {
            id: Uuid::new_v4().to_string(),
            game_key: game_key.clone(),
            game_name: game_name.clone(),
            app_id: app_id_str.clone(),
            game_kind: game_kind.clone(),
            payload_json,
            status: "pending".to_string(),
            last_error: None,
            created_at: now.clone(),
            updated_at: now,
        })?;
        let applied = shutdown_and_apply_steam_queue(state, input.reopen_steam).await?;
        shortcuts_updated = applied.applied_shortcuts;
        desktop_launchers_synced = applied.desktop_launchers_synced;
        orphans_removed = applied.orphans_removed;
        warnings.extend(applied.warnings);
    } else {
        match apply_single_shortcut_payload(&steam_roots, &account_dirs, &payload) {
            Ok((sc, cm)) => {
                shortcuts_updated = sc;
                compat_mapping_updated = cm;
                let _ = state.repo.mark_game_prefix_binding_applied(&game_key);
                let _ = state.repo.remove_pending_steam_shortcut_by_key(&game_key);
            }
            Err(e) => warnings.push(format!("Falha ao gravar atalho Steam: {e}")),
        }
        let settings = state.repo.get_settings().unwrap_or_default();
        if settings.auto_sync_desktop_launchers {
            let (apps_dir, desktop_dir) = default_desktop_dirs();
            let pending_ids: Vec<String> = state
                .repo
                .list_pending_steam_shortcuts(Some("pending"))
                .unwrap_or_default()
                .into_iter()
                .map(|r| r.app_id)
                .collect();
            if let Ok(sync_res) = sync_desktop_launchers_with_options(
                state,
                &steam_roots,
                &apps_dir,
                &desktop_dir,
                settings.create_desktop_icons_on_desktop,
                settings.clean_orphan_desktop_launchers,
                &pending_ids,
                true,
            )
            .await
            {
                desktop_launchers_synced = sync_res.created + sync_res.updated;
                orphans_removed = sync_res.orphans_removed;
            }
        }
    }

    if let Some(ref det_id) = input.detected_game_id {
        let _ = state
            .repo
            .set_detected_library_game_status(det_id, "configured");
    }

    Ok(GameCommitPipelineResultDto {
        app_id: app_id_str,
        launch_id: launch_id_str,
        game_name,
        game_kind,
        exe_path: exe_str,
        prefix_path: prefix_path_opt,
        queued_for_steam_close,
        shortcuts_updated,
        compat_mapping_updated,
        grid_files_written,
        desktop_launchers_synced,
        orphans_removed,
        warnings,
    })
}

pub fn list_pending_steam_queue_dtos(state: &AppState) -> AppResult<Vec<PendingSteamShortcutDto>> {
    let rows = state.repo.list_pending_steam_shortcuts(Some("pending"))?;
    Ok(rows
        .into_iter()
        .map(|r| {
            let launch_id = steam_rungameid_64(&r.app_id)
                .map(|id| id.to_string())
                .unwrap_or_else(|| r.app_id.clone());
            PendingSteamShortcutDto {
                id: r.id,
                game_key: r.game_key,
                game_name: r.game_name,
                app_id: r.app_id,
                launch_id,
                game_kind: r.game_kind,
                status: r.status,
                last_error: r.last_error,
                created_at: r.created_at,
                updated_at: r.updated_at,
            }
        })
        .collect())
}

/// Aplica todos os atalhos pendentes da fila (chamar apenas com a Steam fechada).
pub fn apply_pending_steam_shortcuts(state: &AppState) -> (usize, Vec<String>) {
    if is_steam_running() {
        return (0, Vec::new());
    }
    let Ok(pending) = state.repo.list_pending_steam_shortcuts(Some("pending")) else {
        return (0, Vec::new());
    };
    if pending.is_empty() {
        return (0, Vec::new());
    }

    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.iter().map(PathBuf::from).collect();
    let account_dirs = discover_steam_account_config_dirs(&steam_roots);
    let mut applied = 0usize;
    let mut warnings = Vec::new();

    for rec in pending {
        let Ok(payload) = serde_json::from_str::<PendingShortcutPayload>(&rec.payload_json) else {
            let _ = state.repo.set_pending_steam_shortcut_status(
                &rec.id,
                "failed",
                Some("Payload inválido."),
            );
            warnings.push(format!("Item '{}' inválido na fila Steam.", rec.game_name));
            continue;
        };
        match apply_single_shortcut_payload(&steam_roots, &account_dirs, &payload) {
            Ok((_sc, _cm)) => {
                let _ = state.repo.remove_pending_steam_shortcut(&rec.id);
                let _ = state.repo.mark_game_prefix_binding_applied(&rec.game_key);
                applied += 1;
            }
            Err(e) => {
                let msg = e.to_string();
                let _ = state
                    .repo
                    .set_pending_steam_shortcut_status(&rec.id, "failed", Some(&msg));
                warnings.push(format!("{}: {msg}", rec.game_name));
            }
        }
    }

    (applied, warnings)
}

/// Fecha a Steam graciosamente, aplica fila (atalhos + wrappers + prefixos + .desktop) e opcionalmente reabre.
pub async fn shutdown_and_apply_steam_queue(
    state: &AppState,
    reopen_steam: bool,
) -> AppResult<SteamQueueApplyResultDto> {
    if is_steam_running() {
        let mut cmd = Command::new("steam");
        sanitize_std_command(&mut cmd);
        cmd.arg("-shutdown")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        let _ = cmd.spawn();

        let mut closed = false;
        for _ in 0..60 {
            if !is_steam_running() {
                closed = true;
                break;
            }
            tokio::time::sleep(Duration::from_millis(500)).await;
        }
        if closed {
            tokio::time::sleep(Duration::from_millis(1500)).await;
            if is_steam_running() {
                closed = false;
            }
        }
        if !closed {
            return Err(DomainError::Validation(
                "A Steam ainda está em execução. Feche-a manualmente e tente novamente.".into(),
            ));
        }
    }

    let (applied_shortcuts, mut warnings) = apply_pending_steam_shortcuts(state);
    let det_dedup = detect_steam_env(&[]);
    for sc in det_dedup.shortcuts_files {
        let _ = crate::infrastructure::local::vdf::deduplicate_shortcuts_in_vdf(Path::new(&sc));
    }
    let _ = crate::infrastructure::local::prefixes::cleanup_stale_duplicate_prefix_bindings(state);
    let (applied_wrappers, _queued) =
        crate::application::use_cases::reconcile_autosync_wrappers(state, true).await;
    let applied_prefixes =
        crate::infrastructure::local::prefixes::apply_pending_prefix_bindings(state);

    let mut desktop_launchers_synced = 0usize;
    let mut orphans_removed = 0usize;
    let settings = state.repo.get_settings().unwrap_or_default();
    let det = detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    if !steam_roots.is_empty() {
        let _ = backfill_missing_steam_grid_artwork(state, &steam_roots, true).await;
    }
    if settings.auto_sync_desktop_launchers {
        let (apps_dir, desktop_dir) = default_desktop_dirs();
        match sync_desktop_launchers_with_options(
            state,
            &steam_roots,
            &apps_dir,
            &desktop_dir,
            settings.create_desktop_icons_on_desktop,
            settings.clean_orphan_desktop_launchers,
            &[],
            true,
        )
        .await
        {
            Ok(res) => {
                desktop_launchers_synced = res.created + res.updated;
                orphans_removed = res.orphans_removed;
            }
            Err(e) => warnings.push(format!("Sincronização .desktop falhou: {e}")),
        }
    }

    let mut steam_reopened = false;
    if reopen_steam {
        let mut cmd = Command::new("steam");
        sanitize_std_command(&mut cmd);
        cmd.stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        steam_reopened = cmd.spawn().is_ok();
    }

    Ok(SteamQueueApplyResultDto {
        applied_shortcuts,
        applied_wrappers,
        applied_prefixes,
        desktop_launchers_synced,
        orphans_removed,
        steam_reopened,
        warnings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn empty_commit_input() -> GameCommitPipelineInputDto {
        GameCommitPipelineInputDto {
            game_name: "Hollow Knight".to_string(),
            game_kind: "windows".to_string(),
            exe_path: "/games/Hollow Knight/hollow_knight.exe".to_string(),
            start_dir: None,
            move_to_library_id: None,
            prefix_mode: "isolated_library".to_string(),
            prefix_library_id: None,
            existing_prefix_path: None,
            proton_tool_id: None,
            ludusavi_title: None,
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
            detected_game_id: None,
            close_steam_first: false,
            reopen_steam: false,
        }
    }

    #[test]
    fn should_autofetch_sgdb_artwork_detects_missing_urls() {
        let mut input = empty_commit_input();
        assert!(should_autofetch_sgdb_artwork(&input));

        input.cover_url = Some("https://cdn2.steamgriddb.com/grid/1.png".to_string());
        assert!(!should_autofetch_sgdb_artwork(&input));
    }

    #[test]
    fn missing_grid_slots_validates_image_magic() {
        let dir = tempfile::tempdir().unwrap();
        let grid = dir.path().join("grid");
        fs::create_dir_all(&grid).unwrap();

        let all_missing = missing_grid_slots(&grid, "2448599789");
        assert!(all_missing.any());
        assert!(
            all_missing.vertical
                && all_missing.horizontal
                && all_missing.hero
                && all_missing.logo
                && all_missing.icon
        );

        let png = b"\x89PNG\r\n\x1a\nfake-png-body";
        fs::write(grid.join("2448599789p.png"), png).unwrap();
        fs::write(grid.join("2448599789_hero.png"), b"not-an-image").unwrap();
        fs::write(grid.join("2448599789_icon.ico"), [0, 0, 1, 0, 1, 0, 0, 0]).unwrap();

        let partial = missing_grid_slots(&grid, "2448599789");
        assert!(!partial.vertical);
        assert!(partial.horizontal);
        assert!(partial.hero, "invalid magic should be treated as missing");
        assert!(partial.logo);
        assert!(!partial.icon);
    }
}
