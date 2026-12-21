"""Database objects against the spec (04 4.13, 06 8.2 Nr. 5): functions, RLS, policies, triggers,
CHECK and index names, the literal platform_db migrations, and the behaviour of RLS, stamps and
immutability."""

from __future__ import annotations

import datetime as dt
import importlib
import uuid

import pytest
from django.apps import apps
from django.db import ProgrammingError, connections, migrations, transaction
from django.db.migrations.loader import MigrationLoader

from co2platform.accounts.models import Organization
from co2platform.audit.models import AuditEvent
from co2platform.platform.db_roles import APP_ALIAS, OWNER_ALIAS
from co2platform.platform.inventory import LATER_SPEC_TABLES, RLS_TABLES, SPEC_PACKAGES
from co2platform.platform.migration_ops import add_check_constraints
from co2platform.platform.spec import sql as spec_sql
from tests.probe.inventory import PROBE_TABLES

pytestmark = pytest.mark.django_db(transaction=True)

EVENT = {"actor_kind": "system", "action": "test.recorded", "object_type": "audit_event"}
TRIGGER_QUERY = """
SELECT c.relname, t.tgname, p.proname, t.tgtype, t.tgenabled, t.tgdeferrable, t.tginitdeferred,
       ARRAY(SELECT a.attname::text FROM pg_attribute a
             WHERE a.attrelid = t.tgrelid AND a.attnum = ANY (t.tgattr) ORDER BY a.attnum),
       t.tgargs
FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace
"""


def rows(
    sql: str, params: list[list[str]] | None = None, alias: str = APP_ALIAS
) -> list[tuple[object, ...]]:
    with connections[alias].cursor() as cursor:
        cursor.execute(sql, params)
        return [tuple(row) for row in cursor.fetchall()]


def normalize(text: object) -> str:
    return " ".join(str(text).split())


# Tables of a later package that exist already (Plan P05 T1): their CHECK and index names are
# compared like those of SPEC_PACKAGES; they have no RLS, policy or trigger in the spec.
EARLY_TABLES = ("accounts_throttle",)
# Later tables with policies, helpers, guards and stamps in their own platform_db migration.
LATER_TABLES = tuple(table for tables in LATER_SPEC_TABLES.values() for table in tables)


def spec_tables() -> list[str]:
    return [*spec_sql.tables(SPEC_PACKAGES), *EARLY_TABLES, *LATER_TABLES]


def set_context(kind: str, role: str, org: str = "", user: str = "") -> None:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT set_config('app.org_kind', %s, true), set_config('app.role', %s, true),"
            " set_config('app.org_id', %s, true), set_config('app.user_id', %s, true)",
            [kind, role, org, user],
        )


def record_operator_event() -> None:
    with transaction.atomic():
        set_context("operator", "operator_admin")
        AuditEvent.objects.create(**EVENT)


def migration_sql(name: str) -> tuple[list[str], list[str]]:
    module = importlib.import_module(f"co2platform.platform_db.migrations.{name}")
    forward: list[str] = []
    backward: list[str] = []
    for operation in module.Migration.operations:
        forward.extend(operation.sql)
        backward.extend(operation.reverse_sql)
    return forward, backward


def test_functions_match_the_spec() -> None:
    found = {
        str(name): (normalize(source), config, definer)
        for name, source, config, definer in rows(
            "SELECT proname, prosrc, proconfig, prosecdef FROM pg_proc"
            " WHERE pronamespace = 'public'::regnamespace AND starts_with(proname, 'co2p_')"
        )
    }
    expected = {
        function.name: (
            normalize(function.body),
            [spec_sql.SEARCH_PATH_CONFIG],
            function.argument,
        )
        for function in [*spec_sql.FUNCTIONS, *spec_sql.functions_of(LATER_TABLES)]
    }
    assert found == expected


def test_row_level_security_flags() -> None:
    found = [
        row
        for row in rows(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class"
            " WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'"
        )
        if row[0] not in PROBE_TABLES
    ]
    enabled = {str(name) for name, rls, _forced in found if rls}
    expected = {*spec_sql.rls_tables(SPEC_PACKAGES), *spec_sql.rls_tables_of(LATER_TABLES)}
    assert enabled == expected == set(RLS_TABLES)
    assert [name for name, _rls, forced in found if forced] == []


def test_policies_match_the_spec() -> None:
    found = {
        spec_sql.Policy(str(table), str(name), str(command))
        for table, name, command in rows(
            "SELECT tablename, policyname, cmd FROM pg_policies WHERE schemaname = 'public'"
        )
        if table not in PROBE_TABLES
    }
    assert found == {*spec_sql.policies(SPEC_PACKAGES), *spec_sql.policies_of(LATER_TABLES)}


