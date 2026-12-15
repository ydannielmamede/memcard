use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};

use memcard_core::conflicts::ConflictResolution;
use memcard_core::engine::InitialConflictPolicy;
use memcard_core::jksv::{write_jksv_zip_bytes, DEFAULT_ANDROID_PREFIX};
use memcard_core::orchestrator::{sync_all_games, CoreSyncConfig, GameMappingConfig};
use memcard_core::storage::LocalFsAdapter;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;

type MemStore = Arc<Mutex<BTreeMap<String, Vec<u8>>>>;

fn percent_decode(input: &str) -> String {
    let mut out = Vec::with_capacity(input.len());
    let b = input.as_bytes();
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Ok(h) = std::str::from_utf8(&b[i + 1..i + 3]) {
                if let Ok(v) = u8::from_str_radix(h, 16) {
                    out.push(v);
                    i += 3;
                    continue;
                }
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn percent_encode_path(path: &str) -> String {
    const HEX: &[u8; 16] = b"0123456789ABCDEF";
    path.split('/')
        .map(|seg| {
            let mut out = String::with_capacity(seg.len());
            for &b in seg.as_bytes() {
                if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~') {
                    out.push(b as char);
                } else {
                    out.push('%');
                    out.push(HEX[(b >> 4) as usize] as char);
                    out.push(HEX[(b & 0x0f) as usize] as char);
                }
            }
            out
        })
        .collect::<Vec<_>>()
        .join("/")
}

async fn spawn_mock_webdav(store: MemStore) -> String {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();

    tokio::spawn(async move {
        loop {
            let Ok((mut stream, _)) = listener.accept().await else {
                break;
            };
            let store = Arc::clone(&store);
            tokio::spawn(async move {
                let mut raw = Vec::new();
                let mut chunk = [0u8; 4096];
                let header_end;
                loop {
                    let n = match stream.read(&mut chunk).await {
                        Ok(0) | Err(_) => return,
                        Ok(n) => n,
                    };
                    raw.extend_from_slice(&chunk[..n]);
                    if let Some(pos) = raw.windows(4).position(|w| w == b"\r\n\r\n") {
                        header_end = pos + 4;
                        break;
                    }
                }
                let head_str = String::from_utf8_lossy(&raw[..header_end]).to_string();
                let mut content_len: usize = 0;
                for line in head_str.lines().skip(1) {
                    if let Some((k, v)) = line.split_once(':') {
                        if k.trim().eq_ignore_ascii_case("content-length") {
                            content_len = v.trim().parse().unwrap_or(0);
                        }
                    }
                }
                while raw.len() < header_end + content_len {
                    let n = match stream.read(&mut chunk).await {
                        Ok(0) | Err(_) => break,
                        Ok(n) => n,
                    };
                    raw.extend_from_slice(&chunk[..n]);
                }
                let body = raw[header_end..header_end.min(raw.len()) + content_len.min(raw.len().saturating_sub(header_end))].to_vec();

                let first_line = head_str.lines().next().unwrap_or("");
                let mut parts = first_line.split_whitespace();
                let method = parts.next().unwrap_or("GET");
                let raw_path = parts.next().unwrap_or("/");
                let decoded_path = percent_decode(raw_path).trim_matches('/').to_string();

                let (status, ctype, resp_body): (&str, &str, Vec<u8>) = match method {
                    "MKCOL" => ("201 Created", "text/plain", Vec::new()),
                    "PUT" => {
                        store.lock().unwrap().insert(decoded_path, body);
                        ("201 Created", "text/plain", Vec::new())
                    }
                    "DELETE" => {
                        store.lock().unwrap().remove(&decoded_path);
                        ("204 No Content", "text/plain", Vec::new())
                    }
                    "GET" => {
                        if let Some(data) = store.lock().unwrap().get(&decoded_path).cloned() {
                            ("200 OK", "application/octet-stream", data)
                        } else {
                            ("404 Not Found", "text/plain", b"not found".to_vec())
                        }
                    }
                    "PROPFIND" => {
                        let prefix = if decoded_path.is_empty() {
                            String::new()
                        } else {
                            format!("{decoded_path}/")
                        };
                        let guard = store.lock().unwrap();
                        let mut xml = String::from(
                            "<?xml version=\"1.0\" encoding=\"utf-8\"?><D:multistatus xmlns:D=\"DAV:\">",
                        );
                        xml.push_str(&format!(
                            "<D:response><D:href>/{}/</D:href><D:propstat><D:prop><D:resourcetype><D:collection/></D:resourcetype></D:prop></D:propstat></D:response>",
                            percent_encode_path(&decoded_path)
                        ));
                        for (k, v) in guard.iter() {
                            if let Some(rest) = k.strip_prefix(&prefix) {
                                if !rest.is_empty() && !rest.contains('/') {
                                    xml.push_str(&format!(
                                        "<D:response><D:href>/{}</D:href><D:propstat><D:prop><D:getcontentlength>{}</D:getcontentlength><D:getlastmodified>Mon, 14 Dec 2026 22:00:00 GMT</D:getlastmodified></D:prop></D:propstat></D:response>",
                                        percent_encode_path(k),
                                        v.len()
                                    ));
                                }
                            }
                        }
                        xml.push_str("</D:multistatus>");
                        ("207 Multi-Status", "application/xml; charset=utf-8", xml.into_bytes())
                    }
                    _ => ("405 Method Not Allowed", "text/plain", Vec::new()),
                };

                let reply = format!(
                    "HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    resp_body.len()
                );
                let _ = stream.write_all(reply.as_bytes()).await;
                let _ = stream.write_all(&resp_body).await;
            });
        }
    });

    format!("http://{addr}")
}

#[tokio::test]
async fn e2e_failover_push_pull_conflict_and_panel_resolution() {
    let store: MemStore = Arc::new(Mutex::new(BTreeMap::new()));
    let mock_url = spawn_mock_webdav(Arc::clone(&store)).await;

    let tmp = tempfile::tempdir().unwrap();
    let local_save_dir = tmp.path().join("odyssey_save");
    let state_dir = tmp.path().join("state");
    std::fs::create_dir_all(&local_save_dir).unwrap();
    std::fs::write(local_save_dir.join("Common.bin"), b"initial-android-progress-12345").unwrap();

    // 1st URL unreachable -> must fail over automatically to mock_url
    let cfg = CoreSyncConfig {
        webdav_urls: vec!["http://127.0.0.1:1".to_string(), mock_url.clone()],
        username: "memcard".to_string(),
        password: "secret".to_string(),
        device_id: "pixel-8-test".to_string(),
        hostname: "Pixel-8".to_string(),
        os: "android".to_string(),
        device_prefix: DEFAULT_ANDROID_PREFIX.to_string(),
        state_dir: state_dir.to_string_lossy().to_string(),
        jksv_profile: "Daniel".to_string(),
        game_profiles: BTreeMap::new(),
        initial_conflict_policy: InitialConflictPolicy::Newest,
        fixed_zip_mode: true,
        cleanup_old_zips: true,
        games: vec![GameMappingConfig {
            name: "Super Mario Odyssey".to_string(),
            jksv_folder: "Super Mario Odyssey".to_string(),
            local_dir: local_save_dir.to_string_lossy().to_string(),
            jksv_profile: String::new(),
            ignore_patterns: Vec::new(),
            enabled: true,
        }],
    };
    let storage = LocalFsAdapter;

    // 1. Initial Push + Failover + Telemetry
    let run1 = sync_all_games(&cfg, &storage).await.expect("initial push");
    assert_eq!(run1.active_origin, mock_url);
    assert!(run1.telemetry_published);
    assert_eq!(run1.outcomes[0].action, "pushed");
    assert_eq!(run1.outcomes[0].remote_zip, "Android - Daniel.zip");
    {
        let guard = store.lock().unwrap();
        assert!(guard.contains_key("jksv/Super Mario Odyssey/Android - Daniel.zip"));
        assert!(guard.contains_key("jksv/.memcard-clients/pixel-8-test.json"));
    }

    // 2. Both sides diverge -> Conflict opened + uploaded to .memcard-conflicts/
    std::fs::write(local_save_dir.join("Common.bin"), b"android-offline-edit-99999").unwrap();
    let mut switch_payload = BTreeMap::new();
    switch_payload.insert("Common.bin".to_string(), b"switch-offline-edit-77777".to_vec());
    let mut switch_meta = BTreeMap::new();
    let mut nx = Vec::new();
    nx.extend_from_slice(b"JKSV");
    nx.push(1);
    nx.extend_from_slice(&0x0100_0000_0001_0000u64.to_le_bytes());
    switch_meta.insert(".nx_save_meta.bin".to_string(), nx);
    let switch_zip = write_jksv_zip_bytes(&switch_payload, &switch_meta).unwrap();
    store
        .lock()
        .unwrap()
        .insert("jksv/Super Mario Odyssey/Daniel - 2026-12-14.zip".to_string(), switch_zip);

    let run2 = sync_all_games(&cfg, &storage).await.expect("conflict run");
    assert_eq!(run2.conflicts_opened, 1);
    assert_eq!(run2.outcomes[0].action, "conflict");
    assert!(store
        .lock()
        .unwrap()
        .contains_key("jksv/.memcard-conflicts/super-mario-odyssey.json"));

    // 3. Panel publishes resolution choosing "switch" -> next sync pulls Switch save!
    let res_obj = ConflictResolution {
        conflict_id: 99,
        jksv_folder: "Super Mario Odyssey".to_string(),
        chosen_side: "switch".to_string(),
        chosen_zip: "Daniel - 2026-12-14.zip".to_string(),
        resolved_at: "2026-12-14T23:55:00+00:00".to_string(),
    };
    store.lock().unwrap().insert(
        "jksv/.memcard-conflicts/super-mario-odyssey.resolved.json".to_string(),
        serde_json::to_vec(&res_obj).unwrap(),
    );

    let run3 = sync_all_games(&cfg, &storage).await.expect("resolution pull");
    assert_eq!(run3.outcomes[0].action, "pulled");
    assert_eq!(
        std::fs::read(local_save_dir.join("Common.bin")).unwrap(),
        b"switch-offline-edit-77777"
    );
    // Cached .nx_save_meta.bin preserved!
    assert!(state_dir
        .join("meta")
        .join("super-mario-odyssey")
        .join(".nx_save_meta.bin")
        .is_file());
}
