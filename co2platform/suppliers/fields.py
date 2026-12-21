"""Field checks of the supplier entry (03 E.2 to E.7, GR-02) on plain strings.

One function per field group; the form calls them now, the CSV rows of P07b call the same ones.
Limits come from calc (05 2.6.1, 2.14, 11.7), so nothing that passes here makes a run answer
RUN_INVALID_INPUT for a limit. Each function raises FieldErrors with one text per field.
`check_draft` puts the groups together for a whole draft (K82-02), `mass_below_part` is the
material balance of 05 2.6.3 (K82-01); P08 calls both when a part is submitted. Every refusal
carries the code of its text (`FieldErrors.codes`, `Finding.code`): the form shows the text, the
CSV report of 03 GR-11 names the code as "Kennung" (Plan P07b D3).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Final

from co2platform.calc.allocation import (
    MAX_SITE_VALUE,
    Allocation,
    AllocationKey,
    AllocCode,
    allocation_codes,
    allocation_share,
)
from co2platform.calc.formulas import MAX_PER_UNIT
from co2platform.calc.formulas import mass_below_part as core_mass_below_part
from co2platform.calc.numbers import CALC_CONTEXT, exact_sum
from co2platform.calc.types import KGM
from co2platform.platform import csvio
from co2platform.platform.errors import ValidationFailed

LINES_MAX: Final = 50
RAW_MAX: Final = 200
SITE_REF_MAX: Final = 60
SCRAP_MAX: Final = Decimal(300)
COUNTRY: Final = re.compile(r"[A-Z]{2}")
PATHS: Final[Mapping[str, str]] = {
    "hybrid_site": "Wir fertigen das Teil selbst. Die Plattform rechnet aus unseren"
    " Standortangaben und dem Material.",
    "trade_goods": "Wir handeln das Teil nur und fertigen oder bearbeiten es nicht.",
}
KEYS: Final[Mapping[str, str]] = {
    AllocationKey.MASS.value: "nach Gewicht",
    AllocationKey.UNITS.value: "nach Stückzahl",
    AllocationKey.MACHINE_HOURS.value: "nach Maschinenstunden",
}
KEY_UNITS: Final[Mapping[str, str]] = {
    AllocationKey.MASS.value: "kg",
    AllocationKey.UNITS.value: "Stück",
    AllocationKey.MACHINE_HOURS.value: "Maschinenstunden",
}
TEXTS: Final[Mapping[str, str]] = {
    "VAL_REQUIRED": "Pflichtwert fehlt.",
    "VAL_POSITIVE": "Der Wert muss größer als 0 und höchstens {max} sein.",
    "VAL_TEXT_LENGTH": "{label}: Geben Sie zwischen {min} und {max} Zeichen ein.",
    "VAL_TEXT_CONTROL_CHAR": csvio.TEXTS["VAL_TEXT_CONTROL_CHAR"],
    "VAL_COUNTRY": "Geben Sie den Ländercode mit zwei Großbuchstaben ein, etwa DE.",
    "VAL_ENUM": csvio.TEXTS["VAL_ENUM"],
    "E_PATH_REQUIRED": "Wählen Sie, wie Ihnen die Angaben vorliegen.",
    "E_MATERIAL_UNKNOWN": "Wählen Sie einen Werkstoff aus der Liste.",
    "E_LINES_MISSING": "Erfassen Sie mindestens eine Werkstoff- oder Zukaufzeile.",
    "E_LINES_TOO_MANY": "Höchstens 50 Zeilen je Teil.",
    "E_SITE_DATASET_MISSING": "Für {year} fehlen Ihre Standortangaben. Erfassen Sie sie zuerst.",
    "E_MASS_BELOW_PART": (
        "Die Einsatzmassen ergeben zusammen {total} kg, das Teil wiegt {weight} kg. Der"
        " Datensatz wird so nicht verrechnet; ergänzen Sie Werkstoffzeilen."
    ),
    "ALLOC_T_NOT_POSITIVE": (
        "Gesamte Produktionsmenge, Anteil und Jahresmenge müssen größer als 0 sein."
    ),
    "ALLOC_O_EXCEEDS_T": (
        "Der Anteil eines {unit} ist größer als die gesamte Produktionsmenge ({total})."
        " Prüfen Sie Einheit und Wert."
    ),
    "ALLOC_SUM_EXCEEDS_TOTAL": (
        "Ihre Teile beanspruchen zusammen {share} % Ihrer gesamten Produktionsmenge. Mehr als"
        " 100 % ist nicht möglich. Prüfen Sie die gesamte Produktionsmenge und die Angaben je"
        " Teil."
    ),
    "ALLOC_MASS_MISMATCH": (
        "Ihre Masse weicht um mehr als 5 % vom Teilgewicht laut Ihrem Kunden ab."
    ),
}


ALLOC_FIELDS: Final[Mapping[AllocCode, str]] = {
    AllocCode.ALLOC_SUM_EXCEEDS_TOTAL: "units_per_year",
}
LINE_FORM: Final[Mapping[str, str]] = {
    "material": "material_key",
    "mass_kg_per_unit": "input_mass_kg",
}


class Errors(dict[str, str]):
    """The text per field plus the code of each text (03 GR-11 "Kennung")."""

    def __init__(self) -> None:
        super().__init__()
        self.codes: dict[str, str] = {}

    def add(self, field: str, code: str, text: str | None = None) -> None:
        self[field] = TEXTS[code] if text is None else text
        self.codes[field] = code


class FieldErrors(ValidationFailed):
    """ValidationFailed (422) whose fields also name their code; the CSV report reads `codes`."""

    def __init__(self, errors: Errors) -> None:
        super().__init__(errors)
        self.codes = dict(errors.codes)


def failed(field: str, code: str, text: str | None = None) -> FieldErrors:
    """One refused field with its code; the text of TEXTS unless given."""
    errors = Errors()
    errors.add(field, code, text)
    return FieldErrors(errors)


@dataclass(frozen=True, slots=True)
class Finding:
    """One result of `check_draft`: the step to fix it in, the form field, the text; a warning
    does not stop a submission (05 7.4 "Art"). `code` is the code of the text."""

    step: str
    field: str
    text: str
    warning: bool = False
    code: str = ""


@dataclass(frozen=True, slots=True)
class SiteValues:
    """Finished site values of 03 E.2 S2 (`site_values`) with S4; S3 answer always "no"."""

    site_ref: str
    country: str
    scope1: Decimal
    s2_location: Decimal
    allocation_key: AllocationKey
    total_output: Decimal
    scrap_allowance_percent: Decimal


def plain(value: Decimal) -> str:
    """A number as the form shows it: decimal comma, no trailing zeros (GR-02)."""
    return format(value.normalize(), "f").replace(".", ",")


def raw_errors(values: Mapping[str, str], fields: Collection[str]) -> Errors:
    """Control characters (GR-10 Nr. 10, also NUL, which jsonb refuses) and overlong raw values
    before anything is stored, even a draft."""
    errors = Errors()
    for field in fields:
        text = values.get(field, "")
        if csvio.has_control_character(text):
            errors.add(field, "VAL_TEXT_CONTROL_CHAR")
        elif len(text) > RAW_MAX:
            length = TEXTS["VAL_TEXT_LENGTH"].format(label="Eingabe", min=0, max=RAW_MAX)
            errors.add(field, "VAL_TEXT_LENGTH", length)
    return errors


def _number(
    values: Mapping[str, str],
    field: str,
    errors: Errors,
    *,
    scale: int,
    maximum: Decimal,
    positive: bool,
    required: bool = True,
) -> Decimal | None:
    text = values.get(field, "").strip()
    if field in errors:
        return None
    if not text:
        if required:
            errors.add(field, "VAL_REQUIRED")
        return None
    try:
        value = csvio.parse_number(text, scale=scale, minimum=Decimal(0), maximum=maximum)
    except csvio.NumberError as error:
        out_of_range = positive and error.code == "VAL_RANGE"
        text = TEXTS["VAL_POSITIVE"].format(max=plain(maximum)) if out_of_range else error.text
        errors.add(field, error.code, text)
        return None
    if positive and value == 0:
        errors.add(field, "VAL_RANGE", TEXTS["VAL_POSITIVE"].format(max=plain(maximum)))
        return None
    return value


def clean_site(values: Mapping[str, str]) -> SiteValues:
    """Site, country, finished site values and distribution of one site year (03 E.2)."""
    fields = ("site_ref", "country", "site_scope1", "site_scope2_location", "allocation_key")
    errors = raw_errors(values, (*fields, "total_output", "scrap_allowance_percent"))
    site_ref = values.get("site_ref", "").strip()
    if "site_ref" not in errors and not 1 <= len(site_ref) <= SITE_REF_MAX:
        text = TEXTS["VAL_TEXT_LENGTH"].format(label="Standort", min=1, max=SITE_REF_MAX)
        errors.add("site_ref", "VAL_TEXT_LENGTH", text)
    country = values.get("country", "").strip()
    if "country" not in errors and not COUNTRY.fullmatch(country):
        errors.add("country", "VAL_COUNTRY")
    scope1 = _number(values, "site_scope1", errors, scale=6, maximum=MAX_SITE_VALUE, positive=False)
    s2 = _number(
        values, "site_scope2_location", errors, scale=6, maximum=MAX_SITE_VALUE, positive=False
    )
    key_text = values.get("allocation_key", "")
    if "allocation_key" not in errors and key_text not in KEYS:
        text = TEXTS["VAL_ENUM"].format(choices=", ".join(KEYS.values()))
        errors.add("allocation_key", "VAL_ENUM", text)
    total = _number(values, "total_output", errors, scale=6, maximum=MAX_SITE_VALUE, positive=True)
    scrap = _number(
        values,
        "scrap_allowance_percent",
        errors,
        scale=1,
        maximum=SCRAP_MAX,
        positive=False,
        required=False,
    )
    if errors or scope1 is None or s2 is None or total is None:
        raise FieldErrors(errors)
    return SiteValues(
        site_ref,
        country,
        scope1,
        s2,
        AllocationKey(key_text),
        total,
        Decimal(0) if scrap is None else scrap,
    )


def clean_path(values: Mapping[str, str]) -> str:
    """Step 1 (03 E.3); P07a offers hybrid_site and trade_goods (D5)."""
    path = values.get("entry_path", "")
    if path not in PATHS:
        raise failed("entry_path", "E_PATH_REQUIRED")
    return path


def clean_share(values: Mapping[str, str], *, key: AllocationKey) -> Allocation:
    """Step 2 of hybrid_site (03 E.6): o per unit (fixed 1 for `units`) and the optional n."""
    errors = raw_errors(values, ("part_output", "units_per_year"))
    output: Decimal | None = Decimal(1)
    if key is not AllocationKey.UNITS:
        output = _number(
            values, "part_output", errors, scale=6, maximum=MAX_SITE_VALUE, positive=True
        )
    units = _number(
        values,
        "units_per_year",
        errors,
        scale=6,
        maximum=MAX_SITE_VALUE,
        positive=True,
        required=False,
    )
    if errors or output is None:
        raise FieldErrors(errors)
    return Allocation(part_output=output, units_per_year=units)


def check_share(
    allocation: Allocation,
    *,
    site: SiteValues,
    others: tuple[Allocation, ...],
    part_mass: Decimal | None,
    unit: str,
) -> tuple[str, ...]:
    """05 7.4 against the other parts of the site year: errors raise, the mass warning returns."""
    with localcontext(CALC_CONTEXT):
        codes = allocation_codes(
            allocation,
            total_output=site.total_output,
            others=others,
            key=site.allocation_key,
            part_mass=part_weight(part_mass, unit),
        )
        share = allocation_share((*others, allocation), site.total_output)
    errors = Errors()
    for code in codes:
        field = ALLOC_FIELDS.get(code, "part_output")
        if code.is_warning or field in errors:
            continue
        total = plain(site.total_output)
        text = TEXTS.get(code, code.value).format(unit=unit, total=total, share=plain(share))
        errors.add(field, code.value, text)
    if errors:
        raise FieldErrors(errors)
    return tuple(TEXTS[code] for code in codes if code.is_warning)


def clean_line(values: Mapping[str, str], *, materials: Collection[str]) -> tuple[str, Decimal]:
    """One material line of the Einsatzliste (03 E.7): catalog material and input mass."""
    errors = raw_errors(values, ("material", "mass_kg_per_unit"))
    material = values.get("material", "").strip()
    if "material" not in errors and not material:
        errors.add("material", "VAL_REQUIRED")
    elif "material" not in errors and material not in materials:
        errors.add("material", "E_MATERIAL_UNKNOWN")
    mass = _number(values, "mass_kg_per_unit", errors, scale=6, maximum=MAX_PER_UNIT, positive=True)
    if errors or mass is None:
        raise FieldErrors(errors)
    return material, mass


def line_field(line_id: int, form: str) -> str:
    """Form name of a line field (07 2.3): `line-<line_id>-material_key` and so on."""
    return f"line-{line_id}-{form}"


def line_errors(line_id: int, values: Mapping[str, str], *, materials: Collection[str]) -> Errors:
    """The errors of one line under the form field names (`line-3-material_key`)."""
    errors = Errors()
    try:
        clean_line(values, materials=materials)
    except FieldErrors as error:
        for name, text in error.violations.items():
            errors.add(line_field(line_id, LINE_FORM[name]), error.codes[name], text)
    return errors


def part_weight(part_mass: Decimal | None, base_unit: str) -> Decimal | None:
    """The weight of the part for the mass balance; a KGM part weighs exactly 1 (05 2.4)."""
    return Decimal(1) if base_unit == KGM else part_mass


def mass_below_part(masses: Iterable[Decimal], part_mass: Decimal | None, base_unit: str) -> bool:
    """05 2.6.3: without confirmations a hybrid version whose exact mass sum is below the weight
    of the part is DS_INVALID. The rule is calc's (`formulas.mass_below_part`)."""
    weight = part_weight(part_mass, base_unit)
    if weight is None:
        return False
    with localcontext(CALC_CONTEXT):
        return core_mass_below_part(masses, weight)


