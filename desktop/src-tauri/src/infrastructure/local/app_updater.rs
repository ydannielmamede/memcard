use std::fs;
use std::path::PathBuf;
use std::time::Duration;

use sha2::{Digest, Sha256};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::AppUpdateStatusDto;

pub const DEFAULT_GITHUB_REPO: &str = "dannielmamede/memcard";

pub fn current_app_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

pub fn parse_semver(raw: &str) -> Option<(u64, u64, u64)> {
    let clean = raw.trim().trim_start_matches(['v', 'V']);
    let core = clean.split(['-', '+']).next()?;
    let mut parts = core.split('.');
    let major = parts.next()?.parse::<u64>().ok()?;
    let minor = parts.next().unwrap_or("0").parse::<u64>().ok()?;
    let patch = parts.next().unwrap_or("0").parse::<u64>().ok()?;
    Some((major, minor, patch))
}

pub fn semver_is_newer(latest: &str, current: &str) -> bool {
    match (parse_semver(latest), parse_semver(current)) {
        (Some(l), Some(c)) => l > c,
        _ => false,
    }
}

pub fn parse_sha256_for_asset(sums_text: &str, filename: &str) -> Option<String> {
    for line in sums_text.lines() {
        let mut parts = line.split_whitespace();
        let hash = parts.next()?;
        let name = parts.next()?;
        if hash.len() == 64
            && hash.bytes().all(|b| b.is_ascii_hexdigit())
            && name.trim_start_matches(['*', '.', '/']) == filename
        {
            return Some(hash.to_ascii_lowercase());
        }
    }
    None
}

pub async fn check_app_update(repo_override: Option<&str>) -> AppResult<AppUpdateStatusDto> {
    let current = current_app_version().to_string();
    let can_self_update = std::env::var_os("APPIMAGE")
        .map(|p| PathBuf::from(p).is_file())
        .unwrap_or(false);
    let repo = repo_override
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or(DEFAULT_GITHUB_REPO);

    let url = format!("https://api.github.com/repos/{repo}/releases/latest");
    let client = reqwest::Client::builder()
        .connect_timeout(Duration::from_secs(6))
        .timeout(Duration::from_secs(10))
        .user_agent("MemCard-Desktop")
        .build()
        .map_err(|e| DomainError::Unexpected(format!("Falha HTTP: {e}")))?;

    let resp = match client
        .get(&url)
        .header("Accept", "application/vnd.github+json")
        .send()
        .await
    {
        Ok(r) => r,
        Err(_) => {
            return Ok(AppUpdateStatusDto {
                current_version: current,
                latest_version: None,
                update_available: false,
                asset_name: None,
                asset_url: None,
                sha256: None,
                size_bytes: 0,
                published_at: None,
                can_self_update,
                status: "unavailable".to_string(),
                message: "Não foi possível verificar atualizações agora (sem conexão com GitHub Releases).".to_string(),
            });
        }
    };
    if !resp.status().is_success() {
        return Ok(AppUpdateStatusDto {
            current_version: current,
            latest_version: None,
            update_available: false,
            asset_name: None,
            asset_url: None,
            sha256: None,
            size_bytes: 0,
            published_at: None,
            can_self_update,
            status: "up_to_date".to_string(),
            message: "Nenhuma atualização publicada ainda.".to_string(),
        });
    }

    let body: serde_json::Value = resp
        .json()
        .await
        .map_err(|e| DomainError::Network(format!("Resposta inválida do GitHub Releases: {e}")))?;

    let tag = body
        .get("tag_name")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim_start_matches(['v', 'V'])
        .to_string();
    let published_at = body
        .get("published_at")
        .and_then(|v| v.as_str())
        .map(str::to_string);
    let assets = body
        .get("assets")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();

    let appimage_asset = assets.iter().find(|a| {
        a.get("name")
            .and_then(|v| v.as_str())
            .map(|n| n.ends_with(".AppImage"))
            .unwrap_or(false)
    });
    let sums_asset = assets.iter().find(|a| {
        a.get("name")
            .and_then(|v| v.as_str())
            .map(|n| n == "SHA256SUMS")
            .unwrap_or(false)
    });

    let Some(asset) = appimage_asset else {
        return Ok(AppUpdateStatusDto {
            current_version: current,
            latest_version: if tag.is_empty() { None } else { Some(tag) },
            update_available: false,
            asset_name: None,
            asset_url: None,
            sha256: None,
            size_bytes: 0,
            published_at,
            can_self_update,
            status: "up_to_date".to_string(),
            message: "Você está na versão mais recente.".to_string(),
        });
    };

    let asset_name = asset
        .get("name")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    let asset_url = asset
        .get("browser_download_url")
        .and_then(|v| v.as_str())
        .filter(|u| u.starts_with("https://"))
        .map(str::to_string);
    let size_bytes = asset.get("size").and_then(|v| v.as_u64()).unwrap_or(0);
    let mut sha256 = asset
        .get("digest")
        .and_then(|v| v.as_str())
        .and_then(|d| d.strip_prefix("sha256:"))
        .map(|s| s.to_ascii_lowercase());

    if sha256.is_none() {
        if let Some(sums_url) = sums_asset
            .and_then(|s| s.get("browser_download_url"))
            .and_then(|v| v.as_str())
            .filter(|u| u.starts_with("https://"))
        {
            if let Ok(sr) = client.get(sums_url).send().await {
                if sr.status().is_success() {
                    if let Ok(txt) = sr.text().await {
                        sha256 = parse_sha256_for_asset(&txt, &asset_name);
                    }
                }
            }
        }
    }

    let update_available = !tag.is_empty() && semver_is_newer(&tag, &current);
    let message = if update_available {
        format!("MemCard Desktop v{tag} disponível para instalação automática.")
    } else {
        format!("MemCard Desktop v{current} está atualizado.")
    };

    Ok(AppUpdateStatusDto {
        current_version: current,
        latest_version: if tag.is_empty() { None } else { Some(tag) },
        update_available,
        asset_name: Some(asset_name),
        asset_url,
        sha256,
        size_bytes,
        published_at,
        can_self_update,
        status: if update_available { "available" } else { "up_to_date" }.to_string(),
        message,
    })
}

