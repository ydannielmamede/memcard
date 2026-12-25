use std::sync::Arc;

use tauri::State;

use crate::application::state::AppState;
use crate::application::use_cases_storage;
use crate::domain::errors::{CommandErrorDto, DomainError};
use crate::domain::models::{
    LegacyGameDirDto, SrmLibrarySuggestionDto, StorageLibraryCreateInputDto, StorageLibraryDto,
    StorageLibraryScanResultDto, StorageLibrarySyncResultDto, StorageLibraryUpdateInputDto,
    StoragePrefixProvisionResultDto, SystemDiskDto,
};

#[tauri::command]
pub async fn storage_list_system_disks() -> Result<Vec<SystemDiskDto>, CommandErrorDto> {
    tokio::task::spawn_blocking(|| {
        use_cases_storage::storage_list_system_disks().map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_list_libraries(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<StorageLibraryDto>, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_list_libraries(&state).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_add_library(
    state: State<'_, Arc<AppState>>,
    input: StorageLibraryCreateInputDto,
) -> Result<StorageLibraryDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_add_library(&state, input).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_update_library(
    state: State<'_, Arc<AppState>>,
    input: StorageLibraryUpdateInputDto,
) -> Result<StorageLibraryDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_update_library(&state, input).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_remove_library(
    state: State<'_, Arc<AppState>>,
    id: String,
) -> Result<(), CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_remove_library(&state, &id).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_set_default_library(
    state: State<'_, Arc<AppState>>,
    id: String,
) -> Result<StorageLibraryDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_set_default_library(&state, &id).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_sync_agent_roots(
    state: State<'_, Arc<AppState>>,
) -> Result<StorageLibrarySyncResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_sync_agent_roots(&state).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_scan_library(
    state: State<'_, Arc<AppState>>,
    id: String,
) -> Result<StorageLibraryScanResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_scan_library(&state, &id).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_open_library_dir(
    state: State<'_, Arc<AppState>>,
    id: String,
) -> Result<(), CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_open_library_dir(&state, &id).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_provision_prefix(
    state: State<'_, Arc<AppState>>,
    id: Option<String>,
    game_name: String,
) -> Result<StoragePrefixProvisionResultDto, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_provision_prefix(&state, id.as_deref(), &game_name)
            .map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_srm_suggestions(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<SrmLibrarySuggestionDto>, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_srm_suggestions(&state).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}

#[tauri::command]
pub async fn storage_detect_legacy_dirs(
    state: State<'_, Arc<AppState>>,
) -> Result<Vec<LegacyGameDirDto>, CommandErrorDto> {
    let state = Arc::clone(&state);
    tokio::task::spawn_blocking(move || {
        use_cases_storage::storage_detect_legacy_dirs(&state).map_err(Into::into)
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna de execução: {e}")).to_dto())?
}
