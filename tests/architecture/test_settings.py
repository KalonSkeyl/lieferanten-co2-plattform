"""Settings of 06 11.4 (production values read in P01) and the test setup of 06 13.6."""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import tomllib
from collections.abc import Mapping, Set
from pathlib import Path

from django.conf import settings
from django.core.checks import run_checks
from django.utils.csp import CSP
from psycopg import IsolationLevel

from co2platform.platform.db_roles import (
    APP_ALIAS,
    APP_ROLE,
    OWNER_ALIAS,
    OWNER_ROLE,
    TEST_FLUSH_OPTION,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ROLE_SWITCH = re.compile(r"\bSET\s+(?:LOCAL\s+|SESSION\s+)?ROLE\b", re.IGNORECASE)
# Allowlists of repo-relative paths: a file of the same name elsewhere is not allowed with them.
ROLE_SWITCH_ALLOWED = {
    "tests/architecture/test_settings.py",
    "tests/integration/platform/test_db_guard.py",
    "tests/architecture/test_db_context.py",
}
OWNER_ALIAS_USE = re.compile(
    r"""(connections\[|using=|alias=|database=)\s*(OWNER_ALIAS|["']owner["'])"""
)
OWNER_ALIAS_ALLOWED = {
    "tests/conftest.py",
    "tests/integration/platform/test_roles_and_rls.py",
    "tests/integration/platform/test_db_objects.py",
    "tests/architecture/test_settings.py",
    "tests/integration/platform/test_db_guard.py",
    "tests/probe/test_ml_10.py",
    "tests/probe/test_ml_04_35.py",
    "tests/integration/factors/test_guards.py",
    "tests/integration/erp/test_tables.py",
}
EXPECTED_SILENCED = ["auth.W004", "security.W002", "security.W005", "security.W021"]
PRODUCTION_PROBE = """
import json
from django.conf import settings

print(json.dumps({
    "APP_ENV": str(settings.APP_ENV),
    "DEBUG": settings.DEBUG,
    "ALLOWED_HOSTS": settings.ALLOWED_HOSTS,
    "SECURE_PROXY_SSL_HEADER": list(settings.SECURE_PROXY_SSL_HEADER),
    "SECURE_SSL_REDIRECT": settings.SECURE_SSL_REDIRECT,
    "SECURE_REDIRECT_EXEMPT": settings.SECURE_REDIRECT_EXEMPT,
    "CSRF_TRUSTED_ORIGINS": settings.CSRF_TRUSTED_ORIGINS,
    "SESSION_COOKIE_NAME": settings.SESSION_COOKIE_NAME,
    "CSRF_COOKIE_NAME": settings.CSRF_COOKIE_NAME,
    "SESSION_COOKIE_SECURE": settings.SESSION_COOKIE_SECURE,
    "CSRF_COOKIE_SECURE": settings.CSRF_COOKIE_SECURE,
    "SESSION_COOKIE_HTTPONLY": settings.SESSION_COOKIE_HTTPONLY,
    "SESSION_COOKIE_SAMESITE": settings.SESSION_COOKIE_SAMESITE,
    "SECURE_HSTS_SECONDS": settings.SECURE_HSTS_SECONDS,
    "SECURE_HSTS_INCLUDE_SUBDOMAINS": settings.SECURE_HSTS_INCLUDE_SUBDOMAINS,
    "SECURE_HSTS_PRELOAD": settings.SECURE_HSTS_PRELOAD,
    "SILENCED_SYSTEM_CHECKS": settings.SILENCED_SYSTEM_CHECKS,
    "STATICFILES_BACKEND": settings.STORAGES["staticfiles"]["BACKEND"],
    "MAILERS_DEFAULT_BACKEND": settings.MAILERS["default"]["BACKEND"],
    "MAILERS_DEFAULT_TIMEOUT": settings.MAILERS["default"]["OPTIONS"]["timeout"],
    "PASSWORD_HASHERS": settings.PASSWORD_HASHERS,
    "PROBE_INSTALLED": "tests.probe" in settings.INSTALLED_APPS,
}))
"""
EXPECTED_PRODUCTION = {
    "APP_ENV": "production",
    "DEBUG": False,
    "ALLOWED_HOSTS": ["co2.example.test", "127.0.0.1"],
    "SECURE_PROXY_SSL_HEADER": ["HTTP_X_FORWARDED_PROTO", "https"],
    "SECURE_SSL_REDIRECT": True,
    "SECURE_REDIRECT_EXEMPT": ["^healthz/$", "^readyz/$"],
    "CSRF_TRUSTED_ORIGINS": ["https://co2.example.test"],
    "SESSION_COOKIE_NAME": "__Host-sessionid",
    "CSRF_COOKIE_NAME": "__Host-csrftoken",
    "SESSION_COOKIE_SECURE": True,
    "CSRF_COOKIE_SECURE": True,
    "SESSION_COOKIE_HTTPONLY": True,
    "SESSION_COOKIE_SAMESITE": "Lax",
    "SECURE_HSTS_SECONDS": 31536000,
    "SECURE_HSTS_INCLUDE_SUBDOMAINS": False,
    "SECURE_HSTS_PRELOAD": False,
    "SILENCED_SYSTEM_CHECKS": EXPECTED_SILENCED,
    "STATICFILES_BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage",
    "MAILERS_DEFAULT_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
    "MAILERS_DEFAULT_TIMEOUT": 5,
    "PASSWORD_HASHERS": ["co2platform.accounts.hashers.Argon2idHasher"],
    "PROBE_INSTALLED": False,
}


def production_env(tmp_path: Path) -> dict[str, str]:
    key = tmp_path / "django_secret_key"
    key.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    password = tmp_path / "db_app_password"
    password.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return {
        **os.environ,
        "APP_ENV": "production",
        "DJANGO_SETTINGS_MODULE": "co2platform.config.settings",
        "DJANGO_SECRET_KEY_FILE": str(key),
        "DJANGO_ALLOWED_HOSTS": "co2.example.test",
        "PUBLIC_BASE_URL": "https://co2.example.test",
        "DATABASE_ROLE": "app",
        "DATABASE_APP_PASSWORD_FILE": str(password),
        "MAIL_HOST": "mail.example.test",
        "MAIL_PORT": "25",
    }


def run_python(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, *args], cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False
    )


