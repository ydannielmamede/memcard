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

fn sha256_file_hex(path: &Path) -> AppResult<String> {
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

    let mut hasher = Sha256::new();
    let mut buffer = [0u8; HASH_BUFFER_BYTES];
    loop {
        let read = file.read(&mut buffer).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao ler save {}: {err}", path.display()))
        })?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    Ok(hex::encode(hasher.finalize()))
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
}
