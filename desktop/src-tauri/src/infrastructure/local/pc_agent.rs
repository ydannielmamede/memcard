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

pub fn managed_agents_dir() -> PathBuf {
    let base = std::env::var_os("XDG_DATA_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local/share"));
    base.join("memcard-desktop/agents")
}

pub fn default_pc_agent_binary_path() -> PathBuf {
    managed_agents_dir().join("memcard-pc-sync")
}

/// Silently reconciles bundled agent scripts and helper tools into `~/.local/share/memcard-desktop/`
/// comparing SHA-256 (always aligning to this AppImage build). Never touches `~/.local/bin/` symlinks.
pub fn reconcile_managed_agents_and_tools(resource_dir: Option<&Path>) -> Vec<String> {
    let mut updated = Vec::new();
    let agents_dir = managed_agents_dir();
    let pairs: [(&str, Option<PathBuf>); 2] = [
        ("memcard-pc-sync", find_bundled_pc_agent_script(resource_dir)),
        (
            "memcard-switch-sync",
            crate::infrastructure::local::switch_agent::find_bundled_switch_agent_script(
                resource_dir,
            ),
        ),
    ];
    for (bin_name, src_opt) in pairs {
        let Some(src) = src_opt else { continue };
        let Ok(bytes) = fs::read(&src) else { continue };
        let dst = agents_dir.join(bin_name);
        if let Ok(dst_meta) = fs::symlink_metadata(&dst) {
            if dst_meta.file_type().is_symlink() {
                continue;
            }
        }
        if install_save_set_support(&dst).is_err() {
            continue;
        }
        let src_sha =
            crate::infrastructure::local::tools_manager::file_sha256_hex(&src).ok();
        let dst_sha = if dst.is_file() {
            crate::infrastructure::local::tools_manager::file_sha256_hex(&dst).ok()
        } else {
            None
        };
        if src_sha.is_some() && src_sha == dst_sha && is_executable(&dst) {
            continue;
        }
        if atomic_write_bytes(&dst, &bytes, false).is_ok() {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = fs::set_permissions(&dst, fs::Permissions::from_mode(0o755));
            }
            updated.push(bin_name.to_string());
        }
    }
    let synced_tools =
        crate::infrastructure::local::tools_manager::sync_bundled_tools_to_managed(resource_dir);
    updated.extend(synced_tools);
    updated
}

/// Sends a sanitized native desktop notification on Linux (`gdbus` -> `notify-send`).
pub fn send_native_notification(title: &str, body: &str, critical: bool) -> bool {
    let urgency_byte = if critical { "2" } else { "1" };
    let urgency_str = if critical { "critical" } else { "normal" };
    if let Some(gdbus) = find_in_path("gdbus") {
        let mut cmd = std::process::Command::new(gdbus);
        cmd.args([
            "call",
            "--session",
            "--dest",
            "org.freedesktop.Notifications",
            "--object-path",
            "/org/freedesktop/Notifications",
            "--method",
            "org.freedesktop.Notifications.Notify",
            "MemCard",
            "0",
            if critical { "dialog-warning" } else { "emblem-default" },
            title,
            body,
            "[]",
            &format!("{{'urgency': <byte {urgency_byte}>}}"),
            "5000",
        ])
        .env_remove("LD_PRELOAD")
        .env_remove("LD_LIBRARY_PATH")
        .env_remove("APPIMAGE")
        .env_remove("APPDIR")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
        if cmd.status().map(|s| s.success()).unwrap_or(false) {
            return true;
        }
    }
    if let Some(ns) = find_in_path("notify-send") {
        let mut cmd = std::process::Command::new(ns);
        cmd.args(["-a", "MemCard", "-u", urgency_str, "-t", "5000", "--", title, body])
            .env_remove("LD_PRELOAD")
            .env_remove("LD_LIBRARY_PATH")
            .env_remove("APPIMAGE")
            .env_remove("APPDIR")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if cmd.status().map(|s| s.success()).unwrap_or(false) {
            return true;
        }
    }
    false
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
        // Always inject persistent managed paths (~/.local/share/memcard-desktop/tools/*),
        // never ephemeral /tmp/.mount_* paths from an AppImage mount.
        let resolved =
            crate::infrastructure::local::tools_manager::resolve_persistent_tool(
                tool_name,
                resource_dir,
            );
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
            if matches!(trimmed.as_str(), "steam" | "steamwebhelper") {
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

/// Instala o adaptador junto ao executável. Python resolve o pacote a partir do script.
pub(crate) fn install_save_set_support(binary: &Path) -> AppResult<()> {
    let parent = binary.parent().ok_or_else(|| {
        DomainError::Unexpected("Destino do agente inválido.".into())
    })?;
    let dir = parent.join("memcard_sets");
    if dir.is_symlink() {
        return Err(DomainError::PermissionDenied("Pasta do adaptador é um link.".into()));
    }
    fs::create_dir_all(&dir).map_err(|e| DomainError::Unexpected(e.to_string()))?;
    macro_rules! module {
        ($name:literal) => {
            ($name, include_bytes!(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../panel/saves/client_scripts/memcard_sets/",
                $name
            )).as_slice())
        };
    }
    for (name, bytes) in [
        module!("__init__.py"),
        module!("contract.py"),
        module!("linux.py"),
        module!("agent.py"),
        module!("resolution.py"),
        module!("probe.py"),
    ] {
        let file = dir.join(name);
        if file.is_symlink() || (file.exists() && !file.is_file()) {
            return Err(DomainError::PermissionDenied("Destino do adaptador inválido.".into()));
        }
        if fs::read(&file).ok().as_deref() != Some(bytes) {
            atomic_write_bytes(&file, bytes, false)?;
        }
    }
    Ok(())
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
    install_save_set_support(binary_path)?;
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

fn read_agent_state_summary(
    state_dir: &Path,
) -> (
    Option<String>,
    usize,
    Option<String>,
    Option<String>,
    Vec<crate::domain::models::AutoSyncEventDto>,
) {
    let status_file = state_dir.join("status.json");
    let mut last_sync_at: Option<String> = None;
    let mut pending_count: usize = 0;
    let mut last_error: Option<String> = None;
    let mut active_game: Option<String> = None;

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
                    active_game = val
                        .get("active_game")
                        .and_then(Value::as_str)
                        .filter(|s| !s.trim().is_empty())
                        .map(str::to_string);
                }
            }
        }
    }

    let mut recent_events: Vec<crate::domain::models::AutoSyncEventDto> = Vec::new();
    let events_file = state_dir.join("events.jsonl");
    if let Ok(meta) = fs::metadata(&events_file) {
        if meta.is_file() && meta.len() <= 1024 * 1024 {
            if let Ok(raw) = fs::read_to_string(&events_file) {
                let parsed: Vec<crate::domain::models::AutoSyncEventDto> = raw
                    .lines()
                    .filter(|l| !l.trim().is_empty())
                    .filter_map(|line| {
                        let v: Value = serde_json::from_str(line).ok()?;
                        Some(crate::domain::models::AutoSyncEventDto {
                            ts: v.get("ts").and_then(Value::as_str).unwrap_or("").to_string(),
                            game: v.get("game").and_then(Value::as_str).unwrap_or("").to_string(),
                            phase: v.get("phase").and_then(Value::as_str).unwrap_or("").to_string(),
                            status: v.get("status").and_then(Value::as_str).unwrap_or("ok").to_string(),
                            origin: v.get("origin").and_then(Value::as_str).unwrap_or("wrapper").to_string(),
                            message: redact_secrets(v.get("message").and_then(Value::as_str).unwrap_or("")),
                            duration_ms: v.get("duration_ms").and_then(Value::as_u64).unwrap_or(0),
                            bytes_transferred: v.get("bytes_transferred").and_then(Value::as_u64).unwrap_or(0),
                            last_error: redact_secrets(v.get("last_error").and_then(Value::as_str).unwrap_or("")),
                        })
                    })
                    .collect();
                let start = parsed.len().saturating_sub(20);
                recent_events = parsed.into_iter().skip(start).rev().collect();
            }
        }
    }

    (last_sync_at, pending_count, last_error, active_game, recent_events)
}

pub fn append_auto_sync_event(
    state_dir: &Path,
    game: &str,
    phase: &str,
    status: &str,
    origin: &str,
    message: &str,
    duration_ms: u64,
) {
    let _ = fs::create_dir_all(state_dir);
    let now = chrono::Utc::now().to_rfc3339();
    let event = serde_json::json!({
        "ts": now,
        "game": game,
        "phase": phase,
        "status": status,
        "origin": origin,
        "message": message,
        "duration_ms": duration_ms,
        "bytes_transferred": 0,
        "last_error": if status == "error" { message } else { "" },
    });
    let events_path = state_dir.join("events.jsonl");
    let mut lines: Vec<String> = fs::read_to_string(&events_path)
        .unwrap_or_default()
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(str::to_string)
        .collect();
    lines.push(event.to_string());
    if lines.len() > 100 {
        let drop_n = lines.len() - 100;
        lines.drain(0..drop_n);
    }
    let body = format!("{}\n", lines.join("\n"));
    let _ = atomic_write_bytes(&events_path, body.as_bytes(), false);
}