def test_production_values(tmp_path: Path) -> None:
    result = run_python(["-c", PRODUCTION_PROBE], production_env(tmp_path))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == EXPECTED_PRODUCTION


def test_production_settings_pass_the_deploy_check(tmp_path: Path) -> None:
    args = ["manage.py", "check", "--deploy", "--fail-level", "WARNING"]
    result = run_python(args, production_env(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "System check identified no issues" in result.stdout


def test_default_alias_is_the_app_role_and_mirrors_owner() -> None:
    default = settings.DATABASES[APP_ALIAS]
    assert default["USER"] == APP_ROLE
    assert default["TEST"]["MIRROR"] == OWNER_ALIAS


def test_owner_alias_is_the_owner_role_with_test_flush() -> None:
    owner = settings.DATABASES[OWNER_ALIAS]
    assert owner["USER"] == OWNER_ROLE
    assert owner["OPTIONS"]["options"] == TEST_FLUSH_OPTION


def test_both_aliases_read_distinct_passwords_from_files() -> None:
    app_password = settings.DATABASES[APP_ALIAS]["PASSWORD"]
    owner_password = settings.DATABASES[OWNER_ALIAS]["PASSWORD"]
    assert app_password
    assert owner_password
    assert app_password != owner_password


def test_every_alias_uses_read_committed() -> None:
    for config in settings.DATABASES.values():
        assert config["OPTIONS"]["isolation_level"] == IsolationLevel.READ_COMMITTED


def test_csp_forbids_framing() -> None:
    assert settings.SECURE_CSP["frame-ancestors"] == [CSP.NONE]


EXPECTED_MIDDLEWARE = [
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


def test_middleware_follows_06_8_1() -> None:
    assert settings.MIDDLEWARE == EXPECTED_MIDDLEWARE


def test_request_settings_of_p03() -> None:
    assert settings.ROOT_URLCONF == "co2platform.config.urls"
    assert settings.WSGI_APPLICATION == "co2platform.config.wsgi.application"
    assert settings.LOGGING["formatters"]["json"]["()"] == (
        "co2platform.platform.logging.JsonFormatter"
    )
    assert settings.LOGGING["loggers"]["django.request"]["level"] == "ERROR"
    assert settings.LOGGING["loggers"]["django.server"]["level"] == "ERROR"
    assert settings.SESSION_EXPIRE_AT_BROWSER_CLOSE is True
    assert settings.MESSAGE_STORAGE == "django.contrib.messages.storage.session.SessionStorage"
    assert settings.ADMINS == []


def test_test_settings_use_locmem_mail_and_testserver() -> None:
    assert settings.MAILERS["default"]["BACKEND"] == "django.core.mail.backends.locmem.EmailBackend"
    assert settings.CSRF_TRUSTED_ORIGINS == ["http://testserver"]


def test_platform_checks_pass_with_the_test_settings() -> None:
    assert [message.id for message in run_checks() if str(message.id).startswith("co2p.")] == []


def repo_test_sources() -> dict[str, str]:
    return {
        path.relative_to(REPO_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in (REPO_ROOT / "tests").rglob("*.py")
    }


def unlisted_matches(
    sources: Mapping[str, str], pattern: re.Pattern[str], allowed: Set[str]
) -> list[str]:
    """Repo-relative paths that match the pattern and are not on the allowlist."""
    return sorted(
        name for name, text in sources.items() if name not in allowed and pattern.search(text)
    )


def test_no_test_switches_the_role() -> None:
    assert unlisted_matches(repo_test_sources(), ROLE_SWITCH, ROLE_SWITCH_ALLOWED) == []


def test_only_role_and_db_object_tests_use_the_owner_alias() -> None:
    assert unlisted_matches(repo_test_sources(), OWNER_ALIAS_USE, OWNER_ALIAS_ALLOWED) == []


def test_allowlists_match_the_path_not_the_file_name() -> None:
    sources = {
        "tests/conftest.py": "connections[OWNER_ALIAS]",
        "tests/unit/conftest.py": "connections[OWNER_ALIAS]",
        "tests/unit/test_settings.py": "cursor.execute('SET ROLE co2p_migrator')",
    }
    assert unlisted_matches(sources, OWNER_ALIAS_USE, OWNER_ALIAS_ALLOWED) == [
        "tests/unit/conftest.py"
    ]
    assert unlisted_matches(sources, ROLE_SWITCH, ROLE_SWITCH_ALLOWED) == [
        "tests/unit/test_settings.py"
    ]


def test_allowlisted_test_files_exist() -> None:
    assert (ROLE_SWITCH_ALLOWED | OWNER_ALIAS_ALLOWED) - repo_test_sources().keys() == set()


def test_every_pytest_marker_has_a_reader() -> None:
    config = tomllib.loads(read_repo_file("pyproject.toml"))["tool"]["pytest"]["ini_options"]
    sources = "\n".join(
        path.read_text(encoding="utf-8") for path in (REPO_ROOT / "tests").rglob("*.py")
    )
    declared = [str(marker).partition(":")[0] for marker in config.get("markers", [])]
    assert [name for name in declared if f"pytest.mark.{name}" not in sources] == []
    assert config["addopts"] == "--strict-markers -m 'not e2e'"


def read_repo_file(name: str) -> str:
    return (REPO_ROOT / name).read_text(encoding="utf-8")


def test_deploy_check_raises_exactly_the_silenced_warnings(tmp_path: Path) -> None:
    probe = (
        "import json\n"
        "import django\n"
        "from django.core.checks import run_checks\n"
        "django.setup()\n"
        "print(json.dumps(sorted({str(m.id) for m in run_checks(include_deployment_checks=True)})))\n"
    )
    result = run_python(["-c", probe], production_env(tmp_path))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == sorted(EXPECTED_SILENCED)


def test_probe_app_is_installed_in_the_test_settings() -> None:
    assert "tests.probe" in settings.INSTALLED_APPS


def test_role_switch_pattern_covers_set_local_role() -> None:
    assert ROLE_SWITCH.search("SET LOCAL ROLE co2p_app")
    assert ROLE_SWITCH.search("set role co2p_app")


def test_test_settings_hash_with_md5_first_and_argon2id_next() -> None:
    assert settings.PASSWORD_HASHERS == [
        "django.contrib.auth.hashers.MD5PasswordHasher",
        "co2platform.accounts.hashers.Argon2idHasher",
    ]
    assert settings.AUTHENTICATION_BACKENDS == ["co2platform.accounts.backends.ModelBackend"]
