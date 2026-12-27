use std::collections::BTreeSet;
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use tauri::{AppHandle, Emitter, Runtime};
use tokio_util::sync::CancellationToken;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    ExecutableCandidateDto, GameExtractArchiveInputDto, GameExtractArchiveResultDto,
    GameInstallerRunResultDto, GameRunInstallerInputDto, GameSourceInspectionDto,
    InstallProgressEventDto, LibraryStatus,
};
use crate::infrastructure::filesystem::path_safety::{
    ensure_within_root, slugify, validate_relative_path,
};
use crate::infrastructure::local::pc_agent::{find_host_binary, sanitize_child_env, sanitize_std_command};
use crate::infrastructure::local::prefix_runtimes::{
    ensure_vcredist_x64_installer_async, install_vcredist_with_proton, is_vcrun2022_installed,
};
use crate::infrastructure::local::prefixes::list_installed_proton_tools;
use crate::infrastructure::local::srm::{detect_steam_and_srm, steam_rungameid_64};
use crate::infrastructure::local::storage_libraries::disks::parse_proc_mounts;
use crate::infrastructure::local::storage_libraries::workflows::provision_isolated_prefix;
use crate::infrastructure::local::storage_libraries::{
    inspect_library_status, SUBDIR_PC_GAMES, SUBDIR_RECOMPS, SUBDIR_STAGING,
};
use crate::infrastructure::local::vdf::compute_steam_shortcut_app_id;

pub const INSTALL_PROGRESS_EVENT: &str = "memcard://install-progress";
const MAX_SCAN_DEPTH: usize = 4;

const AUX_EXE_PATTERNS: &[&str] = &[
    "crashreportclient",
    "unitycrashhandler",
    "unins",
    "uninstall",
    "vc_redist",
    "vcredist",
    "dxsetup",
    "dxwebsetup",
    "ue4prereq",
    "ue5prereq",
    "prereqsetup",
    "quicksfv",
    "dotnet",
    "redist",
    "helper",
    "updater",
    "cleanup",
    "easyanticheat",
    "battleye",
    "setup",
    "install",
];

fn normalize_text(raw: &str) -> String {
    raw.to_lowercase()
        .chars()
        .map(|c| if c.is_alphanumeric() { c } else { ' ' })
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

/// Remove extensões, tags de versão e colchetes para sugerir um nome limpo a partir do arquivo/pasta.
pub fn clean_game_name_from_filename(raw: &str) -> String {
    let mut name = raw.trim().to_string();
    for ext in [
        ".tar.gz", ".tar.xz", ".tar.zst", ".tar.bz2", ".tgz", ".tbz2", ".txz", ".zip", ".7z",
        ".rar", ".tar", ".exe", ".appimage", ".sh",
    ] {
        if name.to_lowercase().ends_with(ext) {
            let new_len = name.len() - ext.len();
            name.truncate(new_len);
            break;
        }
    }

    // Remove conteúdo entre colchetes [...] e parênteses de release comuns.
    let mut cleaned = String::with_capacity(name.len());
    let mut bracket_depth = 0usize;
    let mut paren_depth = 0usize;
    for ch in name.chars() {
        match ch {
            '[' => bracket_depth += 1,
            ']' => bracket_depth = bracket_depth.saturating_sub(1),
            '(' => paren_depth += 1,
            ')' => paren_depth = paren_depth.saturating_sub(1),
            _ if bracket_depth == 0 && paren_depth == 0 => {
                if ch == '.' || ch == '_' || ch == '-' {
                    cleaned.push(' ');
                } else {
                    cleaned.push(ch);
                }
            }
            _ => {}
        }
    }

    let mut tokens: Vec<&str> = Vec::new();
    for tok in cleaned.split_whitespace() {
        let low = tok.to_ascii_lowercase();
        let is_version = low.starts_with('v')
            && low[1..]
                .chars()
                .next()
                .map(|c| c.is_ascii_digit())
                .unwrap_or(false);
        if !tokens.is_empty() && is_version {
            // Everything after a `v1.0.2` marker is version/build metadata.
            break;
        }
        if matches!(
            low.as_str(),
            "setup" | "install" | "installer" | "portable" | "repack" | "gog" | "win64" | "x64"
                | "linux" | "x86"
        ) && !tokens.is_empty()
        {
            continue;
        }
        tokens.push(tok);
    }

    let out = tokens.join(" ").trim().to_string();
    if out.is_empty() {
        raw.trim().to_string()
    } else {
        out
    }
}

fn detect_archive_format(path: &Path) -> Option<String> {
    let lower = path.file_name()?.to_string_lossy().to_ascii_lowercase();
    if lower.ends_with(".tar.gz") || lower.ends_with(".tgz") {
        Some("tar.gz".to_string())
    } else if lower.ends_with(".tar.xz") || lower.ends_with(".txz") {
        Some("tar.xz".to_string())
    } else if lower.ends_with(".tar.zst") {
        Some("tar.zst".to_string())
    } else if lower.ends_with(".tar.bz2") || lower.ends_with(".tbz2") {
        Some("tar.bz2".to_string())
    } else if lower.ends_with(".tar") {
        Some("tar".to_string())
    } else if lower.ends_with(".zip") {
        Some("zip".to_string())
    } else if lower.ends_with(".7z") {
        Some("7z".to_string())
    } else if lower.ends_with(".rar") {
        Some("rar".to_string())
    } else {
        None
    }
}

fn is_extractor_available(format: &str) -> bool {
    match format {
        "zip" => true,
        "7z" => find_host_binary("7z").is_some() || find_host_binary("bsdtar").is_some(),
        "rar" => find_host_binary("7z").is_some() || find_host_binary("bsdtar").is_some(),
        "tar" | "tar.gz" | "tar.xz" | "tar.zst" | "tar.bz2" => {
            find_host_binary("tar").is_some() || find_host_binary("bsdtar").is_some()
        }
        _ => false,
    }
}

fn is_elf_binary(path: &Path) -> bool {
    let Ok(mut file) = File::open(path) else {
        return false;
    };
    let mut magic = [0u8; 4];
    file.read_exact(&mut magic).is_ok() && magic == *b"\x7fELF"
}

fn is_executable_unix(path: &Path) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::metadata(path)
            .map(|m| m.permissions().mode() & 0o111 != 0)
            .unwrap_or(false)
    }
    #[cfg(not(unix))]
    {
        false
    }
}

