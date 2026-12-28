use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    PrefixAssignInputDto, PrefixAssignResultDto, PrefixCloneInputDto, PrefixCreateInputDto,
    PrefixEntryDto, PrefixHubSnapshotDto, PrefixRemoveInputDto, PrefixRemoveResultDto,
    PrefixRepairResultDto, PrefixSizeDto, ProtonToolDto, ProtonToolSetInputDto,
    ProtonToolSetResultDto,
};
use crate::infrastructure::local::pc_agent::{default_pc_agent_config_path, is_steam_running};
use crate::infrastructure::local::prefix_runtimes::{
    ensure_vcredist_x64_installer_async, install_vcredist_with_proton, is_vcrun2022_installed,
    read_pe_file_version,
};
use crate::infrastructure::local::prefixes;
use crate::infrastructure::local::srm::detect_steam_and_srm;

#[tauri::command]
pub async fn prefix_list_all(
    state: State<'_, Arc<AppState>>,
) -> Result<PrefixHubSnapshotDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || prefixes::build_prefix_hub_snapshot(&state).map_err(Into::into))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_compute_sizes(
    state: State<'_, Arc<AppState>>,
    paths: Option<Vec<String>>,
) -> Result<Vec<PrefixSizeDto>, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        prefixes::compute_and_cache_prefix_sizes(&state, paths.as_deref()).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_list_proton_tools() -> Result<Vec<ProtonToolDto>, CommandErrorDto> {
    tokio::task::spawn_blocking(|| {
        let det = detect_steam_and_srm(&[], None);
        let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
        Ok(prefixes::list_installed_proton_tools(&steam_roots))
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_create(
    state: State<'_, Arc<AppState>>,
    input: PrefixCreateInputDto,
) -> Result<PrefixEntryDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        prefixes::create_prefix_command(&state, input).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

async fn shutdown_steam_gracefully_async() -> Result<(), CommandErrorDto> {
    if !is_steam_running() {
        return Ok(());
    }
    let _ = tokio::task::spawn_blocking(|| {
        let mut cmd = std::process::Command::new("steam");
        cmd.arg("-shutdown")
            .env_remove("LD_PRELOAD")
            .env_remove("LD_LIBRARY_PATH")
            .env_remove("APPIMAGE")
            .env_remove("APPDIR")
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null());
        let _ = cmd.spawn();
    })
    .await;

    let mut closed = false;
    for _ in 0..60 {
        if !is_steam_running() {
            closed = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
    }
    if closed {
        tokio::time::sleep(Duration::from_millis(1200)).await;
    }
    if !closed || is_steam_running() {
        return Err(DomainError::Validation(
            "A Steam ainda está em execução. Feche-a manualmente ou enfileire a alteração."
                .to_string(),
        )
        .to_dto());
    }
    Ok(())
}

#[tauri::command]
pub async fn prefix_set_proton_tool(
    state: State<'_, Arc<AppState>>,
    input: ProtonToolSetInputDto,
) -> Result<ProtonToolSetResultDto, CommandErrorDto> {
    if input.close_steam_first {
        shutdown_steam_gracefully_async().await?;
    }
    let state_arc = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        prefixes::set_game_proton_tool_sync(&state_arc, input).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_assign_game(
    state: State<'_, Arc<AppState>>,
    input: PrefixAssignInputDto,
) -> Result<PrefixAssignResultDto, CommandErrorDto> {
    let state_arc = Arc::clone(&state);

    if input.close_steam_first {
        shutdown_steam_gracefully_async().await?;
    }

    let want_pull = input.save_strategy == "pull_from_server";
    let game_name_for_pull = input.game_name.clone();
    let st_for_sync = Arc::clone(&state_arc);
    let mut result = tokio::task::spawn_blocking(move || {
        prefixes::assign_game_prefix_sync(&st_for_sync, input)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
    .map_err(CommandErrorDto::from)?;

    if want_pull {
        match use_cases::pc_agent_force_pull(&state_arc, &game_name_for_pull, None).await {
            Ok(_) => result.pulled_from_server = true,
            Err(err) => result.warnings.push(format!(
                "Prefixo aplicado, mas não foi possível puxar do servidor agora: {err}"
            )),
        }
    }

    // Verifica e instala automaticamente o Microsoft Visual C++ 2015-2022 Redistributable (x64) se ausente.
    if !result.queued_for_steam_close {
        let binding_for_rt = result.binding.clone();
        let rt_lookup = tokio::task::spawn_blocking(move || {
            let det = detect_steam_and_srm(&[], None);
            let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
            let srm_dir = det.srm_user_data_dirs.first().map(PathBuf::from);
            let (eff_pfx, proton_dir, steam_client) = prefixes::resolve_effective_prefix_and_proton(
                &binding_for_rt,
                &steam_roots,
                srm_dir.as_deref(),
            );
            let (_, game_dir) = prefixes::resolve_game_steam_context(
                &binding_for_rt.game_name,
                binding_for_rt.app_id.as_deref(),
                &steam_roots,
                Some(&default_pc_agent_config_path()),
            );
            let needs_vcrun = eff_pfx
                .as_deref()
                .map(|p| !is_vcrun2022_installed(p))
                .unwrap_or(false);
            (steam_roots, eff_pfx, proton_dir, steam_client, game_dir, needs_vcrun)
        })
        .await;

        if let Ok((steam_roots, Some(eff_pfx), Some(proton_dir), Some(steam_client), game_dir, needs_vcrun)) = rt_lookup {
            if !needs_vcrun {
                result.runtime_status = Some("already_installed".to_string());
                state_arc.logger.info(
                    Some("prefix-runtime"),
                    &format!(
                        "VC++ 2015-2022 nativo já instalado em {} ({}).",
                        eff_pfx.display(),
                        result.binding.game_name
                    ),
                );
            } else {
                state_arc.logger.info(
                    Some("prefix-runtime"),
                    &format!(
                        "VC++ 2015-2022 nativo ausente em {} ({}); iniciando instalação automática via {}.",
                        eff_pfx.display(),
                        result.binding.game_name,
                        proton_dir.display()
                    ),
                );
                match ensure_vcredist_x64_installer_async(
                    &state_arc.data_dir,
                    &steam_roots,
                    game_dir.as_deref(),
                )
                .await
                {
                    Ok(installer) => {
                        let ver_label = read_pe_file_version(&installer)
                            .map(|(maj, min, build, rev)| format!("{maj}.{min}.{build}.{rev}"))
                            .unwrap_or_else(|| "desconhecida".to_string());
                        state_arc.logger.info(
                            Some("prefix-runtime"),
                            &format!(
                                "Instalador VC++ 2015-2022 selecionado: {} (versão PE {ver_label}).",
                                installer.display()
                            ),
                        );
                        let app_id_clone = result.binding.app_id.clone();
                        let eff_pfx_for_log = eff_pfx.clone();
                        let install_res = tokio::task::spawn_blocking(move || {
                            install_vcredist_with_proton(
                                &eff_pfx,
                                &proton_dir,
                                &steam_client,
                                app_id_clone.as_deref(),
                                &installer,
                            )
                        })
                        .await;
                        match install_res {
                            Ok(Ok(true)) => {
                                result.runtime_provisioned = true;
                                result.runtime_status = Some("installed_vcrun2022".to_string());
                                state_arc.logger.info(
                                    Some("prefix-runtime"),
                                    &format!(
                                        "VC++ 2015-2022 nativo instalado e verificado em {}.",
                                        eff_pfx_for_log.display()
                                    ),
                                );
                            }
                            Ok(Ok(false)) => {
                                result.runtime_provisioned = false;
                                result.runtime_status = Some("failed".to_string());
                                let msg = "Prefixo aplicado, mas as DLLs nativas do Visual C++ 2015-2022 não foram confirmadas no prefixo.";
                                result.warnings.push(msg.to_string());
                                state_arc.logger.warn(Some("prefix-runtime"), msg);
                            }
                            Ok(Err(err)) => {
                                result.runtime_provisioned = false;
                                result.runtime_status = Some("failed".to_string());
                                let msg = format!(
                                    "Prefixo aplicado, mas a instalação automática do Visual C++ 2015-2022 falhou: {err}"
                                );
                                state_arc.logger.warn(Some("prefix-runtime"), &msg);
                                result.warnings.push(msg);
                            }
                            Err(err) => {
                                result.runtime_provisioned = false;
                                result.runtime_status = Some("failed".to_string());
                                let msg = format!(
                                    "Prefixo aplicado, mas houve erro interno ao instalar Visual C++ 2015-2022: {err}"
                                );
                                state_arc.logger.warn(Some("prefix-runtime"), &msg);
                                result.warnings.push(msg);
                            }
                        }
                    }
                    Err(err) => {
                        result.runtime_provisioned = false;
                        result.runtime_status = Some("failed".to_string());
                        let msg = format!(
                            "Prefixo aplicado, mas não foi possível obter o Visual C++ 2015-2022 automaticamente: {err}"
                        );
                        state_arc.logger.warn(Some("prefix-runtime"), &msg);
                        result.warnings.push(msg);
                    }
                }
            }
        }
    }

    Ok(result)
}

#[tauri::command]
pub async fn prefix_clone(
    state: State<'_, Arc<AppState>>,
    input: PrefixCloneInputDto,
) -> Result<PrefixEntryDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        prefixes::clone_prefix_command(&state, input).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_repair(prefix_path: String) -> Result<PrefixRepairResultDto, CommandErrorDto> {
    tokio::task::spawn_blocking(move || {
        prefixes::repair_prefix_command(&prefix_path).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_remove(
    state: State<'_, Arc<AppState>>,
    input: PrefixRemoveInputDto,
) -> Result<PrefixRemoveResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        prefixes::remove_prefix_command(&state, input).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn prefix_open_dir(prefix_path: String) -> Result<(), CommandErrorDto> {
    tokio::task::spawn_blocking(move || prefixes::open_prefix_dir(&prefix_path).map_err(Into::into))
        .await
        .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}
