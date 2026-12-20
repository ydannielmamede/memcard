use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde_json::Value;
use tokio::io::{AsyncRead, AsyncReadExt};
use tokio::process::Command;
use tokio_util::sync::CancellationToken;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{PcAgentStatusDto, PcConfiguredGameDto};
use crate::domain::redaction::redact_secrets;

const MAX_CONFIG_BYTES: u64 = 4 * 1024 * 1024;
const MAX_COMMAND_OUTPUT_BYTES: usize = 64 * 1024;
const MAX_GAME_NAME_LEN: usize = 200;

fn home_dir() -> PathBuf {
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

fn expand_tilde(raw: &str) -> PathBuf {
    if let Some(rest) = raw.strip_prefix("~/") {
        return home_dir().join(rest);
    }
    if raw == "~" {
        return home_dir();
    }
    PathBuf::from(raw)
}

fn is_executable(path: &Path) -> bool {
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

        out.push(PcConfiguredGameDto {
            name: name.to_string(),
            enabled,
            wrapped,
            launcher,
            path,
            accessible,
        });
    }
    Ok(out)
}

/// Inspeciona o agente de PC local em modo somente leitura.
pub fn inspect_pc_agent(
    config_path: &Path,
    state_dir: &Path,
    binary_path: &Path,
) -> PcAgentStatusDto {
    let installed = is_executable(binary_path);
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

    let message = if let Some(warning) = config_warning {
        warning
    } else if !installed {
        "Agente PC não encontrado ou sem permissão de execução.".to_string()
    } else if !config_exists {
        "Agente PC instalado, mas config.json ainda não foi criado.".to_string()
    } else if games.is_empty() {
        "Agente PC pronto; nenhum jogo configurado.".to_string()
    } else {
        let accessible_count = games.iter().filter(|g| g.accessible).count();
        format!(
            "Agente PC pronto ({}/{} jogo(s) com caminho acessível).",
            accessible_count,
            games.len()
        )
    };

    PcAgentStatusDto {
        installed,
        binary_path: if installed {
            Some(binary_path.to_string_lossy().into_owned())
        } else {
            None
        },
        config_path: config_path.to_string_lossy().into_owned(),
        config_exists,
        state_dir: state_dir.to_string_lossy().into_owned(),
        games,
        message,
    }
}

fn validate_pc_agent_args(args: &[&str]) -> AppResult<()> {
    match args {
        ["--status"] | ["--scan"] | ["--sync"] => Ok(()),
        ["--game", name, "--sync"] => {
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

    let mut child = Command::new(binary_path)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true)
        .spawn()
        .map_err(|err| match err.kind() {
            std::io::ErrorKind::NotFound | std::io::ErrorKind::PermissionDenied => {
                DomainError::AgentNotInstalled(format!(
                    "Não foi possível executar o agente PC em {}: {err}",
                    binary_path.display()
                ))
            }
            _ => DomainError::Unexpected(format!(
                "Falha ao iniciar o agente PC: {}",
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
            return Err(DomainError::Cancelled("Execução do agente PC cancelada.".into()));
        }
        _ = tokio::time::sleep(timeout) => {
            let _ = child.kill().await;
            let _ = child.wait().await;
            stdout_task.abort();
            stderr_task.abort();
            return Err(DomainError::Timeout("Tempo limite excedido ao executar o agente PC.".into()));
        }
        res = child.wait() => {
            res.map_err(|err| {
                DomainError::Unexpected(format!(
                    "Falha ao aguardar o agente PC: {}",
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
            "Agente PC falhou (código {code}): {}",
            sanitized.trim()
        )));
    }

    Ok(sanitized)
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
        assert!(validate_pc_agent_args(&["--sync"]).is_ok());
        assert!(validate_pc_agent_args(&["--game", "Hades II", "--sync"]).is_ok());

        for bad in [
            &[][..],
            &["--watch"],
            &["--install-wrappers"],
            &["--status", "--extra"],
            &["--game", "-bad", "--sync"],
            &["--game", "Hades\nII", "--sync"],
            &["--game", "", "--sync"],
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
}
