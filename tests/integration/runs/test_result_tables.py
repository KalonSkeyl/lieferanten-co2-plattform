"""The result tables of 04 3.8 that P09b adds (Plan P09b D1): positions, hotspots, Scope 3 result
and supplier ranking; operator only (RLS K2), append only and with the CHECKs of the spec."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from django.db import IntegrityError, ProgrammingError

from co2platform.erp.models import Part
from co2platform.factors.models import FactorSetVersion
from co2platform.platform.access import Actor, acting_as
from co2platform.runs.models import Hotspot, PositionResult, Run, Scope3Result, SupplierRank
from tests.builders import active_user, actor_of, operator_org, supplier_org
from tests.integration.runs.test_run_tables import head

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def admin() -> Actor:
    return actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))


def scope3_head(admin: Actor) -> Run:
    """A Scope 3 run head (no product, CHECK of 04 runs_run) after a product run head."""
    head(admin)
    with acting_as(admin):
        return Run.objects.create(
            run_type="scope3",
            run_year=2025,
            factor_set_version=FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED"),
            hotspot_n=5,
            top_supplier_n=20,
            time_budget_s=40,
            engine_spec_version="calc-spec-2.7",
            created_by_id=admin.user_id,
        )


def position(run: Run, **values: object) -> PositionResult:
    part = Part.objects.get(part_no="T-ROHLING-ST")
    row: dict[str, object] = {
        "run": run,
        "seq": 1,
        "part": part,
        "part_version": 1,
        "q_k": Decimal(2400),
        "unit": "H87",
        "data_origin": "secondary_average",
        "boundary": "material_only",
        "main_code": "EST_NO_DATASET",
        "e_k": Decimal("39600.000000"),
    }
    return PositionResult.objects.create(**(row | values))


def test_only_the_operator_reads_and_writes_results(admin: Actor) -> None:
    run = scope3_head(admin)
    with acting_as(admin):
        position(run)
    supplier = actor_of(active_user(supplier_org(), role="supplier_admin", email="s@example.test"))
    with acting_as(supplier):
        assert PositionResult.objects.count() == 0
    with pytest.raises(ProgrammingError, match="row-level security"), acting_as(supplier):
        Hotspot.objects.create(
            run_id=run.pk, dimension="part", boundary="M", rank=1, group_key="T", e=Decimal(1)
        )


def test_results_are_append_only(admin: Actor) -> None:
    run = scope3_head(admin)
    with acting_as(admin):
        position(run)
    with pytest.raises(ProgrammingError, match="permission denied"), acting_as(admin):
        PositionResult.objects.filter(run=run).update(e_k=Decimal(0))
    with pytest.raises(ProgrammingError, match="permission denied"), acting_as(admin):
        PositionResult.objects.filter(run=run).delete()


def test_a_calculable_position_has_a_boundary_and_a_part_version(admin: Actor) -> None:
    run = scope3_head(admin)
    with pytest.raises(IntegrityError, match="rpos_6fb9ce9b_check"), acting_as(admin):
        position(run, boundary=None)
    with pytest.raises(IntegrityError, match="rpos_9c65f2db_check"), acting_as(admin):
        position(run, part_version=None)
    with acting_as(admin):
        position(
            run,
            part_version=None,
            q_k=None,
            data_origin="not_calculable",
            boundary=None,
            main_code="NC_PART_UNKNOWN",
            e_k=Decimal(0),
        )
        assert PositionResult.objects.get(run=run).data_origin == "not_calculable"


def test_a_hotspot_list_has_one_group_per_rank_and_boundary_letters(admin: Actor) -> None:
    run = scope3_head(admin)
    values = {"run": run, "dimension": "part", "group_key": "T-1", "e": Decimal(1)}
    with acting_as(admin):
        Hotspot.objects.create(rank=1, boundary="S+M", **values)
    unique = "runs_hotspot_run_id_dimension_rank_uniq"
    with pytest.raises(IntegrityError, match=unique), acting_as(admin):
        Hotspot.objects.create(rank=1, boundary="M", **values)
    with pytest.raises(IntegrityError, match="rhot_4db3aff2_check"), acting_as(admin):
        Hotspot.objects.create(rank=2, boundary="", **values)


def test_a_scope3_run_has_one_result_and_ranks_with_a_known_status(admin: Actor) -> None:
    run = scope3_head(admin)
    result = {
        "run": run,
        "v_total_eur": Decimal("120100.00"),
        "uncaptured_value_eur": Decimal(0),
        "top_n_complete": 0,
        "report": {},
        "internal": {},
    }
    with acting_as(admin):
        Scope3Result.objects.create(**result)
    with pytest.raises(IntegrityError, match="runs_scope3_result_run_id_uniq"), acting_as(admin):
        Scope3Result.objects.create(**result)
    with pytest.raises(IntegrityError, match="rsup_1d0b2384_check"), acting_as(admin):
        SupplierRank.objects.create(
            run=run,
            rank=1,
            supplier_org_id=uuid.uuid4(),
            value_eur=Decimal(1),
            value_covered=Decimal(0),
            supplier_data_status="unknown",
            parts_supplier_data=0,
            parts_total=1,
        )
