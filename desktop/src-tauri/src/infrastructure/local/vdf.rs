use std::collections::BTreeMap;
use std::fs::File;
use std::io::Read;
use std::path::Path;

use crate::domain::errors::{AppResult, DomainError};
use crate::infrastructure::local::srm::write_file_atomic;

pub const MAX_VDF_DEPTH: usize = 32;
pub const MAX_VDF_FILE_BYTES: u64 = 16 * 1024 * 1024;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum VdfValue {
    Object(BTreeMap<String, VdfValue>),
    String(String),
    Int32(i32),
    UInt64(u64),
}

impl VdfValue {
    pub fn as_object(&self) -> Option<&BTreeMap<String, VdfValue>> {
        match self {
            Self::Object(map) => Some(map),
            _ => None,
        }
    }

    pub fn as_str(&self) -> Option<&str> {
        match self {
            Self::String(s) => Some(s.as_str()),
            _ => None,
        }
    }

    pub fn get_ci(&self, key: &str) -> Option<&VdfValue> {
        let map = self.as_object()?;
        if let Some(value) = map.get(key) {
            return Some(value);
        }
        map.iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(key))
            .map(|(_, v)| v)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ShortcutEntry {
    pub app_id: String,
    pub raw_app_id: String,
    pub name: String,
    pub icon: String,
    pub launch_options: String,
    pub exe: String,
    pub start_dir: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RawVdfValue {
    Object(Vec<(String, RawVdfValue)>),
    String(String),
    Utf16String(Vec<u16>),
    Fixed4(u8, [u8; 4]),
    UInt64(u64),
}

impl RawVdfValue {
    pub fn as_object(&self) -> Option<&[(String, RawVdfValue)]> {
        match self {
            Self::Object(entries) => Some(entries),
            _ => None,
        }
    }

    pub fn as_object_mut(&mut self) -> Option<&mut Vec<(String, RawVdfValue)>> {
        match self {
            Self::Object(entries) => Some(entries),
            _ => None,
        }
    }

    pub fn get_ci(&self, key: &str) -> Option<&RawVdfValue> {
        let entries = self.as_object()?;
        entries
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(key))
            .map(|(_, v)| v)
    }

    pub fn as_str(&self) -> Option<&str> {
        match self {
            Self::String(s) => Some(s.as_str()),
            _ => None,
        }
    }

    fn set_ci_string(&mut self, key: &str, value: String) -> bool {
        let Some(entries) = self.as_object_mut() else {
            return false;
        };
        if let Some((_, existing)) = entries
            .iter_mut()
            .find(|(k, _)| k.eq_ignore_ascii_case(key))
        {
            if let RawVdfValue::String(cur) = existing {
                if cur == &value {
                    return false;
                }
            }
            *existing = RawVdfValue::String(value);
            return true;
        }
        entries.push((key.to_string(), RawVdfValue::String(value)));
        true
    }
}

fn read_raw_utf16le(data: &[u8], offset: usize) -> AppResult<(Vec<u16>, usize)> {
    let mut end = offset;
    while let Some(pair) = data.get(end..end.saturating_add(2)) {
        if pair.len() < 2 {
            break;
        }
        if pair == [0, 0] {
            let mut units = Vec::with_capacity((end - offset) / 2);
            let mut pos = offset;
            while pos + 1 < end {
                units.push(u16::from_le_bytes([data[pos], data[pos + 1]]));
                pos += 2;
            }
            let next = end.checked_add(2).ok_or_else(|| {
                DomainError::Validation("Overflow de offset em VDF binária.".into())
            })?;
            return Ok((units, next));
        }
        end = end
            .checked_add(2)
            .ok_or_else(|| DomainError::Validation("Overflow de offset em VDF binária.".into()))?;
    }
    Err(DomainError::Validation(
        "String UTF-16 VDF binária sem terminador.".into(),
    ))
}

fn parse_raw_object(
    data: &[u8],
    mut offset: usize,
    depth: usize,
) -> AppResult<(RawVdfValue, usize)> {
    if depth > MAX_VDF_DEPTH {
        return Err(DomainError::Validation(
            "Profundidade excessiva em shortcuts.vdf.".into(),
        ));
    }

    let mut entries = Vec::new();
    while offset < data.len() {
        let kind = data[offset];
        offset += 1;
        if kind == 8 {
            return Ok((RawVdfValue::Object(entries), offset));
        }

        let (key, next_offset) = read_cstring(data, offset)?;
        offset = next_offset;

        let value = match kind {
            0 => {
                let (obj, after) = parse_raw_object(data, offset, depth + 1)?;
                offset = after;
                obj
            }
            1 => {
                let (text, after) = read_cstring(data, offset)?;
                offset = after;
                RawVdfValue::String(text)
            }
            2 | 3 | 4 | 6 => {
                let end = offset
                    .checked_add(4)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let bytes = data
                    .get(offset..end)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let arr: [u8; 4] = bytes
                    .try_into()
                    .map_err(|_| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                offset = end;
                RawVdfValue::Fixed4(kind, arr)
            }
            5 => {
                let (units, after) = read_raw_utf16le(data, offset)?;
                offset = after;
                RawVdfValue::Utf16String(units)
            }
            7 => {
                let end = offset
                    .checked_add(8)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let bytes = data
                    .get(offset..end)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let arr: [u8; 8] = bytes
                    .try_into()
                    .map_err(|_| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                offset = end;
                RawVdfValue::UInt64(u64::from_le_bytes(arr))
            }
            other => {
                return Err(DomainError::Validation(format!(
                    "Tipo VDF binário desconhecido: {other}."
                )));
            }
        };

        entries.push((key, value));
    }

    Err(DomainError::Validation(
        "Objeto VDF binário sem terminador.".into(),
    ))
}

pub fn parse_raw_binary_vdf(data: &[u8]) -> AppResult<(String, RawVdfValue)> {
    if (data.len() as u64) > MAX_VDF_FILE_BYTES {
        return Err(DomainError::Validation(
            "Arquivo shortcuts.vdf excede o limite de 16 MiB.".into(),
        ));
    }
    if data.first().copied() != Some(0) {
        return Err(DomainError::Validation(
            "Cabeçalho shortcuts.vdf inválido.".into(),
        ));
    }
    let (root_key, offset) = read_cstring(data, 1)?;
    let (root_value, _) = parse_raw_object(data, offset, 0)?;
    Ok((root_key, root_value))
}

fn write_cstring(buf: &mut Vec<u8>, s: &str) {
    buf.extend_from_slice(s.as_bytes());
    buf.push(0);
}

fn serialize_raw_object(buf: &mut Vec<u8>, entries: &[(String, RawVdfValue)]) {
    for (key, value) in entries {
        match value {
            RawVdfValue::Object(children) => {
                buf.push(0);
                write_cstring(buf, key);
                serialize_raw_object(buf, children);
            }
            RawVdfValue::String(s) => {
                buf.push(1);
                write_cstring(buf, key);
                write_cstring(buf, s);
            }
            RawVdfValue::Fixed4(tag, bytes) => {
                buf.push(*tag);
                write_cstring(buf, key);
                buf.extend_from_slice(bytes);
            }
            RawVdfValue::Utf16String(units) => {
                buf.push(5);
                write_cstring(buf, key);
                for unit in units {
                    buf.extend_from_slice(&unit.to_le_bytes());
                }
                buf.extend_from_slice(&[0, 0]);
            }
            RawVdfValue::UInt64(val) => {
                buf.push(7);
                write_cstring(buf, key);
                buf.extend_from_slice(&val.to_le_bytes());
            }
        }
    }
    buf.push(8);
}

pub fn serialize_raw_binary_vdf(root_key: &str, root_value: &RawVdfValue) -> AppResult<Vec<u8>> {
    let Some(entries) = root_value.as_object() else {
        return Err(DomainError::Validation(
            "Raiz VDF binária precisa ser um objeto.".into(),
        ));
    };
    let mut buf = Vec::new();
    buf.push(0);
    write_cstring(&mut buf, root_key);
    serialize_raw_object(&mut buf, entries);
    // Steam binary VDF files terminate the root document with an extra 0x08 byte
    // (an empty shortcuts.vdf is `\x00shortcuts\x00\x08\x08`).
    buf.push(8);
    Ok(buf)
}

fn strip_steam_compat_data_path_tokens(input: &str, escaped_quotes: bool) -> String {
    let marker = "STEAM_COMPAT_DATA_PATH=";
    let mut out = String::with_capacity(input.len());
    let mut rest = input;

    while let Some(pos) = rest.find(marker) {
        out.push_str(&rest[..pos]);
        let after = &rest[pos + marker.len()..];
        let consumed = if escaped_quotes && after.starts_with("\\\"") {
            let inner = &after[2..];
            if let Some(end_rel) = inner.find("\\\"") {
                2 + end_rel + 2
            } else {
                after.len()
            }
        } else if let Some(after_q) = after.strip_prefix('"') {
            let bytes = after_q.as_bytes();
            let mut i = 0usize;
            while i < bytes.len() {
                if bytes[i] == b'\\' && i + 1 < bytes.len() {
                    i += 2;
                    continue;
                }
                if bytes[i] == b'"' {
                    i += 1;
                    break;
                }
                i += 1;
            }
            1 + i
        } else if let Some(after_q) = after.strip_prefix('\'') {
            if let Some(end_rel) = after_q.find('\'') {
                1 + end_rel + 1
            } else {
                after.len()
            }
        } else {
            after
                .find(char::is_whitespace)
                .unwrap_or(after.len())
        };
        rest = after[consumed..].trim_start();
    }

    out.push_str(rest);
    out.trim().to_string()
}

/// Insere, atualiza ou remove `STEAM_COMPAT_DATA_PATH="..."` preservando flags e o wrapper MemCard.
pub fn upsert_steam_compat_data_path(
    launch_options: &str,
    compat_data_path: Option<&str>,
    escaped_quotes: bool,
) -> String {
    let cleaned = strip_steam_compat_data_path_tokens(launch_options, escaped_quotes);
    let cleaned_norm = cleaned.trim().to_string();

    let Some(raw_path) = compat_data_path.map(str::trim).filter(|s| !s.is_empty()) else {
        if cleaned_norm == "%command%" {
            return String::new();
        }
        return cleaned_norm;
    };

    let assignment = if escaped_quotes {
        let escaped = raw_path.replace('\\', "\\\\").replace('"', "\\\"");
        format!("STEAM_COMPAT_DATA_PATH=\\\"{escaped}\\\"")
    } else {
        let escaped = raw_path.replace('"', "\\\"");
        format!("STEAM_COMPAT_DATA_PATH=\"{escaped}\"")
    };

    if cleaned_norm.is_empty() {
        format!("{assignment} %command%")
    } else if cleaned_norm.contains("%command%") {
        format!("{assignment} {cleaned_norm}")
    } else {
        format!("{assignment} {cleaned_norm} %command%")
    }
}

fn raw_extract_app_id(value: &RawVdfValue) -> Option<(String, String)> {
    match value {
        RawVdfValue::Fixed4(_, bytes) => {
            let raw = i32::from_le_bytes(*bytes);
            let unsigned = (raw as i64) as u32;
            if unsigned == 0 {
                return None;
            }
            Some((unsigned.to_string(), raw.to_string()))
        }
        RawVdfValue::UInt64(raw) => {
            let unsigned = (*raw & 0xFFFF_FFFF) as u32;
            if unsigned == 0 {
                return None;
            }
            Some((unsigned.to_string(), raw.to_string()))
        }
        RawVdfValue::String(s) => {
            let trimmed = s.trim();
            let parsed = trimmed.parse::<i64>().ok()?;
            let unsigned = (parsed & 0xFFFF_FFFF) as u32;
            if unsigned == 0 {
                return None;
            }
            Some((unsigned.to_string(), parsed.to_string()))
        }
        _ => None,
    }
}

/// Calcula o CRC32 IEEE padrão (polinômio refletido `0xEDB88320`) sem dependências externas.
pub fn crc32_ieee(bytes: &[u8]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for &b in bytes {
        crc ^= u32::from(b);
        for _ in 0..8 {
            if (crc & 1) != 0 {
                crc = (crc >> 1) ^ 0xEDB8_8320;
            } else {
                crc >>= 1;
            }
        }
    }
    !crc
}

/// Calcula o AppID determinístico de 32 bits usado pela Steam para atalhos não-Steam:
/// `crc32(format!("{quoted_exe}{app_name}")) | 0x80000000`.
pub fn compute_steam_shortcut_app_id(quoted_exe: &str, app_name: &str) -> u32 {
    let exe_clean = quoted_exe.trim();
    let wrapped_exe = if exe_clean.starts_with('"') && exe_clean.ends_with('"') {
        exe_clean.to_string()
    } else {
        format!("\"{}\"", exe_clean.trim_matches('"'))
    };
    let key = format!("{wrapped_exe}{app_name}");
    crc32_ieee(key.as_bytes()) | 0x8000_0000
}

#[derive(Debug, Clone)]
pub struct ShortcutUpsertSpec {
    pub app_id: u32,
    pub app_name: String,
    pub exe: String,
    pub start_dir: String,
    pub icon: String,
    pub launch_options: String,
    pub tags: Vec<String>,
}

fn quote_vdf_path(raw: &str) -> String {
    let trimmed = raw.trim().trim_matches('"');
    format!("\"{trimmed}\"")
}

fn build_shortcut_raw_object(spec: &ShortcutUpsertSpec) -> RawVdfValue {
    let tag_entries: Vec<(String, RawVdfValue)> = spec
        .tags
        .iter()
        .enumerate()
        .map(|(i, t)| (i.to_string(), RawVdfValue::String(t.clone())))
        .collect();
    RawVdfValue::Object(vec![
        (
            "appid".to_string(),
            RawVdfValue::Fixed4(2, (spec.app_id as i32).to_le_bytes()),
        ),
        ("AppName".to_string(), RawVdfValue::String(spec.app_name.clone())),
        ("Exe".to_string(), RawVdfValue::String(quote_vdf_path(&spec.exe))),
        (
            "StartDir".to_string(),
            RawVdfValue::String(quote_vdf_path(&spec.start_dir)),
        ),
        ("icon".to_string(), RawVdfValue::String(spec.icon.clone())),
        ("ShortcutPath".to_string(), RawVdfValue::String(String::new())),
        (
            "LaunchOptions".to_string(),
            RawVdfValue::String(spec.launch_options.clone()),
        ),
        ("IsHidden".to_string(), RawVdfValue::Fixed4(2, 0i32.to_le_bytes())),
        (
            "AllowDesktopConfig".to_string(),
            RawVdfValue::Fixed4(2, 1i32.to_le_bytes()),
        ),
        (
            "AllowOverlay".to_string(),
            RawVdfValue::Fixed4(2, 1i32.to_le_bytes()),
        ),
        ("OpenVR".to_string(), RawVdfValue::Fixed4(2, 0i32.to_le_bytes())),
        ("Devkit".to_string(), RawVdfValue::Fixed4(2, 0i32.to_le_bytes())),
        ("DevkitGameID".to_string(), RawVdfValue::String(String::new())),
        (
            "DevkitOverrideAppID".to_string(),
            RawVdfValue::Fixed4(2, 0i32.to_le_bytes()),
        ),
        (
            "LastPlayTime".to_string(),
            RawVdfValue::Fixed4(2, 0i32.to_le_bytes()),
        ),
        ("FlatpakAppID".to_string(), RawVdfValue::String(String::new())),
        ("tags".to_string(), RawVdfValue::Object(tag_entries)),
    ])
}

/// Insere ou atualiza um atalho em `shortcuts.vdf` preservando todos os atalhos existentes e campos extras.
/// Cria o arquivo se não existir e gera backup `.memcard.bak` antes da primeira escrita.
pub fn upsert_shortcut_in_vdf(path: &Path, spec: &ShortcutUpsertSpec) -> AppResult<bool> {
    let (root_key, mut root_val) = if path.is_file() {
        let data = std::fs::read(path).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao ler {}: {err}", path.display()))
        })?;
        if data.is_empty() {
            ("shortcuts".to_string(), RawVdfValue::Object(Vec::new()))
        } else {
            parse_raw_binary_vdf(&data)?
        }
    } else {
        ("shortcuts".to_string(), RawVdfValue::Object(Vec::new()))
    };

    if !root_key.eq_ignore_ascii_case("shortcuts") {
        return Err(DomainError::Validation(
            "Estrutura shortcuts.vdf inesperada.".into(),
        ));
    }
    let Some(items) = root_val.as_object_mut() else {
        return Err(DomainError::Validation(
            "Objeto raiz shortcuts.vdf inválido.".into(),
        ));
    };

    let want_id = spec.app_id.to_string();
    let mut matched_idx = items.iter().position(|(_, item)| {
        if let Some(app_val) = item.get_ci("appid") {
            if let Some((unsigned, _)) = raw_extract_app_id(app_val) {
                if unsigned == want_id {
                    return true;
                }
            }
        }
        false
    });

    if matched_idx.is_none() {
        let want_exe = spec.exe.trim().trim_matches('"').trim().replace('\\', "/").to_ascii_lowercase();
        let exe_base = Path::new(&want_exe).file_name().and_then(|s| s.to_str()).unwrap_or("");
        let is_generic_exe = matches!(
            exe_base,
            "" | "flatpak" | "retroarch" | "sh" | "bash" | "python3" | "env" | "memcard-pc-sync" | "memcard-switch-sync"
        );
        let want_canon = crate::domain::game_name::canonical_game_key(&spec.app_name);
        if !is_generic_exe && !want_canon.is_empty() {
            matched_idx = items.iter().position(|(_, item)| {
                let item_exe = item
                    .get_ci("exe")
                    .and_then(RawVdfValue::as_str)
                    .map(|s| s.trim().trim_matches('"').trim().replace('\\', "/").to_ascii_lowercase())
                    .unwrap_or_default();
                let item_name = item
                    .get_ci("appname")
                    .and_then(RawVdfValue::as_str)
                    .unwrap_or("");
                item_exe == want_exe
                    && crate::domain::game_name::canonical_game_key(item_name) == want_canon
            });
        }
    }

    if let Some(idx) = matched_idx {
        let (_, target) = &mut items[idx];
        let mut changed = false;
        if let Some(entries) = target.as_object_mut() {
            let new_id_bytes = spec.app_id.to_le_bytes();
            if let Some((_, existing_id)) = entries
                .iter_mut()
                .find(|(k, _)| k.eq_ignore_ascii_case("appid"))
            {
                let next_id = RawVdfValue::Fixed4(2, new_id_bytes);
                if *existing_id != next_id {
                    *existing_id = next_id;
                    changed = true;
                }
            } else {
                entries.push(("appid".to_string(), RawVdfValue::Fixed4(2, new_id_bytes)));
                changed = true;
            }
        }
        changed |= target.set_ci_string("AppName", spec.app_name.clone());
        changed |= target.set_ci_string("Exe", quote_vdf_path(&spec.exe));
        changed |= target.set_ci_string("StartDir", quote_vdf_path(&spec.start_dir));
        if !spec.icon.trim().is_empty() {
            changed |= target.set_ci_string("icon", spec.icon.clone());
        }
        changed |= target.set_ci_string("LaunchOptions", spec.launch_options.clone());
        if !changed {
            return Ok(false);
        }
    } else {
        let next_idx = items
            .iter()
            .filter_map(|(k, _)| k.parse::<usize>().ok())
            .max()
            .map(|m| m + 1)
            .unwrap_or(items.len());
        items.push((next_idx.to_string(), build_shortcut_raw_object(spec)));
    }

    if path.is_file() {
        let backup = path.with_file_name("shortcuts.vdf.memcard.bak");
        if !backup.exists() {
            let _ = std::fs::copy(path, &backup);
        }
    }
    let serialized = serialize_raw_binary_vdf(&root_key, &root_val)?;
    write_file_atomic(path, &serialized, Some(0o644))?;
    Ok(true)
}

/// Remove um atalho de `shortcuts.vdf` pelo AppID de 32 bits, reindexando chaves numéricas.
pub fn remove_shortcut_from_vdf(path: &Path, app_id: &str) -> AppResult<bool> {
    if !path.is_file() {
        return Ok(false);
    }
    let want_id = app_id.trim();
    if want_id.is_empty() {
        return Ok(false);
    }
    let data = std::fs::read(path).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler {}: {err}", path.display()))
    })?;
    let (root_key, mut root_val) = parse_raw_binary_vdf(&data)?;
    let Some(items) = root_val.as_object_mut() else {
        return Ok(false);
    };
    let before = items.len();
    items.retain(|(_, item)| {
        if let Some(app_val) = item.get_ci("appid") {
            if let Some((unsigned, raw)) = raw_extract_app_id(app_val) {
                if unsigned == want_id || raw == want_id {
                    return false;
                }
            }
        }
        true
    });
    if items.len() == before {
        return Ok(false);
    }
    for (idx, (k, _)) in items.iter_mut().enumerate() {
        *k = idx.to_string();
    }
    let backup = path.with_file_name("shortcuts.vdf.memcard.bak");
    if !backup.exists() {
        let _ = std::fs::copy(path, &backup);
    }
    let serialized = serialize_raw_binary_vdf(&root_key, &root_val)?;
    write_file_atomic(path, &serialized, Some(0o644))?;
    Ok(true)
}

