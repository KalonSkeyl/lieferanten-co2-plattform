"""Rows of the factor CSV (03 L.1, 05 2.9): every cell checked, then the row rules.

Only file content is read here; the comparison with stored factors (FAC_IMMUTABLE_CHANGED) is
in factors.changes.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from co2platform.factors.normalize import NotNormalizable, normalize_factor
from co2platform.platform.csvio import TEXTS as CSV_TEXTS
from co2platform.platform.csvio import CsvTable, Finding, NumberError, finding, parse_number

COLUMNS: Final = (
    "factor_id",
    "activity_key",
    "value",
    "unit_denominator",
    "original_value",
    "original_unit",
    "region",
    "factor_year",
    "valid_from",
    "valid_to",
    "source_name",
    "source_version",
    "source_dataset_id",
    "source_url",
    "licence",
    "technology_representativeness",
    "gwp_basis",
    "includes_processing",
    "includes_upstream",
    "includes_grid_losses",
)
OPTIONAL: Final = frozenset({"factor_year", "valid_to", "includes_grid_losses"})
# Keys of the CHECK constraints ef_604aa71b and ef_a2157675 (04 3.5).
ENERGY_KEYS: Final = frozenset(
    {
        "electricity_grid",
        "electricity_residual_mix",
        "natural_gas_hs",
        "heating_oil",
        "diesel",
        "lpg",
    }
)
ELECTRICITY_KEYS: Final = frozenset(
    {"electricity_grid", "electricity_residual_mix", "electricity_upstream"}
)
# Denominator per activity key (05 2.9 unit_denominator); every other key is a material (KGM).
ENERGY_UNITS: Final = {
    **dict.fromkeys(ELECTRICITY_KEYS, "KWH"),
    "natural_gas_hs": "KWH",
    "natural_gas_hs_upstream": "KWH",
    "heating_oil": "LTR",
    "heating_oil_upstream": "LTR",
    "diesel": "LTR",
    "diesel_upstream": "LTR",
    "lpg": "LTR",
    "lpg_upstream": "LTR",
}
VALUE_MAX: Final = Decimal(100_000)
ORIGINAL_MAX: Final = Decimal(10) ** 12
TEXT_LIMITS: Final = {
    "factor_id": 100,
    "original_unit": 40,
    "source_name": 200,
    "source_version": 100,
    "source_dataset_id": 200,
    "source_url": 500,
    "licence": 200,
}
UNITS: Final = ("KGM", "KWH", "LTR")
GWP: Final = ("AR4", "AR5", "AR6", "unknown")
REPRESENTATIVENESS: Final = ("3", "4", "5")
BOOLEANS: Final = {"true": True, "false": False}
ACTIVITY: Final = re.compile(r"[a-z0-9_]{1,64}")
REGION: Final = re.compile(r"[A-Z]{2}|RER|GLO")
GERMAN_DATE: Final = re.compile(r"([0-9]{2})\.([0-9]{2})\.([0-9]{4})")
DATE_MIN: Final = dt.date(1950, 1, 1)
DATE_MAX: Final = dt.date(2100, 12, 31)
TEXTS: Final[Mapping[str, str]] = {
    "FAC_GRID_LOSSES_MISSING": (
        "Zeile {n}: Geben Sie bei Stromfaktoren in includes_grid_losses \u201atrue' oder"
        " \u201afalse' an."
    ),
    "FAC_GRID_LOSSES_NOT_ALLOWED": (
        "Zeile {n}: includes_grid_losses gilt nur für Stromfaktoren. Lassen Sie die Zelle leer."
    ),
    "FAC_ENERGY_WITH_UPSTREAM": (
        "Zeile {n}: Energiefaktoren enthalten keine Vorkette. Setzen Sie includes_upstream auf"
        " \u201afalse' und laden Sie die Vorkette als eigenen Faktor."
    ),
    "FAC_LICENCE_MISSING": "Zeile {n}: Geben Sie in licence den Lizenzvermerk der Quelle an.",
    "FAC_NOT_NORMALIZED": (
        "Zeile {n}: value und unit_denominator folgen nicht aus original_value und"
        " original_unit. Der Zähler der Einheit muss kg CO2e sein; erlaubte Nenner sind t, kg,"
        " MWh, kWh, l und m³; je t, MWh und m³ wird durch 1000 geteilt."
    ),
    "FAC_UNIT_MISMATCH": (
        "Zeile {n}: Für {activity_key} gilt der Nenner {expected}, die Datei nennt {actual}."
    ),
    "FAC_URL_NOT_HTTPS": "Zeile {n}: source_url muss mit https:// beginnen.",
    "FAC_DUPLICATE_ID": "Zeile {n}: Die factor_id {factor_id} steht schon in Dateizeile {m}.",
    "FAC_IMMUTABLE_CHANGED": (
        "Zeile {n}: {attribute} weicht von der früheren Version von {factor_id} ab. Legen Sie"
        " für geänderte Grunddaten eine neue factor_id an."
    ),
}


def fac(code: str, *, line: int, column: str = "", value: str = "", **params: object) -> Finding:
    return finding(code, line=line, column=column, value=value, texts=TEXTS, **params)


# Attributes that never change for a factor_id (05 2.9) and those that make a new version.
IDENTITY: Final = (
    "activity_key",
    "unit_denominator",
    "region",
    "valid_from",
    "valid_to",
    "includes_processing",
    "includes_upstream",
    "includes_grid_losses",
)
CONTENT: Final = (
    "value",
    "original_value",
    "original_unit",
    "factor_year",
    "source_name",
    "source_version",
    "source_dataset_id",
    "source_url",
    "licence",
    "technology_representativeness",
    "gwp_basis",
)


@dataclass(frozen=True, slots=True)
class FactorRow:
    line: int
    factor_id: str
    activity_key: str
    unit_denominator: str
    region: str
    valid_from: dt.date
    valid_to: dt.date | None
    includes_processing: bool
    includes_upstream: bool
    includes_grid_losses: bool | None
    value: Decimal
    original_value: Decimal
    original_unit: str
    factor_year: int | None
    source_name: str
    source_version: str
    source_dataset_id: str
    source_url: str
    licence: str
    technology_representativeness: int
    gwp_basis: str

    def attributes(self, names: Sequence[str]) -> dict[str, object]:
        return {name: getattr(self, name) for name in names}


class _Cells:
    """Typed reading of one row; each failing cell adds one finding and returns None."""

    def __init__(self, line: int, cells: Mapping[str, str]) -> None:
        self.line = line
        self.cells = cells
        self.findings: list[Finding] = []

    def _fail(self, column: str, code: str, **params: object) -> None:
        self.findings.append(
            finding(
                code,
                line=self.line,
                column=column,
                value=self.cells[column],
                texts=CSV_TEXTS,
                **params,
            )
        )

    def _present(self, column: str) -> str | None:
        raw = self.cells[column]
        if raw:
            return raw
        if column == "licence":
            self.findings.append(
                fac("FAC_LICENCE_MISSING", line=self.line, column=column, n=self.line)
            )
        elif column not in OPTIONAL:
            self._fail(column, "VAL_REQUIRED", label=column)
        return None

    def text(self, column: str) -> str | None:
        raw = self._present(column)
        if raw is not None and len(raw) > TEXT_LIMITS[column]:
            self._fail(column, "VAL_TEXT_LENGTH", label=column, min=1, max=TEXT_LIMITS[column])
            return None
        return raw

    def url(self, column: str) -> str | None:
        raw = self.text(column)
        if raw is not None and not raw.startswith("https://"):
            self.findings.append(
                fac("FAC_URL_NOT_HTTPS", line=self.line, column=column, value=raw, n=self.line)
            )
            return None
        return raw

    def choice(self, column: str, choices: Sequence[str]) -> str | None:
        raw = self._present(column)
        if raw is not None and raw not in choices:
            self._fail(column, "VAL_ENUM", choices=", ".join(choices))
            return None
        return raw

    def pattern(self, column: str, pattern: re.Pattern[str], choices: str) -> str | None:
        raw = self._present(column)
        if raw is not None and not pattern.fullmatch(raw):
            self._fail(column, "VAL_ENUM", choices=choices)
            return None
        return raw

    def level(self, column: str) -> int | None:
        raw = self.choice(column, REPRESENTATIVENESS)
        return None if raw is None else int(raw)

    def flag(self, column: str) -> bool | None:
        raw = self.choice(column, tuple(BOOLEANS))
        return None if raw is None else BOOLEANS[raw]

    def number(self, column: str, *, scale: int | None, maximum: Decimal) -> Decimal | None:
        raw = self._present(column)
        if raw is None:
            return None
        try:
            return parse_number(raw, scale=scale, minimum=Decimal(0), maximum=maximum)
        except NumberError as error:
            shown = finding("VAL_NUMBER_FORMAT", line=self.line, column=column, value=raw)
            self.findings.append(Finding(shown.line, column, shown.value, error.code, error.text))
            return None

    def year(self, column: str) -> int | None:
        raw = self._present(column)
        if raw is None:
            return None
        if not raw.isdecimal() or not DATE_MIN.year <= int(raw) <= DATE_MAX.year:
            self._fail(column, "VAL_YEAR", label=column, min=DATE_MIN.year, max=DATE_MAX.year)
            return None
        return int(raw)

    def date(self, column: str) -> dt.date | None:
        raw = self._present(column)
        if raw is None:
            return None
        match = GERMAN_DATE.fullmatch(raw)
        try:
            day = None if match is None else dt.date(*map(int, reversed(match.groups())))
        except ValueError:
            day = None
        if day is None or not DATE_MIN <= day <= DATE_MAX:
            self._fail(column, "VAL_DATE", label=column, min="01.01.1950", max="31.12.2100")
            return None
        return day


def _row(line: int, cells: Mapping[str, str]) -> tuple[FactorRow | None, list[Finding]]:
    read = _Cells(line, cells)
    readers: dict[str, Callable[[], Any]] = {
        "factor_id": lambda: read.text("factor_id"),
        "activity_key": lambda: read.pattern("activity_key", ACTIVITY, "a-z, 0-9 und _"),
        "unit_denominator": lambda: read.choice("unit_denominator", UNITS),
        "region": lambda: read.pattern("region", REGION, "zwei Großbuchstaben, RER, GLO"),
        "valid_from": lambda: read.date("valid_from"),
        "valid_to": lambda: read.date("valid_to"),
        "includes_processing": lambda: read.flag("includes_processing"),
        "includes_upstream": lambda: read.flag("includes_upstream"),
        "includes_grid_losses": lambda: read.flag("includes_grid_losses"),
        "value": lambda: read.number("value", scale=9, maximum=VALUE_MAX),
        "original_value": lambda: read.number("original_value", scale=None, maximum=ORIGINAL_MAX),
        "original_unit": lambda: read.text("original_unit"),
        "factor_year": lambda: read.year("factor_year"),
        "source_name": lambda: read.text("source_name"),
        "source_version": lambda: read.text("source_version"),
        "source_dataset_id": lambda: read.text("source_dataset_id"),
        "source_url": lambda: read.url("source_url"),
        "licence": lambda: read.text("licence"),
        "technology_representativeness": lambda: read.level("technology_representativeness"),
        "gwp_basis": lambda: read.choice("gwp_basis", GWP),
    }
    values = {name: reader() for name, reader in readers.items()}
    if read.findings:
        return None, read.findings
    row = FactorRow(line=line, **values)
    return row, _rules(row)


def _rules(row: FactorRow) -> list[Finding]:
    n = row.line
    found: list[Finding] = []
    if row.valid_to is not None and row.valid_to <= row.valid_from:
        found.append(
            finding(
                "VAL_DATE",
                line=n,
                column="valid_to",
                value=str(row.valid_to),
                label="valid_to",
                min="valid_from",
                max="31.12.2100",
            )
        )
    electric = row.activity_key in ELECTRICITY_KEYS
    if electric and row.includes_grid_losses is None:
        found.append(fac("FAC_GRID_LOSSES_MISSING", line=n, column="includes_grid_losses", n=n))
    if not electric and row.includes_grid_losses is not None:
        found.append(fac("FAC_GRID_LOSSES_NOT_ALLOWED", line=n, column="includes_grid_losses", n=n))
    if row.activity_key in ENERGY_KEYS and row.includes_upstream:
        found.append(fac("FAC_ENERGY_WITH_UPSTREAM", line=n, column="includes_upstream", n=n))
    expected = ENERGY_UNITS.get(row.activity_key, "KGM")
    if row.unit_denominator != expected:
        found.append(
            fac(
                "FAC_UNIT_MISMATCH",
                line=n,
                column="unit_denominator",
                value=row.unit_denominator,
                n=n,
                activity_key=row.activity_key,
                expected=expected,
                actual=row.unit_denominator,
            )
        )
    try:
        normalized = normalize_factor(row.original_value, row.original_unit)
    except NotNormalizable:
        normalized = None
    if normalized is None or (normalized.value, normalized.unit) != (
        row.value,
        row.unit_denominator,
    ):
        found.append(fac("FAC_NOT_NORMALIZED", line=n, column="value", value=str(row.value), n=n))
    return found


def check_rows(table: CsvTable) -> tuple[list[FactorRow], list[Finding]]:
    """Rows without findings, and every finding; a duplicate factor_id is an error of its own."""
    rows: list[FactorRow] = []
    findings: list[Finding] = list(table.findings)
    first_line: dict[str, int] = {}
    for csv_row in table.rows:
        row, problems = _row(csv_row.line, csv_row.cells)
        findings.extend(problems)
        factor_id = csv_row.cells["factor_id"]
        if factor_id in first_line:
            findings.append(
                fac(
                    "FAC_DUPLICATE_ID",
                    line=csv_row.line,
                    column="factor_id",
                    value=factor_id,
                    n=csv_row.line,
                    factor_id=factor_id,
                    m=first_line[factor_id],
                )
            )
            continue
        first_line.setdefault(factor_id, csv_row.line)
        if row is not None and not problems:
            rows.append(row)
    return rows, findings