const MAX_UPDATE_BYTES: u64 = 512 * 1024 * 1024;

pub fn is_allowed_update_host(asset_url: &str) -> bool {
    let Ok(parsed) = reqwest::Url::parse(asset_url) else {
        return false;
    };
    if parsed.scheme() != "https" {
        return false;
    }
    let Some(host) = parsed.host_str().map(|h| h.to_ascii_lowercase()) else {
        return false;
    };
    host == "github.com"
        || host == "objects.githubusercontent.com"
        || host == "release-assets.githubusercontent.com"
        || host == "github-releases.githubusercontent.com"
}

pub async fn download_and_apply_app_update(
    asset_url: &str,
    expected_sha256: &str,
) -> AppResult<AppUpdateStatusDto> {
    if !asset_url.starts_with("https://") {
        return Err(DomainError::TlsRequired(
            "URL de atualização precisa usar HTTPS.".to_string(),
        ));
    }
    if !is_allowed_update_host(asset_url) {
        return Err(DomainError::Validation(
            "Origem da atualização não permitida. Use apenas releases oficiais do GitHub.".to_string(),
        ));
    }
    if expected_sha256.len() != 64 || !expected_sha256.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(DomainError::IntegrityMismatch(
            "SHA-256 esperado ausente ou inválido; atualização abortada.".to_string(),
        ));
    }
    let appimage_path = std::env::var_os("APPIMAGE")
        .map(PathBuf::from)
        .filter(|p| p.is_file())
        .ok_or_else(|| {
            DomainError::Validation(
                "Atualização automática direta disponível apenas executando via AppImage.".to_string(),
            )
        })?;

    let client = reqwest::Client::builder()
        .connect_timeout(Duration::from_secs(15))
        .timeout(Duration::from_secs(300))
        .redirect(reqwest::redirect::Policy::custom(|attempt| {
            if attempt.previous().len() >= 5 {
                return attempt.error(std::io::Error::other("Muitos redirecionamentos."));
            }
            if !is_allowed_update_host(attempt.url().as_str()) {
                return attempt.error(std::io::Error::new(
                    std::io::ErrorKind::PermissionDenied,
                    "Redirecionamento para host não permitido.",
                ));
            }
            attempt.follow()
        }))
        .user_agent("MemCard-Desktop")
        .build()
        .map_err(|e| DomainError::Unexpected(format!("Falha HTTP: {e}")))?;

    let mut resp = client
        .get(asset_url)
        .send()
        .await
        .map_err(|e| DomainError::Network(format!("Falha ao baixar atualização: {e}")))?;
    if !resp.status().is_success() {
        return Err(DomainError::Network(format!(
            "Download da atualização falhou (HTTP {}).",
            resp.status().as_u16()
        )));
    }
    if let Some(len) = resp.content_length() {
        if len > MAX_UPDATE_BYTES {
            return Err(DomainError::Validation(
                "Arquivo de atualização excede o limite de 512 MB.".to_string(),
            ));
        }
    }

    let tmp_dest = appimage_path.with_extension("AppImage.new");
    let mut out_file = fs::File::create(&tmp_dest).map_err(|e| {
        DomainError::Unexpected(format!("Falha ao criar arquivo temporário: {e}"))
    })?;
    let mut hasher = Sha256::new();
    let mut total_bytes: u64 = 0;
    loop {
        match resp.chunk().await {
            Ok(Some(chunk)) => {
                total_bytes = total_bytes.saturating_add(chunk.len() as u64);
                if total_bytes > MAX_UPDATE_BYTES {
                    drop(out_file);
                    let _ = fs::remove_file(&tmp_dest);
                    return Err(DomainError::Validation(
                        "Arquivo de atualização excede o limite de 512 MB.".to_string(),
                    ));
                }
                hasher.update(&chunk);
                if let Err(e) = std::io::Write::write_all(&mut out_file, &chunk) {
                    drop(out_file);
                    let _ = fs::remove_file(&tmp_dest);
                    return Err(DomainError::Unexpected(format!(
                        "Falha ao gravar atualização: {e}"
                    )));
                }
            }
            Ok(None) => break,
            Err(e) => {
                drop(out_file);
                let _ = fs::remove_file(&tmp_dest);
                return Err(DomainError::Network(format!("Erro ao ler download: {e}")));
            }
        }
    }
    drop(out_file);

    let got_sha = hex::encode(hasher.finalize());
    if !got_sha.eq_ignore_ascii_case(expected_sha256) {
        let _ = fs::remove_file(&tmp_dest);
        return Err(DomainError::IntegrityMismatch(
            "SHA-256 da atualização não confere. Arquivo descartado.".to_string(),
        ));
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&tmp_dest, fs::Permissions::from_mode(0o755));
    }
    let bak = appimage_path.with_extension("AppImage.bak");
    let _ = fs::copy(&appimage_path, &bak);
    fs::rename(&tmp_dest, &appimage_path).map_err(|e| {
        DomainError::Unexpected(format!("Falha ao substituir AppImage: {e}"))
    })?;

    Ok(AppUpdateStatusDto {
        current_version: current_app_version().to_string(),
        latest_version: None,
        update_available: false,
        asset_name: appimage_path
            .file_name()
            .map(|n| n.to_string_lossy().into_owned()),
        asset_url: Some(asset_url.to_string()),
        sha256: Some(got_sha),
        size_bytes: total_bytes,
        published_at: None,
        can_self_update: true,
        status: "downloaded".to_string(),
        message: "Atualização verificada e instalada! Reinicie o MemCard Desktop para aplicar.".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn semver_comparison_works() {
        assert!(semver_is_newer("2.8.0", "2.7.0"));
        assert!(semver_is_newer("v0.2.0", "0.1.0"));
        assert!(!semver_is_newer("0.1.0", "0.1.0"));
        assert!(!semver_is_newer("0.0.9", "0.1.0"));
    }

    #[test]
    fn parses_sha256sums_correctly() {
        let sample = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef  ./MemCard.AppImage\n";
        assert_eq!(
            parse_sha256_for_asset(sample, "MemCard.AppImage"),
            Some("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef".to_string())
        );
        assert_eq!(parse_sha256_for_asset(sample, "other.AppImage"), None);
    }

    #[test]
    fn update_host_allowlist_permits_only_github_releases() {
        assert!(is_allowed_update_host(
            "https://github.com/dannielmamede/memcard/releases/download/v0.2.0/MemCard.AppImage"
        ));
        assert!(is_allowed_update_host(
            "https://objects.githubusercontent.com/github-production-release-asset-123/file"
        ));
        assert!(!is_allowed_update_host(
            "http://github.com/dannielmamede/memcard/releases/download/v0.2.0/MemCard.AppImage"
        ));
        assert!(!is_allowed_update_host("https://evil.example.com/MemCard.AppImage"));
    }
}