fn extract_game_path(item: &serde_json::Map<String, Value>) -> Option<String> {
    for key in ["save_dirs", "custom_save_paths"] {
        if let Some(arr) = item.get(key).and_then(Value::as_array) {
            if let Some(first) = arr
                .iter()
                .filter_map(Value::as_str)
                .map(str::trim)
                .find(|s| !s.is_empty())
            {
                return Some(first.to_string());
            }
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

fn dir_or_file_has_real_file(raw_path: &str) -> bool {
    let p = expand_tilde(raw_path);
    let Ok(meta) = fs::symlink_metadata(&p) else {
        return false;
    };
    if meta.file_type().is_symlink() {
        return false;
    }
    if meta.is_file() {
        return meta.len() > 0;
    }
    if meta.is_dir() {
        let mut stack = vec![(p, 0usize)];
        while let Some((dir, depth)) = stack.pop() {
            let Ok(entries) = fs::read_dir(&dir) else {
                continue;
            };
            for entry in entries.flatten() {
                let child = entry.path();
                let Ok(cm) = fs::symlink_metadata(&child) else {
                    continue;
                };
                if cm.file_type().is_symlink() {
                    continue;
                }
                if cm.is_file() && cm.len() > 0 {
                    return true;
                }
                if cm.is_dir() && depth < 4 {
                    stack.push((child, depth + 1));
                }
            }
        }
    }
    false
}

/// Hidrata `save_dirs` e `custom_save_paths` para jogos Non-Steam cujo save fica dentro
/// da pasta de instalação (mapeados via `<root>/steamapps/common/...` ou `<base>/...` no manifesto Ludusavi).
pub fn hydrate_install_dir_save_paths_in_config_with_manifest(
    config_path: &Path,
    manifest_path: Option<&Path>,
) -> AppResult<usize> {
    if !config_path.is_file() {
        return Ok(0);
    }
    let meta = fs::metadata(config_path).map_err(|e| {
        DomainError::Unexpected(format!(
            "Falha ao inspecionar config do agente PC ({}): {e}",
            config_path.display()
        ))
    })?;
    if meta.len() > MAX_CONFIG_BYTES {
        return Ok(0);
    }
    let raw = fs::read_to_string(config_path).map_err(|e| {
        DomainError::Unexpected(format!(
            "Falha ao ler config do agente PC ({}): {e}",
            config_path.display()
        ))
    })?;
    let mut doc: Value = serde_json::from_str(&raw).map_err(|e| {
        DomainError::Validation(format!("Configuração PC Sync inválida: {e}"))
    })?;
    let Some(games) = doc.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(0);
    };

    let mut target_indices: Vec<usize> = Vec::new();
    let mut queries: Vec<(String, String)> = Vec::new();

    for (idx, val) in games.iter().enumerate() {
        let Some(obj) = val.as_object() else {
            continue;
        };
        let name = obj
            .get("name")
            .and_then(Value::as_str)
            .map(str::trim)
            .unwrap_or("");
        let exe_path = obj
            .get("exe_path")
            .and_then(Value::as_str)
            .map(str::trim)
            .unwrap_or("");
        if name.is_empty() || exe_path.is_empty() || !expand_tilde(exe_path).is_file() {
            continue;
        }
        let has_existing_save_path = ["save_dirs", "custom_save_paths"].iter().any(|k| {
            obj.get(*k)
                .and_then(Value::as_array)
                .is_some_and(|arr| {
                    arr.iter()
                        .filter_map(Value::as_str)
                        .map(str::trim)
                        .any(|s| !s.is_empty() && expand_tilde(s).exists())
                })
        });
        if has_existing_save_path {
            continue;
        }
        target_indices.push(idx);
        queries.push((name.to_string(), exe_path.to_string()));
    }

    if queries.is_empty() {
        return Ok(0);
    }

    let resolved_batch = match manifest_path {
        Some(mp) => crate::infrastructure::local::ludusavi_manifest::resolve_install_dir_save_paths_batch_in_manifest(
            mp,
            &queries,
            true,
        ),
        None => crate::infrastructure::local::ludusavi_manifest::resolve_install_dir_save_paths_batch(
            &queries,
            true,
        ),
    };

    let mut hydrated = 0usize;
    for (qi, found_paths) in resolved_batch.into_iter().enumerate() {
        if found_paths.is_empty() {
            continue;
        }
        let g_idx = target_indices[qi];
        let Some(obj) = games[g_idx].as_object_mut() else {
            continue;
        };
        let mut changed = false;
        for key in ["save_dirs", "custom_save_paths"] {
            let mut list: Vec<String> = obj
                .get(key)
                .and_then(Value::as_array)
                .map(|arr| {
                    arr.iter()
                        .filter_map(Value::as_str)
                        .map(str::trim)
                        .filter(|s| !s.is_empty())
                        .map(str::to_string)
                        .collect()
                })
                .unwrap_or_default();
            for fp in &found_paths {
                if !list.iter().any(|x| x == fp) {
                    list.push(fp.clone());
                    changed = true;
                }
            }
            obj.insert(
                key.to_string(),
                Value::Array(list.into_iter().map(Value::String).collect()),
            );
        }
        let has_real_file = found_paths.iter().any(|p| dir_or_file_has_real_file(p));
        if has_real_file && obj.get("pre_registered").and_then(Value::as_bool) == Some(true) {
            obj.insert("pre_registered".to_string(), Value::Bool(false));
            changed = true;
        }
        if changed {
            hydrated += 1;
        }
    }

    if hydrated > 0 {
        let serialized = serde_json::to_string_pretty(&doc).map_err(|e| {
            DomainError::Unexpected(format!("Falha ao serializar config do agente PC: {e}"))
        })?;
        atomic_write_bytes(config_path, format!("{serialized}\n").as_bytes(), false)?;
    }

    Ok(hydrated)
}

pub fn hydrate_install_dir_save_paths_in_config(config_path: &Path) -> AppResult<usize> {
    hydrate_install_dir_save_paths_in_config_with_manifest(config_path, None)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SteamWrapperProbe {
    pub heroic_runner: Option<String>,
    pub is_non_steam: bool,
    pub active: bool,
    pub matched: bool,
    pub target_label: String,
    pub stale_path: bool,
}

fn read_vdf_cstr(data: &[u8], offset: &mut usize) -> Option<String> {
    let end = data[*offset..].iter().position(|&b| b == 0)?;
    let s = String::from_utf8_lossy(&data[*offset..*offset + end]).into_owned();
    *offset += end + 1;
    Some(s)
}

fn skip_vdf_object(data: &[u8], offset: &mut usize, depth: usize) -> Option<()> {
    if depth > 32 {
        return None;
    }
    while *offset < data.len() {
        let kind = data[*offset];
        *offset += 1;
        if kind == 8 {
            return Some(());
        }
        let _key = read_vdf_cstr(data, offset)?;
        match kind {
            0 => skip_vdf_object(data, offset, depth + 1)?,
            1 => {
                let _val = read_vdf_cstr(data, offset)?;
            }
            2 | 3 | 4 | 6 => {
                if *offset + 4 > data.len() {
                    return None;
                }
                *offset += 4;
            }
            5 => {
                let mut found = false;
                while *offset + 1 < data.len() {
                    if data[*offset] == 0 && data[*offset + 1] == 0 {
                        *offset += 2;
                        found = true;
                        break;
                    }
                    *offset += 2;
                }
                if !found {
                    return None;
                }
            }
            7 => {
                if *offset + 8 > data.len() {
                    return None;
                }
                *offset += 8;
            }
            _ => return None,
        }
    }
    None
}

/// Lê `shortcuts.vdf` binário da Steam e retorna `app_id (u32) -> LaunchOptions` por entrada.
pub fn parse_shortcuts_vdf_launch_options(bytes: &[u8]) -> std::collections::HashMap<String, String> {
    let mut map = std::collections::HashMap::new();
    if bytes.is_empty() || bytes[0] != 0 {
        return map;
    }
    let mut offset = 1usize;
    if read_vdf_cstr(bytes, &mut offset).is_none() {
        return map;
    }
    while offset < bytes.len() {
        let kind = bytes[offset];
        offset += 1;
        if kind == 8 {
            break;
        }
        if read_vdf_cstr(bytes, &mut offset).is_none() {
            break;
        }
        if kind != 0 {
            // Unexpected non-object under root
            break;
        }
        let mut app_id: Option<String> = None;
        let mut launch_options = String::new();
        let mut ok = true;
        while offset < bytes.len() {
            let ekind = bytes[offset];
            offset += 1;
            if ekind == 8 {
                break;
            }
            let Some(ekey) = read_vdf_cstr(bytes, &mut offset) else {
                ok = false;
                break;
            };
            match ekind {
                0 => {
                    if skip_vdf_object(bytes, &mut offset, 1).is_none() {
                        ok = false;
                        break;
                    }
                }
                1 => {
                    let Some(val) = read_vdf_cstr(bytes, &mut offset) else {
                        ok = false;
                        break;
                    };
                    if ekey.eq_ignore_ascii_case("launchoptions") {
                        launch_options = val;
                    }
                }
                2 | 3 | 4 | 6 => {
                    if offset + 4 > bytes.len() {
                        ok = false;
                        break;
                    }
                    if ekind == 2 && ekey.eq_ignore_ascii_case("appid") {
                        let raw = u32::from_le_bytes([
                            bytes[offset],
                            bytes[offset + 1],
                            bytes[offset + 2],
                            bytes[offset + 3],
                        ]);
                        app_id = Some(raw.to_string());
                    }
                    offset += 4;
                }
                5 => {
                    let mut found = false;
                    while offset + 1 < bytes.len() {
                        if bytes[offset] == 0 && bytes[offset + 1] == 0 {
                            offset += 2;
                            found = true;
                            break;
                        }
                        offset += 2;
                    }
                    if !found {
                        ok = false;
                        break;
                    }
                }
                7 => {
                    if offset + 8 > bytes.len() {
                        ok = false;
                        break;
                    }
                    offset += 8;
                }
                _ => {
                    ok = false;
                    break;
                }
            }
        }
        if !ok {
            break;
        }
        if let Some(id) = app_id {
            map.insert(id, launch_options);
        }
    }
    map
}

fn read_text_vdf_quoted(bytes: &[u8], i: &mut usize) -> Option<String> {
    if *i >= bytes.len() || bytes[*i] != b'"' {
        return None;
    }
    *i += 1;
    let mut out = Vec::new();
    while *i < bytes.len() {
        let ch = bytes[*i];
        *i += 1;
        if ch == b'\\' && *i < bytes.len() {
            out.push(bytes[*i]);
            *i += 1;
        } else if ch == b'"' {
            return Some(String::from_utf8_lossy(&out).into_owned());
        } else {
            out.push(ch);
        }
    }
    None
}

pub(crate) fn skip_text_vdf_ws(bytes: &[u8], i: &mut usize) {
    while *i < bytes.len() && matches!(bytes[*i], b' ' | b'\t' | b'\r' | b'\n') {
        *i += 1;
    }
}

pub(crate) fn find_matching_text_vdf_brace(bytes: &[u8], open_brace_pos: usize) -> Option<usize> {
    if open_brace_pos >= bytes.len() || bytes[open_brace_pos] != b'{' {
        return None;
    }
    let mut i = open_brace_pos + 1;
    let mut depth = 1usize;
    while i < bytes.len() && depth > 0 {
        match bytes[i] {
            b'"' => {
                let _ = read_text_vdf_quoted(bytes, &mut i)?;
            }
            b'{' => {
                depth += 1;
                i += 1;
            }
            b'}' => {
                depth -= 1;
                if depth == 0 {
                    return Some(i);
                }
                i += 1;
            }
            _ => {
                i += 1;
            }
        }
    }
    None
}

pub(crate) fn iter_text_vdf_children(
    bytes: &[u8],
    start: usize,
    end: usize,
) -> Vec<(bool, String, usize, usize)> {
    // (is_block, key, val_or_body_start, val_or_body_end)
    let mut out = Vec::new();
    let mut i = start;
    skip_text_vdf_ws(bytes, &mut i);
    while i < end {
        if bytes[i] == b'}' {
            break;
        }
        if bytes[i] != b'"' {
            i += 1;
            continue;
        }
        let Some(key) = read_text_vdf_quoted(bytes, &mut i) else {
            break;
        };
        skip_text_vdf_ws(bytes, &mut i);
        if i >= end {
            break;
        }
        if bytes[i] == b'"' {
            let val_start = i + 1;
            if read_text_vdf_quoted(bytes, &mut i).is_none() {
                break;
            }
            let val_end = i.saturating_sub(1);
            out.push((false, key, val_start, val_end));
            skip_text_vdf_ws(bytes, &mut i);
        } else if bytes[i] == b'{' {
            let Some(close_pos) = find_matching_text_vdf_brace(bytes, i) else {
                break;
            };
            if close_pos > end {
                break;
            }
            out.push((true, key, i + 1, close_pos));
            i = close_pos + 1;
            skip_text_vdf_ws(bytes, &mut i);
        } else {
            i += 1;
            skip_text_vdf_ws(bytes, &mut i);
        }
    }
    out
}

pub(crate) fn find_text_vdf_child_block(
    bytes: &[u8],
    start: usize,
    end: usize,
    target_key: &str,
) -> Option<(usize, usize)> {
    iter_text_vdf_children(bytes, start, end)
        .into_iter()
        .find(|(is_block, key, _, _)| *is_block && key.eq_ignore_ascii_case(target_key))
        .map(|(_, _, s, e)| (s, e))
}

fn read_text_vdf_block_launch_options(bytes: &[u8], start: usize, end: usize) -> String {
    let mut launch_options = String::new();
    for (is_block, key, s, e) in iter_text_vdf_children(bytes, start, end) {
        if !is_block && key.eq_ignore_ascii_case("launchoptions") {
            let mut j = s.saturating_sub(1);
            if let Some(val) = read_text_vdf_quoted(bytes, &mut j) {
                launch_options = val;
            } else {
                launch_options = String::from_utf8_lossy(&bytes[s..e]).into_owned();
            }
        }
    }
    launch_options
}

/// Extrai `LaunchOptions` no nível raiz do bloco `"<app_id>" { ... }` em `localconfig.vdf`.
/// Prioriza o caminho canônico `UserLocalConfigStore -> Software -> Valve -> Steam -> apps -> <app_id>`.
/// Retorna `None` se o bloco do jogo não existir, ou `Some("")` se existir sem `LaunchOptions` na raiz.
pub fn extract_localconfig_launch_options(text: &str, app_id: &str) -> Option<String> {
    let bytes = text.as_bytes();
    let len = bytes.len();

    // 1. Canonical path: UserLocalConfigStore -> Software -> Valve -> Steam -> apps -> <app_id>
    if let Some(store) = find_text_vdf_child_block(bytes, 0, len, "UserLocalConfigStore") {
        let mut cur = Some(store);
        for part in ["Software", "Valve", "Steam", "apps"] {
            cur = cur.and_then(|(s, e)| find_text_vdf_child_block(bytes, s, e, part));
        }
        if let Some((s, e)) =
            cur.and_then(|(s, e)| find_text_vdf_child_block(bytes, s, e, app_id))
        {
            return Some(read_text_vdf_block_launch_options(bytes, s, e));
        }
    }

    // 2. Fallback: top-level "apps" -> <app_id>
    if let Some((as_, ae)) = find_text_vdf_child_block(bytes, 0, len, "apps") {
        if let Some((s, e)) = find_text_vdf_child_block(bytes, as_, ae, app_id) {
            return Some(read_text_vdf_block_launch_options(bytes, s, e));
        }
    }

    // 3. Fallback: scan all "<app_id>" { ... } blocks, preferring one with non-empty LaunchOptions.
    let needle = format!("\"{app_id}\"");
    let mut search_from = 0usize;
    let mut first_found: Option<String> = None;
    while let Some(rel) = text[search_from..].find(&needle) {
        let start = search_from + rel;
        search_from = start + needle.len();
        let mut i = start + needle.len();
        skip_text_vdf_ws(bytes, &mut i);
        if i >= len || bytes[i] != b'{' {
            continue;
        }
        let Some(close_pos) = find_matching_text_vdf_brace(bytes, i) else {
            continue;
        };
        let lo = read_text_vdf_block_launch_options(bytes, i + 1, close_pos);
        if !lo.is_empty() {
            return Some(lo);
        }
        if first_found.is_none() {
            first_found = Some(lo);
        }
    }
    first_found
}

/// Retorna todos os arquivos `shortcuts.vdf` e `localconfig.vdf` descobertos na Steam local.
pub fn discover_all_steam_vdf_paths() -> Vec<PathBuf> {
    let mut out = discover_steam_vdf_files("shortcuts.vdf", None);
    for p in discover_steam_vdf_files("localconfig.vdf", None) {
        if !out.contains(&p) {
            out.push(p);
        }
    }
    out
}

pub(crate) fn discover_steam_vdf_files(file_name: &str, extra_path: Option<&str>) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let mut seen = std::collections::HashSet::new();
    let mut push_unique = |p: PathBuf| {
        if !p.is_file() {
            return;
        }
        let key = fs::canonicalize(&p)
            .unwrap_or_else(|_| p.clone())
            .to_string_lossy()
            .into_owned();
        if seen.insert(key) {
            out.push(p);
        }
    };
    if let Some(raw) = extra_path.map(str::trim).filter(|s| !s.is_empty()) {
        push_unique(expand_tilde(raw));
    }
    let home = home_dir();
    let steam_roots = [
        home.join(".local/share/Steam"),
        home.join(".steam/steam"),
        home.join(".var/app/com.valvesoftware.Steam/.local/share/Steam"),
    ];
    for root in steam_roots {
        let userdata = root.join("userdata");
        let Ok(entries) = fs::read_dir(&userdata) else {
            continue;
        };
        for entry in entries.flatten() {
            push_unique(entry.path().join("config").join(file_name));
        }
    }
    out
}

pub fn probe_steam_game_wrapper_in_files(
    app_ids: &[String],
    config_is_non_steam: bool,
    shortcuts_files: &[PathBuf],
    localconfig_files: &[PathBuf],
) -> Option<SteamWrapperProbe> {
    let clean_ids: Vec<&str> = app_ids
        .iter()
        .map(|s| s.trim())
        .filter(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()))
        .collect();
    if clean_ids.is_empty() {
        return None;
    }

    let mut shortcut_runner = None;
    let mut sc_matched_any = false;
    let mut sc_all_active = true;
    let mut sc_stale = false;
    for sc_path in shortcuts_files {
        let Ok(bytes) = fs::read(sc_path) else {
            continue;
        };
        let entries = parse_shortcuts_vdf_launch_options(&bytes);
        for aid in &clean_ids {
            if let Some(lo) = entries.get(*aid) {
                sc_matched_any = true;
                if let Some((runner, _)) = super::heroic::shortcut_identity(lo) {
                    shortcut_runner = Some(runner.to_owned());
                }
                if lo.contains("/.mount_") {
                    sc_stale = true;
                    sc_all_active = false;
                } else if !lo.contains("memcard-pc-sync") {
                    sc_all_active = false;
                }
            }
        }
    }
    if sc_matched_any {
        return Some(SteamWrapperProbe {
            heroic_runner: shortcut_runner,
            is_non_steam: true,
            active: sc_all_active,
            matched: true,
            target_label: "shortcuts.vdf (Non-Steam)".to_string(),
            stale_path: sc_stale,
        });
    }
    if config_is_non_steam && !shortcuts_files.is_empty() {
        return Some(SteamWrapperProbe {
            heroic_runner: None,
            is_non_steam: true,
            active: false,
            matched: false,
            target_label: "shortcuts.vdf (Non-Steam)".to_string(),
            stale_path: false,
        });
    }

    let mut lc_matched_any = false;
    let mut lc_all_active = true;
    let mut lc_stale = false;
    for lc_path in localconfig_files {
        let Ok(text) = fs::read_to_string(lc_path) else {
            continue;
        };
        for aid in &clean_ids {
            if let Some(lo) = extract_localconfig_launch_options(&text, aid) {
                lc_matched_any = true;
                if lo.contains("/.mount_") {
                    lc_stale = true;
                    lc_all_active = false;
                } else if !lo.contains("memcard-pc-sync") {
                    lc_all_active = false;
                }
            }
        }
    }
    if lc_matched_any {
        return Some(SteamWrapperProbe {
            heroic_runner: None,
            is_non_steam: false,
            active: lc_all_active,
            matched: true,
            target_label: "localconfig.vdf (Steam nativo)".to_string(),
            stale_path: lc_stale,
        });
    }

    None
}

pub fn probe_steam_game_wrapper(
    app_ids: &[String],
    config_is_non_steam: bool,
    shortcuts_vdf_path: &str,
) -> Option<SteamWrapperProbe> {
    let sc_files = discover_steam_vdf_files("shortcuts.vdf", Some(shortcuts_vdf_path));
    let lc_files = discover_steam_vdf_files("localconfig.vdf", None);
    probe_steam_game_wrapper_in_files(app_ids, config_is_non_steam, &sc_files, &lc_files)
}

const GENERIC_EXECUTABLE_NAMES: &[&str] = &[
    "flatpak",
    "retroarch",
    "sh",
    "bash",
    "python3",
    "env",
    "memcard-pc-sync",
    "memcard-switch-sync",
];

fn normalize_exe_path_for_dedup(raw: &str) -> Option<String> {
    let trimmed = raw.trim().trim_matches('"').trim();
    if trimmed.is_empty() {
        return None;
    }
    let lower = trimmed.replace('\\', "/").to_ascii_lowercase();
    let base = Path::new(&lower)
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("");
    if GENERIC_EXECUTABLE_NAMES.contains(&base) {
        return None;
    }
    Some(lower)
}

fn collect_numeric_app_ids(obj: &serde_json::Map<String, Value>) -> Vec<String> {
    // Heroic uses numeric GOG product IDs that can collide with Steam AppIDs.
    if obj.get("launcher").and_then(Value::as_str) == Some("heroic") {
        return Vec::new();
    }
    let mut ids = Vec::new();
    if let Some(id) = obj.get("app_id").and_then(Value::as_str).map(str::trim) {
        if !id.is_empty() && id != "0" && id.bytes().all(|b| b.is_ascii_digit()) {
            ids.push(id.to_string());
        }
    }
    if let Some(arr) = obj.get("app_ids").and_then(Value::as_array) {
        for item in arr {
            if let Some(s) = item.as_str().map(str::trim) {
                if !s.is_empty()
                    && s != "0"
                    && s.bytes().all(|b| b.is_ascii_digit())
                    && !ids.iter().any(|x| x == s)
                {
                    ids.push(s.to_string());
                }
            }
        }
    }
    ids
}

fn find_game_index_by_name(games: &[Value], game_name: &str) -> Option<usize> {
    let target = game_name.trim();
    if target.is_empty() {
        return None;
    }
    if let Some(idx) = games.iter().position(|g| {
        g.get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| n.trim().eq_ignore_ascii_case(target))
    }) {
        return Some(idx);
    }
    let target_key = crate::domain::game_name::canonical_game_key(target);
    if target_key.is_empty() {
        return None;
    }
    games.iter().position(|g| {
        g.get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| crate::domain::game_name::canonical_game_key(n) == target_key)
    })
}

