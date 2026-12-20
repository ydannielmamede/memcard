use std::collections::{BTreeMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde_json::{json, Map, Value};
use tokio_util::sync::CancellationToken;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    SwitchAgentConfigInputDto, SwitchAgentStatusDto, SwitchEmulatorPresetDto,
    SwitchEmulatorRootDto, SwitchGameDto,
};
use crate::domain::redaction::redact_secrets;
use crate::infrastructure::filesystem::atomic::atomic_write_bytes;
use crate::infrastructure::local::pc_agent::{
    expand_tilde, find_host_binary, find_host_python3, find_in_path, home_dir, is_executable,
    is_systemd_user_available, is_version_newer, read_bundled_agent_version_for,
    read_script_agent_version, run_systemctl, sanitize_std_command, spawn_and_capture,
    validate_game_name_arg,
};

pub const SWITCH_WATCH_UNIT_NAME: &str = "switch-sync-watch.service";
pub const DEFAULT_SWITCH_REMOTE: &str = "memcard-jksv";

const MAX_CONFIG_BYTES: u64 = 4 * 1024 * 1024;
const MAX_STATE_BYTES: u64 = 8 * 1024 * 1024;
const VALID_CONFLICT_POLICIES: &[&str] = &["newest", "switch", "pc", "ask"];

pub fn default_switch_agent_config_path() -> PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".config"));
    base.join("memcard/switch-sync.json")
}

pub fn default_switch_agent_state_dir() -> PathBuf {
    let base = std::env::var_os("XDG_STATE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local/state"));
    base.join("memcard/switch-sync")
}

pub fn default_switch_agent_binary_path() -> PathBuf {
    home_dir().join(".local/bin/memcard-switch-sync")
}

pub fn switch_watch_unit_path() -> PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".config"));
    base.join("systemd/user").join(SWITCH_WATCH_UNIT_NAME)
}

fn validate_remote_name(raw: &str) -> AppResult<String> {
    let trimmed = raw.trim().trim_end_matches(':');
    if trimmed.is_empty() || trimmed.len() > 64 {
        return Err(DomainError::Validation(
            "Nome do remote rclone inválido (1 a 64 caracteres).".to_string(),
        ));
    }
    if !trimmed
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
    {
        return Err(DomainError::Validation(
            "Nome do remote rclone deve conter apenas letras, números, '.', '_' ou '-'."
                .to_string(),
        ));
    }
    Ok(trimmed.to_string())
}

fn validate_no_control(raw: &str, label: &str) -> AppResult<String> {
    let trimmed = raw.trim();
    if trimmed.chars().any(char::is_control) {
        return Err(DomainError::Validation(format!(
            "O campo '{label}' contém caracteres de controle inválidos."
        )));
    }
    Ok(trimmed.to_string())
}

fn validate_jksv_folder(raw: &str) -> AppResult<String> {
    let cleaned = validate_no_control(raw, "Pasta JKSV")?;
    if cleaned.is_empty() {
        return Err(DomainError::Validation(
            "Informe o nome da pasta JKSV.".to_string(),
        ));
    }
    if cleaned.starts_with('/') || cleaned.ends_with('/') || cleaned.contains('\\') {
        return Err(DomainError::Validation(
            "A pasta JKSV não pode começar/terminar com '/' nem conter '\\'.".to_string(),
        ));
    }
    if cleaned.split('/').any(|part| part.is_empty() || part == "." || part == "..") {
        return Err(DomainError::Validation(
            "A pasta JKSV não pode conter segmentos vazios, '.' ou '..'.".to_string(),
        ));
    }
    Ok(cleaned)
}

fn slugify_name(name: &str) -> String {
    let mut out = String::new();
    let mut prev_dash = false;
    for ch in name.trim().to_lowercase().chars() {
        if ch.is_ascii_alphanumeric() {
            out.push(ch);
            prev_dash = false;
        } else if !prev_dash && !out.is_empty() {
            out.push('-');
            prev_dash = true;
        }
    }
    while out.ends_with('-') {
        out.pop();
    }
    if out.is_empty() {
        "game".to_string()
    } else {
        out
    }
}

pub fn find_bundled_switch_agent_script(resource_dir: Option<&Path>) -> Option<PathBuf> {
    let dir = resource_dir?;
    let candidates = [
        dir.join("resources").join("switch-pc-sync.py"),
        dir.join("switch-pc-sync.py"),
    ];
    for script in candidates {
        if let Ok(meta) = fs::symlink_metadata(&script) {
            if !meta.file_type().is_symlink() && meta.is_file() {
                return Some(script);
            }
        }
    }
    None
}

pub fn install_persistent_switch_agent(
    binary_path: &Path,
    resource_dir: Option<&Path>,
) -> AppResult<String> {
    let Some(bundled) = find_bundled_switch_agent_script(resource_dir) else {
        return Err(DomainError::AgentNotInstalled(
            "Script embutido switch-pc-sync.py não encontrado neste pacote.".to_string(),
        ));
    };
    let src_meta = fs::symlink_metadata(&bundled).map_err(|err| {
        DomainError::AgentNotInstalled(format!("Script embutido inacessível: {err}"))
    })?;
    if src_meta.file_type().is_symlink() || !src_meta.is_file() {
        return Err(DomainError::PermissionDenied(
            "Script embutido inválido ou é link simbólico.".to_string(),
        ));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if src_meta.permissions().mode() & 0o022 != 0 {
            return Err(DomainError::PermissionDenied(
                "Script embutido gravável por grupo/outros; instalação bloqueada.".to_string(),
            ));
        }
    }
    if let Ok(dst_meta) = fs::symlink_metadata(binary_path) {
        if dst_meta.file_type().is_symlink() {
            return Err(DomainError::PermissionDenied(
                "Destino ~/.local/bin/memcard-switch-sync é um link simbólico; instalação bloqueada."
                    .to_string(),
            ));
        }
    }
    let bytes = fs::read(&bundled)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao ler script embutido: {err}")))?;
    atomic_write_bytes(binary_path, &bytes, false)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(binary_path, fs::Permissions::from_mode(0o755)).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao definir permissão executável: {err}"))
        })?;
    }
    let version = read_script_agent_version(binary_path)
        .or_else(|| read_bundled_agent_version_for(resource_dir, "switch"))
        .unwrap_or_else(|| "desconhecida".to_string());
    Ok(format!(
        "Agente Switch/JKSV v{version} instalado em {}.",
        binary_path.display()
    ))
}

pub fn detect_linux_switch_emulators() -> Vec<SwitchEmulatorPresetDto> {
    let candidates: &[(&str, &str, &[&str])] = &[
        (
            "Eden",
            "~/.local/share/eden/nand/user/save/0000000000000000",
            &["eden"],
        ),
        (
            "Eden (Flatpak)",
            "~/.var/app/dev.eden_emu.eden/data/eden/nand/user/save/0000000000000000",
            &["eden"],
        ),
        (
            "Eden (Flatpak)",
            "~/.var/app/org.eden_emu.eden/data/eden/nand/user/save/0000000000000000",
            &["eden"],
        ),
        (
            "Sudachi",
            "~/.local/share/sudachi/nand/user/save/0000000000000000",
            &["sudachi"],
        ),
        (
            "Sudachi (Flatpak)",
            "~/.var/app/dev.sudachi_emu.sudachi/data/sudachi/nand/user/save/0000000000000000",
            &["sudachi"],
        ),
        (
            "Citron",
            "~/.local/share/citron/nand/user/save/0000000000000000",
            &["citron"],
        ),
        (
            "Citron (Flatpak)",
            "~/.var/app/org.citron_emu.citron/data/citron/nand/user/save/0000000000000000",
            &["citron"],
        ),
        (
            "Yuzu",
            "~/.local/share/yuzu/nand/user/save/0000000000000000",
            &["yuzu"],
        ),
        (
            "Yuzu (Flatpak)",
            "~/.var/app/org.yuzu_emu.yuzu/data/yuzu/nand/user/save/0000000000000000",
            &["yuzu"],
        ),
        (
            "Suyu",
            "~/.local/share/suyu/nand/user/save/0000000000000000",
            &["suyu"],
        ),
        (
            "Suyu (Flatpak)",
            "~/.var/app/dev.suyu_emu.suyu/data/suyu/nand/user/save/0000000000000000",
            &["suyu"],
        ),
        (
            "Torzu",
            "~/.local/share/torzu/nand/user/save/0000000000000000",
            &["torzu"],
        ),
    ];

    let mut seen_canonical = HashSet::new();
    let mut out = Vec::new();
    for (name, raw_dir, procs) in candidates {
        let expanded = expand_tilde(raw_dir);
        if !expanded.is_dir() {
            continue;
        }
        let canon = fs::canonicalize(&expanded).unwrap_or(expanded);
        if !seen_canonical.insert(canon) {
            continue;
        }
        out.push(SwitchEmulatorPresetDto {
            name: (*name).to_string(),
            root_dir: (*raw_dir).to_string(),
            process_names: procs.iter().map(|s| (*s).to_string()).collect(),
            exists: true,
        });
    }
    out
}

