"""The Scope 3 report for third parties (03 K.3, REQ-044; 05 9.3; Plan P10a): one row per figure
with the columns "Kennzahl; Wert; Einheit; Erläuterung", only from the part `report` of the last
completed Scope 3 run (never the supplier ranking or values per part, SV-17). Numbers in the
export normal form of 05 11.5 after the places of 03 K.3 (percent 1, t 3, kg 2); the page shows
the same rows with the display form of 05 11.5 (decimal comma, K87-04); the CSV of
platform.csvio protects text cells against formulas. RZ-89: the condition RUNC holds because
only a completed run is read (latest_completed; a completed run stays completed, 05 10.4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from django.utils import timezone

from co2platform.accounts.policy import authorize
from co2platform.calc.numbers import export_string as plain
from co2platform.calc.numbers import quantize
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import write_excel_csv
from co2platform.platform.errors import Conflict, NotFound
from co2platform.reporting.dashboard import (
    NO_PROCUREMENT_TOTAL,
    PROCUREMENT_LABEL,
    PROCUREMENT_NOTE,
    report_text,
)
from co2platform.reporting.exports import export_run, record_export
from co2platform.runs.selectors import PLACEHOLDER, Scope3Values, display_number, scope3_result
from co2platform.runs.services import latest_completed, reference_year

REPORT_ROW: Final = "RZ-89"
TITLE: Final = "Scope 3 Kategorie 1 – Teilmenge produktionsbezogene Kaufteile"  # noqa: RUF001
COLUMNS: Final = ("Kennzahl", "Wert", "Einheit", "Erläuterung")
UNDEFINED: Final = "nicht definiert"
NO_RUN: Final = "Für {year} gibt es keinen Scope-3-Lauf."  # 03 K.3 Nr. 2, RPT_NO_SCOPE3_RUN
RUN_CHANGED: Final = (
    "Der Bericht gehört nicht mehr zum jüngsten Scope-3-Lauf. Laden Sie die Seite neu."
)
COMPLETE: Final = {True: "ja", False: "nein", None: "nicht bestimmbar"}


@dataclass(frozen=True, slots=True)
class ReportRow:
    label: str
    value: str
    unit: str
    note: str


@dataclass(frozen=True, slots=True)
class ReportPage:
    """The report of the last completed Scope 3 run, or the text of RPT_NO_SCOPE3_RUN."""

    run_id: uuid.UUID | None
    rows: tuple[ReportRow, ...]
    blocked: str


@dataclass(frozen=True, slots=True)
class ReportFile:
    name: str
    content: bytes


@dataclass(frozen=True, slots=True)
class _Form:
    """The form of the numbers: the export normal form of 05 11.5 for the file, the display form
    (decimal comma, thousands point) for the page, as on the dashboard (K87-04)."""

    display: bool

    def number(self, value: Decimal | None, places: int) -> str:
        if value is None:
            return UNDEFINED
        if self.display:
            return display_number(value, places) or UNDEFINED
        return plain(quantize(value, places))

    def percent(self, label: str, value: Decimal | None, note: str = "") -> ReportRow:
        return ReportRow(label, self.number(value, 1), "%", note)

    def eur(self, value: Decimal) -> str:
        """An amount in a note: two places on the page, the plain value in the file."""
        return f"{display_number(value, 2)} EUR" if self.display else f"{plain(value)} EUR"


def _estimate(values: Scope3Values, f: _Form) -> str:
    """EST_share_s3 for the report text in the form of the caller, a dash where undefined."""
    return PLACEHOLDER if values.est_share is None else f.number(values.est_share, 1)


def _head(values: Scope3Values, f: _Form) -> list[ReportRow]:
    cutoff = timezone.localtime(values.cutoff).isoformat(timespec="seconds")
    return [
        ReportRow(TITLE, "", "", report_text(_estimate(values, f))),
        ReportRow("Bezugsjahr", str(values.run_year), "", ""),
        ReportRow("Stichtag", cutoff, "", ""),
        ReportRow("Lauf-ID", str(values.run_id), "", ""),
    ]


def _emissions(values: Scope3Values, f: _Form) -> list[ReportRow]:
    """05 9.3 and 8.2: the sum, the double count of customer supplied parts (not deducted,
    R15-B), the supplier data share with its split and the prefilled lines only at k > 0."""
    rows = [
        ReportRow("Emissionen", f.number(values.scope3_cat1_t, 3), "t CO2e", ""),
        ReportRow("Emissionen", f.number(values.scope3_cat1_kg, 2), "kg CO2e", ""),
        ReportRow(
            "davon doppelt gezählt aus Beistellung",
            f.number(values.customer_supplied_double_kg, 2),
            "kg CO2e",
            "nicht abgezogen",
        ),
        f.percent("Anteil Lieferantendaten (ohne Zeilen-Rückfälle)", values.sd_share),
        f.percent("davon Lieferanten-PCF", values.share_pcf),
        f.percent(
            "davon Lieferant Standort (Scope 1, Scope 2, Energie-Vorkette)", values.share_site
        ),
        f.percent("davon Einsatzstoffe aus Lieferanten-Mengen", values.share_inputs),
    ]
    k, n = values.input_lines_prefill_unchanged, values.input_lines_total
    if k:
        label = f"davon unverändert bestätigte Vorbelegungen: {k} von {n} Einsatzzeilen"
        rows.append(ReportRow(label, str(k), "Einsatzzeilen", ""))
    return rows


def _quality(values: Scope3Values, f: _Form) -> list[ReportRow]:
    """05 8.3, 8.4: PDS next to PDS_sites; DQR per indicator, temporal against 31.12.B."""
    dqr = (
        ("technologisch", values.dqr_technological),
        ("geografisch", values.dqr_geographical),
        (f"zeitlich gegen 31.12.{values.run_year}", values.dqr_temporal),
    )
    return [
        f.percent("Schätzanteil (nur Materialherstellung)", values.est_share),
        f.percent("Primärdatenanteil (PACT)", values.pds_percent),
        f.percent(
            "Primärdatenanteil einschließlich Standortdaten der Lieferanten",
            values.pds_sites_percent,
        ),
        *(ReportRow("Datenqualität (PACT)", f.number(v, 1), "", note) for note, v in dqr),
    ]


def _coverage(values: Scope3Values, f: _Form) -> list[ReportRow]:
    """05 9.1, 8.9: coverage of the captured parts and the share of all purchasing."""
    procurement = (
        f.percent(
            PROCUREMENT_LABEL,
            values.procurement_coverage,
            PROCUREMENT_NOTE.format(year=values.run_year),
        )
        if values.procurement_coverage is not None
        else ReportRow(PROCUREMENT_LABEL, NO_PROCUREMENT_TOTAL, "", NO_PROCUREMENT_TOTAL)
    )
    return [
        f.percent("Abdeckung der erfassten Kaufteile nach Anzahl", values.subset_coverage_parts),
        f.percent(
            "Abdeckung der erfassten Kaufteile nach Einkaufswert", values.subset_coverage_value
        ),
        ReportRow("alle erfassten Kaufteile berechnet", COMPLETE[values.subset_complete], "", ""),
        ReportRow(
            "Einkaufswert der nicht berechenbaren Kaufteile",
            f.number(values.uncaptured_value_eur, 2),
            "EUR",
            "",
        ),
        procurement,
    ]


def _basis(values: Scope3Values, f: _Form) -> list[ReportRow]:
    """05 9.3: data basis, warnings and the uncaptured parts per main code without part numbers
    and without values per part (AK-837)."""
    low, high = values.data_year_min, values.data_year_max
    years = UNDEFINED if low is None or high is None else f"{low} bis {high}"
    return [
        ReportRow("Faktorsatz", values.factor_set_id, "", f"Version {values.factor_set_version}"),
        *(ReportRow("Sekundärquellen", s, "", d) for s, d in values.secondary_sources),
        ReportRow(
            "Spanne der Datenjahre",
            years,
            "",
            "unbekannte Datenjahre vorhanden" if values.data_years_unknown else "",
        ),
        f.percent(
            "Emissionsanteil älterer Daten",
            values.older_data_share,
            f"Datenjahr vor {values.run_year} oder unbekannt",
        ),
        ReportRow("GWP-Basen", ", ".join(values.ipcc_bases) or "keine bekannt", "", ""),
        f.percent("Anteil mit unbekannter GWP-Basis", values.gwp_unknown_share),
        *(ReportRow(f"Warncode {c}", str(n), "Kaufteile", "") for c, n in values.warning_counts),
        *(
            ReportRow(f"nicht berechenbar: {c}", str(n), "Kaufteile", f.eur(v))
            for c, n, v in values.uncaptured_by_code
        ),
    ]


def report_rows(values: Scope3Values, *, display: bool = False) -> tuple[ReportRow, ...]:
    """03 K.3 Nr. 4 in its order; the export normal form for the file, the display form for the
    page (`display`)."""
    form = _Form(display)
    return (
        *_head(values, form),
        *_emissions(values, form),
        *_quality(values, form),
        *_coverage(values, form),
        *_basis(values, form),
    )


def _completed_values() -> Scope3Values | None:
    """Inside acting_as: the report values of the last completed Scope 3 run, None without a
    completed run or without its result; the one condition of the matrix cell RZ-89 (RUNC), for
    the page and for the creation."""
    run_id = latest_completed("scope3")
    return None if run_id is None else scope3_result(run_id)


def report_page(actor: Actor) -> ReportPage:
    """GET /operator/reports/scope3/ (AK-777: the rows of the CSV as a table)."""
    authorize(actor, REPORT_ROW)
    with acting_as(actor):
        values = _completed_values()
    if values is None:
        return ReportPage(None, (), NO_RUN.format(year=reference_year()))
    return ReportPage(values.run_id, report_rows(values, display=True), "")


def create_report(actor: Actor, run_id: uuid.UUID | None) -> uuid.UUID:
    """POST "Bericht erzeugen" for the run the page showed (`run_id` of the form): the protocol
    row with export.created; 409 RPT_NO_SCOPE3_RUN without a usable run, 409 RPT_RUN_CHANGED when
    the run of the form is no longer the current one; both before anything is written."""
    authorize(actor, REPORT_ROW)
    with acting_as(actor):
        values = _completed_values()
        if values is None:
            raise Conflict("RPT_NO_SCOPE3_RUN", text=NO_RUN.format(year=reference_year()))
        if run_id != values.run_id:
            raise Conflict("RPT_RUN_CHANGED", text=RUN_CHANGED)
        return record_export(actor, values.run_id)


def report_file(actor: Actor, export_id: uuid.UUID) -> ReportFile:
    """The file of a protocolled export, generated again from its run (04 3.9); 404 else."""
    authorize(actor, REPORT_ROW)
    with acting_as(actor):
        run_id = export_run(export_id)
        values = None if run_id is None else scope3_result(run_id)
    if values is None:
        raise NotFound()
    rows = ((r.label, r.value, r.unit, r.note) for r in report_rows(values))
    name = f"bericht_scope3_{values.run_year}_{str(values.run_id)[:8]}.csv"
    return ReportFile(name, write_excel_csv(COLUMNS, rows))