fn game_value_score(val: &Value, orig_idx: usize) -> (i64, std::cmp::Reverse<usize>, std::cmp::Reverse<usize>) {
    let Some(obj) = val.as_object() else {
        return (i64::MIN, std::cmp::Reverse(usize::MAX), std::cmp::Reverse(orig_idx));
    };
    let name = obj
        .get("name")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("");
    let mut score = 0i64;
    if !name.is_empty() && !crate::domain::game_name::has_release_noise(name) {
        score += 1000;
    }
    if !obj.get("pre_registered").and_then(Value::as_bool).unwrap_or(false) {
        score += 200;
    }
    let save_dirs: Vec<&str> = obj
        .get("save_dirs")
        .and_then(Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(Value::as_str)
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .collect()
        })
        .unwrap_or_default();
    if save_dirs.iter().any(|p| expand_tilde(p).exists()) {
        score += 150;
    } else if !save_dirs.is_empty() {
        score += 80;
    }
    if obj.get("wrapped").and_then(Value::as_bool).unwrap_or(false) {
        score += 40;
    }
    let launcher = obj
        .get("launcher")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    let app_id = obj
        .get("app_id")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("");
    if launcher == "steam" && !app_id.is_empty() {
        score += 20;
    }
    (score, std::cmp::Reverse(name.len()), std::cmp::Reverse(orig_idx))
}

fn merge_string_array_field(
    dst: &mut serde_json::Map<String, Value>,
    sources: &[&serde_json::Map<String, Value>],
    key: &str,
    case_insensitive: bool,
) {
    let mut out: Vec<String> = Vec::new();
    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
    for src in sources {
        if let Some(arr) = src.get(key).and_then(Value::as_array) {
            for item in arr {
                if let Some(s) = item.as_str().map(str::trim).filter(|s| !s.is_empty()) {
                    let k = if case_insensitive {
                        s.to_ascii_lowercase()
                    } else {
                        s.to_string()
                    };
                    if seen.insert(k) {
                        out.push(s.to_string());
                    }
                }
            }
        }
    }
    if !out.is_empty() || dst.contains_key(key) {
        dst.insert(key.to_string(), Value::Array(out.into_iter().map(Value::String).collect()));
    }
}

fn merge_optional_str_field(
    dst: &mut serde_json::Map<String, Value>,
    sources: &[&serde_json::Map<String, Value>],
    key: &str,
    prefer_existing_path: bool,
) {
    if prefer_existing_path {
        if let Some(cur) = dst.get(key).and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
            if expand_tilde(cur).exists() {
                return;
            }
        }
        for src in sources {
            if let Some(cand) = src.get(key).and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
                if expand_tilde(cand).exists() {
                    dst.insert(key.to_string(), Value::String(cand.to_string()));
                    return;
                }
            }
        }
    }
    let cur_empty = dst
        .get(key)
        .and_then(Value::as_str)
        .map(str::trim)
        .is_none_or(|s| s.is_empty());
    if !cur_empty {
        return;
    }
    for src in sources {
        if let Some(cand) = src.get(key).and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
            dst.insert(key.to_string(), Value::String(cand.to_string()));
            return;
        }
    }
}