pub fn is_rclone_remote_configured(remote_name: &str) -> bool {
    let Ok(clean_name) = validate_remote_name(remote_name) else {
        return false;
    };
    let Some(rclone) = find_host_binary("rclone") else {
        return false;
    };
    let mut cmd = std::process::Command::new(rclone);
    cmd.args(["listremotes"])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    let Ok(output) = cmd.output() else {
        return false;
    };
    if !output.status.success() {
        return false;
    }
    let expected = format!("{clean_name}:");
    String::from_utf8_lossy(&output.stdout)
        .lines()
        .any(|line| line.trim() == expected)
}

pub fn read_rclone_remote_url(remote_name: &str) -> Option<String> {
    let clean_name = validate_remote_name(remote_name).ok()?;
    let rclone = find_host_binary("rclone")?;
    let mut cmd = std::process::Command::new(rclone);
    cmd.args(["config", "show", &clean_name])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    let output = cmd.output().ok()?;
    if !output.status.success() {
        return None;
    }
    for line in String::from_utf8_lossy(&output.stdout).lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("url") {
            let rest = rest.trim_start();
            if let Some(val) = rest.strip_prefix('=') {
                let cleaned = redact_secrets(val.trim());
                if !cleaned.is_empty() {
                    return Some(cleaned);
                }
            }
        }
    }
    None
}

pub fn provision_rclone_jksv_remote(
    remote_name: &str,
    webdav_base_url: &str,
    username: &str,
    password: &str,
) -> AppResult<()> {
    let name = validate_remote_name(remote_name)?;
    let base = validate_no_control(webdav_base_url, "URL WebDAV")?.trim_end_matches('/').to_string();
    if !(base.starts_with("https://") || base.starts_with("http://")) {
        return Err(DomainError::Validation(
            "URL WebDAV deve começar com http:// ou https://.".to_string(),
        ));
    }
    let user = validate_no_control(username, "Usuário WebDAV")?;
    if user.is_empty() {
        return Err(DomainError::Validation(
            "Usuário WebDAV ausente no perfil salvo.".to_string(),
        ));
    }
    if password.is_empty() {
        return Err(DomainError::Validation(
            "Senha WebDAV ausente no cofre do sistema. Reconecte o WebDAV em Outras integrações."
                .to_string(),
        ));
    }
    if password.chars().any(char::is_control) {
        return Err(DomainError::Validation(
            "Senha WebDAV contém caracteres de controle inválidos.".to_string(),
        ));
    }
    let Some(rclone) = find_host_binary("rclone") else {
        return Err(DomainError::Validation(
            "Comando 'rclone' não encontrado no sistema. Instale o rclone para sincronizar com /jksv/."
                .to_string(),
        ));
    };

    let jksv_url = format!("{base}/jksv/");
    let mut cmd = std::process::Command::new(rclone);
    cmd.args([
        "config",
        "create",
        &name,
        "webdav",
        &format!("url={jksv_url}"),
        "vendor=other",
        &format!("user={user}"),
        &format!("pass={password}"),
    ])
    .stdin(Stdio::null())
    .stdout(Stdio::null())
    .stderr(Stdio::piped());
    sanitize_std_command(&mut cmd);

    let output = cmd
        .output()
        .map_err(|err| DomainError::Unexpected(format!("Falha ao executar rclone: {err}")))?;
    if !output.status.success() {
        let raw_err = String::from_utf8_lossy(&output.stderr);
        let scrubbed = redact_secrets(&raw_err.replace(password, "[REDACTED]"));
        return Err(DomainError::Unexpected(format!(
            "Falha ao criar remote rclone '{name}:': {}",
            scrubbed.trim()
        )));
    }
    Ok(())
}

fn default_switch_sync_object() -> Map<String, Value> {
    let mut obj = Map::new();
    obj.insert("remote".into(), json!(format!("{DEFAULT_SWITCH_REMOTE}:")));
    obj.insert(
        "state_dir".into(),
        json!("~/.local/state/memcard/switch-sync"),
    );
    obj.insert("pc_prefix".into(), json!("PC - "));
    obj.insert("pc_zip_mode".into(), json!("fixed"));
    obj.insert("cleanup_old_pc_zips".into(), json!(true));
    obj.insert("jksv_profile".into(), json!(""));
    obj.insert("game_profiles".into(), json!({}));
    obj.insert("auto_discover_recomps".into(), json!(true));
    obj.insert("auto_scan_mounted_drives".into(), json!(true));
    obj.insert(
        "recomp_scan_roots".into(),
        json!(["~/.local/share", "~/.config", "~/Games", "~/.var/app"]),
    );
    obj.insert("recomp_exclude_dirs".into(), json!([]));
    obj.insert("initial_conflict_policy".into(), json!("newest"));
    obj.insert("remote_config_sync".into(), json!(false));
    obj.insert("auto_wrap_desktop".into(), json!(true));
    obj.insert("wrap_emulators".into(), json!(false));
    obj.insert("notify_on_sync".into(), json!(true));
    obj.insert("auto_update".into(), json!(true));
    obj.insert("save_debounce_seconds".into(), json!(3));
    obj.insert("emulator_save_roots".into(), json!([]));
    obj.insert("games".into(), json!([]));
    obj
}

pub fn read_switch_remote_name(config_path: &Path) -> String {
    if let Ok(meta) = fs::metadata(config_path) {
        if meta.is_file() && meta.len() <= MAX_CONFIG_BYTES {
            if let Ok(raw) = fs::read_to_string(config_path) {
                if let Ok(Value::Object(obj)) = serde_json::from_str::<Value>(&raw) {
                    if let Some(rem) = obj.get("remote").and_then(Value::as_str) {
                        let clean = rem.trim().trim_end_matches(':');
                        if !clean.is_empty() && validate_remote_name(clean).is_ok() {
                            return clean.to_string();
                        }
                    }
                }
            }
        }
    }
    DEFAULT_SWITCH_REMOTE.to_string()
}

