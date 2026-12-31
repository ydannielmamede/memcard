//! Monitor local do Heroic. Só invoca o agente quando a instalação ou a configuração muda.
use super::{pc_agent, srm, vdf};
use crate::application::state::AppState;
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

#[derive(Default)]
pub(super) struct Monitor {
    previous: Snapshot,
    retry_at: Option<Instant>,
    preferences: Option<(bool, bool, bool)>,
}

impl Monitor {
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
        if prefs.0 && prefs.1 {
            let _ = tokio::task::spawn_blocking(move || {
                sync_launchers(&home, &config, prefs.2, steam_running);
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

fn shortcut(game: &Value, binary: &Path) -> Option<vdf::ShortcutUpsertSpec> {
    if game["launcher"] != "heroic"
        || game["enabled"] == false
        || game["auto_sync_disabled"] == true
    {
        return None;
    }
    let binding = &game["heroic"];
    let runner = binding["runner"].as_str()?;
    let id = binding["app_id"].as_str()?;
    let name = game["name"].as_str()?.trim();
    if !matches!(runner, "legendary" | "gog" | "nile")
        || id.is_empty()
        || id.len() > 200
        || !id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        || name.is_empty()
        || name.chars().any(char::is_control)
    {
        return None;
    }
    let exe = binary.to_str()?.to_owned();
    let uri = format!("heroic://launch?appName={id}&runner={runner}");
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

fn sync_launchers(home: &Path, config: &Path, desktop: bool, steam_running: bool) {
    let Some(doc) = fs::read(config)
        .ok()
        .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
    else {
        return;
    };
    let Some(games) = doc["games"].as_array() else {
        return;
    };
    let Some(binary) =
        pc_agent::find_host_binary("heroic").or_else(|| pc_agent::find_host_binary("xdg-open"))
    else {
        return;
    };
    let mut targets =
        vec![env_path("XDG_DATA_HOME", home.join(".local/share")).join("applications")];
    if desktop {
        targets.push(env_path("XDG_DESKTOP_DIR", home.join("Desktop")));
    }
    let profile = if steam_running {
        None
    } else {
        single_profile(&srm::detect_steam_env(&[]).steam_roots)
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
        for dir in &targets {
            let path = dir.join(format!("memcard-heroic-{}.desktop", spec.app_id));
            if path.exists()
                || path.is_symlink()
                || dir
                    .join(format!("memcard-srm-{}.desktop", spec.app_id))
                    .exists()
            {
                continue;
            }
            let command = if binary.ends_with("heroic") {
                "heroic"
            } else {
                "xdg-open"
            };
            let text = format!("[Desktop Entry]\nType=Application\nName={}\nExec={} {}\nIcon=heroic\nTerminal=false\nCategories=Game;\nX-MemCard-Heroic=true\n", spec.app_name.replace('\\', "\\\\"), command, spec.launch_options);
            let _ = srm::write_file_atomic(&path, text.as_bytes(), Some(0o755));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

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
