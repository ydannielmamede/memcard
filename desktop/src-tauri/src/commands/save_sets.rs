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

fn review(
    agent: String,
    game: String,
    choice: Option<String>,
    review_id: Option<String>,
) -> AppResult<Value> {
    pc_agent::validate_game_name_arg(&game)?;
    let (bin, config) = match agent.as_str() {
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
    if !bin.is_file()
        || bin.is_symlink()
        || !bindings()?
            .iter()
            .any(|g| g["agent"] == agent && g["game"] == game)
    {
        return Err(DomainError::Validation(
            "O vínculo mudou. Reabra Pendências.".into(),
        ));
    }
    let mut cmd = Command::new(bin);
    pc_agent::sanitize_std_command(&mut cmd);
    cmd.arg("--config")
        .arg(config)
        .arg(format!("--game={game}"));
    match (choice.as_deref(), review_id.as_deref()) {
        (None, None) => {
            cmd.arg("--review-set");
        }
        (Some(action @ ("local" | "remote" | "undo")), Some(id))
            if id.len() == 64 && id.bytes().all(|b| b.is_ascii_hexdigit()) =>
        {
            cmd.args(["--choose-set", action, "--review-id", id]);
        }
        _ => {
            return Err(DomainError::Validation(
                "Revise as versões novamente.".into(),
            ))
        }
    }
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
    if choice.is_some() {
        return Ok(Value::Null);
    }
    serde_json::from_slice(&response.stdout)
        .map_err(|_| DomainError::Unexpected("O agente não retornou uma comparação válida.".into()))
}

#[tauri::command]
pub async fn review_save_set(
    agent: String,
    game: String,
    choice: Option<String>,
    review_id: Option<String>,
) -> Result<Value, CommandErrorDto> {
    tokio::task::spawn_blocking(move || review(agent, game, choice, review_id))
        .await
        .map_err(|e| DomainError::Unexpected(e.to_string()).to_dto())?
        .map_err(Into::into)
}

#[cfg(test)]
mod tests {
    use super::*;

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