pub fn write_switch_sync_config(
    config_path: &Path,
    input: &SwitchAgentConfigInputDto,
) -> AppResult<()> {
    let policy = input.initial_conflict_policy.trim().to_ascii_lowercase();
    let effective_policy = if policy.is_empty() {
        "newest".to_string()
    } else if VALID_CONFLICT_POLICIES.contains(&policy.as_str()) {
        policy
    } else {
        return Err(DomainError::Validation(
            "Política inicial de conflito inválida (use newest, switch, pc ou ask).".to_string(),
        ));
    };

    let jksv_profile = validate_no_control(&input.jksv_profile, "Perfil JKSV")?;

    let mut emu_values = Vec::with_capacity(input.emulator_save_roots.len());
    for (idx, item) in input.emulator_save_roots.iter().enumerate() {
        let name = validate_no_control(&item.name, &format!("Nome do emulador #{}", idx + 1))?;
        let root_dir = validate_no_control(&item.root_dir, &format!("Pasta do emulador #{}", idx + 1))?;
        if name.is_empty() || root_dir.is_empty() {
            return Err(DomainError::Validation(format!(
                "Emulador #{} precisa de nome e pasta raiz.",
                idx + 1
            )));
        }
        let mut procs = Vec::new();
        for p in &item.process_names {
            let clean = validate_no_control(p, "Processo do emulador")?;
            if !clean.is_empty() {
                procs.push(Value::String(clean));
            }
        }
        emu_values.push(json!({
            "name": name,
            "root_dir": root_dir,
            "process_names": procs,
            "create_missing": item.create_missing,
            "enabled": item.enabled,
        }));
    }

    let mut game_values = Vec::with_capacity(input.games.len());
    for (idx, g) in input.games.iter().enumerate() {
        let name = validate_no_control(&g.name, &format!("Nome do jogo #{}", idx + 1))?;
        let jksv_folder = validate_jksv_folder(&g.jksv_folder)?;
        let local_dir = validate_no_control(&g.local_dir, &format!("Pasta local do jogo #{}", idx + 1))?;
        let g_profile = validate_no_control(&g.jksv_profile, &format!("Perfil do jogo #{}", idx + 1))?;
        if name.is_empty() || local_dir.is_empty() {
            return Err(DomainError::Validation(format!(
                "Jogo manual #{} precisa de nome, pasta JKSV e pasta local.",
                idx + 1
            )));
        }
        let mut obj = Map::new();
        obj.insert("name".into(), Value::String(name));
        obj.insert("jksv_folder".into(), Value::String(jksv_folder));
        obj.insert("local_dir".into(), Value::String(local_dir));
        if !g_profile.is_empty() {
            obj.insert("jksv_profile".into(), Value::String(g_profile));
        }
        game_values.push(Value::Object(obj));
    }

    let mut base = default_switch_sync_object();
    if let Ok(meta) = fs::metadata(config_path) {
        if meta.is_file() && meta.len() <= MAX_CONFIG_BYTES {
            if let Ok(raw) = fs::read_to_string(config_path) {
                if let Ok(Value::Object(existing)) = serde_json::from_str::<Value>(&raw) {
                    for (k, v) in existing {
                        base.insert(k, v);
                    }
                }
            }
        }
    }

    base.insert("jksv_profile".into(), Value::String(jksv_profile));
    base.insert(
        "auto_discover_recomps".into(),
        Value::Bool(input.auto_discover_recomps),
    );
    base.insert("wrap_emulators".into(), Value::Bool(input.wrap_emulators));
    base.insert(
        "initial_conflict_policy".into(),
        Value::String(effective_policy),
    );
    base.insert("emulator_save_roots".into(), Value::Array(emu_values));
    base.insert("games".into(), Value::Array(game_values));
    base.insert("remote_config_sync".into(), Value::Bool(false));

    let serialized = serde_json::to_string_pretty(&Value::Object(base))
        .map_err(|err| DomainError::Unexpected(format!("Falha ao serializar switch-sync.json: {err}")))?;
    atomic_write_bytes(config_path, format!("{serialized}\n").as_bytes(), false)?;
    Ok(())
}

fn is_switch_tid(name: &str) -> bool {
    name.len() == 16 && name.chars().all(|c| c.is_ascii_hexdigit())
}

fn find_emulator_dir_for_tid(root_dir: &Path, title_id: &str, create_missing: bool) -> Option<PathBuf> {
    if !root_dir.is_dir() {
        return None;
    }
    let tid_upper = title_id.to_ascii_uppercase();
    let entries = fs::read_dir(root_dir).ok()?;
    let mut children: Vec<PathBuf> = entries.flatten().map(|e| e.path()).collect();
    children.sort();

    for child in &children {
        if child.is_dir()
            && child
                .file_name()
                .and_then(|s| s.to_str())
                .map(|s| s.eq_ignore_ascii_case(&tid_upper))
                .unwrap_or(false)
        {
            return Some(child.clone());
        }
    }

    let mut profile_dirs = Vec::new();
    for child in &children {
        if !child.is_dir() {
            continue;
        }
        let Some(cname) = child.file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        if cname.starts_with('.') {
            continue;
        }
        if !is_switch_tid(cname) {
            profile_dirs.push(child.clone());
        }
        if let Ok(sub_entries) = fs::read_dir(child) {
            let mut subs: Vec<PathBuf> = sub_entries.flatten().map(|e| e.path()).collect();
            subs.sort();
            for sub in subs {
                if sub.is_dir()
                    && sub
                        .file_name()
                        .and_then(|s| s.to_str())
                        .map(|s| s.eq_ignore_ascii_case(&tid_upper))
                        .unwrap_or(false)
                {
                    return Some(sub);
                }
            }
        }
    }

    if create_missing {
        let base = profile_dirs.first().map(PathBuf::as_path).unwrap_or(root_dir);
        return Some(base.join(&tid_upper));
    }
    None
}

fn read_json_object_bounded(path: &Path, max_bytes: u64) -> Option<Map<String, Value>> {
    let meta = fs::metadata(path).ok()?;
    if !meta.is_file() || meta.len() > max_bytes {
        return None;
    }
    let raw = fs::read_to_string(path).ok()?;
    match serde_json::from_str::<Value>(&raw).ok()? {
        Value::Object(map) => Some(map),
        _ => None,
    }
}