fn is_auxiliary_name(file_name: &str) -> bool {
    let stem = file_name.to_ascii_lowercase();
    AUX_EXE_PATTERNS.iter().any(|p| stem.contains(p))
}

fn score_executable(
    folder_name_norm: &str,
    rel_path: &Path,
    size_bytes: u64,
    kind: &str,
) -> i64 {
    let mut score = 10i64;
    let file_stem = rel_path
        .file_stem()
        .map(|s| normalize_text(&s.to_string_lossy()))
        .unwrap_or_default();
    let lower_name = rel_path
        .file_name()
        .map(|s| s.to_string_lossy().to_ascii_lowercase())
        .unwrap_or_default();

    if !folder_name_norm.is_empty() && !file_stem.is_empty() {
        if file_stem == folder_name_norm {
            score += 65;
        } else if file_stem.contains(folder_name_norm) || folder_name_norm.contains(&file_stem) {
            score += 42;
        } else {
            let f_words: Vec<&str> = folder_name_norm.split_whitespace().collect();
            let hits = f_words
                .iter()
                .filter(|w| file_stem.contains(**w) && w.len() >= 3)
                .count();
            score += (hits as i64) * 14;
        }
    }

    if lower_name.ends_with("-win64-shipping.exe") || lower_name.ends_with("win64-shipping.exe") {
        score += 35;
    }
    if lower_name.ends_with(".appimage") {
        score += 25;
    }
    if kind == "windows" {
        score += 5;
    }

    let depth = rel_path.components().count().saturating_sub(1);
    score += match depth {
        0 => 20,
        1 => 14,
        2 => 8,
        _ => 2,
    };

    // Tamanho em MB como desempate leve (evita launchers tiny de poucos KB)
    let mb = (size_bytes / (1024 * 1024)) as i64;
    score += mb.min(20);
    score
}

/// Varre uma pasta (até profundidade 4) e retorna candidatos ranqueados + contagem de auxiliares ignorados.
pub fn rank_game_executables(
    root: &Path,
    kind_hint: Option<&str>,
) -> (Vec<ExecutableCandidateDto>, usize, Vec<String>) {
    let mut candidates = Vec::new();
    let mut ignored_count = 0usize;
    let mut ignored_samples = Vec::new();
    if !root.is_dir() {
        return (candidates, ignored_count, ignored_samples);
    }

    let folder_name = root
        .file_name()
        .map(|n| clean_game_name_from_filename(&n.to_string_lossy()))
        .unwrap_or_default();
    let folder_norm = normalize_text(&folder_name);

    let mut stack = vec![(root.to_path_buf(), 0usize)];
    while let Some((dir, depth)) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            let Ok(meta) = fs::symlink_metadata(&path) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            let file_name = entry.file_name().to_string_lossy().into_owned();
            if meta.is_dir() {
                let low = file_name.to_ascii_lowercase();
                if matches!(
                    low.as_str(),
                    "_redist" | "_commonredist" | "redist" | "directx" | "windows" | "system32"
                        | "syswow64"
                ) {
                    continue;
                }
                if depth < MAX_SCAN_DEPTH {
                    stack.push((path, depth + 1));
                }
                continue;
            }
            if !meta.is_file() {
                continue;
            }
            let low = file_name.to_ascii_lowercase();
            let ext_kind = if low.ends_with(".exe") {
                Some("windows")
            } else if low.ends_with(".appimage") || low.ends_with(".sh") {
                Some("native_recomp")
            } else if !low.contains('.')
                && meta.len() >= 64 * 1024
                && is_executable_unix(&path)
                && is_elf_binary(&path)
            {
                Some("native_recomp")
            } else {
                None
            };
            let Some(kind) = ext_kind else {
                continue;
            };
            if is_auxiliary_name(&file_name) {
                ignored_count += 1;
                if ignored_samples.len() < 4 {
                    ignored_samples.push(file_name);
                }
                continue;
            }
            if let Some(hint) = kind_hint {
                if (hint == "windows" || hint == "native_recomp") && hint != kind {
                    // Keep as lower-priority candidate rather than dropping completely unless dir has matches.
                }
            }
            let rel = path
                .strip_prefix(root)
                .unwrap_or(&path)
                .to_path_buf();
            let mut score = score_executable(&folder_norm, &rel, meta.len(), kind);
            if let Some(hint) = kind_hint {
                if hint == kind {
                    score += 15;
                }
            }
            candidates.push(ExecutableCandidateDto {
                path: path.to_string_lossy().into_owned(),
                relative_path: rel.to_string_lossy().into_owned(),
                kind: kind.to_string(),
                score,
                size_bytes: meta.len(),
                is_recommended: false,
            });
        }
    }

    candidates.sort_by(|a, b| {
        b.score
            .cmp(&a.score)
            .then_with(|| b.size_bytes.cmp(&a.size_bytes))
            .then_with(|| a.relative_path.cmp(&b.relative_path))
    });
    if let Some(first) = candidates.first_mut() {
        first.is_recommended = true;
    }
    candidates.truncate(15);
    (candidates, ignored_count, ignored_samples)
}

fn quick_dir_size(path: &Path) -> u64 {
    if path.is_file() {
        return fs::metadata(path).map(|m| m.len()).unwrap_or(0);
    }
    let mut total = 0u64;
    let mut stack = vec![(path.to_path_buf(), 0usize)];
    while let Some((dir, depth)) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let p = entry.path();
            let Ok(meta) = fs::symlink_metadata(&p) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_file() {
                total = total.saturating_add(meta.len());
            } else if meta.is_dir() && depth < 3 {
                stack.push((p, depth + 1));
            }
        }
    }
    total
}

