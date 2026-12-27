use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use crate::domain::errors::{AppResult, DomainError};
use crate::domain::models::{LibraryStatus, StorageLibraryDto, StorageLibrarySyncResultDto};
use crate::infrastructure::filesystem::atomic::{atomic_write_string, create_timestamped_backup};
use crate::infrastructure::local::pc_agent::home_dir;

use super::{LIBRARY_DIR_NAME, SUBDIR_PC_GAMES, SUBDIR_PREFIXES, SUBDIR_RECOMPS, SUBDIR_STAGING};

const MEMCARD_MANAGED_MARKER: &str = "# memcard-managed";

#[derive(Debug, Clone)]
pub struct AgentConfigPaths {
    pub ludusavi_config: PathBuf,
    pub switch_sync_config: PathBuf,
    pub pc_sync_config: PathBuf,
}

impl AgentConfigPaths {
    pub fn from_env() -> Self {
        let xdg_config = std::env::var_os("XDG_CONFIG_HOME")
            .filter(|v| !v.is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| home_dir().join(".config"));
        Self {
            ludusavi_config: xdg_config.join("ludusavi/config.yaml"),
            switch_sync_config: xdg_config.join("memcard/switch-sync.json"),
            pc_sync_config: xdg_config.join("memcard-pc-sync/config.json"),
        }
    }
}

fn yaml_quote_single(value: &str) -> String {
    let needs_quote = value.is_empty()
        || value.chars().any(|c| {
            c.is_whitespace()
                || matches!(
                    c,
                    ':' | '#' | '[' | ']' | '{' | '}' | ',' | '&' | '*' | '?' | '|' | '-' | '<'
                        | '>' | '=' | '!' | '%' | '@' | '`' | '"' | '\''
                )
        });
    if !needs_quote {
        value.to_string()
    } else {
        format!("'{}'", value.replace('\'', "''"))
    }
}

fn unquote_yaml_value(raw: &str) -> String {
    let trimmed = raw.trim();
    if let Some(rest) = trimmed.strip_prefix('\'') {
        let mut out = String::new();
        let mut chars = rest.chars().peekable();
        while let Some(ch) = chars.next() {
            if ch == '\'' {
                if chars.peek() == Some(&'\'') {
                    out.push('\'');
                    chars.next();
                } else {
                    return out;
                }
            } else {
                out.push(ch);
            }
        }
        return out;
    }
    if let Some(rest) = trimmed.strip_prefix('"') {
        let mut out = String::new();
        let mut chars = rest.chars();
        while let Some(ch) = chars.next() {
            if ch == '\\' {
                if let Some(esc) = chars.next() {
                    out.push(esc);
                }
            } else if ch == '"' {
                return out;
            } else {
                out.push(ch);
            }
        }
        return out;
    }
    // Remove eventual comentário inline após espaço.
    if let Some(pos) = trimmed.find(" #") {
        return trimmed[..pos].trim().to_string();
    }
    trimmed.to_string()
}

fn collect_ludusavi_managed_roots(libraries: &[StorageLibraryDto]) -> Vec<(String, String)> {
    let mut result = Vec::new();
    let mut seen = BTreeSet::new();

    for lib in libraries {
        if lib.status != LibraryStatus::Online {
            continue;
        }
        let root = Path::new(&lib.root_path);
        if lib.subdirs.pc_games {
            let pc_games = root.join(SUBDIR_PC_GAMES);
            if pc_games.is_dir() {
                let p = pc_games.to_string_lossy().into_owned();
                if seen.insert(("other".to_string(), p.clone())) {
                    result.push(("other".to_string(), p));
                }
            }
        }
        if lib.subdirs.prefixes {
            let prefixes_dir = root.join(SUBDIR_PREFIXES);
            if let Ok(entries) = fs::read_dir(&prefixes_dir) {
                let mut pfx_paths = Vec::new();
                for entry in entries.flatten() {
                    let name = entry.file_name().to_string_lossy().into_owned();
                    if name.starts_with('.') {
                        continue;
                    }
                    let pfx = entry.path().join("pfx");
                    if pfx.is_dir() {
                        pfx_paths.push(pfx.to_string_lossy().into_owned());
                    }
                }
                pfx_paths.sort();
                for p in pfx_paths {
                    if seen.insert(("otherWine".to_string(), p.clone())) {
                        result.push(("otherWine".to_string(), p));
                    }
                }
            }
        }
    }
    result
}

