/// Redige segredos comuns antes de gravar logs ou devolver erros à UI.
pub fn redact_secrets(input: &str) -> String {
    let mut out = input.to_string();
    for prefix in [
        "bearer ",
        "bearer\t",
        "bearer%20",
        "pairing ",
        "pairing\t",
        "basic ",
        "basic\t",
        "basic%20",
        "authorization:",
        "x-memcard-token:",
        "x-memcard-token=",
        "x-api-key:",
        "x-api-key=",
        "api_key:",
        "api_key=",
        "cookie:",
        "set-cookie:",
        "password:",
        "password=",
        "secret:",
        "secret=",
        "token:",
        "token=",
        "token%3d",
    ] {
        out = redact_after_prefix_ci(&out, prefix);
    }
    out = redact_mc_tokens(&out);
    out
}

/// Redige segredos, caminhos privados (/home/<user>, /Users/<user>, C:\Users\<user>),
/// credenciais em URL e hostname local para exportação segura de diagnóstico.
pub fn redact_diagnostics_text(input: &str) -> String {
    let mut out = redact_secrets(input);
    out = redact_url_credentials(&out);
    out = redact_user_paths(&out);
    if let Ok(user) = std::env::var("USER") {
        if user.len() >= 3 && user != "root" {
            out = out.replace(&user, "[USER]");
        }
    }
    if let Ok(host) = std::fs::read_to_string("/etc/hostname") {
        let trimmed = host.trim();
        if trimmed.len() >= 3 && trimmed != "localhost" {
            out = out.replace(trimmed, "[HOST]");
        }
    }
    out
}

fn redact_url_credentials(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut cursor = 0usize;
    while let Some(rel) = text[cursor..].find("://") {
        let scheme_end = cursor + rel + 3;
        out.push_str(&text[cursor..scheme_end]);
        let rest = &text[scheme_end..];
        let boundary = rest
            .find(|c: char| c == '/' || c.is_whitespace() || c == '"' || c == '\'')
            .unwrap_or(rest.len());
        let authority = &rest[..boundary];
        if let Some(at_idx) = authority.rfind('@') {
            out.push_str("[REDACTED]@");
            out.push_str(&authority[at_idx + 1..]);
        } else {
            out.push_str(authority);
        }
        cursor = scheme_end + boundary;
    }
    out.push_str(&text[cursor..]);
    out
}

fn redact_user_paths(text: &str) -> String {
    let mut out = text.to_string();
    for prefix in ["/home/", "/Users/", "C:\\Users\\", "c:\\users\\"] {
        let mut built = String::with_capacity(out.len());
        let mut cursor = 0usize;
        while let Some(rel) = out[cursor..].find(prefix) {
            let start = cursor + rel + prefix.len();
            built.push_str(&out[cursor..start]);
            let end = out[start..]
                .find(|c: char| c == '/' || c == '\\' || c.is_whitespace() || c == '"' || c == '\'' || c == ',')
                .map(|off| start + off)
                .unwrap_or(out.len());
            if end > start {
                built.push_str("[USER]");
            }
            cursor = end;
        }
        built.push_str(&out[cursor..]);
        out = built;
    }
    out
}

fn redact_after_prefix_ci(text: &str, prefix_lower: &str) -> String {
    let mut result = String::with_capacity(text.len());
    let mut cursor = 0usize;
    let lower = text.to_ascii_lowercase();

    while let Some(rel_idx) = lower[cursor..].find(prefix_lower) {
        let start = cursor + rel_idx;
        let value_start = start + prefix_lower.len();
        result.push_str(&text[cursor..value_start]);

        // Preserva espaços logo após o prefixo (ex.: "token: ").
        let mut trimmed_start = value_start;
        while trimmed_start < text.len() && text.as_bytes()[trimmed_start].is_ascii_whitespace() {
            result.push(text.as_bytes()[trimmed_start] as char);
            trimmed_start += 1;
        }

        let value_end = text[trimmed_start..]
            .find(|c: char| {
                c.is_whitespace() || c == '&' || c == '"' || c == '\'' || c == ',' || c == ';'
            })
            .map(|offset| trimmed_start + offset)
            .unwrap_or(text.len());

        if value_end > trimmed_start {
            result.push_str("[REDACTED]");
        }
        cursor = value_end;
    }

    result.push_str(&text[cursor..]);
    result
}

fn redact_mc_tokens(text: &str) -> String {
    let mut result = String::with_capacity(text.len());
    let mut cursor = 0usize;
    while let Some(rel_idx) = text[cursor..].find("mc_") {
        let start = cursor + rel_idx;
        result.push_str(&text[cursor..start]);
        let end = text[start..]
            .find(|c: char| !(c.is_ascii_alphanumeric() || c == '_' || c == '-'))
            .map(|offset| start + offset)
            .unwrap_or(text.len());
        if end - start >= 8 {
            result.push_str("[REDACTED]");
        } else {
            result.push_str(&text[start..end]);
        }
        cursor = end;
    }
    result.push_str(&text[cursor..]);
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redacts_bearer_basic_query_and_mc_tokens() {
        let raw = "Authorization: Bearer super_secret_tok&token=abc123 Basic dXNlcjpwYXNz mc_example_token_99";
        let clean = redact_secrets(raw);
        assert!(!clean.contains("super_secret_tok"));
        assert!(!clean.contains("abc123"));
        assert!(!clean.contains("dXNlcjpwYXNz"));
        assert!(!clean.contains("mc_example_token_99"));
        assert!(clean.contains("[REDACTED]"));
    }

    #[test]
    fn preserves_harmless_text() {
        let raw = "Conexão estabelecida com https://memcard.home.arpa em 42ms.";
        assert_eq!(redact_secrets(raw), raw);
    }

    #[test]
    fn redacts_diagnostics_paths_pairing_and_url_creds() {
        let raw = "Pairing super_pair_secret https://alice:pw@sync.local/dav /home/alice/saves C:\\Users\\alice\\AppData";
        let clean = redact_diagnostics_text(raw);
        assert!(!clean.contains("super_pair_secret"));
        assert!(!clean.contains("alice:pw"));
        assert!(!clean.contains("/home/alice/"));
        assert!(!clean.contains("C:\\Users\\alice\\"));
        assert!(clean.contains("[REDACTED]"));
        assert!(clean.contains("[USER]"));
    }
}
