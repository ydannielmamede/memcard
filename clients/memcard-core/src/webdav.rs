use std::time::Duration;

use quick_xml::events::Event;
use quick_xml::Reader;
use reqwest::header::{HeaderMap, HeaderValue, AUTHORIZATION};
use reqwest::{Client, Method, StatusCode};
use serde::{Deserialize, Serialize};

use crate::error::{CoreError, CoreResult};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct RemoteEntry {
    pub name: String,
    pub is_dir: bool,
    pub size: u64,
    pub mod_time: String,
}

#[derive(Debug, Clone)]
pub struct WebDavClient {
    http: Client,
    urls: Vec<String>,
    active_origin: String,
    auth_header: HeaderValue,
}

impl WebDavClient {
    pub fn new(urls: Vec<String>, username: &str, password: &str) -> CoreResult<Self> {
        let cleaned: Vec<String> = urls
            .into_iter()
            .map(|u| u.trim().trim_end_matches('/').to_string())
            .filter(|u| u.starts_with("http://") || u.starts_with("https://"))
            .collect();
        if cleaned.is_empty() {
            return Err(CoreError::InvalidConfig(
                "Informe ao menos uma URL WebDAV válida (http:// ou https://).".to_string(),
            ));
        }

        let creds = format!("{username}:{password}");
        use base64::Engine as _;
        let encoded = base64::engine::general_purpose::STANDARD.encode(creds.as_bytes());
        let auth_header = HeaderValue::from_str(&format!("Basic {encoded}"))
            .map_err(|e| CoreError::InvalidConfig(e.to_string()))?;

        let http = Client::builder()
            .timeout(Duration::from_secs(30))
            .connect_timeout(Duration::from_secs(4))
            .build()?;

        let active_origin = cleaned[0].clone();
        Ok(Self {
            http,
            urls: cleaned,
            active_origin,
            auth_header,
        })
    }

    pub fn active_origin(&self) -> &str {
        &self.active_origin
    }

    /// Testa rotas na ordem (LAN -> Tailscale -> HTTPS público) e seleciona a primeira acessível.
    pub async fn resolve_reachable_origin(&mut self) -> CoreResult<String> {
        let probe_client = Client::builder()
            .timeout(Duration::from_secs(3))
            .connect_timeout(Duration::from_millis(1500))
            .build()?;

        for url in &self.urls {
            let target = format!("{url}/jksv/");
            let propfind = Method::from_bytes(b"PROPFIND").unwrap();
            let res = probe_client
                .request(propfind, &target)
                .header(AUTHORIZATION, self.auth_header.clone())
                .header("Depth", "0")
                .send()
                .await;
            if let Ok(resp) = res {
                if resp.status().is_success() || resp.status() == StatusCode::MULTI_STATUS {
                    self.active_origin = url.clone();
                    return Ok(url.clone());
                }
            }
        }
        Err(CoreError::NoReachableServer)
    }

    fn build_url(&self, rel_path: &str) -> String {
        let trimmed = rel_path.trim_start_matches('/');
        let encoded: String = trimmed
            .split('/')
            .map(percent_encode_segment)
            .collect::<Vec<_>>()
            .join("/");
        format!("{}/{}", self.active_origin, encoded)
    }

    fn default_headers(&self) -> HeaderMap {
        let mut h = HeaderMap::new();
        h.insert(AUTHORIZATION, self.auth_header.clone());
        h
    }

    pub async fn list_dir(&self, rel_dir: &str) -> CoreResult<Vec<RemoteEntry>> {
        let mut target = self.build_url(rel_dir);
        if !target.ends_with('/') {
            target.push('/');
        }
        let propfind = Method::from_bytes(b"PROPFIND").unwrap();
        let resp = self
            .http
            .request(propfind, &target)
            .headers(self.default_headers())
            .header("Depth", "1")
            .send()
            .await?;

        let status = resp.status();
        if status == StatusCode::NOT_FOUND {
            return Ok(Vec::new());
        }
        if !status.is_success() && status != StatusCode::MULTI_STATUS {
            return Err(CoreError::WebDavStatus {
                status: status.as_u16(),
                detail: format!("PROPFIND {rel_dir} falhou"),
            });
        }
        let body = resp.text().await?;
        parse_propfind_xml(&body, rel_dir)
    }

    pub async fn download_bytes(&self, rel_path: &str) -> CoreResult<Option<Vec<u8>>> {
        let target = self.build_url(rel_path);
        let resp = self
            .http
            .get(&target)
            .headers(self.default_headers())
            .send()
            .await?;
        if resp.status() == StatusCode::NOT_FOUND {
            return Ok(None);
        }
        if !resp.status().is_success() {
            return Err(CoreError::WebDavStatus {
                status: resp.status().as_u16(),
                detail: format!("GET {rel_path} falhou"),
            });
        }
        Ok(Some(resp.bytes().await?.to_vec()))
    }

    pub async fn upload_bytes(&self, rel_path: &str, data: Vec<u8>) -> CoreResult<()> {
        let target = self.build_url(rel_path);
        let resp = self
            .http
            .put(&target)
            .headers(self.default_headers())
            .body(data)
            .send()
            .await?;
        if !resp.status().is_success() {
            return Err(CoreError::WebDavStatus {
                status: resp.status().as_u16(),
                detail: format!("PUT {rel_path} falhou"),
            });
        }
        Ok(())
    }

