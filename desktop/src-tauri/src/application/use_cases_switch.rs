use std::time::Duration;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    OperationRecordDto, SwitchAgentConfigInputDto, SwitchAgentStatusDto,
    CREDENTIAL_REF_WEBDAV_PASSWORD,
};
use crate::infrastructure::local::switch_agent::{
    default_switch_agent_binary_path, default_switch_agent_config_path,
    default_switch_agent_state_dir, ensure_default_switch_sync_config,
    inspect_switch_agent_with_resources, install_persistent_switch_agent,
    is_switch_missing_local_mapping_error, list_switch_game_profiles, provision_rclone_jksv_remote,
    read_switch_remote_name, run_switch_agent_command, run_switch_agent_resolved,
    set_switch_game_profile_with_auto_emulators, set_switch_watch_service_enabled,
    summarize_switch_profile_output, write_switch_sync_config,
};

async fn blocking<T, F>(f: F) -> AppResult<T>
where
    T: Send + 'static,
    F: FnOnce() -> AppResult<T> + Send + 'static,
{
    tokio::task::spawn_blocking(f)
        .await
        .map_err(|err| DomainError::Unexpected(format!("Tarefa interna interrompida: {err}")))?
}

pub fn switch_agent_status(state: &AppState) -> SwitchAgentStatusDto {
    let res_dir = state.resource_dir();
    inspect_switch_agent_with_resources(
        &default_switch_agent_config_path(),
        &default_switch_agent_state_dir(),
        &default_switch_agent_binary_path(),
        res_dir.as_deref(),
    )
}

pub fn switch_agent_install_persistent(state: &AppState) -> AppResult<SwitchAgentStatusDto> {
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    let msg = install_persistent_switch_agent(&binary, res_dir.as_deref())?;
    state.logger.info(None, &msg);
    Ok(switch_agent_status(state))
}

pub async fn switch_agent_configure(
    state: &AppState,
    input: SwitchAgentConfigInputDto,
) -> AppResult<SwitchAgentStatusDto> {
    let cfg_path = default_switch_agent_config_path();
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();

    if input.provision_rclone_remote {
        let repo = state.repo.clone();
        let creds = state.credentials.clone();
        let cfg_for_remote = cfg_path.clone();
        blocking(move || {
            let profile = repo.get_webdav_profile()?.ok_or_else(|| {
                DomainError::Validation(
                    "Conecte o WebDAV em Outras integrações antes de configurar o remote rclone automaticamente."
                        .to_string(),
                )
            })?;
            let password = creds
                .get(CREDENTIAL_REF_WEBDAV_PASSWORD)?
                .ok_or_else(|| {
                    DomainError::Validation(
                        "Senha WebDAV não encontrada no cofre do sistema. Salve o WebDAV novamente em Outras integrações."
                            .to_string(),
                    )
                })?;
            let remote_name = read_switch_remote_name(&cfg_for_remote);
            provision_rclone_jksv_remote(&remote_name, &profile.base_url, &profile.username, &password)
        })
        .await?;
    }

    let cfg_save = cfg_path.clone();
    let input_save = input.clone();
    blocking(move || write_switch_sync_config(&cfg_save, &input_save)).await?;

    let status_before = inspect_switch_agent_with_resources(
        &cfg_path,
        &default_switch_agent_state_dir(),
        &binary,
        res_dir.as_deref(),
    );
    if !status_before.persistent_installed && status_before.source == "bundled" {
        let bin_clone = binary.clone();
        let res_clone = res_dir.clone();
        let _ = blocking(move || {
            install_persistent_switch_agent(&bin_clone, res_clone.as_deref())
        })
        .await;
    }

    state
        .logger
        .info(None, "Configuração de Nativos / Recompilados (switch-sync.json) atualizada.");
    Ok(switch_agent_status(state))
}

