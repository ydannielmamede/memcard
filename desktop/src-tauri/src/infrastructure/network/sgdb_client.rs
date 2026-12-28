use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

use base64::Engine as _;
use reqwest::Client;
use serde_json::Value;
use url::Url;

use crate::application::state::AppState;
use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    SgdbArtworkBundleDto, SgdbAssetOptionDto, CREDENTIAL_REF_MEMCARD_TOKEN,
    CREDENTIAL_REF_SGDB_API_KEY,
};
use crate::infrastructure::local::srm::{detect_steam_and_srm, write_file_atomic};
use crate::infrastructure::network::url_policy::{
    build_redirect_policy, join_endpoint, validate_base_url, USER_AGENT,
};

const SGDB_API_BASE: &str = "https://www.steamgriddb.com/api/v2";
const MAX_IMAGE_BYTES: usize = 16 * 1024 * 1024;
const ALLOWED_IMAGE_HOSTS: &[&str] = &[
    "steamgriddb.com",
    "cdn.cloudflare.steamstatic.com",
    "shared.akamai.steamstatic.com",
];

#[derive(Debug, Clone)]
pub struct SgdbAuthSummary {
    pub has_keyring_key: bool,
    pub has_server_proxy: bool,
    pub has_srm_key: bool,
    pub active_source: String, // "keyring" | "server_proxy" | "srm_local" | "none"
}

fn read_srm_local_sgdb_key() -> Option<String> {
    if let Ok(env_key) = std::env::var("STEAMGRIDDB_API_KEY") {
        let trimmed = env_key.trim();
        if !trimmed.is_empty() {
            return Some(trimmed.to_string());
        }
    }
    let det = detect_steam_and_srm(&[], None);
    for dir in det.srm_user_data_dirs {
        let settings_path = Path::new(&dir).join("userSettings.json");
        let Ok(raw) = fs::read_to_string(&settings_path) else {
            continue;
        };
        let Ok(val) = serde_json::from_str::<Value>(&raw) else {
            continue;
        };
        let candidates = [
            val.pointer("/environmentVariables/steamgriddbApiKey"),
            val.pointer("/steamgriddbApiKey"),
            val.pointer("/sgdb/apiKey"),
            val.pointer("/imageProviderAPIs/sgdb/apiKey"),
        ];
        for cand in candidates.into_iter().flatten() {
            if let Some(s) = cand.as_str().map(str::trim).filter(|s| !s.is_empty()) {
                return Some(s.to_string());
            }
        }
    }
    None
}

pub fn sgdb_auth_status(state: &AppState) -> SgdbAuthSummary {
    let has_keyring_key = state
        .credentials
        .get(CREDENTIAL_REF_SGDB_API_KEY)
        .ok()
        .flatten()
        .map(|s| !s.trim().is_empty())
        .unwrap_or(false);

    let has_server_proxy = state
        .repo
        .get_server_profile()
        .ok()
        .flatten()
        .map(|p| !p.base_url.trim().is_empty())
        .unwrap_or(false)
        && state
            .credentials
            .get(CREDENTIAL_REF_MEMCARD_TOKEN)
            .ok()
            .flatten()
            .map(|s| !s.trim().is_empty())
            .unwrap_or(false);

    let has_srm_key = read_srm_local_sgdb_key().is_some();

    let active_source = if has_keyring_key {
        "keyring"
    } else if has_server_proxy {
        "server_proxy"
    } else if has_srm_key {
        "srm_local"
    } else {
        "none"
    }
    .to_string();

    SgdbAuthSummary {
        has_keyring_key,
        has_server_proxy,
        has_srm_key,
        active_source,
    }
}

