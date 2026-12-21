"""The dashboard of 03 PR-J for the operator (RZ-87; Plan P10a): the Scope 3 figures of the last
completed Scope 3 run and the products with the PCF of their last completed product run. It reads
the stored runs through the readers of runs and erp only and never calculates (03 J.1, 06 6.5).
Barrier-free tables; a share has a <meter> bar next to its text value, no chart, no script."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from co2platform.accounts.policy import authorize, can
from co2platform.calc.numbers import quantize
from co2platform.calc.types import HotspotGroup
from co2platform.erp.request_parts import product_list
from co2platform.platform.access import Actor, acting_as
from co2platform.runs.results import SCOPE3_DIMENSIONS
from co2platform.runs.selectors import (
    PLACEHOLDER,
    SCOPE3_SUBJECT,
    Comparison,
    HotspotTable,
    ProductValues,
    Scope3Values,
    comparison_rows,
    display_number,
    hotspot_groups,
    hotspot_table,
    latest_product_results,
    run_comparison,
    scope3_result,
    supplier_names,
)
from co2platform.runs.services import SCOPE3_ROW, START_ROW, VIEW_ROW, latest_completed

# 05 9 word for word (P09b review rule 7); {est} is EST_share_s3 with one place (03 K.3 Nr. 4).
REPORT_TEXT: Final = (
    "Nicht enthalten: Dienstleistungen, Investitionsgüter, Hilfs- und Betriebsstoffe sowie "
    "Waren ohne Eintrag im Teilestamm; sie liegen außerhalb der Teilmenge produktionsbezogene "
    "Kaufteile, ihren Umfang zeigt der Anteil der erfassten Kaufteile am gesamten Einkauf. "
    "Grenzen innerhalb der Teilmenge: Positionen mit Durchschnittswerten enthalten nur die "
    "Materialherstellung ({est} %); nicht erfasst sind Transport der Vormaterialien zum "
    "Lieferanten, Abfallbehandlung beim Lieferanten, Verpackung beim Lieferanten, externe "
    "Bearbeitung und Hilfsstoffe beim Lieferanten, soweit er sie nicht meldet, Emissionen aus "
    "Landnutzungsänderung und biogenes CO2; die Energie-Vorkette ist nur enthalten, wo sie "
    "erfasst ist: sie fehlt bei Lieferanten mit fertigen Standortwerten und beim Strom, wenn "
    "für das Standortland kein Vorkettenfaktor vorliegt oder Netz- und Vorkettenfaktor beide "
    "die Netzverluste enthalten; enthält keiner die Netzverluste, fehlen diese. "
    "Jahresvergleiche sagen nur eingeschränkt etwas aus: Die Plattform rechnet frühere Jahre "
    "nicht mit neuen Daten nach, ein Wechsel von Datenquellen oder Faktoren erscheint deshalb "
    "als Änderung der Emissionen; der Laufvergleich weist den Teil aus Teilen mit gleicher "
    "Datenart getrennt aus."
)
# 05 8.9 and 03 K.3: the fixed sentence without a procurement total.
NO_PROCUREMENT_TOTAL: Final = (
    "Gesamteinkauf nicht angegeben: Anteil der erfassten Kaufteile am Einkauf unbekannt"
)
# Q-52: the procurement total is the sum of the imported purchase values of B, so the share
# is "Anteil an den importierten Einkaufsdaten" (not "am gesamten Einkauf"); the note says what
# the sum leaves out.
PROCUREMENT_LABEL: Final = "Anteil an den importierten Einkaufsdaten"
PROCUREMENT_NOTE: Final = (
    "Summe der importierten Einkaufswerte von {year}; Dienstleistungen und Investitionsgüter "
    "sind darin nicht enthalten"
)
PRODUCT_STATUS: Final = {
    "complete": "vollständig",
    "incomplete": "unvollständig",
    "not_calculable": "nicht berechenbar",
}


@dataclass(frozen=True, slots=True)
class ShareRow:
    """A share in % with one place and the value of its bar (a point, 0 to 100; empty if the
    run does not define the share)."""

    label: str
    value: str
    bar: str


@dataclass(frozen=True, slots=True)
class Scope3Tile:
    run_id: uuid.UUID
    run_year: int
    cutoff: dt.datetime
    total_t: str
    shares: tuple[ShareRow, ...]
    uncaptured: str
    procurement_note: str
    report_text: str
    comparison: tuple[tuple[str, str], ...]
    hotspots: tuple[HotspotTable, ...]
    scope3: bool = True  # runs/_comparison.html then says "derselben Teile"


@dataclass(frozen=True, slots=True)
class ProductRow:
    product_id: uuid.UUID
    product_no: str
    name: str
    run_id: uuid.UUID | None
    cutoff: dt.datetime | None
    pcf: str
    label: str
    status: str
    pds: str
    sd_share: str
    delta_rel: str


@dataclass(frozen=True, slots=True)
class Dashboard:
    scope3: Scope3Tile | None
    products: tuple[ProductRow, ...]
    may_start_scope3: bool
    may_start_product: bool


def percent(value: Decimal | None) -> str:
    """05 11.5: percent with one place; a dash where the run does not define the value."""
    return PLACEHOLDER if value is None else f"{display_number(value, 1)} %"


def share_row(label: str, value: Decimal | None) -> ShareRow:
    """05 11.5: percent with one place; the bar takes the same rounded value with a point."""
    bar = "" if value is None else format(quantize(value, 1), "f")
    return ShareRow(label, percent(value), bar)


def report_text(est: str) -> str:
    """The fixed report text of 05 9 with EST_share_s3 (one place, 03 K.3 Nr. 4) as formatted by
    the caller: display form on the page, export normal form in the file (05 11.5)."""
    return REPORT_TEXT.format(est=est)


def _shares(values: Scope3Values) -> tuple[ShareRow, ...]:
    """05 8.9: the supplier data share always with its split and next to PDS (05 8.2, 8.3)."""
    return (
        share_row("Anteil Lieferantendaten (ohne Zeilen-Rückfälle)", values.sd_share),
        share_row("davon Lieferanten-PCF", values.share_pcf),
        share_row(
            "davon Lieferant Standort (Scope 1, Scope 2, Energie-Vorkette)", values.share_site
        ),
        share_row("davon Einsatzstoffe aus Lieferanten-Mengen", values.share_inputs),
        share_row("Schätzanteil (nur Materialherstellung)", values.est_share),
        share_row("Primärdatenanteil (PACT)", values.pds_percent),
        share_row(
            "Primärdatenanteil einschließlich Standortdaten der Lieferanten",
            values.pds_sites_percent,
        ),
        share_row("Abdeckung der erfassten Kaufteile nach Anzahl", values.subset_coverage_parts),
        share_row(
            "Abdeckung der erfassten Kaufteile nach Einkaufswert", values.subset_coverage_value
        ),
    ) + (
        ()
        if values.procurement_coverage is None
        else (share_row(PROCUREMENT_LABEL, values.procurement_coverage),)
    )


def _scope3_tile(
    values: Scope3Values,
    comparison: Comparison | None,
    groups: Mapping[str, tuple[HotspotGroup, ...]],
    names: Mapping[str, str],
) -> Scope3Tile:
    total = values.scope3_cat1_kg
    tables = (
        ()
        if total is None
        else (
            hotspot_table(groups[d], d, total, values.hotspot_n, names) for d in SCOPE3_DIMENSIONS
        )
    )
    return Scope3Tile(
        run_id=values.run_id,
        run_year=values.run_year,
        cutoff=values.cutoff,
        total_t=f"{display_number(values.scope3_cat1_t, 3) or PLACEHOLDER} t CO2e",
        shares=_shares(values),
        uncaptured=f"{display_number(values.uncaptured_value_eur, 2)} EUR",
        procurement_note=(
            NO_PROCUREMENT_TOTAL
            if values.procurement_coverage is None
            else PROCUREMENT_NOTE.format(year=values.run_year)
        ),
        report_text=report_text(display_number(values.est_share, 1) or PLACEHOLDER),
        comparison=() if comparison is None else comparison_rows(comparison, SCOPE3_SUBJECT),
        hotspots=tuple(table for table in tables if table is not None),
    )


def _product_row(
    product_id: uuid.UUID, product_no: str, name: str, found: ProductValues | None
) -> ProductRow:
    if found is None:
        return ProductRow(product_id, product_no, name, None, None, *(PLACEHOLDER,) * 6)
    comparison = found.comparison
    return ProductRow(
        product_id=product_id,
        product_no=product_no,
        name=name,
        run_id=found.run_id,
        cutoff=found.cutoff,
        pcf=display_number(found.pcf, 2) or PLACEHOLDER,
        label=found.label or PLACEHOLDER,
        status=PRODUCT_STATUS[found.status],
        pds=percent(found.pds_percent),
        sd_share=percent(found.sd_share),
        delta_rel=percent(None if comparison is None else comparison.delta_rel),
    )


def dashboard(actor: Actor) -> Dashboard:
    """03 J.1 for RZ-87: the Scope 3 tile (None without a completed Scope 3 run) and one row per
    live product (empty values without a completed product run); one acting_as for all runs."""
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        run_id = latest_completed("scope3")
        values = None if run_id is None else scope3_result(run_id)
        comparison = None if values is None else run_comparison(values.run_id)
        groups = {
            dimension: () if values is None else hotspot_groups(values.run_id, dimension)
            for dimension in SCOPE3_DIMENSIONS
        }
        products = product_list()
        results = latest_product_results()
    tile = (
        None if values is None else _scope3_tile(values, comparison, groups, supplier_names(actor))
    )
    rows = tuple(
        _product_row(p.product_id, p.product_no, p.name, results.get(p.product_id))
        for p in products
    )
    return Dashboard(tile, rows, can(actor, SCOPE3_ROW), can(actor, START_ROW))
