use std::path::Path;
use std::process::Stdio;

use chrono::Utc;
use uuid::Uuid;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    LegacyGameDirDto, LibraryStatus, OperationRecordDto, OperationStatus, SrmLibrarySuggestionDto,
    StorageLibraryCreateInputDto, StorageLibraryDto, StorageLibraryScanResultDto,
    StorageLibrarySyncResultDto, StorageLibraryUpdateInputDto, StoragePrefixProvisionResultDto,
    SystemDiskDto,
};
use crate::infrastructure::local::pc_agent::{home_dir, sanitize_std_command};
use crate::infrastructure::local::storage_libraries::agent_sync::{
    sync_libraries_to_agents, AgentConfigPaths,
};
use crate::infrastructure::local::storage_libraries::disks::{list_system_disks, read_system_mounts};
use crate::infrastructure::local::storage_libraries::workflows::{
    build_srm_library_suggestions, detect_legacy_game_dirs, provision_isolated_prefix,
};
use crate::infrastructure::local::storage_libraries::{
    create_or_adopt_library_with, inspect_library_status, scan_library_shallow,
    update_library_manifest_with,
};

const SYS_BLOCK_PATH: &str = "/sys/block";

pub fn storage_list_system_disks() -> AppResult<Vec<SystemDiskDto>> {
    Ok(list_system_disks())
}

pub fn storage_list_libraries(state: &AppState) -> AppResult<Vec<StorageLibraryDto>> {
    let mounts = read_system_mounts();
    let sys_block = Path::new(SYS_BLOCK_PATH);
    let records = state.repo.list_storage_libraries()?;
    Ok(records
        .iter()
        .map(|rec| inspect_library_status(rec, &mounts, sys_block))
        .collect())
}

pub fn storage_add_library_with_paths(
    state: &AppState,
    input: StorageLibraryCreateInputDto,
    agent_paths: &AgentConfigPaths,
) -> AppResult<StorageLibraryDto> {
    let mounts = read_system_mounts();
    let sys_block = Path::new(SYS_BLOCK_PATH);
    let existing = state.repo.list_storage_libraries()?;

    let mut effective_input = input;
    if effective_input.is_default.is_none() && existing.is_empty() {
        effective_input.is_default = Some(true);
    }

    let (record, adopted) = create_or_adopt_library_with(&effective_input, &mounts, sys_block)?;
    state.repo.upsert_storage_library(&record)?;

    let action = if adopted { "adotada" } else { "criada" };
    state.logger.info(
        None,
        &format!(
            "Biblioteca local '{label}' {action} em {}.",
            record.root_path,
            label = record.label
        ),
    );

    if let Ok(libs) = storage_list_libraries(state) {
        if let Err(err) = sync_libraries_to_agents(&libs, agent_paths) {
            state.logger.error(
                None,
                &format!("Falha ao sincronizar raízes da biblioteca com agentes: {err}"),
            );
        }
    }

    Ok(inspect_library_status(&record, &mounts, sys_block))
}

pub fn storage_add_library(
    state: &AppState,
    input: StorageLibraryCreateInputDto,
) -> AppResult<StorageLibraryDto> {
    let paths = AgentConfigPaths::from_env();
    storage_add_library_with_paths(state, input, &paths)
}

pub fn storage_update_library_with_paths(
    state: &AppState,
    input: StorageLibraryUpdateInputDto,
    agent_paths: &AgentConfigPaths,
) -> AppResult<StorageLibraryDto> {
    let existing = state
        .repo
        .get_storage_library(&input.id)?
        .ok_or_else(|| DomainError::NotFound(format!("Biblioteca não encontrada: {}", input.id)))?;
    let mounts = read_system_mounts();
    let sys_block = Path::new(SYS_BLOCK_PATH);
    let updated = update_library_manifest_with(&existing, &input, &mounts, sys_block)?;
    state.repo.upsert_storage_library(&updated)?;

    if let Ok(libs) = storage_list_libraries(state) {
        if let Err(err) = sync_libraries_to_agents(&libs, agent_paths) {
            state.logger.error(
                None,
                &format!("Falha ao resincronizar agentes após edição da biblioteca: {err}"),
            );
        }
    }

    Ok(inspect_library_status(&updated, &mounts, sys_block))
}

pub fn storage_update_library(
    state: &AppState,
    input: StorageLibraryUpdateInputDto,
) -> AppResult<StorageLibraryDto> {
    let paths = AgentConfigPaths::from_env();
    storage_update_library_with_paths(state, input, &paths)
}