pub fn icon_cache_dir() -> PathBuf {
    let base = std::env::var_os("XDG_CACHE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".cache")))
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    base.join("memcard-desktop/icons")
}

pub fn find_cached_sgdb_icon(app_id: &str) -> Option<PathBuf> {
    let dir = icon_cache_dir();
    for ext in ["ico", "png", "webp", "jpg", "jpeg"] {
        let candidate = dir.join(format!("{app_id}_icon.{ext}"));
        if candidate.is_file() && crate::infrastructure::local::srm::is_valid_image_magic(&candidate) {
            return Some(candidate);
        }
    }
    None
}

fn build_sgdb_http_client(timeout_secs: u64) -> AppResult<Client> {
    let policy = reqwest::redirect::Policy::custom(|attempt| {
        if attempt.previous().len() >= 5 {
            return attempt.error("too many redirects");
        }
        if is_allowed_image_host(attempt.url()) {
            attempt.follow()
        } else {
            attempt.error("redirect to disallowed host")
        }
    });
    Client::builder()
        .user_agent(USER_AGENT)
        .timeout(Duration::from_secs(timeout_secs))
        .redirect(policy)
        .build()
        .map_err(|err| DomainError::Unexpected(format!("Falha ao criar cliente HTTP: {err}")))
}

fn build_proxy_http_client(base: &Url, allow_insecure_local_http: bool) -> AppResult<Client> {
    let expected = base.origin().ascii_serialization();
    Client::builder()
        .user_agent(USER_AGENT)
        .timeout(Duration::from_secs(15))
        .redirect(build_redirect_policy(&expected, allow_insecure_local_http))
        .build()
        .map_err(|err| DomainError::Unexpected(format!("Falha ao criar cliente HTTP: {err}")))
}

fn is_allowed_image_host(url: &Url) -> bool {
    if url.scheme() != "https" {
        return false;
    }
    let Some(host) = url.host_str() else {
        return false;
    };
    let lower = host.to_ascii_lowercase();
    ALLOWED_IMAGE_HOSTS
        .iter()
        .any(|allowed| lower == *allowed || lower.ends_with(&format!(".{allowed}")))
}

pub fn detect_image_extension_from_magic(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        return Some("png");
    }
    if bytes.starts_with(b"\xff\xd8\xff") {
        return Some("jpg");
    }
    if bytes.starts_with(b"\x00\x00\x01\x00") && bytes.len() >= 6 {
        let count = u16::from_le_bytes([bytes[4], bytes[5]]);
        if count > 0 {
            return Some("ico");
        }
    }
    if bytes.len() >= 12 && bytes.starts_with(b"RIFF") && &bytes[8..12] == b"WEBP" {
        return Some("webp");
    }
    None
}

/// Baixa uma imagem exclusivamente de domínios HTTPS permitidos e valida assinatura mágica.
pub async fn download_and_validate_image(raw_url: &str) -> AppResult<(Vec<u8>, String)> {
    let parsed = Url::parse(raw_url.trim())
        .map_err(|err| DomainError::Validation(format!("URL de imagem inválida: {err}")))?;
    if !is_allowed_image_host(&parsed) {
        return Err(DomainError::Validation(format!(
            "Domínio de imagem não permitido: {}",
            parsed.host_str().unwrap_or("?")
        )));
    }
    let client = build_sgdb_http_client(25)?;
    let resp = client.get(parsed).send().await.map_err(|err| {
        DomainError::Network(format!("Falha ao baixar imagem do SteamGridDB: {err}"))
    })?;
    if !resp.status().is_success() {
        return Err(DomainError::Network(format!(
            "Download de imagem retornou HTTP {}.",
            resp.status().as_u16()
        )));
    }
    if !is_allowed_image_host(resp.url()) {
        return Err(DomainError::Validation(
            "Redirecionamento para domínio de imagem não permitido.".to_string(),
        ));
    }
    let bytes = resp
        .bytes()
        .await
        .map_err(|err| DomainError::Network(format!("Falha ao ler bytes da imagem: {err}")))?;
    if bytes.len() > MAX_IMAGE_BYTES {
        return Err(DomainError::Validation(
            "Imagem excede o limite de 16 MiB.".to_string(),
        ));
    }
    let ext = detect_image_extension_from_magic(&bytes).ok_or_else(|| {
        DomainError::Validation("Arquivo baixado não possui assinatura de imagem válida.".into())
    })?;
    Ok((bytes.to_vec(), ext.to_string()))
}

