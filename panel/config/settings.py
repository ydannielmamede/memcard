import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


DEFAULT_DEV_SECRET_KEY = "django-insecure-memcard-dev-key-change-in-production"
INSECURE_SECRET_PLACEHOLDERS = {
    DEFAULT_DEV_SECRET_KEY,
    "gere-uma-chave-secreta-longa-e-aleatoria",
    "changeme",
    "secret",
}


def validate_production_secret_key(
    secret_key: str, *, debug: bool, allow_insecure: bool = False
) -> None:
    if debug or allow_insecure:
        return
    cleaned = (secret_key or "").strip()
    if (
        not cleaned
        or cleaned in INSECURE_SECRET_PLACEHOLDERS
        or cleaned.startswith("django-insecure-")
        or len(cleaned) < 16
    ):
        raise ImproperlyConfigured(
            "SECRET_KEY insegura ou padrão com DEBUG=False. "
            "Defina uma SECRET_KEY aleatória com pelo menos 16 caracteres no .env."
        )


SECRET_KEY = os.environ.get("SECRET_KEY", DEFAULT_DEV_SECRET_KEY)

DEBUG = _env_bool("DEBUG", default=False)

_RUNNING_TESTS = "test" in sys.argv or "pytest" in sys.modules
validate_production_secret_key(
    SECRET_KEY, debug=DEBUG, allow_insecure=_RUNNING_TESTS
)

ALLOWED_HOSTS = _env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = _env_list("CSRF_TRUSTED_ORIGINS", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "saves.apps.SavesConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "saves.middleware.RateLimitMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "saves.middleware.TwoFactorAuthMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "saves.context_processors.panel_summary",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DB_PATH = Path(os.environ.get("DB_PATH", DATA_DIR / "db.sqlite3"))
DB_ENGINE = os.environ.get("DB_ENGINE", "sqlite").strip().lower()

if DB_ENGINE in {"postgres", "postgresql", "postgresql_psycopg2"}:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "memcard"),
            "USER": os.environ.get("POSTGRES_USER", "memcard"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "memcard"),
            "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
        }
    }
else:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": DB_PATH,
            "CONN_MAX_AGE": 0 if _RUNNING_TESTS else int(os.environ.get("DB_CONN_MAX_AGE", "60")),
            "OPTIONS": {
                "timeout": 30,
            },
        }
    }

# Cache compartilhado entre workers do Gunicorn (FileBasedCache em produção)
CACHE_DIR = Path(os.environ.get("CACHE_DIR", DATA_DIR / "cache"))
if not _RUNNING_TESTS:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
CACHES = {
    "default": (
        {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "memcard-test-cache",
        }
        if _RUNNING_TESTS
        else {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": str(CACHE_DIR),
            "OPTIONS": {"MAX_ENTRIES": 5000},
        }
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = os.environ.get("TIME_ZONE", "America/Sao_Paulo")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if _RUNNING_TESTS
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", DATA_DIR / "media"))
MEDIA_ROOT.mkdir(parents=True, exist_ok=True)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "structured": {
            "()": "config.logging_utils.StructuredJsonFormatter",
        },
    },
    "handlers": {
        "console_structured": {
            "class": "logging.StreamHandler",
            "formatter": "structured",
        },
    },
    "loggers": {
        "saves": {
            "handlers": ["console_structured"],
            "level": os.environ.get("LOG_LEVEL", "INFO").strip().upper(),
            "propagate": False,
        },
    },
}

# Authentication redirects
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "saves:dashboard"
LOGOUT_REDIRECT_URL = "login"

# Reverse proxy / security settings (behind Nginx Proxy Manager)
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", default=True)
    CSRF_COOKIE_SECURE = _env_bool("CSRF_COOKIE_SECURE", default=True)
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool(
        "SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False
    )
    SECURE_HSTS_PRELOAD = _env_bool("SECURE_HSTS_PRELOAD", default=False)
    SECURE_REFERRER_POLICY = os.environ.get(
        "SECURE_REFERRER_POLICY", "strict-origin-when-cross-origin"
    )
    SECURE_CROSS_ORIGIN_OPENER_POLICY = os.environ.get(
        "SECURE_CROSS_ORIGIN_OPENER_POLICY", "same-origin"
    )
    SECURE_CONTENT_TYPE_NOSNIFF = True

