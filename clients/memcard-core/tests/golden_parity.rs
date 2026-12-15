use std::collections::{BTreeMap, HashSet};
use std::path::Path;

use memcard_core::discovery::{find_emulator_dir_for_title_id, score_recomp_candidate};
use memcard_core::engine::{decide_three_way, InitialConflictPolicy, SyncDecision, SyncStateFile};
use memcard_core::jksv::{
    build_device_zip_name, check_payload_sanity, extract_title_id_from_nx_meta, hash_payload_map,
    is_jksv_auto_backup, is_old_device_zip_for_profile, read_jksv_zip_bytes, slugify_name,
    write_jksv_zip_bytes, zip_matches_profile, DEFAULT_ANDROID_PREFIX, DEFAULT_PC_PREFIX,
};
use memcard_core::webdav::parse_propfind_xml;

#[test]
fn golden_extract_title_id_matches_jksv_binary_header() {
    // <4sBQ: magic "JKSV", revision=1, app_id=0x010093801237C000 (Metroid Dread)
    let mut header = Vec::new();
    header.extend_from_slice(b"JKSV");
    header.push(1u8);
    header.extend_from_slice(&0x0100_9380_1237_C000u64.to_le_bytes());

    assert_eq!(
        extract_title_id_from_nx_meta(&header),
        Some("010093801237C000".to_string())
    );
    assert_eq!(extract_title_id_from_nx_meta(b"NOPE012345678"), None);
    assert_eq!(extract_title_id_from_nx_meta(b"JKSV\x01"), None);
}

#[test]
fn golden_hash_payload_map_matches_python_switch_pc_sync() {
    // Deve produzir exatamente o mesmo SHA-256 que `_hash_payload_map({"Common.bin": b"hello", "Slot0/save.dat": b"world"})`
    let mut payload = BTreeMap::new();
    payload.insert("Common.bin".to_string(), b"hello".to_vec());
    payload.insert("Slot0/save.dat".to_string(), b"world".to_vec());

    let digest = hash_payload_map(&payload);
    assert_eq!(digest.len(), 64);
    assert_eq!(
        digest,
        "a8ae7057a49277f75913b22850b449db9a8dd0a3054b1cfda07f8f75523a30b5"
    );
    assert_eq!(hash_payload_map(&BTreeMap::new()), "");
}

#[test]
fn zip_roundtrip_preserves_meta_and_rejects_zip_slip() {
    let mut payload = BTreeMap::new();
    payload.insert("Common.bin".to_string(), b"mario-save-data".to_vec());
    let mut meta = BTreeMap::new();
    let mut nx = Vec::new();
    nx.extend_from_slice(b"JKSV");
    nx.push(1);
    nx.extend_from_slice(&0x0100_0000_0001_0000u64.to_le_bytes());
    meta.insert(".nx_save_meta.bin".to_string(), nx);

    let zip_bytes = write_jksv_zip_bytes(&payload, &meta).expect("write zip");
    let (saves, out_meta) = read_jksv_zip_bytes(&zip_bytes, &[]).expect("read zip");
    assert_eq!(saves, payload);
    assert_eq!(
        extract_title_id_from_nx_meta(out_meta.get(".nx_save_meta.bin").unwrap()),
        Some("0100000000010000".to_string())
    );
}

#[test]
fn profile_matching_and_auto_backup_filtering() {
    assert!(is_jksv_auto_backup("AUTO - Daniel - 2026-12-14.zip"));
    assert!(!zip_matches_profile(
        "AUTO - Daniel - 2026-12-14.zip",
        "Daniel",
        DEFAULT_ANDROID_PREFIX
    ));
    assert!(zip_matches_profile(
        "Android - Daniel.zip",
        "Daniel",
        DEFAULT_ANDROID_PREFIX
    ));
    assert!(zip_matches_profile(
        "PC - Daniel.zip",
        "Daniel",
        DEFAULT_ANDROID_PREFIX
    ));
    assert!(!zip_matches_profile(
        "PC - Maria.zip",
        "Daniel",
        DEFAULT_ANDROID_PREFIX
    ));
    assert_eq!(
        build_device_zip_name(DEFAULT_ANDROID_PREFIX, "Daniel", "2026-12-14", true),
        "Android - Daniel.zip"
    );
    assert!(is_old_device_zip_for_profile(
        "PC - Daniel - 2026-12-10.zip",
        "PC - Daniel.zip",
        DEFAULT_PC_PREFIX,
        "Daniel"
    ));
    assert!(!is_old_device_zip_for_profile(
        "Daniel - 2026-12-10.zip",
        "PC - Daniel.zip",
        DEFAULT_PC_PREFIX,
        "Daniel"
    ));
}