/// Deduplica entradas equivalentes em `games` usando Union-Find (chave canônica de nome,
/// `exe_path` não genérico, e interseção de `app_id`/`app_ids`), mesclando metadados sem perda.
/// Retorna quantas entradas duplicadas foram absorvidas.
pub(crate) fn deduplicate_pc_games_values(games: &mut Vec<Value>) -> usize {
    let n = games.len();
    if n <= 1 {
        return 0;
    }

    let mut parent: Vec<usize> = (0..n).collect();
    let find = |parent: &mut [usize], mut x: usize| -> usize {
        while parent[x] != x {
            parent[x] = parent[parent[x]];
            x = parent[x];
        }
        x
    };
    let union = |parent: &mut [usize], a: usize, b: usize| {
        let ra = find(parent, a);
        let rb = find(parent, b);
        if ra != rb {
            parent[rb] = ra;
        }
    };

    let mut by_canon: std::collections::HashMap<String, usize> = std::collections::HashMap::new();
    let mut by_exe: std::collections::HashMap<String, usize> = std::collections::HashMap::new();
    let mut by_appid: std::collections::HashMap<String, usize> = std::collections::HashMap::new();

    for (idx, val) in games.iter().enumerate() {
        let Some(obj) = val.as_object() else {
            continue;
        };
        if let Some(name) = obj.get("name").and_then(Value::as_str) {
            let key = crate::domain::game_name::canonical_game_key(name);
            if !key.is_empty() {
                if let Some(&prev) = by_canon.get(&key) {
                    union(&mut parent, prev, idx);
                } else {
                    by_canon.insert(key, idx);
                }
            }
        }
        if let Some(exe) = obj.get("exe_path").and_then(Value::as_str) {
            if let Some(norm_exe) = normalize_exe_path_for_dedup(exe) {
                if let Some(&prev) = by_exe.get(&norm_exe) {
                    union(&mut parent, prev, idx);
                } else {
                    by_exe.insert(norm_exe, idx);
                }
            }
        }
        for aid in collect_numeric_app_ids(obj) {
            if let Some(&prev) = by_appid.get(&aid) {
                union(&mut parent, prev, idx);
            } else {
                by_appid.insert(aid, idx);
            }
        }
    }

    let mut groups: std::collections::BTreeMap<usize, Vec<usize>> = std::collections::BTreeMap::new();
    for idx in 0..n {
        let root = find(&mut parent, idx);
        groups.entry(root).or_default().push(idx);
    }
    if groups.len() == n {
        return 0;
    }

    let mut merged_out: Vec<(usize, Value)> = Vec::with_capacity(groups.len());
    for (_root, mut idxs) in groups {
        let first_pos = *idxs.iter().min().unwrap();
        if idxs.len() == 1 {
            merged_out.push((first_pos, games[idxs[0]].clone()));
            continue;
        }
        idxs.sort_by(|&a, &b| game_value_score(&games[b], b).cmp(&game_value_score(&games[a], a)));
        let winner_idx = idxs[0];
        let Some(mut winner_obj) = games[winner_idx].as_object().cloned() else {
            merged_out.push((first_pos, games[winner_idx].clone()));
            continue;
        };

        let all_objs: Vec<&serde_json::Map<String, Value>> = idxs
            .iter()
            .filter_map(|&i| games[i].as_object())
            .collect();

        merge_string_array_field(&mut winner_obj, &all_objs, "save_dirs", false);
        merge_string_array_field(&mut winner_obj, &all_objs, "custom_save_paths", false);
        merge_string_array_field(&mut winner_obj, &all_objs, "app_ids", false);
        merge_string_array_field(&mut winner_obj, &all_objs, "process_names", true);

        let losers: Vec<&serde_json::Map<String, Value>> = idxs[1..]
            .iter()
            .filter_map(|&i| games[i].as_object())
            .collect();

        // Launcher: preferir steam/heroic/lutris sobre ludusavi
        let winner_launcher = winner_obj
            .get("launcher")
            .and_then(Value::as_str)
            .unwrap_or("ludusavi")
            .trim()
            .to_ascii_lowercase();
        if winner_launcher == "ludusavi" || winner_launcher.is_empty() {
            for loser in &losers {
                let ll = loser
                    .get("launcher")
                    .and_then(Value::as_str)
                    .unwrap_or("")
                    .trim()
                    .to_ascii_lowercase();
                if matches!(ll.as_str(), "steam" | "heroic" | "lutris") {
                    winner_obj.insert("launcher".to_string(), Value::String(ll));
                    break;
                }
            }
        }

        let winner_had_app_id = winner_obj
            .get("app_id")
            .and_then(Value::as_str)
            .is_some_and(|s| !s.trim().is_empty());
        merge_optional_str_field(&mut winner_obj, &losers, "app_id", false);
        merge_optional_str_field(&mut winner_obj, &losers, "exe_path", true);
        merge_optional_str_field(&mut winner_obj, &losers, "preferred_prefix_path", true);
        merge_optional_str_field(&mut winner_obj, &losers, "shortcuts_vdf_path", true);
        merge_optional_str_field(&mut winner_obj, &losers, "config_path", true);
        merge_optional_str_field(&mut winner_obj, &losers, "conflict_policy", false);

        // Flags booleanas
        let any_enabled = all_objs
            .iter()
            .any(|o| o.get("enabled").and_then(Value::as_bool).unwrap_or(true));
        let any_wrapped = all_objs
            .iter()
            .any(|o| o.get("wrapped").and_then(Value::as_bool).unwrap_or(false));
        let all_auto_sync_disabled = all_objs
            .iter()
            .all(|o| o.get("auto_sync_disabled").and_then(Value::as_bool).unwrap_or(false));
        let all_pre_registered = all_objs
            .iter()
            .all(|o| o.get("pre_registered").and_then(Value::as_bool).unwrap_or(false));
        let is_non_steam = if winner_had_app_id {
            winner_obj
                .get("is_non_steam")
                .and_then(Value::as_bool)
                .unwrap_or(false)
        } else {
            all_objs
                .iter()
                .any(|o| o.get("is_non_steam").and_then(Value::as_bool).unwrap_or(false))
        };

        winner_obj.insert("enabled".to_string(), Value::Bool(any_enabled));
        winner_obj.insert("wrapped".to_string(), Value::Bool(any_wrapped));
        winner_obj.insert(
            "auto_sync_disabled".to_string(),
            Value::Bool(all_auto_sync_disabled),
        );
        winner_obj.insert("pre_registered".to_string(), Value::Bool(all_pre_registered));
        winner_obj.insert("is_non_steam".to_string(), Value::Bool(is_non_steam));

        merged_out.push((first_pos, Value::Object(winner_obj)));
    }

    merged_out.sort_by_key(|(pos, _)| *pos);
    let removed = n - merged_out.len();
    *games = merged_out.into_iter().map(|(_, v)| v).collect();
    removed
}

/// Deduplica e autocura `~/.config/memcard-pc-sync/config.json` atomicament,
/// criando backup `.memcard.bak` único antes da primeira reescrita.
pub fn deduplicate_pc_agent_config(config_path: &Path) -> AppResult<usize> {
    if !config_path.is_file() {
        return Ok(0);
    }
    let meta = fs::metadata(config_path).map_err(|e| {
        DomainError::Unexpected(format!(
            "Falha ao inspecionar config do agente PC ({}): {e}",
            config_path.display()
        ))
    })?;
    if meta.len() > MAX_CONFIG_BYTES {
        return Ok(0);
    }
    let raw = fs::read_to_string(config_path).map_err(|e| {
        DomainError::Unexpected(format!(
            "Falha ao ler config do agente PC ({}): {e}",
            config_path.display()
        ))
    })?;
    let mut doc: Value = serde_json::from_str(&raw).map_err(|e| {
        DomainError::Validation(format!("Configuração PC Sync inválida: {e}"))
    })?;
    let Some(games) = doc.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(0);
    };
    let merged = deduplicate_pc_games_values(games);
    if merged == 0 {
        return Ok(0);
    }
    let _ = crate::infrastructure::filesystem::atomic::create_timestamped_backup(
        config_path,
        "memcard.bak",
    );
    let serialized = serde_json::to_string_pretty(&doc).map_err(|e| {
        DomainError::Unexpected(format!("Falha ao serializar config do agente PC: {e}"))
    })?;
    atomic_write_bytes(config_path, format!("{serialized}\n").as_bytes(), false)?;
    Ok(merged)
}

pub fn probe_configured_steam_game_wrapper(
    config_path: &Path,
    game_name: &str,
) -> Option<SteamWrapperProbe> {
    let raw = fs::read_to_string(config_path).ok()?;
    let doc: Value = serde_json::from_str(&raw).ok()?;
    let games = doc.get("games").and_then(Value::as_array)?;
    let idx = find_game_index_by_name(games, game_name)?;
    let obj = games[idx].as_object()?;
    let launcher = obj
        .get("launcher")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    if launcher != "steam" {
        return None;
    }
    let ids = collect_numeric_app_ids(obj);
    let is_non_steam = obj
        .get("is_non_steam")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let sc_path = obj
        .get("shortcuts_vdf_path")
        .and_then(Value::as_str)
        .unwrap_or("");
    probe_steam_game_wrapper(&ids, is_non_steam, sc_path)
}

pub fn configured_game_has_existing_exe(config_path: &Path, game_name: &str) -> bool {
    let Ok(raw) = fs::read_to_string(config_path) else {
        return false;
    };
    let Ok(doc) = serde_json::from_str::<Value>(&raw) else {
        return false;
    };
    let Some(games) = doc.get("games").and_then(Value::as_array) else {
        return false;
    };
    let Some(idx) = find_game_index_by_name(games, game_name) else {
        return false;
    };
    let Some(obj) = games[idx].as_object() else {
        return false;
    };
    let exe = obj
        .get("exe_path")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("");
    !exe.is_empty() && expand_tilde(exe).is_file()
}

fn update_pc_sync_shortcut_ref(
    config_path: &Path,
    game_name: &str,
    live_app_id: &str,
    sc_path: &Path,
) -> AppResult<bool> {
    let raw = fs::read_to_string(config_path).map_err(|e| {
        DomainError::Unexpected(format!("Falha ao ler configuração PC Sync: {e}"))
    })?;
    let mut doc: Value = serde_json::from_str(&raw)
        .map_err(|e| DomainError::Validation(format!("Configuração PC Sync inválida: {e}")))?;
    let Some(games) = doc.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(false);
    };
    let mut changed = false;
    let sc_str = sc_path.to_string_lossy().into_owned();
    if let Some(idx) = find_game_index_by_name(games, game_name) {
        if let Some(obj) = games[idx].as_object_mut() {
            if obj.get("app_id").and_then(Value::as_str) != Some(live_app_id) {
                obj.insert("app_id".to_string(), Value::String(live_app_id.to_string()));
                changed = true;
            }
            let mut ids: Vec<String> = obj
                .get("app_ids")
                .and_then(Value::as_array)
                .map(|arr| {
                    arr.iter()
                        .filter_map(|v| v.as_str().map(str::trim).filter(|s| !s.is_empty()).map(str::to_string))
                        .collect()
                })
                .unwrap_or_default();
            if !ids.iter().any(|x| x == live_app_id) {
                ids.insert(0, live_app_id.to_string());
                obj.insert(
                    "app_ids".to_string(),
                    Value::Array(ids.into_iter().map(Value::String).collect()),
                );
                changed = true;
            }
            if obj.get("shortcuts_vdf_path").and_then(Value::as_str) != Some(sc_str.as_str()) {
                obj.insert("shortcuts_vdf_path".to_string(), Value::String(sc_str.clone()));
                changed = true;
            }
        }
    }
    if changed {
        let serialized = serde_json::to_string_pretty(&doc).map_err(|e| {
            DomainError::Unexpected(format!("Falha ao serializar configuração PC Sync: {e}"))
        })?;
        atomic_write_bytes(config_path, format!("{serialized}\n").as_bytes(), false)?;
    }
    Ok(changed)
}

