"""start_run (04 4.5, 05 10.4, 06 6.5; 02 RZ-85, AU-47): pre-check, T1 under the try-lock with
the cutoff from the database, T2 with run copy and result, T3 on an abort; the status derived
when read. Two sessions: run against run and run against an open writer (ML-04-10)."""

from __future__ import annotations

import datetime as dt
import itertools
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from django.db import connections
from django.test.utils import CaptureQueriesContext

from co2platform.audit.models import AuditEvent
from co2platform.calc.engine import calculate_product
from co2platform.calc.types import ProductResult as CalcResult
from co2platform.calc.types import RunFailure
from co2platform.erp.models import Product
from co2platform.platform.access import acting_as
from co2platform.platform.errors import TEXTS, Conflict, Forbidden, NotFound
from co2platform.platform.locks import try_lock_calc_run
from co2platform.runs import services
from co2platform.runs.models import ProductResult, Run, RunEvent, RunSnapshot
from co2platform.runs.services import RunNotStarted, replay, result_values, run_status, start_run
from co2platform.suppliers.entry import save_site_year
from co2platform.suppliers.models import DatasetVersion
from co2platform.suppliers.review import decide_version
from co2platform.suppliers.status import Action
from tests.builders import SITE_2025, StahlRequest, stahl_request
from tests.integration.runs.test_inputs import activate_seed, approved_rohling, clock
from tests.integration.suppliers.test_submit import fill, submit
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


@pytest.fixture
def sessions() -> Iterator[list[Session]]:
    opened = [Session(), Session()]
    yield opened
    for session in opened:
        session.close()


def product_id(world: StahlRequest) -> uuid.UUID:
    with acting_as(world.admin):
        return Product.objects.get(product_no="PG-4711").pk


def events(world: StahlRequest, run_id: uuid.UUID) -> list[RunEvent]:
    with acting_as(world.admin):
        return list(RunEvent.objects.filter(run_id=run_id).order_by("occurred_at"))


def status(world: StahlRequest, run_id: uuid.UUID) -> services.RunStatus:
    with acting_as(world.admin):
        run = Run.objects.get(pk=run_id)
    return run_status(run, events(world, run_id), clock())


def audit_rows(world: StahlRequest, action: str) -> list[AuditEvent]:
    with acting_as(world.admin):
        return list(AuditEvent.objects.filter(action=action).order_by("occurred_at"))


def test_a_run_stores_head_copy_result_and_completed(world: StahlRequest) -> None:
    activate_seed(world)
    version_id = approved_rohling(world)
    before = clock()
    run_id = start_run(world.admin, product_id(world))
    with acting_as(world.admin):
        run = Run.objects.get(pk=run_id)
        snapshot = RunSnapshot.objects.get(run_id=run_id)
        result = ProductResult.objects.get(run_id=run_id)
        approved_at = DatasetVersion.objects.get(pk=version_id).approved_at
    assert approved_at is not None and before < run.cutoff
    assert (run.run_type, run.time_budget_s, run.engine_spec_version) == (
        "product",
        40,
        "calc-spec-2.7",
    )
    assert [e.kind for e in events(world, run_id)] == ["started", "completed"]
    assert status(world, run_id) == services.RunStatus("completed")
    assert snapshot.dataset_version_ids == [version_id]
    assert snapshot.config["cutoff"] == run.cutoff.isoformat()
    assert result.status in {"complete", "incomplete"} and result.pcf is not None
    (entry,) = audit_rows(world, "run.completed")
    assert entry.new is not None and entry.new["status"] == "completed"
    second = start_run(world.admin, product_id(world))
    with acting_as(world.admin):
        assert Run.objects.get(pk=second).predecessor_run_id == run_id


def exact(values: dict[str, Any]) -> dict[str, Any]:
    """Decimals as fixed-point text, so that the scale counts: Decimal("1.50") == Decimal("1.5")."""
    return {k: format(v, "f") if isinstance(v, Decimal) else v for k, v in values.items()}


def test_i_18_the_run_copy_gives_the_stored_result_again(world: StahlRequest) -> None:
    activate_seed(world)
    approved_rohling(world)
    product = product_id(world)
    run_id = start_run(world.admin, product)
    # A change after the run that changes the result: T-WELLE-ST gets an approved hybrid version
    # (the average position becomes a hybrid one). The stored run must not move with it.
    welle = submit(world, "T-WELLE-ST", fill(world, "T-WELLE-ST", mass="4")).version_id
    decide_version(world.admin, welle, Action.APPROVE, {})
    fresh = start_run(world.admin, product)
    with acting_as(world.admin):
        first_pcf = ProductResult.objects.get(run_id=run_id).pcf
        fresh_pcf = ProductResult.objects.get(run_id=fresh).pcf
    assert first_pcf is not None and fresh_pcf is not None and fresh_pcf != first_pcf
    with ExitStack() as stack:
        captured = [stack.enter_context(CaptureQueriesContext(c)) for c in connections.all()]
        again = replay(world.admin, run_id)
    # Measured: exactly two table reads, the head (engine version) and the run copy. A replay
    # that loads inputs again at the old cutoff reads more tables and fails here (R9a-02).
    tables = [
        re.search(r'FROM "(\w+)"', query["sql"])
        for context in captured
        for query in context.captured_queries
        if query["sql"].startswith("SELECT") and " FROM " in query["sql"]
    ]
    assert [m.group(1) for m in tables if m] == ["runs_run", "runs_run_snapshot"]
    assert not isinstance(again, RunFailure)
    values = result_values(again)
    with acting_as(world.admin):
        stored = ProductResult.objects.filter(run_id=run_id).values(*values).get()
    assert exact(stored) == exact(values)
    assert replay(world.admin, run_id) == again


