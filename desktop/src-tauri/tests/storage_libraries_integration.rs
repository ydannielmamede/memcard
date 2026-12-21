use std::fs;
use std::path::Path;
use std::sync::Arc;

use memcard_desktop_lib::application::state::AppState;
use memcard_desktop_lib::application::use_cases_storage;
use memcard_desktop_lib::domain::models::{
    DiskKind, LibraryStatus, StorageLibraryCreateInputDto, StorageLibraryDto,
    StorageLibrarySubdirsDto,
};
use memcard_desktop_lib::infrastructure::credentials::InMemoryCredentialStore;
use memcard_desktop_lib::infrastructure::db::sqlite_repo::SqliteRepository;
use memcard_desktop_lib::infrastructure::local::storage_libraries::agent_sync::{
    sync_libraries_to_agents, AgentConfigPaths,
};
use memcard_desktop_lib::infrastructure::network::HttpMemCardServerAdapter;

fn build_test_state(root: &Path) -> AppState {
    let repo = Arc::new(SqliteRepository::open(&root.join("memcard.db")).unwrap());
    let creds = Arc::new(InMemoryCredentialStore::new());
    let server = Arc::new(HttpMemCardServerAdapter::new());
    AppState::from_components(repo, creds, server, root)
}

#[test]
fn sync_libraries_is_idempotent_and_preserves_user_configs() {
    let tmp = tempfile::tempdir().unwrap();
    let cfg_dir = tmp.path().join("config");
    let lib_dir = tmp.path().join("hd500/MemCardLibrary");
    fs::create_dir_all(lib_dir.join("pc-games")).unwrap();
    fs::create_dir_all(lib_dir.join("recomps")).unwrap();
    fs::create_dir_all(lib_dir.join("prefixes/hades/pfx")).unwrap();
    fs::create_dir_all(lib_dir.join("staging")).unwrap();

    let ludusavi_path = cfg_dir.join("ludusavi/config.yaml");
    fs::create_dir_all(ludusavi_path.parent().unwrap()).unwrap();
    let ludusavi_original = "\
---
runtime:
  threads: 2
roots:
  - path: /home/user/manual-games
    store: other
customGames:
  - name: Meu Jogo Manual
    files:
      - /home/user/.saves/manual.sav
";
    fs::write(&ludusavi_path, ludusavi_original).unwrap();

    let switch_path = cfg_dir.join("memcard/switch-sync.json");
    fs::create_dir_all(switch_path.parent().unwrap()).unwrap();
    fs::write(
        &switch_path,
        serde_json::to_string_pretty(&serde_json::json!({
            "remote": "memcard-jksv:",
            "auto_scan_mounted_drives": true,
            "recomp_scan_roots": ["~/Games"],
            "game_profiles": { "TotK": "Perfil A" },
            "games": [{ "name": "TotK", "jksv_folder": "TotK", "local_dir": "/x" }]
        }))
        .unwrap(),
    )
    .unwrap();

    let pc_sync_path = cfg_dir.join("memcard-pc-sync/config.json");
    fs::create_dir_all(pc_sync_path.parent().unwrap()).unwrap();
    fs::write(
        &pc_sync_path,
        serde_json::to_string_pretty(&serde_json::json!({
            "remote": "memcard-pc:",
            "staging_dir": "/tmp/old-staging"
        }))
        .unwrap(),
    )
    .unwrap();

    let paths = AgentConfigPaths {
        ludusavi_config: ludusavi_path.clone(),
        switch_sync_config: switch_path.clone(),
        pc_sync_config: pc_sync_path.clone(),
    };

    let lib = StorageLibraryDto {
        id: "lib-1".into(),
        label: "HD 500GB".into(),
        root_path: lib_dir.to_string_lossy().into_owned(),
        mount_point: Some(tmp.path().to_string_lossy().into_owned()),
        filesystem: Some("ext4".into()),
        disk_kind: DiskKind::Hdd,
        status: LibraryStatus::Online,
        is_default: true,
        subdirs: StorageLibrarySubdirsDto {
            pc_games: true,
            recomps: true,
            prefixes: true,
            roms: false,
            staging: true,
        },
        total_bytes: Some(500),
        free_bytes: Some(300),
        used_pct: Some(40.0),
        supports_linux_prefixes: true,
        low_space_warning: false,
        issues: vec![],
        created_at: "2026-12-21T18:00:00Z".into(),
        updated_at: "2026-12-21T18:00:00Z".into(),
        last_scanned_at: None,
    };

    let first = sync_libraries_to_agents(&[lib.clone()], &paths).unwrap();
    assert!(first.ludusavi_updated);
    assert_eq!(first.ludusavi_roots_added, 2);
    assert!(first.switch_sync_updated);
    assert!(first.pc_sync_staging_updated);
    assert!(first.warnings.is_empty());

    // Verifica preservação de campos manuais.
    let ludusavi_after = fs::read_to_string(&ludusavi_path).unwrap();
    assert!(ludusavi_after.contains("threads: 2"));
    assert!(ludusavi_after.contains("Meu Jogo Manual"));
    assert!(ludusavi_after.contains("/home/user/manual-games"));
    assert!(ludusavi_after.contains("pc-games"));
    assert!(ludusavi_after.contains("prefixes/hades/pfx"));
    assert!(ludusavi_after.contains("store: otherWine"));

    let switch_after: serde_json::Value =
        serde_json::from_str(&fs::read_to_string(&switch_path).unwrap()).unwrap();
    assert_eq!(switch_after["auto_scan_mounted_drives"], false);
    assert_eq!(switch_after["game_profiles"]["TotK"], "Perfil A");
    assert_eq!(switch_after["games"][0]["name"], "TotK");
    let roots = switch_after["recomp_scan_roots"].as_array().unwrap();
    assert!(roots.iter().any(|v| v.as_str() == Some("~/Games")));
    assert!(roots
        .iter()
        .any(|v| v.as_str().unwrap_or("").ends_with("hd500/MemCardLibrary/recomps")));

    let pc_after: serde_json::Value =
        serde_json::from_str(&fs::read_to_string(&pc_sync_path).unwrap()).unwrap();
    assert_eq!(
        pc_after["staging_dir"].as_str(),
        Some(lib_dir.join("staging").to_string_lossy().as_ref())
    );

    // Segunda execução deve ser estritamente idempotente (sem regravação nem novos backups).
    let ludusavi_baks_before = fs::read_dir(ludusavi_path.parent().unwrap())
        .unwrap()
        .filter(|e| e.as_ref().unwrap().file_name().to_string_lossy().contains(".bak"))
        .count();
    let second = sync_libraries_to_agents(&[lib], &paths).unwrap();
    assert!(!second.ludusavi_updated);
    assert_eq!(second.ludusavi_roots_added, 0);
    assert!(!second.switch_sync_updated);
    assert!(!second.pc_sync_staging_updated);
    let ludusavi_baks_after = fs::read_dir(ludusavi_path.parent().unwrap())
        .unwrap()
        .filter(|e| e.as_ref().unwrap().file_name().to_string_lossy().contains(".bak"))
        .count();
    assert_eq!(ludusavi_baks_before, ludusavi_baks_after);
}

