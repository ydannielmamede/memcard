use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use chrono::Utc;

use crate::domain::redaction::redact_secrets;

const MAX_LOG_BYTES: u64 = 2 * 1024 * 1024; // 2 MiB por arquivo

/// Logger local simples com rotação e redação automática de segredos.
pub struct LocalLogger {
    path: PathBuf,
    guard: Mutex<()>,
}

impl LocalLogger {
    pub fn new(log_dir: &Path) -> Self {
        let _ = fs::create_dir_all(log_dir);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(log_dir, fs::Permissions::from_mode(0o700));
        }
        Self {
            path: log_dir.join("memcard-desktop.log"),
            guard: Mutex::new(()),
        }
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn info(&self, operation_id: Option<&str>, message: &str) {
        self.write("INFO", operation_id, message);
    }

    pub fn warn(&self, operation_id: Option<&str>, message: &str) {
        self.write("WARN", operation_id, message);
    }

    pub fn error(&self, operation_id: Option<&str>, message: &str) {
        self.write("ERROR", operation_id, message);
    }

    fn write(&self, level: &str, operation_id: Option<&str>, message: &str) {
        let _lock = self.guard.lock().unwrap_or_else(|e| e.into_inner());
        if let Ok(meta) = fs::metadata(&self.path) {
            if meta.len() >= MAX_LOG_BYTES {
                let rotated = self.path.with_extension("log.1");
                let _ = fs::rename(&self.path, rotated);
            }
        }
        let safe_msg = redact_secrets(message).replace(['\n', '\r'], " ");
        let op = operation_id.unwrap_or("-").replace(['\n', '\r'], "_");
        let line = format!(
            "{} [{}] op={} {}\n",
            Utc::now().to_rfc3339(),
            level,
            op,
            safe_msg
        );
        let mut opts = OpenOptions::new();
        opts.create(true).append(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            opts.mode(0o600);
        }
        if let Ok(mut file) = opts.open(&self.path) {
            let _ = file.write_all(line.as_bytes());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_tokens_written_to_log() {
        let tmp = tempfile::tempdir().unwrap();
        let logger = LocalLogger::new(tmp.path());
        logger.info(Some("op-1"), "Usando Bearer mc_secret_token_xyz");
        let content = fs::read_to_string(logger.path()).unwrap();
        assert!(content.contains("op=op-1"));
        assert!(!content.contains("mc_secret_token_xyz"));
        assert!(content.contains("[REDACTED]"));
    }
}