/// Remove apenas os metadados do SQLite e de `authorized_roots`; nunca apaga arquivos do disco.
pub fn storage_remove_library_with_paths(
    state: &AppState,
    id: &str,
    agent_paths: &AgentConfigPaths,
) -> AppResult<()> {
    let removed = state.repo.delete_storage_library(id)?;
    state.logger.info(
        None,
        &format!(
            "Biblioteca '{}' desvinculada (arquivos preservados em {}).",
            removed.label, removed.root_path
        ),
    );
    if let Ok(libs) = storage_list_libraries(state) {
        if let Err(err) = sync_libraries_to_agents(&libs, agent_paths) {
            state.logger.error(
                None,
                &format!("Falha ao resincronizar agentes após desvincular biblioteca: {err}"),
            );
        }
    }
    Ok(())
}

pub fn storage_remove_library(state: &AppState, id: &str) -> AppResult<()> {
    let paths = AgentConfigPaths::from_env();
    storage_remove_library_with_paths(state, id, &paths)
}

pub fn storage_set_default_library_with_paths(
    state: &AppState,
    id: &str,
    agent_paths: &AgentConfigPaths,
) -> AppResult<StorageLibraryDto> {
    let record = state.repo.set_default_storage_library(id)?;
    let mounts = read_system_mounts();
    let sys_block = Path::new(SYS_BLOCK_PATH);
    if let Ok(libs) = storage_list_libraries(state) {
        if let Err(err) = sync_libraries_to_agents(&libs, agent_paths) {
            state.logger.error(
                None,
                &format!("Falha ao resincronizar agentes após definir biblioteca padrão: {err}"),
            );
        }
    }
    Ok(inspect_library_status(&record, &mounts, sys_block))
}

pub fn storage_set_default_library(state: &AppState, id: &str) -> AppResult<StorageLibraryDto> {
    let paths = AgentConfigPaths::from_env();
    storage_set_default_library_with_paths(state, id, &paths)
}

pub fn storage_provision_prefix_with_mounts(
    state: &AppState,
    id: Option<&str>,
    game_name: &str,
    agent_paths: &AgentConfigPaths,
    mounts: &[crate::infrastructure::local::storage_libraries::disks::MountEntry],
    sys_block: &Path,
) -> AppResult<StoragePrefixProvisionResultDto> {
    let record = match id.map(str::trim).filter(|s| !s.is_empty()) {
        Some(target_id) => state
            .repo
            .get_storage_library(target_id)?
            .ok_or_else(|| DomainError::NotFound(format!("Biblioteca não encontrada: {target_id}")))?,
        None => {
            let records = state.repo.list_storage_libraries()?;
            records
                .into_iter()
                .filter(|r| {
                    let st = inspect_library_status(r, mounts, sys_block);
                    st.status == LibraryStatus::Online
                        && st.supports_linux_prefixes
                        && r.subdirs.prefixes
                })
                .max_by_key(|r| u8::from(r.is_default))
                .ok_or_else(|| {
                    DomainError::NotFound(
                        "Nenhuma biblioteca POSIX online com prefixes/ habilitado foi encontrada."
                            .to_string(),
                    )
                })?
        }
    };

    let (slug, prefix_path, pfx_path, created) =
        provision_isolated_prefix(&record, game_name, mounts, sys_block)?;

    let mut ludusavi_updated = false;
    let mut warnings = Vec::new();
    let libs: Vec<StorageLibraryDto> = state
        .repo
        .list_storage_libraries()
        .map(|recs| {
            recs.iter()
                .map(|r| inspect_library_status(r, mounts, sys_block))
                .collect()
        })
        .unwrap_or_default();
    if !libs.is_empty() {
        match sync_libraries_to_agents(&libs, agent_paths) {
            Ok(sync) => {
                ludusavi_updated = sync.ludusavi_updated;
                warnings = sync.warnings;
            }
            Err(err) => {
                warnings.push(format!("Falha ao atualizar Ludusavi: {err}"));
            }
        }
    }

    state.logger.info(
        None,
        &format!(
            "Prefixo isolado '{slug}' {} em {}.",
            if created { "criado" } else { "reutilizado" },
            pfx_path.display()
        ),
    );

    Ok(StoragePrefixProvisionResultDto {
        library_id: record.id,
        game_name: game_name.trim().to_string(),
        slug,
        prefix_path: prefix_path.to_string_lossy().into_owned(),
        pfx_path: pfx_path.to_string_lossy().into_owned(),
        created,
        ludusavi_updated,
        warnings,
    })
}

