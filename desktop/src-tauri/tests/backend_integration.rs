use std::sync::Arc;

use async_trait::async_trait;
use memcard_desktop_lib::application::state::AppState;
use memcard_desktop_lib::application::use_cases;
use memcard_desktop_lib::domain::errors::{AppResult, DomainError, ErrorCode};
use memcard_desktop_lib::domain::models::{
    BackgroundJobDto, ConflictsListDto, ConnectionStatus, ConnectionTestResultDto, GameDetailDto,
    GamesPageDto, OverviewSnapshotDto, StorageSnapshotDto, UsageBucketDto,
    AUTOMATION_SAVE_MONITORING, CREDENTIAL_REF_MEMCARD_TOKEN,
};
use memcard_desktop_lib::infrastructure::credentials::InMemoryCredentialStore;
use memcard_desktop_lib::infrastructure::db::sqlite_repo::SqliteRepository;
use memcard_desktop_lib::ports::server::{
    GamesQuery, MemCardServerPort, ScanTriggerOptions, ScanTriggerResult,
};

struct FakeServer {
    fail_with: std::sync::Mutex<Option<DomainError>>,
}

impl FakeServer {
    fn online() -> Self {
        Self {
            fail_with: std::sync::Mutex::new(None),
        }
    }

    fn set_offline(&self) {
        *self.fail_with.lock().unwrap() =
            Some(DomainError::Network("Servidor inacessível.".into()));
    }

    fn check_error(&self) -> AppResult<()> {
        if let Some(err) = self.fail_with.lock().unwrap().as_ref() {
            return Err(DomainError::Network(err.to_string()));
        }
        Ok(())
    }
}

#[async_trait]
impl MemCardServerPort for FakeServer {
    async fn test_connection(
        &self,
        base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<ConnectionTestResultDto> {
        self.check_error()?;
        Ok(ConnectionTestResultDto {
            ok: true,
            base_url: base_url.to_string(),
            https_valid: base_url.starts_with("https://"),
            api_version: Some("v1.8.4".into()),
            db_ok: true,
            scanner_alive: true,
            user_name: Some("Rafa Lima".into()),
            user_role: Some("Administrador".into()),
            scopes: vec!["readonly".into(), "scan".into()],
            checked_at: "2026-12-19T22:00:00Z".into(),
        })
    }

    async fn fetch_overview(
        &self,
        base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<OverviewSnapshotDto> {
        self.check_error()?;
        Ok(OverviewSnapshotDto {
            server_url: Some(base_url.to_string()),
            api_version: Some("v1.8.4".into()),
            status: ConnectionStatus::Connected,
            db_ok: true,
            scanner_alive: true,
            scanner_heartbeat_age_s: Some(4.2),
            games_count: 4,
            versions_count: 84,
            open_conflicts: 2,
            pending_jobs: 1,
            disk_free_bytes: Some(1024 * 1024 * 1024),
            saves_bytes: 2048,
            agents_total: 1,
            agents_online: 1,
            agents: vec![],
            jobs: vec![],
            from_cache: false,
            fetched_at: "2026-12-19T22:01:00Z".into(),
        })
    }

    async fn fetch_games(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        _params: &GamesQuery,
    ) -> AppResult<GamesPageDto> {
        self.check_error()?;
        Ok(GamesPageDto {
            page: 1,
            num_pages: 1,
            total: 0,
            games: vec![],
            from_cache: false,
            fetched_at: "2026-12-19T22:01:00Z".into(),
        })
    }

    async fn fetch_game_detail(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        game_id: i64,
    ) -> AppResult<GameDetailDto> {
        self.check_error()?;
        Ok(GameDetailDto {
            id: game_id,
            name: "Hollow Knight".into(),
            platform: "PC".into(),
            core: "".into(),
            is_favorite: true,
            retention_keep_override: None,
            versions: vec![],
            from_cache: false,
            fetched_at: "2026-12-19T22:01:00Z".into(),
        })
    }

    async fn fetch_conflicts(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        _status: &str,
    ) -> AppResult<ConflictsListDto> {
        self.check_error()?;
        Ok(ConflictsListDto {
            count: 0,
            conflicts: vec![],
            from_cache: false,
            fetched_at: "2026-12-19T22:01:00Z".into(),
        })
    }

    async fn fetch_storage(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<StorageSnapshotDto> {
        self.check_error()?;
        Ok(StorageSnapshotDto {
            saves: UsageBucketDto {
                files: 1,
                bytes: 100,
            },
            snapshots: UsageBucketDto {
                files: 1,
                bytes: 100,
            },
            media: UsageBucketDto { files: 0, bytes: 0 },
            db_bytes: 4096,
            disk: serde_json::json!({}),
            backup_status: serde_json::json!({}),
            snapshot_verify_status: serde_json::json!({}),
            scanner_alive: true,
            jobs: vec![],
            from_cache: false,
            fetched_at: "2026-12-19T22:01:00Z".into(),
        })
    }

    async fn fetch_jobs(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<(bool, Vec<BackgroundJobDto>)> {
        self.check_error()?;
        Ok((true, vec![]))
    }

    async fn trigger_scan(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        _options: &ScanTriggerOptions,
    ) -> AppResult<ScanTriggerResult> {
        self.check_error()?;
        Ok(ScanTriggerResult {
            accepted: true,
            status: "queued".into(),
            message: "Varredura enfileirada.".into(),
        })
    }
}

fn setup_state(
    creds: Arc<InMemoryCredentialStore>,
    server: Arc<FakeServer>,
    dir: &std::path::Path,
) -> AppState {
    let repo = Arc::new(SqliteRepository::open(&dir.join("memcard.db")).unwrap());
    AppState::from_components(repo, creds, server, dir)
}

#[tokio::test]
async fn connect_sync_offline_cache_and_disconnect_flow() {
    let tmp = tempfile::tempdir().unwrap();
    let creds = Arc::new(InMemoryCredentialStore::new());
    let server = Arc::new(FakeServer::online());
    let state = setup_state(Arc::clone(&creds), Arc::clone(&server), tmp.path());

    // Conecta e salva token somente no keyring (nunca no SQLite).
    let profile = use_cases::server_connect(
        &state,
        "https://memcard.home.arpa",
        "mc_live_tok_999",
        false,
    )
    .await
    .unwrap();
    assert_eq!(profile.status, ConnectionStatus::Connected);
    assert_eq!(profile.credential_ref, CREDENTIAL_REF_MEMCARD_TOKEN);
    let db_bytes = std::fs::read_to_string(tmp.path().join("memcard.db")).unwrap_or_default();
    assert!(!db_bytes.contains("mc_live_tok_999"));

    // Busca online e grava cache.
    let online = use_cases::server_get_overview(&state, true).await.unwrap();
    assert!(!online.from_cache);
    assert_eq!(online.games_count, 4);

    // Quando servidor fica offline, usa cache com from_cache = true.
    server.set_offline();
    let cached = use_cases::server_get_overview(&state, true).await.unwrap();
    assert!(cached.from_cache);
    assert_eq!(cached.status, ConnectionStatus::Disconnected);
    assert_eq!(cached.games_count, 4);

    // Desconectar apaga segredo e perfil.
    use_cases::server_disconnect(&state).unwrap();
    assert!(state.repo.get_server_profile().unwrap().is_none());
}

#[tokio::test]
async fn connect_fails_explicitly_when_keyring_unavailable() {
    let tmp = tempfile::tempdir().unwrap();
    let creds = Arc::new(InMemoryCredentialStore::unavailable());
    let server = Arc::new(FakeServer::online());
    let state = setup_state(creds, server, tmp.path());

    let err =
        use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_123456", false)
            .await
            .unwrap_err();
    assert_eq!(err.code(), ErrorCode::KeyringUnavailable);
    assert!(state.repo.get_server_profile().unwrap().is_none());
}

#[test]
fn automations_default_off_and_persist_toggle() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );

    let list = use_cases::automations_list(&state).unwrap();
    assert_eq!(list.len(), 3);
    assert!(list.iter().all(|a| !a.enabled));

    let updated = use_cases::automation_set(&state, AUTOMATION_SAVE_MONITORING, true).unwrap();
    assert!(updated.enabled);
}

#[test]
fn operation_manager_blocks_concurrent_resource_lock_and_releases_on_drop() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );

