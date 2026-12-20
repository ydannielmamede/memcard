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
    ParserApplyResultDto, ParserDiffDto, ParserDiffLineDto, SrmDetectionDto,
};
use crate::infrastructure::local::vdf::{parse_shortcuts_file, ShortcutEntry};

const SRM_PRESET_RAW: &str = include_str!("../../../resources/srm-memcard-preset.json");
const SRM_CONFIG_FILENAME: &str = "userConfigurations.json";
const MANAGED_MARKER: &str = "X-MemCard-SRM=true";
const APP_ID_KEY: &str = "X-MemCard-SRM-AppId";
const MAX_SRM_CONFIG_BYTES: u64 = 16 * 1024 * 1024;
const ICON_EXTENSIONS: &[&str] = &["ico", "png", "jpg", "jpeg", "webp"];

const PNG_SIGNATURE: &[u8] = b"\x89PNG\r\n\x1a\n";
const JPEG_SIGNATURE: &[u8] = b"\xff\xd8\xff";
const ICO_SIGNATURE: &[u8] = b"\x00\x00\x01\x00";
const WEBP_RIFF_SIGNATURE: &[u8] = b"RIFF";
const WEBP_SIGNATURE: &[u8] = b"WEBP";

const DIFF_FIELDS: &[&str] = &[
    "configTitle",
    "parserType",
    "parserId",
    "romDirectory",
    "steamDirectory",
    "compatToolName",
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

fn expand_tilde(raw: &str) -> PathBuf {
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

fn parse_preset_template() -> AppResult<Map<String, Value>> {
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

fn resolve_srm_user_data_dir(user_data_dir: Option<&str>) -> AppResult<PathBuf> {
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

fn load_user_configurations(config_path: &Path) -> AppResult<(bool, Vec<Value>)> {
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

fn format_value_brief(val: Option<&Value>) -> String {
    match val {
        None | Some(Value::Null) => "<vazio>".to_string(),
        Some(Value::String(s)) if s.is_empty() => "<vazio>".to_string(),
        Some(Value::String(s)) => s.clone(),
        Some(other) => other.to_string(),
    }
}

struct MergedParserPlan {
    action: String,
    parser_title: String,
    configs: Vec<Value>,
    lines: Vec<ParserDiffLineDto>,
}

fn build_merged_parser_plan(existing: &[Value]) -> AppResult<MergedParserPlan> {
    let mut template = parse_preset_template()?;
    let title = template
        .get("configTitle")
        .and_then(Value::as_str)
        .ok_or_else(|| DomainError::Unexpected("Preset SRM sem campo configTitle.".into()))?
        .to_string();

    let matches: Vec<usize> = existing
        .iter()
        .enumerate()
        .filter_map(|(idx, item)| {
            let item_title = item.get("configTitle").and_then(Value::as_str)?;
            if item_title == title {
                Some(idx)
            } else {
                None
            }
        })
        .collect();

    if matches.len() > 1 {
        return Err(DomainError::Conflict(format!(
            "Há {} parsers chamados '{title}'; remova a duplicata manualmente e tente novamente.",
            matches.len()
        )));
    }

    let mut configs = existing.to_vec();
    let mut lines = Vec::new();
    let action;

    if let Some(&idx) = matches.first() {
        action = "update".to_string();
        let current = configs[idx]
            .as_object()
            .ok_or_else(|| DomainError::Validation("Parser existente inválido.".into()))?;

        if let Some(existing_id) = current
            .get("parserId")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
        {
            template.insert("parserId".into(), Value::String(existing_id.to_string()));
        }
        if let Some(existing_rom_dir) = current
            .get("romDirectory")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
        {
            template.insert(
                "romDirectory".into(),
                Value::String(existing_rom_dir.to_string()),
            );
        }

        for field in DIFF_FIELDS {
            let old_val = current.get(*field);
            let new_val = template.get(*field);
            if old_val == new_val {
                lines.push(ParserDiffLineDto {
                    op: "=".into(),
                    field: (*field).into(),
                    detail: format_value_brief(new_val),
                });
            } else {
                lines.push(ParserDiffLineDto {
                    op: "~".into(),
                    field: (*field).into(),
                    detail: format!(
                        "{} -> {}",
                        format_value_brief(old_val),
                        format_value_brief(new_val)
                    ),
                });
            }
        }

        let other_count = configs.len().saturating_sub(1);
        if other_count > 0 {
            lines.push(ParserDiffLineDto {
                op: "=".into(),
                field: "outrosParsers".into(),
                detail: format!("{other_count} parser(s) existente(s) preservado(s)"),
            });
        }

        configs[idx] = Value::Object(template);
    } else {
        action = "create".to_string();
        for field in DIFF_FIELDS {
            lines.push(ParserDiffLineDto {
                op: "+".into(),
                field: (*field).into(),
                detail: format_value_brief(template.get(*field)),
            });
        }
        if !configs.is_empty() {
            lines.push(ParserDiffLineDto {
                op: "=".into(),
                field: "outrosParsers".into(),
                detail: format!("{} parser(s) existente(s) preservado(s)", configs.len()),
            });
        }
        configs.push(Value::Object(template));
    }

    Ok(MergedParserPlan {
        action,
        parser_title: title,
        configs,
        lines,
    })
}

fn next_backup_path(config_path: &Path) -> PathBuf {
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

fn write_file_atomic(path: &Path, bytes: &[u8], mode: Option<u32>) -> AppResult<()> {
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

/// Gera a prévia (diff) do parser MemCard para o Steam ROM Manager sem alterar arquivos.
pub fn preview_parser_diff(user_data_dir: Option<&str>) -> AppResult<ParserDiffDto> {
    let dir = resolve_srm_user_data_dir(user_data_dir)?;
    let config_path = dir.join(SRM_CONFIG_FILENAME);
    let (exists, existing) = load_user_configurations(&config_path)?;
    let plan = build_merged_parser_plan(&existing)?;
    let backup_preview_path = if exists {
        Some(
            next_backup_path(&config_path)
                .to_string_lossy()
                .into_owned(),
        )
    } else {
        None
    };

    Ok(ParserDiffDto {
        config_path: config_path.to_string_lossy().into_owned(),
        backup_preview_path,
        action: plan.action,
        parser_title: plan.parser_title,
        srm_running: is_srm_running(),
        lines: plan.lines,
    })
}

/// Aplica o parser MemCard ao `userConfigurations.json` com backup e escrita atômica.
pub fn apply_parser(
    user_data_dir: Option<&str>,
    allow_when_running_for_test: bool,
) -> AppResult<ParserApplyResultDto> {
    if !allow_when_running_for_test && is_srm_running() {
        return Err(DomainError::SrmRunning(
            "O Steam ROM Manager está em execução. Feche-o antes de aplicar o parser.".into(),
        ));
    }

    let dir = resolve_srm_user_data_dir(user_data_dir)?;
    let config_path = dir.join(SRM_CONFIG_FILENAME);
    let (exists, existing) = load_user_configurations(&config_path)?;
    let plan = build_merged_parser_plan(&existing)?;

    let mut existing_mode: Option<u32> = None;
    let backup_path = if exists {
        let meta = fs::symlink_metadata(&config_path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao inspecionar {}: {err}",
                config_path.display()
            ))
        })?;
        if meta.file_type().is_symlink() {
            return Err(DomainError::Validation(format!(
                "Links simbólicos não são permitidos em {}.",
                config_path.display()
            )));
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            existing_mode = Some(meta.permissions().mode() & 0o777);
        }
        let target = next_backup_path(&config_path);
        let original_file = File::open(&config_path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao abrir {} para backup: {err}",
                config_path.display()
            ))
        })?;
        let mut original_bytes = Vec::new();
        original_file
            .take(MAX_SRM_CONFIG_BYTES + 1)
            .read_to_end(&mut original_bytes)
            .map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao ler {} para backup: {err}",
                    config_path.display()
                ))
            })?;
        if original_bytes.len() as u64 > MAX_SRM_CONFIG_BYTES {
            return Err(DomainError::Validation(format!(
                "Arquivo {} excede o limite de 16 MiB.",
                config_path.display()
            )));
        }
        write_file_atomic(&target, &original_bytes, existing_mode)?;
        Some(target)
    } else {
        None
    };

    let mut serialized = serde_json::to_string_pretty(&plan.configs)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao serializar JSON: {err}")))?;
    serialized.push('\n');

    write_file_atomic(
        &config_path,
        serialized.as_bytes(),
        existing_mode.or(Some(0o644)),
    )?;

    Ok(ParserApplyResultDto {
        config_path: config_path.to_string_lossy().into_owned(),
        backup_path: backup_path.map(|p| p.to_string_lossy().into_owned()),
        action: plan.action,
        parser_title: plan.parser_title,
    })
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
        });
    }

    Ok(DesktopLauncherApplyResultDto {
        created,
        updated,
        preserved_external,
        icons_missing,
        items,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;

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
        fs::write(cfg_dir.join("shortcuts.vdf"), buf).expect("write vdf");
    }

    #[test]
    fn parser_diff_create_then_update_preserves_fields_and_creates_backup() {
        let dir = tempfile::tempdir().expect("tempdir");
        let user_data = dir.path().to_string_lossy().into_owned();

        // Create flow
        let create_diff = preview_parser_diff(Some(&user_data)).expect("create diff");
        assert_eq!(create_diff.action, "create");
        assert!(create_diff.backup_preview_path.is_none());
        assert!(create_diff
            .lines
            .iter()
            .any(|l| l.op == "+" && l.field == "configTitle"));

        let applied = apply_parser(Some(&user_data), true).expect("apply create");
        assert_eq!(applied.action, "create");
        assert!(applied.backup_path.is_none());

        // Add another parser and customize parserId + romDirectory
        let cfg_path = dir.path().join(SRM_CONFIG_FILENAME);
        let mut parsed: Vec<Value> =
            serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        parsed[0]["parserId"] = Value::String("custom-parser-id".into());
        parsed[0]["romDirectory"] = Value::String("/games/windows".into());
        parsed.push(serde_json::json!({
            "configTitle": "Outro Parser",
            "parserId": "other-99"
        }));
        fs::write(&cfg_path, serde_json::to_string_pretty(&parsed).unwrap()).unwrap();

        // Update flow
        let update_diff = preview_parser_diff(Some(&user_data)).expect("update diff");
        assert_eq!(update_diff.action, "update");
        assert!(update_diff.backup_preview_path.is_some());
        assert!(update_diff
            .lines
            .iter()
            .any(|l| l.field == "parserId" && l.op == "=" && l.detail == "custom-parser-id"));
        assert!(update_diff
            .lines
            .iter()
            .any(|l| l.field == "romDirectory" && l.op == "=" && l.detail == "/games/windows"));

        let updated = apply_parser(Some(&user_data), true).expect("apply update");
        assert_eq!(updated.action, "update");
        let backup = PathBuf::from(updated.backup_path.expect("backup must be created"));
        assert!(backup.is_file());

        let after: Vec<Value> =
            serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(after.len(), 2);
        assert_eq!(after[0]["parserId"], "custom-parser-id");
        assert_eq!(after[0]["romDirectory"], "/games/windows");
        assert_eq!(after[1]["configTitle"], "Outro Parser");
        assert_eq!(after[1]["parserId"], "other-99");
    }

    #[test]
    fn parser_rejects_non_array_json() {
        let dir = tempfile::tempdir().expect("tempdir");
        fs::write(dir.path().join(SRM_CONFIG_FILENAME), r#"{"invalid": true}"#).unwrap();
        let err = preview_parser_diff(Some(&dir.path().to_string_lossy()))
            .expect_err("non-array must fail");
        assert_eq!(err.code(), ErrorCode::ValidationError);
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
}
