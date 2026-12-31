use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;

use tokio::process::Command;
use url::Url;
use uuid::Uuid;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    DesktopLauncherApplyResultDto, DesktopLauncherItemDto, DesktopLauncherPreviewDto,
    SteamDetectionDto,
};
use crate::infrastructure::local::vdf::{parse_shortcuts_file, ShortcutEntry};
use crate::infrastructure::local::{heroic, pc_agent};

const MANAGED_MARKER: &str = "X-MemCard-Managed=true";
const LEGACY_SRM_MARKER: &str = "X-MemCard-SRM=true";
const APP_ID_KEY: &str = "X-MemCard-AppId";
const LEGACY_APP_ID_KEY: &str = "X-MemCard-SRM-AppId";
const ICON_EXTENSIONS: &[&str] = &["ico", "png", "jpg", "jpeg", "webp"];

const PNG_SIGNATURE: &[u8] = b"\x89PNG\r\n\x1a\n";
const JPEG_SIGNATURE: &[u8] = b"\xff\xd8\xff";
const ICO_SIGNATURE: &[u8] = b"\x00\x00\x01\x00";
const WEBP_RIFF_SIGNATURE: &[u8] = b"RIFF";
const WEBP_SIGNATURE: &[u8] = b"WEBP";

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME").map(PathBuf::from)
}

fn xdg_data_home() -> Option<PathBuf> {
    std::env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home_dir().map(|h| h.join(".local/share")))
}

pub(crate) fn expand_tilde(raw: &str) -> PathBuf {
    if let Some(rest) = raw.strip_prefix("~/") {
        if let Some(home) = home_dir() {
            return home.join(rest);
        }
    } else if raw == "~" {
        if let Some(home) = home_dir() {
            return home;
        }
    }
    PathBuf::from(raw)
}

fn dedupe_existing_dirs(candidates: Vec<PathBuf>) -> Vec<PathBuf> {
    let mut seen = BTreeSet::new();
    let mut out = Vec::new();
    for candidate in candidates {
        if !candidate.is_dir() {
            continue;
        }
        let resolved = fs::canonicalize(&candidate).unwrap_or(candidate);
        if seen.insert(resolved.clone()) {
            out.push(resolved);
        }
    }
    out
}

fn candidate_steam_roots(extra_steam_roots: &[String]) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Some(home) = home_dir() {
        candidates.push(home.join(".steam/steam"));
        candidates.push(home.join(".steam/root"));
    }
    if let Some(data_home) = xdg_data_home() {
        candidates.push(data_home.join("Steam"));
    }
    if let Some(home) = home_dir() {
        candidates.push(home.join(".var/app/com.valvesoftware.Steam/.local/share/Steam"));
    }
    for extra in extra_steam_roots {
        let trimmed = extra.trim();
        if !trimmed.is_empty() {
            candidates.push(expand_tilde(trimmed));
        }
    }
    dedupe_existing_dirs(candidates)
}

fn discover_shortcuts_files(steam_roots: &[PathBuf]) -> Vec<PathBuf> {
    let mut files = BTreeSet::new();
    for root in steam_roots {
        let userdata = root.join("userdata");
        let Ok(entries) = fs::read_dir(&userdata) else {
            continue;
        };
        for entry in entries.flatten() {
            let candidate = entry.path().join("config/shortcuts.vdf");
            if candidate.is_file() {
                files.insert(candidate);
            }
        }
    }
    files.into_iter().collect()
}

/// Detecta instalações da Steam e arquivos `shortcuts.vdf` (engine nativa, sem SRM).
pub fn detect_steam_env(extra_steam_roots: &[String]) -> SteamDetectionDto {
    let steam_roots = candidate_steam_roots(extra_steam_roots);
    let shortcuts_files = discover_shortcuts_files(&steam_roots);

    SteamDetectionDto {
        steam_roots: steam_roots
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect(),
        shortcuts_files: shortcuts_files
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect(),
    }
}

fn resolve_initial_picker_dir(initial_dir: Option<&str>) -> Option<PathBuf> {
    initial_dir
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(expand_tilde)
        .filter(|p| p.is_dir())
}

/// Abre o seletor nativo de pastas no Linux via `zenity` ou `kdialog` sem shell.
pub async fn pick_game_directory(initial_dir: Option<&str>) -> AppResult<Option<String>> {
    let start_dir = resolve_initial_picker_dir(initial_dir);

    let mut cmd = if let Some(zenity) = pc_agent::find_host_binary("zenity") {
        let mut c = Command::new(zenity);
        c.args([
            "--file-selection",
            "--directory",
            "--title=Selecionar pasta",
        ]);
        if let Some(dir) = &start_dir {
            let mut value = dir.to_string_lossy().into_owned();
            if !value.ends_with('/') {
                value.push('/');
            }
            c.arg(format!("--filename={value}"));
        }
        c
    } else if let Some(kdialog) = pc_agent::find_host_binary("kdialog") {
        let fallback_start = start_dir
            .or_else(|| std::env::var_os("HOME").map(PathBuf::from))
            .unwrap_or_else(|| PathBuf::from("/"));
        let mut c = Command::new(kdialog);
        c.arg("--getexistingdirectory")
            .arg(fallback_start)
            .args(["--title", "Selecionar pasta"]);
        c
    } else {
        return Err(DomainError::NotFound(
            "Seletor gráfico de pastas (zenity ou kdialog) não encontrado. Informe o caminho manualmente."
                .into(),
        ));
    };

    pc_agent::sanitize_child_env(&mut cmd);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let output = cmd.output().await.map_err(|err| {
        DomainError::Unexpected(format!("Falha ao abrir seletor de pastas: {err}"))
    })?;

    match output.status.code() {
        Some(0) => {
            let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if selected.is_empty() {
                Ok(None)
            } else {
                Ok(Some(selected))
            }
        }
        Some(1) => Ok(None),
        code => {
            let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
            Err(DomainError::Unexpected(format!(
                "Seletor de pastas falhou (código {:?}): {}",
                code,
                if stderr.is_empty() {
                    "erro desconhecido"
                } else {
                    &stderr
                }
            )))
        }
    }
}