    pub async fn mkcol(&self, rel_dir: &str) -> CoreResult<()> {
        let mut target = self.build_url(rel_dir);
        if !target.ends_with('/') {
            target.push('/');
        }
        let mkcol = Method::from_bytes(b"MKCOL").unwrap();
        let resp = self
            .http
            .request(mkcol, &target)
            .headers(self.default_headers())
            .send()
            .await?;
        let status = resp.status();
        // 201 Created ou 405 Method Not Allowed (já existe)
        if status.is_success() || status == StatusCode::METHOD_NOT_ALLOWED {
            return Ok(());
        }
        Err(CoreError::WebDavStatus {
            status: status.as_u16(),
            detail: format!("MKCOL {rel_dir} falhou"),
        })
    }

    pub async fn delete(&self, rel_path: &str) -> CoreResult<()> {
        let target = self.build_url(rel_path);
        let resp = self
            .http
            .delete(&target)
            .headers(self.default_headers())
            .send()
            .await?;
        if resp.status().is_success() || resp.status() == StatusCode::NOT_FOUND {
            return Ok(());
        }
        Err(CoreError::WebDavStatus {
            status: resp.status().as_u16(),
            detail: format!("DELETE {rel_path} falhou"),
        })
    }
}

pub fn parse_propfind_xml(xml: &str, requested_dir: &str) -> CoreResult<Vec<RemoteEntry>> {
    let mut reader = Reader::from_str(xml);
    reader.config_mut().trim_text(true);

    let mut entries = Vec::new();
    let mut buf = Vec::new();

    let mut in_response = false;
    let mut current_tag = String::new();
    let mut href = String::new();
    let mut is_dir = false;
    let mut size: u64 = 0;
    let mut mod_time = String::new();

    let req_norm = requested_dir.trim_matches('/').to_lowercase();

    loop {
        match reader.read_event_into(&mut buf) {
            Ok(Event::Start(e)) => {
                let local = local_xml_name(e.name().as_ref());
                if local == "response" {
                    in_response = true;
                    href.clear();
                    is_dir = false;
                    size = 0;
                    mod_time.clear();
                } else if in_response {
                    if local == "collection" {
                        is_dir = true;
                    }
                    current_tag = local;
                }
            }
            Ok(Event::Empty(e)) => {
                if in_response && local_xml_name(e.name().as_ref()) == "collection" {
                    is_dir = true;
                }
            }
            Ok(Event::Text(e)) => {
                if in_response {
                    let txt = e.unescape().unwrap_or_default().to_string();
                    match current_tag.as_str() {
                        "href" => href.push_str(&txt),
                        "getcontentlength" => {
                            if let Ok(v) = txt.trim().parse::<u64>() {
                                size = v;
                            }
                        }
                        "getlastmodified" => mod_time.push_str(&txt),
                        _ => {}
                    }
                }
            }
            Ok(Event::End(e)) => {
                let local = local_xml_name(e.name().as_ref());
                if local == "response" && in_response {
                    in_response = false;
                    if let Some(entry) = build_entry_from_href(&href, &req_norm, is_dir, size, &mod_time) {
                        entries.push(entry);
                    }
                }
                current_tag.clear();
            }
            Ok(Event::Eof) => break,
            Err(err) => return Err(CoreError::Xml(err.to_string())),
            _ => {}
        }
        buf.clear();
    }
    Ok(entries)
}

fn local_xml_name(raw: &[u8]) -> String {
    let s = String::from_utf8_lossy(raw);
    s.rsplit(':').next().unwrap_or(&s).to_ascii_lowercase()
}

fn build_entry_from_href(
    raw_href: &str,
    req_norm: &str,
    is_dir: bool,
    size: u64,
    mod_time: &str,
) -> Option<RemoteEntry> {
    let path_part = if let Ok(parsed) = url::Url::parse(raw_href) {
        parsed.path().to_string()
    } else {
        raw_href.to_string()
    };
    let decoded = percent_decode(&path_part);
    let trimmed = decoded.trim_matches('/');
    if trimmed.is_empty() || trimmed.to_lowercase() == req_norm {
        return None;
    }
    let name = trimmed.rsplit('/').next()?.trim().to_string();
    if name.is_empty() {
        return None;
    }
    Some(RemoteEntry {
        name,
        is_dir: is_dir || raw_href.ends_with('/'),
        size,
        mod_time: mod_time.trim().to_string(),
    })
}

fn percent_encode_segment(seg: &str) -> String {
    const HEX: &[u8; 16] = b"0123456789ABCDEF";
    let mut out = String::with_capacity(seg.len());
    for &b in seg.as_bytes() {
        let unreserved = b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~');
        if unreserved {
            out.push(b as char);
        } else {
            out.push('%');
            out.push(HEX[(b >> 4) as usize] as char);
            out.push(HEX[(b & 0x0f) as usize] as char);
        }
    }
    out
}

fn percent_decode(input: &str) -> String {
    let mut out = Vec::with_capacity(input.len());
    let bytes = input.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let Ok(hex_str) = std::str::from_utf8(&bytes[i + 1..i + 3]) {
                if let Ok(val) = u8::from_str_radix(hex_str, 16) {
                    out.push(val);
                    i += 3;
                    continue;
                }
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}