/// Inspeciona qualquer origem de jogo (pasta pronta, arquivo compactado, instalador .exe ou binário nativo).
pub fn inspect_game_source(raw_path: &str, kind_hint: Option<&str>) -> AppResult<GameSourceInspectionDto> {
    let trimmed = raw_path.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation("Informe um caminho válido.".into()));
    }
    let path = PathBuf::from(trimmed);
    if !path.exists() {
        return Err(DomainError::NotFound(format!(
            "Origem não encontrada: {}",
            path.display()
        )));
    }

    let raw_name = path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "Jogo".to_string());
    let suggested_name = clean_game_name_from_filename(&raw_name);
    let size_bytes = quick_dir_size(&path);

    if path.is_dir() {
        let (candidates, ignored_aux_count, ignored_aux_samples) =
            rank_game_executables(&path, kind_hint);
        let suggested_kind = kind_hint
            .filter(|h| *h == "windows" || *h == "native_recomp")
            .map(str::to_string)
            .or_else(|| candidates.first().map(|c| c.kind.clone()))
            .unwrap_or_else(|| "windows".to_string());
        let (computed_app_id, computed_launch_id) = candidates
            .first()
            .map(|c| {
                let id = compute_steam_shortcut_app_id(&c.path, &suggested_name);
                let lid = steam_rungameid_64(&id.to_string()).map(|n| n.to_string());
                (Some(id.to_string()), lid)
            })
            .unwrap_or((None, None));
        return Ok(GameSourceInspectionDto {
            source_type: "folder".to_string(),
            source_path: path.to_string_lossy().into_owned(),
            suggested_name,
            suggested_kind,
            size_bytes,
            archive_format: None,
            extractor_available: true,
            candidates,
            ignored_aux_count,
            ignored_aux_samples,
            computed_app_id,
            computed_launch_id,
        });
    }

    if let Some(fmt) = detect_archive_format(&path) {
        let extractor_available = is_extractor_available(&fmt);
        let suggested_kind = kind_hint
            .filter(|h| *h == "windows" || *h == "native_recomp")
            .unwrap_or("windows")
            .to_string();
        return Ok(GameSourceInspectionDto {
            source_type: "archive".to_string(),
            source_path: path.to_string_lossy().into_owned(),
            suggested_name,
            suggested_kind,
            size_bytes,
            archive_format: Some(fmt),
            extractor_available,
            candidates: vec![],
            ignored_aux_count: 0,
            ignored_aux_samples: vec![],
            computed_app_id: None,
            computed_launch_id: None,
        });
    }

    let lower = raw_name.to_ascii_lowercase();
    if lower.ends_with(".exe") {
        let is_installer = lower.contains("setup")
            || lower.contains("install")
            || lower.contains("repack")
            || kind_hint == Some("installer");
        let id = compute_steam_shortcut_app_id(&path.to_string_lossy(), &suggested_name);
        let lid = steam_rungameid_64(&id.to_string()).map(|n| n.to_string());
        return Ok(GameSourceInspectionDto {
            source_type: if is_installer { "installer" } else { "folder" }.to_string(),
            source_path: path.to_string_lossy().into_owned(),
            suggested_name,
            suggested_kind: "windows".to_string(),
            size_bytes,
            archive_format: None,
            extractor_available: true,
            candidates: vec![ExecutableCandidateDto {
                path: path.to_string_lossy().into_owned(),
                relative_path: raw_name,
                kind: "windows".to_string(),
                score: 100,
                size_bytes,
                is_recommended: true,
            }],
            ignored_aux_count: 0,
            ignored_aux_samples: vec![],
            computed_app_id: Some(id.to_string()),
            computed_launch_id: lid,
        });
    }

    let id = compute_steam_shortcut_app_id(&path.to_string_lossy(), &suggested_name);
    let lid = steam_rungameid_64(&id.to_string()).map(|n| n.to_string());
    Ok(GameSourceInspectionDto {
        source_type: "native_binary".to_string(),
        source_path: path.to_string_lossy().into_owned(),
        suggested_name,
        suggested_kind: "native_recomp".to_string(),
        size_bytes,
        archive_format: None,
        extractor_available: true,
        candidates: vec![ExecutableCandidateDto {
            path: path.to_string_lossy().into_owned(),
            relative_path: raw_name,
            kind: "native_recomp".to_string(),
            score: 100,
            size_bytes,
            is_recommended: true,
        }],
        ignored_aux_count: 0,
        ignored_aux_samples: vec![],
        computed_app_id: Some(id.to_string()),
        computed_launch_id: lid,
    })
}

/// Abre seletor nativo de arquivos (`archive` | `installer` | `executable` | `image`) via zenity/kdialog.
pub async fn pick_source_file(mode: &str, initial_dir: Option<&str>) -> AppResult<Option<String>> {
    let (title, zenity_filter, kdialog_filter) = match mode {
        "archive" => (
            "Selecionar arquivo compactado do jogo",
            "*.zip *.7z *.rar *.tar *.tar.gz *.tgz *.tar.xz *.txz *.tar.zst *.tar.bz2",
            "*.zip *.7z *.rar *.tar *.gz *.xz *.zst *.bz2|Arquivos compactados",
        ),
        "installer" => (
            "Selecionar instalador Windows (.exe)",
            "*.exe *.EXE",
            "*.exe|Instaladores Windows",
        ),
        "image" => (
            "Selecionar imagem (PNG, JPG, WebP ou ICO)",
            "*.png *.jpg *.jpeg *.webp *.ico",
            "*.png *.jpg *.jpeg *.webp *.ico|Imagens",
        ),
        _ => (
            "Selecionar executável do jogo",
            "*.exe *.AppImage *.appimage *.sh",
            "*|Todos os arquivos",
        ),
    };

    let start_dir = initial_dir
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(PathBuf::from)
        .filter(|p| p.is_dir())
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join("Downloads")))
        .filter(|p| p.is_dir())
        .or_else(|| std::env::var_os("HOME").map(PathBuf::from));

    let mut cmd = if let Some(zenity) = find_host_binary("zenity") {
        let mut c = Command::new(zenity);
        c.args(["--file-selection", &format!("--title={title}")]);
        c.arg(format!("--file-filter={zenity_filter}"));
        if let Some(dir) = &start_dir {
            let mut value = dir.to_string_lossy().into_owned();
            if !value.ends_with('/') {
                value.push('/');
            }
            c.arg(format!("--filename={value}"));
        }
        tokio::process::Command::from(c)
    } else if let Some(kdialog) = find_host_binary("kdialog") {
        let mut c = Command::new(kdialog);
        c.arg("--getopenfilename")
            .arg(start_dir.unwrap_or_else(|| PathBuf::from("/")))
            .arg(kdialog_filter)
            .args(["--title", title]);
        tokio::process::Command::from(c)
    } else {
        return Err(DomainError::NotFound(
            "Seletor gráfico de arquivos (zenity ou kdialog) não encontrado.".into(),
        ));
    };

    sanitize_child_env(&mut cmd);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let output = cmd
        .output()
        .await
        .map_err(|err| DomainError::Unexpected(format!("Falha ao abrir seletor: {err}")))?;
    match output.status.code() {
        Some(0) => {
            let sel = String::from_utf8_lossy(&output.stdout).trim().to_string();
            Ok((!sel.is_empty()).then_some(sel))
        }
        Some(1) => Ok(None),
        code => Err(DomainError::Unexpected(format!(
            "Seletor de arquivos retornou código {code:?}."
        ))),
    }
}