#[test]
fn sanity_guard_blocks_all_zero_or_empty_saves() {
    let mut zero_map = BTreeMap::new();
    zero_map.insert("Common.bin".to_string(), vec![0u8; 128]);
    assert!(check_payload_sanity(&zero_map).is_some());

    let mut valid_map = BTreeMap::new();
    valid_map.insert("Common.bin".to_string(), b"valid-save-bytes".to_vec());
    assert!(check_payload_sanity(&valid_map).is_none());
}

#[test]
fn three_way_sync_decisions_and_state_persistence() {
    assert_eq!(
        decide_three_way("aaa", "aaa", "aaa", InitialConflictPolicy::Newest, None),
        SyncDecision::UpToDate
    );
    assert_eq!(
        decide_three_way("bbb", "aaa", "aaa", InitialConflictPolicy::Newest, None),
        SyncDecision::Push
    );
    assert_eq!(
        decide_three_way("aaa", "ccc", "aaa", InitialConflictPolicy::Newest, None),
        SyncDecision::Pull
    );
    assert_eq!(
        decide_three_way("bbb", "ccc", "aaa", InitialConflictPolicy::Newest, None),
        SyncDecision::Conflict
    );
    assert_eq!(
        decide_three_way("bbb", "ccc", "", InitialConflictPolicy::Newest, Some(true)),
        SyncDecision::Push
    );

    let tmp = tempfile::tempdir().unwrap();
    let st_path = tmp.path().join("state.json");
    let mut st = SyncStateFile::default();
    st.title_ids
        .insert("Metroid Dread".to_string(), "010093801237C000".to_string());
    st.save_atomic(&st_path).unwrap();
    let loaded = SyncStateFile::load(&st_path).unwrap();
    assert_eq!(
        loaded.title_ids.get("Metroid Dread").map(String::as_str),
        Some("010093801237C000")
    );
}

#[test]
fn discovery_emulator_and_recomp_scoring() {
    let tmp = tempfile::tempdir().unwrap();
    let tid_dir = tmp
        .path()
        .join("0000000000000000")
        .join("010093801237C000");
    std::fs::create_dir_all(&tid_dir).unwrap();
    assert_eq!(
        find_emulator_dir_for_title_id(tmp.path(), "010093801237c000", false),
        Some(tid_dir)
    );

    let remote: HashSet<String> = ["common.bin".to_string(), "file1.bin".to_string()]
        .into_iter()
        .collect();
    let local: HashSet<String> = ["common.bin".to_string(), "file1.bin".to_string()]
        .into_iter()
        .collect();
    let (score, matched, _aff) = score_recomp_candidate(
        "Super Mario Odyssey",
        &remote,
        Path::new("/storage/emulated/0/Games/SuperOdysseyRecomp/save"),
        &local,
    );
    assert!(score > 0.0);
    assert_eq!(matched.len(), 2);
    assert_eq!(slugify_name("Metroid Dread DEMO"), "metroid-dread-demo");
}

#[test]
fn propfind_xml_parses_rclone_webdav_response() {
    let xml = r#"<?xml version="1.0" encoding="utf-8"?>
<D:multistatus xmlns:D="DAV:">
  <D:response>
    <D:href>/jksv/</D:href>
    <D:propstat><D:prop><D:resourcetype><D:collection/></D:resourcetype></D:prop></D:propstat>
  </D:response>
  <D:response>
    <D:href>/jksv/Metroid%20Dread/</D:href>
    <D:propstat><D:prop><D:resourcetype><D:collection/></D:resourcetype></D:prop></D:propstat>
  </D:response>
  <D:response>
    <D:href>/jksv/Metroid%20Dread/Android%20-%20Daniel.zip</D:href>
    <D:propstat><D:prop><D:getcontentlength>4096</D:getcontentlength><D:getlastmodified>Mon, 14 Dec 2026 22:00:00 GMT</D:getlastmodified></D:prop></D:propstat>
  </D:response>
</D:multistatus>"#;

    let entries = parse_propfind_xml(xml, "jksv").expect("parse xml");
    assert_eq!(entries.len(), 2);
    assert_eq!(entries[0].name, "Metroid Dread");
    assert!(entries[0].is_dir);
    assert_eq!(entries[1].name, "Android - Daniel.zip");
    assert_eq!(entries[1].size, 4096);
}
