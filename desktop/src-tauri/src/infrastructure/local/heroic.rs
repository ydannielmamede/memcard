//! Monitor local do Heroic. Só invoca o agente quando a instalação ou a configuração muda.
use super::{pc_agent, srm, storage_libraries, vdf};
use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::infrastructure::filesystem::atomic::{
    atomic_write_bytes, create_timestamped_backup, map_io_error,
};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};
use tokio_util::sync::CancellationToken;

const SOURCES: &[&str] = &[
    "installed.json",
    "legendaryConfig/legendary/installed.json",
    "gog_store/installed.json",
    "nile_config/nile/installed.json",
    "nile_store/installed.json",
    "config.json",
    "store_cache/legendary_library.json",
    "store_cache/gog_library.json",
    "store_cache/nile_library.json",
];

type Snapshot = BTreeMap<PathBuf, (SystemTime, u64)>;

fn stamp(files: &mut Snapshot, path: PathBuf) {
    if let Ok(m) = path.metadata() {
        if let Ok(time) = m.modified() {
            files.insert(path, (time, m.len()));
        }
    }
}

fn snapshot(home: &Path, config_home: &Path, config: &Path) -> Snapshot {
    let mut files = Snapshot::new();
    let roots: BTreeSet<_> = [
        config_home.join("heroic"),
        home.join(".config/heroic"),
        home.join(".var/app/com.heroicgameslauncher.hgl/config/heroic"),
    ]
    .into_iter()
    .collect();
    for root in roots {
        if !root.is_dir() {
            continue;
        }
        for rel in SOURCES {
            stamp(&mut files, root.join(rel));
        }
        // Heroic also writes in place, without updating the directory timestamp.
        if let Ok(entries) = fs::read_dir(root.join("GamesConfig")) {
            for entry in entries.flatten() {
                if entry.path().extension().is_some_and(|ext| ext == "json") {
                    stamp(&mut files, entry.path());
                }
            }
        }
    }
    if !files.is_empty() {
        stamp(&mut files, config.to_owned());
    }
    files
}

fn heroic_open(root: &Path) -> bool {
    // Electron's lock is normally a dangling symlink containing the host and PID.
    root.join("SingletonLock").symlink_metadata().is_ok()
}

fn sync_install_path(home: &Path, root: &Path, destination: &Path) -> AppResult<()> {
    if heroic_open(root) || !root.join("config.json").is_file() {
        return Ok(());
    }
    let mut updates = Vec::new();
    for (relative, key) in [
        ("config.json", "/defaultSettings/defaultInstallPath"),
        ("store/config.json", "/settings/defaultInstallPath"),
    ] {
        let path = root.join(relative);
        if !path.exists() {
            continue;
        }
        if path.is_symlink() || path.parent().is_some_and(Path::is_symlink) {
            return Err(DomainError::Validation(format!(
                "Configuração do Heroic redirecionada em {}",
                path.display()
            )));
        }
        let original =
            fs::read(&path).map_err(|e| map_io_error("Falha ao ler Heroic", &path, e))?;
        let mut doc: Value = serde_json::from_slice(&original).map_err(|e| {
            DomainError::Validation(format!(
                "Configuração do Heroic inválida em {}: {e}",
                path.display()
            ))
        })?;
        let Some(value) = doc.pointer_mut(key) else {
            continue;
        };
        let Some(current) = value.as_str().map(Path::new) else {
            return Ok(());
        };
        if current == destination {
            continue;
        }
        // Preserve custom destinations selected in Heroic.
        if !current.as_os_str().is_empty()
            && current != home.join("Games/Heroic")
            && !current.ends_with("MemCardLibrary/heroic")
        {
            return Ok(());
        }
        *value = Value::String(destination.to_string_lossy().into_owned());
        let updated = serde_json::to_vec_pretty(&doc).map_err(|e| {
            DomainError::Unexpected(format!("Falha ao preparar configuração do Heroic: {e}"))
        })?;
        updates.push((path, original, updated));
    }
    for (path, original, updated) in updates {
        if heroic_open(root) || fs::read(&path).ok().as_ref() != Some(&original) {
            return Err(DomainError::Conflict(
                "O Heroic alterou a configuração durante a atualização.".into(),
            ));
        }
        create_timestamped_backup(&path, "memcard.bak")?;
        atomic_write_bytes(&path, &updated, true)?;
    }
    Ok(())
}

