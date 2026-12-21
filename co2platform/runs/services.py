"""The product run and the Scope 3 run (04 4.5, 05 9, 10.4, 12.1; 06 6.4, 6.5): pre-check, T1
under the try-lock with the cutoff from the database, T2 load, calculate and store, T3 the
abort; the status is derived when read. Synchronous in the request (06 6.4); a view calls
start_run or start_scope3_run without a transaction.

Plan P09a: one product per call; P09b stores positions and hotspots (runs.results) and adds the
Scope 3 run over the purchases of B with the same T1 to T3 (Plan P09b D6).
"""

from __future__ import annotations

import datetime as dt
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Any, Final

from django.db.models import Q
from django.db.transaction import TransactionManagementError
from django.utils import timezone

from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import setup_complete
from co2platform.accounts.setup import current_config
from co2platform.audit import api as audit
from co2platform.calc.codes import Code
from co2platform.calc.engine import ENGINE_SPEC_VERSION, calculate_product
from co2platform.calc.numbers import exact_sum
from co2platform.calc.scope3 import calculate_scope3
from co2platform.calc.types import ProductResult as CalcResult
from co2platform.calc.types import (
    ProductRunInput,
    RunFailure,
    RunParameters,
    Scope3RunInput,
    Status,
)
from co2platform.calc.types import Scope3Result as CalcScope3
from co2platform.erp.calc_inputs import product_no
from co2platform.factors.sets import active_version_id
from co2platform.platform import limits
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.db_context import in_transaction
from co2platform.platform.errors import Conflict, NotFound
from co2platform.platform.locks import try_lock_calc_run
from co2platform.runs.inputs import (
    LoadedInput,
    LoadedScope3,
    Settings,
    load_product_input,
    load_scope3_input,
)
from co2platform.runs.models import (
    ProductResult,
    Run,
    RunEvent,
    RunSnapshot,
    Scope3Result,
    SupplierRank,
)
from co2platform.runs.results import (
    PRODUCT_DIMENSIONS,
    SCOPE3_DIMENSIONS,
    rank_values,
    scope3_hotspots,
    scope3_values,
    store_hotspots,
    store_positions,
)
from co2platform.runs.snapshot import dump, load

START_ROW: Final = "RZ-85"
SCOPE3_ROW: Final = "RZ-86"
VIEW_ROW: Final = "RZ-87"
TRY_LOCK_RETRIES: Final = 3
TRY_LOCK_PAUSE_S: Final = 0.2
# Indicators of 05 8 without a column of their own (04 `metrics`); hotspots come with P09b.
METRICS: Final = (
    "secondary_sources",
    "share_pcf",
    "share_site",
    "share_inputs",
    "gwp_unknown_emissions",
    "ipcc_bases",
    "supplier_exempted_emissions",
    "processing_uncovered_emissions",
    "processing_uncovered_share",
    "input_lines_total",
    "input_lines_prefill_unchanged",
    "compare_value",
    "site_value",
    "delta",
    "delta_pcf",
    "delta_hybrid",
    "delta_rel",
    "undefined",
)


@dataclass(frozen=True, slots=True)
class RunStatus:
    """05 10.4: completed, failed with the code of `aborted` or RUN_INTERRUPTED, or running."""

    status: str
    code: str | None = None
    checkpoint: str | None = None
    detail: str | None = None


class RunNotStarted(Conflict):
    """CALC_RUNNING (409): the head is stored as `aborted`; `run_id` names it, so a batch can
    carry the product as failed and go on with the next one (04 4.5, K85-03)."""

    def __init__(self, run_id: uuid.UUID) -> None:
        super().__init__("CALC_RUNNING")
        self.run_id = run_id


@dataclass(frozen=True, slots=True)
class _Start:
    """What T1 needs for a head of either run type; the factor set comes in here, the loader
    gets it as a parameter (P09a review rule 5)."""

    run_type: str
    product_id: uuid.UUID | None
    factor_set_version_id: uuid.UUID
    settings: Settings
    predecessor_id: uuid.UUID | None


def _pre_check(run_type: str, product_id: uuid.UUID | None) -> _Start:
    """06 6.5: setup complete and an active factor set, else 409 without a run head. The
    predecessor is the last completed run of the same type and product (06 6.5 POST)."""
    factor_set = active_version_id()
    if not setup_complete() or factor_set is None:
        raise Conflict("E_SETUP_INCOMPLETE")
    config = current_config()
    settings = Settings(
        default_country="DE" if config is None else config.default_country,
        hotspot_n=5 if config is None else config.hotspot_n,
        top_supplier_n=20 if config is None else config.top_supplier_n,
    )
    return _Start(
        run_type, product_id, factor_set, settings, latest_completed(run_type, product_id)
    )


