import re

_URL_CREDENTIALS = re.compile(r"(?i)(https?://)[^/@\s]+@")
_TELEGRAM_BOT_TOKEN = re.compile(r"(?i)(https?://api\.telegram\.org/bot)[^/\s]+")
_DISCORD_WEBHOOK_TOKEN = re.compile(r"(?i)(/api/webhooks/)[^/\s]+/[^/\s]+")
_SENSITIVE_QUERY = re.compile(
    r"(?i)([?&](?:access[_-]?token|refresh[_-]?token|api[_-]?key|"
    r"client[_-]?secret|secret[_-]?access[_-]?key|secret[_-]?key|"
    r"access[_-]?key(?:[_-]?id)?|password|passwd|secret|token)=)[^&#\s]*"
)
_BEARER_TOKEN = re.compile(r"(?i)(\b(?:bearer|pairing|basic)\s+)[A-Za-z0-9._~+/-]+=*")
_INLINE_SECRET = re.compile(
    r"(?i)\b(password|passwd|(?:access|refresh)[_-]?token|token|"
    r"client[_-]?secret|secret[_-]?access[_-]?key|secret[_-]?key|"
    r"access[_-]?key(?:[_-]?id)?|api[_-]?key|webdav_pass|"
    r"settings_encryption_key|secret_key)(\s*[=:]\s*)[^\s,;]+"
)
_POSIX_HOME_PATH = re.compile(r"(/home/|/Users/)[^/\s\"',;]+")
_WIN_USER_PATH = re.compile(r"(?i)([A-Z]:\\Users\\)[^\\\s\"',;]+")


def redact_sensitive_text(
    value: object,
    *known_secrets: str,
    redact_paths: bool = False,
) -> str:
    """Redact credentials, auth headers, and optionally private user paths."""
    text = str(value)
    for secret in sorted((item for item in known_secrets if item), key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    text = _URL_CREDENTIALS.sub(r"\1[REDACTED]@", text)
    text = _TELEGRAM_BOT_TOKEN.sub(r"\1[REDACTED]", text)
    text = _DISCORD_WEBHOOK_TOKEN.sub(r"\1[REDACTED]", text)
    text = _SENSITIVE_QUERY.sub(r"\1[REDACTED]", text)
    text = _BEARER_TOKEN.sub(r"\1[REDACTED]", text)
    text = _INLINE_SECRET.sub(r"\1\2[REDACTED]", text)
    if redact_paths:
        text = _POSIX_HOME_PATH.sub(r"\1[USER]", text)
        text = _WIN_USER_PATH.sub(r"\1[USER]", text)
    return text