# --- MemCard Platform Settings ---
SAVES_ROOT = Path(
    os.environ.get("SAVES_ROOT", BASE_DIR.parent / "saves")
).resolve()

SNAPSHOT_ARCHIVE_DIR = Path(
    os.environ.get("SNAPSHOT_ARCHIVE_DIR", DATA_DIR / "snapshots")
)
SNAPSHOT_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

CONFLICT_WINDOW_MINUTES = int(os.environ.get("CONFLICT_WINDOW_MINUTES", "30"))
ALLOW_RESTORE = _env_bool("ALLOW_RESTORE", default=False)
SAVE_SET_PUBLISH_KEYS = frozenset(_env_list("SAVE_SET_PUBLISH_KEYS", default="*"))
SCAN_ASYNC_ENABLED = _env_bool("SCAN_ASYNC_ENABLED", default=True)
SCAN_DEBOUNCE_SECONDS = float(os.environ.get("SCAN_DEBOUNCE_SECONDS", "5"))
SCAN_WEBHOOK_TOKEN = os.environ.get("SCAN_WEBHOOK_TOKEN", "").strip()
SCAN_LOCK_FILE = Path(os.environ.get("SCAN_LOCK_FILE", DATA_DIR / ".scan.lock"))
EXTRA_IGNORED_PATTERNS = _env_list("EXTRA_IGNORED_PATTERNS", "")
SERIAL_MAP_FILE = Path(os.environ.get("SERIAL_MAP_FILE", DATA_DIR / "serial_map.json"))

# SteamGridDB covers (Phase 8d)
STEAMGRIDDB_API_KEY = os.environ.get("STEAMGRIDDB_API_KEY", "").strip()

# Retention defaults (Phase 9)
RETENTION_KEEP_SAVES = int(os.environ.get("RETENTION_KEEP_SAVES", "20"))
RETENTION_KEEP_STATES = int(os.environ.get("RETENTION_KEEP_STATES", "5"))
RETENTION_KEEP_OTHER = int(os.environ.get("RETENTION_KEEP_OTHER", "15"))
RETENTION_POLICY = os.environ.get("RETENTION_POLICY", "gfs").strip().lower() or "gfs"
RETENTION_GFS_RECENT = int(os.environ.get("RETENTION_GFS_RECENT", "10"))
RETENTION_GFS_DAILY_DAYS = int(os.environ.get("RETENTION_GFS_DAILY_DAYS", "14"))
RETENTION_GFS_WEEKLY_WEEKS = int(os.environ.get("RETENTION_GFS_WEEKLY_WEEKS", "12"))
SNAPSHOT_COMPRESSION = os.environ.get("SNAPSHOT_COMPRESSION", "gzip").strip().lower() or "gzip"

