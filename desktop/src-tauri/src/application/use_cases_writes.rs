use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};

use std::time::Duration;

use base64::Engine as _;
use sha2::{Digest, Sha256};
use tokio_util::sync::CancellationToken;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    AuditEventDto, ConflictDetailDto, ConflictResolveResultDto, DeleteSaveResultDto,
    FavoriteResultDto, GameMediaFetchResultDto, PinUpdateResultDto, RetentionUpdateResultDto,
    SaveUploadResultDto, ServerDeviceDto, ServerTokenDto, ServerWhoAmIDto, SharedServerSettingsDto,
    StoragePruneResultDto, VersionDownloadResultDto, VersionRestoreResultDto,
};
use crate::infrastructure::local::pc_agent::{
    clear_pc_sync_state_fallback, default_pc_agent_binary_path, default_pc_agent_state_dir,
    run_pc_agent_resolved,
};
use crate::infrastructure::local::retroarch::{
    delete_retroarch_local_saves, detect_retroarch_saves_dir,
};
use crate::infrastructure::local::switch_agent::{
    clear_switch_sync_state_fallback, default_switch_agent_binary_path,
    default_switch_agent_state_dir, run_switch_agent_resolved,
};
use crate::ports::server::{
    ConflictResolveOptions, ServerDeleteSaveResponse, SharedSettingsUpdate,
};

use super::state::AppState;
use super::use_cases::{blocking, ensure_allowed_path, load_active_server};

const MAX_UPLOAD_BYTES: u64 = 64 * 1024 * 1024;

fn slugify(raw: &str) -> String {
    let mut out = String::new();
    let mut prev_dash = false;
    for ch in raw.chars() {
        if ch.is_ascii_alphanumeric() {
            out.push(ch.to_ascii_lowercase());
            prev_dash = false;
        } else if !prev_dash && !out.is_empty() {
            out.push('-');
            prev_dash = true;
        }
    }
    let trimmed = out.trim_matches('-').to_string();
    if trimmed.is_empty() {
        "game".to_string()
    } else {
        trimmed
    }
}

async fn invalidate_cache(state: &AppState) -> AppResult<()> {
    let repo = state.repo.clone();
    blocking(move || repo.clear_cache()).await
}

fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    hex::encode(hasher.finalize())
}

fn write_isolated_download(
    downloads_dir: &Path,
    game_name: &str,
    filename: &str,
    bytes: &[u8],
) -> AppResult<PathBuf> {
    let safe_name = Path::new(filename)
        .file_name()
        .and_then(|n| n.to_str())
        .filter(|s| !s.is_empty() && *s != "." && *s != "..")
        .ok_or_else(|| DomainError::Validation("Nome de arquivo de download inválido.".into()))?;
    let target_dir = downloads_dir.join(slugify(game_name));
    fs::create_dir_all(&target_dir).map_err(|err| {
        DomainError::PermissionDenied(format!("Falha ao criar pasta de downloads: {err}"))
    })?;

    let mut candidate = target_dir.join(safe_name);
    if candidate.exists() {
        let stem = Path::new(safe_name)
            .file_stem()
            .and_then(|s| s.to_str())
            .unwrap_or("save");
        let ext = Path::new(safe_name)
            .extension()
            .and_then(|s| s.to_str())
            .map(|e| format!(".{e}"))
            .unwrap_or_default();
        let mut idx = 1u32;
        while candidate.exists() && idx < 1000 {
            candidate = target_dir.join(format!("{stem}-{idx}{ext}"));
            idx += 1;
        }
    }

    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&candidate)
        .map_err(|err| {
            DomainError::PermissionDenied(format!("Falha ao gravar arquivo isolado: {err}"))
        })?;
    file.write_all(bytes)
        .map_err(|err| DomainError::Unexpected(format!("Falha ao escrever download: {err}")))?;
    file.sync_all().ok();
    Ok(candidate)
}

pub async fn server_fetch_me(state: &AppState) -> AppResult<ServerWhoAmIDto> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .fetch_me(&profile.base_url, &token, profile.allow_insecure_local_http)
        .await
}

pub async fn server_get_conflict_detail(
    state: &AppState,
    conflict_id: i64,
) -> AppResult<ConflictDetailDto> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .fetch_conflict_detail(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            conflict_id,
        )
        .await
}