/// Garante que um jogo Non-Steam exista em `shortcuts.vdf`:
/// 1. Se o `app_id` já existir, retorna `Ok(Some(id))`.
/// 2. Se o atalho existir com outro `app_id` (match por `exe` ou nome normalizado), revincula em `config.json`.
/// 3. Se estiver ausente mas `exe_path` existir em disco, recria em `shortcuts.vdf` preservando prefixo e Proton.
/// 4. Caso contrário, retorna `Ok(None)`.
pub fn ensure_non_steam_shortcut_in_vdf(
    config_path: &Path,
    game_name: &str,
    binding_prefix_path: Option<&str>,
    binding_proton_tool: Option<&str>,
    shortcuts_files: &[PathBuf],
    steam_roots: &[PathBuf],
) -> AppResult<Option<String>> {
    if !config_path.is_file() {
        return Ok(None);
    }
    let raw = fs::read_to_string(config_path).map_err(|e| {
        DomainError::Unexpected(format!("Falha ao ler configuração PC Sync: {e}"))
    })?;
    let doc: Value = serde_json::from_str(&raw)
        .map_err(|e| DomainError::Validation(format!("Configuração PC Sync inválida: {e}")))?;
    let Some(games_arr) = doc.get("games").and_then(Value::as_array) else {
        return Ok(None);
    };
    let Some(obj) = find_game_index_by_name(games_arr, game_name).and_then(|i| games_arr[i].as_object()) else {
        return Ok(None);
    };

    let launcher = obj
        .get("launcher")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_ascii_lowercase();
    let is_non_steam = obj
        .get("is_non_steam")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    if launcher != "steam" || !is_non_steam {
        return Ok(None);
    }

    let entry_name = obj
        .get("name")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or(game_name.trim())
        .to_string();
    let mut app_ids: Vec<String> = Vec::new();
    if let Some(id) = obj.get("app_id").and_then(Value::as_str).map(str::trim) {
        if !id.is_empty() {
            app_ids.push(id.to_string());
        }
    }
    if let Some(arr) = obj.get("app_ids").and_then(Value::as_array) {
        for item in arr {
            if let Some(s) = item.as_str().map(str::trim) {
                if !s.is_empty() && !app_ids.iter().any(|x| x == s) {
                    app_ids.push(s.to_string());
                }
            }
        }
    }
    let exe_path = obj
        .get("exe_path")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("")
        .trim_matches('"')
        .trim()
        .to_string();
    let preferred_prefix_path = obj
        .get("preferred_prefix_path")
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string);
    let shortcuts_vdf_path = obj
        .get("shortcuts_vdf_path")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("")
        .to_string();

    let norm_exe = exe_path.to_ascii_lowercase();
    let entry_slug = crate::infrastructure::filesystem::path_safety::slugify(&entry_name);

    let mut fallback_match: Option<(String, PathBuf)> = None;
    for sc_file in shortcuts_files {
        let Ok(entries) = crate::infrastructure::local::vdf::parse_shortcuts_file(sc_file) else {
            continue;
        };
        for sc in &entries {
            if app_ids
                .iter()
                .any(|aid| sc.app_id == *aid || sc.raw_app_id == *aid)
            {
                return Ok(Some(sc.app_id.clone()));
            }
            if fallback_match.is_none() {
                let sc_exe_norm = sc.exe.trim().trim_matches('"').trim().to_ascii_lowercase();
                let exe_hit = !norm_exe.is_empty() && sc_exe_norm == norm_exe;
                let name_hit = !entry_slug.is_empty()
                    && crate::infrastructure::filesystem::path_safety::slugify(&sc.name)
                        == entry_slug;
                if exe_hit || name_hit {
                    fallback_match = Some((sc.app_id.clone(), sc_file.clone()));
                }
            }
        }
    }

    if let Some((live_id, sc_file)) = fallback_match {
        let _ = update_pc_sync_shortcut_ref(config_path, &entry_name, &live_id, &sc_file)?;
        return Ok(Some(live_id));
    }

    if !exe_path.is_empty() && expand_tilde(&exe_path).is_file() {
        let target_sc = {
            let from_cfg = if shortcuts_vdf_path.is_empty() {
                None
            } else {
                let p = PathBuf::from(&shortcuts_vdf_path);
                if p.parent().is_some_and(Path::is_dir) {
                    Some(p)
                } else {
                    None
                }
            };
            from_cfg.or_else(|| shortcuts_files.first().cloned())
        };
        let Some(target_sc) = target_sc else {
            return Ok(None);
        };

        let app_id: u32 = app_ids
            .iter()
            .filter_map(|s| s.parse::<u32>().ok())
            .find(|id| *id != 0)
            .unwrap_or_else(|| {
                crate::infrastructure::local::vdf::compute_steam_shortcut_app_id(
                    &exe_path,
                    &entry_name,
                )
            });

        let resolved_prefix = binding_prefix_path
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .or(preferred_prefix_path.as_deref());
        let launch_options = if let Some(pfx) = resolved_prefix {
            crate::infrastructure::local::vdf::upsert_steam_compat_data_path("", Some(pfx), false)
        } else {
            String::new()
        };
        let start_dir = Path::new(&exe_path)
            .parent()
            .map(|p| p.to_string_lossy().into_owned())
            .unwrap_or_default();

        crate::infrastructure::local::vdf::upsert_shortcut_in_vdf(
            &target_sc,
            &crate::infrastructure::local::vdf::ShortcutUpsertSpec {
                app_id,
                app_name: entry_name.clone(),
                exe: exe_path.clone(),
                start_dir,
                icon: String::new(),
                launch_options,
                tags: vec!["MemCard".to_string()],
            },
        )?;

        if let Some(tool) = binding_proton_tool.map(str::trim).filter(|s| !s.is_empty()) {
            let aid_str = app_id.to_string();
            for root in steam_roots {
                let cfg_vdf = root.join("config/config.vdf");
                if cfg_vdf.is_file() {
                    let _ = crate::infrastructure::local::proton_health::set_compat_tool_mapping_in_config_vdf(
                        &cfg_vdf,
                        &aid_str,
                        Some(tool),
                    );
                }
            }
        }

        let aid_str = app_id.to_string();
        let _ = update_pc_sync_shortcut_ref(config_path, &entry_name, &aid_str, &target_sc)?;
        return Ok(Some(aid_str));
    }

    Ok(None)
}

pub fn ensure_configured_non_steam_shortcut(
    config_path: &Path,
    game_name: &str,
    binding_prefix_path: Option<&str>,
    binding_proton_tool: Option<&str>,
) -> AppResult<Option<String>> {
    let sc_hint = fs::read_to_string(config_path)
        .ok()
        .and_then(|raw| serde_json::from_str::<Value>(&raw).ok())
        .and_then(|doc| {
            let arr = doc.get("games")?.as_array()?;
            let idx = find_game_index_by_name(arr, game_name)?;
            arr[idx]
                .get("shortcuts_vdf_path")
                .and_then(Value::as_str)
                .map(str::to_string)
        })
        .unwrap_or_default();
    let sc_files = discover_steam_vdf_files("shortcuts.vdf", Some(&sc_hint));
    let det = crate::infrastructure::local::srm::detect_steam_env(&[]);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    ensure_non_steam_shortcut_in_vdf(
        config_path,
        game_name,
        binding_prefix_path,
        binding_proton_tool,
        &sc_files,
        &steam_roots,
    )
}

/// Recheck the on-disk configuration immediately before each batch item.
/// The normal single-game action can explicitly undo manual mode. A batch cannot.
pub fn checked_batch_launcher(
    config_path: &Path,
    name: &str,
    expected: &PcConfiguredGameDto,
) -> AppResult<Option<String>> {
    let stale = || DomainError::Validation(format!(
        "A configuração de {name} mudou ou precisa de revisão. Atualize a biblioteca."
    ));
    let raw = fs::read_to_string(config_path).map_err(|_| stale())?;
    let config: Value = serde_json::from_str(&raw).map_err(|_| stale())?;
    let games = config.get("games").and_then(Value::as_array).ok_or_else(stale)?;
    let key = crate::domain::game_name::canonical_game_key(name);
    let mut matches = games.iter().filter(|entry| {
        entry.get("name").and_then(Value::as_str).is_some_and(|n| {
            crate::domain::game_name::canonical_game_key(n) == key
        })
    });
    let entry = matches.next().ok_or_else(stale)?;
    if key.is_empty() || matches.next().is_some() || entry["name"].as_str() != Some(name) {
        return Err(stale());
    }
    let mut configured = parse_configured_games(&raw)?;
    let current = configured.iter_mut().find(|g| g.name == name).ok_or_else(stale)?;
    if !current.enabled || current.auto_sync_disabled || current.wrapped
        || current.pre_registered || !current.accessible || current.path != expected.path
        || current.name != expected.name || current.launcher != expected.launcher
        || current.app_id != expected.app_id || current.is_non_steam != expected.is_non_steam
        || current.custom_save_paths != expected.custom_save_paths
        || !(matches!(current.launcher.as_str(), "desktop" | "lutris")
            || (current.launcher == "steam" && current.is_non_steam))
    {
        return Err(stale());
    }
    let path = expand_tilde(current.path.as_deref().ok_or_else(stale)?);
    if !path.is_dir() || path.is_symlink() || fs::read_dir(&path).is_err() {
        return Err(stale());
    }
    Ok(Some(current.launcher.clone()))
}

/// Persiste a preferência explícita de auto sync por jogo em `config.json`.
/// Retorna `Ok(Some(launcher))` se o jogo existir na config, ou `Ok(None)` caso contrário.
pub fn set_pc_game_auto_sync_disabled(
    config_path: &Path,
    game_name: &str,
    disabled: bool,
) -> AppResult<Option<String>> {
    if !config_path.is_file() {
        return Ok(None);
    }
    let raw = fs::read_to_string(config_path).map_err(|e| {
        DomainError::Unexpected(format!("Falha ao ler configuração PC Sync: {e}"))
    })?;
    let mut doc: Value = serde_json::from_str(&raw)
        .map_err(|e| DomainError::Validation(format!("Configuração PC Sync inválida: {e}")))?;
    let Some(games) = doc.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(None);
    };
    let mut matched_launcher: Option<String> = None;
    let target_key = crate::domain::game_name::canonical_game_key(game_name);
    for g in games.iter_mut() {
        let name_hit = g
            .get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| {
                n.trim().eq_ignore_ascii_case(game_name.trim())
                    || (!target_key.is_empty()
                        && crate::domain::game_name::canonical_game_key(n) == target_key)
            });
        if name_hit {
            if let Some(obj) = g.as_object_mut() {
                obj.insert("auto_sync_disabled".to_string(), Value::Bool(disabled));
                let launcher = obj
                    .get("launcher")
                    .and_then(Value::as_str)
                    .unwrap_or("ludusavi")
                    .trim()
                    .to_ascii_lowercase();
                matched_launcher = Some(launcher);
            }
        }
    }
    if matched_launcher.is_some() {
        let bytes = serde_json::to_vec_pretty(&doc)
            .map_err(|e| DomainError::Unexpected(format!("Falha ao serializar config: {e}")))?;
        atomic_write_bytes(config_path, &bytes, false)?;
    }
    Ok(matched_launcher)
}

fn parse_configured_games(raw_json: &str) -> AppResult<Vec<PcConfiguredGameDto>> {
    let mut parsed: Value = serde_json::from_str(raw_json)
        .map_err(|err| DomainError::Validation(format!("config.json do agente inválido: {err}")))?;
    let Some(games) = parsed.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(Vec::new());
    };
    let _ = deduplicate_pc_games_values(games);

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
        let mut wrapped = obj.get("wrapped").and_then(Value::as_bool).unwrap_or(false);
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

        let mut is_non_steam = obj
            .get("is_non_steam")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let auto_sync_disabled = obj
            .get("auto_sync_disabled")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        // A Steam shortcut can launch a Heroic installation. Keep its Steam identity intact.
        let mut heroic_runner = obj.get("heroic")
            .and_then(|binding| binding.get("runner"))
            .and_then(Value::as_str)
            .filter(|runner| matches!(*runner, "legendary" | "gog" | "nile"))
            .map(str::to_owned);
        if launcher == "steam" {
            let mut ids: Vec<String> = Vec::new();
            if let Some(id) = obj.get("app_id").and_then(Value::as_str).map(str::trim) {
                if !id.is_empty() {
                    ids.push(id.to_string());
                }
            }
            if let Some(arr) = obj.get("app_ids").and_then(Value::as_array) {
                for item in arr {
                    if let Some(s) = item.as_str().map(str::trim) {
                        if !s.is_empty() && !ids.iter().any(|x| x == s) {
                            ids.push(s.to_string());
                        }
                    }
                }
            }
            let sc_path = obj
                .get("shortcuts_vdf_path")
                .and_then(Value::as_str)
                .unwrap_or("");
            if let Some(probe) = probe_steam_game_wrapper(&ids, is_non_steam, sc_path) {
                is_non_steam = probe.is_non_steam;
                heroic_runner = heroic_runner.or(probe.heroic_runner);
                wrapped = probe.active;
            }
        }
        let heroic_status = obj.get("heroic").and_then(|v| v.get("status")).and_then(Value::as_str);
        let wrapper_state = if let Some(status) = heroic_status.filter(|s| *s != "ready") {
            wrapped = false;
            format!("heroic_{status}")
        } else if wrapped {
            "active".to_string()
        } else {
            "inactive".to_string()
        };

        let pre_registered = obj
            .get("pre_registered")
            .and_then(Value::as_bool)
            .unwrap_or(false);
        let custom_save_paths: Vec<String> = obj
            .get("custom_save_paths")
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .filter_map(|v| v.as_str().map(str::trim).filter(|s| !s.is_empty()).map(str::to_string))
                    .collect()
            })
            .unwrap_or_default();
        let app_id = obj
            .get("app_id")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(str::to_string);

        let save_dirs = obj
            .get("save_dirs")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .filter(|path| !path.trim().is_empty())
            .map(str::to_owned)
            .collect();
        out.push(PcConfiguredGameDto {
            save_dirs,
            name: name.to_string(),
            enabled,
            wrapped,
            launcher,
            heroic_runner,
            path,
            accessible,
            conflict_policy,
            is_non_steam,
            auto_sync_disabled,
            wrapper_state,
            last_sync_at: None,
            last_error: None,
            pre_registered,
            custom_save_paths,
            app_id,
        });
    }
    Ok(out)
}

