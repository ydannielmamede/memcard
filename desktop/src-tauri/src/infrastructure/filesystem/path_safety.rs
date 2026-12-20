use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};

use sha2::{Digest, Sha256};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::DownloadCopyResultDto;

use super::atomic::{map_io_error, unique_temp_path, TempFileGuard};

const MAX_SLUG_LEN: usize = 64;
const MAX_UNIQUE_FILENAME_ATTEMPTS: usize = 10_000;
const COPY_BUFFER_BYTES: usize = 64 * 1024;

/// Converte um nome arbitrário em slug ASCII kebab-case seguro (fallback: `"game"`).
pub fn slugify(name: &str) -> String {
    let mut slug = String::with_capacity(name.len().min(MAX_SLUG_LEN));
    let mut last_was_dash = true;

    for ch in name.chars().flat_map(|c| c.to_lowercase()) {
        let mapped = fold_latin_char(ch);
        if mapped.is_ascii_alphanumeric() {
            if slug.len() >= MAX_SLUG_LEN {
                break;
            }
            slug.push(mapped);
            last_was_dash = false;
        } else if !last_was_dash {
            if slug.len() >= MAX_SLUG_LEN {
                break;
            }
            slug.push('-');
            last_was_dash = true;
        }
    }

    while slug.ends_with('-') {
        slug.pop();
    }

    if slug.is_empty() {
        "game".to_string()
    } else {
        slug
    }
}

fn fold_latin_char(ch: char) -> char {
    match ch {
        'à' | 'á' | 'â' | 'ã' | 'ä' | 'å' => 'a',
        'è' | 'é' | 'ê' | 'ë' => 'e',
        'ì' | 'í' | 'î' | 'ï' => 'i',
        'ò' | 'ó' | 'ô' | 'õ' | 'ö' => 'o',
        'ù' | 'ú' | 'û' | 'ü' => 'u',
        'ç' => 'c',
        'ñ' => 'n',
        other => other,
    }
}

/// Valida um caminho relativo contra path traversal, bytes nulos e caminhos absolutos.
pub fn validate_relative_path(raw: &str) -> AppResult<PathBuf> {
    if raw.is_empty() || raw.trim().is_empty() {
        return Err(DomainError::Validation(
            "Caminho relativo não pode ser vazio.".to_string(),
        ));
    }
    if raw.contains('\0') {
        return Err(DomainError::Validation(
            "Caminho relativo contém byte nulo não permitido.".to_string(),
        ));
    }
    if raw.starts_with('/') || raw.starts_with('\\') {
        return Err(DomainError::Validation(
            "Caminho absoluto não é permitido.".to_string(),
        ));
    }
    if raw.split(['/', '\\']).any(|segment| segment == "..") {
        return Err(DomainError::Validation(
            "Caminho relativo contém '..' (travessia de diretório não permitida).".to_string(),
        ));
    }

    let bytes = raw.as_bytes();
    if bytes.len() >= 2 && bytes[0].is_ascii_alphabetic() && bytes[1] == b':' {
        return Err(DomainError::Validation(
            "Prefixo de unidade absoluta não é permitido.".to_string(),
        ));
    }

    let mut clean = PathBuf::new();
    for component in Path::new(raw).components() {
        match component {
            Component::Normal(seg) => {
                if seg.is_empty() {
                    continue;
                }
                clean.push(seg);
            }
            Component::CurDir => continue,
            Component::ParentDir => {
                return Err(DomainError::Validation(
                    "Caminho relativo contém '..' (travessia de diretório não permitida)."
                        .to_string(),
                ));
            }
            Component::RootDir | Component::Prefix(_) => {
                return Err(DomainError::Validation(
                    "Caminho absoluto não é permitido.".to_string(),
                ));
            }
        }
    }

    if clean.as_os_str().is_empty() {
        return Err(DomainError::Validation(
            "Caminho relativo não contém nenhum segmento válido.".to_string(),
        ));
    }

    Ok(clean)
}