fn parse_asset_list(val: Option<&Value>) -> Vec<SgdbAssetOptionDto> {
    let Some(items) = val.and_then(Value::as_array) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for item in items.iter().take(8) {
        let Some(url) = item.get("url").and_then(Value::as_str).map(str::trim) else {
            continue;
        };
        if url.is_empty() {
            continue;
        }
        let Ok(parsed) = Url::parse(url) else {
            continue;
        };
        if !is_allowed_image_host(&parsed) {
            continue;
        }
        let thumb = item
            .get("thumb")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|s| {
                Url::parse(s)
                    .ok()
                    .map(|u| is_allowed_image_host(&u))
                    .unwrap_or(false)
            })
            .unwrap_or(url);
        out.push(SgdbAssetOptionDto {
            url: url.to_string(),
            thumb: thumb.to_string(),
            width: item
                .get("width")
                .and_then(Value::as_u64)
                .map(|w| w as u32),
            height: item
                .get("height")
                .and_then(Value::as_u64)
                .map(|h| h as u32),
            mime: item.get("mime").and_then(Value::as_str).map(str::to_string),
        });
    }
    out
}

fn percent_encode_path_segment(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for byte in input.trim().bytes() {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'.' | b'_' | b'~') {
            out.push(byte as char);
        } else {
            out.push('%');
            out.push(format!("{byte:02X}").chars().next().unwrap());
            out.push(format!("{byte:02X}").chars().nth(1).unwrap());
        }
    }
    out
}

fn norm_sgdb_tokens(text: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    let mut cur = String::new();
    for ch in text.chars() {
        if ch.is_alphanumeric() {
            for lc in ch.to_lowercase() {
                cur.push(lc);
            }
        } else if !cur.is_empty() {
            tokens.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        tokens.push(cur);
    }
    tokens
}

fn pick_best_sgdb_match<'a>(items: &'a [Value], query: &str) -> Option<&'a Value> {
    if items.is_empty() {
        return None;
    }
    let q_tokens_vec = norm_sgdb_tokens(query);
    let q_norm = q_tokens_vec.join(" ");
    let q_tokens: std::collections::HashSet<&str> =
        q_tokens_vec.iter().map(String::as_str).collect();

    let mut best: Option<(f64, usize, &'a Value)> = None;
    for (idx, item) in items.iter().enumerate() {
        let cand_name = item.get("name").and_then(Value::as_str).unwrap_or("");
        let c_tokens_vec = norm_sgdb_tokens(cand_name);
        let c_norm = c_tokens_vec.join(" ");
        let c_tokens: std::collections::HashSet<&str> =
            c_tokens_vec.iter().map(String::as_str).collect();

        let mut score = 0.0f64;
        if !q_norm.is_empty() && c_norm == q_norm {
            score += 100.0;
        } else if !q_norm.is_empty() && (c_norm.starts_with(&q_norm) || c_norm.contains(&q_norm)) {
            score += 45.0;
        }

        if !q_tokens.is_empty() && !c_tokens.is_empty() {
            let intersection = q_tokens.intersection(&c_tokens).count() as f64;
            let denom = q_tokens.len().max(c_tokens.len()) as f64;
            score += (intersection / denom) * 50.0;
        }

        if item
            .get("verified")
            .and_then(Value::as_bool)
            .unwrap_or(false)
        {
            score += 5.0;
        }

        let replace = match best {
            None => true,
            Some((best_score, best_idx, _)) => {
                score > best_score || ((score - best_score).abs() < f64::EPSILON && idx < best_idx)
            }
        };
        if replace {
            best = Some((score, idx, item));
        }
    }

    best.map(|(_, _, item)| item)
}