fn emit_progress<R: Runtime>(
    app: Option<&AppHandle<R>>,
    payload: InstallProgressEventDto,
) {
    if let Some(handle) = app {
        let _ = handle.emit(INSTALL_PROGRESS_EVENT, &payload);
    }
}

fn safe_folder_name(raw: &str) -> AppResult<String> {
    let cleaned = raw.trim().replace(['/', '\\'], " ").trim().to_string();
    if cleaned.is_empty() || cleaned == "." || cleaned == ".." || cleaned.contains('\0') {
        return Err(DomainError::Validation("Nome da pasta de destino inválido.".into()));
    }
    Ok(cleaned)
}

fn unwrap_single_root_dir(staging: &Path) -> PathBuf {
    let Ok(entries) = fs::read_dir(staging) else {
        return staging.to_path_buf();
    };
    let mut dirs = Vec::new();
    let mut files = Vec::new();
    for entry in entries.flatten() {
        let p = entry.path();
        if p.is_dir() {
            dirs.push(p);
        } else {
            files.push(p);
        }
    }
    if dirs.len() == 1 && files.is_empty() {
        dirs.remove(0)
    } else {
        staging.to_path_buf()
    }
}

fn move_dir_contents(src: &Path, dst: &Path) -> AppResult<()> {
    if dst.exists() {
        return Err(DomainError::Validation(format!(
            "Já existe uma pasta de destino em '{}'. Escolha outro nome.",
            dst.display()
        )));
    }
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao criar pasta pai {}: {err}", parent.display()))
        })?;
    }
    fs::rename(src, dst).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao mover conteúdo extraído para {}: {err}",
            dst.display()
        ))
    })?;
    Ok(())
}

fn extract_zip_safe<R: Runtime>(
    archive_path: &Path,
    staging_dir: &Path,
    operation_id: &str,
    cancel: &CancellationToken,
    app: Option<&AppHandle<R>>,
) -> AppResult<()> {
    let file = File::open(archive_path)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao abrir ZIP: {err}")))?;
    let mut archive = zip::ZipArchive::new(file)
        .map_err(|err| DomainError::Validation(format!("Arquivo ZIP inválido: {err}")))?;

    let mut total_uncompressed = 0u64;
    for i in 0..archive.len() {
        let entry = archive
            .by_index(i)
            .map_err(|err| DomainError::Validation(format!("Entrada ZIP inválida: {err}")))?;
        if let Some(name) = entry.enclosed_name() {
            let rel_str = name.to_string_lossy();
            if !rel_str.trim().is_empty() {
                validate_relative_path(&rel_str)?;
            }
        } else {
            return Err(DomainError::PermissionDenied(format!(
                "Entrada ZIP bloqueada por segurança (path traversal): {}",
                entry.name()
            )));
        }
        total_uncompressed = total_uncompressed.saturating_add(entry.size());
    }

    let started = Instant::now();
    let mut done_bytes = 0u64;
    let mut buf = vec![0u8; 64 * 1024];

    for i in 0..archive.len() {
        if cancel.is_cancelled() {
            return Err(DomainError::Cancelled("Extração cancelada pelo usuário.".into()));
        }
        let mut entry = archive
            .by_index(i)
            .map_err(|err| DomainError::Validation(format!("Falha ao ler entrada ZIP: {err}")))?;
        let Some(rel) = entry.enclosed_name().map(|p| p.to_path_buf()) else {
            return Err(DomainError::PermissionDenied(
                "Entrada ZIP bloqueada por path traversal.".into(),
            ));
        };
        let out_path = ensure_within_root(staging_dir, &staging_dir.join(&rel))?;
        if entry.is_dir() {
            fs::create_dir_all(&out_path).map_err(|err| {
                DomainError::Unexpected(format!("Falha ao criar pasta {}: {err}", out_path.display()))
            })?;
            continue;
        }
        // Reject symlinks in zip
        #[cfg(unix)]
        if let Some(mode) = entry.unix_mode() {
            if (mode & 0o170000) == 0o120000 {
                return Err(DomainError::PermissionDenied(
                    "Links simbólicos dentro do arquivo compactado não são permitidos.".into(),
                ));
            }
        }
        if let Some(parent) = out_path.parent() {
            fs::create_dir_all(parent).map_err(|err| {
                DomainError::Unexpected(format!("Falha ao criar pasta {}: {err}", parent.display()))
            })?;
        }
        let mut out_file = File::create(&out_path).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao criar arquivo {}: {err}", out_path.display()))
        })?;
        let mut last_emit = Instant::now();
        loop {
            if cancel.is_cancelled() {
                drop(out_file);
                return Err(DomainError::Cancelled("Extração cancelada pelo usuário.".into()));
            }
            let n = entry
                .read(&mut buf)
                .map_err(|err| DomainError::Unexpected(format!("Falha ao descompactar: {err}")))?;
            if n == 0 {
                break;
            }
            out_file
                .write_all(&buf[..n])
                .map_err(|err| DomainError::Unexpected(format!("Falha ao gravar: {err}")))?;
            done_bytes = done_bytes.saturating_add(n as u64);
            if last_emit.elapsed() >= Duration::from_millis(120) {
                let pct = if total_uncompressed > 0 {
                    ((done_bytes as f64 / total_uncompressed as f64) * 95.0).round() as u8
                } else {
                    0
                };
                let elapsed = started.elapsed().as_secs_f64();
                let eta = if done_bytes > 0 && elapsed > 0.3 && total_uncompressed > done_bytes {
                    let rate = done_bytes as f64 / elapsed;
                    Some(((total_uncompressed - done_bytes) as f64 / rate).ceil() as u64)
                } else {
                    None
                };
                emit_progress(
                    app,
                    InstallProgressEventDto {
                        operation_id: operation_id.to_string(),
                        stage: "Extraindo conteúdo".to_string(),
                        pct: pct.min(95),
                        bytes_done: done_bytes,
                        bytes_total: total_uncompressed,
                        eta_secs: eta,
                        message: format!("Extraindo {}", rel.display()),
                        done: false,
                        cancelled: false,
                        error: None,
                    },
                );
                last_emit = Instant::now();
            }
        }
        #[cfg(unix)]
        if let Some(mode) = entry.unix_mode() {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&out_path, fs::Permissions::from_mode(mode & 0o755));
        }
    }
    Ok(())
}

