use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use serde_json::Value;

use crate::domain::models::LudusaviMatchDto;
use crate::infrastructure::local::pc_agent::sanitize_std_command;
use crate::infrastructure::local::tools_manager::resolve_persistent_tool;

const MAX_MATCHES: usize = 3;

fn normalize_for_match(input: &str) -> String {
    input
        .to_lowercase()
        .chars()
        .map(|c| if c.is_alphanumeric() { c } else { ' ' })
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

fn score_title(query_norm: &str, candidate: &str) -> (i64, bool) {
    let cand_norm = normalize_for_match(candidate);
    if cand_norm.is_empty() || query_norm.is_empty() {
        return (0, false);
    }
    if cand_norm == query_norm {
        return (100, true);
    }
    if cand_norm.contains(query_norm) || query_norm.contains(&cand_norm) {
        let len_diff = (cand_norm.len() as i64 - query_norm.len() as i64).abs();
        return ((85 - len_diff.min(35)).max(40), false);
    }
    let q_words: Vec<&str> = query_norm.split_whitespace().collect();
    let c_words: Vec<&str> = cand_norm.split_whitespace().collect();
    if q_words.is_empty() {
        return (0, false);
    }
    let hits = q_words
        .iter()
        .filter(|w| c_words.iter().any(|cw| cw == *w))
        .count();
    if hits == 0 {
        return (0, false);
    }
    let ratio = (hits as f64 / q_words.len() as f64) * 75.0;
    (ratio.round() as i64, false)
}

fn parse_ludusavi_find_output(stdout: &str, query: &str) -> Vec<LudusaviMatchDto> {
    let Ok(val) = serde_json::from_str::<Value>(stdout) else {
        return Vec::new();
    };
    let Some(games) = val.get("games").and_then(Value::as_object) else {
        return Vec::new();
    };
    let q_norm = normalize_for_match(query);
    let mut matches: Vec<LudusaviMatchDto> = games
        .keys()
        .map(|title| {
            let (score, exact) = score_title(&q_norm, title);
            LudusaviMatchDto {
                title: title.clone(),
                exact,
                score: score.max(50),
                source: "ludusavi_cli".to_string(),
            }
        })
        .collect();
    matches.sort_by(|a, b| b.score.cmp(&a.score).then_with(|| a.title.cmp(&b.title)));
    matches.truncate(MAX_MATCHES);
    matches
}

const MAX_INSTALL_ROOT_LEVELS: usize = 4;

const CONTAINER_DIR_NAMES: &[&str] = &[
    "pc-games",
    "recomps",
    "prefixes",
    "memcardlibrary",
    "steamapps",
    "common",
    "games",
    "downloads",
    "desktop",
    "documents",
];

fn unquote_yaml_scalar(raw: &str) -> String {
    let trimmed = raw.trim();
    if let Some(inner) = trimmed
        .strip_prefix('"')
        .and_then(|s| s.strip_suffix('"'))
    {
        return inner
            .replace("\\\\", "\\")
            .replace("\\\"", "\"");
    }
    if let Some(inner) = trimmed
        .strip_prefix('\'')
        .and_then(|s| s.strip_suffix('\''))
    {
        return inner.replace("''", "'");
    }
    trimmed.to_string()
}

fn find_manifest_in_dir(dir: &Path) -> Option<PathBuf> {
    let primary = dir.join("manifest.yaml");
    if primary.is_file() {
        return Some(primary);
    }
    let entries = fs::read_dir(dir).ok()?;
    for entry in entries.flatten() {
        let p = entry.path();
        if p.extension().and_then(|s| s.to_str()) == Some("yaml")
            && p.file_name()
                .and_then(|s| s.to_str())
                .is_some_and(|n| n.to_ascii_lowercase().contains("manifest"))
            && p.is_file()
        {
            return Some(p);
        }
    }
    None
}

fn find_local_ludusavi_manifest_yaml() -> Option<PathBuf> {
    let home = std::env::var_os("HOME").map(PathBuf::from);
    let config_base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home.as_ref().map(|h| h.join(".config")));
    if let Some(base) = config_base {
        if let Some(found) = find_manifest_in_dir(&base.join("ludusavi")) {
            return Some(found);
        }
    }
    let cache_base = std::env::var_os("XDG_CACHE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| home.map(|h| h.join(".cache")));
    if let Some(base) = cache_base {
        if let Some(found) = find_manifest_in_dir(&base.join("ludusavi")) {
            return Some(found);
        }
    }
    None
}

fn extract_install_relative_subpath(manifest_file_path: &str) -> Option<String> {
    let norm = manifest_file_path.replace('\\', "/");
    let low = norm.to_ascii_lowercase();
    let rest = if let Some(after) = low.strip_prefix("<root>/steamapps/common/") {
        let slash_idx = after.find('/')?;
        let byte_start = "<root>/steamapps/common/".len() + slash_idx + 1;
        &norm[byte_start..]
    } else if low.starts_with("<base>/") {
        &norm["<base>/".len()..]
    } else {
        return None;
    };

    let clean = rest.trim().trim_start_matches('/').trim_end_matches('/');
    if clean.is_empty() || clean == "." {
        return None;
    }
    for part in clean.split('/') {
        if part == ".." || part.contains('\0') {
            return None;
        }
    }
    Some(clean.to_string())
}

fn has_wildcard(s: &str) -> bool {
    s.contains('*') || s.contains('?') || s.contains('[')
}

fn simple_glob_match_ci(pattern: &str, text: &str) -> bool {
    let p: Vec<char> = pattern.to_ascii_lowercase().chars().collect();
    let t: Vec<char> = text.to_ascii_lowercase().chars().collect();
    let (mut pi, mut ti) = (0usize, 0usize);
    let mut star_pi: Option<usize> = None;
    let mut star_ti: usize = 0;

    while ti < t.len() {
        if pi < p.len() && (p[pi] == '?' || p[pi] == t[ti]) {
            pi += 1;
            ti += 1;
        } else if pi < p.len() && p[pi] == '*' {
            star_pi = Some(pi);
            star_ti = ti;
            pi += 1;
        } else if let Some(sp) = star_pi {
            pi = sp + 1;
            star_ti += 1;
            ti = star_ti;
        } else {
            return false;
        }
    }
    while pi < p.len() && p[pi] == '*' {
        pi += 1;
    }
    pi == p.len()
}

fn is_within_root_safe(root: &Path, candidate: &Path) -> bool {
    let Ok(canon_root) = fs::canonicalize(root) else {
        return candidate.starts_with(root);
    };
    let Ok(canon_cand) = fs::canonicalize(candidate) else {
        return false;
    };
    canon_cand.starts_with(&canon_root)
}

fn resolve_segment_ci(parent: &Path, segment: &str) -> Option<PathBuf> {
    let exact = parent.join(segment);
    if let Ok(meta) = fs::symlink_metadata(&exact) {
        if !meta.file_type().is_symlink() {
            return Some(exact);
        }
        return None;
    }
    let want_low = segment.to_ascii_lowercase();
    let entries = fs::read_dir(parent).ok()?;
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.to_ascii_lowercase() == want_low {
            let p = entry.path();
            if fs::symlink_metadata(&p)
                .map(|m| !m.file_type().is_symlink())
                .unwrap_or(false)
            {
                return Some(p);
            }
        }
    }
    None
}