pub async fn switch_agent_run_scan(state: &AppState) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "switch_agent_scan",
            Some("switch-agent"),
            "Detectando Nativos / Recompilados neste PC",
        )
    })
    .await?;
    let cfg_path = default_switch_agent_config_path();
    if let Err(err) = blocking(move || ensure_default_switch_sync_config(&cfg_path)).await {
        guard.fail(&err);
        return Err(err);
    }
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    match run_switch_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &["--scan", "--no-auto-update"],
        Duration::from_secs(150),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn switch_agent_run_sync(
    state: &AppState,
    game_name: Option<&str>,
    mode: Option<&str>,
) -> AppResult<OperationRecordDto> {
    let mode_clean = mode
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_ascii_lowercase)
        .unwrap_or_else(|| "sync".to_string());
    if !matches!(mode_clean.as_str(), "sync" | "pull" | "push") {
        return Err(DomainError::Validation(
            "Modo de sincronização inválido (use sync, pull ou push).".to_string(),
        ));
    }
    if !default_switch_agent_config_path().is_file() {
        return Err(DomainError::Validation(
            "Sincronização de Nativos / Recompilados ainda não está configurada neste PC. Abra Jogos no PC → Nativos / Recompilados para configurar."
                .to_string(),
        ));
    }
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "switch_agent_sync",
            Some("switch-agent"),
            "Sincronizando saves de Nativos / Recompilados",
        )
    })
    .await?;
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    let trimmed_game = game_name.map(str::trim).filter(|s| !s.is_empty());
    let args: Vec<&str> = match (trimmed_game, mode_clean.as_str()) {
        (Some(name), "pull") => vec!["--game", name, "--pull", "--no-auto-update"],
        (Some(name), "push") => vec!["--game", name, "--push", "--no-auto-update"],
        (Some(name), _) => vec!["--game", name, "--no-auto-update"],
        (None, "pull") => vec!["--pull", "--no-auto-update"],
        (None, "push") => vec!["--push", "--no-auto-update"],
        (None, _) => vec!["--no-auto-update"],
    };
    match run_switch_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &args,
        Duration::from_secs(180),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn switch_agent_force_pull(
    state: &AppState,
    game_name: &str,
) -> AppResult<OperationRecordDto> {
    let trimmed = game_name.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Informe o nome do jogo para baixar da nuvem.".to_string(),
        ));
    }
    if !default_switch_agent_config_path().is_file() {
        return Err(DomainError::Validation(
            "Sincronização de Nativos / Recompilados ainda não está configurada neste PC. Abra Jogos no PC → Nativos / Recompilados para configurar."
                .to_string(),
        ));
    }
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "switch_agent_sync",
            Some("switch-agent"),
            "Forçando download da nuvem (Nativos / Recompilados)",
        )
    })
    .await?;
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    match run_switch_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &["--game", trimmed, "--force-pull", "--no-auto-update"],
        Duration::from_secs(180),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn switch_agent_force_push(
    state: &AppState,
    game_name: &str,
) -> AppResult<OperationRecordDto> {
    let trimmed = game_name.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation(
            "Informe o nome do jogo para enviar deste PC para a nuvem.".to_string(),
        ));
    }
    if !default_switch_agent_config_path().is_file() {
        return Err(DomainError::Validation(
            "Sincronização de Nativos / Recompilados ainda não está configurada neste PC. Abra Jogos no PC → Nativos / Recompilados para configurar."
                .to_string(),
        ));
    }
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "switch_agent_sync",
            Some("switch-agent"),
            "Forçando envio deste PC para a nuvem",
        )
    })
    .await?;
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    match run_switch_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &["--game", trimmed, "--force-push", "--no-auto-update"],
        Duration::from_secs(180),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn switch_agent_install_wrappers(
    state: &AppState,
    _include_emulators: bool,
) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "switch_agent_wrappers",
            Some("switch-agent"),
            "Ativando wrappers (Menu + Steam) para Nativos / Recompilados",
        )
    })
    .await?;
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    let status = inspect_switch_agent_with_resources(
        &default_switch_agent_config_path(),
        &default_switch_agent_state_dir(),
        &binary,
        res_dir.as_deref(),
    );
    if status.needs_install_or_update {
        let bin_clone = binary.clone();
        let res_clone = res_dir.clone();
        if let Err(err) = blocking(move || {
            install_persistent_switch_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
        })
        .await
        {
            guard.fail(&err);
            return Err(err);
        }
    }
    let args: &[&str] = &["--install-wrappers", "--no-auto-update"];
    match run_switch_agent_command(&binary, args, Duration::from_secs(120), guard.cancel.clone())
        .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn switch_agent_remove_wrappers(state: &AppState) -> AppResult<OperationRecordDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "switch_agent_wrappers",
            Some("switch-agent"),
            "Removendo wrappers .desktop (Nativos / Recompilados)",
        )
    })
    .await?;
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    if !binary.is_file() {
        let bin_clone = binary.clone();
        let res_clone = res_dir.clone();
        if let Err(err) = blocking(move || {
            install_persistent_switch_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
        })
        .await
        {
            guard.fail(&err);
            return Err(err);
        }
    }
    match run_switch_agent_command(
        &binary,
        &["--unwrap"],
        Duration::from_secs(60),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => Ok(guard.complete("Concluído", Some(output))),
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn switch_agent_set_watch_service(
    state: &AppState,
    enabled: bool,
) -> AppResult<SwitchAgentStatusDto> {
    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    if enabled {
        let status = inspect_switch_agent_with_resources(
            &default_switch_agent_config_path(),
            &default_switch_agent_state_dir(),
            &binary,
            res_dir.as_deref(),
        );
        if status.needs_install_or_update {
            let bin_clone = binary.clone();
            let res_clone = res_dir.clone();
            blocking(move || {
                install_persistent_switch_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
            })
            .await?;
        }
    }
    let bin_clone = binary.clone();
    let msg = blocking(move || set_switch_watch_service_enabled(&bin_clone, enabled)).await?;
    state.logger.info(None, &msg);
    Ok(switch_agent_status(state))
}

pub async fn switch_agent_list_game_profiles(
    _state: &AppState,
    jksv_folder: &str,
) -> AppResult<Vec<String>> {
    let cfg_path = default_switch_agent_config_path();
    let folder = jksv_folder.trim().to_string();
    blocking(move || list_switch_game_profiles(&cfg_path, &folder)).await
}

pub async fn switch_agent_set_game_profile(
    state: &AppState,
    jksv_folder: &str,
    profile: &str,
    sync_now: bool,
) -> AppResult<OperationRecordDto> {
    let clean_folder = jksv_folder.trim().trim_matches('/').to_string();
    let clean_profile = profile.trim().to_string();
    if clean_folder.is_empty() {
        return Err(DomainError::Validation(
            "Informe a pasta JKSV do jogo.".to_string(),
        ));
    }

    let ops = state.operations.clone();
    let label_prof = if clean_profile.is_empty() {
        "padrão/auto".to_string()
    } else {
        clean_profile.clone()
    };
    let start_msg = format!("Trocando perfil de '{clean_folder}' para '{label_prof}'");
    let guard = blocking(move || {
        ops.begin("switch_agent_sync", Some("switch-agent"), &start_msg)
    })
    .await?;

    let cfg_path = default_switch_agent_config_path();
    let folder_for_cfg = clean_folder.clone();
    let profile_for_cfg = clean_profile.clone();
    let (_effective_profile, _has_local_mapping_sources) = match blocking(move || {
        set_switch_game_profile_with_auto_emulators(
            &cfg_path,
            &folder_for_cfg,
            &profile_for_cfg,
            &[],
        )
    })
    .await
    {
        Ok(res) => res,
        Err(err) => {
            guard.fail(&err);
            return Err(err);
        }
    };

    if !sync_now {
        let msg = format!(
            "Perfil de '{clean_folder}' salvo como '{label_prof}' (sem sincronizar agora)."
        );
        state.logger.info(None, &msg);
        return Ok(guard.complete("Perfil salvo", Some(msg)));
    }

    let binary = default_switch_agent_binary_path();
    let res_dir = state.resource_dir();
    let status = inspect_switch_agent_with_resources(
        &default_switch_agent_config_path(),
        &default_switch_agent_state_dir(),
        &binary,
        res_dir.as_deref(),
    );
    if status.needs_install_or_update && status.persistent_installed {
        let bin_clone = binary.clone();
        let res_clone = res_dir.clone();
        let _ = blocking(move || {
            install_persistent_switch_agent(&bin_clone, res_clone.as_deref()).map(|_| ())
        })
        .await;
    }

    // Sempre força pull (com backup local automático do save anterior) ao trocar perfil:
    // evita que save recém-criado seja ignorado pelo debounce ou sobrescreva o perfil da nuvem.
    let args: Vec<&str> = vec![
        "--game",
        &clean_folder,
        "--force-pull",
        "--no-remote-config",
        "--no-auto-update",
    ];

    match run_switch_agent_resolved(
        &binary,
        res_dir.as_deref(),
        &args,
        Duration::from_secs(180),
        guard.cancel.clone(),
    )
    .await
    {
        Ok(output) => {
            if !output.trim().is_empty() {
                state.logger.info(None, &output);
            }
            let msg = summarize_switch_profile_output(&output, &clean_folder, &label_prof);
            Ok(guard.complete("Concluído", Some(msg)))
        }
        Err(err) => {
            if is_switch_missing_local_mapping_error(&err) {
                let msg = format!(
                    "Perfil '{label_prof}' salvo para '{clean_folder}'! Porém este jogo ainda não tem pasta de recomp detectada neste PC — abra Jogos no PC → Nativos / Recompilados para procurar ou adicionar a pasta manualmente."
                );
                state.logger.info(None, &msg);
                return Ok(guard.complete("Perfil salvo (sem pasta local)", Some(msg)));
            }
            guard.fail(&err);
            Err(err)
        }
    }
}