fn validate_external_archive_entries(archive_path: &Path, format: &str) -> AppResult<u64> {
    let mut total_size = 0u64;
    if format == "7z" || format == "rar" {
        if let Some(seven_z) = find_host_binary("7z") {
            let mut cmd = Command::new(seven_z);
            sanitize_std_command(&mut cmd);
            cmd.args(["l", "-slt", "--"]).arg(archive_path);
            let output = cmd.output().map_err(|err| {
                DomainError::Unexpected(format!("Falha ao listar entradas com 7z: {err}"))
            })?;
            if !output.status.success() {
                return Err(DomainError::Validation(
                    "Não foi possível validar o conteúdo do arquivo compactado.".into(),
                ));
            }
            let text = String::from_utf8_lossy(&output.stdout);
            for line in text.lines() {
                if let Some(p) = line.strip_prefix("Path = ") {
                    let trimmed = p.trim();
                    if !trimmed.is_empty() && trimmed != archive_path.to_string_lossy() {
                        validate_relative_path(trimmed)?;
                    }
                } else if let Some(s) = line.strip_prefix("Size = ") {
                    if let Ok(n) = s.trim().parse::<u64>() {
                        total_size = total_size.saturating_add(n);
                    }
                }
            }
            return Ok(total_size);
        }
    }

    let list_bin = find_host_binary("bsdtar")
        .or_else(|| (format.starts_with("tar")).then(|| find_host_binary("tar")).flatten())
        .ok_or_else(|| {
            DomainError::NotFound(format!(
                "Nenhum extrator disponível para .{format}. Instale 7z ou bsdtar."
            ))
        })?;
    let mut cmd = Command::new(list_bin);
    sanitize_std_command(&mut cmd);
    cmd.arg("-tf").arg(archive_path);
    let output = cmd.output().map_err(|err| {
        DomainError::Unexpected(format!("Falha ao listar arquivo compactado: {err}"))
    })?;
    if !output.status.success() {
        return Err(DomainError::Validation(
            "Arquivo compactado inválido ou corrompido.".into(),
        ));
    }
    for line in String::from_utf8_lossy(&output.stdout).lines() {
        let trimmed = line.trim();
        if !trimmed.is_empty() && trimmed != "." && trimmed != "./" {
            validate_relative_path(trimmed)?;
        }
    }
    Ok(0)
}

fn extract_external_archive<R: Runtime>(
    archive_path: &Path,
    staging_dir: &Path,
    format: &str,
    operation_id: &str,
    cancel: &CancellationToken,
    app: Option<&AppHandle<R>>,
) -> AppResult<()> {
    let total_est = validate_external_archive_entries(archive_path, format)?;
    let total_bytes = if total_est > 0 {
        total_est
    } else {
        fs::metadata(archive_path).map(|m| m.len()).unwrap_or(0)
    };

    let mut cmd = if (format == "7z" || format == "rar") && find_host_binary("7z").is_some() {
        let mut c = Command::new(find_host_binary("7z").unwrap());
        c.args(["x", "-y", &format!("-o{}", staging_dir.display()), "--"])
            .arg(archive_path);
        c
    } else if let Some(bsdtar) = find_host_binary("bsdtar") {
        let mut c = Command::new(bsdtar);
        c.arg("-xf")
            .arg(archive_path)
            .arg("-C")
            .arg(staging_dir);
        c
    } else if let Some(tar) = find_host_binary("tar") {
        let mut c = Command::new(tar);
        c.arg("-xf")
            .arg(archive_path)
            .arg("-C")
            .arg(staging_dir);
        c
    } else {
        return Err(DomainError::NotFound(format!(
            "Nenhum extrator disponível para .{format}. Instale 7z ou bsdtar."
        )));
    };
    sanitize_std_command(&mut cmd);
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());

    let mut child = cmd.spawn().map_err(|err| {
        DomainError::Unexpected(format!("Falha ao iniciar extração: {err}"))
    })?;
    let started = Instant::now();
    loop {
        if cancel.is_cancelled() {
            let _ = child.kill();
            let _ = child.wait();
            return Err(DomainError::Cancelled("Extração cancelada pelo usuário.".into()));
        }
        match child.try_wait() {
            Ok(Some(status)) => {
                if !status.success() {
                    return Err(DomainError::Unexpected(format!(
                        "Extrator encerrou com código {:?}.",
                        status.code()
                    )));
                }
                break;
            }
            Ok(None) => {
                let done_bytes = quick_dir_size(staging_dir);
                let pct = if total_bytes > 0 {
                    ((done_bytes as f64 / total_bytes as f64) * 95.0).round() as u8
                } else {
                    15
                };
                let elapsed = started.elapsed().as_secs_f64();
                let eta = if done_bytes > 0 && elapsed > 0.5 && total_bytes > done_bytes {
                    let rate = done_bytes as f64 / elapsed;
                    Some(((total_bytes - done_bytes) as f64 / rate).ceil() as u64)
                } else {
                    None
                };
                emit_progress(
                    app,
                    InstallProgressEventDto {
                        operation_id: operation_id.to_string(),
                        stage: "Extraindo conteúdo".to_string(),
                        pct: pct.min(95),
                        bytes_done: done_bytes,
                        bytes_total: total_bytes,
                        eta_secs: eta,
                        message: "Extraindo arquivos…".to_string(),
                        done: false,
                        cancelled: false,
                        error: None,
                    },
                );
                std::thread::sleep(Duration::from_millis(250));
            }
            Err(err) => {
                return Err(DomainError::Unexpected(format!("Falha ao aguardar extração: {err}")));
            }
        }
    }
    Ok(())
}