pub async fn server_download_version(
    state: &AppState,
    version_id: i64,
    game_name: &str,
    expected_sha256: Option<&str>,
) -> AppResult<VersionDownloadResultDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "version_download",
            Some(&format!("download-{version_id}")),
            "Baixando versão do servidor",
        )
    })
    .await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let downloaded = state
            .server
            .download_version(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                version_id,
            )
            .await?;

        let actual_sha = sha256_hex(&downloaded.bytes);
        if let Some(expected) = expected_sha256
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .or(downloaded.sha256_header.as_deref())
        {
            if !actual_sha.eq_ignore_ascii_case(expected) {
                return Err(DomainError::IntegrityMismatch(
                    "Checksum SHA-256 da versão baixada não confere com o servidor.".into(),
                ));
            }
        }

        let downloads_dir = state.downloads_dir.clone();
        let game = game_name.to_string();
        let filename = downloaded.filename.clone();
        let bytes = downloaded.bytes;
        let byte_len = bytes.len() as u64;
        let dest =
            blocking(move || write_isolated_download(&downloads_dir, &game, &filename, &bytes))
                .await?;

        Ok(VersionDownloadResultDto {
            version_id,
            destination_path: dest.to_string_lossy().into_owned(),
            bytes: byte_len,
            sha256: actual_sha,
            verified: expected_sha256.is_some() || downloaded.sha256_header.is_some(),
        })
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                "Concluído",
                Some(format!("Salvo em {}", dto.destination_path)),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn server_toggle_game_favorite(
    state: &AppState,
    game_id: i64,
    is_favorite: Option<bool>,
) -> AppResult<FavoriteResultDto> {
    let (profile, token) = load_active_server(state).await?;
    let res = state
        .server
        .toggle_game_favorite(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            game_id,
            is_favorite,
        )
        .await?;
    invalidate_cache(state).await?;
    Ok(res)
}

pub async fn server_set_game_retention(
    state: &AppState,
    game_id: i64,
    retention_keep_override: Option<i64>,
) -> AppResult<RetentionUpdateResultDto> {
    let (profile, token) = load_active_server(state).await?;
    let res = state
        .server
        .set_game_retention(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            game_id,
            retention_keep_override,
        )
        .await?;
    invalidate_cache(state).await?;
    Ok(res)
}

pub async fn server_upload_game_save(
    state: &AppState,
    game_id: i64,
    target_path: &str,
    local_file_path: &str,
    force_corrupt: bool,
    base_sha256: Option<&str>,
) -> AppResult<SaveUploadResultDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "save_upload",
            Some(&format!("game-{game_id}")),
            "Enviando save para o servidor",
        )
    })
    .await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let local_trimmed = local_file_path.trim().to_string();
        if local_trimmed.is_empty() {
            return Err(DomainError::Validation(
                "Informe o caminho local do arquivo de save.".into(),
            ));
        }

        let mut discovered = vec![state.downloads_dir.clone()];
        if let Some(ra_dir) = detect_retroarch_saves_dir(None) {
            discovered.push(ra_dir);
        }
        let safe_path = ensure_allowed_path(state, Path::new(&local_trimmed), &discovered)?;
        let (filename, bytes) = blocking(move || {
            let meta = fs::symlink_metadata(&safe_path).map_err(|err| {
                DomainError::NotFound(format!("Arquivo local não encontrado: {err}"))
            })?;
            if meta.file_type().is_symlink() || !meta.is_file() {
                return Err(DomainError::PermissionDenied(
                    "Upload de links simbólicos ou diretórios não é permitido.".into(),
                ));
            }
            if meta.len() > MAX_UPLOAD_BYTES {
                return Err(DomainError::Validation(
                    "Arquivo local excede o limite de 64 MiB.".into(),
                ));
            }
            let fh = fs::File::open(&safe_path).map_err(|err| {
                DomainError::PermissionDenied(format!("Falha ao abrir arquivo local: {err}"))
            })?;
            let mut buf = Vec::new();
            fh.take(MAX_UPLOAD_BYTES + 1)
                .read_to_end(&mut buf)
                .map_err(|err| {
                    DomainError::Unexpected(format!("Falha ao ler arquivo local: {err}"))
                })?;
            if buf.len() as u64 > MAX_UPLOAD_BYTES {
                return Err(DomainError::Validation(
                    "Arquivo local excede o limite de 64 MiB.".into(),
                ));
            }
            let name = safe_path
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("save.bin")
                .to_string();
            Ok((name, buf))
        })
        .await?;

        let res = state
            .server
            .upload_game_save(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                game_id,
                target_path,
                &filename,
                bytes,
                force_corrupt,
                base_sha256,
            )
            .await?;
        invalidate_cache(state).await?;
        Ok(res)
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                "Enviado",
                Some(format!("Save enviado para {}", dto.target_path)),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn server_update_version_pin(
    state: &AppState,
    version_id: i64,
    pinned: Option<bool>,
    note: Option<&str>,
) -> AppResult<PinUpdateResultDto> {
    let (profile, token) = load_active_server(state).await?;
    let res = state
        .server
        .update_version_pin(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            version_id,
            pinned,
            note,
        )
        .await?;
    invalidate_cache(state).await?;
    Ok(res)
}

