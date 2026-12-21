"""Closed rights of co2p_app (06 8.2 Nr. 5) and the schema inventory (02 IT-15)."""

from __future__ import annotations

import pytest
from django.db import connections

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE
from co2platform.platform.inventory import INSERT_ONLY_TABLES, NO_RLS_TABLES, RLS_TABLES
from tests.probe.inventory import COLUMN_UPDATES, PROBE_GRANTS, PROBE_TABLES

pytestmark = pytest.mark.django_db(transaction=True)

READ = frozenset({"SELECT"})
READ_WRITE = frozenset({"SELECT", "INSERT", "UPDATE"})
APPEND = frozenset({"SELECT", "INSERT"})
EXPECTED_GRANTS: dict[str, frozenset[str]] = {
    "django_migrations": READ,
    "django_content_type": READ,
    "auth_permission": READ,
    "auth_group": READ,
    "auth_group_permissions": READ,
    "django_session": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "accounts_organization": READ_WRITE,
    "accounts_user": READ_WRITE,
    "accounts_invitation": READ_WRITE,
    "accounts_throttle": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "accounts_configuration": APPEND,
    "accounts_operator_public": READ_WRITE,
    "accounts_setup_step": APPEND,
    "audit_event": frozenset({"SELECT", "INSERT"}),
    "factors_material": APPEND,
    "factors_material_version": APPEND,
    "factors_material_alias": APPEND,
    "factors_material_alias_version": APPEND,
    "factors_emission_factor": APPEND,
    "factors_emission_factor_version": APPEND,
    "factors_factor_set": APPEND,
    "factors_factor_set_version": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "factors_factor_set_entry": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "factors_factor_set_activation": APPEND,
    "factors_import_log": APPEND,
    "platform_staged_upload": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "erp_product": APPEND,
    "erp_product_version": APPEND,
    "erp_part": APPEND,
    "erp_part_version": APPEND,
    "erp_bom": APPEND,
    "erp_bom_version": APPEND,
    "erp_bom_position": APPEND,
    "erp_part_purchase": APPEND,
    "erp_supplier_version": APPEND,
    "erp_supplier_number": APPEND,
    "erp_import_log": APPEND,
    "suppliers_import_log": APPEND,
    "suppliers_comment": APPEND,
    "suppliers_review_decision": APPEND,
    "suppliers_data_request": READ_WRITE,
    "suppliers_data_request_item": frozenset({"SELECT", "INSERT", "DELETE"}),
    "suppliers_dataset": APPEND,
    "suppliers_dataset_draft": frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
    "suppliers_dataset_revocation": APPEND,
    "suppliers_dataset_version": APPEND,
    "suppliers_version_line": APPEND,
    "suppliers_site_year": frozenset({"SELECT", "INSERT", "DELETE"}),
    "suppliers_site_year_version": APPEND,
    "suppliers_additional_component": APPEND,
    "suppliers_additional_component_version": APPEND,
    "runs_run": APPEND,
    "runs_run_event": APPEND,
    "runs_run_snapshot": APPEND,
    "runs_product_result": APPEND,
    "runs_position_result": APPEND,
    "runs_hotspot": APPEND,
    "runs_scope3_result": APPEND,
    "runs_supplier_rank": APPEND,
    "reporting_report_export": APPEND,
    "reporting_pact_export": APPEND,
    **PROBE_GRANTS,
}
# Column rights of 04 (column `rechte`, "U (…)") on tables without UPDATE on the whole table.
COLUMN_GRANTS: dict[str, frozenset[str]] = {
    "suppliers_data_request_item": frozenset(
        {
            "cancelled_at",
            "cancelled_reason",
            "draft_open",
            "item_units_hint",
            "supplied_parts",
            "part_no",
            "name",
            "base_unit",
            "kg_per_base_unit",
            "material_key",
            "supplier_part_no",
        }
    ),
    "suppliers_dataset": frozenset({"first_submitted_at", "lock_anchor"}),
    "suppliers_dataset_version": frozenset({"changes_requested_at", "approved_at", "retracted_at"}),
    "suppliers_site_year": frozenset({"content", "lock_version", "updated_at", "updated_by_id"}),
}
CHECKED_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def rows(sql: str, params: list[str] | None = None) -> list[tuple[object, ...]]:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(sql, params)
        return [tuple(row) for row in cursor.fetchall()]


def public_tables() -> set[str]:
    return {
        str(name) for (name,) in rows("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    }


def has_privilege(function: str, table: str, privilege: str) -> bool:
    query = {
        "table": "SELECT has_table_privilege(%s, %s, %s)",
        "any_column": "SELECT has_any_column_privilege(%s, %s, %s)",
    }[function]
    return bool(rows(query, [APP_ROLE, f"public.{table}", privilege])[0][0])


def test_every_table_has_an_expected_grant_entry() -> None:
    assert public_tables() == set(EXPECTED_GRANTS)


def test_inventory_partitions_the_schema() -> None:
    assert RLS_TABLES.isdisjoint(NO_RLS_TABLES)
    assert public_tables() - PROBE_TABLES == RLS_TABLES | NO_RLS_TABLES


@pytest.mark.parametrize("table", sorted(EXPECTED_GRANTS))
def test_app_role_has_exactly_the_expected_privileges(table: str) -> None:
    granted = {p for p in CHECKED_PRIVILEGES if has_privilege("table", table, p)}
    assert granted == EXPECTED_GRANTS[table]


def test_no_column_update_without_table_update() -> None:
    for table, privileges in EXPECTED_GRANTS.items():
        if "UPDATE" not in privileges and table not in {*COLUMN_UPDATES, *COLUMN_GRANTS}:
            assert not has_privilege("any_column", table, "UPDATE"), table


@pytest.mark.parametrize("table", sorted(COLUMN_GRANTS))
def test_column_updates_are_exactly_those_of_the_spec(table: str) -> None:
    found = rows(
        "SELECT column_name FROM information_schema.column_privileges"
        " WHERE grantee = %s AND table_name = %s AND privilege_type = 'UPDATE'",
        [APP_ROLE, table],
    )
    assert {str(name) for (name,) in found} == COLUMN_GRANTS[table]


def test_insert_only_tables_have_neither_update_nor_delete() -> None:
    for table in INSERT_ONLY_TABLES:
        assert EXPECTED_GRANTS[table].isdisjoint({"UPDATE", "DELETE"}), table


def test_schema_usage_without_create() -> None:
    row = rows(
        "SELECT has_schema_privilege(%s, 'public', 'USAGE'), has_schema_privilege(%s, 'public', 'CREATE')",
        [APP_ROLE, APP_ROLE],
    )[0]
    assert row == (True, False)


def test_app_role_cannot_create_temporary_tables() -> None:
    rights = rows("SELECT has_database_privilege(%s, current_database(), 'TEMPORARY')", [APP_ROLE])
    assert rights == [(False,)]
