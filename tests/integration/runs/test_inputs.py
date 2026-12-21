"""The loader of a product run (04 7.2, 05 2.6, 2.13; P08 review rule 2) and the run copy as
JSON (05 12.1 Nr. 2): frozen supplier versions with their stamps, ERP and factors at the cutoff,
and a copy that reads back to the same calc input."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from dataclasses import replace
from decimal import Decimal

import pytest
from django.db import connections
from django.utils import timezone

from co2platform.calc.codes import Code
from co2platform.calc.engine import calculate_product
from co2platform.calc.selection import effectiveness
from co2platform.calc.types import (
    Dqr,
    GwpBasis,
    InputLine,
    LineKind,
    ProductRunInput,
    RunFailure,
    RunParameters,
    Scope1Basis,
    SiteBlock,
)
from co2platform.erp.models import Product
from co2platform.factors.models import FactorSetVersion
from co2platform.factors.sets import activate_factor_set, publish_factor_set
from co2platform.platform.access import acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.runs.inputs import LoadedInput, Settings, load_product_input, run_parameters
from co2platform.runs.snapshot import dump, load
from co2platform.suppliers.calc_inputs import input_line
from co2platform.suppliers.entry import save_site_year
from co2platform.suppliers.models import DataRequestItem, DatasetVersion, VersionLine
from co2platform.suppliers.requests import create_product_requests
from co2platform.suppliers.review import decide_version
from co2platform.suppliers.status import Action
from tests.builders import SITE_2025, StahlRequest, stahl_request, stored_version
from tests.integration.suppliers.test_submit import fill, submit

pytestmark = pytest.mark.django_db(transaction=True)
SETTINGS = Settings(default_country="DE", hotspot_n=5, top_supplier_n=20)


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


def clock() -> dt.datetime:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        row = cursor.fetchone()
    assert row is not None and isinstance(row[0], dt.datetime)
    return row[0]


def seed_version_id(world: StahlRequest) -> uuid.UUID:
    with acting_as(world.admin):
        return FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED").pk


def activate_seed(world: StahlRequest) -> uuid.UUID:
    seed = seed_version_id(world)
    publish_factor_set(world.admin, seed)
    activate_factor_set(world.admin, seed, hints_checked=True)
    return seed


def approved_rohling(world: StahlRequest) -> uuid.UUID:
    """T-ROHLING-ST as hybrid_site: 10 kg of the 1 000 000 kg site output, one line of 10 kg
    steel_unalloyed; submitted by S-STAHL and approved by the operator."""
    version_id = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST", mass="10")).version_id
    decide_version(world.admin, version_id, Action.APPROVE, {})
    return version_id


def loaded(world: StahlRequest, cutoff: dt.datetime, factor_set: uuid.UUID) -> LoadedInput:
    with acting_as(world.admin):
        found = load_product_input("PG-4711", cutoff, factor_set, SETTINGS)
    assert found is not None
    return found


def test_the_loader_gives_the_frozen_version_with_its_site_block(world: StahlRequest) -> None:
    seed = activate_seed(world)
    version_id = approved_rohling(world)
    result = loaded(world, clock(), seed)
    master = result.inputs.master
    with acting_as(world.admin):
        stored = DatasetVersion.objects.select_related("site_year_version").get(pk=version_id)
    assert result.dataset_version_ids == (version_id,)
    assert result.site_year_version_ids == (stored.site_year_version_id,)
    (dataset,) = master.datasets
    assert (dataset.part_id, dataset.supplier_id, dataset.data_year) == (
        "T-ROHLING-ST",
        str(world.supplier.org_id),
        2025,
    )
    (version,) = dataset.versions
    assert version.approved_at == stored.approved_at
    assert version.hybrid is not None
    assert version.hybrid.site == SiteBlock(
        data_year=2025,
        reference_period_end=dt.date(2025, 12, 31),
        country="DE",
        scope1=Decimal("5.000000"),
        scope1_other=Decimal("0.000000"),
        scope1_basis=Scope1Basis.UNCONFIRMED,
        coverage_percent=Decimal("0.0000"),
        s2_market=Decimal("0.000000"),
        s2_rest=Decimal("3.000000"),
    )
    assert version.hybrid.lines == (
        InputLine(
            kind=LineKind.MATERIAL, material_key="steel_unalloyed", mass_kg=Decimal("10.000000")
        ),
    )
    assert [p.part_id for p in master.parts] == ["T-DECKEL-AL", "T-ROHLING-ST", "T-WELLE-ST"]
    assert {s.supplier_id for s in master.suppliers} == {
        p.supplier_id for p in master.parts if p.supplier_id is not None
    }
    assert master.factor_set is not None and master.factor_set.factor_set_id == "SEED"


def test_a_cutoff_before_the_approval_sees_the_version_not_yet_effective(
    world: StahlRequest,
) -> None:
    seed = activate_seed(world)
    version_id = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST", mass="10")).version_id
    between = clock()
    decide_version(world.admin, version_id, Action.APPROVE, {})
    (dataset,) = loaded(world, between, seed).inputs.master.datasets
    assert dataset.versions[0].approved_at is not None
    assert effectiveness(dataset, between).effective == ()


def test_a_cutoff_before_the_submission_loads_no_dataset(world: StahlRequest) -> None:
    seed = activate_seed(world)
    before = clock()
    approved_rohling(world)
    assert loaded(world, before, seed).inputs.master.datasets == ()


def test_a_draft_factor_set_is_missing_for_the_run(world: StahlRequest) -> None:
    master = loaded(world, clock(), seed_version_id(world)).inputs.master
    assert (master.factor_set, master.factors) == (None, ())


def test_the_run_year_is_the_year_before_the_cutoff_date_in_berlin() -> None:
    late = dt.datetime(2026, 12, 31, 23, 30, tzinfo=dt.UTC)
    params = run_parameters(late, SETTINGS)
    assert (params.cutoff_date, params.run_year) == (dt.date(2027, 1, 1), 2026)


def test_the_run_copy_reads_back_to_the_same_input(world: StahlRequest) -> None:
    seed = activate_seed(world)
    approved_rohling(world)
    result = loaded(world, clock(), seed)
    text = json.dumps({"input": dump(result.inputs), "params": dump(result.params)})
    back = json.loads(text)
    assert load(ProductRunInput, back["input"]) == result.inputs
    assert load(RunParameters, back["params"]) == result.params
    assert "5.000000" in text


def approved_in_year(world: StahlRequest, data_year: int) -> uuid.UUID:
    """A trade goods version of T-ROHLING-ST for another data year, written as the supplier
    would submit it and approved by the operator; returns the id of its dataset."""
    with acting_as(world.admin):
        product_id = Product.objects.get(product_no="PG-4711").pk
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    created = create_product_requests(
        world.admin, product_id, {"data_year": str(data_year), "due_date": due, "message": ""}
    )
    request_id = next(c.request_id for c in created if c.supplier_name == "Stahl S GmbH")
    with acting_as(world.supplier):
        items = {i.part_no: i for i in DataRequestItem.objects.filter(data_request_id=request_id)}
    other = replace(world, request_id=request_id, items=items)
    return stored_version(other, "T-ROHLING-ST", stamp="approved_at").dataset_id


def test_datasets_of_every_data_year_are_loaded_and_the_run_names_the_expired_one(
    world: StahlRequest,
) -> None:
    """K85-01: the loader does not filter the data year; calc.selection.validity rejects a year
    older than B - 3 (REJ_EXPIRED), and the position then reports EST_DS_EXPIRED."""
    seed = activate_seed(world)
    run_year = run_parameters(clock(), SETTINGS).run_year
    expired = approved_in_year(world, run_year - 4)
    result = loaded(world, clock(), seed)
    (dataset,) = result.inputs.master.datasets
    assert (dataset.dataset_id, dataset.data_year) == (str(expired), run_year - 4)
    calculated = calculate_product(result.inputs, result.params, budget_exceeded=lambda: False)
    assert not isinstance(calculated, RunFailure)
    (position,) = (p for p in calculated.positions if p.part_id == "T-ROHLING-ST")
    assert position.main is Code.EST_DS_EXPIRED
    assert position.rejected == ((str(expired), Code.REJ_EXPIRED),)


def test_a_dataset_of_the_year_after_b_is_loaded_too(world: StahlRequest) -> None:
    seed = activate_seed(world)
    run_year = run_parameters(clock(), SETTINGS).run_year
    after = approved_in_year(world, run_year + 1)
    (dataset,) = loaded(world, clock(), seed).inputs.master.datasets
    assert (dataset.dataset_id, dataset.data_year) == (str(after), run_year + 1)


def test_a_component_line_keeps_its_upstream_values_in_the_calc_input() -> None:
    """K85-04: PDS, reported DQR, GWP basis and the unchanged-prefill mark are read by calc."""
    line = VersionLine(
        line_no=1,
        line_type="component",
        pieces_per_unit=Decimal("2.000000"),
        upstream_pcf=Decimal("1.500000"),
        upstream_pds=Decimal("12.5000"),
        upstream_dqr_technological=Decimal("2.0000"),
        upstream_dqr_geographical=Decimal("3.0000"),
        upstream_dqr_temporal=Decimal("4.0000"),
        upstream_gwp_basis="AR6",
        prefill_unchanged=True,
    )
    found = input_line(line)
    assert found == InputLine(
        kind=LineKind.COMPONENT,
        pieces=Decimal("2.000000"),
        upstream_pcf=Decimal("1.500000"),
        upstream_pds=Decimal("12.5000"),
        upstream_dqr=Dqr(technological=2, geographical=3, temporal=4),
        gwp=GwpBasis.AR6,
        prefill_unchanged=True,
    )
    assert load(InputLine, dump(found)) == found
    bare = input_line(VersionLine(line_no=2, line_type="component", upstream_pcf=Decimal(1)))
    assert (bare.upstream_pds, bare.upstream_dqr, bare.gwp, bare.prefill_unchanged) == (
        None,
        None,
        GwpBasis.UNKNOWN,
        False,
    )
