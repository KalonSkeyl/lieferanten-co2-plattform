"""Health routes of 06 9.5: /healthz/ without the database, /readyz/ with role, RLS, functions
and migrations; both open their own transactions."""

from __future__ import annotations

import logging
from typing import Final

from django.db import DatabaseError, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, HttpResponse

from co2platform.platform.db_context import apply_transaction_limits
from co2platform.platform.db_guard import DatabaseRoleViolation, role_problems
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.inventory import RLS_TABLES
from co2platform.platform.logging import log_event
from co2platform.platform.middleware import own_transactions

logger = logging.getLogger(__name__)
CONTEXT_FUNCTIONS: Final = (
    "co2p_ctx_kind()",
    "co2p_ctx_org()",
    "co2p_ctx_role()",
    "co2p_ctx_user()",
)
RLS_QUERY: Final = (
    "SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace"
    " AND c.relname = ANY(%s) AND c.relrowsecurity"
)
FUNCTION_QUERY: Final = (
    "SELECT f FROM unnest(%s::text[]) AS f WHERE to_regprocedure('public.' || f) IS NULL"
)


def readiness_problems() -> list[str]:
    """Names of the failed readiness conditions; empty when the instance may take traffic."""
    connection = connections[APP_ALIAS]
    with transaction.atomic(using=APP_ALIAS):
        apply_transaction_limits()
        with connection.cursor() as cursor:
            problems = role_problems(cursor)
            if problems:
                log_event(
                    logger, "db_role_violation", level=logging.ERROR, problems=", ".join(problems)
                )
            cursor.execute(RLS_QUERY, [sorted(RLS_TABLES)])
            protected = {str(row[0]) for row in cursor.fetchall()}
            problems += [f"rls_off:{table}" for table in sorted(RLS_TABLES - protected)]
            cursor.execute(FUNCTION_QUERY, [list(CONTEXT_FUNCTIONS)])
            problems += [f"function_missing:{row[0]}" for row in cursor.fetchall()]
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            problems.append("migrations_pending")
    return problems


@own_transactions
def healthz(request: HttpRequest) -> HttpResponse:
    return HttpResponse("ok", content_type="text/plain")


@own_transactions
def readyz(request: HttpRequest) -> HttpResponse:
    try:
        problems = readiness_problems()
    except (DatabaseError, DatabaseRoleViolation) as error:
        problems = [f"database:{type(error).__name__}"]
    if problems:
        log_event(logger, "not_ready", level=logging.WARNING, problems=", ".join(problems))
        return HttpResponse("not ready", status=503, content_type="text/plain")
    return HttpResponse("ready", content_type="text/plain")
