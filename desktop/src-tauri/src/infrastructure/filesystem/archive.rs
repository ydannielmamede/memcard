use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use zip::ZipArchive;

use crate::domain::errors::{AppResult, DomainError};

use super::atomic::map_io_error;
use super::path_safety::{ensure_within_root, validate_relative_path};

pub const MAX_ZIP_ENTRIES: usize = 10_000;
pub const MAX_ZIP_UNCOMPRESSED_BYTES: u64 = 512 * 1024 * 1024;
const EXTRACT_BUFFER_BYTES: usize = 64 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ZipEntrySummary {
    pub name: String,
    pub size: u64,
    pub compressed_size: u64,
    pub is_dir: bool,
}

/// Inspeciona um arquivo ZIP validando limites de quantidade/tamanho,
/// ausência de zip-slip e ausência de links simbólicos ou arquivos especiais.
pub fn inspect_zip(path: &Path) -> AppResult<Vec<ZipEntrySummary>> {
    inspect_zip_with_limits(path, MAX_ZIP_ENTRIES, MAX_ZIP_UNCOMPRESSED_BYTES)
}

/// Extrai um arquivo ZIP com segurança em `dest_dir`, prevenindo zip-slip,
/// rejeitando symlinks, impondo limites reais por leitura limitada e
/// limpando artefatos parciais em caso de erro.
pub fn extract_zip_safely(zip_path: &Path, dest_dir: &Path) -> AppResult<usize> {
    extract_zip_with_limits(
        zip_path,
        dest_dir,
        MAX_ZIP_ENTRIES,
        MAX_ZIP_UNCOMPRESSED_BYTES,
        MAX_ZIP_UNCOMPRESSED_BYTES,
    )
}

fn inspect_zip_with_limits(
    path: &Path,
    max_entries: usize,
    max_total_bytes: u64,
) -> AppResult<Vec<ZipEntrySummary>> {
    let file =
        File::open(path).map_err(|err| map_io_error("Falha ao abrir arquivo ZIP", path, err))?;
    let mut archive = ZipArchive::new(file)
        .map_err(|err| DomainError::Validation(format!("Arquivo ZIP inválido: {err}")))?;

    if archive.len() > max_entries {
        return Err(DomainError::Validation(format!(
            "Arquivo ZIP excede o limite de entradas ({} > {max_entries}).",
            archive.len()
        )));
    }

    let mut total_declared: u64 = 0;
    let mut summaries = Vec::with_capacity(archive.len());

    for idx in 0..archive.len() {
        let entry = archive
            .by_index(idx)
            .map_err(|err| DomainError::Validation(format!("Entrada ZIP inválida: {err}")))?;

        if entry.is_symlink() || is_forbidden_unix_type(entry.unix_mode()) {
            return Err(DomainError::Validation(format!(
                "Arquivo ZIP contém link simbólico ou arquivo especial não permitido: '{}'.",
                entry.name()
            )));
        }

        let _safe_rel = validate_zip_entry_name(entry.name(), entry.enclosed_name())?;
        total_declared = total_declared.checked_add(entry.size()).ok_or_else(|| {
            DomainError::Validation(
                "Estouro de tamanho ao calcular bytes descompactados do ZIP.".to_string(),
            )
        })?;

        if total_declared > max_total_bytes {
            return Err(DomainError::Validation(format!(
                "Arquivo ZIP excede o limite total descompactado ({total_declared} > {max_total_bytes} bytes)."
            )));
        }

        summaries.push(ZipEntrySummary {
            name: entry.name().to_string(),
            size: entry.size(),
            compressed_size: entry.compressed_size(),
            is_dir: entry.is_dir(),
        });
    }

    Ok(summaries)
}