/// Remove atalhos duplicados com o mesmo nome canônico em `shortcuts.vdf` de forma conservadora:
/// só remove entradas perdedoras com executável inexistente, nome com ruído de release ou mesmo executável da vencedora.
pub fn deduplicate_shortcuts_in_vdf(path: &Path) -> AppResult<Vec<String>> {
    if !path.is_file() {
        return Ok(Vec::new());
    }
    let data = std::fs::read(path).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler {}: {err}", path.display()))
    })?;
    if data.is_empty() {
        return Ok(Vec::new());
    }
    let (root_key, mut root_val) = parse_raw_binary_vdf(&data)?;
    if !root_key.eq_ignore_ascii_case("shortcuts") {
        return Ok(Vec::new());
    }
    let Some(items) = root_val.as_object_mut() else {
        return Ok(Vec::new());
    };
    if items.len() <= 1 {
        return Ok(Vec::new());
    }

    let mut groups: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (idx, (_, item)) in items.iter().enumerate() {
        let name = item
            .get_ci("appname")
            .and_then(RawVdfValue::as_str)
            .unwrap_or("");
        let canon = crate::domain::game_name::canonical_game_key(name);
        if !canon.is_empty() {
            groups.entry(canon).or_default().push(idx);
        }
    }

    let score_item = |idx: usize| -> (i64, std::cmp::Reverse<usize>) {
        let (_, item) = &items[idx];
        let name = item
            .get_ci("appname")
            .and_then(RawVdfValue::as_str)
            .unwrap_or("");
        let exe_raw = item
            .get_ci("exe")
            .and_then(RawVdfValue::as_str)
            .unwrap_or("")
            .trim()
            .trim_matches('"')
            .trim();
        let lo = item
            .get_ci("LaunchOptions")
            .and_then(RawVdfValue::as_str)
            .unwrap_or("");
        let icon = item
            .get_ci("icon")
            .and_then(RawVdfValue::as_str)
            .unwrap_or("")
            .trim();

        let mut score = 0i64;
        if !exe_raw.is_empty() && Path::new(exe_raw).is_file() {
            score += 2000;
        }
        if !name.trim().is_empty() && !crate::domain::game_name::has_release_noise(name) {
            score += 1000;
        }
        if lo.contains("memcard-pc-sync") {
            score += 100;
        }
        if !icon.is_empty() && Path::new(icon).is_file() {
            score += 50;
        }
        (score, std::cmp::Reverse(idx))
    };

    let norm_exe = |raw: &str| -> String {
        raw.trim()
            .trim_matches('"')
            .trim()
            .replace('\\', "/")
            .to_ascii_lowercase()
    };

    let mut remove_indices = std::collections::BTreeSet::new();
    let mut removed_app_ids = Vec::new();
    for (_canon, mut idxs) in groups {
        if idxs.len() <= 1 {
            continue;
        }
        idxs.sort_by(|&a, &b| score_item(b).cmp(&score_item(a)));
        let winner_exe = items[idxs[0]]
            .1
            .get_ci("exe")
            .and_then(RawVdfValue::as_str)
            .map(norm_exe)
            .unwrap_or_default();
        for &loser_idx in &idxs[1..] {
            let (_, loser) = &items[loser_idx];
            let loser_name = loser
                .get_ci("appname")
                .and_then(RawVdfValue::as_str)
                .unwrap_or("");
            let loser_exe_clean = loser
                .get_ci("exe")
                .and_then(RawVdfValue::as_str)
                .unwrap_or("")
                .trim()
                .trim_matches('"')
                .trim();
            let loser_exe_norm = norm_exe(loser_exe_clean);
            let exe_exists = !loser_exe_clean.is_empty() && Path::new(loser_exe_clean).is_file();
            let noisy = crate::domain::game_name::has_release_noise(loser_name);
            let same_exe = !winner_exe.is_empty() && loser_exe_norm == winner_exe;

            if !exe_exists || noisy || same_exe {
                remove_indices.insert(loser_idx);
                if let Some(app_val) = loser.get_ci("appid") {
                    if let Some((unsigned, _)) = raw_extract_app_id(app_val) {
                        removed_app_ids.push(unsigned);
                    }
                }
            }
        }
    }

    if remove_indices.is_empty() {
        return Ok(Vec::new());
    }

    let mut kept = Vec::with_capacity(items.len() - remove_indices.len());
    for (idx, entry) in items.drain(..).enumerate() {
        if !remove_indices.contains(&idx) {
            kept.push(entry);
        }
    }
    for (new_idx, (k, _)) in kept.iter_mut().enumerate() {
        *k = new_idx.to_string();
    }
    *items = kept;

    let backup = path.with_file_name("shortcuts.vdf.memcard.bak");
    if !backup.exists() {
        let _ = std::fs::copy(path, &backup);
    }
    let serialized = serialize_raw_binary_vdf(&root_key, &root_val)?;
    write_file_atomic(path, &serialized, Some(0o644))?;
    Ok(removed_app_ids)
}

