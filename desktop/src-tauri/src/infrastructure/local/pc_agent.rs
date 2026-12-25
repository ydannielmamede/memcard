use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde_json::Value;
use tokio::io::{AsyncRead, AsyncReadExt};
use tokio::process::Command;
use tokio_util::sync::CancellationToken;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{PcAgentStatusDto, PcConfiguredGameDto, WatcherControlStatusDto};
use crate::domain::redaction::redact_secrets;
use crate::infrastructure::filesystem::atomic::atomic_write_bytes;

const WATCH_UNIT_NAME: &str = "memcard-pc-sync-watch.service";

const MAX_CONFIG_BYTES: u64 = 4 * 1024 * 1024;
const MAX_COMMAND_OUTPUT_BYTES: usize = 64 * 1024;
const MAX_GAME_NAME_LEN: usize = 200;
const MAX_ARCHIVE_NAME_LEN: usize = 255;

pub(crate) fn home_dir() -> PathBuf {
    std::env::var_os("HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/"))
}

pub fn default_pc_agent_config_path() -> PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".config"));
    base.join("memcard-pc-sync/config.json")
}

pub fn default_pc_agent_state_dir() -> PathBuf {
    let base = std::env::var_os("XDG_STATE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local/state"));
    base.join("memcard-pc-sync")
}

pub fn default_pc_agent_binary_path() -> PathBuf {
    home_dir().join(".local/bin/memcard-pc-sync")
}

pub(crate) fn expand_tilde(raw: &str) -> PathBuf {
    if let Some(rest) = raw.strip_prefix("~/") {
        return home_dir().join(rest);
    }
    if raw == "~" {
        return home_dir();
    }
    PathBuf::from(raw)
}

pub(crate) fn is_executable(path: &Path) -> bool {
    let Ok(meta) = fs::metadata(path) else {
        return false;
    };
    if !meta.is_file() {
        return false;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        meta.permissions().mode() & 0o111 != 0
    }
    #[cfg(not(unix))]
    {
        true
    }
}

const POISONED_CHILD_ENV_VARS: &[&str] = &[
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONUSERBASE",
    "PYTHONSTARTUP",
    "PYTHONEXECUTABLE",
    "VIRTUAL_ENV",
    "APPIMAGE",
    "APPDIR",
    "OWD",
    "PERLLIB",
    "PERL5LIB",
    "GTK_PATH",
    "GTK_EXE_PREFIX",
    "GTK_DATA_PREFIX",
    "GDK_PIXBUF_MODULE_FILE",
    "GDK_PIXBUF_MODULEDIR",
    "GIO_EXTRA_MODULES",
    "GSETTINGS_SCHEMA_DIR",
    "QT_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
];

fn filter_colon_env(raw: &str, appdir: Option<&str>, venv_bin: Option<&Path>) -> Option<String> {
    let clean_appdir = appdir
        .map(|s| s.trim_end_matches('/'))
        .filter(|s| !s.is_empty());
    let filtered: Vec<&str> = raw
        .split(':')
        .filter(|entry| {
            let trimmed = entry.trim();
            if trimmed.is_empty() || trimmed.contains("/.mount_") {
                return false;
            }
            if let Some(dir) = clean_appdir {
                let norm = trimmed.trim_end_matches('/');
                if norm == dir || norm.starts_with(&format!("{dir}/")) {
                    return false;
                }
            }
            if let Some(vb) = venv_bin {
                if Path::new(trimmed) == vb {
                    return false;
                }
            }
            true
        })
        .collect();
    if filtered.is_empty() {
        None
    } else {
        Some(filtered.join(":"))
    }
}

pub(crate) fn sanitize_child_env(cmd: &mut Command) {
    let appdir = std::env::var("APPDIR").ok();
    let venv_bin = std::env::var("VIRTUAL_ENV")
        .ok()
        .filter(|v| !v.trim().is_empty())
        .map(|v| Path::new(&v).join("bin"));

    for key in POISONED_CHILD_ENV_VARS {
        cmd.env_remove(key);
    }

    if let Ok(ld_lib) = std::env::var("LD_LIBRARY_PATH") {
        match filter_colon_env(&ld_lib, appdir.as_deref(), None) {
            Some(clean) => {
                cmd.env("LD_LIBRARY_PATH", clean);
            }
            None => {
                cmd.env_remove("LD_LIBRARY_PATH");
            }
        }
    }

    if let Ok(xdg_data) = std::env::var("XDG_DATA_DIRS") {
        match filter_colon_env(&xdg_data, appdir.as_deref(), None) {
            Some(clean) => {
                cmd.env("XDG_DATA_DIRS", clean);
            }
            None => {
                cmd.env_remove("XDG_DATA_DIRS");
            }
        }
    }

    if let Ok(path_val) = std::env::var("PATH") {
        if let Some(clean) = filter_colon_env(&path_val, appdir.as_deref(), venv_bin.as_deref()) {
            cmd.env("PATH", clean);
        }
    }
}

pub fn find_host_python3() -> Option<PathBuf> {
    let appdir = std::env::var("APPDIR").ok();
    let venv_bin = std::env::var("VIRTUAL_ENV")
        .ok()
        .filter(|v| !v.trim().is_empty())
        .map(|v| Path::new(&v).join("bin"));
    if let Ok(path_val) = std::env::var("PATH") {
        if let Some(clean_path) =
            filter_colon_env(&path_val, appdir.as_deref(), venv_bin.as_deref())
        {
            for dir in std::env::split_paths(&clean_path) {
                let candidate = dir.join("python3");
                if is_executable(&candidate) {
                    return Some(candidate);
                }
            }
        }
    }
    let system_python = Path::new("/usr/bin/python3");
    if is_executable(system_python) {
        return Some(system_python.to_path_buf());
    }
    find_in_path("python3")
}

pub(crate) fn find_host_binary(bin_name: &str) -> Option<PathBuf> {
    crate::infrastructure::local::tools_manager::resolve_tool(bin_name, None).path
}

pub(crate) fn inject_resolved_tools_env(cmd: &mut Command, resource_dir: Option<&Path>) {
    let mut prepend_dirs: Vec<PathBuf> = Vec::new();
    for (tool_name, env_var) in [
        ("rclone", "MEMCARD_RCLONE_BIN"),
        ("ludusavi", "MEMCARD_LUDUSAVI_BIN"),
    ] {
        let resolved =
            crate::infrastructure::local::tools_manager::resolve_tool(tool_name, resource_dir);
        if let Some(path) = resolved.path {
            cmd.env(env_var, &path);
            if let Some(parent) = path.parent() {
                if !prepend_dirs.iter().any(|d| d == parent) {
                    prepend_dirs.push(parent.to_path_buf());
                }
            }
        }
    }
    if !prepend_dirs.is_empty() {
        let mut combined: Vec<PathBuf> = prepend_dirs;
        if let Some(existing) = std::env::var_os("PATH") {
            let appdir = std::env::var("APPDIR").ok();
            let clean_appdir = appdir
                .as_deref()
                .map(|s| s.trim_end_matches('/'))
                .filter(|s| !s.is_empty());
            for dir in std::env::split_paths(&existing) {
                let s = dir.to_string_lossy();
                if s.contains("/.mount_") {
                    continue;
                }
                if let Some(ad) = clean_appdir {
                    let norm = s.trim_end_matches('/');
                    if norm == ad || norm.starts_with(&format!("{ad}/")) {
                        continue;
                    }
                }
                combined.push(dir);
            }
        }
        if let Ok(joined) = std::env::join_paths(combined) {
            cmd.env("PATH", joined);
        }
    }
}

