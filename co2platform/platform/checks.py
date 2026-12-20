"""System checks of 06 11.4; PlatformConfig.ready() imports this module to register them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import CheckMessage, Error, register
from psycopg import IsolationLevel

from co2platform.platform.db_roles import TEST_ENVIRONMENTS
from co2platform.platform.env import AppEnv


def isolation_problems(databases: Mapping[str, Mapping[str, Any]]) -> list[CheckMessage]:
    return [
        Error(f"Database alias {alias!r} must use READ COMMITTED.", id="co2p.E010")
        for alias, config in databases.items()
        if config.get("OPTIONS", {}).get("isolation_level") != IsolationLevel.READ_COMMITTED
    ]


def flush_option_problems(
    app_env: AppEnv, databases: Mapping[str, Mapping[str, Any]]
) -> list[CheckMessage]:
    if app_env in TEST_ENVIRONMENTS:
        return []
    return [
        Error(f"Database alias {alias!r} sets co2p.test_flush outside test and ci.", id="co2p.E011")
        for alias, config in databases.items()
        if "co2p.test_flush" in str(config.get("OPTIONS", {}).get("options", ""))
    ]


@register()
def platform_settings_check(
    app_configs: Sequence[AppConfig] | None = None, **kwargs: object
) -> list[CheckMessage]:
    """Run every check of this module against the active settings."""
    return [
        *isolation_problems(settings.DATABASES),
        *flush_option_problems(AppEnv(settings.APP_ENV), settings.DATABASES),
    ]