/// Atualiza o campo `icon` de um atalho em `shortcuts.vdf` de forma lossless e atômica.
pub fn update_shortcut_icon_in_vdf(
    path: &Path,
    target_app_id: &str,
    icon_path: &str,
) -> AppResult<bool> {
    if !path.is_file() {
        return Ok(false);
    }
    let want_id = target_app_id.trim();
    let new_icon = icon_path.trim();
    if want_id.is_empty() || new_icon.is_empty() {
        return Ok(false);
    }
    let data = std::fs::read(path).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler {}: {err}", path.display()))
    })?;
    let (root_key, mut root_val) = parse_raw_binary_vdf(&data)?;
    if !root_key.eq_ignore_ascii_case("shortcuts") {
        return Err(DomainError::Validation(
            "Estrutura shortcuts.vdf inesperada.".into(),
        ));
    }
    let Some(items) = root_val.as_object_mut() else {
        return Err(DomainError::Validation(
            "Objeto raiz shortcuts.vdf inválido.".into(),
        ));
    };

    let matched_idx = items.iter().position(|(_, item)| {
        if let Some(app_val) = item.get_ci("appid") {
            if let Some((unsigned, raw)) = raw_extract_app_id(app_val) {
                if unsigned == want_id || raw == want_id {
                    return true;
                }
            }
        }
        false
    });

    let Some(idx) = matched_idx else {
        return Ok(false);
    };

    let (_, target_item) = &mut items[idx];
    if !target_item.set_ci_string("icon", new_icon.to_string()) {
        return Ok(false);
    }

    let backup = path.with_file_name("shortcuts.vdf.memcard.bak");
    if !backup.exists() {
        let _ = std::fs::copy(path, &backup);
    }
    let serialized = serialize_raw_binary_vdf(&root_key, &root_val)?;
    write_file_atomic(path, &serialized, Some(0o644))?;
    Ok(true)
}

