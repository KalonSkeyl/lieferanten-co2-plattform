"""CSV template "Rechenhilfe" of 03 F.1 to F.3 (Vorlage 2) for the entry P07a builds (Plan P07b
D4): long format, one row per material line, the part values in the first row of a part.

The columns are those of the form fields of 03 E.6 and E.7 that P07a offers, plus the display
columns and "Vorbelegung geprüft"; the import (suppliers.imports) reads the same constants and
rebuilds the prefill of F.2 with `prefill_rows` to recognize a part without an entry (F.1).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from co2platform.accounts.policy import authorize
from co2platform.calc.allocation import MAX_SITE_VALUE, AllocationKey
from co2platform.platform import csvio
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict
from co2platform.suppliers.entry import draft_lines, prefill_line, request_of, site_values
from co2platform.suppliers.fields import SiteValues, part_weight, plain
from co2platform.suppliers.models import DataRequest, DataRequestItem, DatasetDraft
from co2platform.suppliers.status import ItemStatus, item_states

ITEM_REF: Final = "Positionskennung"
PART_NO: Final = "Teilenummer Kunde"
SUPPLIER_PART_NO: Final = "Ihre Teilenummer"
NAME: Final = "Bezeichnung"
UNIT: Final = "Einheit"
WEIGHT: Final = "Gewicht laut Kunde in kg"
SITE: Final = "Standort"
YEAR: Final = "Datenjahr"
OUTPUT: Final = "Anteil je Einheit"
UNITS: Final = "Jahresmenge an alle Kunden"
HINT: Final = "An Kunde geliefert"
LINE_TYPE: Final = "Zeilenart"
MATERIAL: Final = "Werkstoff"
MASS: Final = "Einsatzmasse je Einheit in kg"
CHECKED: Final = "Vorbelegung geprüft"
COLUMNS: Final = (
    ITEM_REF,
    PART_NO,
    SUPPLIER_PART_NO,
    NAME,
    UNIT,
    WEIGHT,
    SITE,
    YEAR,
    OUTPUT,
    UNITS,
    HINT,
    LINE_TYPE,
    MATERIAL,
    MASS,
    CHECKED,
)
DISPLAY: Final = (PART_NO, SUPPLIER_PART_NO, NAME, UNIT, WEIGHT, HINT)
OPTIONAL: Final = (*DISPLAY, SITE, UNITS, CHECKED)
PART_COLUMNS: Final = (SITE, YEAR, OUTPUT, UNITS, CHECKED)
LINE_COLUMNS: Final = (LINE_TYPE, MATERIAL, MASS)
MATERIAL_LINE: Final = "Werkstoff"
EXAMPLE: Final = "BEISPIEL"
YES: Final = "ja"
FILE_NAME: Final = "co2-rechenhilfe_{year}.csv"
UNIT_LABELS: Final[Mapping[str, str]] = {
    "H87": "Stück",
    "KGM": "kg",
    "MTR": "m",
    "MTK": "m²",
    "LTR": "l",
}
TEXTS: Final[Mapping[str, str]] = {
    "ANF_CLOSED": "Diese Datenanfrage ist nicht mehr offen.",
}

type Row = dict[str, str]


@dataclass(frozen=True, slots=True)
class TemplateFile:
    name: str
    content: bytes


def _example(year: int) -> list[Row]:
    """F.2 Nr. 2: two example rows of one part; the import skips them (H_EXAMPLE_ROW_IGNORED)."""
    shown = {NAME: "Beispielteil", UNIT: "Stück", WEIGHT: "2,8"}
    first = {
        ITEM_REF: EXAMPLE,
        **shown,
        SITE: "Hauptstandort",
        YEAR: str(year),
        OUTPUT: "2,8",
        UNITS: "1200",
        LINE_TYPE: MATERIAL_LINE,
        MATERIAL: "steel_unalloyed",
        MASS: "2,6",
    }
    second = {ITEM_REF: EXAMPLE, **shown, LINE_TYPE: MATERIAL_LINE}
    return [first, {**second, MATERIAL: "aluminium_primary", MASS: "0,3"}]


def _default_output(item: DataRequestItem, site: SiteValues | None) -> str:
    """F.2 Nr. 3: the weight of the part (`part_weight`: KGM weighs 1) for the key mass, 1 for
    units, else empty."""
    if site is None or site.allocation_key is AllocationKey.MACHINE_HOURS:
        return ""
    if site.allocation_key is AllocationKey.UNITS:
        return "1"
    weight = part_weight(item.kg_per_base_unit, item.base_unit)
    return "" if weight is None else plain(weight)


def _readable(text: str) -> str:
    """A stored number text as the form shows it ("2,80" is "2,8", as Excel keeps it); text that
    does not read as a number stays as it is."""
    try:
        value = csvio.parse_number(text, scale=None, minimum=Decimal(0), maximum=MAX_SITE_VALUE)
    except csvio.NumberError:
        return text
    return plain(value)


def prefill_rows(
    item: DataRequestItem, content: Mapping[str, object], site: SiteValues | None, year: int
) -> list[Row]:
    """F.2 Nr. 3 for one item: values from the draft, else the prefill of E.6 and E.7; one row per
    line, the part columns only in the first row, the display columns in every row."""
    shown = {
        ITEM_REF: item.item_ref,
        PART_NO: item.part_no,
        SUPPLIER_PART_NO: item.supplier_part_no or "",
        NAME: item.name,
        UNIT: UNIT_LABELS.get(item.base_unit, item.base_unit),
        WEIGHT: "" if item.kg_per_base_unit is None else plain(item.kg_per_base_unit),
        HINT: "" if item.item_units_hint is None else plain(item.item_units_hint),
    }
    lines = draft_lines(content) or [prefill_line(item, site, path="hybrid_site")]
    rows: list[Row] = []
    for line in lines:
        material = str(line.get("material", ""))
        mass = _readable(str(line.get("mass_kg_per_unit", "")))
        if material or mass:
            rows.append({**shown, LINE_TYPE: MATERIAL_LINE, MATERIAL: material, MASS: mass})
    rows = rows or [{**shown, LINE_TYPE: "", MATERIAL: "", MASS: ""}]
    output = content.get("part_output")
    if site is not None and site.allocation_key is AllocationKey.UNITS:
        written = "1"
    else:
        written = _readable(output) if isinstance(output, str) else _default_output(item, site)
    rows[0] |= {
        SITE: "" if site is None else site.site_ref,
        YEAR: str(year),
        OUTPUT: written,
        UNITS: _readable(str(content.get("units_per_year", ""))),
        CHECKED: "",
    }
    return rows


def template_items(request: DataRequest) -> list[tuple[DataRequestItem, dict[str, object]]]:
    """F.2 Nr. 3: the items not cancelled and not submitted or approved whose path is hybrid_site
    or not chosen yet, with the content of their draft; callers are inside acting_as."""
    items = DataRequestItem.objects.filter(data_request=request, cancelled_at=None)
    states = item_states(items)
    drafts = {
        draft.data_request_item_id: draft
        for draft in DatasetDraft.objects.filter(data_request_item__in=items)
    }
    found: list[tuple[DataRequestItem, dict[str, object]]] = []
    for item in items.order_by("part_no"):
        if states[item.pk] in (ItemStatus.SUBMITTED, ItemStatus.APPROVED):
            continue
        draft = drafts.get(item.pk)
        if draft is not None and draft.entry_path not in (None, "hybrid_site"):
            continue
        found.append((item, {} if draft is None else dict(draft.content)))
    return found


def template_csv(actor: Actor, request_id: uuid.UUID) -> TemplateFile:
    """RZ-47 (ORG OPEN): the template of the own open request with the values of the drafts."""
    authorize(actor, "RZ-47")
    with acting_as(actor):
        request = request_of(request_id)
        if request.status != "open":
            raise Conflict("ANF_CLOSED", text=TEXTS["ANF_CLOSED"])
        site = site_values(request.data_year)
        rows = _example(request.data_year)
        for item, content in template_items(request):
            rows += prefill_rows(item, content, site, request.data_year)
    data = csvio.write_excel_csv(COLUMNS, ([row.get(c, "") for c in COLUMNS] for row in rows))
    return TemplateFile(FILE_NAME.format(year=request.data_year), data)
