"""Roles of 06 8.2 and 13.6 Nr. 6: tests log in as co2p_app, which owns nothing and bypasses no RLS."""

from __future__ import annotations

import uuid

import pytest
from django.db import connections

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE, OWNER_ALIAS, OWNER_ROLE

pytestmark = pytest.mark.django_db(transaction=True)


def fetch_one(
    sql: str, params: list[str] | None = None, alias: str = APP_ALIAS
) -> tuple[object, ...]:
    with connections[alias].cursor() as cursor:
        cursor.execute(sql, params)
        row = cursor.fetchone()
    assert row is not None
    return tuple(row)


def test_default_alias_logs_in_as_app_role() -> None:
    assert fetch_one("SELECT current_user, session_user") == (APP_ROLE, APP_ROLE)


def test_owner_alias_logs_in_as_owner_with_test_flush() -> None:
    row = fetch_one(
        "SELECT current_user, current_setting('co2p.test_flush', true)", alias=OWNER_ALIAS
    )
    assert row == (OWNER_ROLE, "on")


def test_app_role_has_no_elevated_attributes() -> None:
    row = fetch_one(
        "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = %s",
        [APP_ROLE],
    )
    assert row == (False, False, False, False)


def test_owner_role_is_no_superuser_and_bypasses_no_rls() -> None:
    row = fetch_one(
        "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = %s",
        [OWNER_ROLE],
    )
    assert row == (False, False, True, False)


def test_app_role_owns_nothing() -> None:
    row = fetch_one(
        "SELECT"
        " (SELECT count(*) FROM pg_class WHERE relowner = %s::regrole),"
        " (SELECT count(*) FROM pg_namespace WHERE nspowner = %s::regrole),"
        " (SELECT count(*) FROM pg_database WHERE datdba = %s::regrole),"
        " (SELECT count(*) FROM pg_proc WHERE proowner = %s::regrole)",
        [APP_ROLE, APP_ROLE, APP_ROLE, APP_ROLE],
    )
    assert row == (0, 0, 0, 0)


def test_app_role_is_not_member_of_the_owner() -> None:
    row = fetch_one(
        "SELECT pg_has_role(%s, %s, 'MEMBER'), pg_has_role(%s, %s, 'MEMBER')",
        [APP_ROLE, OWNER_ROLE, OWNER_ROLE, APP_ROLE],
    )
    assert row == (False, True)


def test_test_database_belongs_to_the_owner() -> None:
    row = fetch_one(
        "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()"
    )
    assert row == (OWNER_ROLE,)


def test_platform_database_is_closed_to_public() -> None:
    test_database = str(fetch_one("SELECT current_database()")[0])
    row = fetch_one(
        "SELECT count(*) FILTER (WHERE a.grantee = 0),"
        " bool_or(a.grantee = %s::regrole AND a.privilege_type = 'CONNECT')"
        " FROM pg_database d, aclexplode(d.datacl) a WHERE d.datname = %s",
        [APP_ROLE, test_database.removeprefix("test_")],
    )
    assert row == (0, True)


def test_row_security_is_active() -> None:
    assert fetch_one("SELECT current_setting('row_security')") == ("on",)


def test_flush_probe_inserts_an_event_as_owner() -> None:
    """Part 1 of the flush check (06 13.6 Nr. 3, ML-04-36): leaves one committed row behind."""
    with connections[OWNER_ALIAS].cursor() as cursor:
        cursor.execute(
            "INSERT INTO audit_event (id, occurred_at, actor_kind, action, object_type)"
            " VALUES (%s, now(), 'system', 'test.flush_probe', 'audit_event')",
            [uuid.uuid7()],
        )
    assert fetch_one("SELECT count(*) FROM audit_event", alias=OWNER_ALIAS) == (1,)


def test_flush_has_emptied_the_table_as_owner() -> None:
    """Part 2: the teardown flush of part 1 ran as the owner with co2p.test_flush=on.

    Runs directly after part 1 (definition order; no random-order plugin is installed). It reads
    as the owner because RLS (T9) hides every row from co2p_app without a context.
    """
    assert fetch_one("SELECT count(*) FROM audit_event", alias=OWNER_ALIAS) == (0,)
