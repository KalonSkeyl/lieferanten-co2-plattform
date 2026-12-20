"""Environment, database roles and system checks (06 11.2, 11.4, 13.6)."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.checks import CheckMessage
from psycopg import IsolationLevel

from co2platform.platform.checks import flush_option_problems, isolation_problems
from co2platform.platform.db_roles import (
    APP_ALIAS,
    APP_ROLE,
    OWNER_ALIAS,
    OWNER_ROLE,
    TEST_FLUSH_OPTION,
    database_settings,
)
from co2platform.platform.env import AppEnv, ConfigurationError, Environment


def build_environment(project_dir: Path, **overrides: str) -> Environment:
    (project_dir / "app_password").write_text("app-secret", encoding="utf-8")
    (project_dir / "owner_password").write_text("owner-secret\n", encoding="utf-8")
    values = {
        "APP_ENV": "local",
        "DATABASE_HOST": "127.0.0.1",
        "DATABASE_PORT": "55432",
        "DATABASE_NAME": "co2platform",
        "DATABASE_APP_PASSWORD_FILE": "app_password",
        "DATABASE_MIGRATOR_PASSWORD_FILE": "owner_password",
        **overrides,
    }
    return Environment(values, project_dir=project_dir)


def ids(messages: list[CheckMessage]) -> list[str | None]:
    return [message.id for message in messages]


def test_missing_variable_is_named_without_value(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match=r"^APP_ENV is not set$"):
        Environment({}, project_dir=tmp_path).text("APP_ENV")


def test_unknown_app_env_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="APP_ENV"):
        build_environment(tmp_path, APP_ENV="staging").app_env()


def test_secret_path_is_relative_to_project_and_loses_one_newline(tmp_path: Path) -> None:
    assert build_environment(tmp_path).secret("DATABASE_MIGRATOR_PASSWORD_FILE") == "owner-secret"


def test_missing_secret_file_names_only_the_variable(tmp_path: Path) -> None:
    env = build_environment(tmp_path, DATABASE_APP_PASSWORD_FILE="missing")
    with pytest.raises(ConfigurationError) as raised:
        env.secret("DATABASE_APP_PASSWORD_FILE")
    assert str(raised.value) == "DATABASE_APP_PASSWORD_FILE does not point to a file"


def test_local_settings_have_only_the_app_alias(tmp_path: Path) -> None:
    databases = database_settings(build_environment(tmp_path), AppEnv.LOCAL)
    assert set(databases) == {APP_ALIAS}
    default = databases[APP_ALIAS]
    assert (default["USER"], default["PASSWORD"], default["PORT"]) == (
        APP_ROLE,
        "app-secret",
        55432,
    )
    assert default["OPTIONS"] == {"isolation_level": IsolationLevel.READ_COMMITTED}
    assert "TEST" not in default


def test_migrator_role_logs_in_as_owner(tmp_path: Path) -> None:
    env = build_environment(tmp_path, DATABASE_ROLE="migrator")
    default = database_settings(env, AppEnv.LOCAL)[APP_ALIAS]
    assert (default["USER"], default["PASSWORD"]) == (OWNER_ROLE, "owner-secret")


def test_unknown_database_role_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="DATABASE_ROLE"):
        database_settings(build_environment(tmp_path, DATABASE_ROLE="admin"), AppEnv.LOCAL)


@pytest.mark.parametrize("app_env", [AppEnv.TEST, AppEnv.CI])
def test_test_environments_add_owner_alias_and_mirror(tmp_path: Path, app_env: AppEnv) -> None:
    databases = database_settings(build_environment(tmp_path), app_env)
    assert databases[APP_ALIAS]["TEST"] == {"MIRROR": OWNER_ALIAS}
    owner = databases[OWNER_ALIAS]
    assert (owner["USER"], owner["PASSWORD"]) == (OWNER_ROLE, "owner-secret")
    assert owner["OPTIONS"]["options"] == TEST_FLUSH_OPTION
    assert "options" not in databases[APP_ALIAS]["OPTIONS"]


def test_every_alias_must_use_read_committed() -> None:
    good = {"default": {"OPTIONS": {"isolation_level": IsolationLevel.READ_COMMITTED}}}
    bad: dict[str, dict[str, dict[str, object]]] = {"default": {"OPTIONS": {}}}
    assert isolation_problems(good) == []
    assert ids(isolation_problems(bad)) == ["co2p.E010"]


@pytest.mark.parametrize(
    ("app_env", "expected"),
    [
        (AppEnv.LOCAL, ["co2p.E011"]),
        (AppEnv.PRODUCTION, ["co2p.E011"]),
        (AppEnv.TEST, []),
        (AppEnv.CI, []),
    ],
)
def test_flush_option_only_in_test_environments(app_env: AppEnv, expected: list[str]) -> None:
    databases = {"owner": {"OPTIONS": {"options": TEST_FLUSH_OPTION}}}
    assert ids(flush_option_problems(app_env, databases)) == expected
