//! Explicitly linked Linux games only. The agent owns locking, credentials and review checks.
use crate::domain::errors::{AppResult, CommandErrorDto, DomainError};
use crate::infrastructure::local::{pc_agent, switch_agent};
use serde_json::{json, Value};
use std::{fs, path::Path, process::Command};

fn linked_games(agent: &str, state: &Path) -> AppResult<Vec<Value>> {
    let dir = state.join("save-sets");
    let mut games = Vec::new();
    if !dir.exists() || dir.is_symlink() {
        return Ok(games);
    }
    for entry in fs::read_dir(dir)
        .map_err(|e| DomainError::Unexpected(e.to_string()))?
        .flatten()
    {
        let folder = entry.path();
        let file = folder.join("binding.json");
        if folder.is_symlink()
            || file.is_symlink()
            || !file.is_file()
            || !file.metadata().is_ok_and(|m| m.len() < 65536)
        {
            continue;
        }
        let Some(record) = fs::read(file)
            .ok()
            .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
        else {
            continue;
        };
        if let (Some(game), Some(profile), Some(player)) = (
            record["game"].as_str(),
            record["profile"].as_str(),
            record["player"].as_str(),
        ) {
            games.push(json!({"agent":agent,"game":game,"profile":profile,"player":player}));
        }
    }
    Ok(games)
}

fn bindings() -> AppResult<Vec<Value>> {
    let mut games = Vec::new();
    for (name, config, default) in [
        (
            "pc",
            pc_agent::default_pc_agent_config_path(),
            pc_agent::default_pc_agent_state_dir(),
        ),
        (
            "switch",
            switch_agent::default_switch_agent_config_path(),
            switch_agent::default_switch_agent_state_dir(),
        ),
    ] {
        let Some(cfg) = fs::read(config)
            .ok()
            .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
        else {
            continue;
        };
        let state = cfg["state_dir"]
            .as_str()
            .filter(|s| !s.is_empty())
            .map(pc_agent::expand_tilde)
            .unwrap_or(default);
        games.extend(linked_games(name, &state)?);
    }
    Ok(games)
}

#[tauri::command]
pub async fn list_save_sets() -> Result<Vec<Value>, CommandErrorDto> {
    tokio::task::spawn_blocking(bindings)
        .await
        .map_err(|e| DomainError::Unexpected(e.to_string()).to_dto())?
        .map_err(Into::into)
}

fn agent_command(agent: &str, game: &str) -> AppResult<Command> {
    pc_agent::validate_game_name_arg(game)?;
    let (bin, config) = match agent {
        "pc" => (
            pc_agent::default_pc_agent_binary_path(),
            pc_agent::default_pc_agent_config_path(),
        ),
        "switch" => (
            switch_agent::default_switch_agent_binary_path(),
            switch_agent::default_switch_agent_config_path(),
        ),
        _ => return Err(DomainError::Validation("Agente inválido.".into())),
    };
    if !bin.is_file() || bin.is_symlink() {
        return Err(DomainError::Validation(
            "Reinstale o agente em Este PC.".into(),
        ));
    }
    let mut cmd = Command::new(bin);
    pc_agent::sanitize_std_command(&mut cmd);
    cmd.arg("--config")
        .arg(config)
        .arg(format!("--game={game}"));
    Ok(cmd)
}

fn run_agent(mut cmd: Command) -> AppResult<Vec<u8>> {
    let response = cmd
        .output()
        .map_err(|e| DomainError::Unexpected(e.to_string()))?;
    if !response.status.success() {
        let reason = String::from_utf8_lossy(&response.stdout);
        return Err(DomainError::Validation(if reason.trim().is_empty() {
            "Confira a instalação do agente e feche o jogo.".into()
        } else {
            reason.trim().chars().take(300).collect()
        }));
    }
    Ok(response.stdout)
}

fn valid_profile(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 64
        && value.bytes().enumerate().all(|(i, b)| {
            b.is_ascii_lowercase() || b.is_ascii_digit() || (i > 0 && matches!(b, b'-' | b'_'))
        })
}