pub fn provision_rclone_pc_remote(
    webdav_base_url: &str,
    username: &str,
    password: &str,
    resource_dir: Option<&Path>,
) -> AppResult<()> {
    let base = webdav_base_url.trim().trim_end_matches('/');
    if !(base.starts_with("https://") || base.starts_with("http://")) {
        return Err(DomainError::Validation(
            "URL WebDAV deve começar com http:// ou https://.".to_string(),
        ));
    }
    if username.trim().is_empty() || password.is_empty() {
        return Err(DomainError::Validation(
            "Credenciais WebDAV ausentes.".to_string(),
        ));
    }
    let Some(rclone) =
        crate::infrastructure::local::tools_manager::resolve_tool("rclone", resource_dir).path
    else {
        return Err(DomainError::Validation(
            "Ferramenta 'rclone' não encontrada.".to_string(),
        ));
    };
    let pc_url = format!("{base}/pc/");
    let mut cmd = std::process::Command::new(rclone);
    cmd.args([
        "config",
        "create",
        "memcard-pc",
        "webdav",
        &format!("url={pc_url}"),
        "vendor=other",
        &format!("user={}", username.trim()),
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
            "Falha ao criar remote rclone 'memcard-pc:': {}",
            scrubbed.trim()
        )));
    }
    Ok(())
}

pub fn find_in_path(bin_name: &str) -> Option<PathBuf> {
    let path_var = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path_var) {
        let candidate = dir.join(bin_name);
        if is_executable(&candidate) {
            return Some(candidate);
        }
    }
    None
}

/// Verifica se o cliente Steam está em execução lendo `/proc/<pid>/comm` sem shell.
pub fn is_steam_running() -> bool {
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
        if let Ok(comm) = fs::read_to_string(entry.path().join("comm")) {
            let trimmed = comm.trim().to_ascii_lowercase();
            if trimmed == "steam" {
                return true;
            }
        }
    }
    false
}

/// Lê `AGENT_VERSION = "..."` nos primeiros 8 KiB de um script do agente PC.
pub fn read_script_agent_version(path: &Path) -> Option<String> {
    use std::io::Read;
    let meta = fs::symlink_metadata(path).ok()?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return None;
    }
    let file = fs::File::open(path).ok()?;
    let mut buf = String::new();
    let _ = file.take(8192).read_to_string(&mut buf);
    for line in buf.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("AGENT_VERSION") {
            let rest = rest.trim_start();
            if let Some(rest) = rest.strip_prefix('=') {
                let val = rest.trim().trim_matches('"').trim_matches('\'').trim();
                if !val.is_empty() {
                    return Some(val.to_string());
                }
            }
        }
    }
    None
}

/// Instala ou atualiza o script embutido `pc-save-sync.py` em um caminho fixo (`~/.local/bin/memcard-pc-sync`).
pub fn install_persistent_pc_agent(
    binary_path: &Path,
    resource_dir: Option<&Path>,
) -> AppResult<String> {
    let Some(bundled) = find_bundled_pc_agent_script(resource_dir) else {
        return Err(DomainError::AgentNotInstalled(
            "Script embutido pc-save-sync.py não encontrado neste pacote.".to_string(),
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
                "Destino ~/.local/bin/memcard-pc-sync é um link simbólico; instalação bloqueada."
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
    let _ = crate::infrastructure::local::tools_manager::sync_bundled_tools_to_managed(resource_dir);
    let version = read_script_agent_version(binary_path)
        .or_else(|| read_bundled_agent_version(resource_dir))
        .unwrap_or_else(|| "desconhecida".to_string());
    Ok(format!(
        "Agente PC v{version} instalado em {}.",
        binary_path.display()
    ))
}

pub fn watch_unit_path() -> PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".config"));
    base.join("systemd/user").join(WATCH_UNIT_NAME)
}

pub fn is_systemd_user_available() -> bool {
    Path::new("/run/systemd/system").is_dir() && find_in_path("systemctl").is_some()
}

pub(crate) fn sanitize_std_command(cmd: &mut std::process::Command) {
    let appdir = std::env::var("APPDIR").ok();
    let venv_bin = std::env::var("VIRTUAL_ENV")
        .ok()
        .filter(|v| !v.trim().is_empty())
        .map(|v| Path::new(&v).join("bin"));
    for key in POISONED_CHILD_ENV_VARS {
        cmd.env_remove(key);
    }
    if let Ok(ld_lib) = std::env::var("LD_LIBRARY_PATH") {
        match filter_colon_env(&ld_lib, appdir.as_deref(), None) {
            Some(clean) => {
                cmd.env("LD_LIBRARY_PATH", clean);
            }
            None => {
                cmd.env_remove("LD_LIBRARY_PATH");
            }
        }
    }
    if let Ok(xdg_data) = std::env::var("XDG_DATA_DIRS") {
        match filter_colon_env(&xdg_data, appdir.as_deref(), None) {
            Some(clean) => {
                cmd.env("XDG_DATA_DIRS", clean);
            }
            None => {
                cmd.env_remove("XDG_DATA_DIRS");
            }
        }
    }
    if let Ok(path_val) = std::env::var("PATH") {
        if let Some(clean) = filter_colon_env(&path_val, appdir.as_deref(), venv_bin.as_deref()) {
            cmd.env("PATH", clean);
        }
    }
}

pub fn is_watch_service_active() -> bool {
    if !is_systemd_user_available() || !watch_unit_path().is_file() {
        return false;
    }
    let Some(systemctl) = find_in_path("systemctl") else {
        return false;
    };
    let mut cmd = std::process::Command::new(systemctl);
    cmd.args(["--user", "is-active", "--quiet", WATCH_UNIT_NAME])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    cmd.status().map(|s| s.success()).unwrap_or(false)
}

pub fn render_watch_unit(binary_path: &Path) -> String {
    let bin = binary_path.to_string_lossy().replace('"', "\\\"");
    format!(
        "[Unit]\n\
         Description=MemCard PC Save Sync (monitoramento opcional)\n\
         After=network-online.target\n\
         \n\
         [Service]\n\
         Type=simple\n\
         Nice=19\n\
         IOSchedulingClass=idle\n\
         CPUQuota=25%\n\
         Environment=\"PATH=%h/.local/share/memcard-desktop/tools:/usr/local/bin:/usr/bin:/bin\"\n\
         ExecStart=\"{bin}\" --watch\n\
         Restart=on-failure\n\
         RestartSec=10\n\
         \n\
         [Install]\n\
         WantedBy=default.target\n"
    )
}