#[test]
fn missing_agent_configs_emit_warnings_without_error() {
    let tmp = tempfile::tempdir().unwrap();
    let paths = AgentConfigPaths {
        ludusavi_config: tmp.path().join("nope/ludusavi/config.yaml"),
        switch_sync_config: tmp.path().join("nope/switch-sync.json"),
        pc_sync_config: tmp.path().join("nope/pc-sync.json"),
    };
    let result = sync_libraries_to_agents(&[], &paths).unwrap();
    assert!(!result.ludusavi_updated);
    assert!(!result.switch_sync_updated);
    assert!(!result.pc_sync_staging_updated);
    assert_eq!(result.warnings.len(), 2);
}

#[test]
fn add_scan_and_remove_library_preserves_all_files_on_disk() {
    let tmp = tempfile::tempdir().unwrap();
    let state = build_test_state(&tmp.path().join("app"));
    let parent = tmp.path().join("disk");
    fs::create_dir_all(&parent).unwrap();
    let agent_paths = AgentConfigPaths {
        ludusavi_config: tmp.path().join("cfg/ludusavi/config.yaml"),
        switch_sync_config: tmp.path().join("cfg/memcard/switch-sync.json"),
        pc_sync_config: tmp.path().join("cfg/memcard-pc-sync/config.json"),
    };

    let added = use_cases_storage::storage_add_library_with_paths(
        &state,
        StorageLibraryCreateInputDto {
            parent_path: parent.to_string_lossy().into_owned(),
            label: Some("Disco Teste".into()),
            is_default: None,
            subdirs: StorageLibrarySubdirsDto {
                pc_games: true,
                recomps: true,
                prefixes: true,
                roms: false,
                staging: false,
            },
            allow_incompatible_prefixes: Some(true),
        },
        &agent_paths,
    )
    .unwrap();
    assert!(added.is_default);

    let root = Path::new(&added.root_path);
    let sentinel = root.join("pc-games/MeuJogo/save.dat");
    fs::create_dir_all(sentinel.parent().unwrap()).unwrap();
    fs::write(&sentinel, b"save-precioso").unwrap();

    let scan = use_cases_storage::storage_scan_library(&state, &added.id).unwrap();
    assert_eq!(scan.pc_games_found, vec!["MeuJogo"]);

    let ops = state.repo.list_operations(10).unwrap();
    assert!(ops.iter().any(|o| o.kind == "storage_library_scan"));

    let after_scan = state.repo.get_storage_library(&added.id).unwrap().unwrap();
    assert!(after_scan.last_scanned_at.is_some());

    // Remoção nunca apaga nenhum arquivo do disco.
    use_cases_storage::storage_remove_library_with_paths(&state, &added.id, &agent_paths).unwrap();
    assert!(state.repo.list_storage_libraries().unwrap().is_empty());
    assert!(!state
        .repo
        .list_authorized_roots()
        .unwrap()
        .contains(&added.root_path));
    assert_eq!(fs::read(&sentinel).unwrap(), b"save-precioso");
    assert!(root.join(".memcard-library.json").is_file());
}