pub fn inspect_switch_agent_with_resources(
    config_path: &Path,
    state_dir: &Path,
    binary_path: &Path,
    resource_dir: Option<&Path>,
) -> SwitchAgentStatusDto {
    let user_installed = is_executable(binary_path);
    let python3_available = find_host_python3().is_some();
    let rclone_available = find_host_binary("rclone").is_some();
    let bundled_script = find_bundled_switch_agent_script(resource_dir);
    let bundled_version = find_bundled_switch_agent_script(resource_dir)
        .and_then(|p| read_script_agent_version(&p))
        .or_else(|| read_bundled_agent_version_for(resource_dir, "switch"));
    let installed_version = if user_installed {
        read_script_agent_version(binary_path)
    } else {
        None
    };
    let agent_version = installed_version.clone().or_else(|| bundled_version.clone());
    let needs_install_or_update = bundled_script.is_some()
        && (!user_installed
            || match (bundled_version.as_deref(), installed_version.as_deref()) {
                (Some(b), Some(i)) => b != i,
                _ => false,
            });
    let systemd_available = is_systemd_user_available();
    let watch_service_active = is_switch_watch_service_active();
    let detected_emulators = detect_linux_switch_emulators();

    let (installed, source, resolved_binary) = if user_installed {
        (
            true,
            "installed".to_string(),
            Some(binary_path.to_string_lossy().into_owned()),
        )
    } else if let Some(script) = bundled_script {
        (
            python3_available,
            "bundled".to_string(),
            Some(script.to_string_lossy().into_owned()),
        )
    } else {
        (false, "missing".to_string(), None)
    };

    let config_exists = config_path.is_file();
    let config_obj = if config_exists {
        read_json_object_bounded(config_path, MAX_CONFIG_BYTES)
    } else {
        None
    };
    let state_obj = read_json_object_bounded(&state_dir.join("state.json"), MAX_STATE_BYTES);

    let remote_name = config_obj
        .as_ref()
        .and_then(|o| o.get("remote"))
        .and_then(Value::as_str)
        .map(|s| s.trim().trim_end_matches(':'))
        .filter(|s| !s.is_empty())
        .unwrap_or(DEFAULT_SWITCH_REMOTE)
        .to_string();

    let rclone_remote_configured = rclone_available && is_rclone_remote_configured(&remote_name);
    let rclone_remote_url = if rclone_remote_configured {
        read_rclone_remote_url(&remote_name)
    } else {
        None
    };

    let jksv_profile = config_obj
        .as_ref()
        .and_then(|o| o.get("jksv_profile"))
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();

    let auto_discover_recomps = config_obj
        .as_ref()
        .and_then(|o| o.get("auto_discover_recomps"))
        .and_then(Value::as_bool)
        .unwrap_or(false);

    let wrap_emulators = config_obj
        .as_ref()
        .and_then(|o| o.get("wrap_emulators"))
        .and_then(Value::as_bool)
        .unwrap_or(false);

    let initial_conflict_policy = config_obj
        .as_ref()
        .and_then(|o| o.get("initial_conflict_policy"))
        .and_then(Value::as_str)
        .filter(|s| VALID_CONFLICT_POLICIES.contains(&s.trim().to_ascii_lowercase().as_str()))
        .unwrap_or("newest")
        .trim()
        .to_ascii_lowercase();

    let game_profiles: Map<String, Value> = config_obj
        .as_ref()
        .and_then(|o| o.get("game_profiles"))
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();

    let mut emulator_save_roots = Vec::new();
    if let Some(arr) = config_obj
        .as_ref()
        .and_then(|o| o.get("emulator_save_roots"))
        .and_then(Value::as_array)
    {
        for item in arr {
            let Some(obj) = item.as_object() else {
                continue;
            };
            let name = obj
                .get("name")
                .and_then(Value::as_str)
                .unwrap_or("Emulador")
                .trim()
                .to_string();
            let root_dir = obj
                .get("root_dir")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_string();
            if root_dir.is_empty() {
                continue;
            }
            let process_names = obj
                .get("process_names")
                .and_then(Value::as_array)
                .map(|a| {
                    a.iter()
                        .filter_map(Value::as_str)
                        .map(|s| s.trim().to_string())
                        .filter(|s| !s.is_empty())
                        .collect()
                })
                .unwrap_or_default();
            let create_missing = obj
                .get("create_missing")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let enabled = obj.get("enabled").and_then(Value::as_bool).unwrap_or(true);
            let exists = expand_tilde(&root_dir).is_dir();
            emulator_save_roots.push(SwitchEmulatorRootDto {
                name,
                root_dir,
                process_names,
                create_missing,
                enabled,
                exists,
            });
        }
    }

    let games_state = state_obj
        .as_ref()
        .and_then(|o| o.get("games"))
        .and_then(Value::as_object);

    let profile_for_folder = |folder: &str, explicit: &str| -> String {
        if !explicit.trim().is_empty() {
            return explicit.trim().to_string();
        }
        for (k, v) in &game_profiles {
            if k.trim().eq_ignore_ascii_case(folder.trim()) {
                if let Some(p) = v.as_str().map(str::trim).filter(|s| !s.is_empty()) {
                    return p.to_string();
                }
            }
        }
        jksv_profile.clone()
    };

    let lookup_game_state = |folder_or_name: &str| -> (Option<String>, Option<String>) {
        let slug = slugify_name(folder_or_name);
        let Some(gs) = games_state.and_then(|m| m.get(&slug)).and_then(Value::as_object) else {
            return (None, None);
        };
        let last_sync_at = gs
            .get("last_sync_at")
            .and_then(Value::as_str)
            .filter(|s| !s.trim().is_empty())
            .map(str::to_string);
        let last_remote_zip = gs
            .get("last_remote_zip")
            .and_then(Value::as_str)
            .filter(|s| !s.trim().is_empty())
            .map(str::to_string);
        (last_sync_at, last_remote_zip)
    };

    let mut games = Vec::new();
    let mut known_folders = HashSet::new();

    if let Some(arr) = config_obj
        .as_ref()
        .and_then(|o| o.get("games"))
        .and_then(Value::as_array)
    {
        for item in arr {
            let Some(obj) = item.as_object() else {
                continue;
            };
            let name = obj
                .get("name")
                .or_else(|| obj.get("jksv_folder"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_string();
            let jksv_folder = obj
                .get("jksv_folder")
                .or_else(|| obj.get("name"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .trim_matches('/')
                .to_string();
            let local_dir = obj
                .get("local_dir")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_string();
            if name.is_empty() || jksv_folder.is_empty() || local_dir.is_empty() {
                continue;
            }
            let explicit_profile = obj
                .get("jksv_profile")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_string();
            let eff_profile = profile_for_folder(&jksv_folder, &explicit_profile);
            let exists = expand_tilde(&local_dir).exists();
            let (last_sync_at, last_remote_zip) = lookup_game_state(&name);
            known_folders.insert(jksv_folder.to_ascii_lowercase());
            games.push(SwitchGameDto {
                name,
                jksv_folder,
                source: "manual".to_string(),
                profile: eff_profile,
                local_dir,
                exists,
                wrapped: false,
                last_sync_at,
                last_remote_zip,
            });
        }
    }

    if let Some(tid_map) = state_obj
        .as_ref()
        .and_then(|o| o.get("title_ids"))
        .and_then(Value::as_object)
    {
        let mut sorted_tids: Vec<(&String, &Value)> = tid_map.iter().collect();
        sorted_tids.sort_by_key(|(k, _)| *k);
        for (folder, val) in sorted_tids {
            if known_folders.contains(&folder.to_ascii_lowercase()) {
                continue;
            }
            let Some(tid) = val.as_str().map(str::trim).filter(|s| !s.is_empty()) else {
                continue;
            };
            for emu in emulator_save_roots.iter().filter(|e| e.enabled) {
                let root_path = expand_tilde(&emu.root_dir);
                if let Some(matched) = find_emulator_dir_for_tid(&root_path, tid, emu.create_missing)
                {
                    let eff_profile = profile_for_folder(folder, "");
                    let (last_sync_at, last_remote_zip) = lookup_game_state(folder);
                    let exists = matched.exists();
                    known_folders.insert(folder.to_ascii_lowercase());
                    games.push(SwitchGameDto {
                        name: folder.clone(),
                        jksv_folder: folder.clone(),
                        source: format!("emulador:{}", emu.name),
                        profile: eff_profile,
                        local_dir: matched.to_string_lossy().into_owned(),
                        exists,
                        wrapped: false,
                        last_sync_at,
                        last_remote_zip,
                    });
                    break;
                }
            }
        }
    }

    if let Some(recomp_map) = state_obj
        .as_ref()
        .and_then(|o| o.get("discovered_recomps"))
        .and_then(Value::as_object)
    {
        let mut sorted_recomps: Vec<(&String, &Value)> = recomp_map.iter().collect();
        sorted_recomps.sort_by_key(|(k, _)| *k);
        for (folder, val) in sorted_recomps {
            if known_folders.contains(&folder.to_ascii_lowercase()) {
                continue;
            }
            let Some(info) = val.as_object() else {
                continue;
            };
            let local_dir = info
                .get("local_dir")
                .and_then(Value::as_str)
                .unwrap_or("")
                .trim()
                .to_string();
            if local_dir.is_empty() {
                continue;
            }
            let expanded = expand_tilde(&local_dir);
            if !expanded.is_dir() {
                continue;
            }
            let eff_profile = profile_for_folder(folder, "");
            let (last_sync_at, last_remote_zip) = lookup_game_state(folder);
            known_folders.insert(folder.to_ascii_lowercase());
            games.push(SwitchGameDto {
                name: folder.clone(),
                jksv_folder: folder.clone(),
                source: "recomp".to_string(),
                profile: eff_profile,
                local_dir,
                exists: true,
                wrapped: false,
                last_sync_at,
                last_remote_zip,
            });
        }
    }

    let wrapped_count = games.iter().filter(|g| g.wrapped).count();

    let mut game_profiles_dto: BTreeMap<String, String> = BTreeMap::new();
    for (k, v) in &game_profiles {
        let key = k.trim();
        if let Some(val) = v.as_str().map(str::trim).filter(|s| !s.is_empty()) {
            if !key.is_empty() {
                game_profiles_dto.insert(key.to_string(), val.to_string());
            }
        }
    }
    for g in &games {
        if g.source == "manual" && !g.profile.trim().is_empty() && g.profile.trim() != jksv_profile {
            game_profiles_dto
                .entry(g.jksv_folder.clone())
                .or_insert_with(|| g.profile.trim().to_string());
        }
    }

    let message = if !installed {
        if source == "bundled" && !python3_available {
            "A sincronização do Nintendo Switch precisa do Python 3 instalado neste PC."
                .to_string()
        } else {
            "Sincronização do Nintendo Switch indisponível neste pacote.".to_string()
        }
    } else if !rclone_available {
        "Para sincronizar com o servidor de arquivos, instale o programa rclone neste PC."
            .to_string()
    } else if !rclone_remote_configured {
        "Conexão de arquivos pendente. Conecte o servidor de arquivos em 'Conectar' para começar."
            .to_string()
    } else if !config_exists {
        "Conexão pronta! Adicione seu emulador ou jogo abaixo e clique em 'Salvar'.".to_string()
    } else if games.is_empty() {
        "Tudo conectado. Adicione seu emulador e clique em 'Procurar jogos'.".to_string()
    } else {
        let accessible = games.iter().filter(|g| g.exists).count();
        format!(
            "Pronto para sincronizar ({accessible} de {} jogo(s) encontrados neste PC).",
            games.len()
        )
    };

    SwitchAgentStatusDto {
        installed,
        source,
        agent_version,
        installed_version,
        persistent_installed: user_installed,
        needs_install_or_update,
        binary_path: resolved_binary,
        config_path: config_path.to_string_lossy().into_owned(),
        config_exists,
        state_dir: state_dir.to_string_lossy().into_owned(),
        remote_name,
        rclone_remote_configured,
        rclone_remote_url,
        jksv_profile,
        game_profiles: game_profiles_dto,
        auto_discover_recomps,
        wrap_emulators,
        initial_conflict_policy,
        emulator_save_roots,
        detected_emulators,
        games,
        wrapped_count,
        python3_available,
        rclone_available,
        systemd_available,
        watch_service_active,
        message,
    }
}

pub fn extract_jksv_profile_from_entry(entry_name: &str) -> Option<String> {
    let trimmed = entry_name.trim();
    if trimmed.is_empty() || trimmed.starts_with('.') {
        return None;
    }
    if let Some(dir_name) = trimmed.strip_suffix('/') {
        let clean = dir_name.trim();
        if clean.is_empty()
            || clean.eq_ignore_ascii_case("deleted")
            || clean.eq_ignore_ascii_case("pc")
        {
            return None;
        }
        return Some(clean.to_string());
    }
    let low = trimmed.to_ascii_lowercase();
    if !low.ends_with(".zip") {
        return None;
    }
    let mut stem = trimmed[..trimmed.len() - 4].trim();
    if stem.len() >= 7 && stem[..7].eq_ignore_ascii_case("auto - ") {
        return None;
    }
    let mut had_device_prefix = false;
    for prefix in ["PC - ", "Android - "] {
        if stem.len() >= prefix.len() && stem[..prefix.len()].eq_ignore_ascii_case(prefix) {
            stem = stem[prefix.len()..].trim();
            had_device_prefix = true;
            break;
        }
    }
    if stem.is_empty() {
        return None;
    }
    if let Some((first, _)) = stem.split_once(" - ") {
        let prof = first.trim();
        return if prof.is_empty() {
            None
        } else {
            Some(prof.to_string())
        };
    }
    if had_device_prefix {
        return Some(stem.to_string());
    }
    None
}

pub fn list_switch_game_profiles(config_path: &Path, jksv_folder: &str) -> AppResult<Vec<String>> {
    let folder = validate_jksv_folder(jksv_folder)?;
    let remote_name = read_switch_remote_name(config_path);
    let Some(rclone) = find_host_binary("rclone") else {
        return Err(DomainError::Validation(
            "Comando 'rclone' não encontrado no sistema.".to_string(),
        ));
    };

    let target = format!("{remote_name}:{folder}");
    let mut cmd = std::process::Command::new(rclone);
    cmd.args(["lsf", &target])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    sanitize_std_command(&mut cmd);

    let output = cmd
        .output()
        .map_err(|err| DomainError::Unexpected(format!("Falha ao executar rclone: {err}")))?;
    if !output.status.success() {
        if output.status.code() == Some(3) {
            return Ok(Vec::new());
        }
        let scrubbed = redact_secrets(&String::from_utf8_lossy(&output.stderr));
        return Err(DomainError::Unexpected(format!(
            "Falha ao listar perfis de '{folder}': {}",
            scrubbed.trim()
        )));
    }

    let mut found: BTreeMap<String, String> = BTreeMap::new();
    for line in String::from_utf8_lossy(&output.stdout).lines() {
        if let Some(prof) = extract_jksv_profile_from_entry(line) {
            found.entry(prof.to_ascii_lowercase()).or_insert(prof);
        }
    }
    let mut profiles: Vec<String> = found.into_values().collect();
    profiles.sort_by_key(|a| a.to_ascii_lowercase());
    Ok(profiles)
}

pub fn set_switch_game_profile(
    config_path: &Path,
    jksv_folder: &str,
    profile: &str,
) -> AppResult<String> {
    let (eff, _) = set_switch_game_profile_with_auto_emulators(config_path, jksv_folder, profile, &[])?;
    Ok(eff)
}

pub fn set_switch_game_profile_with_auto_emulators(
    config_path: &Path,
    jksv_folder: &str,
    profile: &str,
    auto_emulators: &[SwitchEmulatorPresetDto],
) -> AppResult<(String, bool)> {
    let folder = validate_jksv_folder(jksv_folder)?;
    let clean_profile = validate_no_control(profile, "Perfil JKSV")?;
    if clean_profile.len() > 80 {
        return Err(DomainError::Validation(
            "Nome do perfil excede 80 caracteres.".to_string(),
        ));
    }

    let mut base = default_switch_sync_object();
    if let Some(existing) = read_json_object_bounded(config_path, MAX_CONFIG_BYTES) {
        for (k, v) in existing {
            base.insert(k, v);
        }
    }

    let mut game_profiles = base
        .get("game_profiles")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    game_profiles.retain(|k, _| !k.trim().eq_ignore_ascii_case(&folder));
    if !clean_profile.is_empty() {
        game_profiles.insert(folder.clone(), Value::String(clean_profile.clone()));
    }
    base.insert("game_profiles".into(), Value::Object(game_profiles));

    let emu_empty = base
        .get("emulator_save_roots")
        .and_then(Value::as_array)
        .map(|a| a.is_empty())
        .unwrap_or(true);
    let games_empty = base
        .get("games")
        .and_then(Value::as_array)
        .map(|a| a.is_empty())
        .unwrap_or(true);
    if emu_empty && games_empty && !auto_emulators.is_empty() {
        let roots: Vec<Value> = auto_emulators
            .iter()
            .map(|emu| {
                json!({
                    "name": emu.name,
                    "root_dir": emu.root_dir,
                    "process_names": emu.process_names,
                    "create_missing": true,
                    "enabled": true,
                })
            })
            .collect();
        base.insert("emulator_save_roots".into(), Value::Array(roots));
    }

    let mut has_matching_manual_game = false;
    if let Some(games_arr) = base.get_mut("games").and_then(Value::as_array_mut) {
        for item in games_arr {
            if let Some(obj) = item.as_object_mut() {
                let matches = obj
                    .get("jksv_folder")
                    .or_else(|| obj.get("name"))
                    .and_then(Value::as_str)
                    .map(|s| s.trim().trim_matches('/').eq_ignore_ascii_case(&folder))
                    .unwrap_or(false);
                if matches {
                    has_matching_manual_game = true;
                    obj.insert("jksv_profile".into(), Value::String(clean_profile.clone()));
                }
            }
        }
    }

    let has_enabled_emu_root = base
        .get("emulator_save_roots")
        .and_then(Value::as_array)
        .map(|arr| {
            arr.iter().any(|item| {
                let Some(obj) = item.as_object() else {
                    return false;
                };
                if !obj.get("enabled").and_then(Value::as_bool).unwrap_or(true) {
                    return false;
                }
                obj.get("root_dir")
                    .and_then(Value::as_str)
                    .map(|raw| expand_tilde(raw.trim()).is_dir())
                    .unwrap_or(false)
            })
        })
        .unwrap_or(false);
    let has_recomp_discovery = base
        .get("auto_discover_recomps")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let has_local_mapping_sources =
        has_enabled_emu_root || has_matching_manual_game || has_recomp_discovery;

    base.insert("remote_config_sync".into(), Value::Bool(false));

    let serialized = serde_json::to_string_pretty(&Value::Object(base)).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao serializar switch-sync.json: {err}"))
    })?;
    atomic_write_bytes(config_path, format!("{serialized}\n").as_bytes(), false)?;

    let global_profile = config_obj_str(&Value::String(
        base_str_field(&serialized, "jksv_profile"),
    ));
    let effective = if !clean_profile.is_empty() {
        clean_profile
    } else {
        global_profile
    };
    Ok((effective, has_local_mapping_sources))
}

pub fn is_switch_missing_local_mapping_error(err: &DomainError) -> bool {
    let text = err.to_string().to_lowercase();
    if text.contains("connection refused")
        || text.contains("propfind")
        || text.contains("unauthenticated")
        || text.contains("não foi possível acessar /jksv/")
    {
        return false;
    }
    text.contains("no_local_mapping:") || text.contains("não encontrado em ")
}

/// Extrai apenas os resultados relevantes da saída do `switch-pc-sync.py`,
/// ocultando dezenas de linhas `[INFO] [auto:Eden] ...` da descoberta interna.
pub fn summarize_switch_profile_output(
    raw_output: &str,
    folder: &str,
    profile_label: &str,
) -> String {
    let home = home_dir().to_string_lossy().into_owned();
    let mut results: Vec<String> = Vec::new();
    let normalized = raw_output.replace(" [INFO] ", "\n[INFO] ").replace(" [WARNING] ", "\n[WARNING] ").replace(" [ERROR] ", "\n[ERROR] ");

    for raw_line in normalized.lines() {
        let mut line = raw_line.trim();
        if line.is_empty() {
            continue;
        }
        for prefix in ["[INFO]", "[WARNING]", "[ERROR]"] {
            if let Some(rest) = line.strip_prefix(prefix) {
                line = rest.trim();
                break;
            }
        }
        let low = line.to_ascii_lowercase();
        let is_result = low.contains("] pulled:")
            || low.contains("] pushed:")
            || low.contains("] up_to_date:")
            || low.contains("] skipped_running:")
            || low.contains("] conflict:")
            || low.contains("] error:");
        if !is_result {
            continue;
        }
        let mut clean = line.to_string();
        if let Some(idx) = clean.find(" (backup local em ") {
            clean.truncate(idx);
            clean.push('.');
        }
        if !home.is_empty() && home != "/" {
            clean = clean.replace(&home, "~");
        }
        if !results.contains(&clean) {
            results.push(clean);
        }
    }

    if results.is_empty() {
        format!("Perfil '{profile_label}' aplicado em '{folder}'.")
    } else if results.len() == 1 {
        format!("Perfil '{profile_label}' aplicado em '{folder}':\n{}", results[0])
    } else {
        let bullets = results
            .iter()
            .map(|r| format!("• {r}"))
            .collect::<Vec<_>>()
            .join("\n");
        format!("Perfil '{profile_label}' aplicado em '{folder}':\n{bullets}")
    }
}

fn config_obj_str(v: &Value) -> String {
    v.as_str().unwrap_or("").trim().to_string()
}

fn base_str_field(serialized: &str, key: &str) -> String {
    serde_json::from_str::<Value>(serialized)
        .ok()
        .and_then(|v| v.get(key).and_then(Value::as_str).map(str::to_string))
        .unwrap_or_default()
}

pub fn validate_switch_agent_args(args: &[&str]) -> AppResult<()> {
    match args {
        ["--scan", "--no-auto-update"]
        | ["--no-auto-update"]
        | ["--pull", "--no-auto-update"]
        | ["--push", "--no-auto-update"]
        | ["--install-wrappers", "--no-auto-update"]
        | ["--install-wrappers", "--wrap-emulators", "--no-auto-update"]
        | ["--unwrap"] => Ok(()),
        ["--game", name, "--no-auto-update"]
        | ["--game", name, "--pull", "--no-auto-update"]
        | ["--game", name, "--push", "--no-auto-update"]
        | ["--game", name, "--force-pull", "--no-auto-update"]
        | ["--game", name, "--force-push", "--no-auto-update"]
        | ["--game", name, "--no-remote-config", "--no-auto-update"]
        | ["--game", name, "--force-pull", "--no-remote-config", "--no-auto-update"] => {
            validate_game_name_arg(name)
        }
        _ => Err(DomainError::Validation(
            "Argumentos não permitidos para o agente Switch/JKSV.".to_string(),
        )),
    }
}

pub async fn run_switch_agent_command(
    binary_path: &Path,
    args: &[&str],
    timeout: Duration,
    cancel: CancellationToken,
) -> AppResult<String> {
    validate_switch_agent_args(args)?;

    let meta = tokio::fs::symlink_metadata(binary_path)
        .await
        .map_err(|_| {
            DomainError::AgentNotInstalled(format!(
                "Agente Switch/JKSV não instalado em: {}",
                binary_path.display()
            ))
        })?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(DomainError::AgentNotInstalled(format!(
            "Binário do agente Switch/JKSV inválido ou é link simbólico: {}",
            binary_path.display()
        )));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = meta.permissions().mode();
        if mode & 0o111 == 0 {
            return Err(DomainError::AgentNotInstalled(format!(
                "Agente Switch/JKSV sem permissão de execução: {}",
                binary_path.display()
            )));
        }
        if mode & 0o022 != 0 {
            return Err(DomainError::PermissionDenied(
                "Binário do agente Switch/JKSV gravável por grupo/outros; execução bloqueada."
                    .to_string(),
            ));
        }
    }

    let os_args: Vec<std::ffi::OsString> = args.iter().map(|a| (*a).into()).collect();
    spawn_and_capture(
        binary_path,
        &os_args,
        timeout,
        cancel,
        "Sincronização do Nintendo Switch",
    )
    .await
}

pub async fn run_switch_agent_resolved(
    binary_path: &Path,
    resource_dir: Option<&Path>,
    args: &[&str],
    timeout: Duration,
    cancel: CancellationToken,
) -> AppResult<String> {
    validate_switch_agent_args(args)?;
    if is_executable(binary_path) {
        let bundled_version = find_bundled_switch_agent_script(resource_dir)
            .and_then(|p| read_script_agent_version(&p))
            .or_else(|| read_bundled_agent_version_for(resource_dir, "switch"));
        let installed_version = read_script_agent_version(binary_path);
        let should_upgrade = matches!(
            (bundled_version.as_deref(), installed_version.as_deref()),
            (Some(bundled), Some(installed)) if is_version_newer(bundled, installed)
        );
        if should_upgrade {
            if install_persistent_switch_agent(binary_path, resource_dir).is_ok() {
                return run_switch_agent_command(binary_path, args, timeout, cancel).await;
            }
        } else {
            return run_switch_agent_command(binary_path, args, timeout, cancel).await;
        }
    }
    let Some(script) = find_bundled_switch_agent_script(resource_dir) else {
        return Err(DomainError::AgentNotInstalled(format!(
            "Agente Switch/JKSV não instalado em {} nem encontrado nos recursos embutidos.",
            binary_path.display()
        )));
    };
    let Some(python3) = find_host_python3() else {
        return Err(DomainError::AgentNotInstalled(
            "python3 não encontrado no PATH; instale Python 3 para executar o agente Switch/JKSV."
                .to_string(),
        ));
    };
    let meta = tokio::fs::symlink_metadata(&script).await.map_err(|_| {
        DomainError::AgentNotInstalled(format!(
            "Script embutido do agente Switch/JKSV inacessível em: {}",
            script.display()
        ))
    })?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(DomainError::AgentNotInstalled(
            "Script embutido do agente Switch/JKSV inválido ou é link simbólico.".to_string(),
        ));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o022 != 0 {
            return Err(DomainError::PermissionDenied(
                "Script embutido do agente Switch/JKSV gravável por grupo/outros; execução bloqueada."
                    .to_string(),
            ));
        }
    }

    let mut full_args: Vec<std::ffi::OsString> = Vec::with_capacity(args.len() + 1);
    full_args.push(script.into_os_string());
    for a in args {
        full_args.push((*a).into());
    }
    spawn_and_capture(
        &python3,
        &full_args,
        timeout,
        cancel,
        "Sincronização do Nintendo Switch",
    )
    .await
}

