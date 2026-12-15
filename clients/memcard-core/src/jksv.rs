use std::collections::BTreeMap;
use std::io::{Cursor, Read, Write};
use std::path::Path;

use sha2::{Digest, Sha256};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipArchive, ZipWriter};

use crate::error::CoreResult;

pub const DEFAULT_PC_PREFIX: &str = "PC - ";
pub const DEFAULT_ANDROID_PREFIX: &str = "Android - ";
pub const KNOWN_DEVICE_PREFIXES: &[&str] = &["pc - ", "android - "];
pub const META_FILENAMES: &[&str] = &[".nx_save_meta.bin", ".jksv_meta"];
pub const DEFAULT_IGNORE_PATTERNS: &[&str] = &[
    ".DS_Store",
    "Thumbs.db",
    "*.tmp",
    "*.part",
    "*.bak",
];

/// Extrai o Title ID (16 hex maiúsculos) do cabeçalho binário `.nx_save_meta.bin` (`<4sBQ`).
pub fn extract_title_id_from_nx_meta(data: &[u8]) -> Option<String> {
    if data.len() < 13 {
        return None;
    }
    if &data[0..4] != b"JKSV" {
        return None;
    }
    let app_id = u64::from_le_bytes(data[5..13].try_into().ok()?);
    if app_id == 0 {
        return None;
    }
    Some(format!("{app_id:016X}"))
}

/// Calcula SHA-256 determinístico idêntico ao `_hash_payload_map` do `switch_pc_sync.py`.
pub fn hash_payload_map(files: &BTreeMap<String, Vec<u8>>) -> String {
    if files.is_empty() {
        return String::new();
    }
    let mut outer = Sha256::new();
    for (rel, bytes) in files {
        outer.update(rel.as_bytes());
        outer.update(b"\x00");
        let inner = Sha256::digest(bytes);
        outer.update(inner);
        outer.update(b"\n");
    }
    hex_lower(&outer.finalize())
}