fn extract_zip_with_limits(
    zip_path: &Path,
    dest_dir: &Path,
    max_entries: usize,
    max_total_bytes: u64,
    max_entry_bytes: u64,
) -> AppResult<usize> {
    let file = File::open(zip_path)
        .map_err(|err| map_io_error("Falha ao abrir arquivo ZIP", zip_path, err))?;
    let mut archive = ZipArchive::new(file)
        .map_err(|err| DomainError::Validation(format!("Arquivo ZIP inválido: {err}")))?;

    if archive.len() > max_entries {
        return Err(DomainError::Validation(format!(
            "Arquivo ZIP excede o limite de entradas ({} > {max_entries}).",
            archive.len()
        )));
    }

    let dest_existed = dest_dir.exists();
    fs::create_dir_all(dest_dir)
        .map_err(|err| map_io_error("Falha ao criar diretório de extração", dest_dir, err))?;
    let canon_dest = fs::canonicalize(dest_dir)
        .map_err(|err| map_io_error("Falha ao resolver diretório de extração", dest_dir, err))?;

    let mut tracker = ExtractionTracker::new(!dest_existed, canon_dest.clone());
    let mut total_written: u64 = 0;
    let mut extracted_count: usize = 0;
    let mut buf = [0u8; EXTRACT_BUFFER_BYTES];

    let result = (|| -> AppResult<usize> {
        for idx in 0..archive.len() {
            let mut entry = archive
                .by_index(idx)
                .map_err(|err| DomainError::Validation(format!("Entrada ZIP inválida: {err}")))?;

            if entry.is_symlink() || is_forbidden_unix_type(entry.unix_mode()) {
                return Err(DomainError::Validation(format!(
                    "Arquivo ZIP contém link simbólico ou arquivo especial não permitido: '{}'.",
                    entry.name()
                )));
            }

            let safe_rel = validate_zip_entry_name(entry.name(), entry.enclosed_name())?;

            if entry.size() > max_entry_bytes {
                return Err(DomainError::Validation(format!(
                    "Entrada '{}' excede o limite por arquivo ({} > {max_entry_bytes} bytes).",
                    entry.name(),
                    entry.size()
                )));
            }

            let target_path = ensure_within_root(&canon_dest, &canon_dest.join(&safe_rel))?;

            if entry.is_dir() {
                tracker.ensure_dir(&target_path)?;
                continue;
            }

            if let Some(parent) = target_path.parent() {
                let safe_parent = ensure_within_root(&canon_dest, parent)?;
                tracker.ensure_dir(&safe_parent)?;
            }

            if let Ok(meta) = fs::symlink_metadata(&target_path) {
                if meta.file_type().is_symlink() {
                    return Err(DomainError::PermissionDenied(format!(
                        "Destino é um link simbólico não permitido: '{}'.",
                        target_path.display()
                    )));
                }
            }

            let mut out_file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&target_path)
                .map_err(|err| {
                    map_io_error("Falha ao criar arquivo extraído", &target_path, err)
                })?;
            tracker.record_file(target_path.clone());

            let mut entry_written: u64 = 0;
            loop {
                let read = entry.read(&mut buf).map_err(|err| {
                    DomainError::Validation(format!(
                        "Falha ao descompactar '{}': {err}",
                        entry.name()
                    ))
                })?;
                if read == 0 {
                    break;
                }
                let chunk = read as u64;
                entry_written = entry_written.checked_add(chunk).ok_or_else(|| {
                    DomainError::Validation(
                        "Estouro de tamanho ao extrair entrada ZIP.".to_string(),
                    )
                })?;
                total_written = total_written.checked_add(chunk).ok_or_else(|| {
                    DomainError::Validation(
                        "Estouro de tamanho ao extrair arquivo ZIP.".to_string(),
                    )
                })?;

                if entry_written > max_entry_bytes {
                    return Err(DomainError::Validation(format!(
                        "Entrada '{}' excedeu o limite real de bytes ({entry_written} > {max_entry_bytes}).",
                        entry.name()
                    )));
                }
                if total_written > max_total_bytes {
                    return Err(DomainError::Validation(format!(
                        "Arquivo ZIP excedeu o limite total real de bytes ({total_written} > {max_total_bytes})."
                    )));
                }

                out_file.write_all(&buf[..read]).map_err(|err| {
                    map_io_error("Falha ao gravar arquivo extraído", &target_path, err)
                })?;
            }

            out_file.sync_all().map_err(|err| {
                map_io_error("Falha ao sincronizar arquivo extraído", &target_path, err)
            })?;
            extracted_count += 1;
        }

        Ok(extracted_count)
    })();

    if result.is_err() {
        tracker.cleanup();
    }

    result
}

fn validate_zip_entry_name(raw_name: &str, enclosed: Option<PathBuf>) -> AppResult<PathBuf> {
    if enclosed.is_none() {
        return Err(DomainError::Validation(format!(
            "Caminho inseguro detectado no arquivo ZIP: '{raw_name}'."
        )));
    }
    validate_relative_path(raw_name)
}

fn is_forbidden_unix_type(mode: Option<u32>) -> bool {
    match mode {
        Some(m) => {
            let file_type = m & 0o170000;
            // 0 indica ausência de tipo explícito; permite apenas arquivo regular (0o100000) e diretório (0o040000).
            file_type != 0 && file_type != 0o100000 && file_type != 0o040000
        }
        None => false,
    }
}

struct ExtractionTracker {
    remove_root_if_empty: bool,
    root: PathBuf,
    created_files: Vec<PathBuf>,
    created_dirs: Vec<PathBuf>,
}

impl ExtractionTracker {
    fn new(remove_root_if_empty: bool, root: PathBuf) -> Self {
        Self {
            remove_root_if_empty,
            root,
            created_files: Vec::new(),
            created_dirs: Vec::new(),
        }
    }

    fn record_file(&mut self, path: PathBuf) {
        self.created_files.push(path);
    }

