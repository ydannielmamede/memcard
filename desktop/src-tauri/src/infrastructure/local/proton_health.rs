use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use chrono::Local;
use serde_json::Value;

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{
    BrokenCompatMappingDto, BrokenProtonToolDto, CorruptedProtonPrefixDto,
    ProtonHealthRepairResultDto, ProtonHealthReportDto,
};
use crate::infrastructure::local::pc_agent::is_steam_running;
use crate::infrastructure::local::srm::{is_srm_running, write_file_atomic, SRM_CONFIG_FILENAME};
use crate::infrastructure::local::vdf::parse_shortcuts_file;

pub(crate) fn discover_steam_libraries(steam_roots: &[PathBuf]) -> Vec<PathBuf> {
    let mut out = Vec::new();
    let mut seen = BTreeSet::new();

    let mut push_unique = |path: PathBuf| {
        if !path.is_dir() {
            return;
        }
        let canon = fs::canonicalize(&path).unwrap_or_else(|_| path.clone());
        if seen.insert(canon) {
            out.push(path);
        }
    };

    for root in steam_roots {
        push_unique(root.clone());
        let lf = root.join("steamapps/libraryfolders.vdf");
        let Ok(text) = fs::read_to_string(&lf) else {
            continue;
        };
        for line in text.lines() {
            if let Some(val) = extract_vdf_kv(line, "path") {
                let normalized = val.replace("\\\\", "/");
                push_unique(PathBuf::from(normalized));
            }
        }
    }
    out
}

pub(crate) fn extract_vdf_kv<'a>(line: &'a str, target_key: &str) -> Option<String> {
    let mut rest = line.trim();
    if !rest.starts_with('"') {
        return None;
    }
    let (key, after_key) = parse_quoted_token(rest)?;
    if !key.eq_ignore_ascii_case(target_key) {
        return None;
    }
    rest = after_key.trim_start();
    if !rest.starts_with('"') {
        return None;
    }
    let (val, _) = parse_quoted_token(rest)?;
    Some(val)
}

pub(crate) fn parse_quoted_token(input: &str) -> Option<(String, &str)> {
    let bytes = input.as_bytes();
    if bytes.first() != Some(&b'"') {
        return None;
    }
    let mut raw = Vec::new();
    let mut i = 1usize;
    while i < bytes.len() {
        let ch = bytes[i];
        if ch == b'\\' && i + 1 < bytes.len() {
            raw.push(bytes[i + 1]);
            i += 2;
            continue;
        }
        if ch == b'"' {
            let out = String::from_utf8_lossy(&raw).into_owned();
            return Some((out, &input[i + 1..]));
        }
        raw.push(ch);
        i += 1;
    }
    None
}

fn check_dll_file(path: &Path, label: &str) -> Option<String> {
    let meta = match fs::symlink_metadata(path) {
        Ok(m) => m,
        Err(_) => return Some(format!("{label} ausente")),
    };
    if meta.file_type().is_symlink() {
        match fs::metadata(path) {
            Ok(target_meta) => {
                if target_meta.len() == 0 {
                    return Some(format!("destino de {label} tem 0 bytes"));
                }
                None
            }
            Err(_) => Some(format!("symlink quebrado em {label}")),
        }
    } else if meta.is_file() {
        if meta.len() == 0 {
            Some(format!("{label} tem 0 bytes"))
        } else {
            None
        }
    } else {
        Some(format!("{label} inválido"))
    }
}

fn count_corrupted_entries(dir: &Path) -> (usize, usize) {
    let Ok(entries) = fs::read_dir(dir) else {
        return (0, 0);
    };
    let mut zero_bytes = 0usize;
    let mut broken_symlinks = 0usize;
    for entry in entries.flatten() {
        let path = entry.path();
        let Ok(meta) = fs::symlink_metadata(&path) else {
            continue;
        };
        if meta.file_type().is_symlink() {
            if fs::metadata(&path).is_err() {
                broken_symlinks += 1;
            }
        } else if meta.is_file() && meta.len() == 0 {
            zero_bytes += 1;
        }
    }
    (zero_bytes, broken_symlinks)
}

pub(crate) fn inspect_windows_dir(windows_dir: &Path) -> (Option<String>, usize, usize) {
    let system32 = windows_dir.join("system32");
    if !system32.is_dir() {
        return (None, 0, 0);
    }
    let (mut z, mut b) = count_corrupted_entries(&system32);
    let mut reason = check_dll_file(&system32.join("kernel32.dll"), "system32/kernel32.dll")
        .or_else(|| check_dll_file(&system32.join("ntdll.dll"), "system32/ntdll.dll"));

    let syswow64 = windows_dir.join("syswow64");
    if syswow64.is_dir() {
        let (zw, bw) = count_corrupted_entries(&syswow64);
        z += zw;
        b += bw;
        if reason.is_none() {
            reason = check_dll_file(&syswow64.join("kernel32.dll"), "syswow64/kernel32.dll");
        }
    }
    (reason, z, b)
}

