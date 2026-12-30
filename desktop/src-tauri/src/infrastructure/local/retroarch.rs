use std::collections::HashSet;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{RetroArchSaveFileDto, RetroArchScanResultDto};

const HASH_BUFFER_BYTES: usize = 64 * 1024;

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
}

fn expand_tilde(raw: &str) -> PathBuf {
    if let Some(rest) = raw.strip_prefix("~/") {
        if let Some(home) = home_dir() {
            return home.join(rest);
        }
    } else if raw == "~" {
        if let Some(home) = home_dir() {
            return home;
        }
    }
    PathBuf::from(raw)
}

/// Detecta o diretório de saves do RetroArch em modo somente leitura.
pub fn detect_retroarch_saves_dir(custom_path: Option<&str>) -> Option<PathBuf> {
    if let Some(raw) = custom_path.map(str::trim).filter(|s| !s.is_empty()) {
        let candidate = expand_tilde(raw);
        return candidate.is_dir().then_some(candidate);
    }

    let mut candidates = Vec::new();
    let config_home = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home_dir().map(|h| h.join(".config")));
    if let Some(cfg) = config_home {
        candidates.push(cfg.join("retroarch/saves"));
    }
    if let Some(home) = home_dir() {
        candidates.push(home.join(".var/app/org.libretro.RetroArch/config/retroarch/saves"));
        candidates.push(home.join(".var/app/org.libretro.RetroArch/.config/retroarch/saves"));
    }

    candidates.into_iter().find(|path| path.is_dir())
}

const MAX_HASH_FILE_BYTES: u64 = 64 * 1024 * 1024; // 64 MiB

#[cfg(test)]
thread_local! {
    static TEST_HASH_RECOMPUTES: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

#[derive(Clone, PartialEq, Eq)]
struct SaveIdentity {
    size: u64,
    modified: Option<std::time::SystemTime>,
    #[cfg(unix)]
    inode: (u64, u64),
    #[cfg(unix)]
    changed: (i64, i64),
    #[cfg(not(unix))]
    created: Option<std::time::SystemTime>,
}

impl From<&fs::Metadata> for SaveIdentity {
    fn from(meta: &fs::Metadata) -> Self {
        #[cfg(unix)]
        use std::os::unix::fs::MetadataExt;
        Self {
            size: meta.len(),
            modified: meta.modified().ok(),
            #[cfg(unix)]
            inode: (meta.dev(), meta.ino()),
            #[cfg(unix)]
            changed: (meta.ctime(), meta.ctime_nsec()),
            #[cfg(not(unix))]
            created: meta.created().ok(),
        }
    }
}

fn sha256_file_hex(path: &Path) -> AppResult<String> {
    use std::collections::HashMap;
    use std::sync::{Mutex, OnceLock};

    static HASH_CACHE: OnceLock<Mutex<HashMap<PathBuf, (SaveIdentity, String)>>> = OnceLock::new();

    let meta_pre = fs::metadata(path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao inspecionar save {}: {err}",
            path.display()
        ))
    })?;
    let initial = SaveIdentity::from(&meta_pre);
    let cache = HASH_CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    if let Ok(guard) = cache.lock() {
        if let Some((identity, hash)) = guard.get(path) {
            if initial.modified.is_some() && *identity == initial {
                return Ok(hash.clone());
            }
        }
    }

    #[cfg(test)]
    TEST_HASH_RECOMPUTES.with(|count| count.set(count.get() + 1));

    let mut file = File::open(path).map_err(|err| match err.kind() {
        std::io::ErrorKind::PermissionDenied => DomainError::PermissionDenied(format!(
            "Permissão negada ao ler save {}: {err}",
            path.display()
        )),
        _ => DomainError::Unexpected(format!("Falha ao abrir save {}: {err}", path.display())),
    })?;
    let meta = file.metadata().map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao inspecionar save {}: {err}",
            path.display()
        ))
    })?;
    if meta.len() > MAX_HASH_FILE_BYTES {
        return Err(DomainError::Validation(format!(
            "Arquivo {} excede o limite de hash ({MAX_HASH_FILE_BYTES} bytes).",
            path.display()
        )));
    }

    let changed = || DomainError::Conflict("Save alterado durante a leitura. Verifique novamente.".into());
    if SaveIdentity::from(&meta) != initial {
        return Err(changed());
    }

    let mut bytes_read = 0_u64;
    let mut hasher = Sha256::new();
    let mut buffer = [0u8; HASH_BUFFER_BYTES];
    loop {
        let read = file.read(&mut buffer).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao ler save {}: {err}", path.display()))
        })?;
        if read == 0 {
            break;
        }
        bytes_read += read as u64;
        if bytes_read > initial.size {
            return Err(changed());
        }
        hasher.update(&buffer[..read]);
    }
    let after = file.metadata().map_err(|_| changed())?;
    let current = fs::metadata(path).map_err(|_| changed())?;
    if bytes_read != initial.size
        || SaveIdentity::from(&after) != initial
        || SaveIdentity::from(&current) != initial
    {
        return Err(changed());
    }
    let digest = hex::encode(hasher.finalize());
    if let Ok(mut guard) = cache.lock() {
        if guard.len() >= 4096 {
            guard.clear();
        }
        guard.insert(path.to_path_buf(), (initial, digest.clone()));
    }
    Ok(digest)
}

