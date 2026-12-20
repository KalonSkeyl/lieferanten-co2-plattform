"""ML-04-35 (04 1.5): platform_db forward, back, forward. The way back removes every trigger and
function (probe.0002 depends on platform_db.0001 and goes with it), the way forward restores the
same triggers in the same state: identity as in test_db_objects.trigger_key, plus enabled,
deferrable and initially deferred. Policies, row security, the grants of co2p_app and the
constraints in public come back unchanged as well. If the way forward fails, the session stops:
later tests would otherwise run against a partial schema."""

from __future__ import annotations

from collections import Counter

import pytest
from django.core.management import call_command
from django.db import connections

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE, OWNER_ALIAS
from tests.integration.platform.test_db_objects import TRIGGER_QUERY, rows, trigger_key

pytestmark = pytest.mark.django_db(transaction=True)
FUNCTIONS = (
    "SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace"
    " AND (starts_with(proname, 'co2p_') OR starts_with(proname, 'probe_'))"
)
INTACT = ("O", False, False)  # tgenabled, tgdeferrable, tginitdeferred
CATALOG = {
    "policies": (
        "SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies"
        " WHERE schemaname = 'public'"
    ),
    "row_security": (
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
        " WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p')"
    ),
    "table_grants": (
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants"
        " WHERE table_schema = 'public' AND grantee = %s"
    ),
    "column_grants": (
        "SELECT table_name, column_name, privilege_type FROM information_schema.column_privileges"
        " WHERE table_schema = 'public' AND grantee = %s"
    ),
    "constraints": (
        "SELECT conrelid::regclass::text, conname, contype, condeferrable FROM pg_constraint"
        " WHERE connamespace = 'public'::regnamespace"
    ),
}


def triggers() -> dict[object, tuple[object, ...]]:
    """trigger_key -> (tgenabled, tgdeferrable, tginitdeferred) of every trigger in public."""
    return {trigger_key(row): tuple(row[4:7]) for row in rows(TRIGGER_QUERY)}


def catalog() -> dict[str, Counter[tuple[object, ...]]]:
    """Rows of every CATALOG query as a multiset, so the order of the rows does not matter."""
    found: dict[str, Counter[tuple[object, ...]]] = {}
    with connections[APP_ALIAS].cursor() as cursor:
        for name, sql in CATALOG.items():
            cursor.execute(sql, [APP_ROLE] if "%s" in sql else None)
            found[name] = Counter(tuple(row) for row in cursor.fetchall())
    return found


def migrate_forward() -> None:
    try:
        call_command("migrate", database=OWNER_ALIAS, verbosity=0)
    except Exception as error:  # noqa: BLE001 - any failure leaves a partial schema behind
        pytest.exit(
            f"ML-04-35 left the test database broken: migrate forward failed ({error!r})",
            returncode=1,
        )


def test_platform_db_migrates_back_and_forth() -> None:
    before = triggers()
    catalog_before = catalog()
    assert before
    assert set(before.values()) == {INTACT}
    assert all(catalog_before.values())
    try:
        call_command("migrate", "platform_db", "zero", database=OWNER_ALIAS, verbosity=0)
        assert triggers() == {}
        assert rows(FUNCTIONS) == [(0,)]
    finally:
        migrate_forward()
    assert triggers() == before
    assert catalog() == catalog_before
