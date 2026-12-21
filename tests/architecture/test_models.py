"""Model rules of 06 6.5 Nr. 1a (5.5 Nr. 7), the tables of package 0 (04 8.6), the throttle
table and the setup tables of package 1 (Plan P05 T1, P06a) and the factor and import tables
of package 2 (Plan P06a), the ERP tables of package 3 (Plan P06b) and the supplier tables
of packages 4 and 5 (Plan P07a) and the run tables of package 6 (Plan P09a, P09b)."""

from __future__ import annotations

import uuid

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models.fields import NOT_PROVIDED

EXPECTED_TABLES = {
    "accounts.Organization": "accounts_organization",
    "accounts.User": "accounts_user",
    "accounts.Invitation": "accounts_invitation",
    "accounts.Throttle": "accounts_throttle",
    "audit.AuditEvent": "audit_event",
    "factors.Material": "factors_material",
    "factors.MaterialVersion": "factors_material_version",
    "factors.MaterialAlias": "factors_material_alias",
    "factors.MaterialAliasVersion": "factors_material_alias_version",
    "factors.EmissionFactor": "factors_emission_factor",
    "factors.EmissionFactorVersion": "factors_emission_factor_version",
    "factors.FactorSet": "factors_factor_set",
    "factors.FactorSetVersion": "factors_factor_set_version",
    "factors.FactorSetEntry": "factors_factor_set_entry",
    "factors.FactorSetActivation": "factors_factor_set_activation",
    "factors.ImportLog": "factors_import_log",
    "accounts.Configuration": "accounts_configuration",
    "accounts.OperatorPublic": "accounts_operator_public",
    "accounts.SetupStep": "accounts_setup_step",
    "platform.StagedUpload": "platform_staged_upload",
    "erp.Product": "erp_product",
    "erp.ProductVersion": "erp_product_version",
    "erp.Part": "erp_part",
    "erp.PartVersion": "erp_part_version",
    "erp.Bom": "erp_bom",
    "erp.BomVersion": "erp_bom_version",
    "erp.BomPosition": "erp_bom_position",
    "erp.PartPurchase": "erp_part_purchase",
    "erp.SupplierVersion": "erp_supplier_version",
    "erp.SupplierNumber": "erp_supplier_number",
    "erp.ImportLog": "erp_import_log",
    "suppliers.ImportLog": "suppliers_import_log",
    "suppliers.Comment": "suppliers_comment",
    "suppliers.ReviewDecision": "suppliers_review_decision",
    "suppliers.DataRequest": "suppliers_data_request",
    "suppliers.DataRequestItem": "suppliers_data_request_item",
    "suppliers.DatasetDraft": "suppliers_dataset_draft",
    "suppliers.Dataset": "suppliers_dataset",
    "suppliers.DatasetRevocation": "suppliers_dataset_revocation",
    "suppliers.DatasetVersion": "suppliers_dataset_version",
    "suppliers.VersionLine": "suppliers_version_line",
    "suppliers.SiteYear": "suppliers_site_year",
    "suppliers.SiteYearVersion": "suppliers_site_year_version",
    "suppliers.AdditionalComponent": "suppliers_additional_component",
    "suppliers.AdditionalComponentVersion": "suppliers_additional_component_version",
    "runs.Run": "runs_run",
    "runs.RunEvent": "runs_run_event",
    "runs.RunSnapshot": "runs_run_snapshot",
    "runs.ProductResult": "runs_product_result",
    "runs.PositionResult": "runs_position_result",
    "runs.Hotspot": "runs_hotspot",
    "runs.Scope3Result": "runs_scope3_result",
    "runs.SupplierRank": "runs_supplier_rank",
    "reporting.ReportExport": "reporting_report_export",
    "reporting.PactExport": "reporting_pact_export",
}
# 04 reporting_pact_export: the key is the PACT id, a UUID v4 (05 13.2, Plan P10b D7).
UUID4_KEYS = frozenset({"reporting.PactExport"})


def project_models() -> list[type[models.Model]]:
    return [model for model in apps.get_models() if model.__module__.startswith("co2platform.")]


def test_project_tables_are_those_built_so_far() -> None:
    tables = {model._meta.label: model._meta.db_table for model in project_models()}
    assert tables == EXPECTED_TABLES


def test_user_model_is_accounts_user() -> None:
    assert settings.AUTH_USER_MODEL == "accounts.User"
    assert get_user_model()._meta.label == "accounts.User"


@pytest.mark.parametrize("model", project_models(), ids=lambda model: model._meta.label)
def test_primary_key_is_a_uuid_from_python(model: type[models.Model]) -> None:
    primary_key = model._meta.pk
    assert isinstance(primary_key, models.UUIDField)
    expected = uuid.uuid4 if model._meta.label in UUID4_KEYS else uuid.uuid7
    assert primary_key.default is expected


@pytest.mark.parametrize("model", project_models(), ids=lambda model: model._meta.label)
def test_no_database_defaults_or_generated_fields(model: type[models.Model]) -> None:
    for field in model._meta.concrete_fields:
        assert field.db_default is NOT_PROVIDED, field.name
        assert not isinstance(field, models.GeneratedField), field.name
