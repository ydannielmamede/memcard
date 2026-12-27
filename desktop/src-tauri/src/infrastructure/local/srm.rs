use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use chrono::Local;
use serde_json::{Map, Value};
use url::Url;
use uuid::Uuid;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    DesktopLauncherApplyResultDto, DesktopLauncherItemDto, DesktopLauncherPreviewDto,
    SrmDetectionDto,
};
pub use crate::infrastructure::local::srm_parsers::{
    apply_parser, list_memcard_parsers, pick_game_directory, pick_save_file, preview_parser_diff,
};
use crate::infrastructure::local::vdf::{parse_shortcuts_file, ShortcutEntry};

const SRM_PRESET_RAW: &str = include_str!("../../../resources/srm-memcard-preset.json");
const SRM_RECOMP_PRESET_RAW: &str =
    include_str!("../../../resources/srm-memcard-recomp-preset.json");
pub(crate) const SRM_CONFIG_FILENAME: &str = "userConfigurations.json";
const MANAGED_MARKER: &str = "X-MemCard-SRM=true";
const APP_ID_KEY: &str = "X-MemCard-SRM-AppId";
pub(crate) const MAX_SRM_CONFIG_BYTES: u64 = 16 * 1024 * 1024;
const ICON_EXTENSIONS: &[&str] = &["ico", "png", "jpg", "jpeg", "webp"];

const PNG_SIGNATURE: &[u8] = b"\x89PNG\r\n\x1a\n";
const JPEG_SIGNATURE: &[u8] = b"\xff\xd8\xff";
const ICO_SIGNATURE: &[u8] = b"\x00\x00\x01\x00";
const WEBP_RIFF_SIGNATURE: &[u8] = b"RIFF";
const WEBP_SIGNATURE: &[u8] = b"WEBP";

pub(crate) const DIFF_FIELDS: &[&str] = &[
    "configTitle",
    "parserType",
    "parserId",
    "romDirectory",
    "steamDirectory",
    "compatToolName",
    "executable",
    "executableArgs",
    "steamInputEnabled",
    "disabled",
    "parserInputs",
    "version",
];

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME").map(PathBuf::from)
}

fn xdg_config_home() -> Option<PathBuf> {
    std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home_dir().map(|h| h.join(".config")))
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

fn candidate_srm_dirs(extra_srm_dir: Option<&str>) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Some(extra) = extra_srm_dir.map(str::trim).filter(|s| !s.is_empty()) {
        candidates.push(expand_tilde(extra));
    }
    if let Some(config_home) = xdg_config_home() {
        candidates.push(config_home.join("steam-rom-manager/userData"));
    }
    if let Some(home) = home_dir() {
        candidates.push(
            home.join(
                ".var/app/com.steamgriddb.steam-rom-manager/config/steam-rom-manager/userData",
            ),
        );
        candidates.push(
            home.join(
                ".var/app/com.steamgriddb.steam-rom-manager/.config/steam-rom-manager/userData",
            ),
        );
    }
    dedupe_existing_dirs(candidates)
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

fn is_srm_token(token: &str) -> bool {
    let lower = token.to_ascii_lowercase();
    lower.contains("steam-rom-manager")
        || lower.contains("steam rom manager")
        || lower.contains("steamrommanager")
        || lower.contains("steam-rom-manag")
        || lower.contains("com.steamgriddb.steam-rom-manager")
}