fn to_relative_slash_path(root: &Path, path: &Path) -> String {
    let rel = path.strip_prefix(root).unwrap_or(path);
    rel.components()
        .map(|c| c.as_os_str().to_string_lossy().into_owned())
        .collect::<Vec<_>>()
        .join("/")
}

/// Faz varredura estritamente somente leitura nos saves do RetroArch, ignorando symlinks externos.
pub fn scan_retroarch_saves_readonly(
    custom_path: Option<&str>,
    max_files: usize,
) -> AppResult<RetroArchScanResultDto> {
    let Some(dir) = detect_retroarch_saves_dir(custom_path) else {
        return Ok(RetroArchScanResultDto {
            saves_dir: custom_path
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(str::to_string),
            found: false,
            file_count: 0,
            total_bytes: 0,
            files: Vec::new(),
            truncated: false,
        });
    };

    let saves_root = fs::canonicalize(&dir).map_err(|err| match err.kind() {
        std::io::ErrorKind::PermissionDenied => DomainError::PermissionDenied(format!(
            "Permissão negada ao acessar {}: {err}",
            dir.display()
        )),
        _ => DomainError::Unexpected(format!(
            "Falha ao resolver caminho {}: {err}",
            dir.display()
        )),
    })?;

    let mut stack = vec![saves_root.clone()];
    let mut visited_dirs = HashSet::new();
    visited_dirs.insert(saves_root.clone());

    let mut files = Vec::new();
    let mut total_bytes = 0u64;
    let mut truncated = false;

    'walk: while let Some(current_dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&current_dir) else {
            continue;
        };
        let mut child_paths = Vec::new();
        for entry in entries.flatten() {
            child_paths.push(entry.path());
        }
        child_paths.sort();

        for path in child_paths {
            let Ok(meta) = fs::symlink_metadata(&path) else {
                continue;
            };
            let file_type = meta.file_type();

            let (resolved_path, file_size) = if file_type.is_symlink() {
                let Ok(resolved) = fs::canonicalize(&path) else {
                    continue;
                };
                if !resolved.starts_with(&saves_root) {
                    continue;
                }
                let Ok(target_meta) = fs::metadata(&resolved) else {
                    continue;
                };
                if target_meta.is_dir() {
                    // Evita ciclos via symlink para diretórios internos.
                    continue;
                }
                if !target_meta.is_file() {
                    continue;
                }
                (resolved, target_meta.len())
            } else if file_type.is_dir() {
                if let Ok(resolved_dir) = fs::canonicalize(&path) {
                    if resolved_dir.starts_with(&saves_root)
                        && visited_dirs.insert(resolved_dir.clone())
                    {
                        stack.push(resolved_dir);
                    }
                }
                continue;
            } else if file_type.is_file() {
                (path.clone(), meta.len())
            } else {
                continue;
            };

            if files.len() >= max_files {
                truncated = true;
                break 'walk;
            }

            let sha256 = sha256_file_hex(&resolved_path)?;
            let relative_path = to_relative_slash_path(&saves_root, &path);
            total_bytes = total_bytes.saturating_add(file_size);
            files.push(RetroArchSaveFileDto {
                relative_path,
                bytes: file_size,
                sha256,
            });
        }
    }

    files.sort_by(|a, b| a.relative_path.cmp(&b.relative_path));
    let file_count = files.len();

    Ok(RetroArchScanResultDto {
        saves_dir: Some(saves_root.to_string_lossy().into_owned()),
        found: true,
        file_count,
        total_bytes,
        files,
        truncated,
    })
}

