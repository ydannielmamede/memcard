use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

use chrono::Utc;
use sha2::{Digest, Sha256};
use uuid::Uuid;

use crate::domain::errors::{AppResult, DomainError};

const HASH_BUFFER_BYTES: usize = 64 * 1024;
const MAX_BACKUP_COLLISIONS: usize = 10_000;

/// Calcula o SHA-256 de um fatia de bytes em hexadecimal minúsculo.
pub fn sha256_bytes(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    hex::encode(hasher.finalize())
}

/// Calcula o SHA-256 de um arquivo via leitura em streaming (buffer de 64 KiB).
pub fn sha256_file(path: &Path) -> AppResult<String> {
    let mut file = File::open(path)
        .map_err(|err| map_io_error("Falha ao abrir arquivo para hash", path, err))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; HASH_BUFFER_BYTES];

    loop {
        let read = file
            .read(&mut buf)
            .map_err(|err| map_io_error("Falha ao ler arquivo para hash", path, err))?;
        if read == 0 {
            break;
        }
        hasher.update(&buf[..read]);
    }

    Ok(hex::encode(hasher.finalize()))
}

/// Cria uma cópia de backup com timestamp único (`<arquivo>.<prefixo>-<YYYYMMDD-HHMMSS>[-N]`).
///
/// Retorna `Ok(None)` quando o arquivo de origem não existe.
pub fn create_timestamped_backup(path: &Path, suffix_prefix: &str) -> AppResult<Option<PathBuf>> {
    if !path.exists() {
        return Ok(None);
    }

    let clean_prefix = suffix_prefix.trim().trim_start_matches('.');
    if clean_prefix.is_empty()
        || clean_prefix.contains('/')
        || clean_prefix.contains('\\')
        || clean_prefix.contains('\0')
    {
        return Err(DomainError::Validation(
            "Prefixo de sufixo de backup inválido.".to_string(),
        ));
    }

    let parent = match path.parent() {
        Some(p) if !p.as_os_str().is_empty() => p,
        _ => Path::new("."),
    };
    let file_name = path.file_name().ok_or_else(|| {
        DomainError::Validation("Caminho de arquivo sem nome válido.".to_string())
    })?;
    let file_name = file_name.to_string_lossy();
    let timestamp = Utc::now().format("%Y%m%d-%H%M%S").to_string();

    let mut source_file = File::open(path)
        .map_err(|err| map_io_error("Falha ao abrir origem para backup", path, err))?;
    let source_meta = source_file
        .metadata()
        .map_err(|err| map_io_error("Falha ao ler metadados para backup", path, err))?;
    if !source_meta.is_file() {
        return Err(DomainError::Validation(
            "A origem do backup precisa ser um arquivo regular.".to_string(),
        ));
    }

    for attempt in 0..=MAX_BACKUP_COLLISIONS {
        let candidate_name = if attempt == 0 {
            format!("{file_name}.{clean_prefix}-{timestamp}")
        } else {
            format!("{file_name}.{clean_prefix}-{timestamp}-{attempt}")
        };
        let backup_path = parent.join(candidate_name);

        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&backup_path)
        {
            Ok(mut dst) => {
                let mut guard = TempFileGuard::new(backup_path.clone());
                io::copy(&mut source_file, &mut dst).map_err(|err| {
                    map_io_error("Falha ao copiar arquivo para backup", &backup_path, err)
                })?;
                #[cfg(unix)]
                {
                    use std::os::unix::fs::PermissionsExt;
                    let mode = source_meta.permissions().mode();
                    dst.set_permissions(fs::Permissions::from_mode(mode))
                        .map_err(|err| {
                            map_io_error(
                                "Falha ao preservar permissões do backup",
                                &backup_path,
                                err,
                            )
                        })?;
                }
                dst.sync_all().map_err(|err| {
                    map_io_error("Falha ao sincronizar backup em disco", &backup_path, err)
                })?;
                guard.disarm();
                return Ok(Some(backup_path));
            }
            Err(err) if err.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(err) => {
                return Err(map_io_error(
                    "Falha ao criar arquivo de backup",
                    &backup_path,
                    err,
                ));
            }
        }
    }

    Err(DomainError::Conflict(
        "Não foi possível gerar um nome único de backup após múltiplas tentativas.".to_string(),
    ))
}