fn collect_candidate_install_roots(exe_path: &str) -> Vec<PathBuf> {
    let clean = exe_path.trim().trim_matches('"').trim();
    if clean.is_empty() {
        return Vec::new();
    }
    let p = Path::new(clean);
    let Some(mut cur) = p.parent().map(Path::to_path_buf) else {
        return Vec::new();
    };
    let home = std::env::var_os("HOME")
        .map(PathBuf::from)
        .and_then(|h| fs::canonicalize(&h).ok().or(Some(h)));
    let mut roots = Vec::new();
    for _ in 0..MAX_INSTALL_ROOT_LEVELS {
        let name_low = cur
            .file_name()
            .and_then(|s| s.to_str())
            .map(|s| s.to_ascii_lowercase())
            .unwrap_or_default();
        if cur.parent().is_none() || CONTAINER_DIR_NAMES.contains(&name_low.as_str()) {
            break;
        }
        if let Some(ref h) = home {
            if &cur == h
                || fs::canonicalize(&cur)
                    .ok()
                    .is_some_and(|c| c == *h)
            {
                break;
            }
        }
        roots.push(cur.clone());
        let Some(parent) = cur.parent() else {
            break;
        };
        cur = parent.to_path_buf();
    }
    roots
}

fn resolve_subpath_under_root(
    root: &Path,
    raw_subpath: &str,
    existing_only: bool,
) -> Vec<String> {
    let mut sub = raw_subpath.replace('\\', "/").trim().trim_matches('/').to_string();
    if sub.is_empty() || sub == "." || sub == "*" || sub == "**" {
        return Vec::new();
    }

    // Trailing `/*` or `/**` -> parent directory, never the game root itself.
    let mut stripped_dir_glob = false;
    while sub.ends_with("/**") || sub.ends_with("/*") {
        let cut = if sub.ends_with("/**") { 3 } else { 2 };
        sub.truncate(sub.len() - cut);
        sub = sub.trim_end_matches('/').to_string();
        stripped_dir_glob = true;
    }
    if sub.is_empty() || sub == "." || sub == "*" || sub == "**" {
        return Vec::new();
    }

    if !has_wildcard(&sub) {
        let segments: Vec<&str> = sub.split('/').filter(|s| !s.is_empty() && *s != ".").collect();
        if segments.is_empty() || segments.contains(&"..") {
            return Vec::new();
        }
        let mut cur = root.to_path_buf();
        let mut found = true;
        for seg in &segments {
            if let Some(next) = resolve_segment_ci(&cur, seg) {
                cur = next;
            } else {
                found = false;
                break;
            }
        }
        if found && is_within_root_safe(root, &cur) && (cur.is_dir() || cur.is_file()) {
            return vec![cur.to_string_lossy().into_owned()];
        }
        if !existing_only && !stripped_dir_glob && root.is_dir() {
            let joined = segments.iter().fold(root.to_path_buf(), |acc, s| acc.join(s));
            if joined != root {
                return vec![joined.to_string_lossy().into_owned()];
            }
        }
        return Vec::new();
    }

    // Wildcard only allowed in the final segment (e.g. `Saves/*.sav` or `*.bepis`).
    let segments: Vec<&str> = sub.split('/').filter(|s| !s.is_empty() && *s != ".").collect();
    if segments.is_empty() || segments.contains(&"..") {
        return Vec::new();
    }
    let last_seg = segments[segments.len() - 1];
    let parent_segs = &segments[..segments.len() - 1];
    if parent_segs.iter().any(|s| has_wildcard(s)) || !root.is_dir() {
        return Vec::new();
    }
    let mut parent = root.to_path_buf();
    for seg in parent_segs {
        let Some(next) = resolve_segment_ci(&parent, seg) else {
            return Vec::new();
        };
        parent = next;
    }
    if !parent.is_dir() || !is_within_root_safe(root, &parent) {
        return Vec::new();
    }
    let Ok(entries) = fs::read_dir(&parent) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for entry in entries.flatten() {
        let fname = entry.file_name().to_string_lossy().into_owned();
        if !simple_glob_match_ci(last_seg, &fname) {
            continue;
        }
        let p = entry.path();
        if let Ok(meta) = fs::symlink_metadata(&p) {
            if !meta.file_type().is_symlink()
                && meta.is_file()
                && is_within_root_safe(root, &p)
            {
                out.push(p.to_string_lossy().into_owned());
            }
        }
    }
    out.sort();
    out
}

