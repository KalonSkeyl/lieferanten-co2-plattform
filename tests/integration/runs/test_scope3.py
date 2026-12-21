"""The Scope 3 run (05 9, 03 I.2; 02 RZ-86; Plan P09b D6 to D9) on the demo dataset: one start
computes category 1 over the purchases of B under the T1 to T3 of a product run, with one run
copy and the collecting loader; sums, shares, hotspots, ranking and the comparison of 05 6.5
computed here by hand. Two sessions: Scope 3 run against a product run. Replay as in I-18."""

from __future__ import annotations

import datetime as dt
import itertools
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from decimal import Decimal
from typing import Any, Final

import pytest
from django.db import connections
from django.test.utils import CaptureQueriesContext

from co2platform.accounts.models import Organization
from co2platform.audit.models import AuditEvent
from co2platform.calc.types import Scope3Result as CalcScope3
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.platform import limits
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, Forbidden
from co2platform.platform.locks import try_lock_calc_run
from co2platform.runs import selectors, services
from co2platform.runs.models import (
    Hotspot,
    PositionResult,
    ProductResult,
    Run,
    RunEvent,
    RunSnapshot,
    Scope3Result,
    SupplierRank,
)
from co2platform.runs.results import position_values, scope3_values
from co2platform.runs.selectors import (
    Comparison,
    product_result,
    run_comparison,
    run_page,
    scope3_result,
)
from co2platform.runs.services import (
    RunNotStarted,
    latest_completed,
    replay,
    run_status,
    start_run,
    start_scope3_run,
)
from co2platform.suppliers.demo import Demo, build_demo, erp_files
from tests.builders import active_user, actor_of, operator_org, supplier_org
from tests.integration.runs.test_run_events import HoldAfterStarted, exact
from tests.integration.suppliers.test_demo import member
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
SUM: Final = Decimal(123097)


@pytest.fixture
def demo() -> tuple[Actor, Demo]:
    admin = actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))
    return admin, build_demo(admin, member)


@pytest.fixture
def sessions() -> Iterator[list[Session]]:
    opened = [Session(), Session()]
    yield opened
    for session in opened:
        session.close()


def org_ids(admin: Actor) -> dict[str, str]:
    with acting_as(admin):
        return {
            str(pk): name
            for pk, name in Organization.objects.filter(kind="supplier").values_list("pk", "name")
        }


def hotspot_rows(admin: Actor, run_id: uuid.UUID, dimension: str) -> list[tuple[Any, ...]]:
    names = org_ids(admin)
    with acting_as(admin):
        rows = Hotspot.objects.filter(run_id=run_id, dimension=dimension).order_by("rank")
        return [
            (names.get(h.group_key, h.group_key), h.e, h.share, h.cum, h.pareto80, h.boundary)
            for h in rows
        ]


def test_a_scope3_run_gives_the_hand_computed_sum_shares_and_positions(
    demo: tuple[Actor, Demo],
) -> None:
    """05 9.1 over P_B (seed factors steel 1.65, aluminium 11.6, copper 4.9), purchases x E:
    T-ROHLING-ST 2400 x (8 site + 10.2 x 1.65) = 19 200 + 40 392 = 59 592 (hybrid);
    T-DECKEL-AL 2400 x 2 x 11.6 = 55 680; T-WELLE-ST 1000 x 4 x 1.65 = 6 600;
    T-KABEL-CU 500 x 0.5 x 4.9 = 1 225 (no BOM, only purchased); sum 123 097.
    05 8.1: site values and averages count 0 for the PDS, so PDS = PDS_sites = 0."""
    admin, built = demo
    run_id = start_scope3_run(admin)
    with acting_as(admin):
        run = Run.objects.get(pk=run_id)
        result = Scope3Result.objects.get(run_id=run_id)
        rows = list(
            PositionResult.objects.filter(run_id=run_id).select_related("part").order_by("seq")
        )
    assert (run.run_type, run.product_id, run.run_year) == ("scope3", None, built.data_year)
    assert result.scope3_cat1_kg == SUM
    assert (result.pds_percent, result.pds_sites_percent) == (Decimal(0), Decimal(0))
    # DIV_4(100 x 59 592, 123 097) and DIV_4(100 x 63 505, 123 097)
    assert (result.sd_share, result.est_share) == (Decimal("48.4106"), Decimal("51.5894"))
    assert (result.v_total_eur, result.uncaptured_value_eur) == (Decimal(120100), Decimal(0))
    # 05 9.3 part `report`: t = 123 097 / 1000 with 9 places and the uncaptured values by code
    assert (result.report["t"], result.report["uncaptured_by_code"]) == ("123.097000000", [])
    assert "uncaptured_by_code" not in result.internal and "t" not in result.internal
    # 05 9.3: factor year 2020 of the seed factors, data year B of the hybrid site values
    assert (result.subset_complete, result.data_year_min, result.data_year_max) == (
        True,
        2020,
        built.data_year,
    )
    assert [
        (r.seq, r.path, r.part.part_no, r.data_origin, r.e_k, r.purchase_quantity) for r in rows
    ] == [
        (1, "", "T-DECKEL-AL", "secondary_average", Decimal(55680), Decimal(2400)),
        (2, "", "T-KABEL-CU", "secondary_average", Decimal(1225), Decimal(500)),
        (3, "", "T-ROHLING-ST", "supplier_hybrid", Decimal(59592), Decimal(2400)),
        (4, "", "T-WELLE-ST", "secondary_average", Decimal(6600), Decimal(1000)),
    ]
    rohling = rows[2]
    assert (rohling.f_k, rohling.v_k, rohling.dataset_version_id) == (
        Decimal(19200),
        Decimal(39600),
        built.dataset_version_id,
    )