def trigger_key(
    row: tuple[object, ...],
) -> tuple[str, str, str, int, tuple[str, ...], tuple[str, ...]]:
    table, name, function, tgtype, _enabled, _deferrable, _initdeferred, columns, args = row
    assert isinstance(tgtype, int)
    assert isinstance(columns, list)
    assert isinstance(args, bytes)
    arguments = tuple(part.decode() for part in args.split(b"\x00")[:-1])
    return (str(table), str(name), str(function), tgtype, tuple(columns), arguments)


def test_triggers_match_the_spec() -> None:
    found = {trigger_key(row) for row in rows(TRIGGER_QUERY) if row[0] not in PROBE_TABLES}
    expected = {
        (t.table, t.name, t.function, t.tgtype, t.columns, t.args)
        for t in [
            *spec_sql.triggers(SPEC_PACKAGES),
            *spec_sql.triggers_of(LATER_TABLES),
            *spec_sql.guard_triggers_of(LATER_TABLES),
        ]
    }
    assert found == expected


def test_triggers_are_enabled_and_not_deferred() -> None:
    for row in rows(TRIGGER_QUERY):
        assert (row[4], row[5], row[6]) == ("O", False, False), row[1]


def test_check_constraints_match_the_spec() -> None:
    found = set(
        rows(
            "SELECT c.relname, k.conname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid"
            " WHERE k.contype = 'c' AND c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s)",
            [spec_tables()],
        )
    )
    expected = {
        (table, name) for table in spec_tables() for name, _ in spec_sql.check_constraints(table)
    }
    assert found == expected


def test_index_names_match_the_spec() -> None:
    found = {
        (str(table), str(name))
        for table, name in rows(
            "SELECT tablename, indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename = ANY(%s)",
            [spec_tables()],
        )
        if name != f"{table}_pkey"
    }
    expected = {(table, name) for table in spec_tables() for name in spec_sql.index_names(table)}
    assert found == expected


def test_policy_migration_equals_the_generator() -> None:
    assert migration_sql("0001_policies") == (
        spec_sql.policy_sql(SPEC_PACKAGES),
        spec_sql.policy_reverse_sql(SPEC_PACKAGES),
    )


def test_trigger_migration_equals_the_generator() -> None:
    assert migration_sql("0002_triggers") == (
        spec_sql.trigger_migration_sql(SPEC_PACKAGES),
        spec_sql.trigger_migration_reverse_sql(SPEC_PACKAGES),
    )


@pytest.mark.parametrize("name", sorted(LATER_SPEC_TABLES))
def test_later_table_migrations_equal_the_generator(name: str) -> None:
    tables = LATER_SPEC_TABLES[name]
    earlier = [
        t
        for before in sorted(LATER_SPEC_TABLES)
        if before < name
        for t in LATER_SPEC_TABLES[before]
    ]
    assert migration_sql(name) == (
        spec_sql.table_migration_sql(tables, earlier=earlier),
        spec_sql.table_migration_reverse_sql(tables, earlier=earlier),
    )


def test_guard_triggers_fire_only_for_the_application_role() -> None:
    found = {
        str(name): str(definition)
        for name, definition in rows(
            "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger"
            " WHERE starts_with(tgname, 'co2p_45') OR starts_with(tgname, 'co2p_46')"
            " OR starts_with(tgname, 'co2p_50')"
        )
    }
    assert set(found) == {t.name for t in spec_sql.guard_triggers_of(LATER_TABLES)}
    assert all("WHEN ((CURRENT_USER = 'co2p_app'::name))" in text for text in found.values())


def test_audit_insert_without_context_is_refused() -> None:
    with pytest.raises(ProgrammingError, match="row-level security"):
        AuditEvent.objects.create(**EVENT)


def test_operator_admin_inserts_and_reads_only_inside_its_context() -> None:
    with transaction.atomic():
        set_context("operator", "operator_admin")
        AuditEvent.objects.create(**EVENT)
        assert AuditEvent.objects.count() == 1
    assert AuditEvent.objects.count() == 0


def test_supplier_inserts_only_own_events_and_reads_none() -> None:
    org, user = uuid.uuid7(), uuid.uuid7()
    own = {
        "actor_kind": "user",
        "actor_user_id": user,
        "actor_org_id": org,
        "action": "test.recorded",
    }
    with transaction.atomic():
        set_context("supplier", "supplier_admin", str(org), str(user))
        AuditEvent.objects.create(**own, supplier_org_id=org, object_type="audit_event")
        assert AuditEvent.objects.count() == 0
    with pytest.raises(ProgrammingError, match="row-level security"), transaction.atomic():
        set_context("supplier", "supplier_admin", str(org), str(user))
        AuditEvent.objects.create(**own, supplier_org_id=uuid.uuid7(), object_type="audit_event")


def test_occurred_at_comes_from_the_database_clock() -> None:
    before = rows("SELECT clock_timestamp()")[0][0]
    with transaction.atomic():
        set_context("operator", "operator_admin")
        event = AuditEvent.objects.create(
            **EVENT, occurred_at=dt.datetime(2000, 1, 1, tzinfo=dt.UTC)
        )
        stored = AuditEvent.objects.get(pk=event.pk).occurred_at
    assert isinstance(before, dt.datetime)
    assert stored >= before