/// Atualiza `LaunchOptions` de um atalho em `shortcuts.vdf` de forma lossless e atômica.
pub fn update_shortcut_compat_data_path(
    path: &Path,
    target_app_id: Option<&str>,
    target_game_name: Option<&str>,
    compat_data_path: Option<&str>,
) -> AppResult<bool> {
    if !path.is_file() {
        return Ok(false);
    }
    let data = std::fs::read(path).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler {}: {err}", path.display()))
    })?;
    let (root_key, mut root_val) = parse_raw_binary_vdf(&data)?;
    if !root_key.eq_ignore_ascii_case("shortcuts") {
        return Err(DomainError::Validation(
            "Estrutura shortcuts.vdf inesperada.".into(),
        ));
    }
    let Some(items) = root_val.as_object_mut() else {
        return Err(DomainError::Validation(
            "Objeto raiz shortcuts.vdf inválido.".into(),
        ));
    };

    let want_id = target_app_id.map(str::trim).filter(|s| !s.is_empty());
    let want_name = target_game_name.map(str::trim).filter(|s| !s.is_empty());

    let mut matched_idx: Option<usize> = None;
    if let Some(id) = want_id {
        for (idx, (_, item)) in items.iter().enumerate() {
            if let Some(app_val) = item.get_ci("appid") {
                if let Some((unsigned, raw)) = raw_extract_app_id(app_val) {
                    if unsigned == id || raw == id {
                        matched_idx = Some(idx);
                        break;
                    }
                }
            }
        }
    }
    if matched_idx.is_none() {
        if let Some(name) = want_name {
            for (idx, (_, item)) in items.iter().enumerate() {
                if let Some(app_name) = item.get_ci("appname").and_then(RawVdfValue::as_str) {
                    if app_name.trim().eq_ignore_ascii_case(name) {
                        matched_idx = Some(idx);
                        break;
                    }
                }
            }
        }
    }

    let Some(idx) = matched_idx else {
        return Ok(false);
    };

    let (_, target_item) = &mut items[idx];
    let existing = target_item
        .get_ci("LaunchOptions")
        .and_then(RawVdfValue::as_str)
        .unwrap_or("")
        .to_string();
    let updated_lo = upsert_steam_compat_data_path(&existing, compat_data_path, false);
    if !target_item.set_ci_string("LaunchOptions", updated_lo) {
        return Ok(false);
    }

    let backup = path.with_file_name("shortcuts.vdf.memcard.bak");
    if !backup.exists() {
        let _ = std::fs::copy(path, &backup);
    }
    let serialized = serialize_raw_binary_vdf(&root_key, &root_val)?;
    write_file_atomic(path, &serialized, Some(0o644))?;
    Ok(true)
}