/// Verifica se o Steam ROM Manager está em execução lendo `/proc/<pid>/{comm,cmdline}` sem shell.
pub fn is_srm_running() -> bool {
    let my_pid = std::process::id();
    let Ok(proc_dir) = fs::read_dir("/proc") else {
        return false;
    };

    for entry in proc_dir.flatten() {
        let name = entry.file_name();
        let Some(name_str) = name.to_str() else {
            continue;
        };
        let Ok(pid) = name_str.parse::<u32>() else {
            continue;
        };
        if pid == my_pid {
            continue;
        }

        let proc_path = entry.path();
        if let Ok(comm) = fs::read_to_string(proc_path.join("comm")) {
            if is_srm_token(comm.trim()) {
                return true;
            }
        }

        if let Ok(cmdline) = fs::read(proc_path.join("cmdline")) {
            if cmdline.is_empty() {
                continue;
            }
            for arg in cmdline.split(|&b| b == 0).filter(|s| !s.is_empty()) {
                let text = String::from_utf8_lossy(arg);
                if is_srm_token(&text) {
                    return true;
                }
            }
        }
    }
    false
}

/// Detecta instalações da Steam, pastas de dados do Steam ROM Manager e arquivos `shortcuts.vdf`.
pub fn detect_steam_and_srm(
    extra_steam_roots: &[String],
    extra_srm_dir: Option<&str>,
) -> SrmDetectionDto {
    let steam_roots = candidate_steam_roots(extra_steam_roots);
    let srm_dirs = candidate_srm_dirs(extra_srm_dir);
    let srm_config_exists = srm_dirs
        .iter()
        .any(|dir| dir.join(SRM_CONFIG_FILENAME).is_file());
    let shortcuts_files = discover_shortcuts_files(&steam_roots);

    SrmDetectionDto {
        steam_roots: steam_roots
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect(),
        srm_user_data_dirs: srm_dirs
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect(),
        srm_config_exists,
        srm_running: is_srm_running(),
        shortcuts_files: shortcuts_files
            .into_iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect(),
    }
}

pub(crate) fn parse_preset_template() -> AppResult<Map<String, Value>> {
    let parsed: Value = serde_json::from_str(SRM_PRESET_RAW)
        .map_err(|err| DomainError::Unexpected(format!("Preset SRM embutido inválido: {err}")))?;
    let first = parsed
        .as_array()
        .and_then(|items| items.first())
        .and_then(Value::as_object)
        .ok_or_else(|| {
            DomainError::Unexpected("Preset SRM embutido não contém um objeto de parser.".into())
        })?;
    Ok(first.clone())
}

pub(crate) fn parse_preset_template_for_kind(kind: &str) -> AppResult<Map<String, Value>> {
    if matches!(kind, "switch_recomp" | "recomp" | "native") {
        let parsed: Value = serde_json::from_str(SRM_RECOMP_PRESET_RAW).map_err(|err| {
            DomainError::Unexpected(format!(
                "Preset SRM Nativos / Recompilados embutido inválido: {err}"
            ))
        })?;
        let mut template = parsed
            .as_array()
            .and_then(|items| items.first())
            .and_then(Value::as_object)
            .cloned()
            .ok_or_else(|| {
                DomainError::Unexpected(
                    "Preset SRM Nativos / Recompilados embutido não contém um objeto de parser."
                        .into(),
                )
            })?;
        let switch_bin =
            crate::infrastructure::local::switch_agent::default_switch_agent_binary_path();
        let mut exec_obj = template
            .get("executable")
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();
        exec_obj.insert(
            "path".into(),
            Value::String(switch_bin.to_string_lossy().into_owned()),
        );
        template.insert("executable".into(), Value::Object(exec_obj));
        return Ok(template);
    }
    parse_preset_template()
}

pub(crate) fn resolve_srm_user_data_dir(user_data_dir: Option<&str>) -> AppResult<PathBuf> {
    if let Some(raw) = user_data_dir.map(str::trim).filter(|s| !s.is_empty()) {
        let dir = expand_tilde(raw);
        if !dir.is_dir() {
            return Err(DomainError::NotFound(format!(
                "Pasta userData do Steam ROM Manager não encontrada: {}",
                dir.display()
            )));
        }
        return Ok(dir);
    }

    let dirs = candidate_srm_dirs(None);
    if let Some(with_cfg) = dirs
        .iter()
        .find(|dir| dir.join(SRM_CONFIG_FILENAME).is_file())
    {
        return Ok(with_cfg.clone());
    }
    if let Some(first) = dirs.first() {
        return Ok(first.clone());
    }

    Err(DomainError::NotFound(
        "Não encontrei os dados do Steam ROM Manager. Abra o SRM uma vez ou informe a pasta userData."
            .into(),
    ))
}

