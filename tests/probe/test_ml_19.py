"""ML-19 (06 13.7): apply_transaction_limits holds inside the transaction only."""

from __future__ import annotations

import datetime as dt

import pytest
from django.db import connections, transaction

from co2platform.platform.db_context import apply_transaction_limits, set_lock_timeout
from co2platform.platform.db_roles import APP_ALIAS

pytestmark = pytest.mark.django_db(transaction=True)

LIMITS_QUERY = (
    "SELECT setting FROM pg_settings WHERE name IN"
    " ('idle_in_transaction_session_timeout', 'lock_timeout', 'statement_timeout') ORDER BY name"
)


def current_limits() -> list[str]:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(LIMITS_QUERY)
        return [str(row[0]) for row in cursor.fetchall()]


def test_limits_hold_only_inside_the_transaction() -> None:
    before = current_limits()
    with transaction.atomic():
        apply_transaction_limits()
        inside = current_limits()
    assert inside == ["60000", "5000", "40000"]
    assert current_limits() == before
    assert before != inside


def lock_timeout() -> str:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT setting FROM pg_settings WHERE name = 'lock_timeout'")
        row = cursor.fetchone()
    assert row is not None
    return str(row[0])


def test_set_lock_timeout_holds_only_inside_the_transaction() -> None:
    before = lock_timeout()
    with transaction.atomic():
        set_lock_timeout(dt.timedelta(milliseconds=200))
        inside = lock_timeout()
    assert inside == "200"
    assert before != inside
    assert lock_timeout() == before