pub fn storage_provision_prefix_with_paths(
    state: &AppState,
    id: Option<&str>,
    game_name: &str,
    agent_paths: &AgentConfigPaths,
) -> AppResult<StoragePrefixProvisionResultDto> {
    let mounts = read_system_mounts();
    let sys_block = Path::new(SYS_BLOCK_PATH);
    storage_provision_prefix_with_mounts(state, id, game_name, agent_paths, &mounts, sys_block)
}

pub fn storage_provision_prefix(
    state: &AppState,
    id: Option<&str>,
    game_name: &str,
) -> AppResult<StoragePrefixProvisionResultDto> {
    let paths = AgentConfigPaths::from_env();
    storage_provision_prefix_with_paths(state, id, game_name, &paths)
}

pub fn storage_srm_suggestions(state: &AppState) -> AppResult<Vec<SrmLibrarySuggestionDto>> {
    let libs = storage_list_libraries(state)?;
    Ok(build_srm_library_suggestions(&libs))
}

pub fn storage_detect_legacy_dirs(state: &AppState) -> AppResult<Vec<LegacyGameDirDto>> {
    let mounts = read_system_mounts();
    let libs = state.repo.list_storage_libraries()?;
    Ok(detect_legacy_game_dirs(&home_dir(), &mounts, &libs))
}

pub fn storage_sync_agent_roots_with_paths(
    state: &AppState,
    agent_paths: &AgentConfigPaths,
) -> AppResult<StorageLibrarySyncResultDto> {
    let libs = storage_list_libraries(state)?;
    let result = sync_libraries_to_agents(&libs, agent_paths)?;
    for warning in &result.warnings {
        state.logger.info(None, &format!("sync-roots: {warning}"));
    }
    Ok(result)
}

pub fn storage_sync_agent_roots(state: &AppState) -> AppResult<StorageLibrarySyncResultDto> {
    let paths = AgentConfigPaths::from_env();
    storage_sync_agent_roots_with_paths(state, &paths)
}

pub fn storage_scan_library(state: &AppState, id: &str) -> AppResult<StorageLibraryScanResultDto> {
    let record = state
        .repo
        .get_storage_library(id)?
        .ok_or_else(|| DomainError::NotFound(format!("Biblioteca não encontrada: {id}")))?;
    let started_at = Utc::now().to_rfc3339();
    let result = scan_library_shallow(&record)?;
    state
        .repo
        .mark_storage_library_scanned(id, &result.scanned_at)?;

    let total_items = result.pc_games_found.len()
        + result.recomps_found.len()
        + result.prefixes_found.len()
        + result.rom_folders_found.len();

    let op = OperationRecordDto {
        operation_id: Uuid::new_v4().to_string(),
        kind: "storage_library_scan".to_string(),
        status: OperationStatus::Completed,
        progress_pct: Some(100),
        stage: "Concluído".to_string(),
        message: Some(format!(
            "Scan rápido em '{}': {total_items} item(ns) encontrado(s) em {} ms.",
            record.label, result.duration_ms
        )),
        error_code: None,
        created_at: started_at.clone(),
        started_at: Some(started_at),
        finished_at: Some(result.scanned_at.clone()),
    };
    let _ = state.repo.upsert_operation(&op);
    Ok(result)
}

pub fn storage_open_library_dir(state: &AppState, id: &str) -> AppResult<()> {
    let record = state
        .repo
        .get_storage_library(id)?
        .ok_or_else(|| DomainError::NotFound(format!("Biblioteca não encontrada: {id}")))?;
    let path = Path::new(&record.root_path);
    if !path.is_dir() {
        return Err(DomainError::NotFound(format!(
            "Pasta da biblioteca '{}' está offline ou inacessível ({}).",
            record.label, record.root_path
        )));
    }
    let mut cmd = std::process::Command::new("xdg-open");
    cmd.arg(path)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    sanitize_std_command(&mut cmd);
    cmd.spawn().map_err(|err| {
        DomainError::Unexpected(format!(
            "Não foi possível abrir o gerenciador de arquivos ({}): {err}",
            path.display()
        ))
    })?;
    Ok(())
}
