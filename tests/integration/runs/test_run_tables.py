"""The run tables of 04 3.8 (Plan P09a T1): operator only (RLS K2), append only (co2p_40), the
cutoff stamped by the database (co2p_20), one end event per run and the CHECKs of the result."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from django.db import IntegrityError, ProgrammingError, connections

from co2platform.factors.models import FactorSetVersion
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.runs.models import ProductResult, Run, RunEvent
from tests.builders import active_user, actor_of, ak_020_product, operator_org, supplier_org

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def admin() -> Actor:
    return actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))


def head(admin: Actor, **values: object) -> Run:
    """A product run head of PG-4711 with the draft seed factor set, as T1 writes it."""
    product_id = ak_020_product(admin)
    with acting_as(admin):
        version = FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED")
        return Run.objects.create(
            run_type="product",
            product_id=product_id,
            run_year=2025,
            factor_set_version=version,
            hotspot_n=5,
            top_supplier_n=20,
            time_budget_s=40,
            engine_spec_version="calc-spec-2.7",
            created_by_id=admin.user_id,
            **values,
        )


def database_now() -> dt.datetime:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        row = cursor.fetchone()
    assert row is not None
    value = row[0]
    assert isinstance(value, dt.datetime)
    return value


def test_only_the_operator_reads_and_writes_runs(admin: Actor) -> None:
    run = head(admin)
    supplier = actor_of(active_user(supplier_org(), role="supplier_admin", email="s@example.test"))
    with acting_as(supplier):
        assert Run.objects.count() == 0
    with pytest.raises(ProgrammingError, match="row-level security"), acting_as(supplier):
        RunEvent.objects.create(run_id=run.pk, kind="started")


def test_the_cutoff_is_the_database_time_of_the_insert(admin: Actor) -> None:
    before = database_now()
    run = head(admin, cutoff=dt.datetime(2000, 1, 1, tzinfo=dt.UTC))
    with acting_as(admin):
        stored = Run.objects.values_list("cutoff", flat=True).get(pk=run.pk)
    assert stored >= before


def test_a_run_keeps_its_head_and_its_events(admin: Actor) -> None:
    """co2p_app may neither change nor delete a run (04 4.2); co2p_40 guards the owner, which
    test_db_objects checks against the generator."""
    run = head(admin)
    with acting_as(admin):
        RunEvent.objects.create(run=run, kind="started")
    with pytest.raises(ProgrammingError, match="permission denied"), acting_as(admin):
        Run.objects.filter(pk=run.pk).update(run_year=2024)
    with pytest.raises(ProgrammingError, match="permission denied"), acting_as(admin):
        RunEvent.objects.filter(run=run).delete()


def test_a_run_has_one_end_event_and_an_abort_names_its_code(admin: Actor) -> None:
    run = head(admin)
    with acting_as(admin):
        RunEvent.objects.create(run=run, kind="started")
        RunEvent.objects.create(run=run, kind="completed")
    with pytest.raises(IntegrityError, match="runs_run_event_one_end"), acting_as(admin):
        RunEvent.objects.create(run=run, kind="aborted", code="RUN_TIMEOUT")
    other = uuid.uuid7()
    with pytest.raises(IntegrityError, match="rev_153bf233_check"), acting_as(admin):
        RunEvent.objects.create(id=other, run=run, kind="aborted")


def test_a_result_has_a_pcf_unless_it_is_not_calculable(admin: Actor) -> None:
    run = head(admin)
    assert run.product_id is not None
    with pytest.raises(IntegrityError, match="rprd_028a9516_check"), acting_as(admin):
        ProductResult.objects.create(run=run, product_id=run.product_id, status="complete")
    with acting_as(admin):
        ProductResult.objects.create(
            run=run, product_id=run.product_id, status="not_calculable", main_codes=["BOM_CYCLE"]
        )
        assert ProductResult.objects.get(run=run).pcf is None
