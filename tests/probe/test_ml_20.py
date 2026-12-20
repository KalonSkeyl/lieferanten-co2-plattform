"""ML-20 (06 13.7): a column UPDATE right without the table right, read by three functions."""

from __future__ import annotations

import pytest
from django.db import connections

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE

pytestmark = pytest.mark.django_db(transaction=True)


def privilege(query: str, *args: str) -> bool:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(query, [APP_ROLE, *args])
        row = cursor.fetchone()
    assert row is not None
    return bool(row[0])


def test_column_update_right_is_seen_only_by_the_column_functions() -> None:
    table = "public.probe_record"
    assert not privilege("SELECT has_table_privilege(%s, %s, %s)", table, "UPDATE")
    assert privilege("SELECT has_column_privilege(%s, %s, %s, %s)", table, "lock_anchor", "UPDATE")
    assert not privilege("SELECT has_column_privilege(%s, %s, %s, %s)", table, "label", "UPDATE")
    assert privilege("SELECT has_any_column_privilege(%s, %s, %s)", table, "UPDATE")