pub fn is_switch_watch_service_active() -> bool {
    if !is_systemd_user_available() || !switch_watch_unit_path().is_file() {
        return false;
    }
    let Some(systemctl) = find_in_path("systemctl") else {
        return false;
    };
    let mut cmd = std::process::Command::new(systemctl);
    cmd.args(["--user", "is-active", "--quiet", SWITCH_WATCH_UNIT_NAME])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    cmd.status().map(|s| s.success()).unwrap_or(false)
}

pub fn render_switch_watch_unit(binary_path: &Path) -> String {
    let bin = binary_path.to_string_lossy().replace('"', "\\\"");
    format!(
        "[Unit]\n\
         Description=MemCard Switch/JKSV Save Sync (monitoramento opcional)\n\
         After=network-online.target\n\
         \n\
         [Service]\n\
         Type=simple\n\
         ExecStart=\"{bin}\" --watch\n\
         Restart=on-failure\n\
         RestartSec=10\n\
         \n\
         [Install]\n\
         WantedBy=default.target\n"
    )
}

pub fn set_switch_watch_service_enabled(binary_path: &Path, enabled: bool) -> AppResult<String> {
    if !is_systemd_user_available() {
        return Err(DomainError::Validation(
            "systemd --user não disponível neste sistema.".to_string(),
        ));
    }
    let unit_path = switch_watch_unit_path();
    if enabled {
        let meta = fs::symlink_metadata(binary_path).map_err(|_| {
            DomainError::AgentNotInstalled(format!(
                "Agente fixo não encontrado em {}.",
                binary_path.display()
            ))
        })?;
        if meta.file_type().is_symlink() || !meta.is_file() || !is_executable(binary_path) {
            return Err(DomainError::AgentNotInstalled(
                "Agente fixo inválido ou sem permissão de execução.".to_string(),
            ));
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if meta.permissions().mode() & 0o022 != 0 {
                return Err(DomainError::PermissionDenied(
                    "Agente fixo gravável por grupo/outros; serviço bloqueado.".to_string(),
                ));
            }
        }
        let unit = render_switch_watch_unit(binary_path);
        atomic_write_bytes(&unit_path, unit.as_bytes(), false)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&unit_path, fs::Permissions::from_mode(0o644));
        }
        run_systemctl(&["--user", "daemon-reload"])?;
        run_systemctl(&["--user", "enable", "--now", SWITCH_WATCH_UNIT_NAME])?;
        Ok("Serviço opcional switch-sync-watch.service ativado.".to_string())
    } else {
        let _ = run_systemctl(&["--user", "disable", "--now", SWITCH_WATCH_UNIT_NAME]);
        if let Ok(meta) = fs::symlink_metadata(&unit_path) {
            if !meta.file_type().is_symlink() && meta.is_file() {
                let _ = fs::remove_file(&unit_path);
            }
        }
        let _ = run_systemctl(&["--user", "daemon-reload"]);
        Ok("Serviço opcional switch-sync-watch.service parado e removido.".to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::models::{SwitchEmulatorRootInputDto, SwitchManualGameInputDto};

    #[test]
    fn write_config_preserves_advanced_keys_and_validates_inputs() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("switch-sync.json");
        fs::write(
            &cfg_path,
            serde_json::to_string(&json!({
                "remote": "custom-jksv:",
                "pc_prefix": "Deck - ",
                "agent_url": "https://example.com/agent",
                "games": []
            }))
            .unwrap(),
        )
        .unwrap();

        let bad = SwitchAgentConfigInputDto {
            jksv_profile: "".into(),
            auto_discover_recomps: false,
            wrap_emulators: false,
            initial_conflict_policy: "invalid".into(),
            emulator_save_roots: vec![],
            games: vec![],
            provision_rclone_remote: false,
        };
        assert!(write_switch_sync_config(&cfg_path, &bad).is_err());

        let bad_folder = SwitchAgentConfigInputDto {
            jksv_profile: "".into(),
            auto_discover_recomps: false,
            wrap_emulators: false,
            initial_conflict_policy: "newest".into(),
            emulator_save_roots: vec![],
            games: vec![SwitchManualGameInputDto {
                name: "Bad".into(),
                jksv_folder: "../escape".into(),
                local_dir: "/tmp/save".into(),
                jksv_profile: "".into(),
            }],
            provision_rclone_remote: false,
        };
        assert!(write_switch_sync_config(&cfg_path, &bad_folder).is_err());

        let ok_input = SwitchAgentConfigInputDto {
            jksv_profile: "Daniel".into(),
            auto_discover_recomps: true,
            wrap_emulators: true,
            initial_conflict_policy: "switch".into(),
            emulator_save_roots: vec![SwitchEmulatorRootInputDto {
                name: "Eden".into(),
                root_dir: "/tmp/eden/save".into(),
                process_names: vec!["eden".into()],
                create_missing: true,
                enabled: true,
            }],
            games: vec![SwitchManualGameInputDto {
                name: "Odyssey".into(),
                jksv_folder: "Super Mario Odyssey".into(),
                local_dir: "/tmp/odyssey".into(),
                jksv_profile: "P2".into(),
            }],
            provision_rclone_remote: false,
        };
        write_switch_sync_config(&cfg_path, &ok_input).unwrap();
        let saved: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(saved["remote"], "custom-jksv:");
        assert_eq!(saved["pc_prefix"], "Deck - ");
        assert_eq!(saved["agent_url"], "https://example.com/agent");
        assert_eq!(saved["jksv_profile"], "Daniel");
        assert_eq!(saved["auto_discover_recomps"], true);
        assert_eq!(saved["wrap_emulators"], true);
        assert_eq!(saved["initial_conflict_policy"], "switch");
        assert_eq!(saved["emulator_save_roots"].as_array().unwrap().len(), 1);
        assert_eq!(saved["games"].as_array().unwrap().len(), 1);
    }

    #[test]
    fn inspects_manual_emulator_and_recomp_games_and_installs_persistent() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("switch-sync.json");
        let state_dir = dir.path().join("state");
        let emu_root = dir.path().join("eden-saves");
        let tid_dir = emu_root.join("0000000000000001").join("01007EF00011E000");
        let recomp_dir = dir.path().join("recomp-totk");
        let manual_dir = dir.path().join("manual-odyssey");
        fs::create_dir_all(&tid_dir).unwrap();
        fs::create_dir_all(&recomp_dir).unwrap();
        fs::create_dir_all(&manual_dir).unwrap();
        fs::create_dir_all(&state_dir).unwrap();

        let cfg = json!({
            "remote": "memcard-jksv:",
            "jksv_profile": "Daniel",
            "auto_discover_recomps": true,
            "emulator_save_roots": [{
                "name": "Eden",
                "root_dir": emu_root.to_string_lossy(),
                "process_names": ["eden"],
                "create_missing": false,
                "enabled": true
            }],
            "games": [{
                "name": "Odyssey",
                "jksv_folder": "Super Mario Odyssey",
                "local_dir": manual_dir.to_string_lossy(),
                "jksv_profile": "Main"
            }]
        });
        fs::write(&cfg_path, serde_json::to_string(&cfg).unwrap()).unwrap();

        let state = json!({
            "title_ids": {
                "Zelda BOTW": "01007EF00011E000"
            },
            "discovered_recomps": {
                "Zelda TOTK": {
                    "local_dir": recomp_dir.to_string_lossy(),
                    "process_names": ["totk"]
                }
            },
            "games": {
                "odyssey": {
                    "last_sync_at": "2026-12-20T10:00:00Z",
                    "last_remote_zip": "Main - 2026.12.20.zip"
                }
            }
        });
        fs::write(state_dir.join("state.json"), serde_json::to_string(&state).unwrap()).unwrap();

        let res_dir = dir.path().join("res");
        fs::create_dir_all(&res_dir).unwrap();
        let bundled = res_dir.join("switch-pc-sync.py");
        fs::write(&bundled, "#!/usr/bin/env python3\nAGENT_VERSION = \"2.3.1\"\n").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&bundled, fs::Permissions::from_mode(0o755)).unwrap();
        }
        let target_bin = dir.path().join("bin").join("memcard-switch-sync");
        install_persistent_switch_agent(&target_bin, Some(&res_dir)).unwrap();
        assert!(target_bin.is_file());

        let status = inspect_switch_agent_with_resources(
            &cfg_path,
            &state_dir,
            &target_bin,
            Some(&res_dir),
        );
        assert!(status.installed);
        assert_eq!(status.source, "installed");
        assert_eq!(status.agent_version.as_deref(), Some("2.3.1"));
        assert_eq!(status.games.len(), 3);
        assert!(status.games.iter().any(|g| g.source == "manual" && g.name == "Odyssey" && g.last_sync_at.is_some()));
        assert!(status.games.iter().any(|g| g.source == "emulador:Eden" && g.name == "Zelda BOTW"));
        assert!(status.games.iter().any(|g| g.source == "recomp" && g.name == "Zelda TOTK"));
    }

    #[test]
    fn allowlist_and_systemd_unit_are_strict() {
        assert!(validate_switch_agent_args(&["--scan", "--no-auto-update"]).is_ok());
        assert!(validate_switch_agent_args(&["--game", "Odyssey", "--force-pull", "--no-auto-update"]).is_ok());
        assert!(validate_switch_agent_args(&["--game", "Odyssey", "--force-push", "--no-auto-update"]).is_ok());
        assert!(validate_switch_agent_args(&["--install-wrappers", "--wrap-emulators", "--no-auto-update"]).is_ok());
        assert!(validate_switch_agent_args(&["--unwrap"]).is_ok());
        assert!(validate_switch_agent_args(&["--exec", "sh"]).is_err());
        assert!(validate_switch_agent_args(&["--game", "--evil", "--no-auto-update"]).is_err());

        let unit = render_switch_watch_unit(Path::new("/home/deck/.local/bin/memcard-switch-sync"));
        assert!(unit.contains("ExecStart=\"/home/deck/.local/bin/memcard-switch-sync\" --watch"));
        assert!(validate_switch_agent_args(&["--game", "Odyssey", "--no-remote-config", "--no-auto-update"]).is_ok());
        assert!(validate_switch_agent_args(&["--game", "Odyssey", "--force-pull", "--no-remote-config", "--no-auto-update"]).is_ok());
    }

    #[test]
    fn extract_profile_and_set_game_profile_update_config_atomically() {
        assert_eq!(extract_jksv_profile_from_entry("Daniel - 2026-12-13.zip").as_deref(), Some("Daniel"));
        assert_eq!(extract_jksv_profile_from_entry("PC - Daniel.zip").as_deref(), Some("Daniel"));
        assert_eq!(extract_jksv_profile_from_entry("Android - Maria - 2026-12-13.zip").as_deref(), Some("Maria"));
        assert_eq!(extract_jksv_profile_from_entry("AUTO - Daniel - 2026-12-13.zip"), None);
        assert_eq!(extract_jksv_profile_from_entry("Daniel/").as_deref(), Some("Daniel"));
        assert_eq!(extract_jksv_profile_from_entry("deleted/"), None);
        assert_eq!(extract_jksv_profile_from_entry("pc/"), None);
        assert_eq!(extract_jksv_profile_from_entry(".hidden.zip"), None);

        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("switch-sync.json");
        fs::write(
            &cfg_path,
            serde_json::to_string(&json!({
                "remote": "memcard-jksv:",
                "jksv_profile": "GlobalP",
                "remote_config_sync": true,
                "game_profiles": { "super mario bros. wonder": "Old" },
                "games": [{
                    "name": "Wonder",
                    "jksv_folder": "Super Mario Bros. Wonder",
                    "local_dir": "/tmp/wonder",
                    "jksv_profile": "Old"
                }]
            }))
            .unwrap(),
        )
        .unwrap();

        let eff = set_switch_game_profile(&cfg_path, "Super Mario Bros. Wonder", "Daniel").unwrap();
        assert_eq!(eff, "Daniel");
        let saved: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(saved["remote_config_sync"], false);
        assert_eq!(saved["game_profiles"]["Super Mario Bros. Wonder"], "Daniel");
        assert!(saved["game_profiles"].get("super mario bros. wonder").is_none());
        assert_eq!(saved["games"][0]["jksv_profile"], "Daniel");

        // Clearing falls back to global profile
        let eff_clear = set_switch_game_profile(&cfg_path, "Super Mario Bros. Wonder", "").unwrap();
        assert_eq!(eff_clear, "GlobalP");
        let cleared: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert!(cleared["game_profiles"].get("Super Mario Bros. Wonder").is_none());
        assert_eq!(cleared["games"][0]["jksv_profile"], "");
    }

    #[test]
    fn set_profile_auto_populates_emulators_only_when_empty_and_classifies_errors() {
        let dir = tempfile::tempdir().expect("tempdir");
        let emu_dir = dir.path().join("eden");
        fs::create_dir_all(&emu_dir).unwrap();
        let cfg_path = dir.path().join("switch-sync.json");

        let detected = vec![SwitchEmulatorPresetDto {
            name: "Eden".to_string(),
            root_dir: emu_dir.to_string_lossy().into_owned(),
            process_names: vec!["eden".to_string()],
            exists: true,
        }];

        let (eff, has_local) = set_switch_game_profile_with_auto_emulators(
            &cfg_path,
            "Mario Kart 8 Deluxe",
            "Daniel",
            &detected,
        )
        .unwrap();
        assert_eq!(eff, "Daniel");
        assert!(has_local);
        let saved: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(saved["emulator_save_roots"].as_array().unwrap().len(), 1);
        assert_eq!(saved["emulator_save_roots"][0]["name"], "Eden");

        // Does not overwrite existing emulator_save_roots
        let extra = vec![SwitchEmulatorPresetDto {
            name: "Sudachi".to_string(),
            root_dir: dir.path().join("sudachi").to_string_lossy().into_owned(),
            process_names: vec!["sudachi".to_string()],
            exists: true,
        }];
        let _ = set_switch_game_profile_with_auto_emulators(
            &cfg_path,
            "Mario Kart 8 Deluxe",
            "Maria",
            &extra,
        )
        .unwrap();
        let saved2: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(saved2["emulator_save_roots"].as_array().unwrap().len(), 1);
        assert_eq!(saved2["emulator_save_roots"][0]["name"], "Eden");

        // Empty config with auto_discover_recomps=false -> has_local = false
        let empty_cfg = dir.path().join("empty.json");
        fs::write(&empty_cfg, r#"{"auto_discover_recomps": false}"#).unwrap();
        let (_, has_local_empty) = set_switch_game_profile_with_auto_emulators(
            &empty_cfg,
            "Mario Kart 8 Deluxe",
            "Daniel",
            &[],
        )
        .unwrap();
        assert!(!has_local_empty);

        // Fresh default config enables auto_discover_recomps -> has_local = true
        let fresh_cfg = dir.path().join("fresh.json");
        let (_, has_local_fresh) = set_switch_game_profile_with_auto_emulators(
            &fresh_cfg,
            "Super Mario Odyssey",
            "odyssey",
            &[],
        )
        .unwrap();
        assert!(has_local_fresh);
        let fresh_saved: Value =
            serde_json::from_str(&fs::read_to_string(&fresh_cfg).unwrap()).unwrap();
        assert_eq!(fresh_saved["auto_discover_recomps"], true);

        // Error classification
        assert!(is_switch_missing_local_mapping_error(&DomainError::Unexpected(
            "NO_LOCAL_MAPPING: Jogo 'Mario Kart 8 Deluxe' não possui pasta local".to_string(),
        )));
        assert!(is_switch_missing_local_mapping_error(&DomainError::Unexpected(
            "Sincronização do Nintendo Switch falhou (código 2): [ERROR] Jogo 'Mario Kart 8 Deluxe' não encontrado em /home/u/.config/memcard/switch-sync.json.".to_string(),
        )));
        assert!(!is_switch_missing_local_mapping_error(&DomainError::Unexpected(
            "Não foi possível acessar /jksv/ no servidor: connection refused".to_string(),
        )));
        assert!(!is_switch_missing_local_mapping_error(&DomainError::Unexpected(
            "Propfind http://192.168.0.81:8083/jksv/: connection refused".to_string(),
        )));
    }

    #[test]
    fn summarize_switch_profile_output_strips_auto_discovery_spam() {
        let mut raw = String::new();
        for i in 0..40 {
            raw.push_str(&format!(
                "[INFO] [auto:Eden] 'Game {i}' (010000000000{i:04X}) -> /home/u/.local/share/eden/nand/user/save/0/010000000000{i:04X} "
            ));
        }
        raw.push_str("[INFO] [SUPER MARIO ODYSSEY] pulled: Aplicado 'Odyssey - 2026-12-20.zip' em /home/u/.local/share/eden/0100000000010000 (backup local em /tmp/bkp). ");
        raw.push_str("[INFO] [SUPER MARIO ODYSSEY (Recomp)] pulled: Aplicado 'Odyssey - 2026-12-20.zip' em /home/u/hd500/Super Mario Odyssey/Super-Odyssey-Recomp/save (backup local em /tmp/bkp2).");

        let summary = summarize_switch_profile_output(&raw, "SUPER MARIO ODYSSEY", "Odyssey");
        assert!(!summary.contains("[auto:Eden]"));
        assert!(!summary.contains("backup local em"));
        assert!(summary.contains("Perfil 'Odyssey' aplicado em 'SUPER MARIO ODYSSEY'"));
        assert!(summary.contains("SUPER MARIO ODYSSEY (Recomp)"));
        assert!(summary.contains("Super-Odyssey-Recomp/save"));
    }

    #[test]
    fn inspect_prefers_bundled_script_version_over_stale_manifest() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("switch-sync.json");
        let state_dir = dir.path().join("state");
        fs::create_dir_all(&state_dir).unwrap();
        let res_dir = dir.path().join("res");
        fs::create_dir_all(&res_dir).unwrap();

        fs::write(
            res_dir.join("agent-manifest.json"),
            serde_json::to_string(&json!({
                "schema": 1,
                "agents": [{ "name": "switch", "version": "2.3.1" }]
            }))
            .unwrap(),
        )
        .unwrap();
        let bundled = res_dir.join("switch-pc-sync.py");
        fs::write(&bundled, "#!/usr/bin/env python3\nAGENT_VERSION = \"2.3.5\"\n").unwrap();

        let target_bin = dir.path().join("memcard-switch-sync");
        fs::write(&target_bin, "#!/usr/bin/env python3\nAGENT_VERSION = \"2.3.1\"\n").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&target_bin, fs::Permissions::from_mode(0o755)).unwrap();
        }

        let status = inspect_switch_agent_with_resources(
            &cfg_path,
            &state_dir,
            &target_bin,
            Some(&res_dir),
        );
        assert!(status.needs_install_or_update);
        assert_eq!(status.installed_version.as_deref(), Some("2.3.1"));
    }
}