fn is_root_path_in_yaml_line(line: &str) -> Option<String> {
    let trimmed = line.trim();
    let key_part = trimmed.strip_prefix("- ").unwrap_or(trimmed).trim();
    if let Some(rest) = key_part.strip_prefix("path:") {
        return Some(unquote_yaml_value(rest));
    }
    None
}

fn format_managed_root_entry(store: &str, path: &str) -> String {
    format!(
        "  - path: {} {MEMCARD_MANAGED_MARKER}\n    store: {store}\n",
        yaml_quote_single(path)
    )
}

fn update_ludusavi_yaml(content: &str, desired_roots: &[(String, String)]) -> (String, usize) {
    let had_trailing_newline = content.ends_with('\n');
    let lines: Vec<&str> = if content.is_empty() {
        Vec::new()
    } else {
        content.lines().collect()
    };

    let mut roots_start: Option<usize> = None;
    let mut roots_inline_empty = false;
    let mut roots_end: usize = lines.len();

    for (idx, line) in lines.iter().enumerate() {
        if roots_start.is_none() {
            let t = line.trim_end();
            if t == "roots:" {
                roots_start = Some(idx);
            } else if t.starts_with("roots:") {
                let after = t.trim_start_matches("roots:").trim();
                if after == "[]" {
                    roots_start = Some(idx);
                    roots_inline_empty = true;
                    roots_end = idx + 1;
                    break;
                }
            }
            continue;
        }
        // Dentro da seção roots: termina na próxima chave top-level (não vazia, não comentário, não indentada).
        if !line.trim().is_empty()
            && !line.starts_with(' ')
            && !line.starts_with('\t')
            && !line.trim_start().starts_with('#')
        {
            roots_end = idx;
            break;
        }
    }

    // Preserva blocos manuais (sem MEMCARD_MANAGED_MARKER) e coleta paths existentes.
    let mut existing_manual_lines: Vec<String> = Vec::new();
    let mut existing_manual_paths: BTreeSet<String> = BTreeSet::new();
    let mut existing_managed_paths: BTreeSet<String> = BTreeSet::new();

    if let Some(start) = roots_start {
        if !roots_inline_empty {
            let mut block: Vec<&str> = Vec::new();
            let flush_block = |blk: &[&str],
                               manual_out: &mut Vec<String>,
                               manual_paths: &mut BTreeSet<String>,
                               managed_paths: &mut BTreeSet<String>| {
                if blk.is_empty() {
                    return;
                }
                let is_managed = blk.iter().any(|l| l.contains(MEMCARD_MANAGED_MARKER));
                if is_managed {
                    for l in blk {
                        if let Some(p) = is_root_path_in_yaml_line(l) {
                            managed_paths.insert(p);
                        }
                    }
                } else {
                    for l in blk {
                        if let Some(p) = is_root_path_in_yaml_line(l) {
                            manual_paths.insert(p);
                        }
                        manual_out.push((*l).to_string());
                    }
                }
            };

            let mut leading_comments: Vec<&str> = Vec::new();
            for line in &lines[start + 1..roots_end] {
                let is_item_start = line.starts_with("  - ")
                    || line.starts_with("- ")
                    || line.trim_start().starts_with("- ");
                if is_item_start {
                    if !leading_comments.is_empty() {
                        for c in leading_comments.drain(..) {
                            existing_manual_lines.push(c.to_string());
                        }
                    }
                    flush_block(
                        &block,
                        &mut existing_manual_lines,
                        &mut existing_manual_paths,
                        &mut existing_managed_paths,
                    );
                    block.clear();
                    block.push(*line);
                } else if !block.is_empty() {
                    block.push(*line);
                } else if !line.trim().is_empty() {
                    leading_comments.push(*line);
                }
            }
            flush_block(
                &block,
                &mut existing_manual_lines,
                &mut existing_manual_paths,
                &mut existing_managed_paths,
            );
            for c in leading_comments {
                existing_manual_lines.push(c.to_string());
            }
        }
    }

    let mut managed_entries_text = String::new();
    let mut added_count = 0usize;
    for (store, path) in desired_roots {
        if existing_manual_paths.contains(path) {
            continue;
        }
        if !existing_managed_paths.contains(path) {
            added_count += 1;
        }
        managed_entries_text.push_str(&format_managed_root_entry(store, path));
    }

    let mut rebuilt = Vec::new();
    if let Some(start) = roots_start {
        for line in &lines[..start] {
            rebuilt.push((*line).to_string());
        }
        if existing_manual_lines.is_empty() && managed_entries_text.is_empty() {
            rebuilt.push("roots: []".to_string());
        } else {
            rebuilt.push("roots:".to_string());
            rebuilt.extend(existing_manual_lines);
            if !managed_entries_text.is_empty() {
                for l in managed_entries_text.lines() {
                    rebuilt.push(l.to_string());
                }
            }
        }
        for line in &lines[roots_end..] {
            rebuilt.push((*line).to_string());
        }
    } else {
        for line in &lines {
            rebuilt.push((*line).to_string());
        }
        if !managed_entries_text.is_empty() {
            if !rebuilt.is_empty() && !rebuilt.last().unwrap().is_empty() {
                rebuilt.push(String::new());
            }
            rebuilt.push("roots:".to_string());
            for l in managed_entries_text.lines() {
                rebuilt.push(l.to_string());
            }
        }
    }

    let mut out = rebuilt.join("\n");
    if had_trailing_newline || (!out.is_empty() && roots_start.is_none() && !managed_entries_text.is_empty()) {
        out.push('\n');
    }
    (out, added_count)
}