pub(crate) fn choose_preferred_healthy_tool(steam_roots: &[PathBuf]) -> String {
    for root in steam_roots {
        let exp = root.join("steamapps/common/Proton - Experimental/proton");
        if exp.is_file() {
            return "proton_experimental".to_string();
        }
    }
    for root in steam_roots {
        let p11 = root.join("steamapps/common/Proton 11.0/proton");
        if p11.is_file() {
            return "proton_11".to_string();
        }
    }
    "proton_experimental".to_string()
}

fn build_game_name_map(steam_roots: &[PathBuf], libraries: &[PathBuf]) -> BTreeMap<String, String> {
    let mut map = BTreeMap::new();
    map.insert("0".to_string(), "Prefixo global Steam (0)".to_string());

    for root in steam_roots {
        let userdata = root.join("userdata");
        let Ok(entries) = fs::read_dir(userdata) else {
            continue;
        };
        for entry in entries.flatten() {
            let sc = entry.path().join("config/shortcuts.vdf");
            if !sc.is_file() {
                continue;
            }
            if let Ok(shortcuts) = parse_shortcuts_file(&sc) {
                for s in shortcuts {
                    map.entry(s.app_id).or_insert(s.name);
                }
            }
        }
    }

    for lib in libraries {
        let steamapps = lib.join("steamapps");
        let Ok(entries) = fs::read_dir(steamapps) else {
            continue;
        };
        for entry in entries.flatten() {
            let fname = entry.file_name().to_string_lossy().into_owned();
            if let Some(rest) = fname.strip_prefix("appmanifest_") {
                if let Some(app_id) = rest.strip_suffix(".acf") {
                    if let Ok(text) = fs::read_to_string(entry.path()) {
                        for line in text.lines() {
                            if let Some(name) = extract_vdf_kv(line, "name") {
                                if !name.is_empty() {
                                    map.entry(app_id.to_string()).or_insert(name);
                                    break;
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    map
}

pub(crate) fn collect_prefix_user_files(compat_dir: &Path) -> Vec<(PathBuf, PathBuf)> {
    let users_dir = compat_dir.join("pfx/drive_c/users");
    if !users_dir.is_dir() {
        return Vec::new();
    }
    let mut files = Vec::new();
    let mut stack = vec![users_dir.clone()];
    while let Some(dir) = stack.pop() {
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
            if meta.is_dir() {
                stack.push(path);
                continue;
            }
            if !meta.is_file() || meta.len() == 0 {
                continue;
            }
            let Ok(rel) = path.strip_prefix(&users_dir) else {
                continue;
            };
            let rel_buf = rel.to_path_buf();
            let parts_low: Vec<String> = rel_buf
                .components()
                .map(|c| c.as_os_str().to_string_lossy().to_lowercase())
                .collect();
            let has_appdata = parts_low.iter().any(|p| p == "appdata");
            if has_appdata && parts_low.iter().any(|p| p == "temp" || p == "microsoft") {
                continue;
            }
            files.push((path, rel_buf));
        }
    }
    files.sort_by(|a, b| a.1.cmp(&b.1));
    files
}

pub(crate) fn find_compat_tool_mapping_span(text: &str) -> Option<(usize, usize)> {
    let key = "\"CompatToolMapping\"";
    let key_pos = text.find(key)?;
    let after_key = &text[key_pos + key.len()..];
    let rel_brace = after_key.find('{')?;
    let body_start = key_pos + key.len() + rel_brace + 1;
    let bytes = text.as_bytes();
    let mut depth = 1usize;
    let mut i = body_start;
    let mut in_quotes = false;
    while i < bytes.len() && depth > 0 {
        let b = bytes[i];
        if b == b'\\' && in_quotes {
            i += 2;
            continue;
        }
        if b == b'"' {
            in_quotes = !in_quotes;
        } else if !in_quotes {
            if b == b'{' {
                depth += 1;
            } else if b == b'}' {
                depth -= 1;
                if depth == 0 {
                    return Some((body_start, i));
                }
            }
        }
        i += 1;
    }
    None
}

pub(crate) fn parse_compat_tool_mappings(config_vdf: &Path) -> Vec<(String, String)> {
    let Ok(text) = fs::read_to_string(config_vdf) else {
        return Vec::new();
    };
    let Some((start, end)) = find_compat_tool_mapping_span(&text) else {
        return Vec::new();
    };
    let block = &text[start..end];
    let mut mappings = Vec::new();
    let mut current_app: Option<String> = None;
    let mut depth = 0usize;

    for line in block.lines() {
        let trimmed = line.trim();
        if depth == 0 {
            if trimmed.starts_with('"') {
                if let Some((app_id, _)) = parse_quoted_token(trimmed) {
                    current_app = Some(app_id);
                }
            } else if trimmed == "{" {
                depth = 1;
            }
            continue;
        }
        if trimmed == "{" {
            depth += 1;
            continue;
        }
        if trimmed == "}" {
            depth -= 1;
            if depth == 0 {
                current_app = None;
            }
            continue;
        }
        if depth == 1 {
            if let (Some(app_id), Some(name)) = (&current_app, extract_vdf_kv(trimmed, "name")) {
                mappings.push((app_id.clone(), name));
            }
        }
    }
    mappings
}

/// Insere, atualiza ou remove a entrada `app_id` em `CompatToolMapping` dentro de `config.vdf`.
pub(crate) fn set_compat_tool_mapping_in_config_vdf(
    config_vdf: &Path,
    app_id: &str,
    tool_name: Option<&str>,
) -> AppResult<bool> {
    let clean_app_id = app_id.trim();
    if clean_app_id.is_empty() || !clean_app_id.bytes().all(|b| b.is_ascii_digit()) {
        return Ok(false);
    }
    let text = fs::read_to_string(config_vdf).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao ler {}: {err}", config_vdf.display()))
    })?;
    let Some((start, end)) = find_compat_tool_mapping_span(&text) else {
        return Ok(false);
    };
    let block = &text[start..end];
    let desired = tool_name.map(str::trim).filter(|s| !s.is_empty());

    // Localiza o bloco `"<app_id>" { ... }` no nível raiz de CompatToolMapping.
    let mut entry_span: Option<(usize, usize)> = None;
    let mut name_line_span: Option<(usize, usize)> = None;
    let mut current_app: Option<(String, usize)> = None;
    let mut depth = 0usize;
    let mut offset = 0usize;

    for segment in block.split_inclusive('\n') {
        let seg_start = offset;
        let seg_end = offset + segment.len();
        offset = seg_end;
        let trimmed = segment.trim();

        if depth == 0 {
            if trimmed.starts_with('"') {
                if let Some((id, _)) = parse_quoted_token(trimmed) {
                    current_app = Some((id, seg_start));
                }
            } else if trimmed == "{" {
                depth = 1;
            }
            continue;
        }
        if trimmed == "{" {
            depth += 1;
            continue;
        }
        if trimmed == "}" {
            depth -= 1;
            if depth == 0 {
                if let Some((ref id, start_idx)) = current_app {
                    if id == clean_app_id {
                        entry_span = Some((start_idx, seg_end));
                        break;
                    }
                }
                current_app = None;
            }
            continue;
        }
        if depth == 1 {
            if let Some((ref id, _)) = current_app {
                if id == clean_app_id && extract_vdf_kv(trimmed, "name").is_some() {
                    name_line_span = Some((seg_start, seg_end));
                }
            }
        }
    }

    let updated_block = match (desired, entry_span) {
        (Some(new_tool), Some((e_start, e_end))) => {
            if let Some((n_start, n_end)) = name_line_span {
                let line = &block[n_start..n_end];
                let old_val = extract_vdf_kv(line.trim(), "name").unwrap_or_default();
                if old_val == new_tool {
                    return Ok(false);
                }
                let nl = if line.ends_with("\r\n") {
                    "\r\n"
                } else if line.ends_with('\n') {
                    "\n"
                } else {
                    ""
                };
                let indent: String = line.chars().take_while(|c| c.is_whitespace()).collect();
                let new_line = format!("{indent}\"name\"\t\t\"{new_tool}\"{nl}");
                let mut buf = String::with_capacity(block.len() + 32);
                buf.push_str(&block[..n_start]);
                buf.push_str(&new_line);
                buf.push_str(&block[n_end..]);
                buf
            } else {
                // Bloco existe mas sem chave "name" — insere logo antes do fechamento.
                let chunk = &block[e_start..e_end];
                let close_rel = chunk.rfind('}').unwrap_or(chunk.len());
                let insert_at = e_start + close_rel;
                let mut buf = String::with_capacity(block.len() + 48);
                buf.push_str(&block[..insert_at]);
                buf.push_str(&format!("\t\t\t\t\t\t\"name\"\t\t\"{new_tool}\"\n"));
                buf.push_str(&block[insert_at..]);
                buf
            }
        }
        (Some(new_tool), None) => {
            let entry = format!(
                "\t\t\t\t\t\"{clean_app_id}\"\n\t\t\t\t\t{{\n\t\t\t\t\t\t\"name\"\t\t\"{new_tool}\"\n\t\t\t\t\t\t\"config\"\t\t\"\"\n\t\t\t\t\t\t\"priority\"\t\t\"250\"\n\t\t\t\t\t}}\n"
            );
            let mut buf = String::with_capacity(block.len() + entry.len() + 2);
            buf.push_str(block);
            if !buf.ends_with('\n') {
                buf.push('\n');
            }
            buf.push_str(&entry);
            buf
        }
        (None, Some((e_start, e_end))) => {
            let mut buf = String::with_capacity(block.len());
            buf.push_str(&block[..e_start]);
            buf.push_str(&block[e_end..]);
            buf
        }
        (None, None) => return Ok(false),
    };

    let backup = config_vdf.with_file_name("config.vdf.memcard.bak");
    if !backup.exists() {
        let _ = fs::copy(config_vdf, &backup);
    }
    let mut updated = String::with_capacity(text.len() + 64);
    updated.push_str(&text[..start]);
    updated.push_str(&updated_block);
    updated.push_str(&text[end..]);
    write_file_atomic(config_vdf, updated.as_bytes(), Some(0o644))?;
    Ok(true)
}

fn remap_compat_tool_in_config_vdf(
    config_vdf: &Path,
    broken_names: &BTreeSet<String>,
    replacement: &str,
) -> AppResult<usize> {
    let text = fs::read_to_string(config_vdf).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler {}: {err}",
            config_vdf.display()
        ))
    })?;
    let Some((start, end)) = find_compat_tool_mapping_span(&text) else {
        return Ok(0);
    };
    let block = &text[start..end];
    let mut out_block = String::with_capacity(block.len());
    let mut replaced = 0usize;
    let mut depth = 0usize;

    for segment in block.split_inclusive('\n') {
        let (line_no_nl, nl) = if let Some(s) = segment.strip_suffix('\n') {
            (s, "\n")
        } else {
            (segment, "")
        };
        let trimmed = line_no_nl.trim();
        if trimmed == "{" {
            depth += 1;
            out_block.push_str(segment);
            continue;
        }
        if trimmed == "}" {
            depth = depth.saturating_sub(1);
            out_block.push_str(segment);
            continue;
        }
        if depth == 1 {
            if let Some(name) = extract_vdf_kv(trimmed, "name") {
                if broken_names.contains(&name) {
                    let needle = format!("\"{name}\"");
                    if let Some(pos) = line_no_nl.rfind(&needle) {
                        out_block.push_str(&line_no_nl[..pos]);
                        out_block.push('"');
                        out_block.push_str(replacement);
                        out_block.push('"');
                        out_block.push_str(&line_no_nl[pos + needle.len()..]);
                        out_block.push_str(nl);
                        replaced += 1;
                        continue;
                    }
                }
            }
        }
        out_block.push_str(segment);
    }

    if replaced > 0 {
        let backup = config_vdf.with_file_name("config.vdf.memcard.bak");
        if !backup.exists() {
            let _ = fs::copy(config_vdf, &backup);
        }
        let mut updated = String::with_capacity(text.len() + 32);
        updated.push_str(&text[..start]);
        updated.push_str(&out_block);
        updated.push_str(&text[end..]);
        write_file_atomic(config_vdf, updated.as_bytes(), Some(0o644))?;
    }
    Ok(replaced)
}

fn remap_broken_tools_in_srm(
    srm_user_data_dir: &Path,
    broken_names: &BTreeSet<String>,
    replacement: &str,
) -> AppResult<usize> {
    let config_path = srm_user_data_dir.join(SRM_CONFIG_FILENAME);
    if !config_path.is_file() {
        return Ok(0);
    }
    let raw = fs::read_to_string(&config_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler {}: {err}",
            config_path.display()
        ))
    })?;
    let mut parsed: Value = serde_json::from_str(&raw).map_err(|err| {
        DomainError::Validation(format!(
            "JSON inválido em {}: {err}",
            config_path.display()
        ))
    })?;
    let Some(items) = parsed.as_array_mut() else {
        return Ok(0);
    };
    let mut updated = 0usize;
    for item in items {
        let Some(obj) = item.as_object_mut() else {
            continue;
        };
        let is_match = obj
            .get("compatToolName")
            .and_then(Value::as_str)
            .is_some_and(|name| broken_names.contains(name.trim()));
        if is_match {
            obj.insert("compatToolName".into(), Value::String(replacement.to_string()));
            updated += 1;
        }
    }
    if updated > 0 {
        let stamp = Local::now().format("%Y%m%d-%H%M%S");
        let backup = srm_user_data_dir.join(format!("{SRM_CONFIG_FILENAME}.memcard-backup-{stamp}"));
        let _ = fs::copy(&config_path, &backup);
        let serialized = serde_json::to_string_pretty(&parsed).map_err(|err| {
            DomainError::Unexpected(format!("Falha ao serializar {}: {err}", config_path.display()))
        })?;
        write_file_atomic(&config_path, format!("{serialized}\n").as_bytes(), Some(0o644))?;
    }
    Ok(updated)
}

