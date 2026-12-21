use std::fs;
use std::path::{Component, Path, PathBuf};

use crate::domain::errors::{AppResult, DomainError};

use super::atomic::map_io_error;

const MAX_SLUG_LEN: usize = 64;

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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;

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
}