/// Abre o seletor nativo de arquivos no Linux via `zenity` ou `kdialog` sem shell.
pub async fn pick_save_file(initial_dir: Option<&str>) -> AppResult<Option<String>> {
    let start_dir = resolve_initial_picker_dir(initial_dir);

    let mut cmd = if let Some(zenity) = pc_agent::find_host_binary("zenity") {
        let mut c = Command::new(zenity);
        c.args(["--file-selection", "--title=Selecionar arquivo de save"]);
        if let Some(dir) = &start_dir {
            let mut value = dir.to_string_lossy().into_owned();
            if !value.ends_with('/') {
                value.push('/');
            }
            c.arg(format!("--filename={value}"));
        }
        c
    } else if let Some(kdialog) = pc_agent::find_host_binary("kdialog") {
        let fallback_start = start_dir
            .or_else(|| std::env::var_os("HOME").map(PathBuf::from))
            .unwrap_or_else(|| PathBuf::from("/"));
        let mut c = Command::new(kdialog);
        c.arg("--getopenfilename")
            .arg(fallback_start)
            .args(["--title", "Selecionar arquivo de save"]);
        c
    } else {
        return Err(DomainError::NotFound(
            "Seletor gráfico de arquivos (zenity ou kdialog) não encontrado. Informe o caminho manualmente."
                .into(),
        ));
    };

    pc_agent::sanitize_child_env(&mut cmd);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    let output = cmd.output().await.map_err(|err| {
        DomainError::Unexpected(format!("Falha ao abrir seletor de arquivos: {err}"))
    })?;

    match output.status.code() {
        Some(0) => {
            let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if selected.is_empty() {
                Ok(None)
            } else {
                Ok(Some(selected))
            }
        }
        Some(1) => Ok(None),
        code => {
            let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
            Err(DomainError::Unexpected(format!(
                "Seletor de arquivos falhou (código {:?}): {}",
                code,
                if stderr.is_empty() {
                    "erro desconhecido"
                } else {
                    &stderr
                }
            )))
        }
    }
}

pub(crate) fn write_file_atomic(path: &Path, bytes: &[u8], mode: Option<u32>) -> AppResult<()> {
    let parent = path.parent().ok_or_else(|| {
        DomainError::Validation(format!("Caminho sem diretório pai: {}", path.display()))
    })?;
    fs::create_dir_all(parent).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao criar diretório {}: {err}",
            parent.display()
        ))
    })?;

    let temp_path = parent.join(format!(".memcard-tmp-{}", Uuid::new_v4()));
    let write_result = (|| -> AppResult<()> {
        let mut open_opts = OpenOptions::new();
        open_opts.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            open_opts.mode(mode.map(|m| m & 0o777).unwrap_or(0o600));
        }
        let mut temp_file = open_opts.open(&temp_path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao criar arquivo temporário {}: {err}",
                temp_path.display()
            ))
        })?;
        temp_file.write_all(bytes).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao gravar arquivo temporário {}: {err}",
                temp_path.display()
            ))
        })?;
        #[cfg(unix)]
        if let Some(m) = mode {
            use std::os::unix::fs::PermissionsExt;
            temp_file
                .set_permissions(fs::Permissions::from_mode(m & 0o777))
                .map_err(|err| {
                    DomainError::Unexpected(format!(
                        "Falha ao aplicar permissões em {}: {err}",
                        temp_path.display()
                    ))
                })?;
        }
        temp_file.sync_all().map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao sincronizar arquivo temporário {}: {err}",
                temp_path.display()
            ))
        })?;
        drop(temp_file);

        fs::rename(&temp_path, path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao substituir {} de forma atômica: {err}",
                path.display()
            ))
        })?;
        Ok(())
    })();

    if write_result.is_err() {
        let _ = fs::remove_file(&temp_path);
    }
    write_result
}

/// Valida assinaturas mágicas suportadas: PNG, JPEG, ICO (com contagem > 0) e WebP.
pub fn is_valid_image_magic(path: &Path) -> bool {
    let Ok(mut file) = File::open(path) else {
        return false;
    };
    let mut header = [0u8; 12];
    let mut read_total = 0usize;
    while read_total < header.len() {
        match file.read(&mut header[read_total..]) {
            Ok(0) => break,
            Ok(n) => read_total += n,
            Err(_) => return false,
        }
    }
    let bytes = &header[..read_total];
    if bytes.starts_with(PNG_SIGNATURE) || bytes.starts_with(JPEG_SIGNATURE) {
        return true;
    }
    if bytes.starts_with(ICO_SIGNATURE) && bytes.len() >= 6 {
        let count = u16::from_le_bytes([bytes[4], bytes[5]]);
        return count > 0;
    }
    bytes.len() >= 12 && bytes.starts_with(WEBP_RIFF_SIGNATURE) && &bytes[8..12] == WEBP_SIGNATURE
}

/// Localiza apenas o ícone explícito do atalho (`icon` do VDF ou `<appId>_icon.{ico,png,jpg,jpeg,webp}`).
pub fn find_explicit_local_icon(entry: &ShortcutEntry, icon_dirs: &[PathBuf]) -> Option<PathBuf> {
    if !entry.icon.is_empty() {
        let candidate = if entry.icon.starts_with("file://") {
            Url::parse(&entry.icon)
                .ok()
                .and_then(|u| u.to_file_path().ok())
        } else {
            Some(expand_tilde(&entry.icon))
        };
        if let Some(path) = candidate {
            let within_icon_dir = icon_dirs.iter().any(|dir| {
                let Ok(canon_dir) = fs::canonicalize(dir) else {
                    return false;
                };
                let Ok(canon_path) = fs::canonicalize(&path) else {
                    return false;
                };
                canon_path.starts_with(&canon_dir)
            });
            if within_icon_dir && path.is_file() && is_valid_image_magic(&path) {
                return Some(path);
            }
        }
    }

    let mut ids = vec![entry.app_id.as_str()];
    if !entry.raw_app_id.is_empty() && entry.raw_app_id != entry.app_id {
        ids.push(entry.raw_app_id.as_str());
    }

    ids.into_iter().find_map(|id| find_grid_icon(id, icon_dirs))
}

pub(super) fn find_grid_icon(id: &str, icon_dirs: &[PathBuf]) -> Option<PathBuf> {
    for dir in icon_dirs {
        for ext in ICON_EXTENSIONS {
            let candidate = dir.join(format!("{id}_icon.{ext}"));
            if candidate.is_file() && is_valid_image_magic(&candidate) {
                return Some(candidate);
            }
        }
    }
    None
}

fn desktop_escape(value: &str) -> String {
    value
        .replace('\\', "\\\\")
        .replace('\n', "\\n")
        .replace('\r', "\\r")
        .replace('\t', "\\t")
}

fn is_valid_app_id(app_id: &str) -> bool {
    !app_id.is_empty() && app_id.bytes().all(|b| b.is_ascii_digit())
}