#[test]
fn provision_prefix_registers_otherwine_in_ludusavi() {
    let tmp = tempfile::tempdir().unwrap();
    let state = build_test_state(&tmp.path().join("app"));
    let parent = tmp.path().join("posix-disk");
    fs::create_dir_all(&parent).unwrap();
    let ludusavi_path = tmp.path().join("cfg/ludusavi/config.yaml");
    fs::create_dir_all(ludusavi_path.parent().unwrap()).unwrap();
    fs::write(&ludusavi_path, "---\nroots: []\n").unwrap();
    let agent_paths = AgentConfigPaths {
        ludusavi_config: ludusavi_path.clone(),
        switch_sync_config: tmp.path().join("cfg/memcard/switch-sync.json"),
        pc_sync_config: tmp.path().join("cfg/memcard-pc-sync/config.json"),
    };

    let lib = use_cases_storage::storage_add_library_with_paths(
        &state,
        StorageLibraryCreateInputDto {
            parent_path: parent.to_string_lossy().into_owned(),
            label: Some("SSD Principal".into()),
            is_default: Some(true),
            subdirs: StorageLibrarySubdirsDto::default(),
            allow_incompatible_prefixes: Some(true),
        },
        &agent_paths,
    )
    .unwrap();

    let fake_mounts = vec![
        memcard_desktop_lib::infrastructure::local::storage_libraries::disks::MountEntry {
            device: "/dev/nvme0n1p1".into(),
            mount_point: parent.to_string_lossy().into_owned(),
            filesystem: "ext4".into(),
            options: "rw".into(),
        },
    ];
    let fake_sys_block = tmp.path().join("sys_block");

    let first = use_cases_storage::storage_provision_prefix_with_mounts(
        &state,
        Some(&lib.id),
        "Baldur's Gate 3",
        &agent_paths,
        &fake_mounts,
        &fake_sys_block,
    )
    .unwrap();
    assert!(first.created);
    assert_eq!(first.slug, "baldur-s-gate-3");
    assert!(Path::new(&first.pfx_path).is_dir());
    assert!(first.ludusavi_updated);

    let yaml = fs::read_to_string(&ludusavi_path).unwrap();
    assert!(yaml.contains("prefixes/baldur-s-gate-3/pfx"));
    assert!(yaml.contains("store: otherWine"));

    // Segunda chamada é idempotente.
    let second = use_cases_storage::storage_provision_prefix_with_mounts(
        &state,
        Some(&lib.id),
        "Baldur's Gate 3",
        &agent_paths,
        &fake_mounts,
        &fake_sys_block,
    )
    .unwrap();
    assert!(!second.created);
    assert!(!second.ludusavi_updated);
}