pub async fn server_restore_version(
    state: &AppState,
    version_id: i64,
    confirm_text: &str,
) -> AppResult<VersionRestoreResultDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "version_restore",
            Some(&format!("version-{version_id}")),
            "Restaurando versão no servidor",
        )
    })
    .await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let res = state
            .server
            .restore_version(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                version_id,
                confirm_text,
            )
            .await?;
        invalidate_cache(state).await?;
        Ok(res)
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                "Restaurado",
                Some(format!(
                    "Versão {} restaurada em {}",
                    dto.short_hash, dto.restored_path
                )),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn server_resolve_conflict(
    state: &AppState,
    conflict_id: i64,
    options: ConflictResolveOptions,
) -> AppResult<ConflictResolveResultDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "conflict_resolve",
            Some(&format!("conflict-{conflict_id}")),
            "Resolvendo conflito no servidor",
        )
    })
    .await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let res = state
            .server
            .resolve_conflict(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                conflict_id,
                &options,
            )
            .await?;
        invalidate_cache(state).await?;
        Ok(res)
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                "Resolvido",
                Some(format!(
                    "Conflito #{} resolvido ({}).",
                    dto.conflict_id, dto.action
                )),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn server_prune_storage(
    state: &AppState,
    dry_run: bool,
    confirm_text: Option<&str>,
) -> AppResult<StoragePruneResultDto> {
    let ops = state.operations.clone();
    let stage = if dry_run {
        "Simulando política de retenção"
    } else {
        "Aplicando política de retenção"
    };
    let guard = blocking(move || ops.begin("storage_prune", Some("server-storage"), stage)).await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let res = state
            .server
            .prune_storage(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                dry_run,
                confirm_text,
            )
            .await?;
        if !dry_run {
            invalidate_cache(state).await?;
        }
        Ok(res)
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                if dto.dry_run {
                    "Simulação concluída"
                } else {
                    "Retenção aplicada"
                },
                Some(format!(
                    "{} versão(ões), {} snapshot(s), {} bytes.",
                    dto.versions_pruned, dto.snapshots_removed, dto.bytes_reclaimed
                )),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn server_list_devices(state: &AppState) -> AppResult<Vec<ServerDeviceDto>> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .fetch_devices(&profile.base_url, &token, profile.allow_insecure_local_http)
        .await
}

pub async fn server_create_device(
    state: &AppState,
    name: &str,
    notes: &str,
) -> AppResult<ServerDeviceDto> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .create_device(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            name,
            notes,
        )
        .await
}

pub async fn server_list_tokens(state: &AppState) -> AppResult<Vec<ServerTokenDto>> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .fetch_tokens(&profile.base_url, &token, profile.allow_insecure_local_http)
        .await
}

pub async fn server_revoke_token(state: &AppState, token_id: i64) -> AppResult<()> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .revoke_token(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            token_id,
        )
        .await
}

pub async fn server_get_shared_settings(state: &AppState) -> AppResult<SharedServerSettingsDto> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .fetch_shared_settings(&profile.base_url, &token, profile.allow_insecure_local_http)
        .await
}

