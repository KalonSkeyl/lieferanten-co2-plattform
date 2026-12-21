"""Django settings (06 11.4). APP_ENV selects only the rows of 06 11.1 and the production values;
every value comes from the environment (06 11.2) or from platform.limits (06 10.2)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from django.utils.csp import CSP

from co2platform.platform import limits
from co2platform.platform.db_roles import TEST_ENVIRONMENTS, database_settings
from co2platform.platform.env import PROJECT_DIR, AppEnv, from_os

_env = from_os()

# Paths
BASE_DIR = PROJECT_DIR
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Environment
APP_ENV = _env.app_env()
_PRODUCTION = APP_ENV is AppEnv.PRODUCTION
_TESTING = APP_ENV in TEST_ENVIRONMENTS

# Security
SECRET_KEY = _env.secret("DJANGO_SECRET_KEY_FILE")
DEBUG = APP_ENV is AppEnv.LOCAL
PUBLIC_BASE_URL = "http://testserver" if _TESTING else _env.text("PUBLIC_BASE_URL")
_public_url = urlsplit(PUBLIC_BASE_URL)
CSRF_TRUSTED_ORIGINS = [f"{_public_url.scheme}://{_public_url.netloc}"]
ALLOWED_HOSTS = (
    [*_env.csv("DJANGO_ALLOWED_HOSTS"), "127.0.0.1"] if _PRODUCTION else ["127.0.0.1", "localhost"]
)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "object-src": [CSP.NONE],
}
SILENCED_SYSTEM_CHECKS = [
    # accounts.User.email is unique only among users that are not removed (04 3.4)
    "auth.W004",
]

if _PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r"^healthz/$", r"^readyz/$"]
    SESSION_COOKIE_NAME = "__Host-sessionid"
    CSRF_COOKIE_NAME = "__Host-csrftoken"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31_536_000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False
    SILENCED_SYSTEM_CHECKS += [
        # framing protection comes from frame-ancestors 'none' in SECURE_CSP (06 9.7)
        "security.W002",
        # HSTS for subdomains and preload stay off while the operating domain is open (06 11.4)
        "security.W005",
        "security.W021",
    ]

# Applications
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "co2platform.platform",
    "co2platform.audit",
    "co2platform.accounts",
    "co2platform.factors",
    "co2platform.erp",
    "co2platform.suppliers",
    "co2platform.runs",
    "co2platform.reporting",
    "co2platform.platform_db",
]
if _TESTING:
    INSTALLED_APPS.append("tests.probe")  # probe tables of 06 13.6 Nr. 8, never in production

# Middleware of 06 8.1; WhiteNoise and RequestSizeLimit come later (Plan P03 D14 (d), (e))
MIDDLEWARE = [
    "co2platform.platform.middleware.SecurityHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "co2platform.platform.middleware.CorrelationIdMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "co2platform.platform.middleware.RequestTransactionMiddleware",
    "co2platform.accounts.middleware.ActorMiddleware",
]
ROOT_URLCONF = "co2platform.config.urls"
WSGI_APPLICATION = "co2platform.config.wsgi.application"
MESSAGE_STORAGE = "django.contrib.messages.storage.session.SessionStorage"
ADMINS: list[str] = []

# Templates
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "co2platform.platform.context.request_actor",
            ],
        },
    },
]

# Database (06 8.2, 13.6)
DATABASES = database_settings(_env, APP_ENV)

# Authentication (06 8.1, 4.3): Argon2id first, in test and ci MD5 before it (06 11.1)
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["co2platform.accounts.backends.ModelBackend"]
LOGIN_URL = "/account/login/"
PASSWORD_RESET_TIMEOUT = int(limits.PASSWORD_RESET_TIMEOUT.total_seconds())
PASSWORD_HASHERS = ["co2platform.accounts.hashers.Argon2idHasher"]
if _TESTING:
    PASSWORD_HASHERS.insert(0, "django.contrib.auth.hashers.MD5PasswordHasher")
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "display_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": limits.PASSWORD_MIN_LENGTH},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "co2platform.accounts.validators.ContextWordsValidator"},
]

# Sessions
SESSION_COOKIE_AGE = int(limits.SESSION_IDLE_TIMEOUT.total_seconds())
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# Language and time (06 12)
LANGUAGE_CODE = "de"
USE_I18N = True
USE_TZ = True
TIME_ZONE = "Europe/Berlin"

# Static files (06 11.1)
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES: dict[str, dict[str, Any]] = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
            if _PRODUCTION
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        )
    },
}

# Email (06 11.1)
DEFAULT_FROM_EMAIL = f"noreply@{_public_url.hostname}"
MAILERS: dict[str, dict[str, Any]]
if _TESTING:
    MAILERS = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}
else:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {
                "host": _env.text("MAIL_HOST"),
                "port": _env.integer("MAIL_PORT"),
                "timeout": int(limits.MAIL_TIMEOUT.total_seconds()),
            },
        }
    }

# Logging: JSON lines (06 14)
LOGGING: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "co2platform.platform.logging.JsonFormatter"}},
    "filters": {"secret_path": {"()": "co2platform.platform.logging.SecretPathFilter"}},
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "json",
        }
    },
    "root": {"handlers": ["stdout"], "level": _env.text_or("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
        # Django logs answers from 400 up with their path (4xx are below ERROR here); an
        # invitation path carries the token, so the filter masks that segment (D12).
        "django.request": {"level": "ERROR", "filters": ["secret_path"]},
        "django.server": {"level": "ERROR", "filters": ["secret_path"]},
    },
}
