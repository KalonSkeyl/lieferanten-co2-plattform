"""The selectors a PACT file is made of (Plan P10b T2): the stored product run, the company data,
the product texts, the fossil carbon of the materials and the site facts, each at the cutoff."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from django.utils import timezone

from co2platform.accounts.setup import CompanyData, company_data_at
from co2platform.calc.types import GwpBasis
from co2platform.erp.calc_inputs import ProductFacts, product_facts
from co2platform.factors.calc_inputs import fossil_carbon
from co2platform.platform.access import acting_as
from co2platform.runs.selectors import ExportOwn, export_run
from co2platform.runs.services import start_run, start_scope3_run
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.calc_inputs import SiteFacts, site_facts
from tests.builders import company_config
from tests.integration.suppliers.test_demo import demo

pytestmark = pytest.mark.django_db(transaction=True)


def own(year: int) -> OwnManufacturing:
    return OwnManufacturing(
        value=Decimal("4.5"),
        gwp=GwpBasis.AR6,
        data_year=year,
        period_start=dt.date(year, 1, 1),
        period_end=dt.date(year, 12, 31),
        source_name="Energy bill of the plant",
        source_version=str(year),
    )


def test_the_export_run_holds_the_stored_result_and_the_copy() -> None:
    admin, built = demo()
    set_own_manufacturing(admin, built.product_id, own(built.data_year))
    run_id = start_run(admin, built.product_id)
    with acting_as(admin):
        run = export_run(run_id)
    assert run is not None and run.result is not None
    result = run.result
    assert (run.run_type, run.status, run.product_id, run.run_year) == (
        "product",
        "completed",
        built.product_id,
        built.data_year,
    )
    assert (result.status, result.pcf, result.ipcc_bases) == (
        "complete",
        Decimal("59.130000"),
        ("AR6",),
    )
    assert result.own == (
        ExportOwn(
            emissions=Decimal("4.500000"),
            data_year=built.data_year,
            period_start=dt.date(built.data_year, 1, 1),
            period_end=dt.date(built.data_year, 12, 31),
            source=("Energy bill of the plant", str(built.data_year)),
        ),
    )
    rows = [(p.part_no, p.origin, p.material, p.dataset_period) for p in result.positions]
    assert rows == [
        (
            "T-ROHLING-ST",
            "supplier_hybrid",
            "steel_unalloyed",
            (built.data_year, dt.date(built.data_year, 12, 31)),
        ),
        ("T-DECKEL-AL", "secondary_average", "aluminium_primary", None),
        ("T-WELLE-ST", "secondary_average", "steel_unalloyed", None),
    ]
    assert result.positions[0].site_year_version_id is not None


def test_a_scope3_run_and_an_unknown_run() -> None:
    admin, _built = demo()
    run_id = start_scope3_run(admin)
    with acting_as(admin):
        scope3 = export_run(run_id)
        unknown = export_run(uuid.uuid7())
    assert scope3 is not None and (scope3.run_type, scope3.result) == ("scope3", None)
    assert unknown is None


def test_company_data_follow_the_cutoff() -> None:
    admin, _built = demo()
    before = timezone.now()
    company_config(admin)
    with acting_as(admin):
        earlier = company_data_at(before)
        now = company_data_at(timezone.now())
    assert earlier is None
    assert now is not None
    assert now == CompanyData(
        configuration_id=now.configuration_id,
        company_name="Maschinenbau Test GmbH",
        company_ids=("urn:pact:example.test:company:1",),
        company_domain="example.test",
        default_country="DE",
        secondary_sources_checked=False,
    )


def test_product_texts_materials_and_sites_at_the_cutoff() -> None:
    admin, built = demo()
    run_id = start_run(admin, built.product_id)
    with acting_as(admin):
        run = export_run(run_id)
        assert run is not None and run.result is not None
        site = run.result.positions[0].site_year_version_id
        assert site is not None
        facts = product_facts(built.product_id, run.cutoff)
        carbon = fossil_carbon(["steel_unalloyed", "unobtainium"], run.cutoff)
        sites = site_facts([site])
    assert facts == ProductFacts(
        product_no="PG-4711", name_company="Pumpengehäuse", description="Pumpengehäuse"
    )
    assert carbon == {"steel_unalloyed": Decimal(0), "unobtainium": None}
    assert sites == {site: SiteFacts(allocation_key="mass", input_mode="site_values")}