pub async fn server_update_shared_settings(
    state: &AppState,
    update: SharedSettingsUpdate,
) -> AppResult<SharedServerSettingsDto> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .update_shared_settings(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            &update,
        )
        .await
}

pub async fn server_list_audit_events(state: &AppState) -> AppResult<Vec<AuditEventDto>> {
    let (profile, token) = load_active_server(state).await?;
    state
        .server
        .fetch_audit_events(&profile.base_url, &token, profile.allow_insecure_local_http)
        .await
}

fn media_cache_ext(mime: &str) -> &'static str {
    match mime {
        "image/png" => "png",
        "image/jpeg" => "jpg",
        "image/webp" => "webp",
        "image/gif" => "gif",
        _ => "bin",
    }
}

fn media_mime_from_ext(ext: &str) -> Option<&'static str> {
    match ext {
        "png" => Some("image/png"),
        "jpg" | "jpeg" => Some("image/jpeg"),
        "webp" => Some("image/webp"),
        "gif" => Some("image/gif"),
        _ => None,
    }
}

fn encode_data_url(mime: &str, bytes: &[u8]) -> String {
    let b64 = base64::engine::general_purpose::STANDARD.encode(bytes);
    format!("data:{mime};base64,{b64}")
}

fn read_cached_media(cache_dir: &Path, game_id: i64, kind: &str) -> Option<String> {
    for ext in ["png", "jpg", "webp", "gif"] {
        let candidate = cache_dir.join(format!("{kind}-{game_id}.{ext}"));
        let Ok(meta) = fs::symlink_metadata(&candidate) else {
            continue;
        };
        if meta.file_type().is_symlink() || !meta.is_file() || meta.len() > 8 * 1024 * 1024 {
            continue;
        }
        if let (Ok(bytes), Some(mime)) = (fs::read(&candidate), media_mime_from_ext(ext)) {
            if !bytes.is_empty() {
                return Some(encode_data_url(mime, &bytes));
            }
        }
    }
    None
}

fn write_cached_media(cache_dir: &Path, game_id: i64, kind: &str, mime: &str, bytes: &[u8]) {
    if fs::create_dir_all(cache_dir).is_err() {
        return;
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(cache_dir, fs::Permissions::from_mode(0o700));
    }
    let ext = media_cache_ext(mime);
    let path = cache_dir.join(format!("{kind}-{game_id}.{ext}"));
    let mut opts = OpenOptions::new();
    opts.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    if let Ok(mut fh) = opts.open(&path) {
        let _ = fh.write_all(bytes);
    }
}

pub async fn server_get_game_media(
    state: &AppState,
    game_id: i64,
    kind: &str,
) -> AppResult<Option<String>> {
    if game_id <= 0 {
        return Err(DomainError::Validation("ID de jogo inválido.".into()));
    }
    let media_kind = match kind.trim().to_ascii_lowercase().as_str() {
        "cover" => "cover",
        "banner" => "banner",
        other => {
            return Err(DomainError::Validation(format!(
                "Tipo de mídia inválido: '{other}'. Use 'cover' ou 'banner'."
            )));
        }
    };

    let cache_dir = state.data_dir.join("media-cache");
    let cache_dir_read = cache_dir.clone();
    let kind_owned = media_kind.to_string();
    if let Some(hit) =
        blocking(move || Ok(read_cached_media(&cache_dir_read, game_id, &kind_owned))).await?
    {
        return Ok(Some(hit));
    }

    let (profile, token) = load_active_server(state).await?;
    let Some((mime, bytes)) = state
        .server
        .fetch_game_media(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            game_id,
            media_kind,
        )
        .await?
    else {
        return Ok(None);
    };

    let data_url = encode_data_url(&mime, &bytes);
    let kind_save = media_kind.to_string();
    let _ = blocking(move || {
        write_cached_media(&cache_dir, game_id, &kind_save, &mime, &bytes);
        Ok(())
    })
    .await;

    Ok(Some(data_url))
}

fn clear_cached_media(cache_dir: &Path, game_id: i64, kind: &str) {
    for ext in ["png", "jpg", "webp", "gif"] {
        let candidate = cache_dir.join(format!("{kind}-{game_id}.{ext}"));
        let Ok(meta) = fs::symlink_metadata(&candidate) else {
            continue;
        };
        if !meta.file_type().is_symlink() && meta.is_file() {
            let _ = fs::remove_file(&candidate);
        }
    }
}

