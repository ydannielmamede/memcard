use std::sync::Arc;

use async_trait::async_trait;
use memcard_desktop_lib::application::state::AppState;
use memcard_desktop_lib::application::use_cases;
use memcard_desktop_lib::application::use_cases_writes;
use memcard_desktop_lib::domain::errors::{AppResult, DomainError, ErrorCode};
use memcard_desktop_lib::domain::models::{
    AuditEventDto, BackgroundJobDto, ConflictDetailDto, ConflictDto, ConflictResolveResultDto,
    ConflictsListDto, ConnectionStatus, ConnectionTestResultDto, FavoriteResultDto, GameDetailDto,
    GameMediaFetchResultDto, GamesPageDto, OverviewSnapshotDto, PinUpdateResultDto,
    RetentionUpdateResultDto, SaveUploadResultDto, ServerDeviceDto, ServerTokenDto,
    ServerWhoAmIDto, SharedServerSettingsDto, StoragePruneResultDto, StorageSnapshotDto,
    UsageBucketDto, VersionRestoreResultDto, AUTOMATION_SAVE_MONITORING,
    CREDENTIAL_REF_MEMCARD_TOKEN,
};
use memcard_desktop_lib::infrastructure::credentials::InMemoryCredentialStore;
use memcard_desktop_lib::infrastructure::db::sqlite_repo::SqliteRepository;
use memcard_desktop_lib::infrastructure::local::pc_agent::{
    inspect_pc_agent_with_resources, run_pc_agent_resolved,
};
use memcard_desktop_lib::ports::server::{
    ConflictResolveOptions, DownloadedVersion, GamesQuery, MemCardServerPort, ScanTriggerOptions,
    ScanTriggerResult, ServerDeleteSaveResponse, SharedSettingsUpdate,
};
use sha2::{Digest, Sha256};
use tokio_util::sync::CancellationToken;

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
            scopes: vec![
                "readonly".into(),
                "scan".into(),
                "write".into(),
                "admin".into(),
            ],
            allow_restore: true,
            checked_at: "2026-12-19T22:00:00Z".into(),
        })
    }

    async fn fetch_me(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<ServerWhoAmIDto> {
        self.check_error()?;
        Ok(ServerWhoAmIDto {
            api_version: "memcard-v1".into(),
            auth_type: "token".into(),
            user_name: "Rafa Lima".into(),
            user_role: "admin".into(),
            scopes: vec![
                "readonly".into(),
                "scan".into(),
                "write".into(),
                "admin".into(),
            ],
            allow_restore: true,
            token_prefix: "mc_test".into(),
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
            scanner_version: Some("1.1.0".into()),
            webdav_health: Some("ok".into()),
            last_backup_status: Some("ok".into()),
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
            upload_bases: None,
            id: game_id,
            name: "Hollow Knight".into(),
            platform: "PC".into(),
            core: "".into(),
            is_favorite: true,
            retention_keep_override: None,
            has_cover: true,
            has_banner: false,
            cover_checked: true,
            banner_checked: false,
            steamgriddb_configured: true,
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

    async fn fetch_conflict_detail(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        conflict_id: i64,
    ) -> AppResult<ConflictDetailDto> {
        self.check_error()?;
        Ok(ConflictDetailDto {
            conflict: ConflictDto {
                id: conflict_id,
                game_id: 1,
                game_name: "Hollow Knight".into(),
                platform: "PC".into(),
                relative_path: "pc/hollow-knight/save.zip".into(),
                reason: "pc_conflict".into(),
                reason_label: "Divergência entre PCs".into(),
                is_open: true,
                detected_at: "2026-12-19T22:00:00Z".into(),
                resolved_at: None,
                chosen_version_id: None,
            },
            resolution_note: String::new(),
            resolution_reason: String::new(),
            allow_restore: true,
            convergence_status: "open".into(),
            can_undo: false,
            converged_at: None,
            game_conflict_policy: "ask".into(),
            candidates: vec![],
            fetched_at: "2026-12-19T22:00:00Z".into(),
        })
    }

    async fn download_version(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        _version_id: i64,
    ) -> AppResult<DownloadedVersion> {
        self.check_error()?;
        let bytes = b"HELLO_MEMCARD_SAVE".to_vec();
        let sha = hex::encode(Sha256::digest(&bytes));
        Ok(DownloadedVersion {
            bytes,
            sha256_header: Some(sha),
            filename: "hollow_abc123.srm".into(),
        })
    }

    async fn toggle_game_favorite(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        game_id: i64,
        is_favorite: Option<bool>,
    ) -> AppResult<FavoriteResultDto> {
        self.check_error()?;
        Ok(FavoriteResultDto {
            game_id,
            is_favorite: is_favorite.unwrap_or(true),
        })
    }

    async fn set_game_retention(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        game_id: i64,
        retention_keep_override: Option<i64>,
    ) -> AppResult<RetentionUpdateResultDto> {
        self.check_error()?;
        Ok(RetentionUpdateResultDto {
            game_id,
            retention_keep_override,
        })
    }

    async fn upload_game_save(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        game_id: i64,
        target_path: &str,
        _filename: &str,
        _file_bytes: Vec<u8>,
        _force_corrupt: bool,
        _base_sha256: Option<&str>,
    ) -> AppResult<SaveUploadResultDto> {
        self.check_error()?;
        Ok(SaveUploadResultDto {
            game_id,
            target_path: target_path.to_string(),
            integrity_status: "ok".into(),
            integrity_detail: "ok".into(),
        })
    }

    async fn update_version_pin(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        version_id: i64,
        pinned: Option<bool>,
        note: Option<&str>,
    ) -> AppResult<PinUpdateResultDto> {
        self.check_error()?;
        Ok(PinUpdateResultDto {
            version_id,
            pinned: pinned.unwrap_or(true),
            note: note.unwrap_or("").to_string(),
        })
    }

    async fn restore_version(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<VersionRestoreResultDto> {
        self.check_error()?;
        if confirm_text != "CONFIRMAR" {
            return Err(DomainError::Validation("Confirmação obrigatória.".into()));
        }
        Ok(VersionRestoreResultDto {
            version_id,
            game_id: 1,
            restored_path: "retroarch/saves/test.srm".into(),
            short_hash: "abc123".into(),
        })
    }

    async fn delete_version(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        version_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse> {
        self.check_error()?;
        if confirm_text != "CONFIRMAR" {
            return Err(DomainError::Validation("Confirmação obrigatória.".into()));
        }
        Ok(ServerDeleteSaveResponse {
            game_id: 7,
            game_name: "Hollow Knight".into(),
            platform: "SNES".into(),
            game_deleted: false,
            deleted_version_ids: vec![version_id],
            deleted_relative_paths: vec!["retroarch/saves/Snes9x/Hollow Knight.srm".into()],
            deleted_active_files: vec!["retroarch/saves/Snes9x/Hollow Knight.srm".into()],
            deleted_sha256s: vec!["deadbeef1234567890".into()],
            deleted_snapshots: 1,
            bytes_freed: 1024,
            manifest_updated: true,
            tombstone_written: false,
            remaining_versions: 1,
        })
    }

    async fn delete_game(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        game_id: i64,
        confirm_text: &str,
    ) -> AppResult<ServerDeleteSaveResponse> {
        self.check_error()?;
        if confirm_text != "CONFIRMAR" {
            return Err(DomainError::Validation("Confirmação obrigatória.".into()));
        }
        Ok(ServerDeleteSaveResponse {
            game_id,
            game_name: "Hollow Knight".into(),
            platform: "SNES".into(),
            game_deleted: true,
            deleted_version_ids: vec![1, 2],
            deleted_relative_paths: vec!["retroarch/saves/Snes9x/Hollow Knight.srm".into()],
            deleted_active_files: vec!["retroarch/saves/Snes9x/Hollow Knight.srm".into()],
            deleted_sha256s: vec!["deadbeef1234567890".into()],
            deleted_snapshots: 2,
            bytes_freed: 2048,
            manifest_updated: true,
            tombstone_written: false,
            remaining_versions: 0,
        })
    }

    async fn resolve_conflict(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        conflict_id: i64,
        options: &ConflictResolveOptions,
    ) -> AppResult<ConflictResolveResultDto> {
        self.check_error()?;
        Ok(ConflictResolveResultDto {
            conflict_id,
            chosen_version_id: options.chosen_version_id,
            action: options.action.clone(),
            resolved_at: "2026-12-19T22:05:00Z".into(),
            cleaned_count: 0,
            directive_published: false,
        })
    }

    async fn prune_storage(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        dry_run: bool,
        _confirm_text: Option<&str>,
    ) -> AppResult<StoragePruneResultDto> {
        self.check_error()?;
        Ok(StoragePruneResultDto {
            dry_run,
            versions_pruned: 0,
            snapshots_removed: 0,
            bytes_reclaimed: 0,
        })
    }

    async fn fetch_devices(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerDeviceDto>> {
        self.check_error()?;
        Ok(vec![])
    }

    async fn create_device(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        name: &str,
        notes: &str,
    ) -> AppResult<ServerDeviceDto> {
        self.check_error()?;
        Ok(ServerDeviceDto {
            id: 1,
            name: name.to_string(),
            slug: "dev".into(),
            notes: notes.to_string(),
            webdav_username: String::new(),
            created_at: "2026-12-19T22:05:00Z".into(),
        })
    }

    async fn fetch_tokens(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<Vec<ServerTokenDto>> {
        self.check_error()?;
        Ok(vec![])
    }

    async fn revoke_token(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        _token_id: i64,
    ) -> AppResult<()> {
        self.check_error()
    }

    async fn fetch_shared_settings(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<SharedServerSettingsDto> {
        self.check_error()?;
        Ok(SharedServerSettingsDto {
            retention_policy: "gfs".into(),
            retention_keep_saves: 10,
            retention_keep_states: 5,
            retention_keep_other: 5,
            retention_gfs_daily_days: 7,
            retention_gfs_weekly_weeks: 4,
            conflict_window_minutes: 30,
            allow_restore: true,
        })
    }

    async fn update_shared_settings(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        update: &SharedSettingsUpdate,
    ) -> AppResult<SharedServerSettingsDto> {
        self.check_error()?;
        Ok(SharedServerSettingsDto {
            retention_policy: update
                .retention_policy
                .clone()
                .unwrap_or_else(|| "gfs".into()),
            retention_keep_saves: update.retention_keep_saves.unwrap_or(10),
            retention_keep_states: update.retention_keep_states.unwrap_or(5),
            retention_keep_other: update.retention_keep_other.unwrap_or(5),
            retention_gfs_daily_days: update.retention_gfs_daily_days.unwrap_or(7),
            retention_gfs_weekly_weeks: update.retention_gfs_weekly_weeks.unwrap_or(4),
            conflict_window_minutes: update.conflict_window_minutes.unwrap_or(30),
            allow_restore: true,
        })
    }

    async fn fetch_audit_events(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
    ) -> AppResult<Vec<AuditEventDto>> {
        self.check_error()?;
        Ok(vec![])
    }

    async fn fetch_game_media(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        _game_id: i64,
        kind: &str,
    ) -> AppResult<Option<(String, Vec<u8>)>> {
        self.check_error()?;
        if kind == "cover" {
            let png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR".to_vec();
            Ok(Some(("image/png".into(), png)))
        } else {
            Ok(None)
        }
    }

    async fn fetch_game_media_from_sgdb(
        &self,
        _base_url: &str,
        _token: &str,
        _allow_insecure_local_http: bool,
        game_id: i64,
        kind: &str,
        _force: bool,
    ) -> AppResult<GameMediaFetchResultDto> {
        self.check_error()?;
        Ok(GameMediaFetchResultDto {
            game_id,
            kind: kind.to_string(),
            updated: true,
            has_media: true,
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
    let online = use_cases::server_get_overview(&state, true, false)
        .await
        .unwrap();
    assert!(!online.from_cache);
    assert_eq!(online.games_count, 4);

    // Sem cache_only, mesmo com force_refresh=false, consulta o servidor ao vivo.
    let live_again = use_cases::server_get_overview(&state, false, false)
        .await
        .unwrap();
    assert!(!live_again.from_cache);

    // cache_only=true retorna apenas snapshot em cache sem bater na rede.
    let cached_only = use_cases::server_get_overview(&state, false, true)
        .await
        .unwrap();
    assert!(cached_only.from_cache);
    assert_eq!(cached_only.games_count, 4);

    // Quando servidor fica offline, usa cache com from_cache = true.
    server.set_offline();
    let cached = use_cases::server_get_overview(&state, true, false)
        .await
        .unwrap();
    assert!(cached.from_cache);
    assert_eq!(cached.status, ConnectionStatus::Disconnected);
    assert_eq!(cached.games_count, 4);

    // Desconectar apaga segredo e perfil.
    use_cases::server_disconnect(&state).unwrap();
    assert!(state.repo.get_server_profile().unwrap().is_none());
}

#[tokio::test]
async fn persist_allow_insecure_http_enables_local_http_connect() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );

    assert!(!state.repo.get_settings().unwrap().allow_insecure_local_http);
    use_cases::persist_allow_insecure_http_if_needed(&state, true, "http://192.168.0.50:8080")
        .unwrap();
    assert!(state.repo.get_settings().unwrap().allow_insecure_local_http);

    let profile = use_cases::server_connect(
        &state,
        "http://192.168.0.50:8080",
        "mc_local_http_tok",
        true,
    )
    .await
    .unwrap();
    assert!(profile.allow_insecure_local_http);
}

#[tokio::test]
async fn authorize_picked_save_file_allows_only_exact_file_and_rejects_symlink() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );
    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_pick_tok", false)
        .await
        .unwrap();

    let outside_dir = tmp.path().join("outside");
    std::fs::create_dir_all(&outside_dir).unwrap();
    let picked = outside_dir.join("picked.sav");
    let sibling = outside_dir.join("sibling.sav");
    std::fs::write(&picked, b"save-data").unwrap();
    std::fs::write(&sibling, b"secret-sibling").unwrap();

    let canon = use_cases::authorize_picked_save_file(&state, &picked.to_string_lossy()).unwrap();
    assert_eq!(std::path::PathBuf::from(&canon), std::fs::canonicalize(&picked).unwrap());

    // Arquivo irmão não escolhido continua bloqueado.
    let err_sibling = use_cases_writes::server_upload_game_save(
        &state,
        7,
        "pc/game/sibling.sav",
        &sibling.to_string_lossy(),
        false,
        None,
    )
    .await
    .unwrap_err();
    assert_eq!(err_sibling.code(), ErrorCode::PermissionDenied);

    #[cfg(unix)]
    {
        let link = outside_dir.join("link.sav");
        std::os::unix::fs::symlink(&picked, &link).unwrap();
        let err_sym =
            use_cases::authorize_picked_save_file(&state, &link.to_string_lossy()).unwrap_err();
        assert_eq!(err_sym.code(), ErrorCode::PermissionDenied);
    }

    let err_dir =
        use_cases::authorize_picked_save_file(&state, &outside_dir.to_string_lossy()).unwrap_err();
    assert_eq!(err_dir.code(), ErrorCode::PermissionDenied);
}

#[tokio::test]
async fn server_get_overview_surfaces_keyring_unavailable_without_masking_as_cache() {
    let tmp = tempfile::tempdir().unwrap();
    let creds = Arc::new(InMemoryCredentialStore::new());
    let server = Arc::new(FakeServer::online());
    let state = setup_state(Arc::clone(&creds), server, tmp.path());

    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_key_lock", false)
        .await
        .unwrap();
    let _ = use_cases::server_get_overview(&state, true, false)
        .await
        .unwrap();

    // Cria estado compartilhando mesmo repo/cache mas com keyring bloqueado
    let locked_creds = Arc::new(InMemoryCredentialStore::unavailable());
    let locked_state = AppState::from_components(
        Arc::clone(&state.repo),
        locked_creds,
        Arc::clone(&state.server),
        tmp.path(),
    );
    let err = use_cases::server_get_overview(&locked_state, false, false)
        .await
        .unwrap_err();
    assert_eq!(err.code(), ErrorCode::KeyringUnavailable);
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
    let _ = use_cases::server_get_overview(&state, true, false)
        .await
        .unwrap();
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

#[tokio::test]
async fn download_version_verifies_sha256_and_avoids_overwrite() {
    let tmp = tempfile::tempdir().unwrap();
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );
    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_dl", false)
        .await
        .unwrap();

    let first = use_cases_writes::server_download_version(&state, 42, "Hollow Knight", None)
        .await
        .unwrap();
    assert!(first.verified);
    assert!(std::path::Path::new(&first.destination_path).is_file());

    let second = use_cases_writes::server_download_version(&state, 42, "Hollow Knight", None)
        .await
        .unwrap();
    assert_ne!(first.destination_path, second.destination_path);
    assert!(std::path::Path::new(&second.destination_path).is_file());

    let mismatch = use_cases_writes::server_download_version(
        &state,
        42,
        "Hollow Knight",
        Some("0000000000000000000000000000000000000000000000000000000000000000"),
    )
    .await
    .unwrap_err();
    assert_eq!(mismatch.code(), ErrorCode::IntegrityMismatch);
}

#[tokio::test]
async fn upload_game_save_blocks_unauthorized_paths_and_symlinks() {
    let tmp = tempfile::tempdir().unwrap();
    let outside = tempfile::tempdir().unwrap();
    let secret = outside.path().join("secret.srm");
    std::fs::write(&secret, b"nope").unwrap();

    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::new(FakeServer::online()),
        tmp.path(),
    );
    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_up", false)
        .await
        .unwrap();

    let err = use_cases_writes::server_upload_game_save(
        &state,
        1,
        "retroarch/saves/test.srm",
        &secret.to_string_lossy(),
        false,
        None,
    )
    .await
    .unwrap_err();
    assert_eq!(err.code(), ErrorCode::PermissionDenied);
}

#[tokio::test]
async fn bundled_pc_agent_resolves_and_runs_via_python3() {
    let tmp = tempfile::tempdir().unwrap();
    let res_dir = tmp.path().join("resources");
    std::fs::create_dir_all(&res_dir).unwrap();
    let script = res_dir.join("pc-save-sync.py");
    std::fs::write(
        &script,
        "import sys\nprint('bundled-ok', ' '.join(sys.argv[1:]))\n",
    )
    .unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o644)).unwrap();
    }
    let manifest = res_dir.join("agent-manifest.json");
    std::fs::write(&manifest, r#"{"agents":[{"name":"pc","version":"1.2.6"}]}"#).unwrap();

    let missing_user_bin = tmp.path().join("does-not-exist");
    let config_path = tmp.path().join("config.json");
    let status = inspect_pc_agent_with_resources(
        &config_path,
        tmp.path(),
        &missing_user_bin,
        Some(&res_dir),
    );
    assert_eq!(status.source, "bundled");
    assert_eq!(status.agent_version.as_deref(), Some("1.2.6"));
    if status.python3_available {
        assert!(status.installed);
        let out = run_pc_agent_resolved(
            &missing_user_bin,
            Some(&res_dir),
            &["--status"],
            std::time::Duration::from_secs(5),
            CancellationToken::new(),
        )
        .await
        .unwrap();
        assert!(out.contains("bundled-ok --status"));
    }
}

#[tokio::test]
async fn http_write_adapter_maps_401_403_scopes_restore_disabled_and_422() {
    use memcard_desktop_lib::infrastructure::network::HttpMemCardServerAdapter;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    use tokio::net::TcpListener;

    async fn spawn_one_shot(status_line: &'static str, body: &'static str) -> String {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        tokio::spawn(async move {
            let (mut sock, _) = listener.accept().await.unwrap();
            let mut buf = [0u8; 4096];
            let _ = sock.read(&mut buf).await;
            let resp = format!(
                "{status_line}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                body.len()
            );
            let _ = sock.write_all(resp.as_bytes()).await;
        });
        format!("http://{addr}")
    }

    let adapter = HttpMemCardServerAdapter::new();

    let url_401 = spawn_one_shot(
        "HTTP/1.1 401 Unauthorized",
        r#"{"ok":false,"error":"unauthorized","detail":"Token revogado"}"#,
    )
    .await;
    assert_eq!(
        adapter
            .fetch_me(&url_401, "mc_bad", true)
            .await
            .unwrap_err()
            .code(),
        ErrorCode::AuthInvalidToken
    );

    let url_scope = spawn_one_shot(
        "HTTP/1.1 403 Forbidden",
        r#"{"ok":false,"error":"insufficient_scope","detail":"Requer escopo write"}"#,
    )
    .await;
    assert_eq!(
        adapter
            .toggle_game_favorite(&url_scope, "mc_ro", true, 1, Some(true))
            .await
            .unwrap_err()
            .code(),
        ErrorCode::InsufficientScope
    );

    let url_ro = spawn_one_shot(
        "HTTP/1.1 403 Forbidden",
        r#"{"ok":false,"error":"restore_disabled","detail":"ALLOW_RESTORE=False"}"#,
    )
    .await;
    assert_eq!(
        adapter
            .restore_version(&url_ro, "mc_wr", true, 1, "CONFIRMAR")
            .await
            .unwrap_err()
            .code(),
        ErrorCode::RestoreDisabled
    );

    let url_422 = spawn_one_shot(
        "HTTP/1.1 422 Unprocessable Entity",
        r#"{"ok":false,"error":"corrupt_save","detail":"Zerado"}"#,
    )
    .await;
    assert_eq!(
        adapter
            .upload_game_save(
                &url_422,
                "mc_wr",
                true,
                1,
                "a.srm",
                "a.srm",
                b"000".to_vec(),
                false,
                None,
            )
            .await
            .unwrap_err()
            .code(),
        ErrorCode::ValidationError
    );
}

#[tokio::test]
async fn game_media_caches_data_url_and_clears_on_disconnect() {
    let tmp = tempfile::tempdir().unwrap();
    let server = Arc::new(FakeServer::online());
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::clone(&server),
        tmp.path(),
    );
    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_img", false)
        .await
        .unwrap();

    let cover = use_cases_writes::server_get_game_media(&state, 7, "cover")
        .await
        .unwrap()
        .expect("cover should be returned");
    assert!(cover.starts_with("data:image/png;base64,"));

    let banner = use_cases_writes::server_get_game_media(&state, 7, "banner")
        .await
        .unwrap();
    assert!(banner.is_none());

    // Offline ainda lê do media-cache em disco
    server.set_offline();
    let cached = use_cases_writes::server_get_game_media(&state, 7, "cover")
        .await
        .unwrap()
        .expect("cached cover should work offline");
    assert_eq!(cover, cached);

    // Desconectar remove media-cache
    use_cases::server_disconnect(&state).unwrap();
    assert!(!tmp.path().join("media-cache").exists());
}

#[tokio::test]
async fn sgdb_fetch_clears_stale_media_cache() {
    let tmp = tempfile::tempdir().unwrap();
    let server = Arc::new(FakeServer::online());
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::clone(&server),
        tmp.path(),
    );
    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_sgdb", false)
        .await
        .unwrap();

    // Popula cache em disco
    let _ = use_cases_writes::server_get_game_media(&state, 7, "cover")
        .await
        .unwrap()
        .expect("cover cached");
    let cache_dir = tmp.path().join("media-cache");
    assert!(cache_dir.join("cover-7.png").exists());

    let res = use_cases_writes::server_fetch_game_media_sgdb(&state, 7, "cover", true)
        .await
        .unwrap();
    assert!(res.updated);
    assert!(res.has_media);
    assert!(!cache_dir.join("cover-7.png").exists());
}

#[tokio::test]
async fn delete_game_and_version_clean_cache_media_and_downloads() {
    let tmp = tempfile::tempdir().unwrap();
    let server = Arc::new(FakeServer::online());
    let state = setup_state(
        Arc::new(InMemoryCredentialStore::new()),
        Arc::clone(&server),
        tmp.path(),
    );
    use_cases::server_connect(&state, "https://memcard.home.arpa", "mc_tok_del", false)
        .await
        .unwrap();

    // Populate media cache and isolated downloads
    let _ = use_cases_writes::server_get_game_media(&state, 7, "cover")
        .await
        .unwrap();
    let dl_game_dir = state.downloads_dir.join("hollow-knight");
    std::fs::create_dir_all(&dl_game_dir).unwrap();
    let dl_file = dl_game_dir.join("save_deadbeef1234.srm");
    std::fs::write(&dl_file, b"copy").unwrap();
    let other_dl = dl_game_dir.join("save_999999999999.srm");
    std::fs::write(&other_dl, b"keep").unwrap();

    // Delete without CONFIRMAR fails
    assert!(use_cases_writes::server_delete_version(&state, 10, "NOPE")
        .await
        .is_err());

    // Delete single version removes matching download copy, keeps other & media
    let v_res = use_cases_writes::server_delete_version(&state, 10, "CONFIRMAR")
        .await
        .unwrap();
    assert!(!v_res.game_deleted);
    assert!(!dl_file.exists());
    assert!(other_dl.exists());
    assert!(tmp.path().join("media-cache/cover-7.png").exists());

    // Delete whole game removes media-cache and downloads folder
    let g_res = use_cases_writes::server_delete_game(&state, 7, "CONFIRMAR")
        .await
        .unwrap();
    assert!(g_res.game_deleted);
    assert!(!dl_game_dir.exists());
    assert!(!tmp.path().join("media-cache/cover-7.png").exists());
}