/// Extrai um arquivo compactado de jogo com segurança (staging + validação contra Zip Slip + progresso/cancelamento).
pub async fn extract_game_archive<R: Runtime>(
    state: &AppState,
    app: Option<AppHandle<R>>,
    input: GameExtractArchiveInputDto,
) -> AppResult<GameExtractArchiveResultDto> {
    let archive_path = PathBuf::from(input.archive_path.trim());
    if !archive_path.is_file() {
        return Err(DomainError::NotFound(format!(
            "Arquivo compactado não encontrado: {}",
            archive_path.display()
        )));
    }
    let format = detect_archive_format(&archive_path).ok_or_else(|| {
        DomainError::Validation("Formato de arquivo compactado não suportado.".into())
    })?;
    let lib = state
        .repo
        .get_storage_library(&input.library_id)?
        .ok_or_else(|| DomainError::NotFound("Biblioteca de destino não encontrada.".into()))?;
    let mounts = fs::read_to_string("/proc/mounts")
        .map(|s| parse_proc_mounts(&s))
        .unwrap_or_default();
    let lib_status = inspect_library_status(&lib, &mounts, Path::new("/sys/block"));
    if lib_status.status == LibraryStatus::Offline {
        return Err(DomainError::NotFound(format!(
            "Biblioteca '{}' está offline.",
            lib.label
        )));
    }

    let folder_name = safe_folder_name(&input.folder_name)?;
    let subdir = if input.game_kind == "native_recomp" {
        SUBDIR_RECOMPS
    } else {
        SUBDIR_PC_GAMES
    };
    let lib_root = PathBuf::from(&lib.root_path);
    let dest_dir = ensure_within_root(&lib_root, &lib_root.join(subdir).join(&folder_name))?;
    if dest_dir.exists() {
        return Err(DomainError::Validation(format!(
            "Já existe uma pasta em '{}'. Escolha outro nome de jogo.",
            dest_dir.display()
        )));
    }

    let guard = state.operations.begin(
        "game_extract_archive",
        Some("game-installer"),
        &format!("Extraindo {}", folder_name),
    )?;
    let op_id = guard.record.operation_id.clone();
    let cancel = guard.cancel.clone();
    let staging_parent = ensure_within_root(&lib_root, &lib_root.join(SUBDIR_STAGING))?;
    let staging_dir = staging_parent.join(format!("extract-{}", slugify(&folder_name)));
    let _ = fs::remove_dir_all(&staging_dir);
    fs::create_dir_all(&staging_dir).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao criar staging {}: {err}", staging_dir.display()))
    })?;

    emit_progress(
        app.as_ref(),
        InstallProgressEventDto {
            operation_id: op_id.clone(),
            stage: "Validando espaço e segurança".to_string(),
            pct: 5,
            bytes_done: 0,
            bytes_total: fs::metadata(&archive_path).map(|m| m.len()).unwrap_or(0),
            eta_secs: None,
            message: format!("Preparando extração para {}…", lib.label),
            done: false,
            cancelled: false,
            error: None,
        },
    );

    let archive_clone = archive_path.clone();
    let staging_clone = staging_dir.clone();
    let fmt_clone = format.clone();
    let op_id_clone = op_id.clone();
    let cancel_clone = cancel.clone();
    let app_clone = app.clone();
    let extract_res = tokio::task::spawn_blocking(move || {
        if fmt_clone == "zip" {
            extract_zip_safe(
                &archive_clone,
                &staging_clone,
                &op_id_clone,
                &cancel_clone,
                app_clone.as_ref(),
            )
        } else {
            extract_external_archive(
                &archive_clone,
                &staging_clone,
                &fmt_clone,
                &op_id_clone,
                &cancel_clone,
                app_clone.as_ref(),
            )
        }
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna na extração: {e}")))?;

    if let Err(err) = extract_res {
        let _ = fs::remove_dir_all(&staging_dir);
        let is_cancelled = matches!(err, DomainError::Cancelled(_));
        emit_progress(
            app.as_ref(),
            InstallProgressEventDto {
                operation_id: op_id.clone(),
                stage: if is_cancelled { "Cancelado" } else { "Falha" }.to_string(),
                pct: 0,
                bytes_done: 0,
                bytes_total: 0,
                eta_secs: None,
                message: err.to_string(),
                done: true,
                cancelled: is_cancelled,
                error: Some(err.to_string()),
            },
        );
        guard.fail(&err);
        return Err(err);
    }

    let source_root = unwrap_single_root_dir(&staging_dir);
    move_dir_contents(&source_root, &dest_dir)?;
    let _ = fs::remove_dir_all(&staging_dir);

    let mut deleted_archive = false;
    if input.delete_archive_after {
        if fs::remove_file(&archive_path).is_ok() {
            deleted_archive = true;
        }
    }

    let inspection = inspect_game_source(
        &dest_dir.to_string_lossy(),
        Some(&input.game_kind),
    )?;
    emit_progress(
        app.as_ref(),
        InstallProgressEventDto {
            operation_id: op_id.clone(),
            stage: "Concluído".to_string(),
            pct: 100,
            bytes_done: inspection.size_bytes,
            bytes_total: inspection.size_bytes,
            eta_secs: Some(0),
            message: format!("Extraído em {}", dest_dir.display()),
            done: true,
            cancelled: false,
            error: None,
        },
    );
    let _ = guard.complete("Concluído", Some(format!("Extraído em {}", dest_dir.display())));
    Ok(GameExtractArchiveResultDto {
        operation_id: op_id,
        destination_dir: dest_dir.to_string_lossy().into_owned(),
        deleted_archive,
        inspection,
    })
}

fn snapshot_exe_files(root: &Path) -> BTreeSet<PathBuf> {
    let mut out = BTreeSet::new();
    if !root.is_dir() {
        return out;
    }
    let mut stack = vec![(root.to_path_buf(), 0usize)];
    while let Some((dir, depth)) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let p = entry.path();
            let Ok(meta) = fs::symlink_metadata(&p) else {
                continue;
            };
            if meta.file_type().is_symlink() {
                continue;
            }
            if meta.is_dir() {
                let low = entry.file_name().to_string_lossy().to_ascii_lowercase();
                if low == "windows" || low == "temp" || low == "users" {
                    continue;
                }
                if depth < 5 {
                    stack.push((p, depth + 1));
                }
                continue;
            }
            if meta.is_file()
                && p.extension()
                    .and_then(|s| s.to_str())
                    .map(|e| e.eq_ignore_ascii_case("exe"))
                    .unwrap_or(false)
            {
                out.insert(p);
            }
        }
    }
    out
}

