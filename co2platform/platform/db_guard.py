"""Role guard of 06 8.2 and the role check of commands (06 11.10)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.utils import CursorWrapper

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE, OWNER_ROLE

ROLE_QUERY: Final = """
SELECT session_user, current_user, r.rolsuper, r.rolbypassrls,
       pg_has_role(session_user, %s, 'MEMBER'),
       EXISTS (SELECT 1 FROM pg_class c
               WHERE c.relnamespace = 'public'::regnamespace
                 AND pg_has_role(session_user, c.relowner, 'MEMBER'))
FROM pg_roles r
WHERE r.rolname = session_user
"""


class DatabaseRoleViolation(Exception):
    """The login role breaks a condition of 06 8.2; the caller answers 503 (06 9.6).

    The message lists the violated conditions, comma separated.
    """


def problems_from_row(row: Sequence[object]) -> list[str]:
    session_user, current_user, rolsuper, rolbypassrls, member_of_owner, owns = row
    conditions = (
        ("is_app_role", session_user == APP_ROLE),
        ("no_set_role", current_user == session_user),
        ("rolsuper", not rolsuper),
        ("rolbypassrls", not rolbypassrls),
        ("member_of_owner", not member_of_owner),
        ("owns_or_member_of_owner", not owns),
    )
    return [name for name, holds in conditions if not holds]


def role_problems(cursor: CursorWrapper) -> list[str]:
    """Names of the violated conditions, read with one catalog query."""
    cursor.execute(ROLE_QUERY, [OWNER_ROLE])
    row = cursor.fetchone()
    if row is None:
        return ["is_app_role"]
    return problems_from_row(row)


def check_new_connection(sender: object, connection: BaseDatabaseWrapper, **kwargs: object) -> None:
    """connection_created receiver of 06 8.2 (wsgi.py): close a new app connection with a role
    problem, so the next request connects and checks again instead of reusing it."""
    if connection.alias != APP_ALIAS:
        return
    with connection.cursor() as cursor:
        problems = role_problems(cursor)
    if problems:
        connection.close()
        raise DatabaseRoleViolation(", ".join(problems))


def require_app_role() -> None:
    with connections[APP_ALIAS].cursor() as cursor:
        problems = role_problems(cursor)
    if problems:
        raise DatabaseRoleViolation(", ".join(problems))


def require_owner_role() -> None:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_user")
        row = cursor.fetchone()
    if row is None or row[0] != OWNER_ROLE:
        raise DatabaseRoleViolation("is_owner_role")