#[derive(Default)]
pub(super) struct Monitor {
    previous: Snapshot,
    install_state: Option<(Snapshot, Option<String>, bool)>,
    retry_at: Option<Instant>,
    preferences: Option<(bool, bool, bool)>,
}

impl Monitor {
    fn refresh_install_dirs(&mut self, state: &AppState, home: &Path, config_home: &Path) {
        let Ok(libraries) = state.repo.list_storage_libraries() else {
            return;
        };
        let mut files = Snapshot::new();
        let mut default = None;
        for library in libraries.iter().filter(|lib| lib.subdirs.pc_games) {
            let root = Path::new(&library.root_path);
            stamp(&mut files, root.join(storage_libraries::MANIFEST_FILENAME));
            stamp(&mut files, root.join(storage_libraries::SUBDIR_HEROIC));
            if library.is_default {
                default = Some(library.id.clone());
            }
        }
        let root = config_home.join("heroic");
        stamp(&mut files, root.join("config.json"));
        stamp(&mut files, root.join("store/config.json"));
        let current = (files, default, heroic_open(&root));
        if self.install_state.as_ref() == Some(&current) {
            return;
        }
        self.install_state = Some(current);
        for library in &libraries {
            let result = storage_libraries::ensure_heroic_dir(library).and_then(|dir| {
                if let Some(destination) = dir.filter(|_| library.is_default) {
                    sync_install_path(home, &root, &destination)?;
                }
                Ok(())
            });
            if let Err(error) = result {
                state.logger.info(
                    Some("heroic"),
                    &format!("Pasta do Heroic em {}. {error}", library.label),
                );
            }
        }
    }

    pub(super) async fn refresh(
        &mut self,
        state: &AppState,
        steam_running: bool,
        steam_closed: bool,
    ) -> bool {
        if self.retry_at.is_some_and(|time| time > Instant::now()) {
            return false;
        }
        let Some(home) = std::env::var_os("HOME").map(PathBuf::from) else {
            return false;
        };
        let config_home = env_path("XDG_CONFIG_HOME", home.join(".config"));
        self.refresh_install_dirs(state, &home, &config_home);
        let config = pc_agent::default_pc_agent_config_path();
        let current = snapshot(&home, &config_home, &config);
        if current.is_empty() && self.previous.is_empty() {
            return false;
        }
        let Ok(settings) = state.repo.get_settings() else {
            return false;
        };
        let prefs = (
            settings.auto_import_detected_games,
            settings.auto_sync_desktop_launchers,
            settings.create_desktop_icons_on_desktop,
        );
        if !steam_closed && current == self.previous && self.preferences == Some(prefs) {
            return false;
        }
        let binary = pc_agent::default_pc_agent_binary_path();
        if !binary.is_file() {
            return false;
        }
        let mut args = vec!["--heroic-refresh"];
        if !prefs.0 {
            args.push("--known-only");
        }
        let result = pc_agent::run_pc_agent_resolved(
            &binary,
            state.resource_dir().as_deref(),
            &args,
            Duration::from_secs(30),
            CancellationToken::new(),
        )
        .await;
        let output = match result {
            Ok(output) => output,
            Err(err) => {
                self.retry_at = Some(Instant::now() + Duration::from_secs(60));
                state.logger.info(
                    Some("heroic"),
                    &format!("Falha ao atualizar o Heroic. {err}"),
                );
                return false;
            }
        };
        // Keep the input stamps so that a concurrent installation is never lost.
        self.retry_at = None;
        self.previous = current;
        self.preferences = Some(prefs);
        if prefs.1 {
            let _ = tokio::task::spawn_blocking(move || {
                sync_launchers(&home, &config, prefs.2, steam_running, prefs.0);
            })
            .await;
        }
        output.contains("heroic-updated")
    }
}

fn env_path(key: &str, fallback: PathBuf) -> PathBuf {
    std::env::var_os(key)
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .unwrap_or(fallback)
}

fn valid_identity(runner: &str, id: &str) -> bool {
    matches!(runner, "legendary" | "gog" | "nile")
        && !id.is_empty()
        && id.len() <= 200
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

fn launch_uri(runner: &str, id: &str) -> Option<String> {
    valid_identity(runner, id).then(|| format!("heroic://launch?appName={id}&runner={runner}"))
}

// Steam keeps its original AppID and executable even after the agent detects Heroic.
pub(super) type SteamBindings<'a> = BTreeMap<(&'a str, &'a str), Option<&'a Value>>;

pub(super) fn steam_bindings(games: &[Value]) -> SteamBindings<'_> {
    let mut bindings = SteamBindings::new();
    for game in games {
        if game["launcher"] != "steam"
            || game["is_non_steam"] != true
            || !game["heroic"].is_object()
        {
            continue;
        }
        if let (Some(id), Some(exe)) = (game["app_id"].as_str(), game["exe_path"].as_str()) {
            let exe = exe.trim_matches('"');
            if !exe.is_empty() {
                bindings
                    .entry((id, exe))
                    .and_modify(|b| *b = None)
                    .or_insert(Some(&game["heroic"]));
            }
        }
    }
    bindings
}