def latest_completed(run_type: str, product_id: uuid.UUID | None = None) -> uuid.UUID | None:
    """The last completed run of a type and a product (no product: the Scope 3 run), the
    predecessor of a new run (06 6.5 POST) and the run P10 reads for the dashboard and the
    report export. Inside acting_as."""
    return (
        Run.objects.filter(
            Q(product_id=product_id) if product_id else Q(product_id__isnull=True),
            run_type=run_type,
            pk__in=RunEvent.objects.filter(kind="completed").values("run_id"),
        )
        .order_by("-created_at", "-id")
        .values_list("pk", flat=True)
        .first()
    )


def _reference_year() -> int:
    """B of 05 2.13 from the clock in Europe/Berlin: the year before today."""
    return timezone.localdate().year - 1


def _head(actor: Actor, start: _Start, batch_id: uuid.UUID | None) -> Run:
    return Run(
        run_type=start.run_type,
        batch_id=batch_id,
        product_id=start.product_id,
        run_year=_reference_year(),
        factor_set_version_id=start.factor_set_version_id,
        hotspot_n=start.settings.hotspot_n,
        top_supplier_n=start.settings.top_supplier_n,
        time_budget_s=int(limits.RUN_TIME_BUDGET.total_seconds()),
        engine_spec_version=ENGINE_SPEC_VERSION,
        predecessor_run_id=start.predecessor_id,
        created_by_id=actor.user_id,
    )


def _audit(actor: Actor, run: Run, status: str, code: str | None) -> None:
    audit.record(
        action="run.completed" if status == "completed" else "run.failed",
        object_type="runs_run",
        object_id=run.pk,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        new={
            "run_id": str(run.pk),
            "run_type": run.run_type,
            "product_id": None if run.product_id is None else str(run.product_id),
            "run_year": run.run_year,
            "factor_set_version_id": str(run.factor_set_version_id),
            "status": status,
            "code": code,
        },
    )


def _t1(actor: Actor, head: Run) -> dt.datetime | None:
    """Try-lock first, up to three retries after 200 ms; then the head, whose cutoff the
    database stamps (co2p_20) and T1 reads back, and `started`. None if the lock stays taken.
    B of the head is read after the lock (P09b review K86-06); the loader takes it from the head
    (R9b-05), so that head and run copy name the same year."""
    with acting_as(actor):
        for attempt in range(TRY_LOCK_RETRIES + 1):
            if try_lock_calc_run():
                break
            if attempt == TRY_LOCK_RETRIES:
                return None
            time.sleep(TRY_LOCK_PAUSE_S)
        head.run_year = _reference_year()
        head.save(force_insert=True)
        RunEvent.objects.create(run=head, kind="started")
        return Run.objects.values_list("cutoff", flat=True).get(pk=head.pk)


def _t3(
    actor: Actor, run: Run, code: str, checkpoint: str | None = None, detail: str | None = None
) -> None:
    """The abort with code and checkpoint (05 10.4), and run.failed (AU-47)."""
    with acting_as(actor):
        RunEvent.objects.create(
            run=run, kind="aborted", code=code, checkpoint=checkpoint, detail=detail
        )
        _audit(actor, run, "failed", code)


