//! Limpeza e normalização canônica de nomes de jogos para evitar duplicações
//! causadas por tags de release/site/repack (ex.: `ULTRAKILL-SteamRIP.com` vs `Ultrakill`).

const KNOWN_MULTI_EXTENSIONS: &[&str] = &[
    ".tar.gz", ".tar.xz", ".tar.zst", ".tar.bz2", ".tgz", ".tbz2", ".txz", ".zip", ".7z", ".rar",
    ".tar", ".exe", ".appimage", ".sh",
];

const KNOWN_RELEASE_DOMAINS: &[&str] = &[
    "steamrip.com",
    "steamunlocked.net",
    "steamgg.net",
    "ankergames.net",
    "ovagames.com",
    "igggames.com",
    "igg-games.com",
    "gog-games.to",
    "gog-games.com",
    "online-fix.me",
    "fitgirl-repacks.site",
    "dodi-repacks.site",
    "cs.rin.ru",
    "elamigos.site",
    "skidrowreloaded.com",
    "skidrowcodex.net",
    "codex-pc.com",
    "gamebounty.world",
    "rexagames.com",
    "pivigames.blog",
    "game3rb.com",
    "cracked-games.org",
    "ipcgames.com",
    "oceanofgames.com",
    "koyso.com",
    "gload.to",
    "torlock.com",
    "1337x.to",
];

const GENERIC_TLDS: &[&str] = &[
    "com", "net", "org", "to", "site", "me", "ru", "gg", "cc", "xyz", "info", "world", "blog",
];

const TRUNCATE_SINGLE_TOKENS: &[&str] = &[
    "steamrip",
    "fitgirl",
    "dodi",
    "elamigos",
    "steamunlocked",
    "steamgg",
    "ankergames",
    "ovagames",
    "igggames",
    "goggames",
    "onlinefix",
    "skidrowreloaded",
    "insaneramzes",
    "xatab",
    "chovka",
    "repack",
    "repacks",
    "preinstalled",
    "cracked",
    "tenoke",
    "codex",
    "hoodlum",
    "razor1911",
    "skidrow",
    "cpy",
    "p2p",
    "dix18",
    "tinyiso",
    "kaos",
    "0xdeadcode",
];

const TRUNCATE_TOKEN_PAIRS: &[(&str, &str)] = &[
    ("online", "fix"),
    ("gog", "games"),
    ("pre", "installed"),
    ("all", "dlc"),
    ("all", "dlcs"),
    ("incl", "dlc"),
    ("incl", "dlcs"),
    ("by", "fitgirl"),
    ("by", "dodi"),
    ("by", "xatab"),
    ("by", "elamigos"),
    ("by", "chovka"),
    ("by", "kaos"),
];

const TRAILING_TECH_TOKENS: &[&str] = &[
    "setup", "install", "installer", "portable", "gog", "win64", "win32", "x64", "x86", "linux",
    "macos", "osx", "arm64", "rune", "plaza", "reloaded", "flt", "empress", "goldberg", "build",
    "update", "hotfix", "patch",
];

fn fold_latin_char(ch: char, out: &mut String) {
    match ch {
        'á' | 'à' | 'â' | 'ã' | 'ä' | 'å' | 'Á' | 'À' | 'Â' | 'Ã' | 'Ä' | 'Å' => out.push('a'),
        'é' | 'è' | 'ê' | 'ë' | 'É' | 'È' | 'Ê' | 'Ë' => out.push('e'),
        'í' | 'ì' | 'î' | 'ï' | 'Í' | 'Ì' | 'Î' | 'Ï' => out.push('i'),
        'ó' | 'ò' | 'ô' | 'õ' | 'ö' | 'Ó' | 'Ò' | 'Ô' | 'Õ' | 'Ö' => out.push('o'),
        'ú' | 'ù' | 'û' | 'ü' | 'Ú' | 'Ù' | 'Û' | 'Ü' => out.push('u'),
        'ç' | 'Ç' => out.push('c'),
        'ñ' | 'Ñ' => out.push('n'),
        'ý' | 'ÿ' | 'Ý' | 'Ÿ' => out.push('y'),
        other => {
            for lc in other.to_lowercase() {
                out.push(lc);
            }
        }
    }
}

fn basic_alnum_key(raw: &str) -> String {
    let mut folded = String::with_capacity(raw.len());
    for ch in raw.chars() {
        fold_latin_char(ch, &mut folded);
    }
    folded
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { ' ' })
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

fn is_separator_char(ch: char) -> bool {
    matches!(ch, '-' | '_' | '.' | ' ' | '\t')
}