pub async fn server_fetch_game_media_sgdb(
    state: &AppState,
    game_id: i64,
    kind: &str,
    force: bool,
) -> AppResult<GameMediaFetchResultDto> {
    if game_id <= 0 {
        return Err(DomainError::Validation("ID de jogo inválido.".into()));
    }
    let media_kind = match kind.trim().to_ascii_lowercase().as_str() {
        "cover" => "cover",
        "banner" => "banner",
        other => {
            return Err(DomainError::Validation(format!(
                "Tipo de mídia inválido: '{other}'. Use 'cover' ou 'banner'."
            )));
        }
    };
    let (profile, token) = load_active_server(state).await?;
    let res = state
        .server
        .fetch_game_media_from_sgdb(
            &profile.base_url,
            &token,
            profile.allow_insecure_local_http,
            game_id,
            media_kind,
            force,
        )
        .await?;
    let cache_dir = state.data_dir.join("media-cache");
    let kind_owned = media_kind.to_string();
    let _ = blocking(move || {
        clear_cached_media(&cache_dir, game_id, &kind_owned);
        Ok(())
    })
    .await;
    invalidate_cache(state).await?;
    Ok(res)
}

fn extract_area_folder_from_paths(paths: &[String], area_prefix: &str) -> Option<String> {
    let prefix = format!("{area_prefix}/");
    for raw in paths {
        let norm = raw.replace('\\', "/");
        let trimmed = norm.trim_start_matches('/');
        if trimmed.len() > prefix.len() && trimmed[..prefix.len()].eq_ignore_ascii_case(&prefix) {
            let rest = &trimmed[prefix.len()..];
            if let Some((folder, _tail)) = rest.split_once('/') {
                let clean = folder.trim();
                if !clean.is_empty() && !clean.starts_with('.') {
                    return Some(clean.to_string());
                }
            }
        }
    }
    None
}

fn cleanup_downloads_after_delete(
    downloads_dir: &Path,
    game_name: &str,
    game_deleted: bool,
    deleted_sha256s: &[String],
) -> usize {
    let game_dir = downloads_dir.join(slugify(game_name));
    let Ok(meta) = fs::symlink_metadata(&game_dir) else {
        return 0;
    };
    if meta.file_type().is_symlink() || !meta.is_dir() {
        return 0;
    }
    if game_deleted {
        if fs::remove_dir_all(&game_dir).is_ok() {
            return 1;
        }
        return 0;
    }
    let short_hashes: Vec<String> = deleted_sha256s
        .iter()
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| s.len() >= 12)
        .map(|s| s[..12].to_string())
        .collect();
    if short_hashes.is_empty() {
        return 0;
    }
    let mut removed = 0usize;
    if let Ok(entries) = fs::read_dir(&game_dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            let Ok(emeta) = fs::symlink_metadata(&path) else {
                continue;
            };
            if emeta.file_type().is_symlink() || !emeta.is_file() {
                continue;
            }
            let low = entry.file_name().to_string_lossy().to_ascii_lowercase();
            if short_hashes.iter().any(|h| low.contains(h)) && fs::remove_file(&path).is_ok() {
                removed += 1;
            }
        }
    }
    removed
}