fn sync_ludusavi(
    libraries: &[StorageLibraryDto],
    config_path: &Path,
) -> AppResult<(bool, usize, Option<String>)> {
    sync_ludusavi_with_extra_prefixes(libraries, &[], config_path)
}

/// Sincroniza raízes das bibliotecas e prefixos Wine/Proton vinculados no `ludusavi/config.yaml`.
pub fn sync_ludusavi_with_extra_prefixes(
    libraries: &[StorageLibraryDto],
    extra_wine_prefixes: &[String],
    config_path: &Path,
) -> AppResult<(bool, usize, Option<String>)> {
    if !config_path.is_file() {
        return Ok((
            false,
            0,
            Some(format!(
                "Ludusavi config não encontrado em {} (pulado).",
                config_path.display()
            )),
        ));
    }
    let original = fs::read_to_string(config_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler config do Ludusavi ({}): {err}",
            config_path.display()
        ))
    })?;
    let mut desired = collect_ludusavi_managed_roots(libraries);
    let mut seen: BTreeSet<(String, String)> = desired.iter().cloned().collect();
    for raw in extra_wine_prefixes {
        let trimmed = raw.trim();
        if trimmed.is_empty() {
            continue;
        }
        let path = Path::new(trimmed);
        let target = if path.join("pfx").is_dir() {
            path.join("pfx")
        } else {
            path.to_path_buf()
        };
        if !target.is_dir() {
            continue;
        }
        let norm = target.to_string_lossy().into_owned();
        if seen.insert(("otherWine".to_string(), norm.clone())) {
            desired.push(("otherWine".to_string(), norm));
        }
    }
    let (updated, added) = update_ludusavi_yaml(&original, &desired);
    if updated == original {
        return Ok((false, 0, None));
    }
    let _ = create_timestamped_backup(config_path, "memcard.bak")?;
    atomic_write_string(config_path, &updated, true)?;
    Ok((true, added, None))
}

fn is_memcard_recomp_root(path: &str) -> bool {
    let norm = path.trim_end_matches('/');
    norm.ends_with(&format!("/{LIBRARY_DIR_NAME}/{SUBDIR_RECOMPS}"))
}