pub(crate) fn run_systemctl(args: &[&str]) -> AppResult<()> {
    let systemctl = find_in_path("systemctl").ok_or_else(|| {
        DomainError::Validation("Comando systemctl não encontrado no sistema.".to_string())
    })?;
    let mut cmd = std::process::Command::new(systemctl);
    cmd.args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    sanitize_std_command(&mut cmd);
    let output = cmd
        .output()
        .map_err(|err| DomainError::Unexpected(format!("Falha ao executar systemctl: {err}")))?;
    if !output.status.success() {
        let stderr = redact_secrets(&String::from_utf8_lossy(&output.stderr));
        return Err(DomainError::Unexpected(format!(
            "systemctl --user falhou: {}",
            stderr.trim()
        )));
    }
    Ok(())
}

/// Ativa ou desativa o serviço opcional `systemd --user` (`memcard-pc-sync-watch.service`).
pub fn set_watch_service_enabled(binary_path: &Path, enabled: bool) -> AppResult<String> {
    if !is_systemd_user_available() {
        return Err(DomainError::Validation(
            "systemd --user não disponível neste sistema.".to_string(),
        ));
    }
    let unit_path = watch_unit_path();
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
        let unit = render_watch_unit(binary_path);
        atomic_write_bytes(&unit_path, unit.as_bytes(), false)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&unit_path, fs::Permissions::from_mode(0o644));
        }
        run_systemctl(&["--user", "daemon-reload"])?;
        run_systemctl(&["--user", "enable", "--now", WATCH_UNIT_NAME])?;
        Ok("Serviço opcional memcard-pc-sync-watch.service ativado.".to_string())
    } else {
        let _ = run_systemctl(&["--user", "disable", "--now", WATCH_UNIT_NAME]);
        if let Ok(meta) = fs::symlink_metadata(&unit_path) {
            if !meta.file_type().is_symlink() && meta.is_file() {
                let _ = fs::remove_file(&unit_path);
            }
        }
        let _ = run_systemctl(&["--user", "daemon-reload"]);
        Ok("Serviço opcional memcard-pc-sync-watch.service parado e removido.".to_string())
    }
}

pub(crate) fn read_bundled_agent_version_for(
    resource_dir: Option<&Path>,
    agent_name: &str,
) -> Option<String> {
    let dir = resource_dir?;
    let candidates = [
        dir.join("resources").join("agent-manifest.json"),
        dir.join("agent-manifest.json"),
    ];
    for manifest in candidates {
        let Ok(meta) = fs::metadata(&manifest) else {
            continue;
        };
        if !meta.is_file() || meta.len() > 64 * 1024 {
            continue;
        }
        let Ok(raw) = fs::read_to_string(&manifest) else {
            continue;
        };
        let Ok(val) = serde_json::from_str::<Value>(&raw) else {
            continue;
        };
        if let Some(agents) = val.get("agents").and_then(Value::as_array) {
            for agent in agents {
                if agent.get("name").and_then(Value::as_str) == Some(agent_name) {
                    if let Some(ver) = agent.get("version").and_then(Value::as_str) {
                        return Some(ver.to_string());
                    }
                }
            }
        }
    }
    None
}

fn read_bundled_agent_version(resource_dir: Option<&Path>) -> Option<String> {
    read_bundled_agent_version_for(resource_dir, "pc")
}

pub fn find_bundled_pc_agent_script(resource_dir: Option<&Path>) -> Option<PathBuf> {
    let dir = resource_dir?;
    let candidates = [
        dir.join("resources").join("pc-save-sync.py"),
        dir.join("pc-save-sync.py"),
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

fn read_agent_state_summary(state_dir: &Path) -> (Option<String>, usize, Option<String>) {
    let status_file = state_dir.join("status.json");
    let mut last_sync_at: Option<String> = None;
    let mut pending_count: usize = 0;
    let mut last_error: Option<String> = None;

    if let Ok(meta) = fs::metadata(&status_file) {
        if meta.is_file() && meta.len() <= 256 * 1024 {
            if let Ok(raw) = fs::read_to_string(&status_file) {
                if let Ok(val) = serde_json::from_str::<Value>(&raw) {
                    last_sync_at = val
                        .get("last_sync_at")
                        .or_else(|| val.get("updated_at"))
                        .and_then(Value::as_str)
                        .map(str::to_string);
                    pending_count = val
                        .get("pending_count")
                        .and_then(Value::as_u64)
                        .unwrap_or(0) as usize;
                    last_error = val
                        .get("last_error")
                        .and_then(Value::as_str)
                        .filter(|s| !s.trim().is_empty())
                        .map(redact_secrets);
                }
            }
        }
    }
    (last_sync_at, pending_count, last_error)
}

fn extract_game_path(item: &serde_json::Map<String, Value>) -> Option<String> {
    if let Some(save_dirs) = item.get("save_dirs").and_then(Value::as_array) {
        if let Some(first) = save_dirs
            .iter()
            .filter_map(Value::as_str)
            .map(str::trim)
            .find(|s| !s.is_empty())
        {
            return Some(first.to_string());
        }
    }
    if let Some(path) = item
        .get("path")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        return Some(path.to_string());
    }
    item.get("config_path")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
}

fn parse_configured_games(raw_json: &str) -> AppResult<Vec<PcConfiguredGameDto>> {
    let parsed: Value = serde_json::from_str(raw_json)
        .map_err(|err| DomainError::Validation(format!("config.json do agente inválido: {err}")))?;
    let Some(games) = parsed.get("games").and_then(Value::as_array) else {
        return Ok(Vec::new());
    };

    let mut out = Vec::new();
    for entry in games {
        let Some(obj) = entry.as_object() else {
            continue;
        };
        let Some(name) = obj
            .get("name")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
        else {
            continue;
        };
        let enabled = obj.get("enabled").and_then(Value::as_bool).unwrap_or(true);
        let wrapped = obj.get("wrapped").and_then(Value::as_bool).unwrap_or(false);
        let launcher = obj
            .get("launcher")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or("ludusavi")
            .to_ascii_lowercase();
        let path = extract_game_path(obj);
        let accessible = path
            .as_deref()
            .map(|p| expand_tilde(p).exists())
            .unwrap_or(false);

        let conflict_policy = obj
            .get("conflict_policy")
            .and_then(Value::as_str)
            .unwrap_or("")
            .trim()
            .to_string();

        out.push(PcConfiguredGameDto {
            name: name.to_string(),
            enabled,
            wrapped,
            launcher,
            path,
            accessible,
            conflict_policy,
        });
    }
    Ok(out)
}

/// Inspeciona o agente de PC local (instalado ou embutido no AppImage) em modo somente leitura.
#[cfg(test)]
pub fn inspect_pc_agent(
    config_path: &Path,
    state_dir: &Path,
    binary_path: &Path,
) -> PcAgentStatusDto {
    inspect_pc_agent_with_resources(config_path, state_dir, binary_path, None)
}

pub fn read_watcher_control_status(state_dir: &Path) -> Option<WatcherControlStatusDto> {
    let ctrl_path = state_dir.join("watcher-control.json");
    let status_path = state_dir.join("watcher-status.json");
    let ctrl: Value = fs::read_to_string(&ctrl_path)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_else(|| Value::Object(serde_json::Map::new()));
    let status: Value = fs::read_to_string(&status_path)
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_else(|| Value::Object(serde_json::Map::new()));
    if ctrl.as_object().is_some_and(|m| m.is_empty())
        && status.as_object().is_some_and(|m| m.is_empty())
    {
        return None;
    }
    Some(WatcherControlStatusDto {
        state: status
            .get("state")
            .and_then(Value::as_str)
            .unwrap_or("stopped")
            .to_string(),
        paused: ctrl.get("paused").and_then(Value::as_bool).unwrap_or(false),
        paused_until: ctrl
            .get("paused_until")
            .and_then(Value::as_str)
            .map(str::to_string),
        pause_during_gameplay: ctrl
            .get("pause_during_gameplay")
            .and_then(Value::as_bool)
            .unwrap_or(true),
        sync_on_game_close: ctrl
            .get("sync_on_game_close")
            .and_then(Value::as_bool)
            .unwrap_or(true),
        queue_len: status.get("queue_len").and_then(Value::as_u64).unwrap_or(0) as usize,
        deferred_games: status
            .get("deferred_games")
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .filter_map(Value::as_str)
                    .map(str::to_string)
                    .collect()
            })
            .unwrap_or_default(),
        sync_success_count: status
            .get("sync_success_count")
            .and_then(Value::as_u64)
            .unwrap_or(0),
        sync_error_count: status
            .get("sync_error_count")
            .and_then(Value::as_u64)
            .unwrap_or(0),
    })
}