fn leading_spaces(line: &str) -> usize {
    line.bytes().take_while(|&b| b == b' ').count()
}

fn flush_manifest_file_entry(
    pending: &mut Option<(String, bool, Vec<String>)>,
    out_subpaths: &mut Vec<String>,
) {
    if let Some((path, _in_tags, tags)) = pending.take() {
        let keep = tags.is_empty() || tags.iter().any(|t| t.eq_ignore_ascii_case("save"));
        if keep {
            if let Some(sub) = extract_install_relative_subpath(&path) {
                if !out_subpaths.iter().any(|x| x.eq_ignore_ascii_case(&sub)) {
                    out_subpaths.push(sub);
                }
            }
        }
    }
}

/// Faz uma única passada streaming em `manifest.yaml` para resolver subpastas de save
/// (`<root>/steamapps/common/<dir>/<subpath>` e `<base>/<subpath>`) em relação ao `exe_path`.
pub fn resolve_install_dir_save_paths_batch_in_manifest(
    manifest_path: &Path,
    queries: &[(String, String)],
    existing_only: bool,
) -> Vec<Vec<String>> {
    if queries.is_empty() || !manifest_path.is_file() {
        return vec![Vec::new(); queries.len()];
    }

    let mut exact_targets: std::collections::HashMap<String, Vec<usize>> =
        std::collections::HashMap::new();
    let mut canon_targets: std::collections::HashMap<String, Vec<usize>> =
        std::collections::HashMap::new();
    for (idx, (game_name, _exe_path)) in queries.iter().enumerate() {
        let clean = game_name.trim().to_ascii_lowercase();
        if !clean.is_empty() {
            exact_targets.entry(clean).or_default().push(idx);
        }
        let canon = crate::domain::game_name::canonical_game_key(game_name);
        if !canon.is_empty() {
            canon_targets.entry(canon).or_default().push(idx);
        }
    }

    let Ok(file) = fs::File::open(manifest_path) else {
        return vec![Vec::new(); queries.len()];
    };
    use std::io::{BufRead, BufReader};
    let reader = BufReader::new(file);

    let mut subpaths_per_query: Vec<Vec<String>> = vec![Vec::new(); queries.len()];
    let mut matched_indices: Vec<usize> = Vec::new();
    let mut in_files = false;
    let mut files_indent = 0usize;
    let mut file_entry_indent: Option<usize> = None;
    let mut pending_file: Option<(String, bool, Vec<String>)> = None;

    let commit_current_game = |matched: &mut Vec<usize>,
                               pending: &mut Option<(String, bool, Vec<String>)>,
                               subpaths_buf: &mut Vec<String>,
                               dest: &mut [Vec<String>]| {
        flush_manifest_file_entry(pending, subpaths_buf);
        if !matched.is_empty() && !subpaths_buf.is_empty() {
            for &qi in matched.iter() {
                for sp in subpaths_buf.iter() {
                    if !dest[qi].iter().any(|x| x.eq_ignore_ascii_case(sp)) {
                        dest[qi].push(sp.clone());
                    }
                }
            }
        }
        matched.clear();
        subpaths_buf.clear();
    };

    let mut current_game_subpaths: Vec<String> = Vec::new();

    for line_res in reader.lines() {
        let Ok(line) = line_res else { break };
        if line.is_empty() || line.starts_with('#') || line.trim().is_empty() {
            continue;
        }
        let indent = leading_spaces(&line);
        let trimmed = line.trim();

        // New top-level game key
        if indent == 0 && !line.starts_with('-') && !line.starts_with('\t') {
            commit_current_game(
                &mut matched_indices,
                &mut pending_file,
                &mut current_game_subpaths,
                &mut subpaths_per_query,
            );
            in_files = false;
            file_entry_indent = None;

            let Some(raw_key) = trimmed.strip_suffix(':') else {
                continue;
            };
            let title = unquote_yaml_scalar(raw_key);
            if title.is_empty() || title.starts_with("http") {
                continue;
            }
            let exact_low = title.trim().to_ascii_lowercase();
            let canon = crate::domain::game_name::canonical_game_key(&title);
            let mut hits = Vec::new();
            if let Some(list) = exact_targets.get(&exact_low) {
                hits.extend(list.iter().copied());
            }
            if let Some(list) = canon_targets.get(&canon) {
                for &qi in list {
                    if !hits.contains(&qi) {
                        hits.push(qi);
                    }
                }
            }
            matched_indices = hits;
            continue;
        }

        if matched_indices.is_empty() {
            continue;
        }

        if indent <= files_indent && in_files {
            flush_manifest_file_entry(&mut pending_file, &mut current_game_subpaths);
            in_files = false;
            file_entry_indent = None;
        }

        if !in_files {
            if indent == 2 && trimmed == "files:" {
                in_files = true;
                files_indent = indent;
                file_entry_indent = None;
            }
            continue;
        }

        // Inside `files:` block
        if file_entry_indent.is_none() {
            file_entry_indent = Some(indent);
        }
        let entry_ind = file_entry_indent.unwrap();
        if indent == entry_ind && trimmed.ends_with(':') && !trimmed.starts_with('-') {
            flush_manifest_file_entry(&mut pending_file, &mut current_game_subpaths);
            let raw_path = trimmed.strip_suffix(':').unwrap_or("");
            let path_str = unquote_yaml_scalar(raw_path);
            pending_file = Some((path_str, false, Vec::new()));
            continue;
        }

        if let Some((ref _path, ref mut in_tags, ref mut tags)) = pending_file {
            if indent > entry_ind {
                if trimmed == "tags:" {
                    *in_tags = true;
                } else if let Some(rest) = trimmed.strip_prefix("tags:") {
                    *in_tags = false;
                    let inline = rest.trim();
                    if let Some(inner) = inline
                        .strip_prefix('[')
                        .and_then(|s| s.strip_suffix(']'))
                    {
                        for item in inner.split(',') {
                            let t = unquote_yaml_scalar(item);
                            if !t.is_empty() {
                                tags.push(t);
                            }
                        }
                    }
                } else if *in_tags && trimmed.starts_with('-') {
                    let t = unquote_yaml_scalar(trimmed.trim_start_matches('-'));
                    if !t.is_empty() {
                        tags.push(t);
                    }
                } else if trimmed.ends_with(':') && !trimmed.starts_with('-') {
                    *in_tags = false;
                }
            }
        }
    }

    commit_current_game(
        &mut matched_indices,
        &mut pending_file,
        &mut current_game_subpaths,
        &mut subpaths_per_query,
    );

    let mut results: Vec<Vec<String>> = Vec::with_capacity(queries.len());
    for (idx, (_game_name, exe_path)) in queries.iter().enumerate() {
        let subpaths = &subpaths_per_query[idx];
        if subpaths.is_empty() {
            results.push(Vec::new());
            continue;
        }
        let candidate_roots = collect_candidate_install_roots(exe_path);
        if candidate_roots.is_empty() {
            results.push(Vec::new());
            continue;
        }
        let mut resolved = Vec::new();
        for sp in subpaths {
            let mut matched_existing = false;
            for root in &candidate_roots {
                let hits = resolve_subpath_under_root(root, sp, true);
                if !hits.is_empty() {
                    matched_existing = true;
                    for h in hits {
                        if !resolved.iter().any(|x| x == &h) {
                            resolved.push(h);
                        }
                    }
                    break;
                }
            }
            if !matched_existing && !existing_only {
                let hits = resolve_subpath_under_root(&candidate_roots[0], sp, false);
                for h in hits {
                    if !resolved.iter().any(|x| x == &h) {
                        resolved.push(h);
                    }
                }
            }
        }
        results.push(resolved);
    }

    results
}