pub(crate) fn is_managed_desktop_content(content: &str) -> bool {
    content.contains(MANAGED_MARKER) || content.contains(LEGACY_SRM_MARKER)
}

/// Converte o AppID de 32 bits do `shortcuts.vdf` no GameID de 64 bits exigido pelo Steam
/// para `steam://rungameid/<id>` em atalhos não-Steam: `(appid_u32 << 32) | 0x02000000`.
pub fn steam_rungameid_64(app_id: &str) -> Option<u64> {
    let parsed: u32 = app_id.trim().parse().ok()?;
    if parsed == 0 {
        return None;
    }
    Some((u64::from(parsed) << 32) | 0x0200_0000)
}

fn launcher_contents(shortcut: &DiscoveredShortcut, icon_path: Option<&Path>) -> String {
    let entry = &shortcut.entry;
    let launch_id = steam_rungameid_64(&entry.app_id)
        .map(|id| id.to_string())
        .unwrap_or_else(|| entry.app_id.clone());
    let steam = format!("xdg-open steam://rungameid/{launch_id}");
    let (program, command) = match &shortcut.heroic {
        Some(launch) => (
            launch.program,
            format!("{} {}", launch.program, launch.args),
        ),
        None => ("xdg-open", steam.clone()),
    };
    let mut lines = vec![
        "[Desktop Entry]".to_string(),
        "Version=1.0".to_string(),
        "Type=Application".to_string(),
        format!("Name={}", desktop_escape(&entry.name)),
        format!("Exec={command}"),
    ];
    if let Some(icon) = icon_path {
        lines.push(format!("Icon={}", desktop_escape(&icon.to_string_lossy())));
    }
    lines.push(format!("TryExec={program}"));
    lines.push("Terminal=false".to_string());
    lines.push("Categories=Game;".to_string());
    lines.push("StartupNotify=true".to_string());
    lines.push(MANAGED_MARKER.to_string());
    lines.push(format!("{APP_ID_KEY}={}", entry.app_id));
    if shortcut.heroic.is_some() {
        lines.push("Actions=Steam;".to_string());
        lines.push("\n[Desktop Action Steam]".to_string());
        lines.push("Name=Abrir pela Steam".to_string());
        lines.push("Icon=steam".to_string());
        lines.push(format!("Exec={steam}"));
    }

    let mut content = lines.join("\n");
    content.push('\n');
    content
}

const HEROIC_MARKER: &str = "X-MemCard-Heroic=true";

pub(super) fn heroic_contents(
    name: &str,
    program: &str,
    args: &str,
    icon: Option<&Path>,
) -> String {
    let icon = icon
        .map(|path| desktop_escape(&path.to_string_lossy()))
        .unwrap_or_else(|| "heroic".into());
    format!("[Desktop Entry]\nType=Application\nName={}\nExec={program} {args}\nIcon={icon}\nTerminal=false\nCategories=Game;\n{HEROIC_MARKER}\n", desktop_escape(name))
}

fn desktop_target(
    shortcut: &DiscoveredShortcut,
    dirs: &[PathBuf],
    icon: Option<&Path>,
) -> (String, String) {
    let entry = &shortcut.entry;
    if let Some(launch) = &shortcut.heroic {
        let filename = format!("memcard-heroic-{}.desktop", entry.app_id);
        if entry.launch_options.contains("heroic://launch")
            && dirs.iter().any(|dir| dir.join(&filename).is_file())
        {
            return (
                filename,
                heroic_contents(&entry.name, launch.program, &launch.args, icon),
            );
        }
    }
    (
        format!("memcard-srm-{}.desktop", entry.app_id),
        launcher_contents(shortcut, icon),
    )
}

struct DiscoveredShortcut {
    entry: ShortcutEntry,
    icon_dirs: Vec<PathBuf>,
    heroic: Option<heroic::DesktopLaunch>,
}

fn discover_all_shortcuts(steam_roots: &[PathBuf]) -> AppResult<Vec<DiscoveredShortcut>> {
    let config = fs::read(pc_agent::default_pc_agent_config_path())
        .ok()
        .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok());
    let games = config.as_ref().and_then(|doc| doc["games"].as_array());
    let bindings = heroic::steam_bindings(games.map_or(&[], Vec::as_slice));
    discover_with_bindings(steam_roots, &bindings)
}

fn discover_with_bindings(
    steam_roots: &[PathBuf],
    bindings: &heroic::SteamBindings<'_>,
) -> AppResult<Vec<DiscoveredShortcut>> {
    let files = discover_shortcuts_files(steam_roots);
    let mut by_id: BTreeMap<String, DiscoveredShortcut> = BTreeMap::new();

    for path in files {
        let entries = parse_shortcuts_file(&path)?;
        let mut icon_dirs = Vec::new();
        if let Some(config_dir) = path.parent() {
            icon_dirs.push(config_dir.join("grid"));
        }
        if let Some(steam_root) = path.ancestors().nth(4) {
            icon_dirs.push(steam_root.join("appcache/librarycache"));
        }

        for entry in entries {
            if !is_valid_app_id(&entry.app_id) {
                continue;
            }
            if let Some(existing) = by_id.get_mut(&entry.app_id) {
                for dir in &icon_dirs {
                    if !existing.icon_dirs.contains(dir) {
                        existing.icon_dirs.push(dir.clone());
                    }
                }
                if existing.entry.icon.is_empty() && !entry.icon.is_empty() {
                    existing.entry.icon = entry.icon;
                }
            } else {
                by_id.insert(
                    entry.app_id.clone(),
                    DiscoveredShortcut {
                        heroic: heroic::DesktopLaunch::for_shortcut(
                            &entry,
                            bindings
                                .get(&(entry.app_id.as_str(), entry.exe.as_str()))
                                .copied()
                                .flatten(),
                        ),
                        entry,
                        icon_dirs: icon_dirs.clone(),
                    },
                );
            }
        }
    }

    let mut all: Vec<DiscoveredShortcut> = by_id.into_values().collect();
    if all.len() <= 1 {
        return Ok(all);
    }

    let mut groups: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (idx, sc) in all.iter().enumerate() {
        let canon = crate::domain::game_name::canonical_game_key(&sc.entry.name);
        if !canon.is_empty() {
            groups.entry(canon).or_default().push(idx);
        }
    }

    let score_sc = |sc: &DiscoveredShortcut, idx: usize| -> (i64, std::cmp::Reverse<usize>) {
        let exe_clean = sc.entry.exe.trim().trim_matches('"').trim();
        let mut score = 0i64;
        if !exe_clean.is_empty() && Path::new(exe_clean).is_file() {
            score += 2000;
        }
        if !sc.entry.name.trim().is_empty()
            && !crate::domain::game_name::has_release_noise(&sc.entry.name)
        {
            score += 1000;
        }
        if sc.entry.launch_options.contains("memcard-pc-sync") {
            score += 100;
        }
        if !sc.entry.icon.trim().is_empty() && Path::new(sc.entry.icon.trim()).is_file() {
            score += 50;
        }
        (score, std::cmp::Reverse(idx))
    };

    let norm_exe = |raw: &str| -> String {
        raw.trim()
            .trim_matches('"')
            .trim()
            .replace('\\', "/")
            .to_ascii_lowercase()
    };

    let mut drop_indices = BTreeSet::new();
    for (_canon, mut idxs) in groups {
        if idxs.len() <= 1 {
            continue;
        }
        idxs.sort_by(|&a, &b| score_sc(&all[b], b).cmp(&score_sc(&all[a], a)));
        let winner_exe = norm_exe(&all[idxs[0]].entry.exe);
        for &loser_idx in &idxs[1..] {
            let loser = &all[loser_idx].entry;
            let exe_clean = loser.exe.trim().trim_matches('"').trim();
            let exe_exists = !exe_clean.is_empty() && Path::new(exe_clean).is_file();
            let noisy = crate::domain::game_name::has_release_noise(&loser.name);
            let same_exe = !winner_exe.is_empty() && norm_exe(exe_clean) == winner_exe;
            if !exe_exists || noisy || same_exe {
                drop_indices.insert(loser_idx);
            }
        }
    }

    if !drop_indices.is_empty() {
        let mut kept = Vec::with_capacity(all.len() - drop_indices.len());
        for (idx, sc) in all.drain(..).enumerate() {
            if !drop_indices.contains(&idx) {
                kept.push(sc);
            }
        }
        all = kept;
    }

    Ok(all)
}

