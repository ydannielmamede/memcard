use memcard_desktop_lib::domain::errors::ErrorCode;
use memcard_desktop_lib::infrastructure::network::HttpMemCardServerAdapter;
use memcard_desktop_lib::ports::server::{
    ConflictResolveOptions, GamesQuery, MemCardServerPort, SharedSettingsUpdate,
};
use sha2::{Digest, Sha256};

#[tokio::test]
#[ignore = "requer servidor Django real em MEMCARD_E2E_URL"]
async fn live_django_end_to_end_flow() {
    let base_url = std::env::var("MEMCARD_E2E_URL").expect("MEMCARD_E2E_URL");
    let ro_token = std::env::var("MEMCARD_E2E_RO_TOKEN").expect("MEMCARD_E2E_RO_TOKEN");
    let wr_token = std::env::var("MEMCARD_E2E_WR_TOKEN").expect("MEMCARD_E2E_WR_TOKEN");
    let ad_token = std::env::var("MEMCARD_E2E_AD_TOKEN").expect("MEMCARD_E2E_AD_TOKEN");
    let game_id: i64 = std::env::var("MEMCARD_E2E_GAME_ID")
        .expect("MEMCARD_E2E_GAME_ID")
        .parse()
        .unwrap();
    let version_id: i64 = std::env::var("MEMCARD_E2E_VERSION_ID")
        .expect("MEMCARD_E2E_VERSION_ID")
        .parse()
        .unwrap();
    let conflict_id: i64 = std::env::var("MEMCARD_E2E_CONFLICT_ID")
        .expect("MEMCARD_E2E_CONFLICT_ID")
        .parse()
        .unwrap();
    let ro_token_id: i64 = std::env::var("MEMCARD_E2E_RO_TOKEN_ID")
        .expect("MEMCARD_E2E_RO_TOKEN_ID")
        .parse()
        .unwrap();
    let target_path = std::env::var("MEMCARD_E2E_TARGET_PATH").expect("MEMCARD_E2E_TARGET_PATH");

    let adapter = HttpMemCardServerAdapter::new();

    // 1. Auth failures
    assert_eq!(
        adapter
            .fetch_me(&base_url, "mc_invalid_token", true)
            .await
            .unwrap_err()
            .code(),
        ErrorCode::AuthInvalidToken
    );

    // 2. test_connection + whoami
    let conn = adapter
        .test_connection(&base_url, &ad_token, true)
        .await
        .unwrap();
    assert!(conn.ok);
    assert!(conn.allow_restore);
    assert!(conn.scopes.iter().any(|s| s == "admin"));

    // 3. Scope isolation: readonly cannot mutate
    assert_eq!(
        adapter
            .toggle_game_favorite(&base_url, &ro_token, true, game_id, Some(true))
            .await
            .unwrap_err()
            .code(),
        ErrorCode::InsufficientScope
    );

    // 4. Games list + detail
    let games = adapter
        .fetch_games(
            &base_url,
            &wr_token,
            true,
            &GamesQuery {
                page: 1,
                per_page: 10,
                ..Default::default()
            },
        )
        .await
        .unwrap();
    assert!(games.total >= 1);

    let detail = adapter
        .fetch_game_detail(&base_url, &wr_token, true, game_id)
        .await
        .unwrap();
    assert_eq!(detail.id, game_id);
    let bases = detail.upload_bases.expect("API must return indexed upload bases");
    let original = bases.get(&target_path).expect("missing active path");

    // 5. Favorite + retention + pin
    let fav = adapter
        .toggle_game_favorite(&base_url, &wr_token, true, game_id, Some(true))
        .await
        .unwrap();
    assert!(fav.is_favorite);

    let ret = adapter
        .set_game_retention(&base_url, &wr_token, true, game_id, Some(14))
        .await
        .unwrap();
    assert_eq!(ret.retention_keep_override, Some(14));

    let pin = adapter
        .update_version_pin(
            &base_url,
            &wr_token,
            true,
            version_id,
            Some(true),
            Some("E2E"),
        )
        .await
        .unwrap();
    assert!(pin.pinned);

    // 6. Download + SHA-256 verification
    let dl = adapter
        .download_version(&base_url, &ro_token, true, version_id)
        .await
        .unwrap();
    let actual_sha = hex::encode(Sha256::digest(&dl.bytes));
    assert_eq!(dl.sha256_header.as_deref(), Some(actual_sha.as_str()));

    // 7. Corrupt upload blocked (422), valid upload accepted
    let corrupt_err = adapter
        .upload_game_save(
            &base_url,
            &wr_token,
            true,
            game_id,
            &target_path,
            "bad.srm",
            vec![0u8; 512],
            false,
            Some(original),
        )
        .await
        .unwrap_err();
    assert_eq!(corrupt_err.code(), ErrorCode::ValidationError);

    let good_bytes = b"LIVE_E2E_VALID_SAVE_PAYLOAD_0123456789".repeat(16);
    let up = adapter
        .upload_game_save(
            &base_url,
            &wr_token,
            true,
            game_id,
            &target_path,
            "good.srm",
            good_bytes,
            false,
            Some(original),
        )
        .await
        .unwrap();
    assert_eq!(up.game_id, game_id);
    let stale = adapter
        .upload_game_save(
            &base_url,
            &wr_token,
            true,
            game_id,
            &target_path,
            "stale.srm",
            b"STALE_SAVE_DEVICE_B".repeat(32),
            false,
            Some(original),
        )
        .await
        .unwrap_err();
    assert_eq!(stale.code(), ErrorCode::Conflict);

    // 8. Conflict detail + resolve
    let cdet = adapter
        .fetch_conflict_detail(&base_url, &wr_token, true, conflict_id)
        .await
        .unwrap();
    assert!(!cdet.candidates.is_empty());
    let cres = adapter
        .resolve_conflict(
            &base_url,
            &wr_token,
            true,
            conflict_id,
            &ConflictResolveOptions {
                chosen_version_id: cdet.candidates[0].id,
                action: "mark".into(),
                note: Some("E2E resolved".into()),
                resolution_reason: Some("manual".into()),
                cleanup_sync_conflicts: false,
                confirm_text: None,
            },
        )
        .await
        .unwrap();
    assert_eq!(cres.conflict_id, conflict_id);

    // 9. Prune dry-run + admin devices + shared settings + audit
    let prune = adapter
        .prune_storage(&base_url, &wr_token, true, true, None)
        .await
        .unwrap();
    assert!(prune.dry_run);

    let dev = adapter
        .create_device(&base_url, &ad_token, true, "E2E Deck", "Test")
        .await
        .unwrap();
    assert_eq!(dev.name, "E2E Deck");

    let shared = adapter
        .update_shared_settings(
            &base_url,
            &ad_token,
            true,
            &SharedSettingsUpdate {
                retention_policy: Some("linear".into()),
                retention_keep_saves: Some(8),
                ..Default::default()
            },
        )
        .await
        .unwrap();
    assert_eq!(shared.retention_policy, "linear");
    assert_eq!(shared.retention_keep_saves, 8);

    let audit = adapter
        .fetch_audit_events(&base_url, &ad_token, true)
        .await
        .unwrap();
    assert!(!audit.is_empty());

    // 10. Revoke RO token and confirm 401
    adapter
        .revoke_token(&base_url, &ad_token, true, ro_token_id)
        .await
        .unwrap();
    assert_eq!(
        adapter
            .fetch_me(&base_url, &ro_token, true)
            .await
            .unwrap_err()
            .code(),
        ErrorCode::AuthRevoked
    );
}
