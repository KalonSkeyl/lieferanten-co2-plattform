"""Database roles, aliases and connection settings (06 8.2, 11.4, 13.6); role names are fixed."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Final

from psycopg import IsolationLevel

from co2platform.platform.env import AppEnv, ConfigurationError, Environment

APP_ROLE: Final = "co2p_app"
OWNER_ROLE: Final = "co2p_migrator"
APP_ALIAS: Final = "default"
OWNER_ALIAS: Final = "owner"
TEST_FLUSH_OPTION: Final = "-c co2p.test_flush=on"
TEST_ENVIRONMENTS: Final = frozenset({AppEnv.TEST, AppEnv.CI})


class DatabaseRole(StrEnum):
    APP = "app"
    MIGRATOR = "migrator"


def selected_role(env: Environment) -> DatabaseRole:
    try:
        return DatabaseRole(env.text_or("DATABASE_ROLE", DatabaseRole.APP.value))
    except ValueError:
        raise ConfigurationError("DATABASE_ROLE is not one of app, migrator") from None


def _connection(env: Environment, user: str, password_variable: str) -> dict[str, Any]:
    return {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": env.text("DATABASE_HOST"),
        "PORT": env.integer("DATABASE_PORT"),
        "NAME": env.text("DATABASE_NAME"),
        "USER": user,
        "PASSWORD": env.secret(password_variable),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "ATOMIC_REQUESTS": False,
        "OPTIONS": {"isolation_level": IsolationLevel.READ_COMMITTED},
    }


def database_settings(env: Environment, app_env: AppEnv) -> dict[str, dict[str, Any]]:
    """DATABASES: `default` by DATABASE_ROLE; in test and ci also `owner` as mirror target."""
    if selected_role(env) is DatabaseRole.MIGRATOR:
        default = _connection(env, OWNER_ROLE, "DATABASE_MIGRATOR_PASSWORD_FILE")
    else:
        default = _connection(env, APP_ROLE, "DATABASE_APP_PASSWORD_FILE")
    databases = {APP_ALIAS: default}
    if app_env in TEST_ENVIRONMENTS:
        owner = _connection(env, OWNER_ROLE, "DATABASE_MIGRATOR_PASSWORD_FILE")
        owner["OPTIONS"]["options"] = TEST_FLUSH_OPTION
        default["TEST"] = {"MIRROR": OWNER_ALIAS}
        databases[OWNER_ALIAS] = owner
    return databases
