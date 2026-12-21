"""Inventory of the public schema (06 8.2, 13.1): every table is in exactly one of
RLS_TABLES and NO_RLS_TABLES."""

from __future__ import annotations

from typing import Final

DJANGO_TABLES: Final = frozenset(
    {
        "django_migrations",
        "django_content_type",
        "django_session",
        "auth_permission",
        "auth_group",
        "auth_group_permissions",
    }
)
ACCOUNT_TABLES: Final = frozenset(
    {"accounts_organization", "accounts_user", "accounts_invitation", "accounts_throttle"}
)
FACTOR_TABLES: Final = (
    "factors_material",
    "factors_material_version",
    "factors_material_alias",
    "factors_material_alias_version",
    "factors_emission_factor",
    "factors_emission_factor_version",
    "factors_factor_set",
    "factors_factor_set_version",
    "factors_factor_set_entry",
    "factors_factor_set_activation",
)
IMPORT_TABLES: Final = ("platform_staged_upload", "factors_import_log")
SETUP_TABLES: Final = ("accounts_configuration", "accounts_operator_public", "accounts_setup_step")
# The ERP tables of package 3 that P06b builds (Plan P06b D2); erp_product_detail,
# erp_part_customer_supplied, erp_procurement_total and erp_supplier_note come later or never.
ERP_TABLES: Final = (
    "erp_product",
    "erp_product_version",
    "erp_part",
    "erp_part_version",
    "erp_bom",
    "erp_bom_version",
    "erp_bom_position",
    "erp_part_purchase",
    "erp_supplier_version",
    "erp_supplier_number",
    "erp_import_log",
)
# The supplier tables of packages 4 and 5 that P07a builds (Plan P07a D4); P08 adds the review
# decision and the comment; evidence, derivation, check point, profile and source tables come later.
SUPPLIER_TABLES: Final = (
    "suppliers_data_request",
    "suppliers_data_request_item",
    "suppliers_dataset",
    "suppliers_dataset_draft",
    "suppliers_dataset_revocation",
    "suppliers_dataset_version",
    "suppliers_version_line",
    "suppliers_site_year",
    "suppliers_site_year_version",
)
# The import log of the supplier CSV (Plan P07b D5).
SUPPLIER_IMPORT_TABLES: Final = ("suppliers_import_log",)
# The review of a submitted version (Plan P08 D1).
SUPPLIER_REVIEW_TABLES: Final = ("suppliers_comment", "suppliers_review_decision")
# The run tables of package 6 that P09a builds (Plan P09a D1).
RUN_TABLES: Final = (
    "runs_run",
    "runs_run_event",
    "runs_run_snapshot",
    "runs_product_result",
)
# Results per position, hotspots, Scope 3 result and supplier ranking (Plan P09b D1); the batch
# of "Alle berechnen" comes later.
RUN_RESULT_TABLES: Final = (
    "runs_position_result",
    "runs_hotspot",
    "runs_scope3_result",
    "runs_supplier_rank",
)
# The additional components of a product; P10b enters only the single value of own
# manufacturing (Plan P10b D2).
ADDITIONAL_TABLES: Final = (
    "suppliers_additional_component",
    "suppliers_additional_component_version",
)
# The protocol of the report exports (Plan P10a).
REPORT_TABLES: Final = ("reporting_report_export",)
# The PACT exports (Plan P10b).
PACT_TABLES: Final = ("reporting_pact_export",)
RLS_TABLES: Final = frozenset(
    {
        "audit_event",
        *FACTOR_TABLES,
        *IMPORT_TABLES,
        *SETUP_TABLES,
        *ERP_TABLES,
        *SUPPLIER_TABLES,
        *SUPPLIER_IMPORT_TABLES,
        *SUPPLIER_REVIEW_TABLES,
        *RUN_TABLES,
        *RUN_RESULT_TABLES,
        *REPORT_TABLES,
        *ADDITIONAL_TABLES,
        *PACT_TABLES,
    }
)
NO_RLS_TABLES: Final = DJANGO_TABLES | ACCOUNT_TABLES
INSERT_ONLY_TABLES: Final = frozenset({"audit_event"})

# Spec packages whose tables exist; platform_db migrations and test_db_objects cover exactly these.
SPEC_PACKAGES: Final = frozenset({"0"})
# Tables of later packages that exist already, by the platform_db migration that holds their
# policies, helpers, guards and stamps (spec.sql.table_migration_sql; Plan P06a D2).
LATER_SPEC_TABLES: Final = {
    "0004_factors": FACTOR_TABLES,
    "0005_imports": IMPORT_TABLES,
    "0006_setup": SETUP_TABLES,
    "0007_erp": ERP_TABLES,
    "0008_suppliers": SUPPLIER_TABLES,
    "0009_supplier_imports": SUPPLIER_IMPORT_TABLES,
    "0010_supplier_reviews": SUPPLIER_REVIEW_TABLES,
    "0011_runs": RUN_TABLES,
    "0012_run_results": RUN_RESULT_TABLES,
    "0013_reports": REPORT_TABLES,
    "0014_additional_components": ADDITIONAL_TABLES,
    "0015_pact_exports": PACT_TABLES,
}

# Tables that platform.locks.lock_rows may lock (06 7.3); co2p_app has UPDATE on each.
ROW_LOCK_TABLES: Final = frozenset({"accounts_organization"})