fn bundle_has_any_artwork(bundle: &SgdbArtworkBundleDto) -> bool {
    !bundle.vertical_grids.is_empty()
        || !bundle.horizontal_grids.is_empty()
        || !bundle.heroes.is_empty()
        || !bundle.logos.is_empty()
        || !bundle.icons.is_empty()
}

async fn fetch_direct_sgdb(api_key: &str, query: &str, source_label: &str) -> AppResult<SgdbArtworkBundleDto> {
    let client = build_sgdb_http_client(15)?;
    let encoded = percent_encode_path_segment(query);
    let search_url = format!("{SGDB_API_BASE}/search/autocomplete/{encoded}");
    let search_resp = client
        .get(&search_url)
        .bearer_auth(api_key)
        .send()
        .await
        .map_err(|err| DomainError::Network(format!("Falha ao consultar SteamGridDB: {err}")))?;
    if !search_resp.status().is_success() {
        return Err(DomainError::Network(format!(
            "SteamGridDB retornou HTTP {}.",
            search_resp.status().as_u16()
        )));
    }
    let search_json: Value = search_resp
        .json()
        .await
        .map_err(|err| DomainError::Network(format!("Resposta JSON inválida do SteamGridDB: {err}")))?;
    let Some(first) = search_json
        .get("data")
        .and_then(Value::as_array)
        .and_then(|arr| pick_best_sgdb_match(arr, query))
    else {
        return Ok(SgdbArtworkBundleDto {
            source: source_label.to_string(),
            sgdb_game_id: None,
            sgdb_game_name: None,
            vertical_grids: vec![],
            horizontal_grids: vec![],
            heroes: vec![],
            logos: vec![],
            icons: vec![],
        });
    };
    let sgdb_id = first
        .get("id")
        .and_then(Value::as_u64)
        .map(|n| n.to_string());
    let sgdb_name = first
        .get("name")
        .and_then(Value::as_str)
        .map(str::to_string);
    let Some(id_str) = sgdb_id.clone() else {
        return Ok(SgdbArtworkBundleDto {
            source: source_label.to_string(),
            sgdb_game_id: None,
            sgdb_game_name: sgdb_name,
            vertical_grids: vec![],
            horizontal_grids: vec![],
            heroes: vec![],
            logos: vec![],
            icons: vec![],
        });
    };

    let fetch_json = |url: String| {
        let c = client.clone();
        let k = api_key.to_string();
        async move {
            let resp = c.get(url).bearer_auth(k).send().await.ok()?;
            if !resp.status().is_success() {
                return None;
            }
            resp.json::<Value>().await.ok()
        }
    };

    let (v_json, h_json, hero_json, logo_json, icon_json) = tokio::join!(
        fetch_json(format!(
            "{SGDB_API_BASE}/grids/game/{id_str}?dimensions=600x900,342x482,660x930&types=static"
        )),
        fetch_json(format!(
            "{SGDB_API_BASE}/grids/game/{id_str}?dimensions=920x430,460x215&types=static"
        )),
        fetch_json(format!("{SGDB_API_BASE}/heroes/game/{id_str}?types=static")),
        fetch_json(format!("{SGDB_API_BASE}/logos/game/{id_str}?types=static")),
        fetch_json(format!("{SGDB_API_BASE}/icons/game/{id_str}?types=static")),
    );

    let mut vertical_grids = parse_asset_list(v_json.as_ref().and_then(|j| j.get("data")));
    if vertical_grids.is_empty() {
        let fallback_v = fetch_json(format!(
            "{SGDB_API_BASE}/grids/game/{id_str}?types=static"
        ))
        .await;
        vertical_grids = parse_asset_list(fallback_v.as_ref().and_then(|j| j.get("data")));
    }

    Ok(SgdbArtworkBundleDto {
        source: source_label.to_string(),
        sgdb_game_id: sgdb_id,
        sgdb_game_name: sgdb_name,
        vertical_grids,
        horizontal_grids: parse_asset_list(h_json.as_ref().and_then(|j| j.get("data"))),
        heroes: parse_asset_list(hero_json.as_ref().and_then(|j| j.get("data"))),
        logos: parse_asset_list(logo_json.as_ref().and_then(|j| j.get("data"))),
        icons: parse_asset_list(icon_json.as_ref().and_then(|j| j.get("data"))),
    })
}