#[tauri::command]
pub async fn link_save_set(
    agent: String,
    game: String,
    game_id: u64,
    player: String,
    profile: String,
    format: String,
    root: String,
    extra_roots: Option<Vec<String>>,
) -> Result<(), CommandErrorDto> {
    tokio::task::spawn_blocking(move || -> AppResult<()> {
        let extra_roots = extra_roots.unwrap_or_default();
        if extra_roots.len() > 15
            || (agent != "pc" && !extra_roots.is_empty())
            || extra_roots.iter().any(|path| !Path::new(path).is_absolute())
            || game_id == 0
            || !valid_profile(&player)
            || !valid_profile(&profile)
            || !matches!(format.as_str(), "raw-v1" | "retroarch-sram-v1" | "jksv-v1")
            || !Path::new(&root).is_absolute()
        {
            return Err(DomainError::Validation(
                "Confira a pasta e o perfil selecionados.".into(),
            ));
        }
        let mut cmd = agent_command(&agent, &game)?;
        cmd.arg(format!("--bind-set={game_id}"))
            .arg(format!("--set-player={player}"))
            .arg(format!("--set-profile={profile}"))
            .arg(format!("--set-format={format}"))
            .arg(format!("--bind-root={root}"));
        for path in extra_roots {
            cmd.arg(format!("--bind-root={path}"));
        }
        run_agent(cmd)?;
        Ok(())
    })
    .await
    .map_err(|e| DomainError::Unexpected(e.to_string()).to_dto())?
    .map_err(Into::into)
}

fn review(
    agent: String,
    game: String,
    choice: Option<String>,
    review_id: Option<String>,
    import_from: Option<String>,
) -> AppResult<Value> {
    let mut cmd = agent_command(&agent, &game)?;
    if !bindings()?
        .iter()
        .any(|g| g["agent"] == agent && g["game"] == game)
    {
        return Err(DomainError::Validation(
            "O vínculo mudou. Reabra Pendências.".into(),
        ));
    }
    if let Some(source) = &import_from {
        if !Path::new(source).is_absolute() || choice.as_deref().is_some_and(|s| s != "import") {
            return Err(DomainError::Validation(
                "Selecione uma pasta de origem.".into(),
            ));
        }
        cmd.arg(format!("--import-from={source}"));
    }
    match (choice.as_deref(), review_id.as_deref()) {
        (None, None) => {
            cmd.arg("--review-set");
        }
        (Some(action @ ("local" | "remote" | "undo" | "import")), Some(id))
            if (action != "import" || import_from.is_some())
                && id.len() == 64
                && id.bytes().all(|b| b.is_ascii_hexdigit()) =>
        {
            cmd.args(["--choose-set", action, "--review-id", id]);
        }
        _ => {
            return Err(DomainError::Validation(
                "Revise as versões novamente.".into(),
            ))
        }
    }
    let response = run_agent(cmd)?;
    if choice.is_some() {
        return Ok(Value::Null);
    }
    serde_json::from_slice(&response)
        .map_err(|_| DomainError::Unexpected("O agente não retornou uma comparação válida.".into()))
}

#[tauri::command]
pub async fn review_save_set(
    agent: String,
    game: String,
    choice: Option<String>,
    review_id: Option<String>,
    import_from: Option<String>,
) -> Result<Value, CommandErrorDto> {
    tokio::task::spawn_blocking(move || review(agent, game, choice, review_id, import_from))
        .await
        .map_err(|e| DomainError::Unexpected(e.to_string()).to_dto())?
        .map_err(Into::into)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_only_portable_identifiers() {
        for invalid in ["", "-main", "two/players", "A", "full name"] {
            assert!(!valid_profile(invalid));
        }
        assert!(valid_profile("player-1_a"));
    }

    #[test]
    fn exposes_only_the_local_game_and_profile() {
        let root = tempfile::tempdir().unwrap();
        let dir = root.path().join("save-sets/demo");
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("binding.json"), br#"{"server":"private","roots":["private"],"player":"a","profile":"one","game":"Test"}"#).unwrap();
        assert_eq!(
            linked_games("pc", root.path()).unwrap(),
            vec![json!({"agent":"pc","game":"Test","player":"a","profile":"one"})]
        );
    }
}