fn read_cstring(data: &[u8], offset: usize) -> AppResult<(String, usize)> {
    let slice = data
        .get(offset..)
        .ok_or_else(|| DomainError::Validation("Offset fora dos limites em VDF binária.".into()))?;
    let rel_end = slice
        .iter()
        .position(|&b| b == 0)
        .ok_or_else(|| DomainError::Validation("String VDF binária sem terminador.".into()))?;
    let text = String::from_utf8_lossy(&slice[..rel_end]).into_owned();
    let next = offset
        .checked_add(rel_end)
        .and_then(|v| v.checked_add(1))
        .ok_or_else(|| DomainError::Validation("Overflow de offset em VDF binária.".into()))?;
    Ok((text, next))
}

fn read_utf16le_cstring(data: &[u8], offset: usize) -> AppResult<(String, usize)> {
    let mut end = offset;
    while let Some(pair) = data.get(end..end.saturating_add(2)) {
        if pair.len() < 2 {
            break;
        }
        if pair == [0, 0] {
            let mut units = Vec::with_capacity((end - offset) / 2);
            let mut pos = offset;
            while pos + 1 < end {
                units.push(u16::from_le_bytes([data[pos], data[pos + 1]]));
                pos += 2;
            }
            let next = end.checked_add(2).ok_or_else(|| {
                DomainError::Validation("Overflow de offset em VDF binária.".into())
            })?;
            return Ok((String::from_utf16_lossy(&units), next));
        }
        end = end
            .checked_add(2)
            .ok_or_else(|| DomainError::Validation("Overflow de offset em VDF binária.".into()))?;
    }
    Err(DomainError::Validation(
        "String UTF-16 VDF binária sem terminador.".into(),
    ))
}