fn map_server_rel_to_retroarch_local(
    saves_dir: &Path,
    states_dir: &Path,
    rel_path: &str,
) -> Option<(PathBuf, PathBuf, String, bool)> {
    let norm = rel_path.replace('\\', "/");
    let trimmed = norm.trim_start_matches('/');
    let lower = trimmed.to_ascii_lowercase();

    let (base, inner, is_state) = if let Some(rest) = lower.strip_prefix("retroarch/saves/") {
        (saves_dir, &trimmed[trimmed.len() - rest.len()..], false)
    } else if let Some(rest) = lower.strip_prefix("retroarch/file/") {
        (saves_dir, &trimmed[trimmed.len() - rest.len()..], false)
    } else if let Some(rest) = lower.strip_prefix("retroarch/states/") {
        (states_dir, &trimmed[trimmed.len() - rest.len()..], true)
    } else if let Some(rest) = lower.strip_prefix("retroarch/state/") {
        (states_dir, &trimmed[trimmed.len() - rest.len()..], true)
    } else if let Some(rest) = lower.strip_prefix("file/") {
        (saves_dir, &trimmed[trimmed.len() - rest.len()..], false)
    } else if let Some(rest) = lower.strip_prefix("saves/") {
        (saves_dir, &trimmed[trimmed.len() - rest.len()..], false)
    } else if let Some(rest) = lower.strip_prefix("state/") {
        (states_dir, &trimmed[trimmed.len() - rest.len()..], true)
    } else if let Some(rest) = lower.strip_prefix("states/") {
        (states_dir, &trimmed[trimmed.len() - rest.len()..], true)
    } else {
        return None;
    };

    if inner.is_empty()
        || inner.split('/').any(|seg| seg.is_empty() || seg == "." || seg == "..")
    {
        return None;
    }

    let manifest_key = if is_state {
        format!("states/{inner}")
    } else {
        format!("saves/{inner}")
    };
    Some((base.to_path_buf(), base.join(inner), manifest_key, is_state))
}

fn remove_entries_from_manifest_local(config_dir: &Path, keys: &HashSet<String>) -> bool {
    if keys.is_empty() {
        return false;
    }
    let manifest_path = config_dir.join("manifest.local");
    let Ok(meta) = fs::symlink_metadata(&manifest_path) else {
        return false;
    };
    if meta.file_type().is_symlink() || !meta.is_file() {
        return false;
    }
    let Ok(raw) = fs::read_to_string(&manifest_path) else {
        return false;
    };
    let Ok(mut val) = serde_json::from_str::<serde_json::Value>(&raw) else {
        return false;
    };

    let mut changed = false;
    match &mut val {
        serde_json::Value::Array(items) => {
            let before = items.len();
            items.retain(|entry| {
                let Some(path) = entry.get("path").and_then(|v| v.as_str()) else {
                    return true;
                };
                let norm = path.replace('\\', "/").trim_start_matches('/').to_string();
                !keys.contains(&norm)
            });
            changed = items.len() != before;
        }
        serde_json::Value::Object(map) => {
            if let Some(serde_json::Value::Array(items)) = map.get_mut("files") {
                let before = items.len();
                items.retain(|entry| {
                    let Some(path) = entry.get("path").and_then(|v| v.as_str()) else {
                        return true;
                    };
                    let norm = path.replace('\\', "/").trim_start_matches('/').to_string();
                    !keys.contains(&norm)
                });
                changed = items.len() != before;
            } else {
                for key in keys {
                    if map.remove(key).is_some() {
                        changed = true;
                    }
                }
            }
        }
        _ => return false,
    }

    if !changed {
        return false;
    }
    let Ok(serialized) = serde_json::to_string_pretty(&val) else {
        return false;
    };
    let content = format!("{serialized}\n");
    crate::infrastructure::filesystem::atomic::atomic_write_bytes(
        &manifest_path,
        content.as_bytes(),
        false,
    )
    .is_ok()
}