fn unique_target_dirs(apps_dir: &Path, desktop_dir: &Path) -> Vec<PathBuf> {
    let mut dirs = vec![apps_dir.to_path_buf()];
    if desktop_dir != apps_dir {
        dirs.push(desktop_dir.to_path_buf());
    }
    dirs
}

enum TargetAction {
    Create,
    Update { unchanged: bool },
    PreserveExternal,
}

fn inspect_target_file(path: &Path, desired_content: &str) -> AppResult<TargetAction> {
    if path.is_symlink() {
        return Ok(TargetAction::PreserveExternal);
    }
    if !path.exists() {
        return Ok(TargetAction::Create);
    }
    let existing = fs::read_to_string(path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler arquivo .desktop existente {}: {err}",
            path.display()
        ))
    })?;
    // Only upgrade the exact generic shortcut generated by the Heroic monitor.
    // A user-edited command or icon must survive subsequent artwork syncs.
    if desired_content.lines().any(|line| line == HEROIC_MARKER) {
        if existing == desired_content {
            return Ok(TargetAction::Update { unchanged: true });
        }
        if let Some(icon) = desired_content
            .lines()
            .find(|line| line.starts_with("Icon="))
        {
            if existing == desired_content.replacen(icon, "Icon=heroic", 1) {
                return Ok(TargetAction::Update { unchanged: false });
            }
        }
        return Ok(TargetAction::PreserveExternal);
    }
    if !is_managed_desktop_content(&existing) {
        return Ok(TargetAction::PreserveExternal);
    }
    Ok(TargetAction::Update {
        unchanged: existing == desired_content,
    })
}

pub(super) fn sync_heroic_desktop(path: &Path, content: &str) -> AppResult<()> {
    if matches!(
        inspect_target_file(path, content)?,
        TargetAction::Create | TargetAction::Update { unchanged: false }
    ) {
        write_file_atomic(path, content.as_bytes(), Some(0o755))?;
    }
    Ok(())
}

fn resolve_icon_with_source(
    entry: &ShortcutEntry,
    icon_dirs: &[PathBuf],
) -> (Option<PathBuf>, String) {
    if let Some(local) = find_explicit_local_icon(entry, icon_dirs) {
        let lower = local.to_string_lossy().to_ascii_lowercase();
        let src = if lower.contains("librarycache") {
            "librarycache"
        } else {
            "grid"
        };
        return (Some(local), src.to_string());
    }
    if let Some(cached) =
        crate::infrastructure::network::sgdb_client::find_cached_sgdb_icon(&entry.app_id)
    {
        return (Some(cached), "sgdb_cache".to_string());
    }
    (None, "missing".to_string())
}

pub(crate) fn extract_managed_app_id(content: &str) -> Option<String> {
    if !is_managed_desktop_content(content) {
        return None;
    }
    for line in content.lines() {
        let trimmed = line.trim();
        for key in [APP_ID_KEY, LEGACY_APP_ID_KEY] {
            if let Some(rest) = trimmed.strip_prefix(&format!("{key}=")) {
                let id = rest.trim();
                if is_valid_app_id(id) {
                    return Some(id.to_string());
                }
            }
        }
    }
    None
}

/// Prévia dos atalhos `.desktop` a criar/atualizar/preservar a partir dos `shortcuts.vdf`.
pub fn preview_desktop_launchers(
    steam_roots: &[PathBuf],
    apps_dir: &Path,
    desktop_dir: &Path,
) -> AppResult<DesktopLauncherPreviewDto> {
    let shortcuts = discover_all_shortcuts(steam_roots)?;
    let target_dirs = unique_target_dirs(apps_dir, desktop_dir);

    let mut items = Vec::with_capacity(shortcuts.len());
    let mut managed_count = 0usize;
    let mut preserved_external_count = 0usize;

    for shortcut in shortcuts {
        let (icon, icon_source) = resolve_icon_with_source(&shortcut.entry, &shortcut.icon_dirs);
        let (filename, content) = desktop_target(&shortcut, &target_dirs, icon.as_deref());

        let mut preserved_path: Option<PathBuf> = None;
        let mut any_update = false;
        for dir in &target_dirs {
            let target = dir.join(&filename);
            match inspect_target_file(&target, &content)? {
                TargetAction::PreserveExternal => {
                    if preserved_path.is_none() {
                        preserved_path = Some(target);
                    }
                }
                TargetAction::Update { .. } => any_update = true,
                TargetAction::Create => {}
            }
        }

        let (action, display_path) = if let Some(path) = preserved_path {
            preserved_external_count += 1;
            ("preserve_external".to_string(), path)
        } else {
            managed_count += 1;
            let act = if any_update { "update" } else { "create" };
            (act.to_string(), desktop_dir.join(&filename))
        };

        let launch_id = steam_rungameid_64(&shortcut.entry.app_id)
            .map(|id| id.to_string())
            .unwrap_or_else(|| shortcut.entry.app_id.clone());
        items.push(DesktopLauncherItemDto {
            app_id: shortcut.entry.app_id,
            launch_id,
            name: shortcut.entry.name,
            icon_status: if icon.is_some() {
                "local".to_string()
            } else {
                "missing".to_string()
            },
            icon_path: icon.map(|p| p.to_string_lossy().into_owned()),
            desktop_path: display_path.to_string_lossy().into_owned(),
            action,
            icon_source,
            target_label: if desktop_dir != apps_dir {
                "Menu + Desktop".to_string()
            } else {
                "Menu".to_string()
            },
            pending_steam: false,
        });
    }

    let total_found = items.len();
    Ok(DesktopLauncherPreviewDto {
        items,
        total_found,
        managed_count,
        preserved_external_count,
    })
}