async fn cleanup_local_after_server_delete(
    state: &AppState,
    res: &ServerDeleteSaveResponse,
    is_whole_game_or_last: bool,
) -> (bool, Vec<String>, Vec<String>) {
    let mut local_details = Vec::new();
    let mut warnings = Vec::new();
    let mut local_cleaned = false;

    // 1. Cache SQLite + media-cache
    let _ = invalidate_cache(state).await;
    if res.game_deleted {
        let cache_dir = state.data_dir.join("media-cache");
        let gid = res.game_id;
        let _ = blocking(move || {
            clear_cached_media(&cache_dir, gid, "cover");
            clear_cached_media(&cache_dir, gid, "banner");
            Ok(())
        })
        .await;
        local_cleaned = true;
    }

    // 2. Downloads isolados em ~/Downloads/MemCard/<slug>
    let downloads_dir = state.downloads_dir.clone();
    let gname_dl = res.game_name.clone();
    let game_deleted = res.game_deleted;
    let hashes_dl = res.deleted_sha256s.clone();
    let dl_removed = blocking(move || {
        Ok(cleanup_downloads_after_delete(
            &downloads_dir,
            &gname_dl,
            game_deleted,
            &hashes_dl,
        ))
    })
    .await
    .unwrap_or(0);
    if dl_removed > 0 {
        local_cleaned = true;
        local_details.push(format!("{dl_removed} cópia(s) isolada(s) em Downloads removida(s)."));
    }

    let resource_dir = state.resource_dir();
    let is_pc = res.platform.eq_ignore_ascii_case("pc")
        || res
            .deleted_relative_paths
            .iter()
            .any(|p| p.replace('\\', "/").trim_start_matches('/').to_ascii_lowercase().starts_with("pc/"));
    let is_switch = res.platform.to_ascii_lowercase().contains("switch")
        || res
            .deleted_relative_paths
            .iter()
            .any(|p| p.replace('\\', "/").trim_start_matches('/').to_ascii_lowercase().starts_with("jksv/"));
    let is_retroarch = res.deleted_active_files.iter().any(|p| {
        let low = p.replace('\\', "/").trim_start_matches('/').to_ascii_lowercase();
        low.starts_with("retroarch/")
            || low.starts_with("file/")
            || low.starts_with("saves/")
            || low.starts_with("state/")
            || low.starts_with("states/")
    });

    // 3. Limpeza local PC Sync (Ludusavi + state.json + safety backups)
    if is_pc {
        let target_name = extract_area_folder_from_paths(&res.deleted_relative_paths, "pc")
            .unwrap_or_else(|| res.game_name.clone());
        let flag = if is_whole_game_or_last {
            "--purge-local"
        } else {
            "--clear-sync-state"
        };
        let bin = default_pc_agent_binary_path();
        let state_dir = default_pc_agent_state_dir();
        let agent_res = run_pc_agent_resolved(
            &bin,
            resource_dir.as_deref(),
            &["--game", &target_name, flag],
            Duration::from_secs(45),
            CancellationToken::new(),
        )
        .await;
        match agent_res {
            Ok(out) => {
                local_cleaned = true;
                let summary = out.trim();
                local_details.push(if summary.is_empty() {
                    format!("Estado local do PC Sync limpo para '{target_name}'.")
                } else {
                    summary.to_string()
                });
            }
            Err(err) => {
                let fb_name = target_name.clone();
                let fb_dir = state_dir.clone();
                let fb_ok = blocking(move || {
                    Ok(clear_pc_sync_state_fallback(
                        &fb_dir,
                        &fb_name,
                        is_whole_game_or_last,
                    ))
                })
                .await
                .unwrap_or(false);
                if fb_ok {
                    local_cleaned = true;
                    local_details.push(format!(
                        "Estado de sync do PC limpo localmente (fallback) para '{target_name}'."
                    ));
                }
                warnings.push(format!(
                    "PC Sync não concluiu limpeza automática de '{target_name}': {err}"
                ));
            }
        }
    }

    // 4. Limpeza local Switch/JKSV Sync (recomps + state.json + backups/meta)
    if is_switch {
        let target_name = extract_area_folder_from_paths(&res.deleted_relative_paths, "jksv")
            .unwrap_or_else(|| res.game_name.clone());
        let flag = if is_whole_game_or_last {
            "--purge-local"
        } else {
            "--clear-sync-state"
        };
        let bin = default_switch_agent_binary_path();
        let state_dir = default_switch_agent_state_dir();
        let agent_res = run_switch_agent_resolved(
            &bin,
            resource_dir.as_deref(),
            &["--game", &target_name, flag, "--no-auto-update"],
            Duration::from_secs(45),
            CancellationToken::new(),
        )
        .await;
        match agent_res {
            Ok(out) => {
                local_cleaned = true;
                let summary = out.trim();
                local_details.push(if summary.is_empty() {
                    format!("Estado local do Switch Sync limpo para '{target_name}'.")
                } else {
                    summary.to_string()
                });
            }
            Err(err) => {
                let fb_name = target_name.clone();
                let fb_dir = state_dir.clone();
                let fb_ok = blocking(move || {
                    Ok(clear_switch_sync_state_fallback(
                        &fb_dir,
                        &fb_name,
                        is_whole_game_or_last,
                    ))
                })
                .await
                .unwrap_or(false);
                if fb_ok {
                    local_cleaned = true;
                    local_details.push(format!(
                        "Estado de sync do Switch limpo localmente (fallback) para '{target_name}'."
                    ));
                }
                warnings.push(format!(
                    "Switch Sync não concluiu limpeza automática de '{target_name}': {err}"
                ));
            }
        }
    }

    // 5. Limpeza local RetroArch (saves/states + sidecar .png + manifest.local)
    if is_retroarch {
        let active_paths = res.deleted_active_files.clone();
        let shas = res.deleted_sha256s.clone();
        let match_sha = !is_whole_game_or_last;
        let (ra_removed, ra_details) = blocking(move || {
            Ok(delete_retroarch_local_saves(None, &active_paths, &shas, match_sha))
        })
        .await
        .unwrap_or_default();
        if ra_removed > 0 || !ra_details.is_empty() {
            local_cleaned = true;
            local_details.extend(ra_details);
        }
    }

    (local_cleaned, local_details, warnings)
}