pub fn resolve_install_dir_save_paths_in_manifest(
    manifest_path: &Path,
    game_name: &str,
    exe_path: &str,
    existing_only: bool,
) -> Vec<String> {
    resolve_install_dir_save_paths_batch_in_manifest(
        manifest_path,
        &[(game_name.to_string(), exe_path.to_string())],
        existing_only,
    )
    .into_iter()
    .next()
    .unwrap_or_default()
}

pub fn resolve_install_dir_save_paths_batch(
    queries: &[(String, String)],
    existing_only: bool,
) -> Vec<Vec<String>> {
    let Some(manifest_path) = find_local_ludusavi_manifest_yaml() else {
        return vec![Vec::new(); queries.len()];
    };
    resolve_install_dir_save_paths_batch_in_manifest(&manifest_path, queries, existing_only)
}

pub fn resolve_install_dir_save_paths(
    game_name: &str,
    exe_path: &str,
    existing_only: bool,
) -> Vec<String> {
    let Some(manifest_path) = find_local_ludusavi_manifest_yaml() else {
        return Vec::new();
    };
    resolve_install_dir_save_paths_in_manifest(&manifest_path, game_name, exe_path, existing_only)
}

fn scan_manifest_yaml_for_titles(manifest_path: &Path, query: &str) -> Vec<LudusaviMatchDto> {
    let Ok(content) = fs::read_to_string(manifest_path) else {
        return Vec::new();
    };
    let q_norm = normalize_for_match(query);
    if q_norm.is_empty() {
        return Vec::new();
    }
    let mut scored = Vec::new();
    for line in content.lines() {
        if line.is_empty()
            || line.starts_with(' ')
            || line.starts_with('\t')
            || line.starts_with('#')
            || line.starts_with('-')
        {
            continue;
        }
        let Some(raw_key) = line.strip_suffix(':') else {
            continue;
        };
        let title = raw_key
            .trim()
            .trim_matches('"')
            .trim_matches('\'')
            .replace("\\\"", "\"");
        if title.is_empty() || title.starts_with("http") {
            continue;
        }
        let (score, exact) = score_title(&q_norm, &title);
        if score >= 40 {
            scored.push(LudusaviMatchDto {
                title,
                exact,
                score,
                source: "manifest_cache".to_string(),
            });
        }
    }
    scored.sort_by(|a, b| b.score.cmp(&a.score).then_with(|| a.title.cmp(&b.title)));
    scored.truncate(MAX_MATCHES);
    scored
}

