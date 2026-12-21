"""Own manufacturing as a single value per product (Plan P10b D2; 05 2.11, 03 H.3, RZ-84):
appended versions, the audit entry AU-46 and the loader that puts the value into a product run."""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from decimal import Decimal

import pytest
from django.utils import timezone

from co2platform.audit.models import AuditEvent
from co2platform.calc.types import AdditionalComponent, AdditionalKind, GwpBasis, ProductResult
from co2platform.platform.access import acting_as
from co2platform.platform.errors import Forbidden, NotFound, ValidationFailed
from co2platform.runs.models import ProductResult as StoredResult
from co2platform.runs.services import replay, start_run
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.calc_inputs import additional_inputs
from co2platform.suppliers.models import AdditionalComponentVersion
from tests.builders import supplier_org
from tests.integration.suppliers.test_demo import demo, member

pytestmark = pytest.mark.django_db(transaction=True)


def own(year: int, value: str = "4.5") -> OwnManufacturing:
    return OwnManufacturing(
        value=Decimal(value),
        gwp=GwpBasis.AR6,
        data_year=year,
        period_start=dt.date(year, 1, 1),
        period_end=dt.date(year, 12, 31),
        source_name="Energy bill of the plant",
        source_version=str(year),
    )


def test_each_change_appends_a_version_and_an_audit_entry() -> None:
    admin, built = demo()
    first = set_own_manufacturing(admin, built.product_id, own(built.data_year))
    second = set_own_manufacturing(admin, built.product_id, own(built.data_year, "5"))
    with acting_as(admin):
        versions = list(
            AdditionalComponentVersion.objects.order_by("version").values_list(
                "version", "kind", "value_kgco2e_per_piece", "gwp_basis", "is_primary"
            )
        )
        events = list(
            AuditEvent.objects.filter(action="additional_component.changed")
            .order_by("occurred_at")
            .values_list("old", "new")
        )
    assert (first, second) == (1, 2)
    assert versions == [
        (1, "own_manufacturing", Decimal("4.500000"), "AR6", None),
        (2, "own_manufacturing", Decimal("5.000000"), "AR6", None),
    ]
    assert events[0] == (
        None,
        {"component_id": "OWN-1", "kind": "own_manufacturing", "value": "4.5", "primary": None},
    )
    assert events[1][0] == {"kind": "own_manufacturing", "value": "4.5", "primary": None}


def test_a_supplier_may_not_set_own_manufacturing() -> None:
    _admin, built = demo()
    supplier = member(supplier_org("Andere GmbH").pk)
    with pytest.raises(Forbidden):
        set_own_manufacturing(supplier, built.product_id, own(built.data_year))


def test_an_unknown_product_is_not_found() -> None:
    admin, built = demo()
    with pytest.raises(NotFound):
        set_own_manufacturing(admin, uuid.uuid7(), own(built.data_year))


def test_the_period_must_end_in_the_data_year_and_not_start_after_its_end() -> None:
    admin, built = demo()
    year = built.data_year
    for field, start, end in (
        ("period_end", dt.date(year - 1, 1, 1), dt.date(year - 1, 12, 31)),
        ("period_end", dt.date(year, 1, 1), dt.date(year + 1, 1, 1)),
        ("period_start", dt.date(year, 12, 31), dt.date(year, 1, 1)),
    ):
        with pytest.raises(ValidationFailed) as caught:
            set_own_manufacturing(
                admin,
                built.product_id,
                dataclasses.replace(own(year), period_start=start, period_end=end),
            )
        assert field in caught.value.violations
    with acting_as(admin):
        assert not AdditionalComponentVersion.objects.exists()


def test_a_fiscal_year_ending_in_the_data_year_is_valid() -> None:
    admin, built = demo()
    year = built.data_year
    fiscal = dataclasses.replace(
        own(year), period_start=dt.date(year - 1, 10, 1), period_end=dt.date(year, 9, 30)
    )
    assert set_own_manufacturing(admin, built.product_id, fiscal) == 1


def test_the_loader_reads_the_version_valid_at_the_cutoff() -> None:
    admin, built = demo()
    set_own_manufacturing(admin, built.product_id, own(built.data_year))
    cutoff = timezone.now()
    set_own_manufacturing(admin, built.product_id, own(built.data_year, "9"))
    with acting_as(admin):
        before = additional_inputs("PG-4711", cutoff)
        now = additional_inputs("PG-4711", timezone.now())
        other = additional_inputs("PG-0000", timezone.now())
    expected = AdditionalComponent(
        component_id="OWN-1",
        kind=AdditionalKind.OWN_MANUFACTURING,
        value=Decimal("4.500000"),
        gwp=GwpBasis.AR6,
        data_year=built.data_year,
        reference_period_start=dt.date(built.data_year, 1, 1),
        reference_period_end=dt.date(built.data_year, 12, 31),
        source=("Energy bill of the plant", str(built.data_year)),
    )
    assert before == (expected,)
    assert now[0].value == Decimal("9.000000")
    assert other == ()


def test_a_product_run_adds_own_manufacturing_and_its_copy_replays_the_same() -> None:
    admin, built = demo()
    set_own_manufacturing(admin, built.product_id, own(built.data_year))
    run_id = start_run(admin, built.product_id)
    with acting_as(admin):
        stored = StoredResult.objects.get(run_id=run_id)
    again = replay(admin, run_id)
    assert isinstance(again, ProductResult)
    assert (stored.pcf, stored.pcf_additional) == (Decimal("59.130000"), Decimal("4.500000"))
    assert stored.metrics["ipcc_bases"] == ["AR6"]
    assert [z["component"]["component_id"] for z in stored.additional_components] == ["OWN-1"]
    assert again.indicators is not None and again.indicators.pcf == stored.pcf


def test_without_own_manufacturing_the_demo_value_stays() -> None:
    admin, built = demo()
    run_id = start_run(admin, built.product_id)
    with acting_as(admin):
        stored = StoredResult.objects.get(run_id=run_id)
    assert (stored.pcf, stored.additional_components) == (Decimal("54.630000"), [])
