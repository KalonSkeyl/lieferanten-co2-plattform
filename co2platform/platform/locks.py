"""Advisory locks of 06 6.5.

Keys are (namespace, 0) as two int4 values, the same key the statement trigger co2p_10 takes.
Row locks go through lock_rows, the only select_for_update of the code (P03). This module never
sets a setting itself; the lock timeout goes through db_context.set_lock_timeout.
"""

from __future__ import annotations

import uuid
from enum import IntEnum
from typing import Final

from django.db import OperationalError, connections
from django.db.models import Model, QuerySet

from co2platform.platform import limits
from co2platform.platform.db_context import require_transaction, set_lock_timeout
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict
from co2platform.platform.inventory import ROW_LOCK_TABLES

LOCK_NOT_AVAILABLE: Final = "55P03"


class LockNamespace(IntEnum):
    CALC_INPUTS = 1
    ERP_IMPORT = 2
    SUPPLIER_IMPORT = 3
    FACTOR_IMPORT = 4
    INVITATION_IMPORT = 5
    PACT_EXPORT = 6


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


def scope_key(scope: uuid.UUID | None) -> int:
    """Second key of 06 6.5: the last four bytes; the leading bytes of UUIDv7 are time."""
    return 0 if scope is None else int.from_bytes(scope.bytes[-4:], "big", signed=True)


def lock_exclusive(namespace: LockNamespace, scope: uuid.UUID | None = None) -> None:
    """Import lock (06 10.5): exclusive, waits at most LOCK_TIMEOUT_IMPORT, then E_IMPORT_RUNNING.

    Always before lock_calc_inputs_shared (6.5 lock order). Afterwards lock_timeout is
    LOCK_TIMEOUT_DEFAULT, as after lock_calc_inputs_shared.
    """
    require_transaction()
    set_lock_timeout(limits.LOCK_TIMEOUT_IMPORT)
    with connections[APP_ALIAS].cursor() as cursor:
        try:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s::integer, %s::integer)",
                [str(namespace.value), str(scope_key(scope))],
            )
        except OperationalError as error:
            if getattr(error.__cause__, "sqlstate", None) == LOCK_NOT_AVAILABLE:
                raise Conflict("E_IMPORT_RUNNING") from error
            raise
    set_lock_timeout(limits.LOCK_TIMEOUT_DEFAULT)


def lock_rows[M: Model](queryset: QuerySet[M], *, no_key: bool) -> list[M]:
    """Lock the rows in key order for the running transaction (06 7.3).

    Only tables of ROW_LOCK_TABLES; no_key=True takes FOR NO KEY UPDATE, which does not block
    inserts that reference the row.
    """
    table = queryset.model._meta.db_table
    if table not in ROW_LOCK_TABLES:
        raise ValueError(f"no row locks on {table} (inventory.ROW_LOCK_TABLES)")
    require_transaction()
    return list(queryset.select_for_update(no_key=no_key).order_by("pk"))