fn run_ludusavi_find(bin: &Path, query: &str, mode_flag: &str) -> Vec<LudusaviMatchDto> {
    let mut cmd = Command::new(bin);
    sanitize_std_command(&mut cmd);
    cmd.args([
        "--no-manifest-update",
        "find",
        "--api",
        "--multiple",
        mode_flag,
        query,
    ])
    .stdin(Stdio::null())
    .stdout(Stdio::piped())
    .stderr(Stdio::null());
    let Ok(output) = cmd.output() else {
        return Vec::new();
    };
    let stdout = String::from_utf8_lossy(&output.stdout);
    parse_ludusavi_find_output(&stdout, query)
}

/// Consulta o manifesto local do Ludusavi para sugerir até 3 títulos canônicos antes do 1º save.
pub fn lookup_ludusavi_titles(query: &str, resource_dir: Option<&Path>) -> Vec<LudusaviMatchDto> {
    let clean = query.trim();
    if clean.is_empty() {
        return Vec::new();
    }

    if let Some(bin) = resolve_persistent_tool("ludusavi", resource_dir).path {
        let mut results = run_ludusavi_find(&bin, clean, "--normalized");
        if results.is_empty() {
            results = run_ludusavi_find(&bin, clean, "--fuzzy");
        }
        if !results.is_empty() {
            return results;
        }
    }

    if let Some(manifest_path) = find_local_ludusavi_manifest_yaml() {
        return scan_manifest_yaml_for_titles(&manifest_path, clean);
    }

    Vec::new()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scores_and_parses_ludusavi_find_and_manifest_yaml() {
        let json = r#"{
            "games": {
                "Sample Quest II": {},
                "Sample Quest": {},
                "Unrelated": {}
            }
        }"#;
        let parsed = parse_ludusavi_find_output(json, "Sample Quest");
        assert_eq!(parsed.len(), 3);
        assert_eq!(parsed[0].title, "Sample Quest");
        assert!(parsed[0].exact);

        let tmp = tempfile::tempdir().unwrap();
        let manifest = tmp.path().join("manifest.yaml");
        fs::write(
            &manifest,
            "---\n\"Sample Quest\":\n  files: {}\nSample Quest Deluxe:\n  files: {}\nOther Game:\n  files: {}\n",
        )
        .unwrap();
        let hits = scan_manifest_yaml_for_titles(&manifest, "sample quest");
        assert_eq!(hits.len(), 2);
        assert_eq!(hits[0].title, "Sample Quest");
        assert_eq!(hits[0].source, "manifest_cache");
    }

    #[test]
    fn resolves_steamapps_common_and_base_save_paths_relative_to_exe() {
        let tmp = tempfile::tempdir().unwrap();
        let manifest = tmp.path().join("manifest.yaml");
        fs::write(
            &manifest,
            r#"---
Ultrakill:
  files:
    "<root>/steamapps/common/ULTRAKILL/Saves":
      tags:
        - save
      when:
        - os: windows
          store: steam
        - os: linux
          store: steam
BaseGame:
  files:
    "<base>/saves":
      tags:
        - save
    "<base>/options.ron":
      tags:
        - config
NestedGame:
  files:
    "<base>/Saves/*":
      tags:
        - save
    "<base>/*.bepis":
      tags:
        - save
RootWildcardOnly:
  files:
    "<base>/*":
      tags:
        - save
"#,
        )
        .unwrap();

        // 1. Ultrakill non-steam install
        let uk_root = tmp.path().join("MemCardLibrary/pc-games/ULTRAKILL");
        let uk_saves = uk_root.join("Saves/Slot1");
        fs::create_dir_all(&uk_saves).unwrap();
        let uk_exe = uk_root.join("ULTRAKILL.exe");
        fs::write(&uk_exe, b"MZ").unwrap();
        fs::write(uk_saves.join("generalprogress.bepis"), b"save").unwrap();

        let uk_res = resolve_install_dir_save_paths_in_manifest(
            &manifest,
            "Ultrakill",
            &uk_exe.to_string_lossy(),
            true,
        );
        assert_eq!(uk_res, vec![uk_root.join("Saves").to_string_lossy().into_owned()]);

        // 2. <base>/saves case-insensitive + ignores config tag
        let bg_root = tmp.path().join("MemCardLibrary/pc-games/BaseGame");
        fs::create_dir_all(bg_root.join("Saves")).unwrap();
        fs::write(bg_root.join("options.ron"), b"cfg").unwrap();
        let bg_exe = bg_root.join("BaseGame.exe");
        fs::write(&bg_exe, b"MZ").unwrap();

        let bg_res = resolve_install_dir_save_paths_in_manifest(
            &manifest,
            "BaseGame",
            &bg_exe.to_string_lossy(),
            true,
        );
        assert_eq!(bg_res, vec![bg_root.join("Saves").to_string_lossy().into_owned()]);

        // 3. Nested exe + wildcards (`Saves/*` -> parent dir, `*.bepis` -> matching file)
        let ng_root = tmp.path().join("MemCardLibrary/pc-games/NestedGame");
        fs::create_dir_all(ng_root.join("Binaries/Win64")).unwrap();
        fs::create_dir_all(ng_root.join("Saves")).unwrap();
        let ng_exe = ng_root.join("Binaries/Win64/Game.exe");
        fs::write(&ng_exe, b"MZ").unwrap();
        let ng_bepis = ng_root.join("progress.bepis");
        fs::write(&ng_bepis, b"ok").unwrap();

        let ng_res = resolve_install_dir_save_paths_in_manifest(
            &manifest,
            "NestedGame",
            &ng_exe.to_string_lossy(),
            true,
        );
        assert_eq!(
            ng_res,
            vec![
                ng_root.join("Saves").to_string_lossy().into_owned(),
                ng_bepis.to_string_lossy().into_owned(),
            ]
        );

        // 4. `<base>/*` must never return the game root itself
        let rw_res = resolve_install_dir_save_paths_in_manifest(
            &manifest,
            "RootWildcardOnly",
            &bg_exe.to_string_lossy(),
            true,
        );
        assert!(rw_res.is_empty());

        // 5. existing_only=false returns expected install dir path for cross-PC restore
        let missing_root = tmp.path().join("MemCardLibrary/pc-games/UK_New");
        fs::create_dir_all(&missing_root).unwrap();
        let missing_exe = missing_root.join("ULTRAKILL.exe");
        fs::write(&missing_exe, b"MZ").unwrap();
        let uk_missing = resolve_install_dir_save_paths_in_manifest(
            &manifest,
            "Ultrakill",
            &missing_exe.to_string_lossy(),
            false,
        );
        assert_eq!(
            uk_missing,
            vec![missing_root.join("Saves").to_string_lossy().into_owned()]
        );
    }
}