/// Inspeciona ferramentas customizadas (`compatibilitytools.d`), prefixos (`compatdata/*`)
/// e mapeamentos (`config.vdf` e SRM) para detectar DLLs 0-byte ou symlinks quebrados.
pub fn inspect_steam_proton_health(
    steam_roots: &[PathBuf],
    srm_user_data_dir: Option<&Path>,
) -> ProtonHealthReportDto {
    let libraries = discover_steam_libraries(steam_roots);
    let game_names = build_game_name_map(steam_roots, &libraries);
    let preferred_healthy_tool = choose_preferred_healthy_tool(steam_roots);

    let mut broken_tools = Vec::new();
    let mut seen_tools = BTreeSet::new();
    let mut broken_tool_names = BTreeSet::new();

    for root in steam_roots {
        let compat_tools_dir = root.join("compatibilitytools.d");
        let Ok(entries) = fs::read_dir(&compat_tools_dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let canon = fs::canonicalize(&path).unwrap_or_else(|_| path.clone());
            if !seen_tools.insert(canon) {
                continue;
            }
            let windows_dir = path.join("files/share/default_pfx/drive_c/windows");
            let (reason, zero_byte_count, broken_symlink_count) = inspect_windows_dir(&windows_dir);
            if let Some(reason_msg) = reason {
                let name = entry.file_name().to_string_lossy().into_owned();
                broken_tool_names.insert(name.clone());
                broken_tools.push(BrokenProtonToolDto {
                    name,
                    path: path.to_string_lossy().into_owned(),
                    reason: format!("default_pfx corrompido ({reason_msg})"),
                    zero_byte_count,
                    broken_symlink_count,
                });
            }
        }
    }

    let mut corrupted_prefixes = Vec::new();
    let mut seen_prefixes = BTreeSet::new();

    for lib in &libraries {
        let compat_root = lib.join("steamapps/compatdata");
        let Ok(entries) = fs::read_dir(&compat_root) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let app_id = entry.file_name().to_string_lossy().into_owned();
            if app_id.starts_with('.') {
                continue;
            }
            let canon = fs::canonicalize(&path).unwrap_or_else(|_| path.clone());
            if !seen_prefixes.insert(canon) {
                continue;
            }
            let windows_dir = path.join("pfx/drive_c/windows");
            let (reason, _, _) = inspect_windows_dir(&windows_dir);
            if let Some(reason_msg) = reason {
                let game_name = game_names
                    .get(&app_id)
                    .cloned()
                    .unwrap_or_else(|| format!("AppID {app_id}"));
                let has_user_files = !collect_prefix_user_files(&path).is_empty();
                corrupted_prefixes.push(CorruptedProtonPrefixDto {
                    app_id,
                    game_name,
                    compat_path: path.to_string_lossy().into_owned(),
                    reason: reason_msg,
                    has_user_files,
                });
            }
        }
    }

    let mut broken_tool_mappings = Vec::new();
    if !broken_tool_names.is_empty() {
        let mut seen_configs = BTreeSet::new();
        for root in steam_roots {
            let config_vdf = root.join("config/config.vdf");
            if !config_vdf.is_file() {
                continue;
            }
            let canon = fs::canonicalize(&config_vdf).unwrap_or_else(|_| config_vdf.clone());
            if !seen_configs.insert(canon) {
                continue;
            }
            for (app_id, tool_name) in parse_compat_tool_mappings(&config_vdf) {
                if broken_tool_names.contains(&tool_name) {
                    broken_tool_mappings.push(BrokenCompatMappingDto {
                        source: "steam_config".to_string(),
                        target_id: app_id,
                        tool_name,
                        config_path: config_vdf.to_string_lossy().into_owned(),
                    });
                }
            }
        }

        if let Some(srm_dir) = srm_user_data_dir {
            let srm_cfg = srm_dir.join(SRM_CONFIG_FILENAME);
            if let Ok(raw) = fs::read_to_string(&srm_cfg) {
                if let Ok(Value::Array(items)) = serde_json::from_str::<Value>(&raw) {
                    for item in items {
                        let tool_name = item
                            .get("compatToolName")
                            .and_then(Value::as_str)
                            .map(str::trim)
                            .unwrap_or("");
                        if broken_tool_names.contains(tool_name) {
                            let title = item
                                .get("configTitle")
                                .and_then(Value::as_str)
                                .unwrap_or("Parser MemCard")
                                .to_string();
                            broken_tool_mappings.push(BrokenCompatMappingDto {
                                source: "srm_parser".to_string(),
                                target_id: title,
                                tool_name: tool_name.to_string(),
                                config_path: srm_cfg.to_string_lossy().into_owned(),
                            });
                        }
                    }
                }
            }
        }
    }

    let healthy = broken_tools.is_empty()
        && corrupted_prefixes.is_empty()
        && broken_tool_mappings.is_empty();

    ProtonHealthReportDto {
        healthy,
        steam_running: is_steam_running(),
        srm_running: is_srm_running(),
        broken_tools,
        corrupted_prefixes,
        broken_tool_mappings,
        preferred_healthy_tool,
    }
}