fn sync_switch_sync(
    libraries: &[StorageLibraryDto],
    config_path: &Path,
) -> AppResult<(bool, Option<String>)> {
    if !config_path.is_file() {
        return Ok((
            false,
            Some(format!(
                "switch-sync.json não encontrado em {} (pulado).",
                config_path.display()
            )),
        ));
    }
    let original_raw = fs::read_to_string(config_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler switch-sync.json ({}): {err}",
            config_path.display()
        ))
    })?;
    let mut doc: Value = serde_json::from_str(&original_raw).map_err(|err| {
        DomainError::Validation(format!(
            "switch-sync.json inválido ({}): {err}",
            config_path.display()
        ))
    })?;
    let Some(obj) = doc.as_object_mut() else {
        return Err(DomainError::Validation(
            "switch-sync.json deve conter um objeto JSON na raiz.".to_string(),
        ));
    };

    let online_recomp_roots: Vec<String> = libraries
        .iter()
        .filter(|l| l.status == LibraryStatus::Online && l.subdirs.recomps)
        .map(|l| {
            Path::new(&l.root_path)
                .join(SUBDIR_RECOMPS)
                .to_string_lossy()
                .into_owned()
        })
        .collect();

    let offline_recomp_roots: BTreeSet<String> = libraries
        .iter()
        .filter(|l| l.status != LibraryStatus::Online && l.subdirs.recomps)
        .map(|l| {
            Path::new(&l.root_path)
                .join(SUBDIR_RECOMPS)
                .to_string_lossy()
                .into_owned()
        })
        .collect();

    let current_roots: Vec<String> = obj
        .get("recomp_scan_roots")
        .and_then(Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(Value::as_str)
                .map(ToString::to_string)
                .collect()
        })
        .unwrap_or_default();

    let mut next_roots: Vec<String> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();

    // Mantém raízes manuais e raízes de bibliotecas cadastradas que estejam offline.
    for root in &current_roots {
        let keep = !is_memcard_recomp_root(root)
            || offline_recomp_roots.contains(root)
            || online_recomp_roots.contains(root);
        if keep && seen.insert(root.clone()) {
            next_roots.push(root.clone());
        }
    }
    for root in &online_recomp_roots {
        if seen.insert(root.clone()) {
            next_roots.push(root.clone());
        }
    }

    let mut changed = next_roots != current_roots;
    if changed {
        obj.insert("recomp_scan_roots".to_string(), json!(next_roots));
    }

    if !online_recomp_roots.is_empty()
        && obj.get("auto_scan_mounted_drives").and_then(Value::as_bool) != Some(false)
    {
        obj.insert("auto_scan_mounted_drives".to_string(), Value::Bool(false));
        changed = true;
    }

    if !changed {
        return Ok((false, None));
    }

    let updated = serde_json::to_string_pretty(&doc).map_err(|err| {
        DomainError::Unexpected(format!("Falha ao serializar switch-sync.json: {err}"))
    })? + "\n";
    let _ = create_timestamped_backup(config_path, "memcard.bak")?;
    atomic_write_string(config_path, &updated, true)?;
    Ok((true, None))
}

fn sync_pc_sync_staging(
    libraries: &[StorageLibraryDto],
    config_path: &Path,
) -> AppResult<(bool, Option<String>)> {
    let preferred = libraries
        .iter()
        .filter(|l| l.status == LibraryStatus::Online && l.subdirs.staging)
        .max_by_key(|l| u8::from(l.is_default));

    let Some(lib) = preferred else {
        return Ok((false, None));
    };
    if !config_path.is_file() {
        return Ok((
            false,
            Some(format!(
                "memcard-pc-sync/config.json não encontrado em {} (staging não atualizado).",
                config_path.display()
            )),
        ));
    }
    let original_raw = fs::read_to_string(config_path).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao ler memcard-pc-sync/config.json ({}): {err}",
            config_path.display()
        ))
    })?;
    let mut doc: Value = serde_json::from_str(&original_raw).map_err(|err| {
        DomainError::Validation(format!(
            "memcard-pc-sync/config.json inválido ({}): {err}",
            config_path.display()
        ))
    })?;
    let Some(obj) = doc.as_object_mut() else {
        return Err(DomainError::Validation(
            "memcard-pc-sync/config.json deve conter um objeto JSON na raiz.".to_string(),
        ));
    };
    let target_staging = Path::new(&lib.root_path)
        .join(SUBDIR_STAGING)
        .to_string_lossy()
        .into_owned();
    if obj.get("staging_dir").and_then(Value::as_str) == Some(target_staging.as_str()) {
        return Ok((false, None));
    }
    obj.insert("staging_dir".to_string(), Value::String(target_staging));
    let updated = serde_json::to_string_pretty(&doc).map_err(|err| {
        DomainError::Unexpected(format!(
            "Falha ao serializar memcard-pc-sync/config.json: {err}"
        ))
    })? + "\n";
    let _ = create_timestamped_backup(config_path, "memcard.bak")?;
    atomic_write_string(config_path, &updated, true)?;
    Ok((true, None))
}