def test_a_replay_refuses_a_run_of_another_engine_version(
    world: StahlRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9a-01 (I-18): a run of an older rule version is not calculated with the new rules."""
    activate_seed(world)
    approved_rohling(world)
    run_id = start_run(world.admin, product_id(world))
    monkeypatch.setattr(services, "ENGINE_SPEC_VERSION", "calc-spec-9.9")
    with pytest.raises(Conflict) as refused:
        replay(world.admin, run_id)
    assert refused.value.code == "RUN_ENGINE_CHANGED"
    assert refused.value.text == TEXTS["RUN_ENGINE_CHANGED"]
    assert "calc-spec-2.7" not in refused.value.text


def test_the_supplier_sum_is_exact_beyond_28_digits(world: StahlRequest) -> None:
    """K85-06: the sum of the three supplier parts runs in CALC_CONTEXT, not the default one."""
    activate_seed(world)
    approved_rohling(world)
    again = replay(world.admin, start_run(world.admin, product_id(world)))
    assert isinstance(again, CalcResult) and again.indicators is not None
    big = replace(
        again.indicators,
        pcf_supplier_pcf=Decimal("10000000000000000000000.000001"),
        pcf_supplier_site=Decimal("0.000001"),
        pcf_supplier_inputs=Decimal("0.000000"),
    )
    values = result_values(replace(again, indicators=big))
    assert format(values["pcf_suppliers"], "f") == "10000000000000000000000.000002"


def test_the_pre_check_refuses_without_an_active_factor_set(world: StahlRequest) -> None:
    with pytest.raises(Conflict) as refused:
        start_run(world.admin, product_id(world))
    assert refused.value.code == "E_SETUP_INCOMPLETE"
    with acting_as(world.admin):
        assert not Run.objects.exists()


def test_an_unknown_product_is_not_found_and_leaves_no_head(world: StahlRequest) -> None:
    activate_seed(world)
    with pytest.raises(NotFound):
        start_run(world.admin, uuid.uuid4())
    with acting_as(world.admin):
        assert not Run.objects.exists()


def test_a_batch_id_goes_into_the_head(world: StahlRequest) -> None:
    activate_seed(world)
    batch = uuid.uuid4()
    run_id = start_run(world.admin, product_id(world), batch_id=batch)
    with acting_as(world.admin):
        assert Run.objects.get(pk=run_id).batch_id == batch


def test_a_supplier_may_not_start_a_run(world: StahlRequest) -> None:
    activate_seed(world)
    with pytest.raises(Forbidden):
        start_run(world.supplier, product_id(world))


def test_an_exhausted_budget_aborts_with_run_timeout(
    world: StahlRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    activate_seed(world)
    monkeypatch.setattr(services, "monotonic", itertools.count(0, 100).__next__)
    run_id = start_run(world.admin, product_id(world))
    found = status(world, run_id)
    assert (found.status, found.code) == ("failed", "RUN_TIMEOUT")
    with acting_as(world.admin):
        assert not RunSnapshot.objects.filter(run_id=run_id).exists()
    (entry,) = audit_rows(world, "run.failed")
    assert entry.new is not None and entry.new["code"] == "RUN_TIMEOUT"


def test_a_run_without_an_end_counts_as_interrupted_after_stale_after(
    world: StahlRequest,
) -> None:
    activate_seed(world)
    run_id = start_run(world.admin, product_id(world))
    with acting_as(world.admin):
        run = Run.objects.get(pk=run_id)
    started = [e for e in events(world, run_id) if e.kind == "started"]
    soon = run.created_at + dt.timedelta(seconds=60)
    late = run.created_at + dt.timedelta(seconds=180)
    assert run_status(run, started, soon) == services.RunStatus("running")
    assert run_status(run, started, late) == services.RunStatus("failed", "RUN_INTERRUPTED")


def test_ml_04_10_a_second_run_during_a_running_one_is_stored_as_failed(
    world: StahlRequest, sessions: list[Session]
) -> None:
    activate_seed(world)
    other, _ = sessions
    other.begin(world.admin)
    assert other.run(try_lock_calc_run)  # the T1 of another run
    with pytest.raises(RunNotStarted) as refused:
        start_run(world.admin, product_id(world))
    assert isinstance(refused.value, Conflict) and refused.value.code == "CALC_RUNNING"
    assert "Gerade läuft eine Berechnung" in refused.value.text
    with acting_as(world.admin):
        (failed,) = Run.objects.all()
    assert refused.value.run_id == failed.pk
    found = status(world, failed.pk)
    assert (found.status, found.code) == ("failed", "CALC_RUNNING")
    assert [e.new["code"] for e in audit_rows(world, "run.failed") if e.new] == ["CALC_RUNNING"]
    other.rollback()
    assert status(world, start_run(world.admin, product_id(world))).status == "completed"


def test_ml_04_10_a_run_during_an_open_approval_waits_for_nothing_and_then_sees_it(
    world: StahlRequest, sessions: list[Session]
) -> None:
    activate_seed(world)
    version_id = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST", mass="10")).version_id
    writer, _ = sessions
    writer.begin(world.admin)
    writer.run(lambda: decide_version(world.admin, version_id, Action.APPROVE, {}))
    with pytest.raises(Conflict) as refused:
        start_run(world.admin, product_id(world))
    assert refused.value.code == "CALC_RUNNING"
    writer.commit()
    run_id = start_run(world.admin, product_id(world))
    with acting_as(world.admin):
        run = Run.objects.get(pk=run_id)
        approved_at = DatasetVersion.objects.get(pk=version_id).approved_at
        snapshot = RunSnapshot.objects.get(run_id=run_id)
    assert approved_at is not None and approved_at < run.cutoff
    assert snapshot.dataset_version_ids == [version_id]


def test_a_writer_waits_for_t1_only_and_not_for_the_calculation(
    world: StahlRequest, sessions: list[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """06 6.5: writers wait on a run only during T1; while T2 calculates, an approval goes
    through and stamps after the cutoff."""
    activate_seed(world)
    version_id = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST", mass="10")).version_id
    writer, runner = sessions
    calculating = threading.Event()
    approved = threading.Event()
    original = calculate_product

    def slow(*args: object, **kwargs: object) -> object:
        calculating.set()
        assert approved.wait(timeout=30)
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(services, "calculate_product", slow)
    outcome: list[uuid.UUID] = []
    product = product_id(world)

    def race() -> None:
        outcome.append(runner.run(lambda: start_run(world.admin, product)))

    waiter = threading.Thread(target=race)
    waiter.start()
    assert calculating.wait(timeout=30)
    writer.run(lambda: decide_version(world.admin, version_id, Action.APPROVE, {}))
    approved.set()
    waiter.join(timeout=30)
    (run_id,) = outcome
    with acting_as(world.admin):
        run = Run.objects.get(pk=run_id)
        approved_at = DatasetVersion.objects.get(pk=version_id).approved_at
    assert approved_at is not None and run.cutoff < approved_at


class HoldAfterStarted:
    """Stands in for `RunEvent` in services: the real manager, but after the `started` event of
    T1 is inserted (the transaction is still open and holds the calc lock) it signals and waits."""

    def __init__(self, held: threading.Event, release: threading.Event) -> None:
        self.objects = self
        self._held, self._release = held, release

    def __getattr__(self, name: str) -> Any:
        return getattr(RunEvent.objects, name)

    def create(self, **values: Any) -> RunEvent:
        event = RunEvent.objects.create(**values)
        if values.get("kind") == "started":
            self._held.set()
            assert self._release.wait(timeout=30)
        return event


def test_a_writer_waits_during_t1_and_stamps_after_the_cutoff(
    world: StahlRequest, sessions: list[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """06 6.5, the other half: while T1 holds the calc lock (head inserted, not committed) an
    approval waits, and once T1 has committed it stamps after the cutoff of the run."""
    activate_seed(world)
    version_id = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST", mass="10")).version_id
    writer, runner = sessions
    held, release, writer_done = threading.Event(), threading.Event(), threading.Event()
    monkeypatch.setattr(services, "RunEvent", HoldAfterStarted(held, release))
    outcome: list[uuid.UUID] = []
    product = product_id(world)

    def start() -> None:
        outcome.append(runner.run(lambda: start_run(world.admin, product)))

    def approve() -> None:
        writer.run(lambda: decide_version(world.admin, version_id, Action.APPROVE, {}))
        writer_done.set()

    starter = threading.Thread(target=start)
    starter.start()
    assert held.wait(timeout=30)
    approver = threading.Thread(target=approve)
    approver.start()
    # The writer is blocked on the lock of T1 (lock_timeout is 5 s, so the window is short).
    assert not writer_done.wait(timeout=1.5)
    with acting_as(world.admin):
        assert DatasetVersion.objects.get(pk=version_id).approved_at is None
    release.set()
    starter.join(timeout=30)
    approver.join(timeout=30)
    assert writer_done.is_set()
    (run_id,) = outcome
    with acting_as(world.admin):
        run = Run.objects.get(pk=run_id)
        approved_at = DatasetVersion.objects.get(pk=version_id).approved_at
    assert approved_at is not None and approved_at > run.cutoff