fn hex_lower(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

/// Normaliza nome para slug idêntico ao `slugify_name` do `switch_pc_sync.py`.
pub fn slugify_name(name: &str) -> String {
    let mut out = String::new();
    let mut last_dash = false;
    for ch in name.trim().to_lowercase().chars() {
        if ch.is_ascii_alphanumeric() {
            out.push(ch);
            last_dash = false;
        } else if !last_dash && !out.is_empty() {
            out.push('-');
            last_dash = true;
        }
    }
    let trimmed = out.trim_matches('-');
    if trimmed.is_empty() {
        "game".to_string()
    } else {
        trimmed.to_string()
    }
}

pub fn is_meta_file(rel_posix: &str) -> bool {
    let base = rel_posix.rsplit('/').next().unwrap_or(rel_posix);
    let low = base.to_ascii_lowercase();
    META_FILENAMES.iter().any(|m| *m == low)
}

pub fn matches_ignore(rel_posix: &str, patterns: &[String]) -> bool {
    let base = rel_posix.rsplit('/').next().unwrap_or(rel_posix);
    for pat in patterns {
        if glob_match(pat, base) || glob_match(pat, rel_posix) {
            return true;
        }
    }
    false
}

fn glob_match(pattern: &str, text: &str) -> bool {
    let (p, t): (Vec<char>, Vec<char>) = (pattern.chars().collect(), text.chars().collect());
    let (mut pi, mut ti) = (0usize, 0usize);
    let (mut star_idx, mut match_idx) = (None, 0usize);
    while ti < t.len() {
        if pi < p.len() && (p[pi] == '?' || p[pi] == t[ti]) {
            pi += 1;
            ti += 1;
        } else if pi < p.len() && p[pi] == '*' {
            star_idx = Some(pi);
            match_idx = ti;
            pi += 1;
        } else if let Some(si) = star_idx {
            pi = si + 1;
            match_idx += 1;
            ti = match_idx;
        } else {
            return false;
        }
    }
    while pi < p.len() && p[pi] == '*' {
        pi += 1;
    }
    pi == p.len()
}

/// Proteção contra Zip Slip idêntica ao `_safe_zip_member`.
pub fn safe_zip_member(name: &str) -> Option<String> {
    let norm = name.replace('\\', "/");
    let stripped = norm.trim_start_matches('/');
    if stripped.is_empty() || stripped.ends_with('/') {
        return None;
    }
    let mut parts = Vec::new();
    for part in stripped.split('/') {
        if part.is_empty() || part == "." || part == ".." {
            return None;
        }
        parts.push(part);
    }
    if parts.is_empty() {
        None
    } else {
        Some(parts.join("/"))
    }
}

/// Save Sanity Check idêntico ao `check_payload_sanity`.
pub fn check_payload_sanity(payload: &BTreeMap<String, Vec<u8>>) -> Option<String> {
    if payload.is_empty() {
        return Some("Nenhum arquivo de save no pacote.".to_string());
    }
    let total_bytes: usize = payload.values().map(Vec::len).sum();
    if total_bytes == 0 {
        return Some("Todos os arquivos de save têm 0 bytes.".to_string());
    }
    let mut all_filled_null_or_ff = true;
    let mut has_nontrivial = false;
    for data in payload.values() {
        if data.is_empty() {
            continue;
        }
        if data.len() >= 64 {
            has_nontrivial = true;
            let first = data[0];
            if (first != 0x00 && first != 0xFF) || data.iter().any(|&b| b != first) {
                all_filled_null_or_ff = false;
                break;
            }
        } else {
            all_filled_null_or_ff = false;
        }
    }
    if has_nontrivial && all_filled_null_or_ff {
        return Some(
            "Todos os arquivos de save estão preenchidos apenas com 0x00 ou 0xFF (possível corrupção)."
                .to_string(),
        );
    }
    None
}

pub fn is_jksv_auto_backup(zip_name: &str) -> bool {
    let low = zip_name.trim().to_ascii_lowercase();
    low.starts_with("auto - ") || low.starts_with("auto-") || low.starts_with("auto_")
}

fn starts_with_token(text: &str, token: &str) -> bool {
    if text == token {
        return true;
    }
    for sep in [" - ", " -", "-", "_", " "] {
        if text.starts_with(&format!("{token}{sep}")) {
            return true;
        }
    }
    false
}

pub fn zip_matches_profile(zip_name: &str, profile: &str, device_prefix: &str) -> bool {
    if is_jksv_auto_backup(zip_name) {
        return false;
    }
    let prof = profile.trim().to_lowercase();
    if prof.is_empty() {
        return true;
    }
    let lower_name = zip_name.to_lowercase();
    let stem = lower_name.strip_suffix(".zip").unwrap_or(&lower_name);
    if starts_with_token(stem, &prof) {
        return true;
    }
    let mut prefixes: Vec<String> = KNOWN_DEVICE_PREFIXES.iter().map(|s| s.to_string()).collect();
    let pfx_low = device_prefix.to_lowercase();
    if !pfx_low.is_empty() && !prefixes.contains(&pfx_low) {
        prefixes.push(pfx_low);
    }
    for dev_pfx in &prefixes {
        if let Some(after) = stem.strip_prefix(dev_pfx.as_str()) {
            if starts_with_token(after.trim_start(), &prof) {
                return true;
            }
        }
    }
    false
}

pub fn build_device_zip_name(device_prefix: &str, profile: &str, stamp: &str, fixed_mode: bool) -> String {
    let prof = profile.trim();
    if fixed_mode {
        if prof.is_empty() {
            format!("{device_prefix}Latest.zip")
        } else {
            format!("{device_prefix}{prof}.zip")
        }
    } else if prof.is_empty() {
        format!("{device_prefix}{stamp}.zip")
    } else {
        format!("{device_prefix}{prof} - {stamp}.zip")
    }
}

pub fn is_old_device_zip_for_profile(
    filename: &str,
    keep_name: &str,
    device_prefix: &str,
    profile: &str,
) -> bool {
    let low = filename.to_lowercase();
    if low == keep_name.to_lowercase() || !low.ends_with(".zip") {
        return false;
    }
    let pfx = device_prefix.to_lowercase();
    if pfx.is_empty() || !low.starts_with(&pfx) {
        return false;
    }
    if !profile.trim().is_empty() {
        return zip_matches_profile(filename, profile, device_prefix);
    }
    let after = low[pfx.len()..].trim_start();
    let b = after.as_bytes();
    b.len() >= 10
        && b[0..4].iter().all(|c| c.is_ascii_digit())
        && b[4] == b'-'
        && b[5..7].iter().all(|c| c.is_ascii_digit())
        && b[7] == b'-'
        && b[8..10].iter().all(|c| c.is_ascii_digit())
}

pub fn read_jksv_zip_bytes(
    zip_bytes: &[u8],
    ignore_patterns: &[String],
) -> CoreResult<(BTreeMap<String, Vec<u8>>, BTreeMap<String, Vec<u8>>)> {
    let mut archive = ZipArchive::new(Cursor::new(zip_bytes))?;
    let mut saves = BTreeMap::new();
    let mut meta = BTreeMap::new();

    for idx in 0..archive.len() {
        let mut entry = archive.by_index(idx)?;
        if entry.is_dir() {
            continue;
        }
        let Some(safe_rel) = safe_zip_member(entry.name()) else {
            continue;
        };
        let mut buf = Vec::with_capacity(entry.size() as usize);
        entry.read_to_end(&mut buf)?;
        if is_meta_file(&safe_rel) {
            let base = safe_rel.rsplit('/').next().unwrap_or(&safe_rel).to_string();
            meta.insert(base, buf);
            continue;
        }
        if matches_ignore(&safe_rel, ignore_patterns) {
            continue;
        }
        saves.insert(safe_rel, buf);
    }
    Ok((saves, meta))
}

pub fn write_jksv_zip_bytes(
    payload: &BTreeMap<String, Vec<u8>>,
    meta_files: &BTreeMap<String, Vec<u8>>,
) -> CoreResult<Vec<u8>> {
    let mut cursor = Cursor::new(Vec::new());
    {
        let mut writer = ZipWriter::new(&mut cursor);
        let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
        for (meta_name, data) in meta_files {
            writer.start_file(meta_name, opts)?;
            writer.write_all(data)?;
        }
        for (rel, data) in payload {
            writer.start_file(rel, opts)?;
            writer.write_all(data)?;
        }
        writer.finish()?;
    }
    Ok(cursor.into_inner())
}

pub fn write_jksv_zip_file(
    dest: &Path,
    payload: &BTreeMap<String, Vec<u8>>,
    meta_files: &BTreeMap<String, Vec<u8>>,
) -> CoreResult<()> {
    if let Some(parent) = dest.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let bytes = write_jksv_zip_bytes(payload, meta_files)?;
    std::fs::write(dest, bytes)?;
    Ok(())
}