/// Remove cópias locais do RetroArch correspondentes aos caminhos apagados no servidor.
pub fn delete_retroarch_local_saves(
    custom_saves_dir: Option<&str>,
    active_rel_paths: &[String],
    expected_sha256s: &[String],
    match_sha256: bool,
) -> (usize, Vec<String>) {
    let mut details = Vec::new();
    let Some(saves_dir) = detect_retroarch_saves_dir(custom_saves_dir) else {
        return (0, details);
    };
    let Some(config_dir) = saves_dir.parent().map(Path::to_path_buf) else {
        return (0, details);
    };
    let states_dir = config_dir.join("states");
    let expected_set: HashSet<String> = expected_sha256s
        .iter()
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty())
        .collect();

    let mut removed = 0usize;
    let mut manifest_keys = HashSet::new();

    for rel in active_rel_paths {
        let Some((root, target, manifest_key, is_state)) =
            map_server_rel_to_retroarch_local(&saves_dir, &states_dir, rel)
        else {
            continue;
        };
        let Ok(root_canon) = fs::canonicalize(&root) else {
            continue;
        };
        let Ok(meta) = fs::symlink_metadata(&target) else {
            continue;
        };
        if meta.file_type().is_symlink() || !meta.is_file() {
            continue;
        }
        let Ok(target_canon) = fs::canonicalize(&target) else {
            continue;
        };
        if !target_canon.starts_with(&root_canon) {
            continue;
        }
        if match_sha256 {
            let Ok(actual_sha) = sha256_file_hex(&target_canon) else {
                continue;
            };
            if !expected_set.contains(&actual_sha.to_ascii_lowercase()) {
                continue;
            }
        }
        if fs::remove_file(&target_canon).is_ok() {
            removed += 1;
            manifest_keys.insert(manifest_key);
            if is_state {
                let mut sidecar_name = target.as_os_str().to_os_string();
                sidecar_name.push(".png");
                let sidecar = PathBuf::from(sidecar_name);
                if let Ok(sc_meta) = fs::symlink_metadata(&sidecar) {
                    if !sc_meta.file_type().is_symlink() && sc_meta.is_file() {
                        if let Ok(sc_canon) = fs::canonicalize(&sidecar) {
                            if sc_canon.starts_with(&root_canon) && fs::remove_file(&sc_canon).is_ok()
                            {
                                removed += 1;
                            }
                        }
                    }
                }
            }
        }
    }

    let manifest_updated = remove_entries_from_manifest_local(&config_dir, &manifest_keys);
    if removed > 0 {
        details.push(format!("{removed} arquivo(s) local(is) do RetroArch removido(s)."));
    }
    if manifest_updated {
        details.push("manifest.local do RetroArch atualizado.".to_string());
    }
    (removed, details)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_dir_returns_found_false() {
        let dir = tempfile::tempdir().expect("tempdir");
        let missing = dir.path().join("no-retroarch-saves");
        let res = scan_retroarch_saves_readonly(Some(&missing.to_string_lossy()), 100)
            .expect("scan should succeed");
        assert!(!res.found);
        assert_eq!(res.file_count, 0);
        assert_eq!(res.total_bytes, 0);
        assert!(res.files.is_empty());
        assert!(!res.truncated);
    }

    #[test]
    fn scans_files_computes_sha256_and_ignores_escaping_symlinks() {
        let dir = tempfile::tempdir().expect("tempdir");
        let saves = dir.path().join("saves");
        let core_dir = saves.join("Snes9x");
        fs::create_dir_all(&core_dir).unwrap();

        let save_a = core_dir.join("chrono.srm");
        let payload = b"chrono-trigger-save-data";
        fs::write(&save_a, payload).unwrap();

        let outside = dir.path().join("secret.txt");
        fs::write(&outside, b"should-not-be-read").unwrap();

        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(&outside, saves.join("escape.srm")).unwrap();
        }

        let res = scan_retroarch_saves_readonly(Some(&saves.to_string_lossy()), 100)
            .expect("scan should succeed");
        assert!(res.found);
        assert_eq!(res.file_count, 1);
        assert_eq!(res.total_bytes, payload.len() as u64);
        assert!(!res.truncated);
        assert_eq!(res.files[0].relative_path, "Snes9x/chrono.srm");
        assert_eq!(res.files[0].sha256, hex::encode(Sha256::digest(payload)));
    }

    #[test]
    fn respects_max_files_truncation() {
        let dir = tempfile::tempdir().expect("tempdir");
        let saves = dir.path().join("saves");
        fs::create_dir_all(&saves).unwrap();
        fs::write(saves.join("a.srm"), b"aaa").unwrap();
        fs::write(saves.join("b.srm"), b"bbb").unwrap();

        let res = scan_retroarch_saves_readonly(Some(&saves.to_string_lossy()), 1)
            .expect("scan should succeed");
        assert!(res.found);
        assert_eq!(res.file_count, 1);
        assert!(res.truncated);
    }

    #[test]
    fn delete_retroarch_local_saves_respects_sha256_removes_sidecar_and_updates_manifest() {
        let dir = tempfile::tempdir().expect("tempdir");
        let cfg = dir.path().join("retroarch");
        let saves = cfg.join("saves").join("Snes9x");
        let states = cfg.join("states").join("Snes9x");
        fs::create_dir_all(&saves).unwrap();
        fs::create_dir_all(&states).unwrap();

        let srm = saves.join("Chrono.srm");
        fs::write(&srm, b"newer-local-save").unwrap();
        let state_file = states.join("Chrono.state1");
        let state_bytes = b"state-to-delete";
        fs::write(&state_file, state_bytes).unwrap();
        let png = states.join("Chrono.state1.png");
        fs::write(&png, b"png").unwrap();

        fs::write(
            cfg.join("manifest.local"),
            serde_json::to_string(&serde_json::json!([
                {"path": "saves/Snes9x/Chrono.srm", "hash": "keep"},
                {"path": "states/Snes9x/Chrono.state1", "hash": "drop"}
            ]))
            .unwrap(),
        )
        .unwrap();

        let expected_state_sha = hex::encode(Sha256::digest(state_bytes));
        let (removed, _details) = delete_retroarch_local_saves(
            Some(&cfg.join("saves").to_string_lossy()),
            &[
                "retroarch/saves/Snes9x/Chrono.srm".to_string(),
                "retroarch/states/Snes9x/Chrono.state1".to_string(),
                "retroarch/saves/../secret.txt".to_string(),
            ],
            &[expected_state_sha],
            true,
        );
        // srm had different SHA so kept; state + png removed
        assert_eq!(removed, 2);
        assert!(srm.exists());
        assert!(!state_file.exists());
        assert!(!png.exists());

        let manifest: serde_json::Value =
            serde_json::from_str(&fs::read_to_string(cfg.join("manifest.local")).unwrap()).unwrap();
        let items = manifest.as_array().unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["path"], "saves/Snes9x/Chrono.srm");
    }

    #[cfg(unix)]
    #[test]
    fn replaced_save_with_preserved_size_and_mtime_invalidates_cache() {
        let dir = tempfile::tempdir().unwrap();
        let slot = dir.path().join("slot.srm");
        let next = dir.path().join("next.srm");
        fs::write(&slot, b"old").unwrap();
        let modified = fs::metadata(&slot).unwrap().modified().unwrap();
        let old = sha256_file_hex(&slot).unwrap();
        fs::write(&next, b"new").unwrap();
        File::open(&next).unwrap().set_modified(modified).unwrap();
        fs::rename(&next, &slot).unwrap();
        assert_eq!(fs::metadata(&slot).unwrap().modified().unwrap(), modified);
        let new = sha256_file_hex(&slot).unwrap();
        assert_ne!(old, new);
        assert_eq!(new, hex::encode(Sha256::digest(b"new")));
    }

    #[test]
    fn sha256_file_hex_hits_cache_until_size_or_mtime_changes() {
        let dir = tempfile::tempdir().expect("tempdir");
        let save = dir.path().join("cache_check.srm");
        fs::write(&save, b"initial-bytes").unwrap();

        let before = TEST_HASH_RECOMPUTES.with(|count| count.get());
        let h1 = sha256_file_hex(&save).unwrap();
        let after_first = TEST_HASH_RECOMPUTES.with(|count| count.get());
        let h2 = sha256_file_hex(&save).unwrap();
        let after_second = TEST_HASH_RECOMPUTES.with(|count| count.get());
        assert_eq!(h1, h2);
        assert_eq!(after_first, before + 1);
        assert_eq!(after_second, after_first, "unchanged file must hit HASH_CACHE");
        assert_eq!(
            h1,
            hex::encode(Sha256::digest(b"initial-bytes")),
            "cached hash must match digest"
        );

        // Alterando o tamanho/conteúdo do arquivo, o hash deve ser recalculado imediatamente.
        fs::write(&save, b"updated-bytes-different-size").unwrap();
        let h3 = sha256_file_hex(&save).unwrap();
        let after_update = TEST_HASH_RECOMPUTES.with(|count| count.get());
        assert_eq!(after_update, after_second + 1);
        assert_eq!(h3, hex::encode(Sha256::digest(b"updated-bytes-different-size")));
        assert_ne!(h1, h3);
    }
}