pub fn set_watcher_controls(
    state_dir: &Path,
    paused: bool,
    pause_minutes: Option<u64>,
    pause_during_gameplay: bool,
    sync_on_game_close: bool,
) -> AppResult<WatcherControlStatusDto> {
    let paused_until = pause_minutes
        .filter(|m| *m > 0)
        .map(|m| (chrono::Utc::now() + chrono::Duration::minutes(m as i64)).to_rfc3339());
    let payload = serde_json::json!({
        "paused": paused,
        "paused_until": paused_until,
        "pause_during_gameplay": pause_during_gameplay,
        "sync_on_game_close": sync_on_game_close,
    });
    let bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao serializar controles: {e}")))?;
    atomic_write_bytes(&state_dir.join("watcher-control.json"), &bytes, false)?;
    Ok(read_watcher_control_status(state_dir).unwrap_or(WatcherControlStatusDto {
        state: if paused || paused_until.is_some() {
            "paused".to_string()
        } else {
            "stopped".to_string()
        },
        paused,
        paused_until,
        pause_during_gameplay,
        sync_on_game_close,
        queue_len: 0,
        deferred_games: Vec::new(),
        sync_success_count: 0,
        sync_error_count: 0,
    }))
}

pub fn set_pc_game_conflict_policy(
    config_path: &Path,
    game_name: &str,
    policy: &str,
) -> AppResult<()> {
    let clean_policy = policy.trim().to_ascii_lowercase();
    if !matches!(clean_policy.as_str(), "" | "ask" | "remote" | "local") {
        return Err(DomainError::Validation(
            "Política inválida (use ask, remote ou local).".to_string(),
        ));
    }
    let raw = fs::read_to_string(config_path).map_err(|e| {
        DomainError::NotFound(format!("Configuração PC Sync não encontrada: {e}"))
    })?;
    let mut doc: Value = serde_json::from_str(&raw)
        .map_err(|e| DomainError::Validation(format!("Configuração PC Sync inválida: {e}")))?;
    let games = doc
        .get_mut("games")
        .and_then(Value::as_array_mut)
        .ok_or_else(|| DomainError::Validation("Lista de jogos ausente na config.".to_string()))?;
    let mut found = false;
    for g in games.iter_mut() {
        if g.get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| n.eq_ignore_ascii_case(game_name.trim()))
        {
            if let Some(obj) = g.as_object_mut() {
                obj.insert("conflict_policy".to_string(), Value::String(clean_policy.clone()));
                found = true;
            }
        }
    }
    if !found {
        return Err(DomainError::NotFound(format!(
            "Jogo '{game_name}' não encontrado na configuração PC Sync."
        )));
    }
    let bytes = serde_json::to_vec_pretty(&doc)
        .map_err(|e| DomainError::Unexpected(format!("Falha ao serializar config: {e}")))?;
    atomic_write_bytes(config_path, &bytes, false)
}

pub fn inspect_pc_agent_with_resources(
    config_path: &Path,
    state_dir: &Path,
    binary_path: &Path,
    resource_dir: Option<&Path>,
) -> PcAgentStatusDto {
    let user_installed = is_executable(binary_path);
    let python3_available = find_host_python3().is_some();
    let ludusavi_available =
        crate::infrastructure::local::tools_manager::resolve_tool("ludusavi", resource_dir)
            .path
            .is_some();
    let rclone_available =
        crate::infrastructure::local::tools_manager::resolve_tool("rclone", resource_dir)
            .path
            .is_some();
    let tools = crate::infrastructure::local::tools_manager::inspect_tools_diagnostics(resource_dir);
    let bundled_script = find_bundled_pc_agent_script(resource_dir);
    let bundled_version = read_bundled_agent_version(resource_dir);
    let installed_version = if user_installed {
        read_script_agent_version(binary_path)
    } else {
        None
    };
    let agent_version = installed_version
        .clone()
        .or_else(|| bundled_version.clone());
    let needs_install_or_update = bundled_script.is_some()
        && (!user_installed || (bundled_version.is_some() && installed_version != bundled_version));
    let steam_running = is_steam_running();
    let systemd_available = is_systemd_user_available();
    let watch_service_active = is_watch_service_active();
    let (last_sync_at, pending_count, last_error) = read_agent_state_summary(state_dir);

    let (installed, source, resolved_binary) = if user_installed {
        (
            true,
            "installed".to_string(),
            Some(binary_path.to_string_lossy().into_owned()),
        )
    } else if let Some(script) = bundled_script {
        if python3_available {
            (
                true,
                "bundled".to_string(),
                Some(script.to_string_lossy().into_owned()),
            )
        } else {
            (
                false,
                "bundled".to_string(),
                Some(script.to_string_lossy().into_owned()),
            )
        }
    } else {
        (false, "missing".to_string(), None)
    };
    let config_exists = config_path.is_file();

    let (games, config_warning) = if config_exists {
        match fs::metadata(config_path) {
            Ok(meta) if meta.len() > MAX_CONFIG_BYTES => (
                Vec::new(),
                Some("config.json excede o limite de 4 MiB.".to_string()),
            ),
            Ok(_) => match fs::read_to_string(config_path) {
                Ok(raw) => match parse_configured_games(&raw) {
                    Ok(list) => (list, None),
                    Err(err) => (Vec::new(), Some(redact_secrets(&err.to_string()))),
                },
                Err(err) => (Vec::new(), Some(format!("Falha ao ler config.json: {err}"))),
            },
            Err(err) => (
                Vec::new(),
                Some(format!("Falha ao inspecionar config.json: {err}")),
            ),
        }
    } else {
        (Vec::new(), None)
    };

    let mut missing_deps = Vec::new();
    if source == "bundled" && !python3_available {
        missing_deps.push("python3");
    }
    if !ludusavi_available {
        missing_deps.push("ludusavi");
    }
    if !rclone_available {
        missing_deps.push("rclone");
    }

    let message = if let Some(warning) = config_warning {
        warning
    } else if !installed {
        if source == "bundled" && !python3_available {
            "Agente PC embutido disponível, mas 'python3' não foi encontrado no sistema."
                .to_string()
        } else {
            "Agente PC não encontrado ou sem permissão de execução.".to_string()
        }
    } else if !missing_deps.is_empty() {
        format!(
            "Sincronização de PC pronta, mas faltam programas auxiliares: {}.",
            missing_deps.join(", ")
        )
    } else if !config_exists {
        "Tudo pronto. Clique em 'Procurar jogos no PC' para começar.".to_string()
    } else if games.is_empty() {
        "Nenhum jogo encontrado ainda. Clique em 'Procurar jogos no PC'.".to_string()
    } else {
        let accessible_count = games.iter().filter(|g| g.accessible).count();
        format!(
            "Pronto para sincronizar ({accessible_count} de {} jogo(s) encontrados neste PC).",
            games.len()
        )
    };

    let wrapped_count = games.iter().filter(|g| g.wrapped).count();

    PcAgentStatusDto {
        installed,
        source,
        agent_version,
        binary_path: resolved_binary,
        config_path: config_path.to_string_lossy().into_owned(),
        config_exists,
        state_dir: state_dir.to_string_lossy().into_owned(),
        games,
        last_sync_at,
        pending_count,
        last_error,
        python3_available,
        ludusavi_available,
        rclone_available,
        persistent_installed: user_installed,
        installed_version,
        needs_install_or_update,
        steam_running,
        wrapped_count,
        systemd_available,
        watch_service_active,
        watcher_status: read_watcher_control_status(state_dir),
        tools,
        message,
    }
}