pub fn sync_libraries_to_agents(
    libraries: &[StorageLibraryDto],
    paths: &AgentConfigPaths,
) -> AppResult<StorageLibrarySyncResultDto> {
    let mut warnings = Vec::new();
    let (ludusavi_updated, ludusavi_roots_added, w1) =
        sync_ludusavi(libraries, &paths.ludusavi_config)?;
    if let Some(w) = w1 {
        warnings.push(w);
    }
    let (switch_sync_updated, w2) = sync_switch_sync(libraries, &paths.switch_sync_config)?;
    if let Some(w) = w2 {
        warnings.push(w);
    }
    let (pc_sync_staging_updated, w3) = sync_pc_sync_staging(libraries, &paths.pc_sync_config)?;
    if let Some(w) = w3 {
        warnings.push(w);
    }

    Ok(StorageLibrarySyncResultDto {
        ludusavi_updated,
        ludusavi_roots_added,
        switch_sync_updated,
        pc_sync_staging_updated,
        warnings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unquotes_yaml_values_with_inline_comments() {
        assert_eq!(
            unquote_yaml_value("'/mnt/Meu Disco/pc-games' # memcard-managed"),
            "/mnt/Meu Disco/pc-games"
        );
        assert_eq!(
            unquote_yaml_value("\"/mnt/it's/pc-games\" # memcard-managed"),
            "/mnt/it's/pc-games"
        );
        assert_eq!(
            unquote_yaml_value("/mnt/disk/pc-games # memcard-managed"),
            "/mnt/disk/pc-games"
        );
        assert_eq!(
            is_root_path_in_yaml_line("  - path: /home/user/manual-games"),
            Some("/home/user/manual-games".to_string())
        );
        assert_eq!(
            is_root_path_in_yaml_line("    path: '/mnt/My Disk/pc-games' # memcard-managed"),
            Some("/mnt/My Disk/pc-games".to_string())
        );
    }

    #[test]
    fn does_not_duplicate_manual_dash_path_and_counts_only_new_roots() {
        let initial = "\
---
roots:
  - path: /mnt/lib1/pc-games
    store: other
";
        let desired_first = vec![("other".to_string(), "/mnt/lib1/pc-games".to_string())];
        let (out1, added1) = update_ludusavi_yaml(initial, &desired_first);
        assert_eq!(added1, 0);
        assert_eq!(out1, initial);

        let desired_second = vec![
            ("other".to_string(), "/mnt/lib1/pc-games".to_string()),
            ("other".to_string(), "/mnt/lib2/pc-games".to_string()),
        ];
        let (out2, added2) = update_ludusavi_yaml(&out1, &desired_second);
        assert_eq!(added2, 1);
        assert!(out2.contains("/mnt/lib2/pc-games"));

        // Terceira chamada com espaços no caminho e comentário inline deve ser idempotente.
        let desired_third = vec![
            ("other".to_string(), "/mnt/lib1/pc-games".to_string()),
            ("other".to_string(), "/mnt/lib2/pc-games".to_string()),
            ("other".to_string(), "/mnt/My Disk/pc-games".to_string()),
        ];
        let (out3, added3) = update_ludusavi_yaml(&out2, &desired_third);
        assert_eq!(added3, 1);
        let (out4, added4) = update_ludusavi_yaml(&out3, &desired_third);
        assert_eq!(added4, 0);
        assert_eq!(out3, out4);
    }
}
