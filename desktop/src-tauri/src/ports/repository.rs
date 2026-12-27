use crate::domain::errors::AppResult;
use crate::domain::models::{
    AppSettingsDto, DetectedLibraryGameRecord, GamePrefixBindingRecord, LocalAutomationDto,
    OperationRecordDto, PendingSteamShortcutRecord, PendingWrapperOpDto, ServerProfileDto,
    StorageLibraryRecord, WebDavProfileDto,
};

/// Repositório de persistência local (SQLite).
pub trait AppRepository: Send + Sync {
    fn get_settings(&self) -> AppResult<AppSettingsDto>;
    fn save_settings(&self, settings: &AppSettingsDto) -> AppResult<()>;

    fn get_server_profile(&self) -> AppResult<Option<ServerProfileDto>>;
    fn save_server_profile(&self, profile: &ServerProfileDto) -> AppResult<()>;
    fn clear_server_profile(&self) -> AppResult<()>;

    fn get_webdav_profile(&self) -> AppResult<Option<WebDavProfileDto>>;
    fn save_webdav_profile(&self, profile: &WebDavProfileDto) -> AppResult<()>;
    fn clear_webdav_profile(&self) -> AppResult<()>;

    fn list_automations(&self) -> AppResult<Vec<LocalAutomationDto>>;
    fn set_automation(&self, key: &str, enabled: bool) -> AppResult<LocalAutomationDto>;

    fn put_cache(&self, cache_key: &str, payload_json: &str, fetched_at: &str) -> AppResult<()>;
    fn get_cache(&self, cache_key: &str) -> AppResult<Option<(String, String)>>;
    fn clear_cache(&self) -> AppResult<()>;

    fn upsert_operation(&self, record: &OperationRecordDto) -> AppResult<()>;
    fn list_operations(&self, limit: usize) -> AppResult<Vec<OperationRecordDto>>;

    fn add_authorized_root(&self, path: &str, label: &str) -> AppResult<()>;
    fn list_authorized_roots(&self) -> AppResult<Vec<String>>;

    fn list_storage_libraries(&self) -> AppResult<Vec<StorageLibraryRecord>>;
    fn get_storage_library(&self, id: &str) -> AppResult<Option<StorageLibraryRecord>>;
    fn upsert_storage_library(&self, record: &StorageLibraryRecord) -> AppResult<()>;
    fn delete_storage_library(&self, id: &str) -> AppResult<StorageLibraryRecord>;
    fn set_default_storage_library(&self, id: &str) -> AppResult<StorageLibraryRecord>;
    fn mark_storage_library_scanned(&self, id: &str, scanned_at: &str) -> AppResult<()>;

    fn upsert_pending_wrapper_op(&self, game_name: &str, enabled: bool) -> AppResult<()>;
    fn remove_pending_wrapper_op(&self, game_name: &str) -> AppResult<()>;
    fn list_pending_wrapper_ops(&self) -> AppResult<Vec<PendingWrapperOpDto>>;

    fn list_game_prefix_bindings(&self) -> AppResult<Vec<GamePrefixBindingRecord>>;
    fn get_game_prefix_binding(&self, game_key: &str) -> AppResult<Option<GamePrefixBindingRecord>>;
    fn upsert_game_prefix_binding(&self, record: &GamePrefixBindingRecord) -> AppResult<()>;
    fn delete_game_prefix_binding(&self, game_key: &str) -> AppResult<()>;
    fn mark_game_prefix_binding_applied(&self, game_key: &str) -> AppResult<()>;

    fn list_detected_library_games(
        &self,
        status_filter: Option<&str>,
    ) -> AppResult<Vec<DetectedLibraryGameRecord>>;
    fn get_detected_library_game(&self, id: &str) -> AppResult<Option<DetectedLibraryGameRecord>>;
    fn get_detected_library_game_by_path(
        &self,
        folder_path: &str,
    ) -> AppResult<Option<DetectedLibraryGameRecord>>;
    fn upsert_detected_library_game(&self, record: &DetectedLibraryGameRecord) -> AppResult<()>;
    fn set_detected_library_game_status(&self, id: &str, status: &str) -> AppResult<()>;
    fn delete_detected_library_game(&self, id: &str) -> AppResult<()>;

    fn list_pending_steam_shortcuts(
        &self,
        status_filter: Option<&str>,
    ) -> AppResult<Vec<PendingSteamShortcutRecord>>;
    fn upsert_pending_steam_shortcut(&self, record: &PendingSteamShortcutRecord) -> AppResult<()>;
    fn set_pending_steam_shortcut_status(
        &self,
        id: &str,
        status: &str,
        last_error: Option<&str>,
    ) -> AppResult<()>;
    fn remove_pending_steam_shortcut(&self, id: &str) -> AppResult<()>;
    fn remove_pending_steam_shortcut_by_key(&self, game_key: &str) -> AppResult<()>;
}
