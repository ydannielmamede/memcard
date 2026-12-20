use crate::domain::errors::AppResult;
use crate::domain::models::{
    AppSettingsDto, LocalAutomationDto, OperationRecordDto, ServerProfileDto, WebDavProfileDto,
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
}
