/// Redige segredos comuns antes de gravar logs ou devolver erros à UI.
pub fn redact_secrets(input: &str) -> String {
    let mut out = input.to_string();
    for prefix in [
        "bearer ",
        "bearer\t",
        "bearer%20",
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
}