def check_draft(
    raw: Mapping[str, str],
    lines: Sequence[tuple[int, Mapping[str, str]]],
    *,
    site: SiteValues | None,
    year: int,
    others: tuple[Allocation, ...],
    part_mass: Decimal | None,
    base_unit: str,
    materials: Collection[str],
) -> tuple[Finding, ...]:
    """Every field group of one part draft against the current site year (K82-02): path, share
    with the I-20 sum over the other parts, each line and the material balance. Nothing is
    stored or refused here; the form shows the list, P08 refuses a submission with errors."""
    try:
        path = clean_path(raw)
    except FieldErrors as error:
        return tuple(
            Finding("path", name, text, code=error.codes[name])
            for name, text in error.violations.items()
        )
    found: list[Finding] = []
    if path == "hybrid_site":
        if site is None:
            text = TEXTS["E_SITE_DATASET_MISSING"].format(year=year)
            found.append(Finding("path", "entry_path", text, code="E_SITE_DATASET_MISSING"))
        else:
            found += _share_findings(raw, site, others, part_mass, base_unit)
    if not lines:
        missing = Finding("materials", "lines", TEXTS["E_LINES_MISSING"], code="E_LINES_MISSING")
        return (*found, missing)
    line_found = [
        Finding("materials", name, text, code=errors.codes[name])
        for line_id, values in lines
        for errors in (line_errors(line_id, values, materials=materials),)
        for name, text in errors.items()
    ]
    found += line_found
    if not line_found:
        masses = [clean_line(values, materials=materials)[1] for _, values in lines]
        weight = part_weight(part_mass, base_unit)
        if weight is not None and mass_below_part(masses, part_mass, base_unit):
            with localcontext(CALC_CONTEXT):
                total = exact_sum(masses)
            text = TEXTS["E_MASS_BELOW_PART"].format(total=plain(total), weight=plain(weight))
            found.append(Finding("materials", "lines", text, code="E_MASS_BELOW_PART"))
    return tuple(found)


def _share_findings(
    raw: Mapping[str, str],
    site: SiteValues,
    others: tuple[Allocation, ...],
    part_mass: Decimal | None,
    base_unit: str,
) -> list[Finding]:
    try:
        allocation = clean_share(raw, key=site.allocation_key)
        warnings = check_share(
            allocation, site=site, others=others, part_mass=part_mass, unit=base_unit
        )
    except FieldErrors as error:
        return [
            Finding("share", name, text, code=error.codes[name])
            for name, text in error.violations.items()
        ]
    return [
        Finding(
            "share", "part_output", text, warning=True, code=AllocCode.ALLOC_MASS_MISMATCH.value
        )
        for text in warnings
    ]