/// Escreve bytes de forma atômica via arquivo temporário no mesmo diretório + `sync_all` + `rename`.
///
/// Quando `preserve_mode` é `true` e o arquivo de destino já existe em sistemas Unix,
/// suas permissões POSIX originais são preservadas no arquivo temporário antes do rename.
pub fn atomic_write_bytes(path: &Path, bytes: &[u8], preserve_mode: bool) -> AppResult<()> {
    let parent = match path.parent() {
        Some(p) if !p.as_os_str().is_empty() => {
            fs::create_dir_all(p)
                .map_err(|err| map_io_error("Falha ao criar diretório pai", p, err))?;
            p
        }
        _ => Path::new("."),
    };

    let file_name = path.file_name().ok_or_else(|| {
        DomainError::Validation("Caminho de destino sem nome de arquivo.".to_string())
    })?;

    #[cfg(unix)]
    let existing_mode = if preserve_mode {
        use std::os::unix::fs::PermissionsExt;
        match fs::symlink_metadata(path) {
            Ok(meta) if meta.file_type().is_symlink() => {
                return Err(DomainError::Validation(
                    "Links simbólicos não são permitidos como destino de escrita atômica."
                        .to_string(),
                ));
            }
            Ok(meta) => Some(meta.permissions().mode() & 0o777),
            Err(err) if err.kind() == io::ErrorKind::NotFound => None,
            Err(err) => {
                return Err(map_io_error("Falha ao inspecionar destino", path, err));
            }
        }
    } else {
        None
    };

    #[cfg(not(unix))]
    let _ = preserve_mode;

    let tmp_path = unique_temp_path(parent, &file_name.to_string_lossy());
    let mut open_opts = OpenOptions::new();
    open_opts.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        open_opts.mode(existing_mode.unwrap_or(0o600));
    }
    let mut tmp_file = open_opts
        .open(&tmp_path)
        .map_err(|err| map_io_error("Falha ao criar arquivo temporário", &tmp_path, err))?;
    let mut guard = TempFileGuard::new(tmp_path.clone());

    tmp_file
        .write_all(bytes)
        .map_err(|err| map_io_error("Falha ao gravar arquivo temporário", &tmp_path, err))?;

    #[cfg(unix)]
    if let Some(mode) = existing_mode {
        use std::os::unix::fs::PermissionsExt;
        tmp_file
            .set_permissions(fs::Permissions::from_mode(mode))
            .map_err(|err| {
                map_io_error("Falha ao preservar permissões do arquivo", &tmp_path, err)
            })?;
    }

    tmp_file
        .sync_all()
        .map_err(|err| map_io_error("Falha ao sincronizar arquivo temporário", &tmp_path, err))?;
    drop(tmp_file);

    fs::rename(&tmp_path, path)
        .map_err(|err| map_io_error("Falha ao substituir arquivo de forma atômica", path, err))?;
    guard.disarm();

    // Sincronização best-effort do diretório pai para durabilidade do rename.
    if let Ok(dir) = File::open(parent) {
        let _ = dir.sync_all();
    }

    Ok(())
}

/// Escreve texto UTF-8 de forma atômica.
pub fn atomic_write_string(path: &Path, content: &str, preserve_mode: bool) -> AppResult<()> {
    atomic_write_bytes(path, content.as_bytes(), preserve_mode)
}

pub(crate) fn unique_temp_path(parent: &Path, base_name: &str) -> PathBuf {
    parent.join(format!(".{base_name}.tmp.{}", Uuid::new_v4().simple()))
}