/// Garante que `candidate` permanece estritamente dentro de `root` após canonicalização.
///
/// Rejeita escapes por symlink e suporta folhas ainda inexistentes canonicalizando o
/// ancestral existente mais próximo e validando cada componente pendente.
pub fn ensure_within_root(root: &Path, candidate: &Path) -> AppResult<PathBuf> {
    let canon_root = fs::canonicalize(root)
        .map_err(|err| map_io_error("Falha ao resolver diretório raiz", root, err))?;

    let full_candidate = if candidate.is_absolute() {
        candidate.to_path_buf()
    } else {
        canon_root.join(candidate)
    };

    if let Ok(canon_candidate) = fs::canonicalize(&full_candidate) {
        if !canon_candidate.starts_with(&canon_root) {
            return Err(DomainError::PermissionDenied(format!(
                "Caminho '{}' escapa do diretório permitido.",
                candidate.display()
            )));
        }
        return Ok(canon_candidate);
    }

    // Rejeita symlinks quebrados explicitamente para impedir contorno via destino futuro.
    if let Ok(meta) = fs::symlink_metadata(&full_candidate) {
        if meta.file_type().is_symlink() {
            return Err(DomainError::PermissionDenied(format!(
                "Link simbólico inválido ou fora do diretório permitido: '{}'.",
                candidate.display()
            )));
        }
    }

    let mut current = full_candidate.as_path();
    let mut tail: Vec<std::ffi::OsString> = Vec::new();

    while !current.exists() {
        if let Ok(meta) = fs::symlink_metadata(current) {
            if meta.file_type().is_symlink() {
                return Err(DomainError::PermissionDenied(format!(
                    "Link simbólico intermediário inválido ou fora do diretório permitido: '{}'.",
                    candidate.display()
                )));
            }
        }

        let name = current.file_name().ok_or_else(|| {
            DomainError::Validation(format!(
                "Não foi possível validar o caminho '{}'.",
                candidate.display()
            ))
        })?;

        let name_str = name.to_string_lossy();
        if name_str == ".." || name_str.contains('\0') {
            return Err(DomainError::PermissionDenied(format!(
                "Segmento inválido no caminho '{}'.",
                candidate.display()
            )));
        }

        tail.push(name.to_os_string());
        current = current.parent().ok_or_else(|| {
            DomainError::PermissionDenied(format!(
                "Caminho '{}' escapa do diretório permitido.",
                candidate.display()
            ))
        })?;
    }

    let mut resolved = fs::canonicalize(current)
        .map_err(|err| map_io_error("Falha ao resolver diretório ancestral", current, err))?;

    if !resolved.starts_with(&canon_root) {
        return Err(DomainError::PermissionDenied(format!(
            "Caminho '{}' escapa do diretório permitido.",
            candidate.display()
        )));
    }

    for part in tail.into_iter().rev() {
        let mut components = Path::new(&part).components();
        match (components.next(), components.next()) {
            (Some(Component::Normal(seg)), None) => resolved.push(seg),
            _ => {
                return Err(DomainError::Validation(format!(
                    "Nome de arquivo inválido no caminho '{}'.",
                    candidate.display()
                )));
            }
        }
    }

    if !resolved.starts_with(&canon_root) {
        return Err(DomainError::PermissionDenied(format!(
            "Caminho '{}' escapa do diretório permitido.",
            candidate.display()
        )));
    }

    Ok(resolved)
}

const MAX_COPY_BYTES: u64 = 256 * 1024 * 1024; // 256 MiB

