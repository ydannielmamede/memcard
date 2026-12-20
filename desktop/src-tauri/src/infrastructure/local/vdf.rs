use std::collections::BTreeMap;
use std::fs::File;
use std::io::Read;
use std::path::Path;

use crate::domain::errors::{AppResult, DomainError};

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

        entries.push(ShortcutEntry {
            app_id,
            raw_app_id,
            name: name.to_string(),
            icon,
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
        for len in [0usize, 1, 5, 16, data.len() - 1] {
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
}