/// Executa um instalador Windows (`setup.exe`) via Proton em prefixo isolado com snapshot antes/depois de `.exe`.
pub async fn run_windows_installer_via_proton<R: Runtime>(
    state: &AppState,
    app: Option<AppHandle<R>>,
    input: GameRunInstallerInputDto,
) -> AppResult<GameInstallerRunResultDto> {
    let installer_path = PathBuf::from(input.installer_path.trim());
    if !installer_path.is_file() {
        return Err(DomainError::NotFound(format!(
            "Instalador não encontrado: {}",
            installer_path.display()
        )));
    }
    let game_name = input.game_name.trim();
    if game_name.is_empty() {
        return Err(DomainError::Validation("Informe o nome do jogo.".into()));
    }
    let lib = state
        .repo
        .get_storage_library(&input.library_id)?
        .ok_or_else(|| DomainError::NotFound("Biblioteca de destino não encontrada.".into()))?;
    let mounts = fs::read_to_string("/proc/mounts")
        .map(|s| parse_proc_mounts(&s))
        .unwrap_or_default();
    let (_slug, prefix_path, _pfx_path, _created) =
        provision_isolated_prefix(&lib, game_name, &mounts, Path::new("/sys/block"))?;

    let det = detect_steam_and_srm(&[], None);
    let steam_roots: Vec<PathBuf> = det.steam_roots.into_iter().map(PathBuf::from).collect();
    let steam_client_root = steam_roots.first().cloned().ok_or_else(|| {
        DomainError::NotFound("Nenhuma instalação da Steam encontrada para executar o Proton.".into())
    })?;
    let tools = list_installed_proton_tools(&steam_roots);
    let chosen_tool = if let Some(ref want) = input.proton_tool_id {
        tools
            .iter()
            .find(|t| t.id == *want && t.healthy)
            .or_else(|| tools.iter().find(|t| t.id == *want))
    } else {
        tools
            .iter()
            .find(|t| t.is_default_recommended)
            .or_else(|| tools.iter().find(|t| t.healthy))
    }
    .ok_or_else(|| {
        DomainError::NotFound("Nenhuma versão do Proton encontrada neste PC.".into())
    })?
    .clone();

    let guard = state.operations.begin(
        "game_run_installer",
        Some("game-installer"),
        &format!("Executando instalador de {game_name}"),
    )?;
    let op_id = guard.record.operation_id.clone();
    let cancel = guard.cancel.clone();
    let mut warnings = Vec::new();
    let mut vcredist_installed = is_vcrun2022_installed(&prefix_path);

    if input.ensure_vcredist && !vcredist_installed {
        emit_progress(
            app.as_ref(),
            InstallProgressEventDto {
                operation_id: op_id.clone(),
                stage: "Preparando runtime Visual C++".to_string(),
                pct: 15,
                bytes_done: 0,
                bytes_total: 0,
                eta_secs: None,
                message: "Verificando Visual C++ 2015-2022 no prefixo isolado…".to_string(),
                done: false,
                cancelled: false,
                error: None,
            },
        );
        match ensure_vcredist_x64_installer_async(
            &state.data_dir,
            &steam_roots,
            installer_path.parent(),
        )
        .await
        {
            Ok(vc_path) => {
                let pfx_c = prefix_path.clone();
                let proton_c = PathBuf::from(&chosen_tool.path);
                let steam_c = steam_client_root.clone();
                match tokio::task::spawn_blocking(move || {
                    install_vcredist_with_proton(&pfx_c, &proton_c, &steam_c, Some("0"), &vc_path)
                })
                .await
                {
                    Ok(Ok(ok)) => vcredist_installed = ok,
                    Ok(Err(e)) => warnings.push(format!("Visual C++ não instalado: {e}")),
                    Err(e) => warnings.push(format!("Falha interna ao instalar Visual C++: {e}")),
                }
            }
            Err(e) => warnings.push(format!("Visual C++ indisponível offline: {e}")),
        }
    }

    let drive_c = prefix_path.join("pfx/drive_c");
    let before = snapshot_exe_files(&drive_c);

    emit_progress(
        app.as_ref(),
        InstallProgressEventDto {
            operation_id: op_id.clone(),
            stage: "Executando instalador via Proton".to_string(),
            pct: 40,
            bytes_done: 0,
            bytes_total: 0,
            eta_secs: None,
            message: format!(
                "Conclua a instalação na janela do Proton ({})…",
                chosen_tool.display_name
            ),
            done: false,
            cancelled: false,
            error: None,
        },
    );

    let proton_script = PathBuf::from(&chosen_tool.path).join("proton");
    let pfx_run = prefix_path.clone();
    let steam_run = steam_client_root.clone();
    let inst_run = installer_path.clone();
    let cancel_run = cancel.clone();
    let run_res = tokio::task::spawn_blocking(move || -> AppResult<()> {
        let mut cmd = Command::new("python3");
        sanitize_std_command(&mut cmd);
        cmd.arg(&proton_script)
            .arg("waitforexitandrun")
            .arg(&inst_run)
            .env("STEAM_COMPAT_DATA_PATH", &pfx_run)
            .env("STEAM_COMPAT_CLIENT_INSTALL_PATH", &steam_run)
            .env("STEAM_COMPAT_APP_ID", "0")
            .env("WINEDEBUG", "-all")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        let mut child = cmd.spawn().map_err(|err| {
            DomainError::Unexpected(format!("Falha ao iniciar instalador via Proton: {err}"))
        })?;
        loop {
            if cancel_run.is_cancelled() {
                let _ = child.kill();
                let _ = child.wait();
                return Err(DomainError::Cancelled(
                    "Instalador cancelado pelo usuário.".into(),
                ));
            }
            match child.try_wait() {
                Ok(Some(_)) => break,
                Ok(None) => std::thread::sleep(Duration::from_millis(350)),
                Err(err) => {
                    return Err(DomainError::Unexpected(format!(
                        "Falha ao aguardar instalador Proton: {err}"
                    )));
                }
            }
        }
        let wineserver = proton_script
            .parent()
            .map(|d| d.join("files/bin/wineserver"));
        if let Some(ws) = wineserver.filter(|p| p.is_file()) {
            let mut wcmd = Command::new(ws);
            sanitize_std_command(&mut wcmd);
            wcmd.arg("-w")
                .env("WINEPREFIX", pfx_run.join("pfx"))
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            let _ = wcmd.status();
        }
        Ok(())
    })
    .await
    .map_err(|e| DomainError::Unexpected(format!("Falha interna ao executar instalador: {e}")))?;

    if let Err(err) = run_res {
        let is_cancelled = matches!(err, DomainError::Cancelled(_));
        emit_progress(
            app.as_ref(),
            InstallProgressEventDto {
                operation_id: op_id.clone(),
                stage: if is_cancelled { "Cancelado" } else { "Falha" }.to_string(),
                pct: 0,
                bytes_done: 0,
                bytes_total: 0,
                eta_secs: None,
                message: err.to_string(),
                done: true,
                cancelled: is_cancelled,
                error: Some(err.to_string()),
            },
        );
        guard.fail(&err);
        return Err(err);
    }

    let after = snapshot_exe_files(&drive_c);
    let diff_exes: Vec<PathBuf> = after.difference(&before).cloned().collect();
    let folder_norm = normalize_text(game_name);
    let mut new_candidates: Vec<ExecutableCandidateDto> = diff_exes
        .into_iter()
        .filter(|p| {
            p.file_name()
                .map(|n| !is_auxiliary_name(&n.to_string_lossy()))
                .unwrap_or(false)
        })
        .map(|p| {
            let rel = p.strip_prefix(&drive_c).unwrap_or(&p).to_path_buf();
            let size = fs::metadata(&p).map(|m| m.len()).unwrap_or(0);
            let score = score_executable(&folder_norm, &rel, size, "windows");
            ExecutableCandidateDto {
                path: p.to_string_lossy().into_owned(),
                relative_path: rel.to_string_lossy().into_owned(),
                kind: "windows".to_string(),
                score,
                size_bytes: size,
                is_recommended: false,
            }
        })
        .collect();
    new_candidates.sort_by(|a, b| b.score.cmp(&a.score).then_with(|| b.size_bytes.cmp(&a.size_bytes)));
    if let Some(first) = new_candidates.first_mut() {
        first.is_recommended = true;
    }

    let target_dir = new_candidates
        .first()
        .and_then(|c| Path::new(&c.path).parent().map(Path::to_path_buf))
        .unwrap_or_else(|| drive_c.clone());

    let mut inspection = inspect_game_source(&target_dir.to_string_lossy(), Some("windows"))?;
    if !new_candidates.is_empty() {
        inspection.candidates = new_candidates.clone();
    }
    inspection.suggested_name = game_name.to_string();
    if let Some(first) = inspection.candidates.first() {
        let app_id = compute_steam_shortcut_app_id(&first.path, game_name);
        inspection.computed_app_id = Some(app_id.to_string());
        inspection.computed_launch_id = steam_rungameid_64(&app_id.to_string()).map(|n| n.to_string());
    }

    emit_progress(
        app.as_ref(),
        InstallProgressEventDto {
            operation_id: op_id.clone(),
            stage: "Instalação concluída".to_string(),
            pct: 100,
            bytes_done: 0,
            bytes_total: 0,
            eta_secs: Some(0),
            message: format!("{} executável(is) detectado(s).", inspection.candidates.len()),
            done: true,
            cancelled: false,
            error: None,
        },
    );
    let _ = guard.complete("Concluído", Some("Instalador finalizado.".into()));

    Ok(GameInstallerRunResultDto {
        operation_id: op_id,
        prefix_path: prefix_path.to_string_lossy().into_owned(),
        target_dir: target_dir.to_string_lossy().into_owned(),
        vcredist_installed,
        warnings,
        new_candidates,
        inspection,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clean_game_name_strips_version_and_brackets() {
        assert_eq!(
            clean_game_name_from_filename("Sample.Quest.v1.0.2.[GOG].7z"),
            "Sample Quest"
        );
        assert_eq!(
            clean_game_name_from_filename("Another_Game_2_Portable.zip"),
            "Another Game 2"
        );
    }

    #[test]
    fn rank_game_executables_filters_auxiliaries_and_picks_best() {
        let tmp = tempfile::tempdir().unwrap();
        let game_dir = tmp.path().join("Alpha Quest");
        fs::create_dir_all(game_dir.join("Bin")).unwrap();
        fs::write(game_dir.join("UnityCrashHandler64.exe"), vec![0u8; 4096]).unwrap();
        fs::write(game_dir.join("unins000.exe"), vec![0u8; 4096]).unwrap();
        fs::write(game_dir.join("AlphaQuest.exe"), vec![0u8; 2 * 1024 * 1024]).unwrap();
        fs::write(game_dir.join("Bin/Launcher.exe"), vec![0u8; 512 * 1024]).unwrap();

        let (cands, ignored, samples) = rank_game_executables(&game_dir, Some("windows"));
        assert_eq!(ignored, 2);
        assert!(!samples.is_empty());
        assert_eq!(cands[0].relative_path, "AlphaQuest.exe");
        assert!(cands[0].is_recommended);
    }

    #[test]
    fn extract_zip_safe_blocks_zip_slip_and_extracts_valid_archive() {
        let tmp = tempfile::tempdir().unwrap();
        let staging = tmp.path().join("staging");
        fs::create_dir_all(&staging).unwrap();

        // Malicious zip slip archive
        let bad_zip = tmp.path().join("bad.zip");
        {
            let f = File::create(&bad_zip).unwrap();
            let mut z = zip::ZipWriter::new(f);
            let opts = zip::write::SimpleFileOptions::default();
            z.start_file("../escape.txt", opts).unwrap();
            z.write_all(b"boom").unwrap();
            z.finish().unwrap();
        }
        let cancel = CancellationToken::new();
        let err = extract_zip_safe::<tauri::Wry>(&bad_zip, &staging, "op-bad", &cancel, None)
            .unwrap_err();
        assert!(matches!(err, DomainError::PermissionDenied(_) | DomainError::Validation(_)));

        // Valid archive
        let good_zip = tmp.path().join("good.zip");
        {
            let f = File::create(&good_zip).unwrap();
            let mut z = zip::ZipWriter::new(f);
            let opts = zip::write::SimpleFileOptions::default();
            z.start_file("MyGame/MyGame.exe", opts).unwrap();
            z.write_all(b"MZfake").unwrap();
            z.finish().unwrap();
        }
        extract_zip_safe::<tauri::Wry>(&good_zip, &staging, "op-ok", &cancel, None).unwrap();
        let unwrapped = unwrap_single_root_dir(&staging);
        assert!(unwrapped.join("MyGame.exe").is_file());
    }
}