fn validate_archive_name(archive: &str) -> AppResult<()> {
    let trimmed = archive.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Nome do arquivo ZIP não pode ser vazio.".into(),
        ));
    }
    if trimmed.len() > MAX_ARCHIVE_NAME_LEN {
        return Err(DomainError::Validation(
            "Nome do arquivo ZIP excede o limite permitido.".into(),
        ));
    }
    if trimmed.starts_with('-') {
        return Err(DomainError::Validation(
            "Nome do arquivo ZIP não pode iniciar com '-'.".into(),
        ));
    }
    if trimmed.contains('/') || trimmed.contains('\\') || trimmed.contains("..") {
        return Err(DomainError::Validation(
            "Nome do arquivo ZIP não pode conter caminhos ou '..'.".into(),
        ));
    }
    if trimmed.chars().any(char::is_control) {
        return Err(DomainError::Validation(
            "Nome do arquivo ZIP contém caracteres de controle inválidos.".into(),
        ));
    }
    if !trimmed.to_ascii_lowercase().ends_with(".zip") {
        return Err(DomainError::Validation(
            "O arquivo informado deve terminar com .zip.".into(),
        ));
    }
    Ok(())
}

pub(crate) fn validate_game_name_arg(name: &str) -> AppResult<()> {
    if name.trim().is_empty() {
        return Err(DomainError::Validation(
            "Nome do jogo não pode ser vazio.".into(),
        ));
    }
    if name.len() > MAX_GAME_NAME_LEN {
        return Err(DomainError::Validation(
            "Nome do jogo excede o limite permitido.".into(),
        ));
    }
    if name.starts_with('-') {
        return Err(DomainError::Validation(
            "Nome do jogo não pode iniciar com '-'.".into(),
        ));
    }
    if name.chars().any(char::is_control) {
        return Err(DomainError::Validation(
            "Nome do jogo contém caracteres de controle inválidos.".into(),
        ));
    }
    Ok(())
}

fn parse_version_tuple(version: &str) -> Option<Vec<u64>> {
    let clean = version.trim().trim_start_matches('v');
    if clean.is_empty() {
        return None;
    }
    clean
        .split('.')
        .map(|part| part.parse::<u64>().ok())
        .collect()
}

pub(crate) fn is_version_newer(candidate: &str, current: &str) -> bool {
    let (Some(cand), Some(curr)) = (parse_version_tuple(candidate), parse_version_tuple(current))
    else {
        return false;
    };
    let len = cand.len().max(curr.len());
    for i in 0..len {
        let a = cand.get(i).copied().unwrap_or(0);
        let b = curr.get(i).copied().unwrap_or(0);
        if a != b {
            return a > b;
        }
    }
    false
}

fn validate_pc_agent_args(args: &[&str]) -> AppResult<()> {
    match args {
        ["--status"]
        | ["--scan"]
        | ["--scan", "--no-auto-wrap"]
        | ["--mode", "sync"]
        | ["--mode", "sync", "--no-auto-wrap"]
        | ["--install-wrappers"]
        | ["--unwrap"] => Ok(()),
        ["--game", name, "--install-wrappers"] | ["--game", name, "--unwrap"] => {
            validate_game_name_arg(name)
        },
        ["--game", name, "--mode", "sync"]
        | ["--game", name, "--mode", "sync", "--no-auto-wrap"]
        | ["--game", name, "--force-pull"]
        | ["--game", name, "--force-pull", "--no-auto-wrap"]
        | ["--game", name, "--purge-local"]
        | ["--game", name, "--clear-sync-state"] => validate_game_name_arg(name),
        ["--game", name, "--force-pull", "--archive", archive]
        | ["--game", name, "--force-pull", "--archive", archive, "--no-auto-wrap"] => {
            validate_game_name_arg(name)?;
            validate_archive_name(archive)
        }
        _ => Err(DomainError::Validation(
            "Argumentos não permitidos para o agente de PC.".into(),
        )),
    }
}

async fn read_bounded<R: AsyncRead + Unpin>(mut reader: R, limit: usize) -> (String, bool) {
    let mut buf = Vec::new();
    let mut chunk = [0u8; 4096];
    let mut truncated = false;

    loop {
        match reader.read(&mut chunk).await {
            Ok(0) => break,
            Ok(n) => {
                let remaining = limit.saturating_sub(buf.len());
                if remaining == 0 {
                    truncated = true;
                    continue;
                }
                let take = n.min(remaining);
                buf.extend_from_slice(&chunk[..take]);
                if n > take {
                    truncated = true;
                }
            }
            Err(_) => break,
        }
    }

    (String::from_utf8_lossy(&buf).into_owned(), truncated)
}