async fn fetch_via_server_proxy(
    state: &AppState,
    query: &str,
) -> AppResult<Option<SgdbArtworkBundleDto>> {
    let Some(profile) = state.repo.get_server_profile()? else {
        return Ok(None);
    };
    let Some(token) = state.credentials.get(CREDENTIAL_REF_MEMCARD_TOKEN)? else {
        return Ok(None);
    };
    let base = validate_base_url(&profile.base_url, profile.allow_insecure_local_http)?;
    let mut search_url = join_endpoint(&base, "api/v1/sgdb/search/")?;
    search_url.query_pairs_mut().append_pair("q", query.trim());

    let client = build_proxy_http_client(&base, profile.allow_insecure_local_http)?;
    let search_resp = client
        .get(search_url)
        .bearer_auth(&token)
        .send()
        .await
        .map_err(|err| DomainError::Network(format!("Proxy SGDB indisponível: {err}")))?;
    if !search_resp.status().is_success() {
        return Ok(None);
    }
    let search_json: Value = search_resp.json().await.map_err(|err| {
        DomainError::Network(format!("Resposta inválida do proxy SGDB: {err}"))
    })?;
    if !search_json
        .get("configured")
        .and_then(Value::as_bool)
        .unwrap_or(false)
    {
        return Ok(None);
    }
    let Some(first) = search_json
        .get("results")
        .and_then(Value::as_array)
        .and_then(|arr| arr.first())
    else {
        return Ok(Some(SgdbArtworkBundleDto {
            source: "server_proxy".to_string(),
            sgdb_game_id: None,
            sgdb_game_name: None,
            vertical_grids: vec![],
            horizontal_grids: vec![],
            heroes: vec![],
            logos: vec![],
            icons: vec![],
        }));
    };
    let Some(id_num) = first.get("id").and_then(Value::as_u64) else {
        return Ok(None);
    };
    let sgdb_name = first
        .get("name")
        .and_then(Value::as_str)
        .map(str::to_string);

    let assets_url = join_endpoint(&base, &format!("api/v1/sgdb/assets/{id_num}/"))?;
    let assets_resp = client
        .get(assets_url)
        .bearer_auth(&token)
        .send()
        .await
        .map_err(|err| DomainError::Network(format!("Proxy de artes SGDB indisponível: {err}")))?;
    if !assets_resp.status().is_success() {
        return Ok(None);
    }
    let assets_json: Value = assets_resp.json().await.map_err(|err| {
        DomainError::Network(format!("Resposta inválida de artes SGDB: {err}"))
    })?;

    Ok(Some(SgdbArtworkBundleDto {
        source: "server_proxy".to_string(),
        sgdb_game_id: Some(id_num.to_string()),
        sgdb_game_name: sgdb_name,
        vertical_grids: parse_asset_list(assets_json.get("vertical_grids")),
        horizontal_grids: parse_asset_list(assets_json.get("horizontal_grids")),
        heroes: parse_asset_list(assets_json.get("heroes")),
        logos: parse_asset_list(assets_json.get("logos")),
        icons: parse_asset_list(assets_json.get("icons")),
    }))
}