def result_values(result: CalcResult) -> dict[str, Any]:
    """The row of runs_product_result for a calc result (05 12.1 Nr. 4); not_calculable keeps
    only status, codes and path. Positions and hotspots have tables of their own (Plan P09b
    D2); runs of P09a keep them in metrics["positions"] (Plan P09a D6)."""
    values: dict[str, Any] = {
        "status": result.status.value,
        "main_codes": [code.value for _, code in result.failed_additional],
        "detail": None,
    }
    if result.status is Status.NOT_CALCULABLE or result.indicators is None:
        code = result.abort_code.value if result.abort_code else Code.RUN_INVALID_INPUT.value
        return {**values, "main_codes": [code], "detail": result.abort_path, "metrics": {}}
    ind = result.indicators
    dqr = ind.dqr or (None, None, None)
    return {
        **values,
        "pcf": ind.pcf,
        "pcf_supplier_pcf": ind.pcf_supplier_pcf,
        "pcf_supplier_site": ind.pcf_supplier_site,
        "pcf_supplier_inputs": ind.pcf_supplier_inputs,
        "pcf_suppliers": exact_sum(
            [ind.pcf_supplier_pcf, ind.pcf_supplier_site, ind.pcf_supplier_inputs]
        ),
        "pcf_line_fallback": ind.pcf_line_fallback,
        "pcf_estimated": ind.pcf_estimated,
        "pcf_additional": ind.pcf_additional,
        "label": ind.label,
        "uses_average_positions": ind.uses_average_positions,
        "uses_secondary_factors": ind.uses_secondary_factors,
        "pds_percent": ind.pds,
        "pds_sites_percent": ind.pds_sites,
        "sd_share": ind.sd_share,
        "est_share": ind.est_share,
        "add_share": ind.add_share,
        "dqr_technological": dqr[0],
        "dqr_geographical": dqr[1],
        "dqr_temporal": dqr[2],
        "dqr_unrated_share": ind.dqr_unrated_share,
        "gwp_unknown_share": ind.gwp_unknown_share,
        "coverage_positions": ind.coverage_positions,
        "coverage_mass": ind.coverage_mass,
        "product_mass": ind.product_mass,
        "processing_gap_kg": ind.processing_gap_emissions,
        "processing_gap_share": ind.processing_gap_share,
        "supplier_exempted_share": ind.supplier_exempted_share,
        "metrics": {name: dump(getattr(ind, name)) for name in METRICS},
        "additional_components": dump(result.additional),
    }


def _t2(
    actor: Actor, run: Run, product_id: uuid.UUID, loaded: LoadedInput, result: CalcResult
) -> None:
    """Run copy, result, positions, hotspots, `completed` and run.completed in one transaction."""
    with acting_as(actor):
        RunSnapshot.objects.create(
            run=run,
            content=dump(loaded.inputs),
            config=dump(loaded.params),
            dataset_version_ids=list(loaded.dataset_version_ids),
            site_year_version_ids=list(loaded.site_year_version_ids),
        )
        ProductResult.objects.create(run=run, product_id=product_id, **result_values(result))
        parts = {part.part_id: part for part in loaded.inputs.master.parts}
        rows = [(position, None) for position in result.positions]
        store_positions(run, rows, parts, loaded.params.cutoff)
        if result.indicators is not None:
            store_hotspots(run, result.indicators.hotspots, PRODUCT_DIMENSIONS)
        RunEvent.objects.create(run=run, kind="completed")
        _audit(actor, run, "completed", None)


def _t2_scope3(actor: Actor, run: Run, loaded: LoadedScope3, result: CalcScope3) -> None:
    """Run copy, Scope 3 result, ranking, one position per part of P_B, hotspots, `completed`
    and run.completed in one transaction (05 12.1 Nr. 3 to 5)."""
    with acting_as(actor):
        RunSnapshot.objects.create(
            run=run,
            content=dump(loaded.inputs),
            config=dump(loaded.params),
            dataset_version_ids=list(loaded.dataset_version_ids),
            site_year_version_ids=list(loaded.site_year_version_ids),
        )
        Scope3Result.objects.create(run=run, **scope3_values(result))
        SupplierRank.objects.bulk_create(
            SupplierRank(run=run, **values) for values in rank_values(result)
        )
        parts = {part.part_id: part for part in loaded.inputs.master.parts}
        rows = [(position, purchase) for purchase, position in result.rows]
        store_positions(run, rows, parts, loaded.params.cutoff)
        store_hotspots(run, scope3_hotspots(result, parts), SCOPE3_DIMENSIONS)
        RunEvent.objects.create(run=run, kind="completed")
        _audit(actor, run, "completed", None)


def budget(seconds: int, clock: Callable[[], float]) -> Callable[[], bool]:
    """06 6.3: True once `seconds` have passed since the call (time_budget_s of the head)."""
    started = clock()
    return lambda: clock() - started > seconds


def _open_run(actor: Actor, start: _Start, batch_id: uuid.UUID | None) -> tuple[Run, dt.datetime]:
    """T1 with the head of a run of this kind and its cutoff; if the lock stays taken, the head
    is stored as `aborted(CALC_RUNNING)` (own transaction, 04 4.5) and RunNotStarted raised."""
    head = _head(actor, start, batch_id)
    cutoff = _t1(actor, head)
    if cutoff is None:
        with acting_as(actor):
            head.save(force_insert=True)
            _t3(actor, head, "CALC_RUNNING")
        raise RunNotStarted(head.pk)
    return head, cutoff