fn truncate_utf8_bytes(s: &str, max_bytes: usize) -> String {
    if s.len() <= max_bytes {
        return s.to_string();
    }
    let mut end = max_bytes;
    while end > 0 && !s.is_char_boundary(end) {
        end -= 1;
    }
    s[..end].to_string()
}

/// Executa o agente PC (binário instalado ou script embutido via python3) com allowlist estrita.
pub async fn run_pc_agent_resolved(
    binary_path: &Path,
    resource_dir: Option<&Path>,
    args: &[&str],
    timeout: Duration,
    cancel: CancellationToken,
) -> AppResult<String> {
    if is_executable(binary_path) {
        let bundled_version = read_bundled_agent_version(resource_dir).or_else(|| {
            find_bundled_pc_agent_script(resource_dir).and_then(|p| read_script_agent_version(&p))
        });
        let installed_version = read_script_agent_version(binary_path);
        let should_upgrade = matches!(
            (bundled_version.as_deref(), installed_version.as_deref()),
            (Some(bundled), Some(installed)) if is_version_newer(bundled, installed)
        );
        if should_upgrade {
            match install_persistent_pc_agent(binary_path, resource_dir) {
                Ok(_) => {
                    return run_pc_agent_command(binary_path, args, timeout, cancel).await;
                }
                Err(_) => {
                    // Fallback seguro para o script embutido quando a atualização in-place não é permitida.
                }
            }
        } else {
            return run_pc_agent_command(binary_path, args, timeout, cancel).await;
        }
    }
    let Some(script) = find_bundled_pc_agent_script(resource_dir) else {
        return Err(DomainError::AgentNotInstalled(format!(
            "Agente PC não instalado em {} nem encontrado nos recursos embutidos.",
            binary_path.display()
        )));
    };
    let Some(python3) = find_host_python3() else {
        return Err(DomainError::AgentNotInstalled(
            "python3 não encontrado no PATH; instale Python 3 para executar o agente PC embutido."
                .to_string(),
        ));
    };
    validate_pc_agent_args(args)?;
    let meta = tokio::fs::symlink_metadata(&script).await.map_err(|_| {
        DomainError::AgentNotInstalled(format!(
            "Script embutido do agente PC inacessível em: {}",
            script.display()
        ))
    })?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(DomainError::AgentNotInstalled(
            "Script embutido do agente PC inválido ou é link simbólico.".to_string(),
        ));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if meta.permissions().mode() & 0o022 != 0 {
            return Err(DomainError::PermissionDenied(
                "Script embutido do agente PC gravável por grupo/outros; execução bloqueada."
                    .to_string(),
            ));
        }
    }

    let mut full_args: Vec<std::ffi::OsString> = Vec::with_capacity(args.len() + 1);
    full_args.push(script.into_os_string());
    for a in args {
        full_args.push((*a).into());
    }
    spawn_and_capture(&python3, &full_args, timeout, cancel, "Sincronização de PC").await
}

pub(crate) async fn spawn_and_capture(
    program: &Path,
    args: &[std::ffi::OsString],
    timeout: Duration,
    cancel: CancellationToken,
    agent_label: &str,
) -> AppResult<String> {
    let mut cmd = Command::new(program);
    cmd.args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    sanitize_child_env(&mut cmd);
    inject_resolved_tools_env(&mut cmd, None);
    let mut child = cmd.spawn().map_err(|err| match err.kind() {
        std::io::ErrorKind::NotFound | std::io::ErrorKind::PermissionDenied => {
            DomainError::AgentNotInstalled(format!(
                "Não foi possível iniciar {agent_label} em {}: {err}",
                program.display()
            ))
        }
        _ => DomainError::Unexpected(format!(
            "Falha ao iniciar {agent_label}: {}",
            redact_secrets(&err.to_string())
        )),
    })?;

    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    let stdout_task = tokio::spawn(async move {
        match stdout {
            Some(pipe) => read_bounded(pipe, MAX_COMMAND_OUTPUT_BYTES).await,
            None => (String::new(), false),
        }
    });
    let stderr_task = tokio::spawn(async move {
        match stderr {
            Some(pipe) => read_bounded(pipe, MAX_COMMAND_OUTPUT_BYTES).await,
            None => (String::new(), false),
        }
    });

    let status = tokio::select! {
        _ = cancel.cancelled() => {
            let _ = child.kill().await;
            let _ = child.wait().await;
            stdout_task.abort();
            stderr_task.abort();
            return Err(DomainError::Cancelled(format!("{agent_label} cancelada.")));
        }
        _ = tokio::time::sleep(timeout) => {
            let _ = child.kill().await;
            let _ = child.wait().await;
            stdout_task.abort();
            stderr_task.abort();
            return Err(DomainError::Timeout(format!("Tempo limite excedido em {agent_label}.")));
        }
        res = child.wait() => {
            res.map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao aguardar {agent_label}: {}",
                    redact_secrets(&err.to_string())
                ))
            })?
        }
    };

    let (stdout_text, out_trunc) = tokio::time::timeout(Duration::from_secs(3), stdout_task)
        .await
        .ok()
        .and_then(Result::ok)
        .unwrap_or_default();
    let (stderr_text, err_trunc) = tokio::time::timeout(Duration::from_secs(3), stderr_task)
        .await
        .ok()
        .and_then(Result::ok)
        .unwrap_or_default();

    let combined_raw = if stderr_text.trim().is_empty() {
        stdout_text
    } else if stdout_text.trim().is_empty() {
        stderr_text
    } else {
        format!("{stdout_text}\n{stderr_text}")
    };
    let mut sanitized = redact_secrets(&combined_raw);
    if out_trunc || err_trunc || sanitized.len() > MAX_COMMAND_OUTPUT_BYTES {
        sanitized = truncate_utf8_bytes(&sanitized, MAX_COMMAND_OUTPUT_BYTES);
    }

    if !status.success() {
        let code = status
            .code()
            .map(|c| c.to_string())
            .unwrap_or_else(|| "sinal".into());
        return Err(DomainError::Unexpected(format!(
            "{agent_label} falhou (código {code}): {}",
            sanitized.trim()
        )));
    }

    Ok(sanitized)
}