pub(crate) fn load_user_configurations(config_path: &Path) -> AppResult<(bool, Vec<Value>)> {
    let meta = match fs::symlink_metadata(config_path) {
        Ok(meta) => meta,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok((false, Vec::new())),
        Err(err) if err.kind() == std::io::ErrorKind::PermissionDenied => {
            return Err(DomainError::PermissionDenied(format!(
                "Permissão negada ao inspecionar {}: {err}",
                config_path.display()
            )));
        }
        Err(err) => {
            return Err(DomainError::Unexpected(format!(
                "Falha ao inspecionar {}: {err}",
                config_path.display()
            )));
        }
    };
    if meta.file_type().is_symlink() {
        return Err(DomainError::Validation(format!(
            "Links simbólicos não são permitidos em {}.",
            config_path.display()
        )));
    }
    if meta.len() > MAX_SRM_CONFIG_BYTES {
        return Err(DomainError::Validation(format!(
            "Arquivo {} excede o limite de 16 MiB.",
            config_path.display()
        )));
    }

    let file = File::open(config_path).map_err(|err| match err.kind() {
        std::io::ErrorKind::PermissionDenied => DomainError::PermissionDenied(format!(
            "Permissão negada ao ler {}: {err}",
            config_path.display()
        )),
        _ => DomainError::Unexpected(format!("Falha ao abrir {}: {err}", config_path.display())),
    })?;
    let mut raw_bytes = Vec::new();
    file.take(MAX_SRM_CONFIG_BYTES + 1)
        .read_to_end(&mut raw_bytes)
        .map_err(|err| {
            DomainError::Unexpected(format!("Falha ao ler {}: {err}", config_path.display()))
        })?;
    if raw_bytes.len() as u64 > MAX_SRM_CONFIG_BYTES {
        return Err(DomainError::Validation(format!(
            "Arquivo {} excede o limite de 16 MiB.",
            config_path.display()
        )));
    }
    let raw = String::from_utf8(raw_bytes).map_err(|err| {
        DomainError::Validation(format!(
            "UTF-8 inválido em {}: {err}",
            config_path.display()
        ))
    })?;

    let value: Value = serde_json::from_str(&raw).map_err(|err| {
        DomainError::Validation(format!("JSON inválido em {}: {err}", config_path.display()))
    })?;

    let Some(items) = value.as_array() else {
        return Err(DomainError::Validation(format!(
            "Formato inesperado em {}; esperado array JSON.",
            config_path.display()
        )));
    };
    if items.iter().any(|item| !item.is_object()) {
        return Err(DomainError::Validation(format!(
            "Formato inesperado em {}; todos os itens devem ser objetos JSON.",
            config_path.display()
        )));
    }

    Ok((true, items.clone()))
}

pub(crate) fn format_value_brief(val: Option<&Value>) -> String {
    match val {
        None | Some(Value::Null) => "<vazio>".to_string(),
        Some(Value::String(s)) if s.is_empty() => "<vazio>".to_string(),
        Some(Value::String(s)) => s.clone(),
        Some(other) => other.to_string(),
    }
}