/// Cascata de 3 fontes de autenticação SGDB: keyring local -> proxy servidor MemCard -> userSettings SRM.
pub async fn search_sgdb_artwork(state: &AppState, query: &str) -> AppResult<SgdbArtworkBundleDto> {
    let clean = query.trim();
    if clean.is_empty() {
        return Ok(SgdbArtworkBundleDto {
            source: "none".to_string(),
            sgdb_game_id: None,
            sgdb_game_name: None,
            vertical_grids: vec![],
            horizontal_grids: vec![],
            heroes: vec![],
            logos: vec![],
            icons: vec![],
        });
    }

    let mut fallback_bundle: Option<SgdbArtworkBundleDto> = None;

    // 1. Keyring do Desktop
    if let Some(key) = state
        .credentials
        .get(CREDENTIAL_REF_SGDB_API_KEY)
        .ok()
        .flatten()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
    {
        if let Ok(bundle) = fetch_direct_sgdb(&key, clean, "keyring").await {
            if bundle_has_any_artwork(&bundle) {
                return Ok(bundle);
            }
            if fallback_bundle.is_none() {
                fallback_bundle = Some(bundle);
            }
        }
    }

    // 2. Proxy autenticado no servidor MemCard conectado
    if let Ok(Some(bundle)) = fetch_via_server_proxy(state, clean).await {
        if bundle_has_any_artwork(&bundle) {
            return Ok(bundle);
        }
        if fallback_bundle.is_none() {
            fallback_bundle = Some(bundle);
        }
    }

    // 3. Chave local do Steam ROM Manager (somente-leitura)
    if let Some(srm_key) = read_srm_local_sgdb_key() {
        if let Ok(bundle) = fetch_direct_sgdb(&srm_key, clean, "srm_local").await {
            if bundle_has_any_artwork(&bundle) {
                return Ok(bundle);
            }
            if fallback_bundle.is_none() {
                fallback_bundle = Some(bundle);
            }
        }
    }

    Ok(fallback_bundle.unwrap_or(SgdbArtworkBundleDto {
        source: "none".to_string(),
        sgdb_game_id: None,
        sgdb_game_name: None,
        vertical_grids: vec![],
        horizontal_grids: vec![],
        heroes: vec![],
        logos: vec![],
        icons: vec![],
    }))
}

/// Busca/baixa um ícone real do SGDB e grava em `~/.cache/memcard-desktop/icons/<appId>_icon.<ext>`.
/// Nunca usa capas retangulares como fallback.
pub async fn resolve_or_fetch_cached_icon(
    state: &AppState,
    app_id: &str,
    game_name: &str,
) -> Option<PathBuf> {
    if let Some(existing) = find_cached_sgdb_icon(app_id) {
        return Some(existing);
    }
    let bundle = search_sgdb_artwork(state, game_name).await.ok()?;
    let first_icon = bundle.icons.first()?;
    let (bytes, ext) = download_and_validate_image(&first_icon.url).await.ok()?;
    let cache_dir = icon_cache_dir();
    let target = cache_dir.join(format!("{app_id}_icon.{ext}"));
    write_file_atomic(&target, &bytes, Some(0o644)).ok()?;
    Some(target)
}

fn ext_to_mime(ext: &str) -> &'static str {
    match ext {
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "ico" => "image/x-icon",
        "webp" => "image/webp",
        _ => "application/octet-stream",
    }
}