def test_a_scope3_run_ranks_hotspots_and_suppliers(demo: tuple[Actor, Demo]) -> None:
    """05 8.7 on P_B and 05 9.2: shares DIV_4(100 x E_g, 123 097), cum on the running sum,
    pareto80 up to the first cum >= 80; ranking by purchase value of 120 100 EUR."""
    admin, _ = demo
    run_id = start_scope3_run(admin)
    assert hotspot_rows(admin, run_id, "part") == [
        ("T-ROHLING-ST", Decimal(59592), Decimal("48.4106"), Decimal("48.4106"), True, "S"),
        ("T-DECKEL-AL", Decimal(55680), Decimal("45.2326"), Decimal("93.6432"), True, "M"),
        ("T-WELLE-ST", Decimal(6600), Decimal("5.3616"), Decimal("99.0048"), False, "M"),
        ("T-KABEL-CU", Decimal(1225), Decimal("0.9952"), Decimal(100), False, "M"),
    ]
    assert hotspot_rows(admin, run_id, "supplier") == [
        ("Stahl S GmbH", Decimal(66192), Decimal("53.7722"), Decimal("53.7722"), True, "S+M"),
        ("Alu A GmbH", Decimal(55680), Decimal("45.2326"), Decimal("99.0048"), True, "M"),
        ("Kupfer K GmbH", Decimal(1225), Decimal("0.9952"), Decimal(100), False, "M"),
    ]
    assert hotspot_rows(admin, run_id, "material") == [
        ("aluminium_primary", Decimal(55680), Decimal("45.2326"), Decimal("45.2326"), True, "M"),
        ("steel_unalloyed", Decimal(46992), Decimal("38.1748"), Decimal("83.4074"), True, "S+M"),
        ("SUPPLIER_SITE", Decimal(19200), Decimal("15.5975"), Decimal("99.0048"), False, "S"),
        ("copper_primary", Decimal(1225), Decimal("0.9952"), Decimal(100), False, "M"),
    ]
    assert hotspot_rows(admin, run_id, "position") == []
    names = org_ids(admin)
    with acting_as(admin):
        ranks = [
            (
                names[str(r.supplier_org_id)],
                r.value_eur,
                r.share_value,
                r.supplier_data_status,
                r.value_covered,
            )
            for r in SupplierRank.objects.filter(run_id=run_id).order_by("rank")
        ]
    assert ranks == [
        ("Stahl S GmbH", Decimal(98400), Decimal("81.9317"), "partial", Decimal("87.8049")),
        ("Alu A GmbH", Decimal(19200), Decimal("15.9867"), "none", Decimal(0)),
        ("Kupfer K GmbH", Decimal(2500), Decimal("2.0816"), "none", Decimal(0)),
    ]


