use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::error::CoreResult;
use crate::jksv::{is_meta_file, matches_ignore};

/// Abstração de filesystem que permite usar `LocalFsAdapter` no Desktop/Android-AllFiles
/// e um adaptador SAF (`DocumentFile`) vindo do Kotlin quando necessário.
pub trait StorageAdapter: Send + Sync {
    fn read_payload(
        &self,
        local_dir: &str,
        ignore_patterns: &[String],
    ) -> CoreResult<BTreeMap<String, Vec<u8>>>;

    fn write_payload(
        &self,
        local_dir: &str,
        payload: &BTreeMap<String, Vec<u8>>,
    ) -> CoreResult<()>;

    fn newest_mtime_secs(&self, local_dir: &str) -> CoreResult<Option<u64>>;
}

#[derive(Debug, Default, Clone)]
pub struct LocalFsAdapter;

impl LocalFsAdapter {
    fn walk_dir(
        base: &Path,
        current: &Path,
        ignore_patterns: &[String],
        out: &mut BTreeMap<String, Vec<u8>>,
    ) -> CoreResult<()> {
        if !current.is_dir() {
            return Ok(());
        }
        let mut entries: Vec<PathBuf> = std::fs::read_dir(current)?
            .filter_map(|e| e.ok().map(|de| de.path()))
            .collect();
        entries.sort();

        for path in entries {
            let Some(name) = path.file_name().and_then(|s| s.to_str()) else {
                continue;
            };
            if name.starts_with('.') {
                continue;
            }
            let meta = match std::fs::symlink_metadata(&path) {
                Ok(m) => m,
                Err(_) => continue,
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_dir() {
                Self::walk_dir(base, &path, ignore_patterns, out)?;
            } else if meta.is_file() {
                let rel = path
                    .strip_prefix(base)
                    .unwrap_or(&path)
                    .to_string_lossy()
                    .replace('\\', "/");
                if is_meta_file(&rel) || matches_ignore(&rel, ignore_patterns) {
                    continue;
                }
                out.insert(rel, std::fs::read(&path)?);
            }
        }
        Ok(())
    }
}

impl StorageAdapter for LocalFsAdapter {
    fn read_payload(
        &self,
        local_dir: &str,
        ignore_patterns: &[String],
    ) -> CoreResult<BTreeMap<String, Vec<u8>>> {
        let base = Path::new(local_dir);
        let mut out = BTreeMap::new();
        if base.is_dir() {
            Self::walk_dir(base, base, ignore_patterns, &mut out)?;
        }
        Ok(out)
    }

    fn write_payload(
        &self,
        local_dir: &str,
        payload: &BTreeMap<String, Vec<u8>>,
    ) -> CoreResult<()> {
        let base = Path::new(local_dir);
        std::fs::create_dir_all(base)?;
        for (rel, data) in payload {
            let dest = base.join(rel);
            if let Some(parent) = dest.parent() {
                std::fs::create_dir_all(parent)?;
            }
            std::fs::write(&dest, data)?;
        }
        Ok(())
    }

    fn newest_mtime_secs(&self, local_dir: &str) -> CoreResult<Option<u64>> {
        let base = Path::new(local_dir);
        if !base.is_dir() {
            return Ok(None);
        }
        let mut newest: Option<u64> = None;
        let mut stack = vec![base.to_path_buf()];
        while let Some(dir) = stack.pop() {
            let Ok(rd) = std::fs::read_dir(&dir) else {
                continue;
            };
            for entry in rd.flatten() {
                let path = entry.path();
                if let Ok(meta) = entry.metadata() {
                    if meta.is_dir() {
                        stack.push(path);
                    } else if meta.is_file() {
                        if let Ok(modified) = meta.modified() {
                            if let Ok(dur) = modified.duration_since(std::time::UNIX_EPOCH) {
                                let secs = dur.as_secs();
                                newest = Some(newest.map_or(secs, |cur| cur.max(secs)));
                            }
                        }
                    }
                }
            }
        }
        Ok(newest)
    }
}