/// Copia um save para `<target_root>/<slug>/` com nome único (sem sobrescrever),
/// escrita atômica e verificação opcional de SHA-256.
pub fn copy_isolated_for_testing(
    source: &Path,
    target_root: &Path,
    game_name: &str,
    expected_sha256: Option<&str>,
) -> AppResult<DownloadCopyResultDto> {
    if let Some(expected) = expected_sha256 {
        let trimmed = expected.trim();
        if trimmed.len() != 64 || !trimmed.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(DomainError::Validation(
                "SHA-256 esperado inválido: informe exatamente 64 caracteres hexadecimais."
                    .to_string(),
            ));
        }
    }

    let source_meta = fs::symlink_metadata(source)
        .map_err(|err| map_io_error("Arquivo de origem não encontrado", source, err))?;
    if source_meta.file_type().is_symlink() {
        return Err(DomainError::Validation(
            "Links simbólicos não são permitidos como origem da cópia.".to_string(),
        ));
    }
    if !source_meta.is_file() {
        return Err(DomainError::Validation(
            "A origem da cópia precisa ser um arquivo regular.".to_string(),
        ));
    }
    if source_meta.len() > MAX_COPY_BYTES {
        return Err(DomainError::Validation(format!(
            "Arquivo de origem excede o limite de cópia ({MAX_COPY_BYTES} bytes)."
        )));
    }

    fs::create_dir_all(target_root)
        .map_err(|err| map_io_error("Falha ao criar diretório de destino", target_root, err))?;

    let slug = slugify(game_name);
    let game_dir = ensure_within_root(target_root, &target_root.join(&slug))?;
    fs::create_dir_all(&game_dir)
        .map_err(|err| map_io_error("Falha ao criar subdiretório do jogo", &game_dir, err))?;
    let safe_game_dir = ensure_within_root(target_root, &game_dir)?;

    let (stem, ext) = split_safe_filename(source);
    let mut dest_path = pick_unique_dest(&safe_game_dir, &stem, ext.as_deref())?;
    dest_path = ensure_within_root(target_root, &dest_path)?;

    let base_name = dest_path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "save.bin".to_string());
    let tmp_path = unique_temp_path(&safe_game_dir, &base_name);

    let mut reader = File::open(source)
        .map_err(|err| map_io_error("Falha ao abrir arquivo de origem", source, err))?;
    let mut writer = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&tmp_path)
        .map_err(|err| map_io_error("Falha ao criar cópia temporária", &tmp_path, err))?;
    let mut guard = TempFileGuard::new(tmp_path.clone());

    let mut hasher = Sha256::new();
    let mut buf = [0u8; COPY_BUFFER_BYTES];
    let mut total_bytes: u64 = 0;

    loop {
        let read = reader
            .read(&mut buf)
            .map_err(|err| map_io_error("Falha ao ler arquivo de origem", source, err))?;
        if read == 0 {
            break;
        }
        writer
            .write_all(&buf[..read])
            .map_err(|err| map_io_error("Falha ao gravar cópia temporária", &tmp_path, err))?;
        hasher.update(&buf[..read]);
        total_bytes = total_bytes.saturating_add(read as u64);
        if total_bytes > MAX_COPY_BYTES {
            return Err(DomainError::Validation(format!(
                "Arquivo de origem excede o limite de cópia ({MAX_COPY_BYTES} bytes)."
            )));
        }
    }

    writer
        .sync_all()
        .map_err(|err| map_io_error("Falha ao sincronizar cópia temporária", &tmp_path, err))?;
    drop(writer);

    let actual_sha256 = hex::encode(hasher.finalize());
    let verified = match expected_sha256 {
        Some(expected) => {
            let expected_norm = expected.trim().to_ascii_lowercase();
            if actual_sha256 != expected_norm {
                // TempFileGuard remove o arquivo parcial automaticamente no retorno.
                return Err(DomainError::IntegrityMismatch(
                    "O checksum SHA-256 da cópia não corresponde ao valor esperado.".to_string(),
                ));
            }
            true
        }
        None => false,
    };

    // Revalida ausência de colisão imediatamente antes do rename para nunca sobrescrever.
    if fs::symlink_metadata(&dest_path).is_ok() {
        dest_path = pick_unique_dest(&safe_game_dir, &stem, ext.as_deref())?;
        dest_path = ensure_within_root(target_root, &dest_path)?;
    }

    fs::rename(&tmp_path, &dest_path)
        .map_err(|err| map_io_error("Falha ao finalizar cópia atômica", &dest_path, err))?;
    guard.disarm();

    if let Ok(dir) = File::open(&safe_game_dir) {
        let _ = dir.sync_all();
    }

    Ok(DownloadCopyResultDto {
        destination_path: dest_path.to_string_lossy().into_owned(),
        bytes: total_bytes,
        sha256: actual_sha256,
        verified,
    })
}

fn split_safe_filename(source: &Path) -> (String, Option<String>) {
    let raw_stem = source
        .file_stem()
        .map(|s| s.to_string_lossy().into_owned())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "save".to_string());
    let raw_ext = source
        .extension()
        .map(|e| e.to_string_lossy().into_owned())
        .filter(|e| !e.is_empty());

    let clean_stem = sanitize_component(&raw_stem, "save");
    let clean_ext = raw_ext.and_then(|ext| {
        let cleaned = sanitize_component(&ext, "");
        if cleaned.is_empty() {
            None
        } else {
            Some(cleaned)
        }
    });
    (clean_stem, clean_ext)
}

fn sanitize_component(raw: &str, fallback: &str) -> String {
    let cleaned: String = raw
        .chars()
        .filter(|c| !matches!(c, '/' | '\\' | '\0'))
        .collect();
    let trimmed = cleaned.trim().trim_matches('.');
    if trimmed.is_empty() {
        fallback.to_string()
    } else {
        trimmed.to_string()
    }
}