#[derive(Debug, Clone)]
pub struct PreRegisteredPcGameSpec {
    pub name: String,
    pub app_id: String,
    pub exe_path: String,
    pub shortcuts_vdf_path: String,
    pub preferred_prefix_path: Option<String>,
    pub custom_save_paths: Vec<String>,
    pub wrapped: bool,
}

/// Remove uma entrada de jogo em `memcard-pc-sync/config.json` por nome exato ou canônico.
/// Preserva todas as demais entradas e grava atomicamente.
pub fn remove_game_from_pc_agent_config(config_path: &Path, game_name: &str) -> AppResult<bool> {
    if !config_path.is_file() {
        return Ok(false);
    }
    let want_trimmed = game_name.trim();
    if want_trimmed.is_empty() {
        return Ok(false);
    }
    let raw = fs::read_to_string(config_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler config do agente PC ({}): {err}",
            config_path.display()
        ))
    })?;
    let mut root: Value = serde_json::from_str(&raw).map_err(|err| {
        DomainError::Unexpected(format!(
            "Config do agente PC inválida ({}): {err}",
            config_path.display()
        ))
    })?;
    let Some(games) = root.get_mut("games").and_then(Value::as_array_mut) else {
        return Ok(false);
    };
    let want_canon = crate::domain::game_name::canonical_game_key(want_trimmed);
    let before = games.len();
    games.retain(|item| {
        let Some(name) = item.get("name").and_then(Value::as_str) else {
            return true;
        };
        let n_trim = name.trim();
        if n_trim.eq_ignore_ascii_case(want_trimmed) {
            return false;
        }
        if !want_canon.is_empty()
            && crate::domain::game_name::canonical_game_key(n_trim) == want_canon
        {
            return false;
        }
        true
    });
    if games.len() == before {
        return Ok(false);
    }
    let serialized = serde_json::to_vec_pretty(&root).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao serializar config do agente PC: {err}"))
    })?;
    atomic_write_bytes(config_path, &serialized, false)?;
    Ok(true)
}