fn strip_known_extensions(mut name: String) -> String {
    let lower = name.to_ascii_lowercase();
    for ext in KNOWN_MULTI_EXTENSIONS {
        if lower.ends_with(ext) && name.len() > ext.len() {
            name.truncate(name.len() - ext.len());
            break;
        }
    }
    name
}

fn strip_trailing_domains(mut name: String) -> String {
    loop {
        let trimmed = name.trim_end().to_string();
        if trimmed.len() != name.len() {
            name = trimmed;
        }
        let lower = name.to_ascii_lowercase();
        let mut stripped_any = false;

        // 1. Known release/repack domains (including compound names like gog-games.to, cs.rin.ru)
        for domain in KNOWN_RELEASE_DOMAINS {
            let candidates = [format!("www.{domain}"), (*domain).to_string()];
            for cand in &candidates {
                if lower.ends_with(cand.as_str()) {
                    let prefix_len = lower.len() - cand.len();
                    let prefix = &name[..prefix_len];
                    let has_sep = prefix.chars().last().is_some_and(is_separator_char);
                    if prefix_len > 0 && has_sep {
                        let clean_prefix = prefix.trim_end_matches(is_separator_char).trim();
                        if !clean_prefix.is_empty() {
                            name = clean_prefix.to_string();
                            stripped_any = true;
                            break;
                        }
                    }
                }
            }
            if stripped_any {
                break;
            }
        }
        if stripped_any {
            continue;
        }

        // 2. Generic trailing domain preceded by separator: e.g. `Game-SomeSite.com`
        if let Some(dot_pos) = lower.rfind('.') {
            let tld = &lower[dot_pos + 1..];
            if GENERIC_TLDS.contains(&tld) {
                let before_dot = &lower[..dot_pos];
                let host_start = before_dot
                    .rfind(is_separator_char)
                    .map(|idx| idx + 1)
                    .unwrap_or(0);
                let host = &before_dot[host_start..];
                let host_ok = !host.is_empty()
                    && host
                        .chars()
                        .all(|c| c.is_ascii_alphanumeric() || c == '-');
                if host_ok && host_start > 0 {
                    let sep_prefix = &name[..host_start];
                    let clean_prefix = sep_prefix.trim_end_matches(is_separator_char).trim();
                    if !clean_prefix.is_empty() && sep_prefix.ends_with(is_separator_char) {
                        // Avoid stripping genuine version numbers like `Game.1.0` (tld never matches digits anyway)
                        // and avoid stripping if `www.` is immediately before host.
                        let mut final_prefix = clean_prefix;
                        if final_prefix.to_ascii_lowercase().ends_with("www") {
                            let without_www = &final_prefix[..final_prefix.len() - 3];
                            let trimmed_www = without_www.trim_end_matches(is_separator_char).trim();
                            if !trimmed_www.is_empty()
                                && without_www.chars().last().is_some_and(is_separator_char)
                            {
                                final_prefix = trimmed_www;
                            }
                        }
                        name = final_prefix.to_string();
                        stripped_any = true;
                    }
                }
            }
        }

        if !stripped_any {
            break;
        }
    }
    name
}

fn strip_brackets_and_parens(name: &str) -> String {
    let mut cleaned = String::with_capacity(name.len());
    let mut bracket_depth = 0usize;
    let mut paren_depth = 0usize;
    for ch in name.chars() {
        match ch {
            '[' => bracket_depth += 1,
            ']' => bracket_depth = bracket_depth.saturating_sub(1),
            '(' => paren_depth += 1,
            ')' => paren_depth = paren_depth.saturating_sub(1),
            _ if bracket_depth == 0 && paren_depth == 0 => {
                if ch == '.' || ch == '_' || ch == '-' {
                    cleaned.push(' ');
                } else {
                    cleaned.push(ch);
                }
            }
            _ => {}
        }
    }
    cleaned
}

fn is_version_token(low: &str) -> bool {
    if let Some(rest) = low.strip_prefix('v') {
        if rest.chars().next().is_some_and(|c| c.is_ascii_digit()) {
            return true;
        }
    }
    if let Some(rest) = low.strip_prefix("multi") {
        if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
            return true;
        }
    }
    false
}

