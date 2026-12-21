"""The run page of P09a (03 I.3, I.5 head; RZ-87): status, PCF and the reasons a product or a
position could not use data. Hotspots, positions and the run list come with P09b."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Final

from django.utils import timezone

from co2platform.accounts.policy import authorize
from co2platform.calc.numbers import quantize
from co2platform.platform import limits
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import TEXTS, NotFound
from co2platform.runs.models import ProductResult, Run, RunEvent
from co2platform.runs.services import VIEW_ROW, run_status

STATUS_TEXTS: Final = {
    "running": "läuft",
    "completed": "abgeschlossen",
    "failed": "fehlgeschlagen: {reason}",
    "interrupted": "unterbrochen",
}
# 03 CT-I; CALC_RUNNING has the text of the 409 (03 GR-06).
FAILURE_TEXTS: Final = {
    "RUN_INVALID_INPUT": (
        "Berechnung abgebrochen: ungültige Eingabe ({detail}). Korrigieren Sie die genannte Angabe."
    ),
    "RUN_FACTOR_SET_MISSING": "Der gewählte Faktorsatz existiert nicht.",
    "RUN_TIMEOUT": (
        "Berechnung abgebrochen: Die Rechenzeit von {budget} s wurde überschritten. Berechnen Sie"
        " die Produkte einzeln."
    ),
    "CALC_RUNNING": TEXTS["CALC_RUNNING"],
    "RUN_INTERRUPTED": "Berechnung unterbrochen; es liegt kein Ergebnis vor. Berechnen Sie neu.",
}
# 03 I.5 head.
PRODUCT_TEXTS: Final = {
    "complete": "vollständig",
    "incomplete": "unvollständig – {n} Positionen nicht berechenbar",  # noqa: RUF001 (03 I.5)
    "not_calculable": "nicht berechenbar: {reason}",
}


@dataclass(frozen=True, slots=True)
class RunPage:
    run_id: uuid.UUID
    product_no: str
    cutoff: dt.datetime
    run_year: int
    status: str
    failure: str | None
    label: str | None
    pcf: str | None
    product_status: str | None
    est_share: str | None
    reasons: tuple[str, ...]


def _number(value: Decimal | None, scale: int) -> str | None:
    """Display rounding with decimal comma (03 I.5: two places for the PCF)."""
    return None if value is None else format(quantize(value, scale), "f").replace(".", ",")


def _failure(code: str | None, detail: str | None) -> str | None:
    if code is None:
        return None
    budget = int(limits.RUN_TIME_BUDGET.total_seconds())
    return FAILURE_TEXTS[code].format(detail=detail or "", budget=budget)


def reasons(result: ProductResult) -> tuple[str, ...]:
    """Product codes with path, not calculable positions and not usable datasets as codes."""
    found = [
        f"{code}{f' ({result.detail})' if result.detail else ''}" for code in result.main_codes
    ]
    for position in result.metrics.get("positions", []):
        path = ".".join(str(n) for n in position["path"])
        if position["main"].startswith("NC_"):
            found.append(f"Position {path} ({position['part_id']}): {position['main']}")
        for unusable in position["unusable"]:
            codes = ", ".join(r["code"] for r in unusable["reasons"]) or unusable["code"]
            found.append(
                f"Position {path} ({position['part_id']}), Datensatz {unusable['dataset_id']}"
                f" nicht nutzbar: {codes}"
            )
    return tuple(found)


def run_page(actor: Actor, run_id: uuid.UUID) -> RunPage:
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        run = Run.objects.select_related("product").filter(pk=run_id).first()
        if run is None:
            raise NotFound()
        events = list(RunEvent.objects.filter(run=run))
        result = ProductResult.objects.filter(run=run).first()
    state = run_status(run, events, timezone.now())
    status = (
        STATUS_TEXTS["interrupted"]
        if state.code == "RUN_INTERRUPTED"
        else STATUS_TEXTS[state.status].format(reason=state.code)
    )
    page = RunPage(
        run_id=run.pk,
        product_no="" if run.product is None else run.product.product_no,
        cutoff=run.cutoff,
        run_year=run.run_year,
        status=status,
        failure=_failure(state.code, state.detail),
        label=None,
        pcf=None,
        product_status=None,
        est_share=None,
        reasons=(),
    )
    if result is None:
        return page
    nc = sum(1 for p in result.metrics.get("positions", []) if p["main"].startswith("NC_"))
    reason = ", ".join(result.main_codes) + (f" {result.detail}" if result.detail else "")
    return replace(
        page,
        label=result.label,
        pcf=_number(result.pcf, 2),
        product_status=PRODUCT_TEXTS[result.status].format(n=nc, reason=reason),
        est_share=_number(result.est_share, 2),
        reasons=reasons(result),
    )