/// Cria/atualiza atalhos `.desktop` gerenciados preservando arquivos externos sem marcador MemCard.
pub fn apply_desktop_launchers(
    steam_roots: &[PathBuf],
    apps_dir: &Path,
    desktop_dir: &Path,
) -> AppResult<DesktopLauncherApplyResultDto> {
    let shortcuts = discover_all_shortcuts(steam_roots)?;
    apply_shortcuts(shortcuts, apps_dir, desktop_dir)
}

// A new binding can arrive after the original Steam .desktop was already written.
pub(super) fn refresh_heroic_launchers(
    steam_roots: &[PathBuf],
    apps_dir: &Path,
    desktop_dir: &Path,
    bindings: &heroic::SteamBindings<'_>,
) -> AppResult<DesktopLauncherApplyResultDto> {
    let mut shortcuts = discover_with_bindings(steam_roots, bindings)?;
    shortcuts
        .retain(|sc| bindings.contains_key(&(sc.entry.app_id.as_str(), sc.entry.exe.as_str())));
    apply_shortcuts(shortcuts, apps_dir, desktop_dir)
}

fn apply_shortcuts(
    shortcuts: Vec<DiscoveredShortcut>,
    apps_dir: &Path,
    desktop_dir: &Path,
) -> AppResult<DesktopLauncherApplyResultDto> {
    let target_dirs = unique_target_dirs(apps_dir, desktop_dir);

    let mut created = 0usize;
    let mut updated = 0usize;
    let mut preserved_external = 0usize;
    let mut icons_missing = 0usize;
    let mut items = Vec::with_capacity(shortcuts.len());

    for shortcut in shortcuts {
        let (icon, icon_source) = resolve_icon_with_source(&shortcut.entry, &shortcut.icon_dirs);
        if icon.is_none() {
            icons_missing += 1;
        }
        let (filename, content) = desktop_target(&shortcut, &target_dirs, icon.as_deref());

        let mut preserved_path: Option<PathBuf> = None;
        let mut any_update = false;

        for dir in &target_dirs {
            let target = dir.join(&filename);
            match inspect_target_file(&target, &content)? {
                TargetAction::PreserveExternal => {
                    preserved_external += 1;
                    if preserved_path.is_none() {
                        preserved_path = Some(target);
                    }
                }
                TargetAction::Create => {
                    write_file_atomic(&target, content.as_bytes(), Some(0o755))?;
                    created += 1;
                }
                TargetAction::Update { unchanged } => {
                    any_update = true;
                    if !unchanged {
                        write_file_atomic(&target, content.as_bytes(), Some(0o755))?;
                        updated += 1;
                    }
                }
            }
        }

        let (action, display_path) = if let Some(path) = preserved_path {
            ("preserve_external".to_string(), path)
        } else {
            let act = if any_update { "update" } else { "create" };
            (act.to_string(), desktop_dir.join(&filename))
        };

        let launch_id = steam_rungameid_64(&shortcut.entry.app_id)
            .map(|id| id.to_string())
            .unwrap_or_else(|| shortcut.entry.app_id.clone());
        items.push(DesktopLauncherItemDto {
            app_id: shortcut.entry.app_id,
            launch_id,
            name: shortcut.entry.name,
            icon_status: if icon.is_some() {
                "local".to_string()
            } else {
                "missing".to_string()
            },
            icon_path: icon.map(|p| p.to_string_lossy().into_owned()),
            desktop_path: display_path.to_string_lossy().into_owned(),
            action,
            icon_source,
            target_label: if desktop_dir != apps_dir {
                "Menu + Desktop".to_string()
            } else {
                "Menu".to_string()
            },
            pending_steam: false,
        });
    }

    Ok(DesktopLauncherApplyResultDto {
        created,
        updated,
        preserved_external,
        icons_missing,
        orphans_removed: 0,
        items,
    })
}

/// Remove exclusivamente `.desktop` órfãos que contenham marcador MemCard (atual ou legado `X-MemCard-SRM=true`)
/// e cujo `AppId` não exista mais em `active_app_ids`. Nunca remove arquivos externos criados pelo usuário.
pub fn clean_orphan_desktop_launchers(dir: &Path, active_app_ids: &BTreeSet<String>) -> usize {
    let Ok(entries) = fs::read_dir(dir) else {
        return 0;
    };
    let mut removed = 0usize;
    for entry in entries.flatten() {
        let path = entry.path();
        if path.extension().and_then(|s| s.to_str()) != Some("desktop") {
            continue;
        }
        let Ok(content) = fs::read_to_string(&path) else {
            continue;
        };
        let Some(app_id) = extract_managed_app_id(&content) else {
            continue;
        };
        if !active_app_ids.contains(&app_id) && fs::remove_file(&path).is_ok() {
            removed += 1;
        }
    }
    removed
}