fn parse_object(data: &[u8], mut offset: usize, depth: usize) -> AppResult<(VdfValue, usize)> {
    if depth > MAX_VDF_DEPTH {
        return Err(DomainError::Validation(
            "Profundidade excessiva em shortcuts.vdf.".into(),
        ));
    }

    let mut values = BTreeMap::new();
    while offset < data.len() {
        let kind = data[offset];
        offset += 1;
        if kind == 8 {
            return Ok((VdfValue::Object(values), offset));
        }

        let (key, next_offset) = read_cstring(data, offset)?;
        offset = next_offset;

        let value = match kind {
            0 => {
                let (obj, after) = parse_object(data, offset, depth + 1)?;
                offset = after;
                obj
            }
            1 => {
                let (text, after) = read_cstring(data, offset)?;
                offset = after;
                VdfValue::String(text)
            }
            2 | 3 | 4 | 6 => {
                let end = offset
                    .checked_add(4)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let bytes = data
                    .get(offset..end)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let arr: [u8; 4] = bytes
                    .try_into()
                    .map_err(|_| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                offset = end;
                VdfValue::Int32(i32::from_le_bytes(arr))
            }
            5 => {
                let (text, after) = read_utf16le_cstring(data, offset)?;
                offset = after;
                VdfValue::String(text)
            }
            7 => {
                let end = offset
                    .checked_add(8)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let bytes = data
                    .get(offset..end)
                    .ok_or_else(|| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                let arr: [u8; 8] = bytes
                    .try_into()
                    .map_err(|_| DomainError::Validation("Valor VDF binário truncado.".into()))?;
                offset = end;
                VdfValue::UInt64(u64::from_le_bytes(arr))
            }
            other => {
                return Err(DomainError::Validation(format!(
                    "Tipo VDF binário desconhecido: {other}."
                )));
            }
        };

        values.insert(key, value);
    }

    Err(DomainError::Validation(
        "Objeto VDF binário sem terminador.".into(),
    ))
}

/// Faz o parse de um buffer VDF binário do Steam (`shortcuts.vdf`).
pub fn parse_binary_vdf(data: &[u8]) -> AppResult<VdfValue> {
    if (data.len() as u64) > MAX_VDF_FILE_BYTES {
        return Err(DomainError::Validation(
            "Arquivo shortcuts.vdf excede o limite de 16 MiB.".into(),
        ));
    }
    if data.first().copied() != Some(0) {
        return Err(DomainError::Validation(
            "Cabeçalho shortcuts.vdf inválido.".into(),
        ));
    }
    let (root_key, offset) = read_cstring(data, 1)?;
    let (root_value, _) = parse_object(data, offset, 0)?;
    let mut top = BTreeMap::new();
    top.insert(root_key, root_value);
    Ok(VdfValue::Object(top))
}

fn extract_app_id(value: &VdfValue) -> Option<(String, String)> {
    match value {
        VdfValue::Int32(raw) => {
            let unsigned = (*raw as i64) as u32;
            if unsigned == 0 {
                return None;
            }
            Some((unsigned.to_string(), raw.to_string()))
        }
        VdfValue::UInt64(raw) => {
            let unsigned = (*raw & 0xFFFF_FFFF) as u32;
            if unsigned == 0 {
                return None;
            }
            Some((unsigned.to_string(), raw.to_string()))
        }
        VdfValue::String(s) => {
            let trimmed = s.trim();
            let parsed = trimmed.parse::<i64>().ok()?;
            let unsigned = (parsed & 0xFFFF_FFFF) as u32;
            if unsigned == 0 {
                return None;
            }
            Some((unsigned.to_string(), parsed.to_string()))
        }
        VdfValue::Object(_) => None,
    }
}

/// Lê e interpreta um arquivo `shortcuts.vdf` do Steam com limites rígidos de tamanho e profundidade.
pub fn parse_shortcuts_file(path: &Path) -> AppResult<Vec<ShortcutEntry>> {
    let meta = std::fs::metadata(path).map_err(|err| match err.kind() {
        std::io::ErrorKind::NotFound => DomainError::NotFound(format!(
            "Arquivo shortcuts.vdf não encontrado: {}",
            path.display()
        )),
        std::io::ErrorKind::PermissionDenied => DomainError::PermissionDenied(format!(
            "Permissão negada ao ler shortcuts.vdf: {}",
            path.display()
        )),
        _ => DomainError::Unexpected(format!("Falha ao inspecionar {}: {err}", path.display())),
    })?;

    if meta.len() > MAX_VDF_FILE_BYTES {
        return Err(DomainError::Validation(format!(
            "Arquivo shortcuts.vdf excede o limite de 16 MiB: {}",
            path.display()
        )));
    }

    let file = File::open(path).map_err(|err| match err.kind() {
        std::io::ErrorKind::PermissionDenied => DomainError::PermissionDenied(format!(
            "Permissão negada ao abrir shortcuts.vdf: {}",
            path.display()
        )),
        _ => DomainError::Unexpected(format!("Falha ao abrir {}: {err}", path.display())),
    })?;

    let mut data = Vec::with_capacity(meta.len().min(MAX_VDF_FILE_BYTES) as usize);
    file.take(MAX_VDF_FILE_BYTES + 1)
        .read_to_end(&mut data)
        .map_err(|err| {
            DomainError::Unexpected(format!("Falha ao ler {}: {err}", path.display()))
        })?;

    if (data.len() as u64) > MAX_VDF_FILE_BYTES {
        return Err(DomainError::Validation(format!(
            "Arquivo shortcuts.vdf excede o limite de 16 MiB: {}",
            path.display()
        )));
    }

    parse_shortcuts_bytes(&data)
}

pub(crate) fn parse_shortcuts_bytes(data: &[u8]) -> AppResult<Vec<ShortcutEntry>> {
    let root = parse_binary_vdf(data)?;
    let Some(shortcuts) = root.get_ci("shortcuts").and_then(VdfValue::as_object) else {
        return Err(DomainError::Validation(
            "Estrutura shortcuts.vdf inesperada.".into(),
        ));
    };

    let mut entries = Vec::new();
    for item in shortcuts.values() {
        if item.as_object().is_none() {
            continue;
        }
        let name = item
            .get_ci("appname")
            .and_then(VdfValue::as_str)
            .map(str::trim)
            .unwrap_or_default();
        if name.is_empty() {
            continue;
        }
        let Some((app_id, raw_app_id)) = item.get_ci("appid").and_then(extract_app_id) else {
            continue;
        };
        let icon = item
            .get_ci("icon")
            .and_then(VdfValue::as_str)
            .map(str::trim)
            .unwrap_or_default()
            .to_string();
        let launch_options = item
            .get_ci("LaunchOptions")
            .and_then(VdfValue::as_str)
            .unwrap_or_default()
            .to_string();
        let exe = item
            .get_ci("exe")
            .and_then(VdfValue::as_str)
            .map(|s| s.trim().trim_matches('"').to_string())
            .unwrap_or_default();
        let start_dir = item
            .get_ci("StartDir")
            .and_then(VdfValue::as_str)
            .map(|s| s.trim().trim_matches('"').to_string())
            .unwrap_or_default();

        entries.push(ShortcutEntry {
            app_id,
            raw_app_id,
            name: name.to_string(),
            icon,
            launch_options,
            exe,
            start_dir,
        });
    }

    Ok(entries)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::domain::errors::ErrorCode;

    fn push_cstring(buf: &mut Vec<u8>, s: &str) {
        buf.extend_from_slice(s.as_bytes());
        buf.push(0);
    }

    fn build_valid_shortcuts_fixture() -> Vec<u8> {
        let mut buf = Vec::new();
        buf.push(0);
        push_cstring(&mut buf, "shortcuts");

        // Entry "0"
        buf.push(0);
        push_cstring(&mut buf, "0");

        buf.push(2); // Int32
        push_cstring(&mut buf, "appid");
        buf.extend_from_slice(&(-12345678i32).to_le_bytes());

        buf.push(1); // CString
        push_cstring(&mut buf, "appname");
        push_cstring(&mut buf, "Hades II");

        buf.push(1); // CString
        push_cstring(&mut buf, "icon");
        push_cstring(&mut buf, "/tmp/hades.png");

        buf.push(7); // UInt64
        push_cstring(&mut buf, "extra64");
        buf.extend_from_slice(&42u64.to_le_bytes());

        buf.push(5); // UTF-16LE string
        push_cstring(&mut buf, "wide");
        for unit in "OK".encode_utf16() {
            buf.extend_from_slice(&unit.to_le_bytes());
        }
        buf.extend_from_slice(&[0, 0]);

        buf.push(8); // end entry "0"
        buf.push(8); // end shortcuts
        buf.push(8); // end root
        buf
    }

    #[test]
    fn parses_valid_binary_shortcuts_vdf() {
        let data = build_valid_shortcuts_fixture();
        let parsed = parse_binary_vdf(&data).expect("valid vdf should parse");
        let wide = parsed
            .get_ci("shortcuts")
            .and_then(|s| s.get_ci("0"))
            .and_then(|e| e.get_ci("wide"))
            .and_then(VdfValue::as_str);
        assert_eq!(wide, Some("OK"));

        let extra64 = parsed
            .get_ci("shortcuts")
            .and_then(|s| s.get_ci("0"))
            .and_then(|e| e.get_ci("extra64"));
        assert_eq!(extra64, Some(&VdfValue::UInt64(42)));

        let entries = parse_shortcuts_bytes(&data).expect("shortcuts entries should parse");
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].name, "Hades II");
        assert_eq!(entries[0].raw_app_id, "-12345678");
        assert_eq!(
            entries[0].app_id,
            ((-12345678i32 as i64) as u32).to_string()
        );
        assert_eq!(entries[0].icon, "/tmp/hades.png");
    }

    #[test]
    fn parses_shortcuts_file_from_disk() {
        let dir = tempfile::tempdir().expect("tempdir");
        let path = dir.path().join("shortcuts.vdf");
        std::fs::write(&path, build_valid_shortcuts_fixture()).expect("write fixture");

        let entries = parse_shortcuts_file(&path).expect("file should parse");
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].name, "Hades II");
    }

    #[test]
    fn rejects_truncated_input() {
        let data = build_valid_shortcuts_fixture();
        // data ends with entry 0x08, shortcuts 0x08, and root 0x08; removing only the final
        // root 0x08 is tolerated so legacy/broken files can be healed on reserialization.
        for len in [0usize, 1, 5, 16, data.len() - 2] {
            let err = parse_binary_vdf(&data[..len]).expect_err("truncated vdf must fail");
            assert_eq!(err.code(), ErrorCode::ValidationError);
        }
    }

    #[test]
    fn rejects_excessive_nesting_depth() {
        let mut buf = Vec::new();
        buf.push(0);
        push_cstring(&mut buf, "shortcuts");
        for i in 0..=MAX_VDF_DEPTH + 1 {
            buf.push(0);
            push_cstring(&mut buf, &format!("n{i}"));
        }
        for _ in 0..=MAX_VDF_DEPTH + 2 {
            buf.push(8);
        }

        let err = parse_binary_vdf(&buf).expect_err("deep vdf must fail");
        assert_eq!(err.code(), ErrorCode::ValidationError);
        assert!(err.to_string().contains("Profundidade"));
    }

    #[test]
    fn raw_binary_vdf_roundtrips_losslessly() {
        let data = build_valid_shortcuts_fixture();
        let (root_key, root_val) = parse_raw_binary_vdf(&data).expect("raw parse");
        let reencoded = serialize_raw_binary_vdf(&root_key, &root_val).expect("serialize");
        assert_eq!(data, reencoded);
    }

    #[test]
    fn upsert_compat_data_path_preserves_flags_and_wrapper() {
        let wrapper = r#"MANGOHUD=1 "/home/u/.local/bin/memcard-pc-sync" --game "My Game" --wrap -- %command%"#;
        let inserted = upsert_steam_compat_data_path(wrapper, Some("/mnt/ssd/My Prefix/pfx"), false);
        assert_eq!(
            inserted,
            r#"STEAM_COMPAT_DATA_PATH="/mnt/ssd/My Prefix/pfx" MANGOHUD=1 "/home/u/.local/bin/memcard-pc-sync" --game "My Game" --wrap -- %command%"#
        );

        let replaced = upsert_steam_compat_data_path(&inserted, Some("/mnt/other/pfx"), false);
        assert_eq!(
            replaced,
            r#"STEAM_COMPAT_DATA_PATH="/mnt/other/pfx" MANGOHUD=1 "/home/u/.local/bin/memcard-pc-sync" --game "My Game" --wrap -- %command%"#
        );

        let removed = upsert_steam_compat_data_path(&replaced, None, false);
        assert_eq!(removed, wrapper);

        let only_compat = upsert_steam_compat_data_path("", Some("/mnt/ssd/pfx"), false);
        assert_eq!(only_compat, r#"STEAM_COMPAT_DATA_PATH="/mnt/ssd/pfx" %command%"#);
        assert_eq!(upsert_steam_compat_data_path(&only_compat, None, false), "");

        let escaped = upsert_steam_compat_data_path(
            r#"MANGOHUD=1 %command%"#,
            Some("/mnt/ssd/Game Dir"),
            true,
        );
        assert_eq!(
            escaped,
            r#"STEAM_COMPAT_DATA_PATH=\"/mnt/ssd/Game Dir\" MANGOHUD=1 %command%"#
        );
        assert_eq!(
            upsert_steam_compat_data_path(&escaped, None, true),
            "MANGOHUD=1 %command%"
        );
    }

    #[test]
    fn update_shortcut_compat_data_path_updates_and_creates_backup() {
        let dir = tempfile::tempdir().expect("tempdir");
        let path = dir.path().join("shortcuts.vdf");
        std::fs::write(&path, build_valid_shortcuts_fixture()).expect("write fixture");

        let app_id = ((-12345678i32 as i64) as u32).to_string();
        let changed = update_shortcut_compat_data_path(
            &path,
            Some(&app_id),
            None,
            Some("/mnt/ssd/MemCardLibrary/prefixes/test-game"),
        )
        .expect("update");
        assert!(changed);
        assert!(dir.path().join("shortcuts.vdf.memcard.bak").is_file());

        let entries = parse_shortcuts_file(&path).expect("reparse");
        assert_eq!(
            entries[0].launch_options,
            r#"STEAM_COMPAT_DATA_PATH="/mnt/ssd/MemCardLibrary/prefixes/test-game" %command%"#
        );

        let cleared = update_shortcut_compat_data_path(&path, Some(&app_id), None, None)
            .expect("clear");
        assert!(cleared);
        let entries_after = parse_shortcuts_file(&path).expect("reparse after clear");
        assert_eq!(entries_after[0].launch_options, "");
    }

    #[test]
    fn compute_app_id_and_upsert_remove_preserve_external_shortcuts() {
        let id = compute_steam_shortcut_app_id("/games/TestGame/Game.exe", "Test Game");
        assert!(id & 0x8000_0000 != 0);
        assert_eq!(
            id,
            compute_steam_shortcut_app_id("\"/games/TestGame/Game.exe\"", "Test Game")
        );

        let dir = tempfile::tempdir().expect("tempdir");
        let path = dir.path().join("userdata/123/config/shortcuts.vdf");

        let spec1 = ShortcutUpsertSpec {
            app_id: id,
            app_name: "Test Game".into(),
            exe: "/games/TestGame/Game.exe".into(),
            start_dir: "/games/TestGame".into(),
            icon: "/tmp/icon.ico".into(),
            launch_options: "MANGOHUD=1 %command%".into(),
            tags: vec!["MemCard".into()],
        };
        assert!(upsert_shortcut_in_vdf(&path, &spec1).unwrap());
        assert!(!upsert_shortcut_in_vdf(&path, &spec1).unwrap()); // idempotente

        let spec2 = ShortcutUpsertSpec {
            app_id: compute_steam_shortcut_app_id("/games/Other/Other.AppImage", "Other"),
            app_name: "Other".into(),
            exe: "/games/Other/Other.AppImage".into(),
            start_dir: "/games/Other".into(),
            icon: String::new(),
            launch_options: String::new(),
            tags: vec![],
        };
        assert!(upsert_shortcut_in_vdf(&path, &spec2).unwrap());
        let listed = parse_shortcuts_file(&path).unwrap();
        assert_eq!(listed.len(), 2);

        assert!(remove_shortcut_from_vdf(&path, &spec1.app_id.to_string()).unwrap());
        let after = parse_shortcuts_file(&path).unwrap();
        assert_eq!(after.len(), 1);
        assert_eq!(after[0].name, "Other");
    }

    #[test]
    fn serialize_raw_binary_vdf_includes_root_terminator() {
        let empty = serialize_raw_binary_vdf("shortcuts", &RawVdfValue::Object(vec![]))
            .expect("serialize empty shortcuts");
        assert_eq!(empty, b"\x00shortcuts\x00\x08\x08");

        let dir = tempfile::tempdir().expect("tempdir");
        let path = dir.path().join("shortcuts.vdf");
        let spec = ShortcutUpsertSpec {
            app_id: compute_steam_shortcut_app_id("/games/Test/Test.exe", "Test"),
            app_name: "Test".into(),
            exe: "/games/Test/Test.exe".into(),
            start_dir: "/games/Test".into(),
            icon: String::new(),
            launch_options: String::new(),
            tags: vec!["MemCard".into()],
        };
        assert!(upsert_shortcut_in_vdf(&path, &spec).unwrap());
        let bytes = std::fs::read(&path).expect("read written vdf");
        assert!(
            bytes.ends_with(&[0x08, 0x08, 0x08, 0x08]),
            "expected trailing tags/entry/shortcuts/root terminators, got {:?}",
            &bytes[bytes.len().saturating_sub(8)..]
        );
    }

    #[test]
    fn parse_and_reserialize_heals_missing_root_terminator() {
        let valid = build_valid_shortcuts_fixture();
        let truncated_root = &valid[..valid.len() - 1];
        let (root_key, root_val) =
            parse_raw_binary_vdf(truncated_root).expect("should parse without final root 0x08");
        let healed = serialize_raw_binary_vdf(&root_key, &root_val).expect("reserialize");
        assert_eq!(healed, valid);
    }

    #[test]
    fn update_shortcut_icon_preserves_other_fields_and_shortcuts() {
        let dir = tempfile::tempdir().expect("tempdir");
        let path = dir.path().join("shortcuts.vdf");

        let id1 = compute_steam_shortcut_app_id("/games/HK/hollow_knight.exe", "Hollow Knight");
        let id2 = compute_steam_shortcut_app_id("/games/Other/Other.exe", "Other Game");

        let spec1 = ShortcutUpsertSpec {
            app_id: id1,
            app_name: "Hollow Knight".into(),
            exe: "/games/HK/hollow_knight.exe".into(),
            start_dir: "/games/HK".into(),
            icon: String::new(),
            launch_options: "STEAM_COMPAT_DATA_PATH=\"/pfx/hk\" %command%".into(),
            tags: vec!["MemCard".into()],
        };
        let spec2 = ShortcutUpsertSpec {
            app_id: id2,
            app_name: "Other Game".into(),
            exe: "/games/Other/Other.exe".into(),
            start_dir: "/games/Other".into(),
            icon: "/cache/other_icon.ico".into(),
            launch_options: String::new(),
            tags: vec![],
        };
        assert!(upsert_shortcut_in_vdf(&path, &spec1).unwrap());
        assert!(upsert_shortcut_in_vdf(&path, &spec2).unwrap());

        assert!(update_shortcut_icon_in_vdf(&path, &id1.to_string(), "/cache/hk_icon.ico").unwrap());
        assert!(!update_shortcut_icon_in_vdf(&path, &id1.to_string(), "/cache/hk_icon.ico").unwrap());
        assert!(!update_shortcut_icon_in_vdf(&path, &id1.to_string(), "   ").unwrap());

        let entries = parse_shortcuts_file(&path).unwrap();
        assert_eq!(entries.len(), 2);
        let hk = entries.iter().find(|e| e.app_id == id1.to_string()).unwrap();
        let other = entries.iter().find(|e| e.app_id == id2.to_string()).unwrap();
        assert_eq!(hk.icon, "/cache/hk_icon.ico");
        assert_eq!(hk.launch_options, spec1.launch_options);
        assert_eq!(other.icon, "/cache/other_icon.ico");
    }

    #[test]
    fn upsert_shortcut_updates_existing_entry_for_same_exe_and_canonical_name() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("shortcuts.vdf");
        let exe = "/games/ULTRAKILL/ULTRAKILL.exe";
        let noisy_id = compute_steam_shortcut_app_id(exe, "ULTRAKILL SteamRIP com");
        let clean_id = compute_steam_shortcut_app_id(exe, "Ultrakill");
        assert_ne!(noisy_id, clean_id);

        assert!(upsert_shortcut_in_vdf(
            &path,
            &ShortcutUpsertSpec {
                app_id: noisy_id,
                app_name: "ULTRAKILL SteamRIP com".into(),
                exe: exe.into(),
                start_dir: "/games/ULTRAKILL".into(),
                icon: "/cache/old.ico".into(),
                launch_options: String::new(),
                tags: vec!["MemCard".into()],
            }
        )
        .unwrap());

        assert!(upsert_shortcut_in_vdf(
            &path,
            &ShortcutUpsertSpec {
                app_id: clean_id,
                app_name: "Ultrakill".into(),
                exe: exe.into(),
                start_dir: "/games/ULTRAKILL".into(),
                icon: "/cache/new.ico".into(),
                launch_options: "--wrap".into(),
                tags: vec!["MemCard".into()],
            }
        )
        .unwrap());

        let entries = parse_shortcuts_file(&path).unwrap();
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].app_id, clean_id.to_string());
        assert_eq!(entries[0].name, "Ultrakill");
        assert_eq!(entries[0].icon, "/cache/new.ico");
        assert_eq!(entries[0].launch_options, "--wrap");
    }

    #[test]
    fn deduplicate_shortcuts_removes_stale_noisy_and_preserves_distinct_clean_games() {
        let dir = tempfile::tempdir().unwrap();
        let uk_exe = dir.path().join("ULTRAKILL/ULTRAKILL.exe");
        let p1_exe = dir.path().join("Portal/portal.exe");
        let p2_exe = dir.path().join("Portal2/portal2.exe");
        std::fs::create_dir_all(uk_exe.parent().unwrap()).unwrap();
        std::fs::create_dir_all(p1_exe.parent().unwrap()).unwrap();
        std::fs::create_dir_all(p2_exe.parent().unwrap()).unwrap();
        std::fs::write(&uk_exe, b"MZ").unwrap();
        std::fs::write(&p1_exe, b"MZ").unwrap();
        std::fs::write(&p2_exe, b"MZ").unwrap();

        let sc_path = dir.path().join("shortcuts.vdf");
        for (aid, name, exe, lo) in [
            (
                3400058245u32,
                "ULTRAKILL SteamRIP com",
                dir.path().join("missing/ULTRAKILL.exe").to_string_lossy().into_owned(),
                "memcard-pc-sync".to_string(),
            ),
            (
                2288937755u32,
                "ULTRAKILL",
                uk_exe.to_string_lossy().into_owned(),
                "memcard-pc-sync".to_string(),
            ),
            (1001u32, "Portal", p1_exe.to_string_lossy().into_owned(), String::new()),
            (1002u32, "Portal", p2_exe.to_string_lossy().into_owned(), String::new()),
        ] {
            upsert_shortcut_in_vdf(
                &sc_path,
                &ShortcutUpsertSpec {
                    app_id: aid,
                    app_name: name.into(),
                    exe,
                    start_dir: String::new(),
                    icon: String::new(),
                    launch_options: lo,
                    tags: vec![],
                },
            )
            .unwrap();
        }

        let removed = deduplicate_shortcuts_in_vdf(&sc_path).unwrap();
        assert_eq!(removed, vec!["3400058245".to_string()]);
        let after = parse_shortcuts_file(&sc_path).unwrap();
        assert_eq!(after.len(), 3);
        assert!(after.iter().any(|e| e.app_id == "2288937755"));
        assert!(!after.iter().any(|e| e.app_id == "3400058245"));
    }
}