fn build_delete_result_dto(
    res: ServerDeleteSaveResponse,
    local_cleaned: bool,
    local_details: Vec<String>,
    warnings: Vec<String>,
) -> DeleteSaveResultDto {
    DeleteSaveResultDto {
        game_id: res.game_id,
        game_name: res.game_name,
        platform: res.platform,
        game_deleted: res.game_deleted,
        deleted_version_ids: res.deleted_version_ids,
        deleted_active_files: res.deleted_active_files,
        deleted_snapshots: res.deleted_snapshots,
        bytes_freed: res.bytes_freed,
        manifest_updated: res.manifest_updated,
        tombstone_written: res.tombstone_written,
        remaining_versions: res.remaining_versions,
        local_cleaned,
        local_details,
        warnings,
    }
}

pub async fn server_delete_version(
    state: &AppState,
    version_id: i64,
    confirm_text: &str,
) -> AppResult<DeleteSaveResultDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "save_delete",
            Some(&format!("version-{version_id}")),
            "Apagando versão de save em todo o sistema",
        )
    })
    .await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let server_res = state
            .server
            .delete_version(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                version_id,
                confirm_text,
            )
            .await?;
        let (local_cleaned, local_details, warnings) =
            cleanup_local_after_server_delete(state, &server_res, server_res.game_deleted).await;
        Ok(build_delete_result_dto(
            server_res,
            local_cleaned,
            local_details,
            warnings,
        ))
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                "Apagado",
                Some(format!(
                    "Versão #{version_id} removida de '{}' (jogo removido: {}).",
                    dto.game_name,
                    if dto.game_deleted { "sim" } else { "não" }
                )),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}

pub async fn server_delete_game(
    state: &AppState,
    game_id: i64,
    confirm_text: &str,
) -> AppResult<DeleteSaveResultDto> {
    let ops = state.operations.clone();
    let guard = blocking(move || {
        ops.begin(
            "save_delete",
            Some(&format!("game-{game_id}")),
            "Apagando todos os saves do jogo em todo o sistema",
        )
    })
    .await?;

    let result = async {
        let (profile, token) = load_active_server(state).await?;
        let server_res = state
            .server
            .delete_game(
                &profile.base_url,
                &token,
                profile.allow_insecure_local_http,
                game_id,
                confirm_text,
            )
            .await?;
        let (local_cleaned, local_details, warnings) =
            cleanup_local_after_server_delete(state, &server_res, true).await;
        Ok(build_delete_result_dto(
            server_res,
            local_cleaned,
            local_details,
            warnings,
        ))
    }
    .await;

    match result {
        Ok(dto) => {
            guard.complete(
                "Apagado",
                Some(format!(
                    "Jogo '{}' e {} versão(ões) removidos de todo o sistema.",
                    dto.game_name,
                    dto.deleted_version_ids.len()
                )),
            );
            Ok(dto)
        }
        Err(err) => {
            guard.fail(&err);
            Err(err)
        }
    }
}