fn pick_unique_dest(dir: &Path, stem: &str, ext: Option<&str>) -> AppResult<PathBuf> {
    for attempt in 0..=MAX_UNIQUE_FILENAME_ATTEMPTS {
        let file_name = match (attempt, ext) {
            (0, Some(e)) => format!("{stem}.{e}"),
            (0, None) => stem.to_string(),
            (n, Some(e)) => format!("{stem}-{n}.{e}"),
            (n, None) => format!("{stem}-{n}"),
        };
        let candidate = dir.join(file_name);
        match fs::symlink_metadata(&candidate) {
            Err(err) if err.kind() == io::ErrorKind::NotFound => return Ok(candidate),
            Ok(_) => continue,
            Err(err) => {
                return Err(map_io_error(
                    "Falha ao verificar destino da cópia",
                    &candidate,
                    err,
                ));
            }
        }
    }

    Err(DomainError::Conflict(
        "Não foi possível encontrar um nome de arquivo único para a cópia.".to_string(),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;
    use crate::infrastructure::filesystem::atomic::sha256_bytes;

    #[test]
    fn slugify_produces_safe_ascii_kebab_case_with_fallback() {
        assert_eq!(
            slugify("Pokémon Esmeralda (PT-BR)"),
            "pokemon-esmeralda-pt-br"
        );
        assert_eq!(slugify("  Super Mario World!!  "), "super-mario-world");
        assert_eq!(slugify("///..."), "game");
        assert_eq!(slugify(""), "game");
    }

    #[test]
    fn validate_relative_path_rejects_unsafe_inputs() {
        assert_eq!(
            validate_relative_path("../secret.sav").unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("a/b/../../c").unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("a\\..\\b").unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("save\0.sav").unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("/etc/passwd").unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("\\windows\\system32")
                .unwrap_err()
                .code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("").unwrap_err().code(),
            ErrorCode::ValidationError
        );
        assert_eq!(
            validate_relative_path("saves/snes/zelda.srm").unwrap(),
            PathBuf::from("saves/snes/zelda.srm")
        );
    }

    #[cfg(unix)]
    #[test]
    fn ensure_within_root_rejects_symlink_escape() {
        use std::os::unix::fs::symlink;

        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("sandbox");
        let outside = tmp.path().join("outside");
        fs::create_dir_all(&root).unwrap();
        fs::create_dir_all(&outside).unwrap();
        let outside_file = outside.join("secret.txt");
        fs::write(&outside_file, "segredo").unwrap();

        let escape_link = root.join("link");
        symlink(&outside, &escape_link).unwrap();

        let err = ensure_within_root(&root, &escape_link.join("secret.txt")).unwrap_err();
        assert_eq!(err.code(), ErrorCode::PermissionDenied);

        let err_new = ensure_within_root(&root, &escape_link.join("future.txt")).unwrap_err();
        assert_eq!(err_new.code(), ErrorCode::PermissionDenied);

        // Folha inexistente legítima dentro da raiz deve ser aceita.
        let safe = ensure_within_root(&root, &root.join("sub/novo.sav")).unwrap();
        assert!(safe.starts_with(fs::canonicalize(&root).unwrap()));
    }

    #[test]
    fn copy_isolated_never_overwrites_and_verifies_sha256() {
        let tmp = tempfile::tempdir().unwrap();
        let source = tmp.path().join("zelda.srm");
        let target_root = tmp.path().join("downloads");
        let data = b"save-data-zelda-v1";
        fs::write(&source, data).unwrap();
        let expected = sha256_bytes(data);

        let first = copy_isolated_for_testing(
            &source,
            &target_root,
            "The Legend of Zelda",
            Some(&expected),
        )
        .unwrap();
        assert!(first.verified);
        assert_eq!(first.bytes, data.len() as u64);
        assert_eq!(first.sha256, expected);
        assert!(first.destination_path.contains("the-legend-of-zelda"));
        assert!(first.destination_path.ends_with("zelda.srm"));

        let second =
            copy_isolated_for_testing(&source, &target_root, "The Legend of Zelda", None).unwrap();
        assert!(!second.verified);
        assert_ne!(first.destination_path, second.destination_path);
        assert!(second.destination_path.ends_with("zelda-1.srm"));
        assert_eq!(fs::read(&first.destination_path).unwrap(), data);
        assert_eq!(fs::read(&second.destination_path).unwrap(), data);
    }

    #[test]
    fn copy_isolated_rejects_hash_mismatch_and_cleans_partial() {
        let tmp = tempfile::tempdir().unwrap();
        let source = tmp.path().join("mario.srm");
        let target_root = tmp.path().join("downloads");
        fs::write(&source, b"conteudo-real").unwrap();

        let err = copy_isolated_for_testing(
            &source,
            &target_root,
            "Super Mario",
            Some("0000000000000000000000000000000000000000000000000000000000000000"),
        )
        .unwrap_err();
        assert_eq!(err.code(), ErrorCode::IntegrityMismatch);

        let game_dir = target_root.join("super-mario");
        let leftover: Vec<_> = fs::read_dir(&game_dir).unwrap().collect();
        assert!(
            leftover.is_empty(),
            "não deve restar arquivo parcial após falha de hash"
        );
    }
}