/// Retorna uma imagem (HTTPS permitido do SGDB/Steam CDN ou arquivo local regular) como `data:` URL
/// validada para exibição segura sob a CSP estrita `img-src 'self' data: blob:`.
pub async fn fetch_image_preview_data_url(source: &str) -> AppResult<String> {
    let trimmed = source.trim();
    if trimmed.is_empty() {
        return Err(DomainError::Validation("Origem de imagem vazia.".into()));
    }

    let (bytes, ext) = if trimmed.starts_with("https://") {
        download_and_validate_image(trimmed).await?
    } else if trimmed.starts_with("http://") {
        return Err(DomainError::Validation(
            "Apenas URLs HTTPS de domínios permitidos são aceitas.".into(),
        ));
    } else {
        let path = PathBuf::from(trimmed);
        let meta = fs::symlink_metadata(&path).map_err(|err| {
            DomainError::NotFound(format!(
                "Arquivo de imagem não encontrado ({}): {err}",
                path.display()
            ))
        })?;
        if meta.file_type().is_symlink() || !meta.is_file() {
            return Err(DomainError::PermissionDenied(
                "Links simbólicos ou diretórios não são permitidos para prévia de imagem.".into(),
            ));
        }
        if meta.len() > MAX_IMAGE_BYTES as u64 {
            return Err(DomainError::Validation(
                "Imagem excede o limite de 16 MiB.".into(),
            ));
        }
        let data = fs::read(&path)
            .map_err(|err| DomainError::Unexpected(format!("Falha ao ler imagem local: {err}")))?;
        let detected = detect_image_extension_from_magic(&data).ok_or_else(|| {
            DomainError::Validation("Arquivo não possui assinatura de imagem válida.".into())
        })?;
        (data, detected.to_string())
    };

    let mime = ext_to_mime(&ext);
    let encoded = base64::engine::general_purpose::STANDARD.encode(&bytes);
    Ok(format!("data:{mime};base64,{encoded}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_magic_and_allowed_hosts() {
        assert_eq!(
            detect_image_extension_from_magic(b"\x89PNG\r\n\x1a\nxxxx"),
            Some("png")
        );
        assert_eq!(
            detect_image_extension_from_magic(&[0, 0, 1, 0, 1, 0, 0, 0]),
            Some("ico")
        );
        assert_eq!(
            detect_image_extension_from_magic(&[0, 0, 1, 0, 0, 0]),
            None
        );
        assert!(is_allowed_image_host(
            &Url::parse("https://cdn2.steamgriddb.com/icon/abc.ico").unwrap()
        ));
        assert!(!is_allowed_image_host(
            &Url::parse("http://cdn2.steamgriddb.com/icon/abc.ico").unwrap()
        ));
        assert!(!is_allowed_image_host(
            &Url::parse("https://evil.example.com/icon.png").unwrap()
        ));
    }

    #[tokio::test]
    async fn fetch_image_preview_data_url_encodes_valid_local_png_and_rejects_invalid() {
        let tmp = tempfile::tempdir().unwrap();
        let valid_png = tmp.path().join("ok.png");
        fs::write(&valid_png, b"\x89PNG\r\n\x1a\nfake-body").unwrap();

        let data_url = fetch_image_preview_data_url(&valid_png.to_string_lossy())
            .await
            .expect("valid png should encode");
        assert!(data_url.starts_with("data:image/png;base64,"));

        let bad_file = tmp.path().join("bad.png");
        fs::write(&bad_file, b"not-an-image").unwrap();
        assert!(fetch_image_preview_data_url(&bad_file.to_string_lossy())
            .await
            .is_err());

        assert!(fetch_image_preview_data_url("http://cdn2.steamgriddb.com/x.png")
            .await
            .is_err());
        assert!(fetch_image_preview_data_url("https://evil.example.com/x.png")
            .await
            .is_err());
    }

    #[test]
    fn percent_encodes_path_segments_with_rfc3986() {
        let encoded = percent_encode_path_segment("Hollow Knight: Void-Heart_1.0~test");
        assert_eq!(encoded, "Hollow%20Knight%3A%20Void-Heart_1.0~test");
        assert!(!encoded.contains('+'));
        assert!(percent_encode_path_segment("  A B  ") == "A%20B");
    }

    #[test]
    fn picks_exact_sgdb_match_over_prefix_sequel() {
        let items = vec![
            serde_json::json!({ "id": 999, "name": "Hollow Knight: Silksong", "verified": true }),
            serde_json::json!({ "id": 111, "name": "Hollow Knight", "verified": true }),
        ];
        let best = pick_best_sgdb_match(&items, "Hollow Knight").expect("should pick match");
        assert_eq!(best.get("id").and_then(Value::as_u64), Some(111));
        assert_eq!(
            best.get("name").and_then(Value::as_str),
            Some("Hollow Knight")
        );
    }
}