# Alertas (Phase 9 — Telegram, Discord Webhook e ntfy)
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
NTFY_URL = os.environ.get("NTFY_URL", "").strip().rstrip("/")
NTFY_TOKEN = os.environ.get("NTFY_TOKEN", "").strip()
STALE_SYNC_DAYS = int(os.environ.get("STALE_SYNC_DAYS", "7"))
STALE_SYNC_COOLDOWN_HOURS = int(os.environ.get("STALE_SYNC_COOLDOWN_HOURS", "24"))
DISK_LOW_FREE_GB = float(os.environ.get("DISK_LOW_FREE_GB", "2.0"))
DISK_ALERT_COOLDOWN_HOURS = int(os.environ.get("DISK_ALERT_COOLDOWN_HOURS", "24"))
SCAN_ERROR_COOLDOWN_MINUTES = int(os.environ.get("SCAN_ERROR_COOLDOWN_MINUTES", "60"))
PANEL_PUBLIC_URL = os.environ.get("PANEL_PUBLIC_URL", "").strip().rstrip("/")
PANEL_BIND_IP = os.environ.get("PANEL_BIND_IP", "127.0.0.1").strip()
PANEL_PORT = os.environ.get("PANEL_PORT", "8000").strip() or "8000"
NOTIFY_TELEGRAM_EVENTS = os.environ.get("NOTIFY_TELEGRAM_EVENTS", "*").strip() or "*"
NOTIFY_DISCORD_EVENTS = os.environ.get("NOTIFY_DISCORD_EVENTS", "*").strip() or "*"
NOTIFY_NTFY_EVENTS = os.environ.get("NOTIFY_NTFY_EVENTS", "*").strip() or "*"
WEEKLY_SUMMARY_ENABLED = _env_bool("WEEKLY_SUMMARY_ENABLED", default=False)
SCAN_RUN_KEEP_DAYS = int(os.environ.get("SCAN_RUN_KEEP_DAYS", "30"))
BACKUP_DEST = os.environ.get("BACKUP_DEST", "").strip()
BACKUP_SCHEDULE_HOURS = int(os.environ.get("BACKUP_SCHEDULE_HOURS", "0"))
BACKUP_ARCHIVE_KEEP_DAYS = int(os.environ.get("BACKUP_ARCHIVE_KEEP_DAYS", "30"))
BACKUP_MAX_AGE_HOURS = int(os.environ.get("BACKUP_MAX_AGE_HOURS", "48"))
BACKUP_REQUIRED = _env_bool("BACKUP_REQUIRED", default=False)
BACKUP_VERIFY_AFTER = _env_bool("BACKUP_VERIFY_AFTER", default=False)
SNAPSHOT_VERIFY_INTERVAL_DAYS = int(os.environ.get("SNAPSHOT_VERIFY_INTERVAL_DAYS", "0"))
SNAPSHOT_VERIFY_IO_DELAY_MS = int(os.environ.get("SNAPSHOT_VERIFY_IO_DELAY_MS", "0"))
SNAPSHOT_VERIFY_ALERT_COOLDOWN_HOURS = int(
    os.environ.get("SNAPSHOT_VERIFY_ALERT_COOLDOWN_HOURS", "24")
)
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "").strip()

# Rate limiting & Segurança (proteção contra força bruta / proxies / segredos)
RATE_LIMIT_ENABLED = _env_bool("RATE_LIMIT_ENABLED", default=True)
LOGIN_RATE_LIMIT_MAX = int(os.environ.get("LOGIN_RATE_LIMIT_MAX", "10"))
LOGIN_RATE_LIMIT_WINDOW = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW", "300"))
SENSITIVE_RATE_LIMIT_MAX = int(os.environ.get("SENSITIVE_RATE_LIMIT_MAX", "15"))
SENSITIVE_RATE_LIMIT_WINDOW = int(os.environ.get("SENSITIVE_RATE_LIMIT_WINDOW", "300"))
API_SCAN_RATE_LIMIT_MAX = int(os.environ.get("API_SCAN_RATE_LIMIT_MAX", "30"))
API_SCAN_RATE_LIMIT_WINDOW = int(os.environ.get("API_SCAN_RATE_LIMIT_WINDOW", "60"))
TRUSTED_PROXIES = _env_list("TRUSTED_PROXIES", "")
REQUIRE_AGENT_TOKEN = _env_bool("REQUIRE_AGENT_TOKEN", default=False)
SETTINGS_ENCRYPTION_KEY = os.environ.get("SETTINGS_ENCRYPTION_KEY", "").strip()
WEBDAV_HTPASSWD_FILE = Path(
    os.environ.get("WEBDAV_HTPASSWD_FILE", DATA_DIR / "webdav.htpasswd")
)

# WebDAV connection helper (used by the "Conectar" tab)
WEBDAV_USER = os.environ.get("WEBDAV_USER", "").strip()
WEBDAV_PASS = os.environ.get("WEBDAV_PASS", "")
WEBDAV_BIND_IP = os.environ.get("WEBDAV_BIND_IP", "").strip()
WEBDAV_PORT = os.environ.get("WEBDAV_PORT", "8080").strip() or "8080"
WEBDAV_TAILSCALE_IP = os.environ.get("WEBDAV_TAILSCALE_IP", "").strip()
WEBDAV_PUBLIC_URL = os.environ.get("WEBDAV_PUBLIC_URL", "").strip().rstrip("/")
WEBDAV_ACCESS_LOG = os.environ.get("WEBDAV_ACCESS_LOG", "").strip()
WEBDAV_USER_DEVICE_MAP = os.environ.get("WEBDAV_USER_DEVICE_MAP", "").strip()
WEBDAV_IP_DEVICE_MAP = os.environ.get("WEBDAV_IP_DEVICE_MAP", "").strip()
