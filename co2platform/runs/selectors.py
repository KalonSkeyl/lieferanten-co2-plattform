"""The run page (03 I.3, I.5; RZ-87): status, PCF and the reasons a product or a position could
not use data (Plan P09a); primary data share, comparison of 05 6.5, hotspots of 05 8.7 and the
positions from the stored rows (Plan P09b). Barrier-free tables, no charts (charts are P10)."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from typing import Any, Final

from django.utils import timezone

from co2platform.accounts.policy import authorize, can
from co2platform.accounts.selectors import list_organizations
from co2platform.calc.indicators import shown_hotspots
from co2platform.calc.numbers import CALC_CONTEXT, HUNDRED, PERCENT_SCALE, div, quantize
from co2platform.calc.selection import period_end
from co2platform.calc.types import AdditionalKind, AdditionalResult, HotspotGroup, ProductRunInput
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import TEXTS, NotFound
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
from co2platform.runs.results import PRODUCT_DIMENSIONS, SCOPE3_DIMENSIONS
from co2platform.runs.services import SCOPE3_ROW, VIEW_ROW, RunStatus, run_status
from co2platform.runs.snapshot import load

STATUS_TEXTS: Final = {
    "running": "läuft",
    "completed": "abgeschlossen",
    "failed": "fehlgeschlagen: {reason}",
    "interrupted": "unterbrochen",
}
# 03 CT-I; CALC_RUNNING has the text of the 409 (03 GR-06).
FAILURE_TEXTS: Final = {
    "RUN_INVALID_INPUT": (
        "Berechnung abgebrochen: ungültige Eingabe{detail}. Korrigieren Sie die genannte Angabe."
    ),
    "RUN_FACTOR_SET_MISSING": "Der gewählte Faktorsatz existiert nicht.",
    "RUN_TIMEOUT": "Berechnung abgebrochen: Die Rechenzeit von {budget} s wurde überschritten.",
    "CALC_RUNNING": TEXTS["CALC_RUNNING"],
    "RUN_INTERRUPTED": "Berechnung unterbrochen; es liegt kein Ergebnis vor. Berechnen Sie neu.",
}
PRODUCT_TIMEOUT_HINT: Final = " Berechnen Sie die Produkte einzeln."
PLACEHOLDER: Final = "–"  # noqa: RUF001 (en dash for a value that does not exist, never None)
# 03 I.5 head.
PRODUCT_TEXTS: Final = {
    "complete": "vollständig",
    "incomplete": "unvollständig – {n} Positionen nicht berechenbar",  # noqa: RUF001 (03 I.5)
    "not_calculable": "nicht berechenbar: {reason}",
}

_GERMAN: Final = str.maketrans(",.", ".,")
# 03 I.5 Nr. 6 (data_origin in German) and 05 8.7 (letters of the boundary).
ORIGIN_TEXTS: Final = {
    "supplier_pcf": "Lieferanten-PCF",
    "supplier_hybrid": "Lieferantenangaben",
    "secondary_average": "Durchschnittswert",
    "not_calculable": "nicht berechenbar",
}
BOUNDARY_LETTERS: Final = {
    "cradle_to_gate": "C",
    "material_plus_supplier_site": "S",
    "material_only": "M",
}
DIMENSION_TEXTS: Final = {
    "position": "Position",
    "part": "Teil",
    "supplier": "Lieferant",
    "material": "Material",
}
NO_SUPPLIER: Final = "ohne Lieferant"
# JSON columns of a position row that no page shows; the reasons of a product page need
# `candidates`, a Scope 3 page has no reasons (P09b review K86-08, no paging of positions).
UNSHOWN_COLUMNS: Final = ("components", "details")
# The run list (03 I.3 Laufliste, Plan P09b D11): newest first, at most RUN_LIST_MAX runs.
RUN_LIST_MAX: Final = 50
SCOPE3_SUBJECT: Final = "Scope 3 Kategorie 1"
# 05 9.2 supplier_data_status in German.
DATA_STATUS_TEXTS: Final = {"complete": "vollständig", "partial": "teilweise", "none": "keine"}
# 03 I.5 Nr. 4 with the labels of 05 8.9.
COMPARISON_LABELS: Final = (
    ("v", "nur Durchschnittswerte (Materialgrenze)"),
    ("f", "zusätzlich erfasst: Fertigung beim Lieferanten (im Durchschnittswert nicht enthalten)"),
    ("p", "PCF"),
    ("delta", "Differenz zum Durchschnittswert"),
    ("delta_pcf", "davon Positionen mit Lieferanten-PCF"),
    ("delta_hybrid", "davon Positionen mit Standortwerten und Einsatzliste"),
)


@dataclass(frozen=True, slots=True)
class Comparison:
    """05 6.5 of a run: V, F, P, delta = P - F - V with its split by origin, delta_rel in %."""

    v: Decimal
    f: Decimal
    p: Decimal
    delta: Decimal
    delta_pcf: Decimal
    delta_hybrid: Decimal
    delta_rel: Decimal | None


@dataclass(frozen=True, slots=True)
class HotspotRow:
    key: str
    value: str
    share: str
    cum: str
    pareto80: str
    boundary: str


@dataclass(frozen=True, slots=True)
class HotspotTable:
    dimension: str
    rows: tuple[HotspotRow, ...]


@dataclass(frozen=True, slots=True)
class PositionRow:
    path: str
    part_no: str
    quantity: str
    supplier: str
    origin: str
    boundary: str
    value: str
    average: str
    main_code: str
    detail_codes: str


@dataclass(frozen=True, slots=True)
class RankRow:
    rank: int
    supplier: str
    value: str
    share: str
    status: str
    parts: str


@dataclass(frozen=True, slots=True)
class Scope3Figures:
    """The figures of a Scope 3 run without a place in the product page (05 9.1, 9.2)."""

    total: str
    value_total: str
    uncaptured: str
    ranks: tuple[RankRow, ...]


@dataclass(frozen=True, slots=True)
class Scope3Values:
    """The Scope 3 result of a run as raw values with B, cutoff and factor set of the head
    (P09b review R9b-04; the reader of the dashboard and the report export, P10). A figure the
    run does not define is None."""

    run_id: uuid.UUID
    run_year: int
    cutoff: dt.datetime
    factor_set_version_id: uuid.UUID
    scope3_cat1_kg: Decimal | None
    scope3_cat1_t: Decimal | None
    v_total_eur: Decimal
    uncaptured_value_eur: Decimal
    subset_coverage_parts: Decimal | None
    subset_coverage_value: Decimal | None
    subset_complete: bool | None
    procurement_coverage: Decimal | None
    sd_share: Decimal | None
    share_pcf: Decimal | None
    share_site: Decimal | None
    share_inputs: Decimal | None
    est_share: Decimal | None
    pds_percent: Decimal | None
    pds_sites_percent: Decimal | None
    dqr_technological: Decimal | None
    dqr_geographical: Decimal | None
    dqr_temporal: Decimal | None
    older_data_share: Decimal | None
    data_year_min: int | None
    data_year_max: int | None
    input_lines_total: int | None
    input_lines_prefill_unchanged: int | None
    hotspot_n: int
    top_supplier_n: int
    top_n_value_share: Decimal | None
    top_n_complete: int
    value_share_supplier_data: Decimal | None
    factor_set_id: str
    factor_set_version: int
    secondary_sources: tuple[tuple[str, str], ...]
    data_years_unknown: bool
    ipcc_bases: tuple[str, ...]
    gwp_unknown_share: Decimal | None
    warning_counts: tuple[tuple[str, int], ...]
    customer_supplied_double_kg: Decimal | None
    uncaptured_by_code: tuple[tuple[str, int, Decimal], ...]


@dataclass(frozen=True, slots=True)
class RankValues:
    """One supplier of the ranking of a Scope 3 run as raw values (05 9.2, REQ-046)."""

    rank: int
    supplier_org_id: uuid.UUID
    value_eur: Decimal
    share_value: Decimal | None
    cum_share_value: Decimal | None
    value_covered: Decimal
    supplier_data_status: str
    parts_supplier_data: int
    parts_total: int


@dataclass(frozen=True, slots=True)
class ProductValues:
    """The product result of a run as raw values with B, cutoff, factor set and product of the
    head (P09b review R9b-04). A figure the run does not define is None."""

    run_id: uuid.UUID
    product_id: uuid.UUID
    run_year: int
    cutoff: dt.datetime
    factor_set_version_id: uuid.UUID
    status: str
    label: str | None
    pcf: Decimal | None
    pcf_supplier_pcf: Decimal | None
    pcf_supplier_site: Decimal | None
    pcf_supplier_inputs: Decimal | None
    pcf_line_fallback: Decimal | None
    pcf_estimated: Decimal | None
    pcf_additional: Decimal | None
    sd_share: Decimal | None
    share_pcf: Decimal | None
    share_site: Decimal | None
    share_inputs: Decimal | None
    est_share: Decimal | None
    add_share: Decimal | None
    pds_percent: Decimal | None
    pds_sites_percent: Decimal | None
    dqr_technological: Decimal | None
    dqr_geographical: Decimal | None
    dqr_temporal: Decimal | None
    product_mass: Decimal | None
    input_lines_total: int | None
    input_lines_prefill_unchanged: int | None
    comparison: Comparison | None


@dataclass(frozen=True, slots=True)
class RunListRow:
    run_id: uuid.UUID
    started: dt.datetime
    subject: str
    run_year: int
    triggered_by: str
    status: str


@dataclass(frozen=True, slots=True)
class RunList:
    rows: tuple[RunListRow, ...]
    truncated: bool
    may_start_scope3: bool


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
    pds: str = PLACEHOLDER
    pds_sites: str = PLACEHOLDER
    sd_share: str = PLACEHOLDER
    sd_pcf: str = PLACEHOLDER
    sd_site: str = PLACEHOLDER
    sd_inputs: str = PLACEHOLDER
    prefill_note: str | None = None
    comparison: tuple[tuple[str, str], ...] = ()
    hotspots: tuple[HotspotTable, ...] = ()
    positions: tuple[PositionRow, ...] = ()
    scope3: Scope3Figures | None = None


def _number(value: Decimal | None, scale: int) -> str | None:
    """Display rounding with decimal comma and a point between thousands (05 11.5, 03 GR-02;
    03 I.5: two places for the PCF)."""
    if value is None:
        return None
    return format(quantize(value, scale), ",f").translate(_GERMAN)


def display_number(value: Decimal | None, scale: int) -> str | None:
    """The display rounding of 05 11.5 for the pages of reporting (Plan P10a)."""
    return _number(value, scale)


def _percent(value: Decimal | None) -> str:
    """Percent with one place (03 I.5 Nr. 2, 05 11.5); a dash where 05 leaves it undefined."""
    return PLACEHOLDER if value is None else f"{_number(value, 1)} %"


def _kg(value: Decimal | None) -> str:
    """kg CO2e with two places (05 11.5); a dash for a value that does not exist."""
    return PLACEHOLDER if value is None else str(_number(value, 2))


def _prefill_note(metrics: Mapping[str, Any]) -> str | None:
    """05 8.9: "{k} von {n} Einsatzzeilen ..." under the supplier data share, only at k > 0."""
    unchanged = metrics.get("input_lines_prefill_unchanged")
    if not unchanged:
        return None
    return (
        f"{unchanged} von {metrics['input_lines_total']} Einsatzzeilen der Lieferantenangaben"
        " sind unverändert bestätigte Vorbelegungen"
    )


def _failure(
    code: str | None, detail: str | None, budget: int, *, product: bool = True
) -> str | None:
    """The text of an abort; the advice to calculate the products one by one fits a product run
    only (a Scope 3 run has no single product to split)."""
    if code is None:
        return None
    text = FAILURE_TEXTS[code].format(detail=f" ({detail})" if detail else "", budget=budget)
    return text + PRODUCT_TIMEOUT_HINT if code == "RUN_TIMEOUT" and product else text


def _row_reasons(positions: Sequence[PositionResult]) -> list[str]:
    """Not calculable positions and not usable datasets of the stored position rows (P09b)."""
    found: list[str] = []
    for position in positions:
        where = f"Position {position.path} ({position.part.part_no})"
        if position.data_origin == "not_calculable":
            found.append(f"{where}: {position.main_code}")
        for unusable in position.candidates:
            if "reasons" not in unusable:
                continue
            codes = ", ".join(r["code"] for r in unusable["reasons"]) or unusable["code"]
            found.append(f"{where}, Datensatz {unusable['dataset_id']} nicht nutzbar: {codes}")
    return found


def reasons(result: ProductResult, positions: Sequence[PositionResult] = ()) -> tuple[str, ...]:
    """Product codes with path, not calculable positions and not usable datasets as codes; a
    run of P09a keeps them in metrics["positions"] (Plan P09a D6, P09a review rule 5)."""
    found = [
        f"{code}{f' ({result.detail})' if result.detail else ''}" for code in result.main_codes
    ]
    if "positions" not in result.metrics:
        return tuple(found + _row_reasons(positions))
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


def comparison_rows(values: Comparison, total: str = "PCF") -> tuple[tuple[str, str], ...]:
    """The labelled values of 03 I.5 Nr. 4; delta_rel after the difference. P is called `total`
    (the PCF of a product, the sum of a Scope 3 run)."""
    rows = [
        (total if name == "p" else label, _kg(getattr(values, name)))
        for name, label in COMPARISON_LABELS
    ]
    rows.insert(4, ("Differenz zum Durchschnittswert in %", _percent(values.delta_rel)))
    return tuple(rows)


def run_comparison(run_id: uuid.UUID) -> Comparison | None:
    """05 6.5 per run from the stored positions (Plan P09b D8): V = sum V_k, F = sum F_k,
    P = sum E_k over the calculable positions, delta = P - F - V, split by data origin;
    delta_rel = DIV_4(100 x delta, V). None without a calculable position. A product run has a
    result row and gives `product_comparison` of it, as the page does, so that additional
    components count the same everywhere (P09b review R9b-01). Inside acting_as."""
    result = ProductResult.objects.filter(run_id=run_id).first()
    if result is not None:
        return product_comparison(result)
    rows = list(
        PositionResult.objects.filter(run_id=run_id)
        .exclude(data_origin="not_calculable")
        .values_list("data_origin", "e_k", "f_k", "v_k")
    )
    return comparison_of(rows)


def comparison_of(
    rows: Sequence[tuple[str, Decimal, Decimal | None, Decimal | None]],
) -> Comparison | None:
    """05 6.5 over (data_origin, E_k, F_k, V_k) of the calculable positions."""
    if not rows:
        return None
    with localcontext(CALC_CONTEXT):
        v = sum((row[3] or Decimal(0) for row in rows), Decimal(0))
        f = sum((row[2] or Decimal(0) for row in rows), Decimal(0))
        p = sum((row[1] for row in rows), Decimal(0))

        def delta_of(origin: str) -> Decimal:
            return sum(
                (
                    e - (fk or Decimal(0)) - (vk or Decimal(0))
                    for o, e, fk, vk in rows
                    if o == origin
                ),
                Decimal(0),
            )

        delta = p - f - v
        return Comparison(
            v=v,
            f=f,
            p=p,
            delta=delta,
            delta_pcf=delta_of("supplier_pcf"),
            delta_hybrid=delta_of("supplier_hybrid"),
            delta_rel=None if v == 0 else div(HUNDRED * delta, v, PERCENT_SCALE),
        )


def _metric(metrics: Mapping[str, Any], name: str) -> Decimal:
    return Decimal(metrics[name])


def _metric_percent(metrics: Mapping[str, Any], name: str) -> str:
    """A stored share of the metrics as percent; a dash if the run has none (PCF not positive)."""
    value = metrics.get(name)
    return PLACEHOLDER if value is None else _percent(Decimal(value))


def product_comparison(result: ProductResult) -> Comparison | None:
    """05 6.5 of a product run as calc stored it in metrics; None if the product has no PCF."""
    if result.pcf is None or "delta" not in result.metrics:
        return None
    metrics = result.metrics
    rel = metrics["delta_rel"]
    return Comparison(
        v=_metric(metrics, "compare_value"),
        f=_metric(metrics, "site_value"),
        p=result.pcf,
        delta=_metric(metrics, "delta"),
        delta_pcf=_metric(metrics, "delta_pcf"),
        delta_hybrid=_metric(metrics, "delta_hybrid"),
        delta_rel=None if rel is None else Decimal(rel),
    )


def _optional(value: Any) -> Decimal | None:
    return None if value is None else Decimal(value)


def _count(value: Any) -> int | None:
    return None if value is None else int(value)


def scope3_result(run_id: uuid.UUID) -> Scope3Values | None:
    """The Scope 3 result of a run as raw values; None for a run without one (a product run, a
    failed or an unknown run). Inside acting_as."""
    row = (
        Scope3Result.objects.filter(run_id=run_id)
        .select_related("run__factor_set_version__factor_set_ref")
        .first()
    )
    if row is None:
        return None
    report = row.report
    version = row.run.factor_set_version
    return Scope3Values(
        run_id=run_id,
        run_year=row.run.run_year,
        cutoff=row.run.cutoff,
        factor_set_version_id=row.run.factor_set_version_id,
        scope3_cat1_kg=row.scope3_cat1_kg,
        scope3_cat1_t=_optional(report.get("t")),
        v_total_eur=row.v_total_eur,
        uncaptured_value_eur=row.uncaptured_value_eur,
        subset_coverage_parts=row.subset_coverage_parts,
        subset_coverage_value=row.subset_coverage_value,
        subset_complete=row.subset_complete,
        procurement_coverage=row.procurement_coverage,
        sd_share=row.sd_share,
        share_pcf=_optional(report.get("share_pcf")),
        share_site=_optional(report.get("share_site")),
        share_inputs=_optional(report.get("share_inputs")),
        est_share=row.est_share,
        pds_percent=row.pds_percent,
        pds_sites_percent=row.pds_sites_percent,
        dqr_technological=row.dqr_technological,
        dqr_geographical=row.dqr_geographical,
        dqr_temporal=row.dqr_temporal,
        older_data_share=row.older_data_share,
        data_year_min=row.data_year_min,
        data_year_max=row.data_year_max,
        input_lines_total=_count(report.get("input_lines_total")),
        input_lines_prefill_unchanged=_count(report.get("input_lines_prefill_unchanged")),
        hotspot_n=row.run.hotspot_n,
        top_supplier_n=row.run.top_supplier_n,
        top_n_value_share=row.top_n_value_share,
        top_n_complete=row.top_n_complete,
        value_share_supplier_data=row.value_share_supplier_data,
        factor_set_id=version.factor_set_ref.factor_set_id,
        factor_set_version=version.version,
        secondary_sources=tuple((s, d) for s, d in report.get("secondary_sources", [])),
        data_years_unknown=bool(report.get("data_years_unknown")),
        ipcc_bases=tuple(report.get("ipcc_bases", [])),
        gwp_unknown_share=_optional(report.get("gwp_unknown_share")),
        warning_counts=tuple((c, int(n)) for c, n in report.get("warning_counts", [])),
        customer_supplied_double_kg=_optional(report.get("customer_supplied_double_kg")),
        uncaptured_by_code=tuple(
            (c, int(n), Decimal(v)) for c, n, v in report.get("uncaptured_by_code", [])
        ),
    )


def supplier_ranks(run_id: uuid.UUID, limit: int) -> tuple[RankValues, ...]:
    """The first `limit` suppliers of the ranking of a Scope 3 run by rank (05 9.2; the target
    tracking of reporting reads the Top-n with n = top_supplier_n of the run, Plan P10a). Inside
    acting_as."""
    rows = SupplierRank.objects.filter(run_id=run_id, rank__lte=limit).order_by("rank")
    return tuple(
        RankValues(
            rank=row.rank,
            supplier_org_id=row.supplier_org_id,
            value_eur=row.value_eur,
            share_value=row.share_value,
            cum_share_value=row.cum_share_value,
            value_covered=row.value_covered,
            supplier_data_status=row.supplier_data_status,
            parts_supplier_data=row.parts_supplier_data,
            parts_total=row.parts_total,
        )
        for row in rows
    )


def product_result(run_id: uuid.UUID) -> ProductValues | None:
    """The product result of a run as raw values; None for a run without one (a Scope 3 run, a
    failed or an unknown run). A result of status not_calculable has no figures. Inside
    acting_as."""
    row = ProductResult.objects.filter(run_id=run_id).select_related("run").first()
    return None if row is None else _product_values(row)


def latest_product_results() -> dict[uuid.UUID, ProductValues]:
    """Per product the result of its last completed product run, in one query (03 J.1: the
    dashboard reads stored runs only; 06 6.5: only runs with `completed`). Inside acting_as."""
    latest = (
        Run.objects.filter(
            run_type="product",
            pk__in=RunEvent.objects.filter(kind="completed").values("run_id"),
        )
        .order_by("product_id", "-created_at", "-id")
        .distinct("product_id")
        .values("pk")
    )
    rows = ProductResult.objects.filter(run_id__in=latest).select_related("run")
    return {row.product_id: _product_values(row) for row in rows}


def _product_values(row: ProductResult) -> ProductValues:
    metrics = row.metrics
    return ProductValues(
        run_id=row.run_id,
        product_id=row.product_id,
        run_year=row.run.run_year,
        cutoff=row.run.cutoff,
        factor_set_version_id=row.run.factor_set_version_id,
        status=row.status,
        label=row.label,
        pcf=row.pcf,
        pcf_supplier_pcf=row.pcf_supplier_pcf,
        pcf_supplier_site=row.pcf_supplier_site,
        pcf_supplier_inputs=row.pcf_supplier_inputs,
        pcf_line_fallback=row.pcf_line_fallback,
        pcf_estimated=row.pcf_estimated,
        pcf_additional=row.pcf_additional,
        sd_share=row.sd_share,
        share_pcf=_optional(metrics.get("share_pcf")),
        share_site=_optional(metrics.get("share_site")),
        share_inputs=_optional(metrics.get("share_inputs")),
        est_share=row.est_share,
        add_share=row.add_share,
        pds_percent=row.pds_percent,
        pds_sites_percent=row.pds_sites_percent,
        dqr_technological=row.dqr_technological,
        dqr_geographical=row.dqr_geographical,
        dqr_temporal=row.dqr_temporal,
        product_mass=row.product_mass,
        input_lines_total=_count(metrics.get("input_lines_total")),
        input_lines_prefill_unchanged=_count(metrics.get("input_lines_prefill_unchanged")),
        comparison=product_comparison(row),
    )


def _group_key(dimension: str, key: str, names: Mapping[str, str]) -> str:
    if dimension != "supplier" or key.startswith("ADD:"):
        return key
    return NO_SUPPLIER if key == "NO_SUPPLIER" else names.get(key, key)


def groups_of(rows: Sequence[Hotspot], dimension: str) -> tuple[HotspotGroup, ...]:
    """The stored rows of one dimension as the groups of the calculation core, in rank order."""
    return tuple(
        HotspotGroup(
            key=row.group_key,
            emissions=row.e,
            share=row.share,
            cum=row.cum,
            pareto80=row.pareto80,
            boundaries=row.boundary,
        )
        for row in sorted(rows, key=lambda row: row.rank)
        if row.dimension == dimension
    )


def hotspot_groups(run_id: uuid.UUID, dimension: str) -> tuple[HotspotGroup, ...]:
    """The whole stored hotspot list of one dimension of a run in rank order, as raw values
    (05 8.7; the reader of the report export, P10). Inside acting_as."""
    return groups_of(list(Hotspot.objects.filter(run_id=run_id, dimension=dimension)), dimension)


def hotspot_tables(
    rows: Sequence[Hotspot],
    total: Decimal,
    n: int,
    dimensions: Sequence[str],
    names: Mapping[str, str],
) -> tuple[HotspotTable, ...]:
    """05 8.7 display: the first n groups per dimension and the REST row "Übrige (k)" of
    calc.indicators.shown_hotspots (P04 review rule 2); `total` is the PCF or the Scope 3 sum.
    A dimension without stored rows is left out (a run of P09a has none)."""
    tables = (
        hotspot_table(groups_of(rows, dimension), dimension, total, n, names)
        for dimension in dimensions
    )
    return tuple(table for table in tables if table is not None)


def hotspot_table(
    groups: tuple[HotspotGroup, ...],
    dimension: str,
    total: Decimal,
    n: int,
    names: Mapping[str, str],
) -> HotspotTable | None:
    """One dimension of 05 8.7 for display (first n groups and the REST row); None without a
    group. The dashboard of reporting reads the groups with hotspot_groups (Plan P10a)."""
    if not groups:
        return None
    with localcontext(CALC_CONTEXT):
        shown = shown_hotspots(groups, total, n)
    rest = len(groups) - n
    return HotspotTable(
        DIMENSION_TEXTS[dimension],
        tuple(
            HotspotRow(
                key=f"Übrige ({rest})"
                if group.key == "REST"
                else _group_key(dimension, group.key, names),
                value=_kg(group.emissions),
                share=_percent(group.share),
                cum=_percent(group.cum),
                pareto80=PLACEHOLDER
                if group.pareto80 is None
                else ("ja" if group.pareto80 else "nein"),
                boundary=group.boundaries,
            )
            for group in shown
        ),
    )


def position_rows(
    positions: Sequence[PositionResult], names: Mapping[str, str]
) -> tuple[PositionRow, ...]:
    """03 I.5 Nr. 6: path, part, quantity, supplier, origin, boundary, E_k and V_k, codes."""
    return tuple(
        PositionRow(
            path=p.path,
            part_no=p.part.part_no,
            quantity=PLACEHOLDER if p.q_k is None else f"{_number(p.q_k, 3)} {p.unit}",
            supplier=PLACEHOLDER
            if p.supplier_org_id is None
            else names.get(str(p.supplier_org_id), str(p.supplier_org_id)),
            origin=ORIGIN_TEXTS[p.data_origin],
            boundary=BOUNDARY_LETTERS.get(p.boundary or "", PLACEHOLDER),
            value=_kg(p.e_k),
            average=_kg(p.v_k),
            main_code=p.main_code,
            detail_codes=", ".join(p.detail_codes),
        )
        for p in positions
    )


def scope3_page(
    page: RunPage,
    result: Scope3Result,
    ranks: Sequence[SupplierRank],
    positions: Sequence[PositionResult],
    hotspots: Sequence[Hotspot],
    *,
    hotspot_n: int,
    names: Mapping[str, str],
) -> RunPage:
    """03 I.2 "Scope 3 berechnen" (Plan P09b D11): the sum of 05 9.1, the shares of 05 9.3, the
    comparison of 05 6.5 over the parts of P_B, hotspots by part, supplier and material, the
    ranking of 05 9.2 and one row per part. The value in t for the report is P10."""
    total = result.scope3_cat1_kg
    comparison = comparison_of(
        [
            (p.data_origin, p.e_k, p.f_k, p.v_k)
            for p in positions
            if p.data_origin != "not_calculable"
        ]
    )
    return replace(
        page,
        est_share=_percent(result.est_share),
        pds=_percent(result.pds_percent),
        pds_sites=_percent(result.pds_sites_percent),
        sd_share=_percent(result.sd_share),
        sd_pcf=_metric_percent(result.report, "share_pcf"),
        sd_site=_metric_percent(result.report, "share_site"),
        sd_inputs=_metric_percent(result.report, "share_inputs"),
        prefill_note=_prefill_note(result.report),
        comparison=() if comparison is None else comparison_rows(comparison, SCOPE3_SUBJECT),
        hotspots=()
        if total is None
        else hotspot_tables(hotspots, total, hotspot_n, SCOPE3_DIMENSIONS, names),
        positions=position_rows(positions, names),
        scope3=Scope3Figures(
            total=f"{_kg(total)} kg CO2e",
            value_total=f"{_number(result.v_total_eur, 2)} EUR",
            uncaptured=f"{_number(result.uncaptured_value_eur, 2)} EUR",
            ranks=tuple(
                RankRow(
                    rank=r.rank,
                    supplier=names.get(str(r.supplier_org_id), str(r.supplier_org_id)),
                    value=str(_number(r.value_eur, 2)),
                    share=_percent(r.share_value),
                    status=DATA_STATUS_TEXTS[r.supplier_data_status],
                    parts=f"{r.parts_supplier_data} von {r.parts_total}",
                )
                for r in ranks
            ),
        ),
    )


def supplier_names(actor: Actor) -> dict[str, str]:
    """Names of the supplier organizations by their id as text (hotspot key, 04 runs_hotspot)."""
    return {str(row.id): row.name for row in list_organizations(actor).rows}


def result_page(
    page: RunPage,
    result: ProductResult,
    positions: Sequence[PositionResult] = (),
    hotspots: Sequence[Hotspot] = (),
    *,
    hotspot_n: int = 5,
    names: Mapping[str, str] | None = None,
) -> RunPage:
    """The result part of the page; the shares without a value (PCF not positive) show a dash."""
    if "positions" in result.metrics:
        nc = sum(1 for p in result.metrics["positions"] if p["main"].startswith("NC_"))
    else:
        nc = sum(1 for p in positions if p.data_origin == "not_calculable")
    reason = ", ".join(result.main_codes) + (f" {result.detail}" if result.detail else "")
    known = names or {}
    comparison = product_comparison(result)
    return replace(
        page,
        label=result.label,
        pcf=_number(result.pcf, 2),
        product_status=PRODUCT_TEXTS[result.status].format(n=nc, reason=reason),
        est_share=PLACEHOLDER if result.est_share is None else f"{_number(result.est_share, 2)} %",
        reasons=reasons(result, positions),
        pds=_percent(result.pds_percent),
        pds_sites=_percent(result.pds_sites_percent),
        sd_share=_percent(result.sd_share),
        sd_pcf=_metric_percent(result.metrics, "share_pcf"),
        sd_site=_metric_percent(result.metrics, "share_site"),
        sd_inputs=_metric_percent(result.metrics, "share_inputs"),
        prefill_note=_prefill_note(result.metrics),
        comparison=() if comparison is None else comparison_rows(comparison),
        hotspots=()
        if result.pcf is None
        else hotspot_tables(hotspots, result.pcf, hotspot_n, PRODUCT_DIMENSIONS, known),
        positions=position_rows(positions, known),
    )


def _status_text(state: RunStatus) -> str:
    if state.code == "RUN_INTERRUPTED":
        return STATUS_TEXTS["interrupted"]
    return STATUS_TEXTS[state.status].format(reason=state.code)


def _subject(run: Run) -> str:
    if run.run_type == "scope3" or run.product is None:
        return SCOPE3_SUBJECT
    return f"Produkt {run.product.product_no}"


def run_list(actor: Actor) -> RunList:
    """03 I.3 Laufliste over all runs (Plan P09b D11): newest first, at most RUN_LIST_MAX, with
    start, subject, B, trigger and the state of 05 10.4; failed runs stay visible."""
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        runs = list(
            Run.objects.select_related("product", "created_by").order_by("-created_at", "-id")[
                : RUN_LIST_MAX + 1
            ]
        )
        shown = runs[:RUN_LIST_MAX]
        events: dict[uuid.UUID, list[RunEvent]] = {run.pk: [] for run in shown}
        for event in RunEvent.objects.filter(run_id__in=list(events)):
            events[event.run_id].append(event)
    now = timezone.now()
    rows = tuple(
        RunListRow(
            run_id=run.pk,
            started=run.created_at,
            subject=_subject(run),
            run_year=run.run_year,
            triggered_by=run.created_by.email,
            status=_status_text(run_status(run, events[run.pk], now)),
        )
        for run in shown
    )
    return RunList(rows, len(runs) > RUN_LIST_MAX, can(actor, SCOPE3_ROW))


def run_page(actor: Actor, run_id: uuid.UUID) -> RunPage:
    authorize(actor, VIEW_ROW)
    with acting_as(actor):
        run = Run.objects.select_related("product").filter(pk=run_id).first()
        if run is None:
            raise NotFound()
        events = list(RunEvent.objects.filter(run=run))
        result = ProductResult.objects.filter(run=run).first()
        scope3 = Scope3Result.objects.filter(run=run).first()
        ranks = list(SupplierRank.objects.filter(run=run).order_by("rank"))
        positions = list(
            PositionResult.objects.filter(run=run)
            .select_related("part")
            .defer(*(UNSHOWN_COLUMNS if scope3 is None else (*UNSHOWN_COLUMNS, "candidates")))
            .order_by("seq")
        )
        hotspots = list(Hotspot.objects.filter(run=run).order_by("dimension", "rank"))
    state = run_status(run, events, timezone.now())
    page = RunPage(
        run_id=run.pk,
        product_no="Scope 3"
        if run.run_type == "scope3" or run.product is None
        else run.product.product_no,
        cutoff=run.cutoff,
        run_year=run.run_year,
        status=_status_text(state),
        failure=_failure(
            state.code, state.detail, run.time_budget_s, product=run.run_type == "product"
        ),
        label=None,
        pcf=None,
        product_status=None,
        est_share=None,
        reasons=(),
    )
    if scope3 is not None:
        names = supplier_names(actor)
        return scope3_page(
            page, scope3, ranks, positions, hotspots, hotspot_n=run.hotspot_n, names=names
        )
    if result is None:
        return page
    names = supplier_names(actor)
    return result_page(page, result, positions, hotspots, hotspot_n=run.hotspot_n, names=names)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportPosition:
    """A stored position as the PACT export reads it (05 13.3, 13.4, 13.6; Plan P10b)."""

    part_no: str
    mass: Decimal | None
    calculable: bool
    origin: str
    codes: tuple[str, ...]
    components: tuple[Mapping[str, Any], ...]
    site_year_version_id: uuid.UUID | None
    dataset_period: tuple[int, dt.date] | None
    material: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportOwn:
    """A calculated own manufacturing of the run (05 2.11): value, period and source."""

    emissions: Decimal
    data_year: int
    period_start: dt.date
    period_end: dt.date
    source: tuple[str, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportResult:
    """The stored product result with the metrics a PACT file needs (05 12, 13)."""

    status: str
    pcf: Decimal | None
    pcf_estimated: Decimal
    est_share: Decimal
    product_mass: Decimal | None
    pds: Decimal
    pds_sites: Decimal
    dqr: tuple[Decimal, Decimal, Decimal] | None
    uses_secondary_factors: bool
    supplier_exempted_share: Decimal | None
    processing_gap_share: Decimal | None
    processing_gap_kg: Decimal
    processing_uncovered_share: Decimal | None
    processing_uncovered_emissions: Decimal
    gwp_unknown_share: Decimal
    gwp_unknown_emissions: Decimal
    ipcc_bases: tuple[str, ...]
    secondary_sources: tuple[tuple[str, str], ...]
    own: tuple[ExportOwn, ...]
    positions: tuple[ExportPosition, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ExportRun:
    """Head, status and stored result of a run for the PACT export; result None without one."""

    run_id: uuid.UUID
    run_type: str
    status: str
    failure: str | None
    product_id: uuid.UUID | None
    run_year: int
    cutoff: dt.datetime
    result: ExportResult | None


def _zero(value: Decimal | None) -> Decimal:
    return Decimal(0) if value is None else value


def _own(stored: Sequence[Any]) -> tuple[ExportOwn, ...]:
    found = []
    for item in stored:
        added = load(AdditionalResult, item)
        z = added.component
        if z.kind is not AdditionalKind.OWN_MANUFACTURING:
            continue
        found.append(
            ExportOwn(
                emissions=added.emissions,
                data_year=z.data_year,
                period_start=z.reference_period_start or dt.date(z.data_year, 1, 1),
                period_end=period_end(z.reference_period_end, z.data_year),
                source=z.source or ("", ""),
            )
        )
    return tuple(found)


def _export_positions(run: Run) -> tuple[ExportPosition, ...]:
    """The positions with the material of the part and the period of the dataset, both from
    the run copy (I-18), not from the tables as they are now."""
    snapshot = RunSnapshot.objects.filter(run=run).first()
    copy = None if snapshot is None else load(ProductRunInput, snapshot.content)
    materials = {} if copy is None else {p.part_id: p.material for p in copy.master.parts}
    periods = (
        {}
        if copy is None
        else {
            d.dataset_id: (d.data_year, period_end(d.reference_period_end, d.data_year))
            for d in copy.master.datasets
        }
    )
    rows = PositionResult.objects.filter(run=run).select_related("part").order_by("seq")
    return tuple(
        ExportPosition(
            part_no=row.part.part_no,
            mass=row.m_k,
            calculable=row.data_origin != "not_calculable",
            origin=row.data_origin,
            codes=tuple(code for code in (row.main_code, *row.detail_codes) if code),
            components=tuple(row.components or ()),
            site_year_version_id=row.site_year_version_id,
            dataset_period=periods.get(str(row.dataset_id)) if row.dataset_id else None,
            material=materials.get(row.part.part_no),
        )
        for row in rows
    )


def _export_result(run: Run, row: ProductResult) -> ExportResult:
    metrics = row.metrics or {}
    tech, geo, temporal = row.dqr_technological, row.dqr_geographical, row.dqr_temporal
    return ExportResult(
        status=row.status,
        pcf=row.pcf,
        pcf_estimated=_zero(row.pcf_estimated),
        est_share=_zero(row.est_share),
        product_mass=row.product_mass,
        pds=_zero(row.pds_percent),
        pds_sites=_zero(row.pds_sites_percent),
        dqr=None if tech is None or geo is None or temporal is None else (tech, geo, temporal),
        uses_secondary_factors=bool(row.uses_secondary_factors),
        supplier_exempted_share=row.supplier_exempted_share,
        processing_gap_share=row.processing_gap_share,
        processing_gap_kg=_zero(row.processing_gap_kg),
        processing_uncovered_share=_optional(metrics.get("processing_uncovered_share")),
        processing_uncovered_emissions=_zero(
            _optional(metrics.get("processing_uncovered_emissions"))
        ),
        gwp_unknown_share=_zero(row.gwp_unknown_share),
        gwp_unknown_emissions=_zero(_optional(metrics.get("gwp_unknown_emissions"))),
        ipcc_bases=tuple(metrics.get("ipcc_bases") or ()),
        secondary_sources=tuple(
            (str(name), str(version)) for name, version in metrics.get("secondary_sources") or ()
        ),
        own=_own(row.additional_components or ()),
        positions=_export_positions(run),
    )


def export_run(run_id: uuid.UUID) -> ExportRun | None:
    """The run as the PACT export reads it (Plan P10b); None for an unknown run. Inside
    acting_as; the caller checks the rights."""
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return None
    state = run_status(run, list(RunEvent.objects.filter(run=run)), timezone.now())
    row = ProductResult.objects.filter(run=run).first()
    return ExportRun(
        run_id=run.pk,
        run_type=run.run_type,
        status=state.status,
        failure=state.code,
        product_id=run.product_id,
        run_year=run.run_year,
        cutoff=run.cutoff,
        result=None if row is None or state.status != "completed" else _export_result(run, row),
    )