/// Remove extensões, domínios de sites de release/repack, tags entre `[]`/`()`,
/// versões e sufixos scene comuns para produzir um nome limpo de jogo.
pub fn clean_game_name(raw: &str) -> String {
    let original = raw.trim();
    if original.is_empty() {
        return String::new();
    }

    let without_ext = strip_known_extensions(original.to_string());
    let without_domains = strip_trailing_domains(without_ext);
    let spaced = strip_brackets_and_parens(&without_domains);

    let raw_tokens: Vec<&str> = spaced.split_whitespace().collect();
    let mut tokens: Vec<&str> = Vec::new();

    for idx in 0..raw_tokens.len() {
        let tok = raw_tokens[idx];
        let low = tok.to_ascii_lowercase();

        if !tokens.is_empty() {
            if is_version_token(&low) {
                break;
            }
            if low == "build"
                && raw_tokens
                    .get(idx + 1)
                    .is_some_and(|next| next.chars().next().is_some_and(|c| c.is_ascii_digit()))
            {
                break;
            }
            if TRUNCATE_SINGLE_TOKENS.contains(&low.as_str()) {
                break;
            }
            if let Some(next_tok) = raw_tokens.get(idx + 1) {
                let next_low = next_tok.to_ascii_lowercase();
                if TRUNCATE_TOKEN_PAIRS
                    .iter()
                    .any(|(a, b)| *a == low.as_str() && *b == next_low.as_str())
                {
                    break;
                }
            }
        }

        tokens.push(tok);
    }

    while tokens.len() > 1 {
        let last_low = tokens.last().unwrap().to_ascii_lowercase();
        if TRAILING_TECH_TOKENS.contains(&last_low.as_str()) {
            tokens.pop();
        } else {
            break;
        }
    }

    let out = tokens.join(" ").trim().to_string();
    if out.is_empty() {
        original.to_string()
    } else {
        out
    }
}

/// Retorna a chave canônica normalizada de um nome de jogo (limpa tags de release,
/// remove acentos latinos, converte para minúsculas e mantém apenas `[a-z0-9]`).
pub fn canonical_game_key(raw: &str) -> String {
    let cleaned = clean_game_name(raw);
    basic_alnum_key(&cleaned)
}

/// Indica se o nome bruto contém ruído de release/repack/site (ex.: `ULTRAKILL SteamRIP com`).
pub fn has_release_noise(raw: &str) -> bool {
    let basic = basic_alnum_key(raw);
    let canon = canonical_game_key(raw);
    !basic.is_empty() && !canon.is_empty() && basic != canon
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_release_domains_and_repack_tags() {
        assert_eq!(clean_game_name("ULTRAKILL-SteamRIP.com"), "ULTRAKILL");
        assert_eq!(clean_game_name("ULTRAKILL SteamRIP com"), "ULTRAKILL");
        assert_eq!(clean_game_name("ULTRAKILL.SteamRIP.com.zip"), "ULTRAKILL");
        assert_eq!(clean_game_name("Hollow.Knight.v1.5-GOG"), "Hollow Knight");
        assert_eq!(clean_game_name("Hades II [FitGirl Repack]"), "Hades II");
        assert_eq!(clean_game_name("Elden.Ring.v1.12.3-RUNE"), "Elden Ring");
        assert_eq!(
            clean_game_name("Celeste.Build.123456.GOG-Games.to.rar"),
            "Celeste"
        );
        assert_eq!(clean_game_name("Balatro.Online-Fix.me.7z"), "Balatro");
        assert_eq!(
            clean_game_name("Some Game v16d Pre-Installed"),
            "Some Game"
        );
        assert_eq!(clean_game_name("Sample.Quest.v1.0.2.[GOG].7z"), "Sample Quest");
        assert_eq!(
            clean_game_name("Another_Game_2_Portable.zip"),
            "Another Game 2"
        );
    }

    #[test]
    fn preserves_legitimate_titles_and_sequels() {
        assert_eq!(clean_game_name("Rune Factory 4 Special"), "Rune Factory 4 Special");
        assert_eq!(clean_game_name("X-COM"), "X COM");
        assert_eq!(canonical_game_key("X-COM"), "x com");
        assert_ne!(canonical_game_key("Portal"), canonical_game_key("Portal 2"));
        assert_ne!(canonical_game_key("Hades"), canonical_game_key("Hades II"));
        assert_eq!(
            canonical_game_key("ULTRAKILL SteamRIP com"),
            canonical_game_key("Ultrakill")
        );
        assert_eq!(
            canonical_game_key("ULTRAKILL-SteamRIP.com"),
            canonical_game_key("Ultrakill")
        );
        assert_eq!(
            canonical_game_key("Pokémon Emerald"),
            canonical_game_key("Pokemon Emerald")
        );
    }

    #[test]
    fn detects_release_noise_accurately() {
        assert!(has_release_noise("ULTRAKILL SteamRIP com"));
        assert!(has_release_noise("ULTRAKILL-SteamRIP.com"));
        assert!(has_release_noise("Hades II [FitGirl Repack]"));
        assert!(has_release_noise("Elden.Ring.v1.12.3-RUNE"));
        assert!(!has_release_noise("Ultrakill"));
        assert!(!has_release_noise("Rune Factory 4 Special"));
        assert!(!has_release_noise("X-COM"));
        assert!(!has_release_noise("Portal 2"));
    }
}