def test_the_comparison_of_a_scope3_run_sums_its_positions(demo: tuple[Actor, Demo]) -> None:
    """05 6.5 per run: V = 39 600 + 55 680 + 6 600 + 1 225 = 103 105, F = 19 200 (site of
    T-ROHLING-ST), P = 123 097; delta = P - F - V = 792 = 2400 x 0.2 kg x 1.65 (the scrap of
    the hybrid line), all of it delta_hybrid; delta_rel DIV_4(100 x 792, 103 105)."""
    admin, _ = demo
    run_id = start_scope3_run(admin)
    with acting_as(admin):
        found = run_comparison(run_id)
    assert found == Comparison(
        v=Decimal(103105),
        f=Decimal(19200),
        p=SUM,
        delta=Decimal(792),
        delta_pcf=Decimal(0),
        delta_hybrid=Decimal(792),
        delta_rel=Decimal("0.7681"),
    )


def test_the_collecting_loader_reads_purchases_and_boms_once(demo: tuple[Actor, Demo]) -> None:
    """P09a review rule 2: one read of the purchases and of the BOMs for all parts, not one
    per part or per product; and exactly one run copy. A second product with a BOM of its own
    makes two owners of a BOM, a loader with one query per product would read twice."""
    admin, built = demo
    parts, bom = erp_files(built.data_year)
    more_parts = Upload(parts.name, parts.content + b"PG-4712;product;Pumpe 2;;H87;;;;;;;;;\r\n")
    more_bom = Upload(bom.name, bom.content + b"PG-4712;10;T-WELLE-ST;1;H87;1\r\n")
    assert (
        apply_erp_import(admin, check_erp_import(admin, parts=more_parts, bom=more_bom)).code
        is None
    )
    with ExitStack() as stack:
        captured = [stack.enter_context(CaptureQueriesContext(c)) for c in connections.all()]
        run_id = start_scope3_run(admin)
    reads = [
        found.group(1)
        for context in captured
        for query in context.captured_queries
        if query["sql"].startswith("SELECT") and (found := re.search(r'FROM "(\w+)"', query["sql"]))
    ]
    assert (reads.count("erp_part_purchase"), reads.count("erp_bom_version")) == (1, 1)
    with acting_as(admin):
        assert RunSnapshot.objects.filter(run_id=run_id).count() == 1
        assert Scope3Result.objects.get(run_id=run_id).scope3_cat1_kg == SUM


def test_the_predecessor_is_the_last_completed_run_of_the_same_type(
    demo: tuple[Actor, Demo],
) -> None:
    admin, built = demo
    first = start_scope3_run(admin)
    product = start_run(admin, built.product_id)
    second = start_scope3_run(admin)
    with acting_as(admin):
        heads = {r.pk: r.predecessor_run_id for r in Run.objects.all()}
    assert (heads[first], heads[product], heads[second]) == (None, None, first)
    # the reader P10 uses: the last completed run by type and product, the same query
    with acting_as(admin):
        assert latest_completed("scope3") == second
        assert latest_completed("product", built.product_id) == product
        assert latest_completed("product", uuid.uuid4()) is None
        assert latest_completed("product") is None


def test_a_supplier_may_not_start_a_scope3_run(demo: tuple[Actor, Demo]) -> None:
    supplier = actor_of(active_user(supplier_org(), role="supplier_admin", email="s@example.test"))
    with pytest.raises(Forbidden):
        start_scope3_run(supplier)


