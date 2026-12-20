"""Advisory locks of 06 6.5.

Keys are (namespace, 0) as two int4 values, the same key the statement trigger co2p_10 takes.
Row locks (lock_rows) come with P03, with their first reader (P02 D11). This module never sets a
setting itself; the lock timeout goes through db_context.set_lock_timeout.
"""

from __future__ import annotations

from enum import IntEnum
from typing import Final

from django.db import OperationalError, connections

from co2platform.platform import limits
from co2platform.platform.db_context import require_transaction, set_lock_timeout
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict

LOCK_NOT_AVAILABLE: Final = "55P03"


class LockNamespace(IntEnum):
    CALC_INPUTS = 1


def try_lock_calc_run() -> bool:
    """Run lock (06 6.5 Regel 2): exclusive and without waiting; False while a writer holds it."""
    require_transaction()
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT pg_try_advisory_xact_lock(%s::integer, 0)",
            [str(LockNamespace.CALC_INPUTS.value)],
        )
        row = cursor.fetchone()
    return bool(row and row[0])


def lock_calc_inputs_shared() -> None:
    """Writer lock (06 6.5 Regel 3): shared, waits at most LOCK_TIMEOUT_CALC_INPUTS.

    Afterwards lock_timeout is LOCK_TIMEOUT_DEFAULT, not the value found on entry; a caller that
    had set its own value sets it again (K76-13). After CALC_RUNNING the transaction is aborted
    and the caller rolls it back.
    """
    require_transaction()
    set_lock_timeout(limits.LOCK_TIMEOUT_CALC_INPUTS)
    with connections[APP_ALIAS].cursor() as cursor:
        try:
            cursor.execute(
                "SELECT pg_advisory_xact_lock_shared(%s::integer, 0)",
                [str(LockNamespace.CALC_INPUTS.value)],
            )
        except OperationalError as error:
            if getattr(error.__cause__, "sqlstate", None) == LOCK_NOT_AVAILABLE:
                raise Conflict("CALC_RUNNING") from error
            raise
    set_lock_timeout(limits.LOCK_TIMEOUT_DEFAULT)