pub(crate) fn next_backup_path(config_path: &Path) -> PathBuf {
    let file_name = config_path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| SRM_CONFIG_FILENAME.to_string());
    let stamp = Local::now().format("%Y%m%d-%H%M%S").to_string();
    let mut candidate = config_path.with_file_name(format!("{file_name}.memcard-backup-{stamp}"));
    let mut suffix = 1usize;
    while candidate.exists() {
        candidate =
            config_path.with_file_name(format!("{file_name}.memcard-backup-{stamp}-{suffix}"));
        suffix += 1;
    }
    candidate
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

    for id in ids {
        for dir in icon_dirs {
            for ext in ICON_EXTENSIONS {
                let candidate = dir.join(format!("{id}_icon.{ext}"));
                if candidate.is_file() && is_valid_image_magic(&candidate) {
                    return Some(candidate);
                }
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

/// Converte o AppID de 32 bits do `shortcuts.vdf` no GameID de 64 bits exigido pelo Steam
/// para `steam://rungameid/<id>` em atalhos não-Steam: `(appid_u32 << 32) | 0x02000000`.
pub fn steam_rungameid_64(app_id: &str) -> Option<u64> {
    let parsed: u32 = app_id.trim().parse().ok()?;
    if parsed == 0 {
        return None;
    }
    Some((u64::from(parsed) << 32) | 0x0200_0000)
}

fn launcher_contents(entry: &ShortcutEntry, icon_path: Option<&Path>) -> String {
    let launch_id = steam_rungameid_64(&entry.app_id)
        .map(|id| id.to_string())
        .unwrap_or_else(|| entry.app_id.clone());
    let mut lines = vec![
        "[Desktop Entry]".to_string(),
        "Version=1.0".to_string(),
        "Type=Application".to_string(),
        format!("Name={}", desktop_escape(&entry.name)),
        format!("Exec=xdg-open steam://rungameid/{launch_id}"),
    ];
    if let Some(icon) = icon_path {
        lines.push(format!("Icon={}", desktop_escape(&icon.to_string_lossy())));
    }
    lines.push("TryExec=xdg-open".to_string());
    lines.push("Terminal=false".to_string());
    lines.push("Categories=Game;".to_string());
    lines.push("StartupNotify=true".to_string());
    lines.push(MANAGED_MARKER.to_string());
    lines.push(format!("{APP_ID_KEY}={}", entry.app_id));

    let mut content = lines.join("\n");
    content.push('\n');
    content
}

struct DiscoveredShortcut {
    entry: ShortcutEntry,
    icon_dirs: Vec<PathBuf>,
}

fn discover_all_shortcuts(steam_roots: &[PathBuf]) -> AppResult<Vec<DiscoveredShortcut>> {
    let files = discover_shortcuts_files(steam_roots);
    let mut by_id: BTreeMap<String, DiscoveredShortcut> = BTreeMap::new();

    for path in files {
        let entries = parse_shortcuts_file(&path)?;
        let mut icon_dirs = Vec::new();
        if let Some(config_dir) = path.parent() {
            icon_dirs.push(config_dir.join("grid"));
        }
        // userdata/<id>/config/shortcuts.vdf -> raiz Steam é 4 níveis acima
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
                        entry,
                        icon_dirs: icon_dirs.clone(),
                    },
                );
            }
        }
    }

    Ok(by_id.into_values().collect())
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
    if !path.exists() {
        return Ok(TargetAction::Create);
    }
    let existing = fs::read_to_string(path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler arquivo .desktop existente {}: {err}",
            path.display()
        ))
    })?;
    if !existing.contains(MANAGED_MARKER) {
        return Ok(TargetAction::PreserveExternal);
    }
    Ok(TargetAction::Update {
        unchanged: existing == desired_content,
    })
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
        let icon = find_explicit_local_icon(&shortcut.entry, &shortcut.icon_dirs);
        let content = launcher_contents(&shortcut.entry, icon.as_deref());
        let filename = format!("memcard-srm-{}.desktop", shortcut.entry.app_id);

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
        let (effective_icon, icon_source) =
            resolve_icon_with_source(&shortcut.entry, &shortcut.icon_dirs);
        items.push(DesktopLauncherItemDto {
            app_id: shortcut.entry.app_id,
            launch_id,
            name: shortcut.entry.name,
            icon_status: if effective_icon.is_some() {
                "local".to_string()
            } else {
                "missing".to_string()
            },
            icon_path: effective_icon.map(|p| p.to_string_lossy().into_owned()),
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

/// Cria/atualiza atalhos `.desktop` gerenciados preservando arquivos externos sem `X-MemCard-SRM=true`.
pub fn apply_desktop_launchers(
    steam_roots: &[PathBuf],
    apps_dir: &Path,
    desktop_dir: &Path,
) -> AppResult<DesktopLauncherApplyResultDto> {
    let shortcuts = discover_all_shortcuts(steam_roots)?;
    let target_dirs = unique_target_dirs(apps_dir, desktop_dir);

    let mut created = 0usize;
    let mut updated = 0usize;
    let mut preserved_external = 0usize;
    let mut icons_missing = 0usize;
    let mut items = Vec::with_capacity(shortcuts.len());

    for shortcut in shortcuts {
        let icon = find_explicit_local_icon(&shortcut.entry, &shortcut.icon_dirs);
        if icon.is_none() {
            icons_missing += 1;
        }
        let content = launcher_contents(&shortcut.entry, icon.as_deref());
        let filename = format!("memcard-srm-{}.desktop", shortcut.entry.app_id);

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
        let (effective_icon, icon_source) =
            resolve_icon_with_source(&shortcut.entry, &shortcut.icon_dirs);
        items.push(DesktopLauncherItemDto {
            app_id: shortcut.entry.app_id,
            launch_id,
            name: shortcut.entry.name,
            icon_status: if effective_icon.is_some() {
                "local".to_string()
            } else {
                "missing".to_string()
            },
            icon_path: effective_icon.map(|p| p.to_string_lossy().into_owned()),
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

fn extract_managed_app_id(content: &str) -> Option<String> {
    if !content.contains(MANAGED_MARKER) {
        return None;
    }
    for line in content.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix(&format!("{APP_ID_KEY}=")) {
            let id = rest.trim();
            if is_valid_app_id(id) {
                return Some(id.to_string());
            }
        }
    }
    None
}

/// Remove exclusivamente `.desktop` órfãos que contenham `X-MemCard-SRM=true` e cujo `AppId`
/// não exista mais em `active_app_ids`. Nunca remove arquivos externos criados pelo usuário.
pub fn clean_orphan_desktop_launchers(
    dir: &Path,
    active_app_ids: &BTreeSet<String>,
) -> usize {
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
/// opção Área de Trabalho e limpeza segura de órfãos marcados com `X-MemCard-SRM=true`.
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

    let mut active_ids: BTreeSet<String> = shortcuts.iter().map(|s| s.entry.app_id.clone()).collect();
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
        let content = launcher_contents(&shortcut.entry, icon.as_deref());
        let filename = format!("memcard-srm-{}.desktop", shortcut.entry.app_id);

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
            (act.to_string(), target_dirs[target_dirs.len() - 1].join(&filename))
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
        assert_eq!(result.created, 1); // apps_dir only
        assert_eq!(result.preserved_external, 1); // desktop_dir untouched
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
        assert!(created_content.contains("X-MemCard-SRM-AppId=987654"));
        assert!(!created_content.contains("Icon="));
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
    fn clean_orphan_desktop_launchers_only_removes_managed_orphans() {
        let dir = tempfile::tempdir().unwrap();
        let active_file = dir.path().join("memcard-srm-111.desktop");
        let orphan_file = dir.path().join("memcard-srm-222.desktop");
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
        fs::write(&external_file, "[Desktop Entry]\nName=User App\n").unwrap();

        let mut active = BTreeSet::new();
        active.insert("111".to_string());
        let removed = clean_orphan_desktop_launchers(dir.path(), &active);
        assert_eq!(removed, 1);
        assert!(active_file.is_file());
        assert!(!orphan_file.exists());
        assert!(external_file.is_file());
    }
}