pub(crate) fn map_io_error(context: &str, path: &Path, err: io::Error) -> DomainError {
    if err.kind() == io::ErrorKind::NotFound {
        return DomainError::NotFound(format!("{context} ({}): {err}", path.display()));
    }
    if err.kind() == io::ErrorKind::PermissionDenied {
        return DomainError::PermissionDenied(format!("{context} ({}): {err}", path.display()));
    }
    #[cfg(unix)]
    if err.raw_os_error() == Some(28) {
        return DomainError::DiskFull(format!(
            "Espaço insuficiente em disco — {context} ({}): {err}",
            path.display()
        ));
    }
    DomainError::Unexpected(format!("{context} ({}): {err}", path.display()))
}

pub(crate) struct TempFileGuard {
    path: PathBuf,
    active: bool,
}

impl TempFileGuard {
    pub(crate) fn new(path: PathBuf) -> Self {
        Self { path, active: true }
    }

    pub(crate) fn disarm(&mut self) {
        self.active = false;
    }
}

impl Drop for TempFileGuard {
    fn drop(&mut self) {
        if self.active {
            let _ = fs::remove_file(&self.path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_matches_known_vectors() {
        assert_eq!(
            sha256_bytes(b"hello"),
            "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
        );
        assert_eq!(
            sha256_bytes(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
    }

    #[test]
    fn sha256_file_streams_multiple_buffers() {
        let tmp = tempfile::tempdir().unwrap();
        let file_path = tmp.path().join("big.bin");
        let payload: Vec<u8> = (0..(HASH_BUFFER_BYTES * 3 + 17))
            .map(|i| (i % 251) as u8)
            .collect();
        fs::write(&file_path, &payload).unwrap();

        assert_eq!(sha256_file(&file_path).unwrap(), sha256_bytes(&payload));
    }

    #[test]
    fn backup_returns_none_when_source_missing() {
        let tmp = tempfile::tempdir().unwrap();
        let missing = tmp.path().join("nao-existe.json");
        assert_eq!(create_timestamped_backup(&missing, "bak").unwrap(), None);
    }

    #[test]
    fn backup_creates_unique_files_without_overwriting() {
        let tmp = tempfile::tempdir().unwrap();
        let source = tmp.path().join("config.json");
        fs::write(&source, "conteudo-v1").unwrap();

        let b1 = create_timestamped_backup(&source, "bak").unwrap().unwrap();
        fs::write(&source, "conteudo-v2").unwrap();
        let b2 = create_timestamped_backup(&source, ".bak").unwrap().unwrap();

        assert_ne!(b1, b2);
        assert!(b1.to_string_lossy().contains(".bak-"));
        assert!(b2.to_string_lossy().contains(".bak-"));
        assert_eq!(fs::read_to_string(&b1).unwrap(), "conteudo-v1");
        assert_eq!(fs::read_to_string(&b2).unwrap(), "conteudo-v2");
    }

    #[test]
    fn atomic_write_creates_parent_and_leaves_no_temp_file() {
        let tmp = tempfile::tempdir().unwrap();
        let target = tmp.path().join("nested").join("dir").join("state.json");

        atomic_write_string(&target, "{\"ok\":true}", false).unwrap();
        assert_eq!(fs::read_to_string(&target).unwrap(), "{\"ok\":true}");

        let entries: Vec<_> = fs::read_dir(target.parent().unwrap())
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert_eq!(entries, vec!["state.json"]);
    }

    #[cfg(unix)]
    #[test]
    fn atomic_write_preserves_unix_permissions() {
        use std::os::unix::fs::PermissionsExt;

        let tmp = tempfile::tempdir().unwrap();
        let target = tmp.path().join("secret.conf");
        fs::write(&target, "antigo").unwrap();
        fs::set_permissions(&target, fs::Permissions::from_mode(0o600)).unwrap();

        atomic_write_bytes(&target, b"novo-conteudo", true).unwrap();
        assert_eq!(fs::read_to_string(&target).unwrap(), "novo-conteudo");

        let mode = fs::metadata(&target).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
    }
}