/// Quarentena ferramentas Proton corrompidas, remapeia `config.vdf`/SRM e reseta prefixos
/// corrompidos preservando todos os arquivos de usuário/saves.
pub fn repair_steam_proton_health(
    steam_roots: &[PathBuf],
    srm_user_data_dir: Option<&Path>,
    safety_root: &Path,
    allow_when_running_for_test: bool,
) -> AppResult<ProtonHealthRepairResultDto> {
    if !allow_when_running_for_test && is_steam_running() {
        return Err(DomainError::Validation(
            "A Steam está aberta. Feche a Steam antes de reparar ferramentas e prefixos Proton."
                .to_string(),
        ));
    }

    let before = inspect_steam_proton_health(steam_roots, srm_user_data_dir);
    let broken_names: BTreeSet<String> =
        before.broken_tools.iter().map(|t| t.name.clone()).collect();
    let replacement = before.preferred_healthy_tool.clone();

    let mut quarantined_tools = Vec::new();
    let mut remapped_steam_entries = 0usize;
    let mut remapped_srm_parsers = 0usize;
    let mut repaired_prefixes = Vec::new();
    let mut preserved_user_files = 0usize;
    let mut warnings = Vec::new();

    // 1. Quarentena reversível de ferramentas customizadas corrompidas
    let stamp = Local::now().format("%Y%m%d-%H%M%S");
    for tool in &before.broken_tools {
        let src = PathBuf::from(&tool.path);
        if !src.exists() {
            continue;
        }
        let Some(parent) = src.parent() else {
            continue;
        };
        let Some(steam_root) = parent.parent() else {
            continue;
        };
        let disabled_dir = steam_root.join("compatibilitytools.d.disabled");
        if let Err(err) = fs::create_dir_all(&disabled_dir) {
            warnings.push(format!("Não foi possível criar {}: {err}", disabled_dir.display()));
            continue;
        }
        let mut dst = disabled_dir.join(&tool.name);
        if dst.exists() {
            dst = disabled_dir.join(format!("{}-{stamp}", tool.name));
        }
        match fs::rename(&src, &dst) {
            Ok(()) => quarantined_tools.push(dst.to_string_lossy().into_owned()),
            Err(err) => warnings.push(format!("Falha ao quarentenar {}: {err}", tool.name)),
        }
    }

    // 2. Remapeamento cirúrgico dentro de CompatToolMapping em config.vdf
    if !broken_names.is_empty() {
        let mut seen_configs = BTreeSet::new();
        for root in steam_roots {
            let config_vdf = root.join("config/config.vdf");
            if !config_vdf.is_file() {
                continue;
            }
            let canon = fs::canonicalize(&config_vdf).unwrap_or_else(|_| config_vdf.clone());
            if !seen_configs.insert(canon) {
                continue;
            }
            match remap_compat_tool_in_config_vdf(&config_vdf, &broken_names, &replacement) {
                Ok(n) => remapped_steam_entries += n,
                Err(err) => warnings.push(err.to_string()),
            }
        }

        // 3. Remapeamento em userConfigurations.json do SRM (se fechado)
        if let Some(srm_dir) = srm_user_data_dir {
            if !allow_when_running_for_test && is_srm_running() {
                warnings.push(
                    "O Steam ROM Manager está aberto; feche-o para atualizar parsers apontando para a ferramenta Proton corrompida."
                        .to_string(),
                );
            } else {
                match remap_broken_tools_in_srm(srm_dir, &broken_names, &replacement) {
                    Ok(n) => remapped_srm_parsers += n,
                    Err(err) => warnings.push(err.to_string()),
                }
            }
        }
    }

    // 4. Reset seguro de prefixos corrompidos preservando arquivos de usuário/saves
    for pfx in &before.corrupted_prefixes {
        let compat_dir = PathBuf::from(&pfx.compat_path);
        if !compat_dir.exists() {
            continue;
        }
        let user_files = collect_prefix_user_files(&compat_dir);
        let mut backup_dir: Option<PathBuf> = None;
        if !user_files.is_empty() {
            let bdir = safety_root.join(format!("pfx-repair-{}-{stamp}", pfx.app_id));
            let mut backup_ok = true;
            for (src, rel) in &user_files {
                let dst = bdir.join(rel);
                if let Some(parent) = dst.parent() {
                    if let Err(err) = fs::create_dir_all(parent) {
                        warnings.push(format!("Falha ao preparar backup {}: {err}", dst.display()));
                        backup_ok = false;
                        break;
                    }
                }
                if let Err(err) = fs::copy(src, &dst) {
                    warnings.push(format!("Falha ao copiar backup {}: {err}", src.display()));
                    backup_ok = false;
                    break;
                }
            }
            if !backup_ok {
                continue;
            }
            backup_dir = Some(bdir);
        }

        if let Err(err) = fs::remove_dir_all(&compat_dir) {
            warnings.push(format!("Falha ao remover prefixo {}: {err}", compat_dir.display()));
            continue;
        }

        if let Some(bdir) = backup_dir {
            let users_dest = compat_dir.join("pfx/drive_c/users");
            for (_, rel) in &user_files {
                let src_bak = bdir.join(rel);
                let dst = users_dest.join(rel);
                if let Some(parent) = dst.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                if fs::copy(&src_bak, &dst).is_ok() {
                    preserved_user_files += 1;
                } else {
                    warnings.push(format!("Não foi possível restaurar {} (backup salvo em {}).", dst.display(), bdir.display()));
                }
            }
        }
        repaired_prefixes.push(format!("{} ({})", pfx.game_name, pfx.app_id));
    }

    let report_after = inspect_steam_proton_health(steam_roots, srm_user_data_dir);
    Ok(ProtonHealthRepairResultDto {
        quarantined_tools,
        remapped_steam_entries,
        remapped_srm_parsers,
        repaired_prefixes,
        preserved_user_files,
        warnings,
        report_after,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_and_repairs_broken_proton_tool_mappings_and_prefixes_preserving_saves() {
        let tmp = tempfile::tempdir().unwrap();
        let steam_root = tmp.path().join("Steam");
        let srm_dir = tmp.path().join("srm");
        let safety = tmp.path().join("safety");
        fs::create_dir_all(&srm_dir).unwrap();

        // Ferramenta saudável (Proton - Experimental)
        let pexp_lib = steam_root.join("steamapps/common/Proton - Experimental/files/lib/wine/x86_64-windows");
        fs::create_dir_all(&pexp_lib).unwrap();
        fs::write(steam_root.join("steamapps/common/Proton - Experimental/proton"), "#!/bin/sh\n").unwrap();
        fs::write(pexp_lib.join("kernel32.dll"), vec![b'M'; 64]).unwrap();
        fs::write(pexp_lib.join("ntdll.dll"), vec![b'M'; 64]).unwrap();

        // Ferramenta corrompida (GE-Proton11-19-x86_64) com default_pfx 0-byte
        let ge_s32 = steam_root.join("compatibilitytools.d/GE-Proton11-19-x86_64/files/share/default_pfx/drive_c/windows/system32");
        fs::create_dir_all(&ge_s32).unwrap();
        fs::write(ge_s32.join("kernel32.dll"), b"").unwrap();
        fs::write(ge_s32.join("ntdll.dll"), b"").unwrap();

        // Prefixo corrompido (4054393915) COM arquivo de save em drive_c/users
        let bad_pfx = steam_root.join("steamapps/compatdata/4054393915");
        let bad_s32 = bad_pfx.join("pfx/drive_c/windows/system32");
        fs::create_dir_all(&bad_s32).unwrap();
        fs::write(bad_pfx.join("version"), "11.0-100\n").unwrap();
        fs::write(bad_s32.join("kernel32.dll"), b"").unwrap();
        fs::write(bad_s32.join("ntdll.dll"), b"").unwrap();
        let save_file = bad_pfx.join("pfx/drive_c/users/steamuser/AppData/LocalLow/Ved/Megabonk/save.json");
        fs::create_dir_all(save_file.parent().unwrap()).unwrap();
        fs::write(&save_file, b"{\"level\":5}").unwrap();

        // Prefixo saudável (2208483220) via symlinks válidos
        let ok_s32 = steam_root.join("steamapps/compatdata/2208483220/pfx/drive_c/windows/system32");
        fs::create_dir_all(&ok_s32).unwrap();
        #[cfg(unix)]
        {
            std::os::unix::fs::symlink(pexp_lib.join("kernel32.dll"), ok_s32.join("kernel32.dll")).unwrap();
            std::os::unix::fs::symlink(pexp_lib.join("ntdll.dll"), ok_s32.join("ntdll.dll")).unwrap();
        }

        // Prefixo ainda não inicializado (9999) não deve ser marcado como corrompido
        fs::create_dir_all(steam_root.join("steamapps/compatdata/9999")).unwrap();

        // config.vdf com mapeamento fora e dentro de CompatToolMapping
        let cfg_dir = steam_root.join("config");
        fs::create_dir_all(&cfg_dir).unwrap();
        let cfg_vdf = cfg_dir.join("config.vdf");
        fs::write(
            &cfg_vdf,
            r#""InstallConfigStore"
{
	"OtherSection"
	{
		"name"		"GE-Proton11-19-x86_64"
	}
	"Software"
	{
		"Valve"
		{
			"Steam"
			{
				"CompatToolMapping"
				{
					"4054393915"
					{
						"name"		"GE-Proton11-19-x86_64"
						"config"		""
						"priority"		"250"
					}
					"250760"
					{
						"name"		"proton_11"
						"config"		""
						"priority"		"250"
					}
				}
			}
		}
	}
}
"#,
        )
        .unwrap();

        // SRM userConfigurations.json
        let srm_cfg = srm_dir.join(SRM_CONFIG_FILENAME);
        fs::write(
            &srm_cfg,
            serde_json::to_string_pretty(&serde_json::json!([
                {
                    "configTitle": "MemCard — Windows (Proton · pc-games)",
                    "compatToolName": "GE-Proton11-19-x86_64"
                }
            ]))
            .unwrap(),
        )
        .unwrap();

        let report = inspect_steam_proton_health(&[steam_root.clone()], Some(&srm_dir));
        assert!(!report.healthy);
        assert_eq!(report.preferred_healthy_tool, "proton_experimental");
        assert_eq!(report.broken_tools.len(), 1);
        assert_eq!(report.broken_tools[0].name, "GE-Proton11-19-x86_64");
        assert_eq!(report.broken_tools[0].zero_byte_count, 2);
        assert_eq!(report.corrupted_prefixes.len(), 1);
        assert_eq!(report.corrupted_prefixes[0].app_id, "4054393915");
        assert!(report.corrupted_prefixes[0].has_user_files);
        assert_eq!(report.broken_tool_mappings.len(), 2);

        let result = repair_steam_proton_health(
            &[steam_root.clone()],
            Some(&srm_dir),
            &safety,
            true,
        )
        .unwrap();

        assert_eq!(result.quarantined_tools.len(), 1);
        assert!(!steam_root.join("compatibilitytools.d/GE-Proton11-19-x86_64").exists());
        assert!(steam_root.join("compatibilitytools.d.disabled/GE-Proton11-19-x86_64").is_dir());
        assert_eq!(result.remapped_steam_entries, 1);
        assert_eq!(result.remapped_srm_parsers, 1);
        assert_eq!(result.repaired_prefixes.len(), 1);
        assert_eq!(result.preserved_user_files, 1);
        assert!(result.report_after.healthy);

        // Chave fora de CompatToolMapping foi preservada intacta
        let updated_vdf = fs::read_to_string(&cfg_vdf).unwrap();
        assert!(updated_vdf.contains("\"OtherSection\"\n\t{\n\t\t\"name\"\t\t\"GE-Proton11-19-x86_64\""));
        assert!(updated_vdf.contains("\"4054393915\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"name\"\t\t\"proton_experimental\""));
        assert!(updated_vdf.contains("\"250760\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"name\"\t\t\"proton_11\""));

        // Save preservado no prefixo sem version/system32
        assert!(!bad_pfx.join("version").exists());
        assert!(!bad_s32.exists());
        assert_eq!(fs::read(&save_file).unwrap(), b"{\"level\":5}");
        // SRM atualizado
        let srm_after: Value = serde_json::from_str(&fs::read_to_string(&srm_cfg).unwrap()).unwrap();
        assert_eq!(srm_after[0]["compatToolName"], "proton_experimental");
    }

    #[test]
    fn set_compat_tool_mapping_inserts_updates_and_removes() {
        let tmp = tempfile::tempdir().unwrap();
        let cfg_vdf = tmp.path().join("config.vdf");
        fs::write(
            &cfg_vdf,
            "\"InstallConfigStore\"\n{\n\t\"Software\"\n\t{\n\t\t\"Valve\"\n\t\t{\n\t\t\t\"Steam\"\n\t\t\t{\n\t\t\t\t\"CompatToolMapping\"\n\t\t\t\t{\n\t\t\t\t\t\"100\"\n\t\t\t\t\t{\n\t\t\t\t\t\t\"name\"\t\t\"proton_9\"\n\t\t\t\t\t\t\"config\"\t\t\"\"\n\t\t\t\t\t\t\"priority\"\t\t\"250\"\n\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n",
        )
        .unwrap();

        // Inserir
        assert!(set_compat_tool_mapping_in_config_vdf(&cfg_vdf, "200", Some("proton_experimental")).unwrap());
        let mappings = parse_compat_tool_mappings(&cfg_vdf);
        assert!(mappings.contains(&("200".to_string(), "proton_experimental".to_string())));

        // Atualizar
        assert!(set_compat_tool_mapping_in_config_vdf(&cfg_vdf, "200", Some("custom_ge")).unwrap());
        assert!(!set_compat_tool_mapping_in_config_vdf(&cfg_vdf, "200", Some("custom_ge")).unwrap());
        let mappings2 = parse_compat_tool_mappings(&cfg_vdf);
        assert!(mappings2.contains(&("200".to_string(), "custom_ge".to_string())));

        // Remover
        assert!(set_compat_tool_mapping_in_config_vdf(&cfg_vdf, "200", None).unwrap());
        let mappings3 = parse_compat_tool_mappings(&cfg_vdf);
        assert!(!mappings3.iter().any(|(id, _)| id == "200"));
        assert!(mappings3.contains(&("100".to_string(), "proton_9".to_string())));
    }

    #[test]
    fn extract_vdf_kv_preserves_utf8_characters() {
        let line = "\t\"name\"\t\t\"LEGO® Harry Potter: Years 1-4 — Edição Especial\"";
        assert_eq!(
            extract_vdf_kv(line, "name"),
            Some("LEGO® Harry Potter: Years 1-4 — Edição Especial".to_string())
        );
        let escaped = "\t\"name\"\t\t\"Pokémon \\\"Gold\\\"\"";
        assert_eq!(
            extract_vdf_kv(escaped, "name"),
            Some("Pokémon \"Gold\"".to_string())
        );
    }
}