/// Sincronização completa de `.desktop` com cascata de ícone real (grid -> librarycache -> SGDB cache),
/// opção Área de Trabalho e limpeza segura de órfãos gerenciados (atuais ou legados).
#[allow(clippy::too_many_arguments)]
pub async fn sync_desktop_launchers_with_options(
    state: &crate::application::state::AppState,
    steam_roots: &[PathBuf],
    apps_dir: &Path,
    desktop_dir: &Path,
    create_on_desktop: bool,
    clean_orphans: bool,
    extra_active_app_ids: &[String],
    fetch_sgdb_icons: bool,
) -> AppResult<DesktopLauncherApplyResultDto> {
    let shortcuts = discover_all_shortcuts(steam_roots)?;
    let target_dirs = if create_on_desktop && desktop_dir != apps_dir {
        vec![apps_dir.to_path_buf(), desktop_dir.to_path_buf()]
    } else {
        vec![apps_dir.to_path_buf()]
    };
    let target_label = if create_on_desktop && desktop_dir != apps_dir {
        "Menu + Desktop".to_string()
    } else {
        "Menu".to_string()
    };

    let mut active_ids: BTreeSet<String> =
        shortcuts.iter().map(|s| s.entry.app_id.clone()).collect();
    for id in extra_active_app_ids {
        if is_valid_app_id(id) {
            active_ids.insert(id.clone());
        }
    }

    let mut created = 0usize;
    let mut updated = 0usize;
    let mut preserved_external = 0usize;
    let mut icons_missing = 0usize;
    let mut items = Vec::with_capacity(shortcuts.len());

    for shortcut in shortcuts {
        let (mut icon, mut icon_source) =
            resolve_icon_with_source(&shortcut.entry, &shortcut.icon_dirs);
        if icon.is_none() && fetch_sgdb_icons {
            if let Some(fetched) =
                crate::infrastructure::network::sgdb_client::resolve_or_fetch_cached_icon(
                    state,
                    &shortcut.entry.app_id,
                    &shortcut.entry.name,
                )
                .await
            {
                icon = Some(fetched);
                icon_source = "sgdb_cache".to_string();
            }
        }
        if icon.is_none() {
            icons_missing += 1;
        }
        let (filename, content) = desktop_target(&shortcut, &target_dirs, icon.as_deref());

        let mut preserved_path: Option<PathBuf> = None;
        let mut any_update = false;

        for dir in &target_dirs {
            let target = dir.join(&filename);
            match inspect_target_file(&target, &content)? {
                TargetAction::PreserveExternal => {
                    preserved_external += 1;
                    if preserved_path.is_none() {
                        preserved_path = Some(target);
                    }
                }
                TargetAction::Create => {
                    write_file_atomic(&target, content.as_bytes(), Some(0o755))?;
                    created += 1;
                }
                TargetAction::Update { unchanged } => {
                    any_update = true;
                    if !unchanged {
                        write_file_atomic(&target, content.as_bytes(), Some(0o755))?;
                        updated += 1;
                    }
                }
            }
        }

        let (action, display_path) = if let Some(path) = preserved_path {
            ("preserve_external".to_string(), path)
        } else {
            let act = if any_update { "update" } else { "create" };
            (
                act.to_string(),
                target_dirs[target_dirs.len() - 1].join(&filename),
            )
        };

        let launch_id = steam_rungameid_64(&shortcut.entry.app_id)
            .map(|id| id.to_string())
            .unwrap_or_else(|| shortcut.entry.app_id.clone());
        items.push(DesktopLauncherItemDto {
            app_id: shortcut.entry.app_id,
            launch_id,
            name: shortcut.entry.name,
            icon_status: if icon.is_some() {
                "local".to_string()
            } else {
                "missing".to_string()
            },
            icon_path: icon.map(|p| p.to_string_lossy().into_owned()),
            desktop_path: display_path.to_string_lossy().into_owned(),
            action,
            icon_source,
            target_label: target_label.clone(),
            pending_steam: false,
        });
    }

    let mut orphans_removed = 0usize;
    if clean_orphans {
        orphans_removed += clean_orphan_desktop_launchers(apps_dir, &active_ids);
        if desktop_dir != apps_dir {
            if create_on_desktop {
                orphans_removed += clean_orphan_desktop_launchers(desktop_dir, &active_ids);
            } else {
                orphans_removed += clean_orphan_desktop_launchers(desktop_dir, &BTreeSet::new());
            }
        }
    }

    Ok(DesktopLauncherApplyResultDto {
        created,
        updated,
        preserved_external,
        icons_missing,
        orphans_removed,
        items,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn push_cstring(buf: &mut Vec<u8>, s: &str) {
        buf.extend_from_slice(s.as_bytes());
        buf.push(0);
    }

    fn write_shortcuts_vdf(steam_root: &Path, app_id: i32, name: &str, icon: &str) {
        let cfg_dir = steam_root.join("userdata/12345/config");
        fs::create_dir_all(&cfg_dir).expect("create config dir");
        let mut buf = Vec::new();
        buf.push(0);
        push_cstring(&mut buf, "shortcuts");
        buf.push(0);
        push_cstring(&mut buf, "0");
        buf.push(2);
        push_cstring(&mut buf, "appid");
        buf.extend_from_slice(&app_id.to_le_bytes());
        buf.push(1);
        push_cstring(&mut buf, "appname");
        push_cstring(&mut buf, name);
        buf.push(1);
        push_cstring(&mut buf, "icon");
        push_cstring(&mut buf, icon);
        buf.push(8);
        buf.push(8);
        buf.push(8);
        fs::write(cfg_dir.join("shortcuts.vdf"), buf).expect("write vdf");
    }

    #[test]
    fn image_magic_validation_rejects_fake_png_and_empty_ico() {
        let dir = tempfile::tempdir().expect("tempdir");
        let fake_png = dir.path().join("fake.png");
        fs::write(&fake_png, b"not actually a png file").unwrap();
        assert!(!is_valid_image_magic(&fake_png));

        let empty_ico = dir.path().join("empty.ico");
        fs::write(&empty_ico, [0, 0, 1, 0, 0, 0]).unwrap();
        assert!(!is_valid_image_magic(&empty_ico));

        let real_png = dir.path().join("real.png");
        fs::write(&real_png, b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR").unwrap();
        assert!(is_valid_image_magic(&real_png));

        let real_webp = dir.path().join("real.webp");
        fs::write(&real_webp, b"RIFF\x12\x00\x00\x00WEBP").unwrap();
        assert!(is_valid_image_magic(&real_webp));
    }

    #[test]
    fn desktop_launchers_preserve_external_file_and_mark_missing_icon() {
        let dir = tempfile::tempdir().expect("tempdir");
        let steam_root = dir.path().join("steam");
        let apps_dir = dir.path().join("apps");
        let desktop_dir = dir.path().join("desktop");
        fs::create_dir_all(&apps_dir).unwrap();
        fs::create_dir_all(&desktop_dir).unwrap();

        let fake_icon = dir.path().join("fake.png");
        fs::write(&fake_icon, b"FAKE_IMAGE").unwrap();

        write_shortcuts_vdf(
            &steam_root,
            987654,
            "Hollow\nKnight",
            &fake_icon.to_string_lossy(),
        );

        let external_file = desktop_dir.join("memcard-srm-987654.desktop");
        let external_content = "[Desktop Entry]\nName=Custom User Launcher\n";
        fs::write(&external_file, external_content).unwrap();

        let preview = preview_desktop_launchers(&[steam_root.clone()], &apps_dir, &desktop_dir)
            .expect("preview");
        assert_eq!(preview.total_found, 1);
        assert_eq!(preview.preserved_external_count, 1);
        assert_eq!(preview.items[0].icon_status, "missing");
        assert_eq!(preview.items[0].action, "preserve_external");

        let result =
            apply_desktop_launchers(&[steam_root], &apps_dir, &desktop_dir).expect("apply");
        assert_eq!(result.created, 1);
        assert_eq!(result.preserved_external, 1);
        assert_eq!(result.icons_missing, 1);
        assert_eq!(
            fs::read_to_string(&external_file).unwrap(),
            external_content
        );

        let created_file = apps_dir.join("memcard-srm-987654.desktop");
        let created_content = fs::read_to_string(&created_file).unwrap();
        let expected_launch_id = ((987654_u64) << 32) | 0x0200_0000;
        assert!(created_content.contains("Name=Hollow\\nKnight"));
        assert!(created_content.contains(&format!(
            "Exec=xdg-open steam://rungameid/{expected_launch_id}"
        )));
        assert_eq!(preview.items[0].launch_id, expected_launch_id.to_string());
        assert!(created_content.contains(MANAGED_MARKER));
        assert!(created_content.contains("X-MemCard-AppId=987654"));
        assert!(!created_content.contains("Icon="));
    }

    #[test]
    fn heroic_shortcut_gets_its_icon_after_artwork_sync_without_duplicates() {
        use super::super::vdf::{upsert_shortcut_in_vdf, ShortcutUpsertSpec};
        let dir = tempfile::tempdir().unwrap();
        let roots = [dir.path().join("Steam")];
        let cfg = roots[0].join("userdata/42/config");
        let apps = dir.path().join("apps");
        let desktop = dir.path().join("Desktop");
        let spec = ShortcutUpsertSpec {
            app_id: 3332100123,
            app_name: "Heroic Game".into(),
            exe: "/usr/bin/heroic".into(),
            start_dir: "/usr/bin".into(),
            icon: String::new(),
            launch_options: r#"--no-gui "heroic://launch?appName=test-id&runner=legendary""#.into(),
            tags: vec![],
        };
        upsert_shortcut_in_vdf(&cfg.join("shortcuts.vdf"), &spec).unwrap();
        let sl = discover_all_shortcuts(&roots).unwrap();
        let launch = sl[0].heroic.as_ref().unwrap();
        let original = heroic_contents(&spec.app_name, launch.program, &launch.args, None);
        let filename = "memcard-heroic-3332100123.desktop";
        for target in [&apps, &desktop] {
            sync_heroic_desktop(&target.join(filename), &original).unwrap();
        }
        let icon = cfg.join("grid/3332100123_icon.png");
        fs::create_dir_all(icon.parent().unwrap()).unwrap();
        fs::write(&icon, PNG_SIGNATURE).unwrap();
        let preview = preview_desktop_launchers(&roots, &apps, &desktop).unwrap();
        assert!(preview.items[0].desktop_path.ends_with(filename));
        assert_eq!(preview.items[0].action, "update");
        let result = apply_desktop_launchers(&roots, &apps, &desktop).unwrap();
        assert_eq!((result.created, result.updated), (0, 2));
        let upgraded = original.replace("Icon=heroic", &format!("Icon={}", icon.display()));
        for target in [&apps, &desktop] {
            assert_eq!(fs::read_to_string(target.join(filename)).unwrap(), upgraded);
            assert!(!target.join("memcard-srm-3332100123.desktop").exists());
            sync_heroic_desktop(&target.join(filename), &original).unwrap();
            assert_eq!(fs::read_to_string(target.join(filename)).unwrap(), upgraded);
        }
        let custom = original.replace("Icon=heroic", "Icon=custom");
        fs::write(apps.join(filename), &custom).unwrap();
        let again = apply_desktop_launchers(&roots, &apps, &desktop).unwrap();
        assert_eq!(
            (again.created, again.updated, again.preserved_external),
            (0, 0, 1)
        );
        assert_eq!(fs::read_to_string(apps.join(filename)).unwrap(), custom);
    }

    #[test]
    fn heroic_binding_updates_existing_launchers_and_preserves_big_picture() {
        use super::super::vdf::{upsert_shortcut_in_vdf, ShortcutUpsertSpec};
        let tmp = tempfile::tempdir().unwrap();
        let roots = [tmp.path().join("Steam")];
        let vdf = roots[0].join("userdata/42/config/shortcuts.vdf");
        let apps = tmp.path().join("applications");
        let desktop = tmp.path().join("Desktop");
        let spec = ShortcutUpsertSpec {
            app_id: 2980540710,
            app_name: "Game".into(),
            exe: "/games/Game/game.exe".into(),
            start_dir: "/games/Game".into(),
            icon: String::new(),
            launch_options: "memcard-pc-sync --game Game --wrap -- %command%".into(),
            tags: vec![],
        };
        upsert_shortcut_in_vdf(&vdf, &spec).unwrap();
        let original = fs::read(&vdf).unwrap();
        let games = [serde_json::json!({
            "launcher":"steam", "is_non_steam":true, "app_id":"2980540710",
            "exe_path":spec.exe,
            "heroic":{"runner":"legendary","app_id":"epic-id","status":"ready"}
        })];
        let file = "memcard-srm-2980540710.desktop";
        let steam_exec = "Exec=xdg-open steam://rungameid/12801324873880174592";
        let initial = discover_with_bindings(&roots, &heroic::SteamBindings::new()).unwrap();
        apply_shortcuts(initial, &apps, &desktop).unwrap();
        assert!(fs::read_to_string(apps.join(file))
            .unwrap()
            .contains(steam_exec));

        let refresh = |games: &[serde_json::Value]| {
            refresh_heroic_launchers(&roots, &apps, &desktop, &heroic::steam_bindings(games))
                .unwrap()
        };
        assert_eq!(refresh(&games).updated, 2);
        assert_eq!(refresh(&games).updated, 0);
        for dir in [&apps, &desktop] {
            let text = fs::read_to_string(dir.join(file)).unwrap();
            let (main, action) = text.split_once("[Desktop Action Steam]").unwrap();
            assert!(main.contains(r#""heroic://launch?appName=epic-id&runner=legendary""#));
            assert!(main.contains("Actions=Steam;"));
            assert!(!main.contains("steam://"));
            assert!(!main.contains("memcard-pc-sync"));
            assert!(action.contains(steam_exec));
        }
        assert_eq!(fs::read(&vdf).unwrap(), original);

        let mut changed = games.clone();
        changed[0]["exe_path"] = serde_json::json!("/games/Other.exe");
        assert!(
            discover_with_bindings(&roots, &heroic::steam_bindings(&changed)).unwrap()[0]
                .heroic
                .is_none()
        );
        changed[0] = games[0].clone();
        changed[0]["heroic"]["status"] = serde_json::json!("uninstalled");
        assert_eq!(refresh(&changed).updated, 2);
        assert!(fs::read_to_string(apps.join(file))
            .unwrap()
            .contains(steam_exec));
    }

    #[test]
    fn heroic_uri_only_uses_validated_store_fields() {
        let mut entry = ShortcutEntry {
            app_id: "123".into(),
            raw_app_id: "123".into(),
            name: "Game".into(),
            exe: "flatpak".into(),
            icon: String::new(),
            start_dir: String::new(),
            launch_options: r#"run com.heroicgameslauncher.hgl "heroic://launch?runner=gog&appName=123" --extra"#.into(),
        };
        let launch = heroic::DesktopLaunch::for_shortcut(&entry, None).unwrap();
        assert_eq!(launch.program, "flatpak");
        assert_eq!(
            launch.args,
            r#"run com.heroicgameslauncher.hgl --no-gui "heroic://launch?appName=123&runner=gog""#
        );
        for query in [
            "runner=nile&appName=%f",
            "runner=gog&appName=x&appName=y",
            "runner=unknown&appName=x",
        ] {
            entry.launch_options = format!("heroic://launch?{query}");
            assert!(heroic::DesktopLaunch::for_shortcut(&entry, None).is_none());
        }
    }

    #[test]
    fn steam_rungameid_64_computes_non_steam_shortcut_id() {
        assert_eq!(
            steam_rungameid_64("3472891030"),
            Some(((3472891030_u64) << 32) | 0x0200_0000)
        );
        assert_eq!(steam_rungameid_64("0"), None);
        assert_eq!(steam_rungameid_64("invalid"), None);
    }

    #[test]
    fn clean_orphan_desktop_launchers_removes_current_and_legacy_managed_orphans() {
        let dir = tempfile::tempdir().unwrap();
        let active_file = dir.path().join("memcard-srm-111.desktop");
        let orphan_file = dir.path().join("memcard-srm-222.desktop");
        let legacy_orphan_file = dir.path().join("memcard-srm-333.desktop");
        let external_file = dir.path().join("user-custom.desktop");

        fs::write(
            &active_file,
            format!("[Desktop Entry]\nName=Active\n{MANAGED_MARKER}\n{APP_ID_KEY}=111\n"),
        )
        .unwrap();
        fs::write(
            &orphan_file,
            format!("[Desktop Entry]\nName=Orphan\n{MANAGED_MARKER}\n{APP_ID_KEY}=222\n"),
        )
        .unwrap();
        fs::write(
            &legacy_orphan_file,
            format!("[Desktop Entry]\nName=Legacy\n{LEGACY_SRM_MARKER}\n{LEGACY_APP_ID_KEY}=333\n"),
        )
        .unwrap();
        fs::write(&external_file, "[Desktop Entry]\nName=User App\n").unwrap();

        let mut active = BTreeSet::new();
        active.insert("111".to_string());
        let removed = clean_orphan_desktop_launchers(dir.path(), &active);
        assert_eq!(removed, 2);
        assert!(active_file.is_file());
        assert!(!orphan_file.exists());
        assert!(!legacy_orphan_file.exists());
        assert!(external_file.is_file());
    }

    #[test]
    fn discover_all_shortcuts_suppresses_stale_noisy_duplicate_and_marks_desktop_orphan() {
        let dir = tempfile::tempdir().unwrap();
        let steam_root = dir.path().join("Steam");
        let sc_path = steam_root.join("userdata/42/config/shortcuts.vdf");
        fs::create_dir_all(sc_path.parent().unwrap()).unwrap();

        let uk_exe = dir.path().join("ULTRAKILL/ULTRAKILL.exe");
        fs::create_dir_all(uk_exe.parent().unwrap()).unwrap();
        fs::write(&uk_exe, b"MZ").unwrap();

        crate::infrastructure::local::vdf::upsert_shortcut_in_vdf(
            &sc_path,
            &crate::infrastructure::local::vdf::ShortcutUpsertSpec {
                app_id: 3400058245,
                app_name: "ULTRAKILL SteamRIP com".into(),
                exe: dir
                    .path()
                    .join("missing/ULTRAKILL.exe")
                    .to_string_lossy()
                    .into_owned(),
                start_dir: String::new(),
                icon: String::new(),
                launch_options: "memcard-pc-sync".into(),
                tags: vec![],
            },
        )
        .unwrap();
        crate::infrastructure::local::vdf::upsert_shortcut_in_vdf(
            &sc_path,
            &crate::infrastructure::local::vdf::ShortcutUpsertSpec {
                app_id: 2288937755,
                app_name: "ULTRAKILL".into(),
                exe: uk_exe.to_string_lossy().into_owned(),
                start_dir: String::new(),
                icon: String::new(),
                launch_options: "memcard-pc-sync".into(),
                tags: vec![],
            },
        )
        .unwrap();

        let apps_dir = dir.path().join("apps");
        let desktop_dir = dir.path().join("desktop");
        fs::create_dir_all(&apps_dir).unwrap();
        fs::create_dir_all(&desktop_dir).unwrap();
        let stale_desktop = desktop_dir.join("memcard-srm-3400058245.desktop");
        fs::write(
            &stale_desktop,
            format!("[Desktop Entry]\nName=ULTRAKILL SteamRIP com\n{MANAGED_MARKER}\n{APP_ID_KEY}=3400058245\n"),
        )
        .unwrap();

        let preview = preview_desktop_launchers(&[steam_root], &apps_dir, &desktop_dir).unwrap();
        assert_eq!(preview.items.len(), 1);
        assert_eq!(preview.items[0].app_id, "2288937755");

        let active_ids: BTreeSet<String> = preview.items.into_iter().map(|i| i.app_id).collect();
        let removed = clean_orphan_desktop_launchers(&desktop_dir, &active_ids);
        assert_eq!(removed, 1);
        assert!(!stale_desktop.exists());
    }
}