def test_a_product_run_during_the_t1_of_a_scope3_run_is_stored_as_failed(
    demo: tuple[Actor, Demo], sessions: list[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ML-04-10 across run types: one try-lock for all runs (04 4.5). While a Scope 3 run holds
    T1 in another session, a product run gets CALC_RUNNING; the Scope 3 run then completes."""
    admin, built = demo
    held, release = threading.Event(), threading.Event()
    monkeypatch.setattr(services, "RunEvent", HoldAfterStarted(held, release))
    runner, _ = sessions
    outcome: list[uuid.UUID] = []
    waiter = threading.Thread(
        target=lambda: outcome.append(runner.run(lambda: start_scope3_run(admin)))
    )
    waiter.start()
    assert held.wait(timeout=30)
    monkeypatch.undo()
    with pytest.raises(RunNotStarted) as refused:
        start_run(admin, built.product_id)
    release.set()
    waiter.join(timeout=30)
    (scope3,) = outcome
    with acting_as(admin):
        failed = Run.objects.get(pk=refused.value.run_id)
        done = Scope3Result.objects.get(run_id=scope3)
    assert (failed.run_type, refused.value.code) == ("product", "CALC_RUNNING")
    assert done.scope3_cat1_kg == SUM


def test_a_scope3_run_during_a_held_lock_is_stored_as_failed_without_product(
    demo: tuple[Actor, Demo], sessions: list[Session]
) -> None:
    admin, _ = demo
    other, _ = sessions
    other.begin(admin)
    assert other.run(try_lock_calc_run)
    with pytest.raises(RunNotStarted) as refused:
        start_scope3_run(admin)
    other.rollback()
    with acting_as(admin):
        failed = Run.objects.get(pk=refused.value.run_id)
    assert (failed.run_type, failed.product_id) == ("scope3", None)
    assert isinstance(refused.value, Conflict) and refused.value.code == "CALC_RUNNING"


def test_the_replay_of_a_scope3_run_reads_only_head_and_copy(demo: tuple[Actor, Demo]) -> None:
    """I-18 for the Scope 3 run: a later ERP import with another purchase of T-KABEL-CU changes
    a fresh run, the replay gives the stored figures and positions from the copy alone."""
    admin, built = demo
    run_id = start_scope3_run(admin)
    parts, bom = erp_files(built.data_year)
    changed = Upload(parts.name, parts.content.replace(b";500;2500", b";600;3000"))
    assert apply_erp_import(admin, check_erp_import(admin, parts=changed, bom=bom)).code is None
    fresh = start_scope3_run(admin)
    with acting_as(admin):
        first, later = (Scope3Result.objects.get(run_id=r).scope3_cat1_kg for r in (run_id, fresh))
    assert (first, later) == (SUM, SUM + Decimal(245))
    with ExitStack() as stack:
        captured = [stack.enter_context(CaptureQueriesContext(c)) for c in connections.all()]
        again = replay(admin, run_id)
    tables = [
        re.search(r'FROM "(\w+)"', query["sql"])
        for context in captured
        for query in context.captured_queries
        if query["sql"].startswith("SELECT") and " FROM " in query["sql"]
    ]
    assert [m.group(1) for m in tables if m] == ["runs_run", "runs_run_snapshot"]
    assert isinstance(again, CalcScope3)
    values = scope3_values(again)
    fields = [*position_values(again.rows[0][1], None)]
    fields.remove("w_p")
    with acting_as(admin):
        stored = Scope3Result.objects.filter(run_id=run_id).values(*values).get()
        positions = list(
            PositionResult.objects.filter(run_id=run_id).order_by("seq").values(*fields)
        )
    assert exact(stored) == exact(values)
    replayed = [position_values(p, None, pp) for pp, p in again.rows]
    assert [exact(row) for row in positions] == [
        exact({k: row[k] for k in fields}) for row in replayed
    ]


def test_a_scope3_run_over_the_budget_is_stored_as_failed_with_its_own_text(
    demo: tuple[Actor, Demo], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The RunFailure branch of start_scope3_run (05 10.4): with a budget of 1 s (the column
    allows no 0) and a clock that jumps 100 s per reading the budget is over at the first check; T3 stores aborted(RUN_TIMEOUT), run.failed has no
    product and the page says "fehlgeschlagen" without the advice to calculate products."""
    admin, _ = demo
    monkeypatch.setattr(limits, "RUN_TIME_BUDGET", dt.timedelta(seconds=1))
    monkeypatch.setattr(services, "monotonic", itertools.count(0, 100).__next__)
    run_id = start_scope3_run(admin)
    with acting_as(admin):
        run = Run.objects.get(pk=run_id)
        state = run_status(run, list(RunEvent.objects.filter(run=run)), dt.datetime.now(dt.UTC))
        audit = AuditEvent.objects.get(object_id=run_id, action="run.failed")
        assert not Scope3Result.objects.filter(run_id=run_id).exists()
        assert not RunSnapshot.objects.filter(run_id=run_id).exists()
    assert (run.run_type, run.time_budget_s, state.status, state.code) == (
        "scope3",
        1,
        "failed",
        "RUN_TIMEOUT",
    )
    assert audit.new is not None
    assert (audit.new["product_id"], audit.new["code"]) == (None, "RUN_TIMEOUT")
    page = run_page(admin, run_id)
    assert page.status == "fehlgeschlagen: RUN_TIMEOUT"
    assert page.failure is not None
    assert "1 s" in page.failure and "Produkte einzeln" not in page.failure


def test_head_and_loader_take_the_reference_year_after_the_lock(
    demo: tuple[Actor, Demo], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The head stamps B after the try-lock, a few milliseconds before the database stamps the
    cutoff the loader derives B from (P09b review K86-06); a stale clock reading taken before
    the lock (here 1999) must not reach the head, for both run types."""
    admin, built = demo
    readings = itertools.chain([1999], itertools.repeat(built.data_year))
    monkeypatch.setattr(services, "_reference_year", lambda: next(readings))
    scope3 = start_scope3_run(admin)
    readings = itertools.chain([1999], itertools.repeat(built.data_year))
    monkeypatch.setattr(services, "_reference_year", lambda: next(readings))
    product = start_run(admin, built.product_id)
    with acting_as(admin):
        years = [Run.objects.get(pk=r).run_year for r in (scope3, product)]
        copied = [RunSnapshot.objects.get(run_id=r).config["run_year"] for r in (scope3, product)]
    assert years == copied == [built.data_year, built.data_year]


def test_head_and_run_copy_of_both_run_types_carry_the_reference_year_of_the_head(
    demo: tuple[Actor, Demo], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loader takes B from the head instead of forming it again (P09b review R9b-05): a head
    year other than the one of the clock shows in the run copy, whose config the replay reads."""
    admin, built = demo
    other = built.data_year - 1
    monkeypatch.setattr(services, "_reference_year", lambda: other)
    scope3 = start_scope3_run(admin)
    product = start_run(admin, built.product_id)
    with acting_as(admin):
        heads = [Run.objects.get(pk=r).run_year for r in (scope3, product)]
        copied = [RunSnapshot.objects.get(run_id=r).config["run_year"] for r in (scope3, product)]
    assert heads == copied == [other, other]


def test_the_comparison_of_a_product_run_is_the_one_of_its_result_row(
    demo: tuple[Actor, Demo], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9b-01: with a product result row `run_comparison` gives `product_comparison(result)`,
    the figures calc stored with the additional components, not a sum over the positions."""
    admin, built = demo
    run_id = start_run(admin, built.product_id)
    stored = Comparison(
        Decimal(1), Decimal(2), Decimal(3), Decimal(4), Decimal(5), Decimal(6), None
    )
    monkeypatch.setattr(selectors, "product_comparison", lambda result: stored)
    with acting_as(admin):
        assert run_comparison(run_id) == stored
        monkeypatch.undo()
        real = selectors.product_comparison(ProductResult.objects.get(run_id=run_id))
        assert run_comparison(run_id) == real
        assert real is not None


def test_the_scope3_result_is_readable_as_raw_values_with_the_head_of_the_run(
    demo: tuple[Actor, Demo],
) -> None:
    """R9b-04 (P10 reads these, not the models): kg, t, shares, B, cutoff and factor set."""
    admin, built = demo
    run_id = start_scope3_run(admin)
    product = start_run(admin, built.product_id)
    with acting_as(admin):
        head = Run.objects.get(pk=run_id)
        found = scope3_result(run_id)
        nothing = scope3_result(product)
    assert nothing is None and found is not None
    assert (found.run_id, found.run_year, found.cutoff, found.factor_set_version_id) == (
        run_id,
        head.run_year,
        head.cutoff,
        head.factor_set_version_id,
    )
    assert (found.scope3_cat1_kg, found.scope3_cat1_t) == (SUM, Decimal("123.097"))
    assert (found.v_total_eur, found.uncaptured_value_eur) == (Decimal(120100), Decimal(0))
    assert round(found.sd_share or Decimal(0), 1) == Decimal("48.4")
    assert found.pds_percent == Decimal(0)
    assert found.input_lines_total is not None and found.input_lines_prefill_unchanged == 0


def test_the_product_result_is_readable_as_raw_values_with_the_head_of_the_run(
    demo: tuple[Actor, Demo],
) -> None:
    """R9b-04: the PCF with its split, shares, B, cutoff, factor set and product of the run."""
    admin, built = demo
    run_id = start_run(admin, built.product_id)
    scope3 = start_scope3_run(admin)
    with acting_as(admin):
        head = Run.objects.get(pk=run_id)
        found = product_result(run_id)
        nothing = product_result(scope3)
    assert nothing is None and found is not None
    assert (found.run_id, found.product_id, found.run_year, found.cutoff) == (
        run_id,
        built.product_id,
        head.run_year,
        head.cutoff,
    )
    assert found.factor_set_version_id == head.factor_set_version_id
    assert (found.status, round(found.pcf or Decimal(0), 2)) == ("complete", Decimal("54.63"))
    assert found.pds_percent == Decimal(0)
