"""Target tracking of the Top-n suppliers (03 J.1 "Top-{n}-Lieferanten", REQ-046; 05 9.2; Plan
P10a): the figures and the ranking of the last completed Scope 3 run, whose denominator is the
purchase value of the purchased parts of B from the ERP data (V_total), and per supplier the
live state of its data request for B (03 J.1 "Anfrage-Status live aus PR-C"). The target is the
one of the exposé (slide 7, REQ-046): the Top suppliers deliver real data for about 80 % of the
purchase value, measured by the data coverage by purchase value (05 9.2 value_share_supplier_data),
not by the purchase share of the Top-n (K87-01)."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from co2platform.accounts.policy import authorize, can
from co2platform.calc.numbers import quantize
from co2platform.platform.access import Actor, acting_as
from co2platform.reporting.dashboard import percent
from co2platform.runs.selectors import (
    DATA_STATUS_TEXTS,
    PLACEHOLDER,
    display_number,
    scope3_result,
    supplier_names,
    supplier_ranks,
)
from co2platform.runs.services import SCOPE3_ROW, VIEW_ROW, latest_completed
from co2platform.suppliers.progress import RequestProgress, request_status_by_supplier

TARGET_PERCENT: Final = Decimal(80)


@dataclass(frozen=True, slots=True)
class Figure:
    """A sentence of 03 J.1 with its share as the value of a bar (a point; empty if undefined)."""

    text: str
    bar: str


@dataclass(frozen=True, slots=True)
class ProgressRow:
    rank: int
    supplier: str
    share: str
    data_status: str
    parts: str
    request: str
    requested: str
    submitted: str
    approved: str


@dataclass(frozen=True, slots=True)
class Progress:
    run_id: uuid.UUID
    run_year: int
    cutoff: dt.datetime
    top_n: int
    value_total: str
    figures: tuple[Figure, ...]
    target: str
    rows: tuple[ProgressRow, ...]


@dataclass(frozen=True, slots=True)
class ProgressPage:
    found: Progress | None
    may_start_scope3: bool


def _bar(value: Decimal | None) -> str:
    return "" if value is None else format(quantize(value, 1), "f")


def target_text(coverage: Decimal | None) -> str:
    """The target sentence with its verdict; an undefined coverage does not reach the target."""
    reached = coverage is not None and coverage >= TARGET_PERCENT
    return (
        f"Ziel laut Exposé: Lieferantendaten für rund {TARGET_PERCENT} % des Einkaufswerts der"
        f" erfassten Kaufteile. {'Ziel erreicht' if reached else 'Ziel nicht erreicht'}."
    )


def _request(state: RequestProgress | None) -> str:
    if state is None:
        return "keine Anfrage"
    if state.due_date is None:
        return "keine offene Anfrage"
    return f"Anfrage offen, Frist {state.due_date:%d.%m.%Y}"


def _row(
    rank: int,
    supplier: str,
    share: Decimal | None,
    status: str,
    parts: str,
    state: RequestProgress | None,
) -> ProgressRow:
    return ProgressRow(
        rank=rank,
        supplier=supplier,
        share=percent(share),
        data_status=DATA_STATUS_TEXTS[status],
        parts=parts,
        request=_request(state),
        requested=PLACEHOLDER if state is None else str(state.requested),
        submitted=PLACEHOLDER if state is None else str(state.submitted),
        approved=PLACEHOLDER if state is None else str(state.approved),
    )


def supplier_progress(actor: Actor) -> ProgressPage:
    """RZ-87; without a completed Scope 3 run the empty state of 03 J.1 ("wie Scope 3"). n is
    top_supplier_n of the run, or the number of ranked suppliers if there are fewer (05 9.2)."""
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        run_id = latest_completed("scope3")
        values = None if run_id is None else scope3_result(run_id)
        ranks = () if values is None else supplier_ranks(values.run_id, values.top_supplier_n)
        delivery = {} if values is None else request_status_by_supplier(values.run_year)
    if values is None:
        return ProgressPage(None, can(actor, SCOPE3_ROW))
    names = supplier_names(actor)
    n = min(values.top_supplier_n, len(ranks))
    top = values.top_n_value_share
    figures = (
        Figure(
            f"Top-{n} decken {percent(top)} des Einkaufswerts der erfassten Kaufteile", _bar(top)
        ),
        Figure(
            f"{values.top_n_complete} von {n} Top-Lieferanten mit vollständigen Lieferantendaten"
            f" (Lauf vom {values.cutoff:%d.%m.%Y})",
            "",
        ),
        Figure(
            "Datenabdeckung nach Einkaufswert der erfassten Kaufteile"
            f" {percent(values.value_share_supplier_data)}",
            _bar(values.value_share_supplier_data),
        ),
    )
    rows = tuple(
        _row(
            r.rank,
            names.get(str(r.supplier_org_id), str(r.supplier_org_id)),
            r.share_value,
            r.supplier_data_status,
            f"{r.parts_supplier_data} von {r.parts_total}",
            delivery.get(r.supplier_org_id),
        )
        for r in ranks
    )
    found = Progress(
        run_id=values.run_id,
        run_year=values.run_year,
        cutoff=values.cutoff,
        top_n=n,
        value_total=f"{display_number(values.v_total_eur, 2)} EUR",
        figures=figures,
        target=target_text(values.value_share_supplier_data),
        rows=rows,
    )
    return ProgressPage(found, can(actor, SCOPE3_ROW))