// Only use validated store identifiers. Never copy Steam command lines into Exec.
pub(super) fn shortcut_identity(options: &str) -> Option<(&str, &str)> {
    let mut uris = options
        .split_whitespace()
        .map(|arg| arg.trim_matches(['"', '\'']))
        .filter_map(|arg| arg.strip_prefix("heroic://launch?"));
    let query = uris.next()?;
    if uris.next().is_some() {
        return None;
    }
    let mut id = None;
    let mut runner = None;
    for field in query.split('&') {
        match field.split_once('=')? {
            ("appName", value) if id.is_none() => id = Some(value),
            ("runner", value) if runner.is_none() => runner = Some(value),
            _ => return None,
        }
    }
    let (runner, id) = (runner?, id?);
    valid_identity(runner, id).then_some((runner, id))
}

pub(super) struct DesktopLaunch {
    pub program: &'static str,
    pub args: String,
}

impl DesktopLaunch {
    pub(super) fn for_shortcut(
        entry: &vdf::ShortcutEntry,
        binding: Option<&Value>,
    ) -> Option<Self> {
        let (uri, flatpak) = if entry.launch_options.contains("heroic://launch?") {
            let (runner, id) = shortcut_identity(&entry.launch_options)?;
            (
                launch_uri(runner, id)?,
                entry.launch_options.contains("com.heroicgameslauncher.hgl"),
            )
        } else {
            let binding = binding?;
            let flatpak = match binding["status"].as_str()? {
                "ready" | "cloud" => false,
                "flatpak" => true,
                _ => return None,
            };
            (
                launch_uri(binding["runner"].as_str()?, binding["app_id"].as_str()?)?,
                flatpak,
            )
        };
        let (program, flags) = if flatpak {
            ("flatpak", "run com.heroicgameslauncher.hgl --no-gui ")
        } else if pc_agent::find_host_binary("heroic").is_some() {
            ("heroic", "--no-gui ")
        } else {
            ("xdg-open", "")
        };
        Some(Self {
            program,
            args: format!("{flags}\"{uri}\""),
        })
    }
}

fn shortcut(game: &Value, binary: &Path) -> Option<vdf::ShortcutUpsertSpec> {
    let name = game["name"].as_str()?.trim();
    if game["launcher"] != "heroic"
        || game["enabled"] == false
        || game["auto_sync_disabled"] == true
        || name.is_empty()
        || name.chars().any(char::is_control)
    {
        return None;
    }
    let binding = &game["heroic"];
    let uri = launch_uri(binding["runner"].as_str()?, binding["app_id"].as_str()?)?;
    let exe = binary.to_str()?.to_owned();
    let flag = if binary.ends_with("heroic") {
        "--no-gui "
    } else {
        ""
    };
    Some(vdf::ShortcutUpsertSpec {
        app_id: vdf::compute_steam_shortcut_app_id(&format!("\"{exe}\""), name),
        app_name: name.to_owned(),
        exe,
        start_dir: binary.parent()?.to_string_lossy().into_owned(),
        icon: String::new(),
        launch_options: format!("{flag}\"{uri}\""),
        tags: vec!["Heroic".into(), "MemCard".into()],
    })
}

// Never choose between multiple Steam accounts. Two symlinks to the same profile are common.
fn single_profile(roots: &[String]) -> Option<PathBuf> {
    let mut profiles = BTreeSet::new();
    for root in roots {
        if let Ok(entries) = fs::read_dir(Path::new(root).join("userdata")) {
            for entry in entries.flatten() {
                if !entry
                    .file_name()
                    .to_string_lossy()
                    .parse::<u64>()
                    .is_ok_and(|n| n > 0)
                {
                    continue;
                }
                if let Ok(dir) = entry.path().join("config").canonicalize() {
                    profiles.insert(dir.join("shortcuts.vdf"));
                }
            }
        }
    }
    (profiles.len() == 1).then(|| profiles.pop_first().unwrap())
}