    let g1 = state
        .operations
        .begin("pc_agent_sync", Some("pc-agent"), "Sync")
        .unwrap();
    let err = state
        .operations
        .begin("pc_agent_scan", Some("pc-agent"), "Scan")
        .err()
        .unwrap();
    assert_eq!(err.code(), ErrorCode::Conflict);

    assert!(state.operations.cancel(&g1.record.operation_id));
    assert!(g1.cancel.is_cancelled());
    drop(g1);

    // Após drop, lock está liberado.
    let g2 = state
        .operations
        .begin("pc_agent_scan", Some("pc-agent"), "Scan")
        .unwrap();
    let done = g2.complete("Concluído", Some("OK".into()));
    assert_eq!(done.progress_pct, Some(100));
}

#[test]
fn server_write_capability_notice_returns_honest_error() {
    let err = use_cases::server_write_capability_notice("resolver conflito");
    assert_eq!(err.code(), ErrorCode::ServerWriteApiUnavailable);
    assert!(err.to_string().contains("painel web"));
}

#[test]
fn conflict_download_copy_rejects_unauthorized_source_path() {
    let tmp = tempfile::tempdir().unwrap();
    let outside = tempfile::tempdir().unwrap();
    let secret_file = outside.path().join("id_rsa");
    std::fs::write(&secret_file, b"private").unwrap();

    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );

    let err = use_cases::conflict_download_copy(
        &state,
        &secret_file.to_string_lossy(),
        "Hollow Knight",
        None,
    )
    .unwrap_err();
    assert_eq!(err.code(), ErrorCode::PermissionDenied);
}

#[tokio::test]
async fn server_disconnect_purges_cache_and_rejects_invalid_conflict_status() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );

    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_cache_1", false)
        .await
        .unwrap();
    let _ = use_cases::server_get_overview(&state, true).await.unwrap();
    assert!(state.repo.get_cache("overview").unwrap().is_some());

    let bad = use_cases::server_list_conflicts(&state, "invalid_status")
        .await
        .unwrap_err();
    assert_eq!(bad.code(), ErrorCode::ValidationError);

    use_cases::server_disconnect(&state).unwrap();
    assert!(state.repo.get_cache("overview").unwrap().is_none());
}

#[test]
fn operation_error_code_uses_screaming_snake_case() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );
    let guard = state.operations.begin("server_scan", None, "Test").unwrap();
    let failed = guard.fail(&DomainError::AuthInvalidToken("bad".into()));
    assert_eq!(failed.error_code.as_deref(), Some("AUTH_INVALID_TOKEN"));
}

#[tokio::test]
async fn url_query_or_fragment_is_rejected_on_connect() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );
    let err = use_cases::server_test_connection(
        &state,
        "https://memcard.home.arpa?foo=bar",
        "mc_tok_1234",
        false,
    )
    .await
    .unwrap_err();
    assert_eq!(err.code(), ErrorCode::ValidationError);
}