    fn ensure_dir(&mut self, dir: &Path) -> AppResult<()> {
        if dir.exists() {
            return Ok(());
        }
        let mut missing = Vec::new();
        let mut current = dir;
        while !current.exists() && current.starts_with(&self.root) {
            missing.push(current.to_path_buf());
            match current.parent() {
                Some(parent) => current = parent,
                None => break,
            }
        }
        fs::create_dir_all(dir)
            .map_err(|err| map_io_error("Falha ao criar subdiretório na extração", dir, err))?;
        for created in missing.into_iter().rev() {
            self.created_dirs.push(created);
        }
        Ok(())
    }

    fn cleanup(self) {
        for file in self.created_files.into_iter().rev() {
            let _ = fs::remove_file(file);
        }
        for dir in self.created_dirs.into_iter().rev() {
            let _ = fs::remove_dir(dir);
        }
        if self.remove_root_if_empty {
            let _ = fs::remove_dir(&self.root);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;
    use zip::write::SimpleFileOptions;
    use zip::{CompressionMethod, ZipWriter};

    fn create_test_zip(path: &Path, entries: &[(&str, &[u8], Option<u32>)]) {
        let file = File::create(path).unwrap();
        let mut writer = ZipWriter::new(file);
        for (name, data, mode) in entries {
            let mut opts =
                SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
            if let Some(m) = mode {
                opts = opts.unix_permissions(*m);
            }
            if name.ends_with('/') {
                writer.add_directory(*name, opts).unwrap();
            } else {
                writer.start_file(*name, opts).unwrap();
                writer.write_all(data).unwrap();
            }
        }
        writer.finish().unwrap();
    }

    #[test]
    fn valid_zip_inspect_and_extract_succeed() {
        let tmp = tempfile::tempdir().unwrap();
        let zip_path = tmp.path().join("saves.zip");
        let dest = tmp.path().join("out");

        create_test_zip(
            &zip_path,
            &[
                ("snes/", b"", None),
                ("snes/zelda.srm", b"zelda-save", Some(0o644)),
                ("gba/pokemon.sav", b"pokemon-save", Some(0o644)),
            ],
        );

        let entries = inspect_zip(&zip_path).unwrap();
        assert_eq!(entries.len(), 3);
        assert!(entries[0].is_dir);
        assert_eq!(entries[1].name, "snes/zelda.srm");
        assert_eq!(entries[1].size, 10);

        let count = extract_zip_safely(&zip_path, &dest).unwrap();
        assert_eq!(count, 2);
        assert_eq!(
            fs::read(dest.join("snes/zelda.srm")).unwrap(),
            b"zelda-save"
        );
        assert_eq!(
            fs::read(dest.join("gba/pokemon.sav")).unwrap(),
            b"pokemon-save"
        );
    }

    #[test]
    fn zip_slip_entry_is_rejected_and_cleans_partial_extraction() {
        let tmp = tempfile::tempdir().unwrap();
        let zip_path = tmp.path().join("evil.zip");
        let dest = tmp.path().join("sandbox");

        create_test_zip(
            &zip_path,
            &[
                ("good.sav", b"ok", None),
                ("../../evil.txt", b"pwned", None),
            ],
        );

        let err = inspect_zip(&zip_path).unwrap_err();
        assert_eq!(err.code(), ErrorCode::ValidationError);

        let err = extract_zip_safely(&zip_path, &dest).unwrap_err();
        assert_eq!(err.code(), ErrorCode::ValidationError);
        assert!(!dest.join("good.sav").exists());
        assert!(!tmp.path().join("evil.txt").exists());
    }

    #[test]
    fn symlink_entry_in_zip_is_rejected() {
        let tmp = tempfile::tempdir().unwrap();
        let zip_path = tmp.path().join("symlink.zip");
        let dest = tmp.path().join("out");

        let file = File::create(&zip_path).unwrap();
        let mut writer = ZipWriter::new(file);
        writer
            .add_symlink("escape", "/etc/passwd", SimpleFileOptions::default())
            .unwrap();
        writer.finish().unwrap();

        assert_eq!(
            inspect_zip(&zip_path).unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            extract_zip_safely(&zip_path, &dest).unwrap_err().code(),
            ErrorCode::ValidationError
        );
    }

    #[test]
    fn entry_count_and_uncompressed_size_caps_are_enforced() {
        let tmp = tempfile::tempdir().unwrap();
        let zip_path = tmp.path().join("capped.zip");
        let dest = tmp.path().join("out");

        create_test_zip(
            &zip_path,
            &[
                ("a.sav", b"1234567890", None),
                ("b.sav", b"1234567890", None),
                ("c.sav", b"1234567890", None),
            ],
        );

        assert_eq!(
            inspect_zip_with_limits(&zip_path, 2, 1024)
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            inspect_zip_with_limits(&zip_path, 10, 20)
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            extract_zip_with_limits(&zip_path, &dest, 10, 25, 25)
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );
        assert!(!dest.join("a.sav").exists());
        assert!(!dest.join("b.sav").exists());
    }
}
