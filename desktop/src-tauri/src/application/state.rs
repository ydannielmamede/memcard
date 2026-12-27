use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, RwLock};
use std::time::Instant;

use crate::domain::errors::{AppResult, DomainError};
use crate::infrastructure::credentials::KeyringCredentialStore;
use crate::infrastructure::db::sqlite_repo::SqliteRepository;
use crate::infrastructure::logging::LocalLogger;
use crate::infrastructure::network::HttpMemCardServerAdapter;
use crate::ports::credentials::CredentialStore;
use crate::ports::repository::AppRepository;
use crate::ports::server::MemCardServerPort;

use super::jobs::OperationManager;

pub const APP_IDENTIFIER: &str = "br.memcard.desktop";
pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");

/// Estado gerenciado pelo Tauri (ou montado com dublês em testes de integração).
pub struct AppState {
    pub repo: Arc<dyn AppRepository>,
    pub credentials: Arc<dyn CredentialStore>,
    pub server: Arc<dyn MemCardServerPort>,
    pub logger: Arc<LocalLogger>,
    pub operations: Arc<OperationManager>,
    pub data_dir: PathBuf,
    pub db_path: PathBuf,
    pub downloads_dir: PathBuf,
    pub applications_dir: PathBuf,
    pub desktop_dir: PathBuf,
    pub prefix_size_cache: RwLock<HashMap<PathBuf, (u64, Instant)>>,
    resource_dir: RwLock<Option<PathBuf>>,
}

impl AppState {
    pub fn set_resource_dir(&self, dir: PathBuf) {
        if let Ok(mut guard) = self.resource_dir.write() {
            *guard = Some(dir);
        }
    }

    pub fn resource_dir(&self) -> Option<PathBuf> {
        if let Ok(guard) = self.resource_dir.read() {
            if let Some(dir) = guard.as_ref() {
                return Some(dir.clone());
            }
        }
        let dev_fallback = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("resources");
        if dev_fallback.is_dir() {
            Some(dev_fallback)
        } else {
            None
        }
    }

    pub fn init_production() -> AppResult<Self> {
        let base_data = dirs::data_local_dir().ok_or_else(|| {
            DomainError::Unexpected(
                "Não foi possível determinar o diretório XDG de dados.".to_string(),
            )
        })?;
        let data_dir = base_data.join(APP_IDENTIFIER);
        let db_path = data_dir.join("memcard.db");
        let log_dir = data_dir.join("logs");

        let home = dirs::home_dir().unwrap_or_else(|| PathBuf::from("."));
        let downloads_dir = dirs::download_dir()
            .unwrap_or_else(|| home.join("Downloads"))
            .join("MemCard");
        let applications_dir = base_data.join("applications");
        let desktop_dir = dirs::desktop_dir().unwrap_or_else(|| home.join("Desktop"));

        let repo: Arc<dyn AppRepository> = Arc::new(SqliteRepository::open(&db_path)?);
        let credentials: Arc<dyn CredentialStore> = Arc::new(KeyringCredentialStore::new());
        let server: Arc<dyn MemCardServerPort> = Arc::new(HttpMemCardServerAdapter::new());
        let logger = Arc::new(LocalLogger::new(&log_dir));
        let operations = Arc::new(OperationManager::new(
            Arc::clone(&repo),
            Arc::clone(&logger),
        ));

        logger.info(None, &format!("MemCard Desktop v{APP_VERSION} iniciado."));

        Ok(Self {
            repo,
            credentials,
            server,
            logger,
            operations,
            data_dir,
            db_path,
            downloads_dir,
            applications_dir,
            desktop_dir,
            prefix_size_cache: RwLock::new(HashMap::new()),
            resource_dir: RwLock::new(None),
        })
    }

    pub fn from_components(
        repo: Arc<dyn AppRepository>,
        credentials: Arc<dyn CredentialStore>,
        server: Arc<dyn MemCardServerPort>,
        root_dir: &Path,
    ) -> Self {
        let logger = Arc::new(LocalLogger::new(&root_dir.join("logs")));
        let operations = Arc::new(OperationManager::new(
            Arc::clone(&repo),
            Arc::clone(&logger),
        ));
        Self {
            repo,
            credentials,
            server,
            logger,
            operations,
            data_dir: root_dir.to_path_buf(),
            db_path: root_dir.join("memcard.db"),
            downloads_dir: root_dir.join("Downloads").join("MemCard"),
            applications_dir: root_dir.join("applications"),
            desktop_dir: root_dir.join("Desktop"),
            prefix_size_cache: RwLock::new(HashMap::new()),
            resource_dir: RwLock::new(None),
        }
    }
}