def start_run(
    actor: Actor, product_id: uuid.UUID, *, batch_id: uuid.UUID | None = None
) -> uuid.UUID:
    """RZ-85: calculate the product now and store the run; returns the run id. Another run or an
    open writer of calc inputs: the run is stored as failed and RunNotStarted (a Conflict
    "CALC_RUNNING") carries its id. `batch_id` is stored in the head (P09b)."""
    if in_transaction():
        raise TransactionManagementError("start_run opens its own transactions (06 6.5)")
    authorize(actor, START_ROW)
    with acting_as(actor):
        start = _pre_check("product", product_id)
        number = product_no(product_id)
    if number is None:
        raise NotFound()
    head, cutoff = _open_run(actor, start, batch_id)
    exceeded = budget(head.time_budget_s, monotonic)
    with acting_as(actor):
        loaded = load_product_input(
            number, cutoff, start.factor_set_version_id, start.settings, head.run_year
        )
    if loaded is None:
        _t3(actor, head, Code.RUN_INVALID_INPUT.value, detail=f"product {number}")
        return head.pk
    result = calculate_product(loaded.inputs, loaded.params, budget_exceeded=exceeded)
    if isinstance(result, RunFailure):
        _t3(actor, head, result.code.value, result.checkpoint)
    else:
        _t2(actor, head, product_id, loaded, result)
    return head.pk


def start_scope3_run(actor: Actor) -> uuid.UUID:
    """RZ-86 "für Scope 3 starten" (03 I.2): category 1 over the purchases of B (05 9) with the
    pre-check, T1 to T3 and the run copy of a product run; returns the run id. Another run or an
    open writer of calc inputs: stored as failed and RunNotStarted ("CALC_RUNNING")."""
    if in_transaction():
        raise TransactionManagementError("start_scope3_run opens its own transactions (06 6.5)")
    authorize(actor, SCOPE3_ROW)
    with acting_as(actor):
        start = _pre_check("scope3", None)
    head, cutoff = _open_run(actor, start, None)
    exceeded = budget(head.time_budget_s, monotonic)
    with acting_as(actor):
        loaded = load_scope3_input(
            cutoff, start.factor_set_version_id, start.settings, head.run_year
        )
    result = calculate_scope3(loaded.inputs, loaded.params, budget_exceeded=exceeded)
    if isinstance(result, RunFailure):
        _t3(actor, head, result.code.value, result.checkpoint)
    else:
        _t2_scope3(actor, head, loaded, result)
    return head.pk


def replay(actor: Actor, run_id: uuid.UUID) -> CalcResult | CalcScope3 | RunFailure:
    """I-18: the stored run copy calculated again, without any other table; a run of another
    version of the calculation core is refused (RUN_ENGINE_CHANGED), not calculated anew. The
    run type of the head says which core function reads the copy (P09a review rule 5)."""
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        head = Run.objects.filter(pk=run_id).values_list("engine_spec_version", "run_type").first()
        snapshot = RunSnapshot.objects.filter(run_id=run_id).first()
    if head is None or snapshot is None:
        raise NotFound()
    engine, run_type = head
    if engine != ENGINE_SPEC_VERSION:
        raise Conflict("RUN_ENGINE_CHANGED")
    params = load(RunParameters, snapshot.config)
    if run_type == "scope3":
        scope3 = load(Scope3RunInput, snapshot.content)
        return calculate_scope3(scope3, params, budget_exceeded=lambda: False)
    inputs = load(ProductRunInput, snapshot.content)
    return calculate_product(inputs, params, budget_exceeded=lambda: False)


def run_status(run: Run, events: list[RunEvent], now: dt.datetime) -> RunStatus:
    """05 10.4; without an end event `running` up to RUN_STALE_AFTER after the last event."""
    by_kind = {event.kind: event for event in events}
    if "completed" in by_kind:
        return RunStatus("completed")
    if (aborted := by_kind.get("aborted")) is not None:
        return RunStatus("failed", aborted.code, aborted.checkpoint, aborted.detail)
    last = max([run.created_at, *(event.occurred_at for event in events)])
    if now - last > limits.RUN_STALE_AFTER:
        return RunStatus("failed", "RUN_INTERRUPTED")
    return RunStatus("running")