/// Executa o agente PC com allowlist estrita, timeout, cancelamento e redação de segredos.
pub async fn run_pc_agent_command(
    binary_path: &Path,
    args: &[&str],
    timeout: Duration,
    cancel: CancellationToken,
) -> AppResult<String> {
    validate_pc_agent_args(args)?;

    let meta = tokio::fs::symlink_metadata(binary_path)
        .await
        .map_err(|_| {
            DomainError::AgentNotInstalled(format!(
                "Agente PC não instalado ou não executável em: {}",
                binary_path.display()
            ))
        })?;
    if meta.file_type().is_symlink() || !meta.is_file() {
        return Err(DomainError::AgentNotInstalled(format!(
            "Binário do agente PC inválido ou é link simbólico: {}",
            binary_path.display()
        )));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = meta.permissions().mode();
        if mode & 0o111 == 0 {
            return Err(DomainError::AgentNotInstalled(format!(
                "Agente PC não possui permissão de execução: {}",
                binary_path.display()
            )));
        }
        if mode & 0o022 != 0 {
            return Err(DomainError::PermissionDenied(
                "Binário do agente PC gravável por grupo/outros; execução bloqueada por segurança."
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
        "Sincronização de PC",
    )
    .await
}

pub(crate) fn slugify_agent_game(name: &str) -> String {
    let mut out = String::new();
    let mut prev_dash = false;
    for ch in name.trim().to_ascii_lowercase().chars() {
        if ch.is_ascii_alphanumeric() {
            out.push(ch);
            prev_dash = false;
        } else if !prev_dash && !out.is_empty() {
            out.push('-');
            prev_dash = true;
        }
    }
    let trimmed = out.trim_matches('-').to_string();
    if trimmed.is_empty() {
        "game".to_string()
    } else {
        trimmed
    }
}

/// Fallback seguro para limpar `games[slug]` em `state.json` e backups de segurança do agente PC.
pub fn clear_pc_sync_state_fallback(state_dir: &Path, game_name: &str, purge_safety: bool) -> bool {
    let slug = slugify_agent_game(game_name);
    let mut changed = false;

    if purge_safety {
        let safety_dir = state_dir.join("safety");
        if let Ok(entries) = fs::read_dir(&safety_dir) {
            let prefix = format!("{slug}-");
            for entry in entries.flatten() {
                let fname = entry.file_name().to_string_lossy().into_owned();
                if fname.starts_with(&prefix) && fname.ends_with(".zip") {
                    let path = entry.path();
                    if let Ok(meta) = fs::symlink_metadata(&path) {
                        if !meta.file_type().is_symlink() && meta.is_file() {
                            if fs::remove_file(&path).is_ok() {
                                changed = true;
                            }
                        }
                    }
                }
            }
        }
    }

    let state_file = state_dir.join("state.json");
    let Ok(meta) = fs::symlink_metadata(&state_file) else {
        return changed;
    };
    if meta.file_type().is_symlink() || !meta.is_file() || meta.len() > MAX_CONFIG_BYTES {
        return changed;
    }
    let Ok(raw) = fs::read_to_string(&state_file) else {
        return changed;
    };
    let Ok(mut val) = serde_json::from_str::<Value>(&raw) else {
        return changed;
    };
    if let Some(games) = val.get_mut("games").and_then(Value::as_object_mut) {
        let now = chrono::Utc::now().to_rfc3339();
        let entry = serde_json::json!({ "last_deleted_at": now });
        games.insert(slug, entry);
        if let Ok(serialized) = serde_json::to_string_pretty(&val) {
            if atomic_write_bytes(&state_file, format!("{serialized}\n").as_bytes(), false).is_ok()
            {
                changed = true;
            }
        }
    }
    changed
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;

    #[test]
    fn inspects_config_with_accessible_and_inaccessible_paths() {
        let dir = tempfile::tempdir().expect("tempdir");
        let existing_save = dir.path().join("elden-ring-saves");
        fs::create_dir_all(&existing_save).unwrap();
        let missing_save = dir.path().join("missing-game-saves");

        let config_path = dir.path().join("config.json");
        let binary_path = dir.path().join("memcard-pc-sync");
        fs::write(&binary_path, "#!/bin/sh\necho ok\n").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&binary_path, fs::Permissions::from_mode(0o755)).unwrap();
        }

        let cfg = serde_json::json!({
            "games": [
                {
                    "name": "Elden Ring",
                    "launcher": "steam",
                    "enabled": true,
                    "wrapped": true,
                    "save_dirs": [existing_save.to_string_lossy()]
                },
                {
                    "name": "Cyberpunk 2077",
                    "launcher": "heroic",
                    "enabled": true,
                    "wrapped": false,
                    "save_dirs": [missing_save.to_string_lossy()]
                }
            ]
        });
        fs::write(&config_path, serde_json::to_string_pretty(&cfg).unwrap()).unwrap();

        let status = inspect_pc_agent(&config_path, dir.path(), &binary_path);
        assert!(status.installed);
        assert!(status.config_exists);
        assert_eq!(status.games.len(), 2);
        assert!(status.games[0].accessible);
        assert_eq!(status.games[0].launcher, "steam");
        assert!(!status.games[1].accessible);
        assert_eq!(status.games[1].launcher, "heroic");
    }

    #[test]
    fn allowlist_rejects_forbidden_arguments() {
        assert!(validate_pc_agent_args(&["--status"]).is_ok());
        assert!(validate_pc_agent_args(&["--scan"]).is_ok());
        assert!(validate_pc_agent_args(&["--scan", "--no-auto-wrap"]).is_ok());
        assert!(validate_pc_agent_args(&["--mode", "sync"]).is_ok());
        assert!(validate_pc_agent_args(&["--mode", "sync", "--no-auto-wrap"]).is_ok());
        assert!(validate_pc_agent_args(&["--install-wrappers"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "Hollow Knight", "--install-wrappers"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "Hollow Knight", "--unwrap"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "", "--install-wrappers"]).is_err());
        assert!(validate_pc_agent_args(&["--game", "-bad", "--unwrap"]).is_err());
        assert!(validate_pc_agent_args(&["--unwrap"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "Hades II", "--mode", "sync"]).is_ok());
        assert!(validate_pc_agent_args(&[
            "--game",
            "Hades II",
            "--mode",
            "sync",
            "--no-auto-wrap"
        ])
        .is_ok());
        assert!(validate_pc_agent_args(&["--game", "Megabonk", "--force-pull"]).is_ok());
        assert!(
            validate_pc_agent_args(&["--game", "Megabonk", "--force-pull", "--no-auto-wrap"])
                .is_ok()
        );

        for bad in [
            &[][..],
            &["--sync"],
            &["--watch"],
            &["--status", "--extra"],
            &["--game", "-bad", "--mode", "sync"],
            &["--game", "Hades\nII", "--mode", "sync"],
            &["--game", "", "--mode", "sync"],
            &["--game", "-bad", "--force-pull"],
            &["--game", "", "--force-pull"],
        ] {
            let err = validate_pc_agent_args(bad).expect_err("forbidden args must fail");
            assert_eq!(err.code(), ErrorCode::ValidationError);
        }
    }

    #[tokio::test]
    async fn missing_binary_returns_agent_not_installed() {
        let dir = tempfile::tempdir().expect("tempdir");
        let missing = dir.path().join("does-not-exist");
        let err = run_pc_agent_command(
            &missing,
            &["--status"],
            Duration::from_secs(5),
            CancellationToken::new(),
        )
        .await
        .expect_err("missing binary must fail");
        assert_eq!(err.code(), ErrorCode::AgentNotInstalled);
    }

    #[tokio::test]
    async fn runs_allowlisted_command_and_redacts_secrets() {
        let dir = tempfile::tempdir().expect("tempdir");
        let script = dir.path().join("fake-agent");
        fs::write(
            &script,
            "#!/bin/sh\necho \"Authorization: Bearer mc_super_secret_token_123\"\n",
        )
        .unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&script, fs::Permissions::from_mode(0o755)).unwrap();
        }

        let output = run_pc_agent_command(
            &script,
            &["--status"],
            Duration::from_secs(5),
            CancellationToken::new(),
        )
        .await
        .expect("script should succeed");
        assert!(!output.contains("mc_super_secret_token_123"));
        assert!(output.contains("[REDACTED]"));
    }

    #[test]
    fn filter_colon_env_strips_appimage_mount_and_venv() {
        let appdir = "/opt/memcard-appdir";
        let venv_bin = Path::new("/repo/.venv/bin");
        let raw = "/tmp/.mount_MemCarpEKHPl/usr/lib:/opt/memcard-appdir/usr/bin:/repo/.venv/bin:/usr/bin:";
        let filtered = filter_colon_env(raw, Some(appdir), Some(venv_bin));
        assert_eq!(filtered.as_deref(), Some("/usr/bin"));

        let only_poison = "/tmp/.mount_MemCarpEKHPl/usr/lib:/opt/memcard-appdir";
        assert_eq!(filter_colon_env(only_poison, Some(appdir), None), None);
    }

    #[tokio::test]
    async fn sanitize_child_env_clears_poisoned_python_env() {
        let python3 = find_host_python3().expect("host python3 should exist");
        let mut cmd = Command::new(python3);
        cmd.arg("-c")
            .arg("import encodings, os; print('ok:' + os.environ.get('PYTHONHOME', '') + ':' + os.environ.get('PYTHONPATH', ''))")
            .env("PYTHONHOME", "/tmp/.mount_Fake/usr/")
            .env("PYTHONPATH", "/tmp/.mount_Fake/usr/share/pyshared/:")
            .env("VIRTUAL_ENV", "/tmp/.mount_Fake/venv")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        sanitize_child_env(&mut cmd);

        let output = cmd.output().await.expect("python3 should run");
        assert!(
            output.status.success(),
            "stderr: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        assert_eq!(String::from_utf8_lossy(&output.stdout).trim(), "ok::");
    }

    #[test]
    fn install_persistent_pc_agent_copies_bundled_script_with_0755() {
        let dir = tempfile::tempdir().expect("tempdir");
        let res_dir = dir.path().join("resources");
        fs::create_dir_all(&res_dir).unwrap();
        let bundled = res_dir.join("pc-save-sync.py");
        fs::write(
            &bundled,
            "#!/usr/bin/env python3\nAGENT_VERSION = \"1.2.7\"\n",
        )
        .unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&bundled, fs::Permissions::from_mode(0o644)).unwrap();
        }
        let target = dir.path().join("bin").join("memcard-pc-sync");
        let msg = install_persistent_pc_agent(&target, Some(&res_dir)).expect("install ok");
        assert!(msg.contains("1.2.7"));
        assert!(is_executable(&target));
        assert_eq!(read_script_agent_version(&target).as_deref(), Some("1.2.7"));
    }

    #[test]
    fn render_watch_unit_contains_execstart_watch() {
        let unit = render_watch_unit(Path::new("/home/deck/.local/bin/memcard-pc-sync"));
        assert!(unit.contains(
            "ExecStart=\"/home/deck/.local/bin/memcard-pc-sync\" --watch\nRestart=on-failure\n"
        ));
        assert!(!unit.contains("\\\n"));
        assert!(unit.contains("Nice=19"));
        assert!(unit.contains("IOSchedulingClass=idle"));
        assert!(unit.contains("CPUQuota=25%"));
        assert!(unit.contains("WantedBy=default.target"));
        assert_eq!(WATCH_UNIT_NAME, "memcard-pc-sync-watch.service");
    }

    #[test]
    fn validate_pc_agent_args_accepts_safe_archive_and_rejects_traversal() {
        assert!(validate_pc_agent_args(&[
            "--game",
            "Megabonk",
            "--force-pull",
            "--archive",
            "Megabonk_20-12-2026_01-48-40.zip",
        ])
        .is_ok());
        assert!(validate_pc_agent_args(&[
            "--game",
            "Megabonk",
            "--force-pull",
            "--archive",
            "Megabonk_20-12-2026_01-48-40.zip",
            "--no-auto-wrap",
        ])
        .is_ok());

        for bad in [
            "../evil.zip",
            "a/b.zip",
            "a\\b.zip",
            "--flag.zip",
            "notazip.txt",
            "bad\nname.zip",
            "",
        ] {
            assert!(
                validate_pc_agent_args(&[
                    "--game",
                    "Megabonk",
                    "--force-pull",
                    "--archive",
                    bad,
                    "--no-auto-wrap",
                ])
                .is_err(),
                "expected archive {bad:?} to be rejected"
            );
        }
    }

    #[tokio::test]
    async fn run_pc_agent_resolved_auto_upgrades_outdated_persistent_binary() {
        let dir = tempfile::tempdir().expect("tempdir");
        let res_dir = dir.path().join("resources");
        fs::create_dir_all(&res_dir).unwrap();
        let bundled = res_dir.join("pc-save-sync.py");
        fs::write(
            &bundled,
            "#!/usr/bin/env python3\nAGENT_VERSION = \"1.2.8\"\nprint('upgraded-ok')\n",
        )
        .unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&bundled, fs::Permissions::from_mode(0o644)).unwrap();
        }

        let target = dir.path().join("memcard-pc-sync");
        fs::write(
            &target,
            "#!/usr/bin/env python3\nAGENT_VERSION = \"1.2.7\"\nprint('old')\n",
        )
        .unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&target, fs::Permissions::from_mode(0o755)).unwrap();
        }

        let out = run_pc_agent_resolved(
            &target,
            Some(&res_dir),
            &["--status"],
            Duration::from_secs(5),
            CancellationToken::new(),
        )
        .await
        .expect("auto-upgrade should succeed");
        assert!(out.contains("upgraded-ok"));
        assert_eq!(read_script_agent_version(&target).as_deref(), Some("1.2.8"));
    }

    #[test]
    fn allows_purge_and_clear_state_args_and_fallback_cleans_state() {
        assert!(validate_pc_agent_args(&["--game", "Hades", "--purge-local"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "Hades", "--clear-sync-state"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "-bad", "--purge-local"]).is_err());

        let dir = tempfile::tempdir().expect("tempdir");
        let state_dir = dir.path();
        fs::create_dir_all(state_dir.join("safety")).unwrap();
        let safety_zip = state_dir.join("safety/hades-20261220.zip");
        fs::write(&safety_zip, b"zip").unwrap();
        fs::write(
            state_dir.join("state.json"),
            r#"{"games":{"hades":{"last_synced_hash":"abc"}}}"#,
        )
        .unwrap();

        assert!(clear_pc_sync_state_fallback(state_dir, "Hades", true));
        assert!(!safety_zip.exists());
        let val: Value =
            serde_json::from_str(&fs::read_to_string(state_dir.join("state.json")).unwrap())
                .unwrap();
        assert!(val["games"]["hades"].get("last_synced_hash").is_none());
        assert!(val["games"]["hades"].get("last_deleted_at").is_some());
    }
}
