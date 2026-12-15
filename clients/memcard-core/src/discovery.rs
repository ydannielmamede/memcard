use std::collections::HashSet;
use std::path::{Path, PathBuf};

pub const ANDROID_RECOMP_EXCLUDE_DIRS: &[&str] = &[
    "android",
    "dcim",
    "pictures",
    "movies",
    "music",
    "podcasts",
    "alarms",
    "notifications",
    "ringtones",
    "audiobooks",
    "recordings",
];

const GENERIC_SAVE_FILENAMES: &[&str] = &[
    "save.dat",
    "save.bin",
    "save.sav",
    "save.json",
    "data.sav",
    "data.bin",
    "config.ini",
    "config.json",
    "settings.json",
    "settings.ini",
    "options.ini",
    "options.json",
];

const NAME_STOPWORDS: &[&str] = &[
    "the", "and", "for", "with", "from", "save", "saves", "data", "game", "games", "recomp",
    "port", "switch", "nintendo", "version", "edition", "deluxe", "demo",
];

pub fn is_switch_title_id(name: &str) -> bool {
    name.len() == 16 && name.bytes().all(|b| b.is_ascii_hexdigit())
}

/// Localiza `<root>/<TITLE_ID>` ou `<root>/<profile>/<TITLE_ID>` para emuladores Switch.
pub fn find_emulator_dir_for_title_id(
    root_dir: &Path,
    title_id: &str,
    create_missing: bool,
) -> Option<PathBuf> {
    if !root_dir.is_dir() {
        return None;
    }
    let tid_upper = title_id.to_ascii_uppercase();

    let mut children: Vec<PathBuf> = std::fs::read_dir(root_dir)
        .ok()?
        .filter_map(|e| e.ok().map(|d| d.path()))
        .filter(|p| p.is_dir())
        .collect();
    children.sort();

    // 1. Direto em root_dir/<TITLE_ID>
    for child in &children {
        if let Some(name) = child.file_name().and_then(|s| s.to_str()) {
            if name.to_ascii_uppercase() == tid_upper {
                return Some(child.clone());
            }
        }
    }

    // 2. Dentro de subpasta de perfil (<root>/<profile>/<TITLE_ID>)
    let mut profile_dirs = Vec::new();
    for child in &children {
        let Some(name) = child.file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        if name.starts_with('.') {
            continue;
        }
        if !is_switch_title_id(name) {
            profile_dirs.push(child.clone());
        }
        if let Ok(rd) = std::fs::read_dir(child) {
            let mut subs: Vec<PathBuf> = rd
                .filter_map(|e| e.ok().map(|d| d.path()))
                .filter(|p| p.is_dir())
                .collect();
            subs.sort();
            for sub in subs {
                if let Some(sub_name) = sub.file_name().and_then(|s| s.to_str()) {
                    if sub_name.to_ascii_uppercase() == tid_upper {
                        return Some(sub);
                    }
                }
            }
        }
    }

    // 3. Se create_missing=True, cria sob o primeiro perfil encontrado (ou na raiz)
    if create_missing {
        let base = profile_dirs.first().map(PathBuf::as_path).unwrap_or(root_dir);
        return Some(base.join(&tid_upper));
    }
    None
}

pub fn tokenize_identifier(text: &str) -> HashSet<String> {
    let mut tokens = HashSet::new();
    let mut current = String::new();
    for ch in text.to_lowercase().chars() {
        if ch.is_ascii_alphanumeric() {
            current.push(ch);
        } else {
            if current.len() >= 3 && !NAME_STOPWORDS.contains(&current.as_str()) {
                tokens.insert(current.clone());
            }
            current.clear();
        }
    }
    if current.len() >= 3 && !NAME_STOPWORDS.contains(&current.as_str()) {
        tokens.insert(current);
    }
    tokens
}

pub fn name_affinity_score(game_name: &str, candidate_path: &Path) -> f64 {
    let game_tokens = tokenize_identifier(game_name);
    if game_tokens.is_empty() {
        return 0.0;
    }
    let parts: Vec<String> = candidate_path
        .components()
        .map(|c| c.as_os_str().to_string_lossy().to_lowercase())
        .collect();
    let tail = if parts.len() > 4 {
        &parts[parts.len() - 4..]
    } else {
        &parts[..]
    };
    let joined = tail.join(" ");
    let compact: String = joined.chars().filter(|c| c.is_ascii_alphanumeric()).collect();
    let path_tokens = tokenize_identifier(&joined);

    let mut hits = 0.0f64;
    for tok in &game_tokens {
        if path_tokens.contains(tok) {
            hits += 1.0;
        } else if tok.len() >= 4 && compact.contains(tok) {
            hits += 0.9;
        }
    }
    let denom = game_tokens.len().min(3).max(1) as f64;
    (hits / denom).min(1.0)
}

/// Pontua uma pasta candidata de recomp/port nativo pela assinatura de arquivos + afinidade léxica.
pub fn score_recomp_candidate(
    jksv_folder: &str,
    remote_files: &HashSet<String>,
    cand_dir: &Path,
    cand_files: &HashSet<String>,
) -> (f64, Vec<String>, f64) {
    if remote_files.is_empty() || cand_files.is_empty() {
        return (0.0, Vec::new(), 0.0);
    }
    let mut matched: Vec<String> = remote_files.intersection(cand_files).cloned().collect();
    matched.sort();
    if matched.is_empty() {
        return (0.0, Vec::new(), 0.0);
    }

    let specific_count = matched
        .iter()
        .filter(|f| {
            let base = f.rsplit('/').next().unwrap_or(f).to_lowercase();
            !GENERIC_SAVE_FILENAMES.contains(&base.as_str())
        })
        .count();

    let affinity = name_affinity_score(jksv_folder, cand_dir);
    let overlap_ratio = matched.len() as f64 / remote_files.len().max(1) as f64;

    let high_confidence = (matched.len() >= 2
        && (specific_count >= 1 || affinity >= 0.35 || overlap_ratio >= 0.5))
        || (specific_count >= 1 && affinity >= 0.4);
    if !high_confidence {
        return (0.0, matched, affinity);
    }

    let mut score = specific_count as f64 * 4.0
        + matched.len() as f64 * 2.0
        + overlap_ratio * 3.0
        + affinity * 4.5;
    if matched.iter().any(|f| !f.contains('/')) {
        score += 0.5;
    }
    (score, matched, affinity)
}
