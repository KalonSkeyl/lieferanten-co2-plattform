"""Transaction-bound database settings of 06 7.3 and 8.1.

This is the only module that calls set_config (guarded by tests/architecture/test_db_context.py);
every value is local to the transaction (is_local = true) and ends with it.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from django.db import connections, transaction
from django.db.transaction import TransactionManagementError

from co2platform.platform import limits
from co2platform.platform.db_roles import APP_ALIAS

if TYPE_CHECKING:
    from co2platform.platform.access import Actor


def in_transaction() -> bool:
    return connections[APP_ALIAS].in_atomic_block


def require_transaction() -> None:
    if not in_transaction():
        raise TransactionManagementError("the database context needs an open transaction (06 7.3)")


def _milliseconds(value: dt.timedelta) -> str:
    """Whole milliseconds; below 1 ms it would round to 0, which PostgreSQL reads as no limit."""
    if value < dt.timedelta(milliseconds=1):
        raise ValueError(f"a timeout must be at least 1 ms, got {value}")
    return str(value // dt.timedelta(milliseconds=1))


def apply_transaction_limits() -> None:
    """statement_timeout, lock_timeout and idle_in_transaction_session_timeout of 06 10.2."""
    require_transaction()
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT set_config('statement_timeout', %s, true),"
            " set_config('lock_timeout', %s, true),"
            " set_config('idle_in_transaction_session_timeout', %s, true)",
            [
                _milliseconds(limits.STATEMENT_TIMEOUT),
                _milliseconds(limits.LOCK_TIMEOUT_DEFAULT),
                _milliseconds(limits.IDLE_IN_TRANSACTION_TIMEOUT),
            ],
        )


@contextmanager
def short_transaction() -> Iterator[None]:
    """An own transaction with the limits of 06 10.2, for work outside the request transaction."""
    with transaction.atomic(using=APP_ALIAS):
        apply_transaction_limits()
        yield


def set_db_context(actor: Actor | None) -> None:
    """Set app.* for the policies (04 4.11); None sets the anonymous context ''."""
    require_transaction()
    if actor is None:
        values = ["", "", "", ""]
    else:
        values = [actor.org_kind.value, actor.role.value, str(actor.org_id), str(actor.user_id)]
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT set_config('app.org_kind', %s, true), set_config('app.role', %s, true),"
            " set_config('app.org_id', %s, true), set_config('app.user_id', %s, true)",
            values,
        )


def set_lock_timeout(value: dt.timedelta) -> None:
    """lock_timeout for the rest of the transaction (06 6.5 Regel 3, 10.2).

    A caller that raised it for one wait sets LOCK_TIMEOUT_DEFAULT again afterwards, not the value
    it found: the default is the only other value the code sets (K76-13).
    """
    require_transaction()
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT set_config('lock_timeout', %s, true)", [_milliseconds(value)])


def check_deferred_constraints() -> None:
    """Check deferred keys now, so a violation fails inside the caller's savepoint (06 7.3)."""
    require_transaction()
    connections[APP_ALIAS].check_constraints()


def database_clock() -> dt.datetime:
    """The database clock clock_timestamp(), the clock of the stamp trigger co2p_20_stamp (06
    6.5): for a value that must name the stamp a row is about to get (Plan P10b D8)."""
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError("clock_timestamp() returned no row")
    moment: dt.datetime = row[0]
    return moment
