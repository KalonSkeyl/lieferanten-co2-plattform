"""Migration operations for table rights and CHECK constraints (06 8.2 Nr. 1-3, 04 1.3).

Identifiers come only from migration code; each operation has its exact reverse.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final

from django.db import migrations

from co2platform.platform.db_roles import APP_ROLE

TABLE_PRIVILEGES: Final = ("SELECT", "INSERT", "UPDATE", "DELETE")
_IDENTIFIER: Final = re.compile(r"[a-z_][a-z0-9_]{0,62}")


def _identifier(name: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"not a plain SQL identifier: {name!r}")
    return name


def _rights(privileges: Sequence[str], update_columns: Sequence[str]) -> str:
    unknown = [privilege for privilege in privileges if privilege not in TABLE_PRIVILEGES]
    if unknown:
        raise ValueError(f"unknown table privileges: {unknown}")
    if not privileges and not update_columns:
        raise ValueError("no privileges given")
    if "UPDATE" in privileges and update_columns:
        raise ValueError("UPDATE on the table and on columns at once (06 8.2 Nr. 2)")
    parts = [privilege for privilege in TABLE_PRIVILEGES if privilege in privileges]
    if update_columns:
        parts.append(f"UPDATE ({', '.join(_identifier(column) for column in update_columns)})")
    return ", ".join(parts)


def grant_app_rights(
    table: str, privileges: Sequence[str], update_columns: Sequence[str] = ()
) -> migrations.RunSQL:
    """GRANT the listed rights on one table to the application role; reverse is REVOKE."""
    rights = _rights(privileges, update_columns)
    target = f"public.{_identifier(table)}"
    return migrations.RunSQL(
        sql=[f"GRANT {rights} ON TABLE {target} TO {APP_ROLE};"],
        reverse_sql=[f"REVOKE {rights} ON TABLE {target} FROM {APP_ROLE};"],
    )


def grant_schema_usage() -> migrations.RunSQL:
    return migrations.RunSQL(
        sql=[f"GRANT USAGE ON SCHEMA public TO {APP_ROLE};"],
        reverse_sql=[f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE};"],
    )


def add_check_constraints(table: str, checks: Sequence[tuple[str, str]]) -> migrations.RunSQL:
    """Add CHECK constraints given as (name, "CHECK (...)") pairs from the spec (04 1.3)."""
    target = f"public.{_identifier(table)}"
    for _name, condition in checks:
        if not condition.startswith("CHECK ("):
            raise ValueError(f"not a CHECK condition: {condition[:40]!r}")
    return migrations.RunSQL(
        sql=[
            f"ALTER TABLE {target} ADD CONSTRAINT {_identifier(name)} {condition};"
            for name, condition in checks
        ],
        reverse_sql=[
            f"ALTER TABLE {target} DROP CONSTRAINT IF EXISTS {_identifier(name)};"
            for name, _condition in reversed(checks)
        ],
    )


def same_org_fk(table: str, column: str, target: str, *, name: str) -> migrations.RunSQL:
    """Composite key (supplier_org_id, column) -> target (supplier_org_id, id) of 04 4.4.

    NOT DEFERRABLE: a parent of another organization and an unknown parent both fail at the
    INSERT with 23503 and the same constraint name (ML-04-1).
    """
    source = f"public.{_identifier(table)}"
    constraint = _identifier(name)
    return migrations.RunSQL(
        sql=[
            f"ALTER TABLE {source} ADD CONSTRAINT {constraint}"
            f" FOREIGN KEY (supplier_org_id, {_identifier(column)})"
            f" REFERENCES public.{_identifier(target)} (supplier_org_id, id);"
        ],
        reverse_sql=[f"ALTER TABLE {source} DROP CONSTRAINT IF EXISTS {constraint};"],
    )
