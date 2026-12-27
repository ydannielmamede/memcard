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

fn find_local_ludusavi_manifest_yaml() -> Option<PathBuf> {
    let cache = std::env::var_os("XDG_CACHE_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".cache")))?;
    let primary = cache.join("ludusavi/manifest.yaml");
    if primary.is_file() {
        return Some(primary);
    }
    let mut alt = cache.join("ludusavi");
    if alt.is_dir() {
        if let Ok(entries) = fs::read_dir(&alt) {
            for entry in entries.flatten() {
                let p = entry.path();
                if p.extension().and_then(|s| s.to_str()) == Some("yaml")
                    && p.file_name()
                        .and_then(|s| s.to_str())
                        .map(|n| n.contains("manifest"))
                        .unwrap_or(false)
                {
                    alt = p;
                    return Some(alt);
                }
            }
        }
    }
    None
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
}