/// Pré-registra ou atualiza um jogo Windows/Proton em `memcard-pc-sync/config.json` antes mesmo do 1º save.
pub fn upsert_preregistered_pc_game(
    config_path: &Path,
    spec: &PreRegisteredPcGameSpec,
) -> AppResult<()> {
    let mut root: Value = if config_path.is_file() {
        let raw = fs::read_to_string(config_path).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao ler config do agente PC ({}): {err}",
                config_path.display()
            ))
        })?;
        serde_json::from_str(&raw).unwrap_or_else(|_| serde_json::json!({ "games": [] }))
    } else {
        serde_json::json!({ "games": [] })
    };
    if !root.is_object() {
        root = serde_json::json!({ "games": [] });
    }
    let root_obj = root.as_object_mut().unwrap();
    let games_val = root_obj
        .entry("games".to_string())
        .or_insert_with(|| Value::Array(Vec::new()));
    if !games_val.is_array() {
        *games_val = Value::Array(Vec::new());
    }
    let games = games_val.as_array_mut().unwrap();

    let exe_proc = Path::new(&spec.exe_path)
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .filter(|s| !s.is_empty());

    let spec_canon = crate::domain::game_name::canonical_game_key(&spec.name);
    let spec_exe_norm = normalize_exe_path_for_dedup(&spec.exe_path);
    let spec_app_id = spec.app_id.trim();
    let existing_idx = games
        .iter()
        .position(|item| {
            item.get("name")
                .and_then(Value::as_str)
                .map(|n| n.trim().eq_ignore_ascii_case(spec.name.trim()))
                .unwrap_or(false)
        })
        .or_else(|| {
            if spec_canon.is_empty() {
                return None;
            }
            games.iter().position(|item| {
                item.get("name")
                    .and_then(Value::as_str)
                    .is_some_and(|n| {
                        crate::domain::game_name::canonical_game_key(n) == spec_canon
                    })
            })
        })
        .or_else(|| {
            let want_exe = spec_exe_norm.as_deref()?;
            games.iter().position(|item| {
                item.get("exe_path")
                    .and_then(Value::as_str)
                    .and_then(normalize_exe_path_for_dedup)
                    .as_deref()
                    == Some(want_exe)
            })
        })
        .or_else(|| {
            if spec_app_id.is_empty() || spec_app_id == "0" {
                return None;
            }
            games.iter().position(|item| {
                item.as_object()
                    .is_some_and(|o| collect_numeric_app_ids(o).iter().any(|x| x == spec_app_id))
            })
        });

    let mut obj = existing_idx
        .and_then(|i| games[i].as_object().cloned())
        .unwrap_or_default();
    let chosen_name = match obj.get("name").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()) {
        Some(existing_name) => {
            let existing_noisy = crate::domain::game_name::has_release_noise(existing_name);
            let spec_noisy = crate::domain::game_name::has_release_noise(&spec.name);
            if !existing_noisy && spec_noisy {
                existing_name.to_string()
            } else if existing_noisy && !spec_noisy {
                spec.name.trim().to_string()
            } else {
                spec.name.trim().to_string()
            }
        }
        None => spec.name.trim().to_string(),
    };
    let mut resolved_custom_paths = spec.custom_save_paths.clone();
    if resolved_custom_paths.is_empty() && expand_tilde(&spec.exe_path).is_file() {
        resolved_custom_paths =
            crate::infrastructure::local::ludusavi_manifest::resolve_install_dir_save_paths(
                &chosen_name,
                &spec.exe_path,
                true,
            );
    }
    let has_real_save_file = resolved_custom_paths
        .iter()
        .any(|p| dir_or_file_has_real_file(p));

    obj.insert("name".into(), Value::String(chosen_name));
    obj.insert("launcher".into(), Value::String("steam".to_string()));
    obj.insert("app_id".into(), Value::String(spec.app_id.trim().to_string()));
    obj.insert("enabled".into(), Value::Bool(true));
    obj.insert("wrapped".into(), Value::Bool(spec.wrapped));
    obj.insert("is_non_steam".into(), Value::Bool(true));
    obj.insert("auto_sync_disabled".into(), Value::Bool(!spec.wrapped));
    obj.insert("pre_registered".into(), Value::Bool(!has_real_save_file));
    obj.insert("exe_path".into(), Value::String(spec.exe_path.clone()));
    obj.insert(
        "shortcuts_vdf_path".into(),
        Value::String(spec.shortcuts_vdf_path.clone()),
    );
    if let Some(ref pfx) = spec
        .preferred_prefix_path
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        obj.insert(
            "preferred_prefix_path".into(),
            Value::String((*pfx).to_string()),
        );
    } else {
        obj.remove("preferred_prefix_path");
    }
    obj.insert(
        "custom_save_paths".into(),
        Value::Array(
            resolved_custom_paths
                .iter()
                .map(|s| Value::String(s.clone()))
                .collect(),
        ),
    );
    let existing_save_dirs_empty = obj
        .get("save_dirs")
        .and_then(Value::as_array)
        .is_none_or(|a| a.is_empty());
    if existing_save_dirs_empty {
        obj.insert(
            "save_dirs".into(),
            Value::Array(
                resolved_custom_paths
                    .iter()
                    .map(|s| Value::String(s.clone()))
                    .collect(),
            ),
        );
    }
    let mut app_ids: Vec<String> = obj
        .get("app_ids")
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(Value::as_str)
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default();
    if !spec.app_id.trim().is_empty() && !app_ids.iter().any(|x| x == spec.app_id.trim()) {
        app_ids.push(spec.app_id.trim().to_string());
    }
    obj.insert(
        "app_ids".into(),
        Value::Array(app_ids.into_iter().map(Value::String).collect()),
    );
    if let Some(proc_name) = exe_proc {
        let mut procs: Vec<String> = obj
            .get("process_names")
            .and_then(Value::as_array)
            .map(|a| {
                a.iter()
                    .filter_map(Value::as_str)
                    .map(str::to_string)
                    .collect()
            })
            .unwrap_or_default();
        if !procs.iter().any(|p| p.eq_ignore_ascii_case(&proc_name)) {
            procs.push(proc_name);
        }
        obj.insert(
            "process_names".into(),
            Value::Array(procs.into_iter().map(Value::String).collect()),
        );
    }

    if let Some(i) = existing_idx {
        games[i] = Value::Object(obj);
    } else {
        games.push(Value::Object(obj));
    }
    let _ = deduplicate_pc_games_values(games);

    if let Some(parent) = config_path.parent() {
        fs::create_dir_all(parent).map_err(|err| {
            DomainError::Unexpected(format!(
                "Falha ao criar pasta de config do agente PC ({}): {err}",
                parent.display()
            ))
        })?;
    }
    let json = serde_json::to_vec_pretty(&root).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao serializar config do agente PC: {err}"))
    })?;
    atomic_write_bytes(config_path, &json, false)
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
    let target_key = crate::domain::game_name::canonical_game_key(game_name);
    for g in games.iter_mut() {
        let name_hit = g
            .get("name")
            .and_then(Value::as_str)
            .is_some_and(|n| {
                n.trim().eq_ignore_ascii_case(game_name.trim())
                    || (!target_key.is_empty()
                        && crate::domain::game_name::canonical_game_key(n) == target_key)
            });
        if name_hit {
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
    let (last_sync_at, pending_count, last_error, active_game, recent_events) =
        read_agent_state_summary(state_dir);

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

    let (games, config_warning, config_device_name) = if config_exists {
        match fs::metadata(config_path) {
            Ok(meta) if meta.len() > MAX_CONFIG_BYTES => (
                Vec::new(),
                Some("config.json excede o limite de 4 MiB.".to_string()),
                None,
            ),
            Ok(_) => match fs::read_to_string(config_path) {
                Ok(raw) => {
                    let dev_name = serde_json::from_str::<Value>(&raw)
                        .ok()
                        .and_then(|v| {
                            v.get("device_name")
                                .or_else(|| v.get("device_id"))
                                .and_then(Value::as_str)
                                .map(str::trim)
                                .filter(|s| !s.is_empty())
                                .map(str::to_string)
                        });
                    match parse_configured_games(&raw) {
                        Ok(list) => (list, None, dev_name),
                        Err(err) => (Vec::new(), Some(redact_secrets(&err.to_string())), dev_name),
                    }
                }
                Err(err) => (
                    Vec::new(),
                    Some(format!("Falha ao ler config.json: {err}")),
                    None,
                ),
            },
            Err(err) => (
                Vec::new(),
                Some(format!("Falha ao inspecionar config.json: {err}")),
                None,
            ),
        }
    } else {
        (Vec::new(), None, None)
    };
    let local_device_name = config_device_name.or_else(|| {
        std::env::var("HOSTNAME")
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .or_else(|| {
                fs::read_to_string("/etc/hostname")
                    .ok()
                    .map(|s| s.trim().to_string())
                    .filter(|s| !s.is_empty())
            })
    });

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
        local_device_name,
        last_error,
        active_game,
        recent_events,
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
        | ["--heroic-refresh"]
        | ["--heroic-refresh", "--known-only"]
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
    fn installs_and_repairs_save_set_modules() {
        let dir = tempfile::tempdir().unwrap();
        let bin = dir.path().join("memcard-pc-sync");
        install_save_set_support(&bin).unwrap();
        let module = dir.path().join("memcard_sets/agent.py");
        fs::write(&module, b"broken").unwrap();
        install_save_set_support(&bin).unwrap();
        assert!(std::process::Command::new("python3")
            .current_dir(dir.path())
            .args(["-ESB", "-c", "from memcard_sets.resolution import choose_set; from memcard_sets.probe import marker"])
            .status().unwrap().success());
        #[cfg(unix)]
        {
            fs::remove_file(&module).unwrap();
            std::os::unix::fs::symlink(&bin, module).unwrap();
            assert!(install_save_set_support(&bin).is_err());
        }
    }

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
        assert!(validate_pc_agent_args(&["--heroic-refresh"]).is_ok());
        assert!(validate_pc_agent_args(&["--heroic-refresh", "--known-only"]).is_ok());
        assert!(validate_pc_agent_args(&["--heroic-refresh", "--wrap"]).is_err());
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

    fn build_sample_shortcuts_vdf(entries: &[(u32, &str, &str)]) -> Vec<u8> {
        let mut buf = Vec::new();
        buf.push(0);
        buf.extend_from_slice(b"shortcuts\0");
        for (idx, (app_id, app_name, launch_opts)) in entries.iter().enumerate() {
            buf.push(0);
            buf.extend_from_slice(idx.to_string().as_bytes());
            buf.push(0);
            buf.push(2);
            buf.extend_from_slice(b"appid\0");
            buf.extend_from_slice(&app_id.to_le_bytes());
            buf.push(1);
            buf.extend_from_slice(b"AppName\0");
            buf.extend_from_slice(app_name.as_bytes());
            buf.push(0);
            buf.push(1);
            buf.extend_from_slice(b"LaunchOptions\0");
            buf.extend_from_slice(launch_opts.as_bytes());
            buf.push(0);
            buf.push(0);
            buf.extend_from_slice(b"tags\0");
            buf.push(8);
            buf.push(8);
        }
        buf.push(8);
        buf.push(8);
        buf
    }

    #[test]
    fn heroic_store_survives_steam_alias_and_explicit_shortcut() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("shortcuts.vdf");
        let raw = build_sample_shortcuts_vdf(&[(
            3021000234, "Example", r#"--no-gui "heroic://launch?appName=123&runner=gog""#,
        )]);
        fs::write(&path, raw).unwrap();
        let config = serde_json::json!({"games": [
            {"name":"Example", "launcher":"steam", "app_id":"3021000234", "shortcuts_vdf_path":path},
            {"name":"Other", "launcher":"steam", "is_non_steam":true,
             "heroic":{"runner":"legendary", "app_id":"epic-id", "status":"ready"}},
            {"name":"Standalone", "launcher":"steam", "is_non_steam":true},
            {"name":"Native", "launcher":"steam"}
        ]});
        let games = parse_configured_games(&config.to_string()).unwrap();
        assert_eq!(games[0].heroic_runner.as_deref(), Some("gog"));
        assert_eq!(games[0].launcher, "steam");
        assert!(games[0].is_non_steam);
        assert_eq!(games[1].heroic_runner.as_deref(), Some("legendary"));
        assert!(games[2].heroic_runner.is_none() && games[2].is_non_steam);
        assert!(games[3].heroic_runner.is_none() && !games[3].is_non_steam);
    }

    #[test]
    fn shortcuts_vdf_probe_isolates_per_game_and_rejects_ephemeral_mount() {
        let dir = tempfile::tempdir().expect("tempdir");
        let sc_path = dir.path().join("shortcuts.vdf");
        let raw = build_sample_shortcuts_vdf(&[
            (
                3631224242,
                "LEGO Batman: Legacy of the Dark Knight",
                "/home/u/.local/share/memcard-desktop/agents/memcard-pc-sync --game \"LEGO Batman\" --wrap -- %command%",
            ),
            (4222491526, "REANIMAL", ""),
        ]);
        fs::write(&sc_path, &raw).unwrap();

        let map = parse_shortcuts_vdf_launch_options(&raw);
        assert_eq!(map.len(), 2);
        assert!(map["3631224242"].contains("memcard-pc-sync"));
        assert!(map["4222491526"].is_empty());

        let lego = probe_steam_game_wrapper_in_files(
            &["3631224242".to_string()],
            true,
            &[sc_path.clone()],
            &[],
        )
        .expect("lego probe");
        assert!(lego.is_non_steam);
        assert!(lego.active);
        assert!(!lego.stale_path);

        // Even if config had is_non_steam=false, finding app_id in shortcuts.vdf takes precedence
        let reanimal = probe_steam_game_wrapper_in_files(
            &["4222491526".to_string()],
            false,
            &[sc_path.clone()],
            &[],
        )
        .expect("reanimal probe");
        assert!(reanimal.is_non_steam);
        assert!(!reanimal.active);

        let eph_raw = build_sample_shortcuts_vdf(&[(
            3631224242,
            "LEGO Batman",
            "/tmp/.mount_abc/memcard-pc-sync --game \"LEGO Batman\" --wrap -- %command%",
        )]);
        fs::write(&sc_path, &eph_raw).unwrap();
        let eph = probe_steam_game_wrapper_in_files(
            &["3631224242".to_string()],
            true,
            &[sc_path],
            &[],
        )
        .expect("eph probe");
        assert!(!eph.active);
        assert!(eph.stale_path);
    }

    #[test]
    fn extract_localconfig_launch_options_reads_root_only() {
        let text = r#"
"apps"
{
    "204120"
    {
        "LaunchOptions"		"/home/u/.local/share/memcard-desktop/agents/memcard-pc-sync --game \"Lego Harry Potter\" --wrap -- %command%"
        "LastPlayed"		"1797900618"
    }
    "999"
    {
        "cloud"
        {
            "LaunchOptions"		"memcard-pc-sync nested-invalid"
        }
    }
}
"#;
        let hp = extract_localconfig_launch_options(text, "204120").expect("204120 found");
        assert!(hp.contains("memcard-pc-sync"));
        assert!(hp.contains("Lego Harry Potter"));
        let nested = extract_localconfig_launch_options(text, "999").expect("999 found");
        assert!(nested.is_empty());
        assert!(extract_localconfig_launch_options(text, "12345").is_none());
    }

    #[test]
    fn extract_localconfig_launch_options_handles_shadow_block_and_nested_autocloud() {
        let text = r#"
"UserLocalConfigStore"
{
    "AppOverlay"
    {
        "250760"
        {
            "overlay_enabled"		"1"
        }
    }
    "Software"
    {
        "Valve"
        {
            "Steam"
            {
                "apps"
                {
                    "250760"
                    {
                        "autocloud"
                        {
                            "lastlaunch"		"1700000000"
                        }
                        "LaunchOptions"		"MANGOHUD=1 /home/u/.local/share/memcard-desktop/agents/memcard-pc-sync --game \"Shovel Knight\" --wrap -- %command% -novid"
                    }
                }
            }
        }
    }
}
"#;
        let sk = extract_localconfig_launch_options(text, "250760").expect("250760 found");
        assert!(sk.contains("memcard-pc-sync"));
        assert!(sk.contains("Shovel Knight"));
        assert!(sk.contains("MANGOHUD=1"));
        assert!(sk.contains("-novid"));
    }

    #[test]
    fn batch_rejects_stale_manual_or_ambiguous_games_without_writing() {
        let dir = tempfile::tempdir().unwrap();
        let config = dir.path().join("config.json");
        let mut game = serde_json::json!({
            "name": "Demo", "launcher": "desktop", "save_dirs": [dir.path()]
        });
        let doc = |games: Value| serde_json::json!({"games": games}).to_string();
        let raw = doc(serde_json::json!([game]));
        fs::write(&config, &raw).unwrap();
        let expected = parse_configured_games(&raw).unwrap().remove(0);
        assert_eq!(checked_batch_launcher(&config, "Demo", &expected).unwrap().unwrap(), "desktop");
        let double = doc(serde_json::json!([game, game]));
        game["auto_sync_disabled"] = Value::Bool(true);
        for input in [double, doc(serde_json::json!([game]))] {
            fs::write(&config, &input).unwrap();
            assert!(checked_batch_launcher(&config, "Demo", &expected).is_err());
            assert_eq!(fs::read_to_string(&config).unwrap(), input);
        }
    }

    #[test]
    fn set_pc_game_auto_sync_disabled_updates_config_and_parse_defaults_false() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("config.json");
        let raw = serde_json::json!({
            "games": [
                {
                    "name": "Hades II",
                    "launcher": "steam",
                    "enabled": true,
                    "wrapped": false
                },
                {
                    "name": "Celeste",
                    "launcher": "heroic",
                    "enabled": true,
                    "wrapped": false,
                    "auto_sync_disabled": true
                }
            ]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&raw).unwrap()).unwrap();

        let parsed = parse_configured_games(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert!(!parsed[0].auto_sync_disabled);
        assert!(parsed[1].auto_sync_disabled);

        let launcher = set_pc_game_auto_sync_disabled(&cfg_path, "hades ii", true).unwrap();
        assert_eq!(launcher.as_deref(), Some("steam"));
        let after = parse_configured_games(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert!(after[0].auto_sync_disabled);
        assert!(after[1].auto_sync_disabled);

        let launcher2 = set_pc_game_auto_sync_disabled(&cfg_path, "Hades II", false).unwrap();
        assert_eq!(launcher2.as_deref(), Some("steam"));
        let after2 = parse_configured_games(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert!(!after2[0].auto_sync_disabled);
    }

    #[test]
    fn upsert_preregistered_pc_game_sets_and_clears_preferred_prefix() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("config.json");

        upsert_preregistered_pc_game(
            &cfg_path,
            &PreRegisteredPcGameSpec {
                name: "Demo Game".into(),
                app_id: "123456".into(),
                exe_path: "/games/Demo/Demo.exe".into(),
                shortcuts_vdf_path: "/steam/shortcuts.vdf".into(),
                preferred_prefix_path: Some("/mnt/ssd/prefixes/demo".into()),
                custom_save_paths: vec![],
                wrapped: true,
            },
        )
        .unwrap();
        let v1: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(
            v1["games"][0]["preferred_prefix_path"].as_str(),
            Some("/mnt/ssd/prefixes/demo")
        );

        upsert_preregistered_pc_game(
            &cfg_path,
            &PreRegisteredPcGameSpec {
                name: "Demo Game".into(),
                app_id: "123456".into(),
                exe_path: "/games/Demo/Demo.exe".into(),
                shortcuts_vdf_path: "/steam/shortcuts.vdf".into(),
                preferred_prefix_path: None,
                custom_save_paths: vec![],
                wrapped: true,
            },
        )
        .unwrap();
        let v2: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert!(v2["games"][0].get("preferred_prefix_path").is_none());
    }

    #[test]
    fn ensure_non_steam_shortcut_restores_missing_shortcut_with_prefix_and_proton() {
        let dir = tempfile::tempdir().expect("tempdir");
        let exe_path = dir.path().join("games/REANIMAL/REANIMAL.exe");
        fs::create_dir_all(exe_path.parent().unwrap()).unwrap();
        fs::write(&exe_path, b"MZ").unwrap();

        let steam_root = dir.path().join("Steam");
        let sc_path = steam_root.join("userdata/1/config/shortcuts.vdf");
        fs::create_dir_all(sc_path.parent().unwrap()).unwrap();
        fs::write(
            &sc_path,
            build_sample_shortcuts_vdf(&[(111111, "Other Game", "")]),
        )
        .unwrap();

        let cfg_vdf = steam_root.join("config/config.vdf");
        fs::create_dir_all(cfg_vdf.parent().unwrap()).unwrap();
        fs::write(
            &cfg_vdf,
            "\"InstallConfigStore\"\n{\n\t\"Software\"\n\t{\n\t\t\"Valve\"\n\t\t{\n\t\t\t\"Steam\"\n\t\t\t{\n\t\t\t\t\"CompatToolMapping\"\n\t\t\t\t{\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n",
        )
        .unwrap();

        let cfg_path = dir.path().join("config.json");
        let cfg = serde_json::json!({
            "games": [{
                "name": "Reanimal",
                "launcher": "steam",
                "app_id": "4222491526",
                "app_ids": ["4222491526"],
                "is_non_steam": true,
                "exe_path": exe_path.to_string_lossy(),
                "preferred_prefix_path": "/mnt/hd/prefixes/reanimal",
                "shortcuts_vdf_path": sc_path.to_string_lossy(),
            }]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&cfg).unwrap()).unwrap();

        let restored = ensure_non_steam_shortcut_in_vdf(
            &cfg_path,
            "Reanimal",
            None,
            Some("proton_11"),
            &[sc_path.clone()],
            &[steam_root],
        )
        .expect("restore ok");
        assert_eq!(restored.as_deref(), Some("4222491526"));

        let entries = crate::infrastructure::local::vdf::parse_shortcuts_file(&sc_path).unwrap();
        let entry = entries
            .iter()
            .find(|e| e.app_id == "4222491526")
            .expect("restored shortcut");
        assert_eq!(entry.name, "Reanimal");
        assert!(entry
            .launch_options
            .contains("STEAM_COMPAT_DATA_PATH=\"/mnt/hd/prefixes/reanimal\""));

        let cfg_vdf_text = fs::read_to_string(&cfg_vdf).unwrap();
        assert!(cfg_vdf_text.contains("\"4222491526\""));
        assert!(cfg_vdf_text.contains("\"proton_11\""));
    }

    #[test]
    fn ensure_non_steam_shortcut_relinks_changed_appid_by_exe_or_name() {
        let dir = tempfile::tempdir().expect("tempdir");
        let exe_path = dir.path().join("games/REANIMAL/REANIMAL.exe");
        fs::create_dir_all(exe_path.parent().unwrap()).unwrap();
        fs::write(&exe_path, b"MZ").unwrap();

        let sc_path = dir.path().join("shortcuts.vdf");
        crate::infrastructure::local::vdf::upsert_shortcut_in_vdf(
            &sc_path,
            &crate::infrastructure::local::vdf::ShortcutUpsertSpec {
                app_id: 999999999,
                app_name: "REANIMAL".into(),
                exe: exe_path.to_string_lossy().into_owned(),
                start_dir: exe_path.parent().unwrap().to_string_lossy().into_owned(),
                icon: String::new(),
                launch_options: String::new(),
                tags: vec![],
            },
        )
        .unwrap();

        let cfg_path = dir.path().join("config.json");
        let cfg = serde_json::json!({
            "games": [{
                "name": "Reanimal",
                "launcher": "steam",
                "app_id": "4222491526",
                "app_ids": ["4222491526"],
                "is_non_steam": true,
                "exe_path": exe_path.to_string_lossy(),
                "shortcuts_vdf_path": sc_path.to_string_lossy(),
            }]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&cfg).unwrap()).unwrap();

        let relinked = ensure_non_steam_shortcut_in_vdf(
            &cfg_path,
            "Reanimal",
            None,
            None,
            &[sc_path.clone()],
            &[],
        )
        .expect("relink ok");
        assert_eq!(relinked.as_deref(), Some("999999999"));

        let after_entries =
            crate::infrastructure::local::vdf::parse_shortcuts_file(&sc_path).unwrap();
        assert_eq!(after_entries.len(), 1);

        let after_cfg: Value =
            serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(after_cfg["games"][0]["app_id"].as_str(), Some("999999999"));
        assert!(after_cfg["games"][0]["app_ids"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v.as_str() == Some("999999999")));
    }

    #[test]
    fn ensure_non_steam_shortcut_returns_none_when_exe_missing() {
        let dir = tempfile::tempdir().expect("tempdir");
        let sc_path = dir.path().join("shortcuts.vdf");
        fs::write(
            &sc_path,
            build_sample_shortcuts_vdf(&[(111111, "Other Game", "")]),
        )
        .unwrap();

        let cfg_path = dir.path().join("config.json");
        let cfg = serde_json::json!({
            "games": [{
                "name": "Ghost Game",
                "launcher": "steam",
                "app_id": "4222491526",
                "is_non_steam": true,
                "exe_path": dir.path().join("missing.exe").to_string_lossy(),
                "shortcuts_vdf_path": sc_path.to_string_lossy(),
            }]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&cfg).unwrap()).unwrap();

        let res = ensure_non_steam_shortcut_in_vdf(
            &cfg_path,
            "Ghost Game",
            None,
            None,
            &[sc_path],
            &[],
        )
        .expect("no error");
        assert_eq!(res, None);
    }

    #[test]
    fn numeric_gog_id_does_not_merge_with_a_steam_app_id() {
        let mut games = vec![
            serde_json::json!({"launcher":"heroic", "name":"Example GOG", "app_id":"123"}),
            serde_json::json!({"launcher":"steam", "name":"Other Steam Game", "app_id":"123"}),
        ];
        assert_eq!(deduplicate_pc_games_values(&mut games), 0);
        assert_eq!(games.len(), 2);
    }

    #[test]
    fn deduplicate_pc_games_merges_noisy_preregistered_with_clean_ludusavi() {
        let dir = tempfile::tempdir().expect("tempdir");
        let save_dir = dir.path().join("ultrakill-saves");
        fs::create_dir_all(&save_dir).unwrap();
        let cfg_path = dir.path().join("config.json");
        let cfg = serde_json::json!({
            "games": [
                {
                    "name": "ULTRAKILL SteamRIP com",
                    "launcher": "steam",
                    "app_id": "424242",
                    "app_ids": ["424242"],
                    "is_non_steam": true,
                    "pre_registered": true,
                    "wrapped": true,
                    "auto_sync_disabled": false,
                    "exe_path": "/games/ULTRAKILL/ULTRAKILL.exe",
                    "preferred_prefix_path": "/mnt/ssd/prefixes/ultrakill",
                    "shortcuts_vdf_path": "/steam/shortcuts.vdf",
                    "custom_save_paths": ["/custom/ultrakill"],
                    "save_dirs": [],
                    "process_names": ["ULTRAKILL.exe"]
                },
                {
                    "name": "Ultrakill",
                    "launcher": "ludusavi",
                    "app_id": "",
                    "pre_registered": false,
                    "wrapped": false,
                    "auto_sync_disabled": false,
                    "save_dirs": [save_dir.to_string_lossy()],
                    "process_names": ["ultrakill.exe"]
                }
            ]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&cfg).unwrap()).unwrap();

        let parsed = parse_configured_games(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(parsed.len(), 1);
        assert_eq!(parsed[0].name, "Ultrakill");
        assert_eq!(parsed[0].launcher, "steam");
        assert_eq!(parsed[0].app_id.as_deref(), Some("424242"));
        assert!(parsed[0].accessible);
        assert!(!parsed[0].pre_registered);

        let merged = deduplicate_pc_agent_config(&cfg_path).unwrap();
        assert_eq!(merged, 1);

        let saved: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        let arr = saved["games"].as_array().unwrap();
        assert_eq!(arr.len(), 1);
        assert_eq!(arr[0]["name"].as_str(), Some("Ultrakill"));
        assert_eq!(arr[0]["launcher"].as_str(), Some("steam"));
        assert_eq!(arr[0]["app_id"].as_str(), Some("424242"));
        assert_eq!(
            arr[0]["exe_path"].as_str(),
            Some("/games/ULTRAKILL/ULTRAKILL.exe")
        );
        assert_eq!(
            arr[0]["preferred_prefix_path"].as_str(),
            Some("/mnt/ssd/prefixes/ultrakill")
        );
        assert_eq!(arr[0]["wrapped"].as_bool(), Some(true));
        assert_eq!(arr[0]["pre_registered"].as_bool(), Some(false));
        assert!(arr[0]["custom_save_paths"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v.as_str() == Some("/custom/ultrakill")));
        assert_eq!(deduplicate_pc_agent_config(&cfg_path).unwrap(), 0);
    }

    #[test]
    fn upsert_preregistered_pc_game_reuses_canonical_entry_and_prefers_clean_name() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("config.json");
        let initial = serde_json::json!({
            "games": [{
                "name": "ULTRAKILL SteamRIP com",
                "launcher": "steam",
                "app_id": "111",
                "save_dirs": ["/saves/ultrakill"],
                "pre_registered": false
            }]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&initial).unwrap()).unwrap();

        upsert_preregistered_pc_game(
            &cfg_path,
            &PreRegisteredPcGameSpec {
                name: "Ultrakill".into(),
                app_id: "222".into(),
                exe_path: "/games/ULTRAKILL/ULTRAKILL.exe".into(),
                shortcuts_vdf_path: "/steam/shortcuts.vdf".into(),
                preferred_prefix_path: None,
                custom_save_paths: vec![],
                wrapped: true,
            },
        )
        .unwrap();

        let saved: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        let arr = saved["games"].as_array().unwrap();
        assert_eq!(arr.len(), 1);
        assert_eq!(arr[0]["name"].as_str(), Some("Ultrakill"));
        assert!(arr[0]["app_ids"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v.as_str() == Some("222")));
    }

    #[test]
    fn hydrate_install_dir_save_paths_heals_ultrakill_style_config() {
        let dir = tempfile::tempdir().expect("tempdir");
        let game_root = dir.path().join("MemCardLibrary/pc-games/ULTRAKILL");
        let slot_dir = game_root.join("Saves/Slot1");
        fs::create_dir_all(&slot_dir).unwrap();
        let exe_path = game_root.join("ULTRAKILL.exe");
        fs::write(&exe_path, b"MZ").unwrap();
        fs::write(slot_dir.join("generalprogress.bepis"), b"progress-data").unwrap();

        let manifest_path = dir.path().join("manifest.yaml");
        fs::write(
            &manifest_path,
            "---\nUltrakill:\n  files:\n    \"<root>/steamapps/common/ULTRAKILL/Saves\":\n      tags:\n        - save\n      when:\n        - os: windows\n          store: steam\n",
        )
        .unwrap();

        let cfg_path = dir.path().join("config.json");
        let initial = serde_json::json!({
            "games": [{
                "name": "Ultrakill",
                "launcher": "steam",
                "app_id": "2288937755",
                "save_dirs": [],
                "custom_save_paths": [],
                "pre_registered": true,
                "wrapped": true,
                "exe_path": exe_path.to_string_lossy()
            }]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&initial).unwrap()).unwrap();

        let count = hydrate_install_dir_save_paths_in_config_with_manifest(
            &cfg_path,
            Some(&manifest_path),
        )
        .unwrap();
        assert_eq!(count, 1);

        let parsed = parse_configured_games(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        assert_eq!(parsed.len(), 1);
        assert!(parsed[0].accessible);
        assert!(!parsed[0].pre_registered);
        let expected_saves = game_root.join("Saves").to_string_lossy().into_owned();
        assert_eq!(parsed[0].path.as_deref(), Some(expected_saves.as_str()));
        assert_eq!(parsed[0].custom_save_paths, vec![expected_saves]);

        // Second call is idempotent
        let second = hydrate_install_dir_save_paths_in_config_with_manifest(
            &cfg_path,
            Some(&manifest_path),
        )
        .unwrap();
        assert_eq!(second, 0);
    }

    #[test]
    fn remove_game_from_pc_agent_config_removes_matching_entry_only() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg_path = dir.path().join("config.json");
        let initial = serde_json::json!({
            "games": [
                { "name": "Hades II", "exe_path": "/lib/pc-games/Hades II/Hades2.exe" },
                { "name": "Hollow Knight", "exe_path": "/lib/pc-games/Hollow Knight/HK.exe" }
            ]
        });
        fs::write(&cfg_path, serde_json::to_string_pretty(&initial).unwrap()).unwrap();

        assert!(remove_game_from_pc_agent_config(&cfg_path, "hades ii").unwrap());
        assert!(!remove_game_from_pc_agent_config(&cfg_path, "Hades II").unwrap());

        let updated: Value = serde_json::from_str(&fs::read_to_string(&cfg_path).unwrap()).unwrap();
        let games = updated["games"].as_array().unwrap();
        assert_eq!(games.len(), 1);
        assert_eq!(games[0]["name"].as_str(), Some("Hollow Knight"));
    }
}