fn add_steam(path: &Path, spec: &vdf::ShortcutUpsertSpec, game: &Value) -> bool {
    if path.is_symlink() {
        return false;
    }
    if path.exists() {
        let Ok(entries) = vdf::parse_shortcuts_file(path) else {
            return false;
        };
        let identity = format!(
            "appName={}",
            game["heroic"]["app_id"].as_str().unwrap_or_default()
        );
        if entries.iter().any(|entry| {
            entry.app_id == spec.app_id.to_string()
                || crate::domain::game_name::canonical_game_key(&entry.name)
                    == crate::domain::game_name::canonical_game_key(&spec.app_name)
                || (entry.launch_options.contains("heroic://launch")
                    && entry
                        .launch_options
                        .split(['?', '&', '"', ' '])
                        .any(|field| field == identity))
                || (!entry.exe.is_empty()
                    && Some(entry.exe.trim_matches('"')) == game["exe_path"].as_str())
        }) {
            return false;
        }
    }
    vdf::upsert_shortcut_in_vdf(path, spec).unwrap_or(false)
}

fn sync_launchers(
    home: &Path,
    config: &Path,
    desktop: bool,
    steam_running: bool,
    import_new: bool,
) {
    let Some(doc) = fs::read(config)
        .ok()
        .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
    else {
        return;
    };
    let Some(games) = doc["games"].as_array() else {
        return;
    };
    let apps = env_path("XDG_DATA_HOME", home.join(".local/share")).join("applications");
    let desktop = desktop.then(|| env_path("XDG_DESKTOP_DIR", home.join("Desktop")));
    let steam = srm::detect_steam_env(&[]);
    let bindings = steam_bindings(games);
    if !bindings.is_empty() {
        let roots: Vec<_> = steam.steam_roots.iter().map(PathBuf::from).collect();
        let _ = srm::refresh_heroic_launchers(
            &roots,
            &apps,
            desktop.as_deref().unwrap_or(&apps),
            &bindings,
        );
    }
    if !import_new {
        return;
    }
    let Some(binary) =
        pc_agent::find_host_binary("heroic").or_else(|| pc_agent::find_host_binary("xdg-open"))
    else {
        return;
    };
    let grids: Vec<_> = steam
        .shortcuts_files
        .iter()
        .filter_map(|path| Path::new(path).parent().map(|dir| dir.join("grid")))
        .collect();
    let profile = if steam_running {
        None
    } else {
        single_profile(&steam.steam_roots)
    };
    for game in games {
        let Some(spec) = shortcut(game, &binary) else {
            continue;
        };
        let status = game["heroic"]["status"].as_str().unwrap_or_default();
        if !matches!(status, "ready" | "cloud") {
            continue;
        }
        if let Some(ref path) = profile {
            if !pc_agent::is_steam_running() {
                add_steam(path, &spec, game);
            }
        }
        let id = spec.app_id.to_string();
        let icon = srm::find_grid_icon(&id, &grids)
            .or_else(|| crate::infrastructure::network::sgdb_client::find_cached_sgdb_icon(&id));
        let command = if binary.ends_with("heroic") {
            "heroic"
        } else {
            "xdg-open"
        };
        let text = srm::heroic_contents(
            &spec.app_name,
            command,
            &spec.launch_options,
            icon.as_deref(),
        );
        for dir in std::iter::once(&apps).chain(desktop.iter()) {
            if dir.join(format!("memcard-srm-{id}.desktop")).exists() {
                continue;
            }
            let path = dir.join(format!("memcard-heroic-{id}.desktop"));
            let _ = srm::sync_heroic_desktop(&path, &text);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn install_path_tracks_default_library_after_heroic_closes() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path();
        let config = home.join(".config/heroic");
        let main = config.join("config.json");
        let store = config.join("store/config.json");
        let old = home.join("Games/Heroic");
        let dest = home.join("HD 500/MemCardLibrary/heroic");
        fs::create_dir_all(store.parent().unwrap()).unwrap();
        fs::write(
            &main,
            json!({"defaultSettings":{"defaultInstallPath":old, "winePrefix":"unchanged"}})
                .to_string(),
        )
        .unwrap();
        fs::write(
            &store,
            json!({"settings":{"defaultInstallPath":old},"games":["original"]}).to_string(),
        )
        .unwrap();
        let read = |file: &Path| serde_json::from_slice::<Value>(&fs::read(file).unwrap()).unwrap();

        let lock = config.join("SingletonLock");
        std::os::unix::fs::symlink("host-123", &lock).unwrap();
        sync_install_path(home, &config, &dest).unwrap();
        assert_eq!(
            read(&main)["defaultSettings"]["defaultInstallPath"],
            json!(old)
        );
        fs::remove_file(lock).unwrap();
        sync_install_path(home, &config, &dest).unwrap();
        assert_eq!(
            read(&main)["defaultSettings"],
            json!({"defaultInstallPath":dest,"winePrefix":"unchanged"})
        );
        assert_eq!(
            read(&store),
            json!({"settings":{"defaultInstallPath":dest},"games":["original"]})
        );
        let count = fs::read_dir(&config).unwrap().count();
        sync_install_path(home, &config, &dest).unwrap();
        assert_eq!(fs::read_dir(&config).unwrap().count(), count);
        let next = home.join("MemCardLibrary/heroic");
        sync_install_path(home, &config, &next).unwrap();
        assert_eq!(
            read(&main)["defaultSettings"]["defaultInstallPath"],
            json!(next)
        );
        assert_eq!(read(&store)["settings"]["defaultInstallPath"], json!(next));
    }

    #[test]
    fn install_path_preserves_custom_paths_and_incomplete_settings() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path();
        let main = root.join("config.json");
        let store = root.join("store/config.json");
        fs::create_dir_all(store.parent().unwrap()).unwrap();
        let original =
            json!({"defaultSettings":{"defaultInstallPath":root.join("Games/Heroic")}}).to_string();
        fs::write(&main, &original).unwrap();
        fs::write(&store, "{").unwrap();
        assert!(sync_install_path(root, root, &root.join("new")).is_err());
        assert_eq!(fs::read_to_string(&main).unwrap(), original);
        let custom = json!({"settings":{"defaultInstallPath":"/mnt/custom"}}).to_string();
        fs::write(&store, &custom).unwrap();
        sync_install_path(root, root, &root.join("new")).unwrap();
        assert_eq!(fs::read_to_string(&main).unwrap(), original);
        assert_eq!(fs::read_to_string(&store).unwrap(), custom);
    }

    #[test]
    fn detects_installs_in_place_updates_and_removals_only() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("custom/heroic");
        let read = || {
            snapshot(
                tmp.path(),
                &tmp.path().join("custom"),
                &tmp.path().join("pc.json"),
            )
        };
        assert!(read().is_empty());
        fs::create_dir_all(root.join("gog_store")).unwrap();
        let file = root.join("gog_store/installed.json");
        fs::write(&file, "{}").unwrap();
        let before = read();
        assert!(!before.is_empty());
        fs::write(root.join("log"), "ignored").unwrap();
        assert_eq!(before, read());
        fs::write(&file, "{\"installed\":[]}").unwrap();
        assert_ne!(before, read());
        fs::remove_file(file).unwrap();
        assert!(read().is_empty());
    }

    #[test]
    fn shortcuts_open_each_store_via_heroic_without_duplicates() {
        let tmp = tempfile::tempdir().unwrap();
        let path = tmp.path().join("shortcuts.vdf");
        for runner in ["legendary", "gog", "nile"] {
            let mut game = json!({"name":format!("Game {runner}"),"launcher":"heroic",
                "heroic":{"runner":runner,"app_id":format!("id.{runner}")}});
            let spec = shortcut(&game, Path::new("/usr/bin/heroic")).unwrap();
            assert!(add_steam(&path, &spec, &game));
            assert!(!add_steam(&path, &spec, &game));
            let entries = vdf::parse_shortcuts_file(&path).unwrap();
            assert!(entries.iter().any(|e| e.launch_options
                == format!("--no-gui \"heroic://launch?appName=id.{runner}&runner={runner}\"")));
            game["heroic"]["app_id"] = json!("id & bad");
            assert!(shortcut(&game, Path::new("/usr/bin/heroic")).is_none());
        }
        assert_eq!(vdf::parse_shortcuts_file(&path).unwrap().len(), 3);
    }

    #[test]
    fn never_pick_between_multiple_profiles() {
        let tmp = tempfile::tempdir().unwrap();
        let roots = vec![tmp.path().display().to_string()];
        fs::create_dir_all(tmp.path().join("userdata/123/config")).unwrap();
        assert!(single_profile(&roots).is_some());
        fs::create_dir_all(tmp.path().join("userdata/456/config")).unwrap();
        assert!(single_profile(&roots).is_none());
    }
}