@pytest.mark.parametrize(
    "statement",
    ["UPDATE public.audit_event SET action = 'changed'", "DELETE FROM public.audit_event"],
)
def test_audit_events_are_immutable_even_for_the_owner(statement: str) -> None:
    record_operator_event()
    with pytest.raises(ProgrammingError, match="E_IMMUTABLE audit_event"):
        rows(statement + " RETURNING id", alias=OWNER_ALIAS)


def test_truncate_is_refused_without_test_flush() -> None:
    with (
        pytest.raises(ProgrammingError, match="E_NO_TRUNCATE audit_event"),
        transaction.atomic(using=OWNER_ALIAS),
        connections[OWNER_ALIAS].cursor() as cursor,
    ):
        cursor.execute("SELECT set_config('co2p.test_flush', 'off', true)")
        cursor.execute("TRUNCATE public.audit_event")


def test_stamp_refuses_a_value_on_insert() -> None:
    with pytest.raises(ProgrammingError, match="E_STAMP_ON_INSERT deactivated_at"):
        Organization.objects.create(
            kind="supplier",
            name="Stamped supplier",
            status="deactivated",
            deactivated_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
            deactivation_reason="other",
        )


def test_stamp_sets_the_value_on_update_and_allows_reset() -> None:
    org = Organization.objects.create(kind="supplier", name="Supplier")
    before = rows("SELECT clock_timestamp()")[0][0]
    Organization.objects.filter(pk=org.pk).update(
        status="deactivated",
        deactivated_at=dt.datetime(2000, 1, 1, tzinfo=dt.UTC),
        deactivation_reason="other",
    )
    stamped = Organization.objects.get(pk=org.pk).deactivated_at
    assert isinstance(before, dt.datetime)
    assert stamped is not None
    assert stamped >= before
    Organization.objects.filter(pk=org.pk).update(
        status="active", deactivated_at=None, deactivation_reason=None
    )
    assert Organization.objects.get(pk=org.pk).deactivated_at is None


def test_created_at_cannot_be_changed() -> None:
    org = Organization.objects.create(kind="supplier", name="Supplier")
    with pytest.raises(ProgrammingError, match="E_STAMP_FIXED created_at"):
        Organization.objects.filter(pk=org.pk).update(
            created_at=dt.datetime(2000, 1, 1, tzinfo=dt.UTC)
        )


def test_update_of_other_columns_keeps_created_at() -> None:
    org = Organization.objects.create(kind="supplier", name="Supplier")
    created = Organization.objects.get(pk=org.pk).created_at
    Organization.objects.filter(pk=org.pk).update(name="x")
    stored = Organization.objects.get(pk=org.pk)
    assert (stored.name, stored.created_at) == ("x", created)


def test_created_at_cannot_be_changed_even_by_the_owner() -> None:
    org = Organization.objects.create(kind="supplier", name="Supplier")
    with (
        pytest.raises(ProgrammingError, match="E_STAMP_FIXED created_at"),
        connections[OWNER_ALIAS].cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE public.accounts_organization SET created_at = '2000-01-01 00:00:00+00'"
            " WHERE id = %s",
            [org.pk],
        )


def statements(operation: migrations.RunSQL) -> tuple[list[str], list[str]]:
    forward, backward = operation.sql, operation.reverse_sql
    assert isinstance(forward, list)
    assert isinstance(backward, list)
    assert all(isinstance(statement, str) for statement in [*forward, *backward])
    return [str(statement) for statement in forward], [str(statement) for statement in backward]


def creating_migration_checks(table: str) -> list[tuple[list[str], list[str]]]:
    """(sql, reverse_sql) of every RunSQL with ADD CONSTRAINT … CHECK on `table` in the migration
    that creates the table; foreign keys from same_org_fk are not CHECK constraints."""
    model = next(m for m in apps.get_models() if m._meta.db_table == table)
    loader = MigrationLoader(None, ignore_no_migrations=True)
    found: list[tuple[list[str], list[str]]] = []
    for (app_label, _name), migration in loader.disk_migrations.items():
        if app_label != model._meta.app_label:
            continue
        creates = any(
            isinstance(op, migrations.CreateModel) and op.name_lower == model._meta.model_name
            for op in migration.operations
        )
        if not creates:
            continue
        marker = f"ALTER TABLE public.{table} ADD CONSTRAINT"
        for op in migration.operations:
            if isinstance(op, migrations.RunSQL):
                forward, backward = statements(op)
                if any(marker in s and " CHECK (" in s for s in forward):
                    found.append((forward, backward))
    return found


def test_check_migrations_equal_the_generator() -> None:
    for table in spec_tables():
        expected = statements(add_check_constraints(table, spec_sql.check_constraints(table)))
        wanted = [expected] if expected[0] else []
        assert creating_migration_checks(table) == wanted, table
