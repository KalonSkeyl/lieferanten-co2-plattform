"""Rows of the ERP files of 03 B.1 (parts.csv, bom.csv) with the checks of B.2 that need no
database: cells, rows, the file, and the BOM structure on a merged state handed in by the caller.

The stock comparison (B.3) is in erp.changes; this module stays free of models.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Final

from co2platform.calc.bom import MAX_DEPTH, MAX_Q, BomAbort, quantity_too_large, resolve
from co2platform.calc.numbers import CALC_CONTEXT
from co2platform.calc.types import Bom, BomPosition, Part, PartType
from co2platform.platform import limits
from co2platform.platform.csvio import TEXTS as CSV_TEXTS
from co2platform.platform.csvio import (
    CsvTable,
    Finding,
    NumberError,
    finding,
    parse_number,
    read_table,
)

PARTS_COLUMNS: Final = (
    "part_no",
    "part_type",
    "name",
    "description",
    "base_unit",
    "kg_per_base_unit",
    "material",
    "supplier_no",
    "supplier_name",
    "supplier_country",
    "supplier_part_no",
    "purchase_year",
    "annual_quantity",
    "annual_value_eur",
)
PARTS_REQUIRED: Final = frozenset({"part_no", "part_type", "name", "base_unit"})
BOM_COLUMNS: Final = ("parent_no", "pos_no", "component_no", "quantity", "unit", "base_quantity")
PART_TYPES: Final = ("product", "assembly", "purchased")
UNITS: Final = ("H87", "KGM", "MTR", "MTK", "LTR")
NUMBER_PATTERN: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,39}")
# 05 2.8: group keys of the hotspots, no value of an identifier field; the core exports no list
# (a test compares them with the keys it writes). ADD:<id> fails NUMBER_PATTERN anyway.
RESERVED_KEYS: Final = frozenset(
    {"NO_SUPPLIER", "SUPPLIER_PCF", "SUPPLIER_SITE", "UPSTREAM_PCF", "REST"}
)
COUNTRY: Final = re.compile(r"[A-Z]{2}")
YEAR_MIN: Final = 2000
TEXT_LIMITS: Final = {
    "name": (1, 200),
    "description": (0, 1000),
    "material": (1, 100),
    "supplier_name": (1, 200),
    "supplier_part_no": (0, 40),
}
FIELDS: Final = {"parts": "Teilestamm", "bom": "Stückliste"}
TEXTS: Final[Mapping[str, str]] = {
    "ERP_FILE_TYPE": (
        "Falsche Datei im Feld {field}. Teilestamm und Stückliste in das jeweils richtige Feld"
        " legen."
    ),
    "VAL_PATTERN": (
        "Unzulässige Zeichen oder Länge. Nur Buchstaben, Ziffern und . _ / - verwenden,"
        " höchstens 40 Zeichen."
    ),
    "VAL_COUNTRY": (
        "Ungültiger Ländercode. Zwei Großbuchstaben nach ISO 3166-1 angeben, zum Beispiel DE."
    ),
    "ERP_DUPLICATE_PART": (
        "Teilenummer doppelt (auch in Zeile {n}). Jede Teilenummer nur einmal aufführen."
    ),
    "ERP_PRODUCT_UNIT": (
        "Produkte und Baugruppen werden in Stück geführt. base_unit = H87 setzen."
    ),
    "ERP_SUPPLIER_ON_NON_PURCHASED": (
        "Nur Kaufteile haben Lieferanten. supplier_no leeren oder part_type prüfen."
    ),
    "ERP_SUPPLIER_INCONSISTENT": (
        "Lieferant {number} hat in Zeile {n} andere Angaben. Name und Land je Lieferant"
        " einheitlich schreiben."
    ),
    "ERP_PURCHASE_ON_NON_PURCHASED": (
        "Nur Kaufteile haben Einkaufsdaten. purchase_year, annual_quantity und annual_value_eur"
        " leeren oder part_type prüfen."
    ),
    "ERP_RESERVED_KEY": (
        "{key} ist ein reservierter Schlüssel des Rechenkerns und als Nummer nicht zulässig."
        " Andere Nummer vergeben."
    ),
    "ERP_PURCHASE_INCOMPLETE": (
        "Einkaufsdaten unvollständig. Jahr zusammen mit Menge und/oder Wert angeben."
    ),
    "ERP_DUPLICATE_POSITION": "Position doppelt. Positionsnummer je Elternteil nur einmal.",
    "ERP_SELF_REFERENCE": "Teil enthält sich selbst.",
    "H_ERP_BOM_BASE_QUANTITY_ABSENT": (
        "Spalte \u201abase_quantity' fehlt; für alle Elternteile der Datei gilt die Basismenge 1."
    ),
    "ERP_BASE_QTY_INCONSISTENT": (
        "Basismenge uneinheitlich. Gleiche base_quantity in allen Zeilen von {parent}."
    ),
    "ERP_UNKNOWN_PARENT": (
        "Elternteil unbekannt oder kein Produkt/keine Baugruppe. Elternteil im Teilestamm als"
        " product oder assembly führen."
    ),
    "ERP_UNKNOWN_COMPONENT": (
        "Teil unbekannt oder entfallen. Teil in den Teilestamm aufnehmen oder Position entfernen."
    ),
    "ERP_COMPONENT_IS_PRODUCT": "Ein Produkt kann nicht Bestandteil sein. Als Baugruppe führen.",
    "ERP_UNIT_MISMATCH": (
        "Einheit {unit} passt nicht zur Basiseinheit {base_unit} des Teils. Menge in"
        " {base_unit} umrechnen."
    ),
    "ERP_BOM_CYCLE": "Zyklus: {path}. Stückliste korrigieren.",
    "ERP_BOM_TOO_DEEP": "Mehr als {levels} Ebenen ab {product}.",
    "ERP_BOM_QUANTITY_TOO_LARGE": (
        "Menge von {part} ab {product} (Position {path}) übersteigt {limit}. Mengen oder"
        " Basismengen in den Stücklisten korrigieren."
    ),
    "H_ERP_NO_WEIGHT": "Gewicht fehlt: Durchschnittswert für dieses Teil nicht berechenbar.",
    "H_ERP_NO_MATERIAL": "Material fehlt: Durchschnittswert für dieses Teil nicht berechenbar.",
    "H_ERP_KGM_WEIGHT_IGNORED": "Bei kg ist das Gewicht immer 1; Wert ignoriert.",
    "H_ERP_DISCONTINUED_IN_USE": (
        "Teil {number} entfällt, steht aber noch in {parent}/{pos}; die Position wird nicht"
        " berechenbar."
    ),
    "H_ERP_PRODUCT_NO_BOM": "{number} hat keine Stückliste.",
    "H_ERP_ASSEMBLY_NO_BOM": "{number} hat keine Stückliste.",
}


def erp(
    code: str, *, line: int = 0, column: str = "", value: str = "", **params: object
) -> Finding:
    return finding(code, line=line, column=column, value=value, texts=TEXTS, **params)


@dataclass(frozen=True, slots=True)
class PartRow:
    """One line of parts.csv; a cell of an absent column is None like an empty one, the caller
    tells them apart by PartsFile.present (03 B.1 Mindestkopfzeile)."""

    line: int
    part_no: str
    part_type: str
    name: str
    description: str | None
    base_unit: str
    kg_per_base_unit: Decimal | None
    material: str | None
    supplier_no: str | None
    supplier_name: str | None
    supplier_country: str | None
    supplier_part_no: str | None
    purchase_year: int | None
    annual_quantity: Decimal | None
    annual_value_eur: Decimal | None


@dataclass(frozen=True, slots=True)
class PartsFile:
    rows: tuple[PartRow, ...]
    findings: tuple[Finding, ...]
    present: frozenset[str]

    @property
    def errors(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if not f.is_hint)


@dataclass(frozen=True, slots=True)
class BomRow:
    line: int
    parent_no: str
    pos_no: int
    component_no: str
    quantity: Decimal
    unit: str


@dataclass(frozen=True, slots=True)
class BomState:
    """One BOM of the merged state: base quantity and (pos_no, component_no, quantity, unit)."""

    base_quantity: Decimal
    positions: tuple[tuple[int, str, Decimal, str], ...]

    @property
    def children(self) -> tuple[str, ...]:
        return tuple(component for _pos, component, _quantity, _unit in self.positions)


@dataclass(frozen=True, slots=True)
class BomFile:
    rows: tuple[BomRow, ...]
    findings: tuple[Finding, ...]
    base_quantity: Mapping[str, Decimal]

    @property
    def errors(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if not f.is_hint)

    def states(self) -> dict[str, BomState]:
        """The BOM of each parent in the file, positions in file order."""
        found: dict[str, list[tuple[int, str, Decimal, str]]] = defaultdict(list)
        for row in self.rows:
            found[row.parent_no].append((row.pos_no, row.component_no, row.quantity, row.unit))
        return {
            parent: BomState(self.base_quantity[parent], tuple(items))
            for parent, items in found.items()
        }


@dataclass(frozen=True, slots=True)
class Item:
    """A part or product number on the merged state (stock with this import applied)."""

    kind: str
    base_unit: str
    active: bool


class _Cells:
    """Typed reading of one row; each failing cell adds one finding and returns None."""

    def __init__(self, line: int, cells: Mapping[str, str], required: frozenset[str]) -> None:
        self.line = line
        self.cells = cells
        self.required = required
        self.findings: list[Finding] = []

    def _fail(self, column: str, code: str, **params: object) -> None:
        texts = TEXTS if code in TEXTS else CSV_TEXTS
        self.findings.append(
            finding(
                code, line=self.line, column=column, value=self.cells[column], texts=texts, **params
            )
        )

    def _present(self, column: str) -> str | None:
        raw = self.cells.get(column, "")
        if not raw and column in self.required:
            self._fail(column, "VAL_REQUIRED", label=column)
        return raw or None

    def text(self, column: str) -> str | None:
        raw = self._present(column)
        low, high = TEXT_LIMITS[column]
        if raw is not None and len(raw) > high:
            self._fail(column, "VAL_TEXT_LENGTH", label=column, min=low, max=high)
            return None
        return raw

    def number_text(self, column: str, *, key: bool = False) -> str | None:
        """A number cell; key=True for the numbers of parts and products, which become part_id
        and product_id of the core and so may not be one of its reserved keys (K81-05)."""
        raw = self._present(column)
        if raw is not None and not NUMBER_PATTERN.fullmatch(raw):
            self._fail(column, "VAL_PATTERN")
            return None
        if raw is not None and key and raw in RESERVED_KEYS:
            self._fail(column, "ERP_RESERVED_KEY", key=raw)
            return None
        return raw

    def choice(self, column: str, choices: Sequence[str]) -> str | None:
        raw = self._present(column)
        if raw is not None and raw not in choices:
            self._fail(column, "VAL_ENUM", choices=", ".join(choices))
            return None
        return raw

    def country(self, column: str) -> str | None:
        raw = self._present(column)
        if raw is not None and not COUNTRY.fullmatch(raw):
            self._fail(column, "VAL_COUNTRY")
            return None
        return raw

    def number(
        self, column: str, *, scale: int, minimum: Decimal, maximum: Decimal
    ) -> Decimal | None:
        raw = self._present(column)
        if raw is None:
            return None
        try:
            return parse_number(raw, scale=scale, minimum=minimum, maximum=maximum)
        except NumberError as error:
            shown = finding("VAL_NUMBER_FORMAT", line=self.line, column=column, value=raw)
            self.findings.append(Finding(shown.line, column, shown.value, error.code, error.text))
            return None

    def year(self, column: str, this_year: int) -> int | None:
        raw = self._present(column)
        if raw is None:
            return None
        if not raw.isdecimal() or not YEAR_MIN <= int(raw) <= this_year:
            self._fail(column, "VAL_YEAR", label=column, min=YEAR_MIN, max=this_year)
            return None
        return int(raw)


def _file_type(table: CsvTable, marker: str, field: str) -> Finding | None:
    """ERP_FILE_TYPE: the marker column of the other file kind is missing (03 B.2)."""
    missing = {f.column for f in table.findings if f.code == "CSV_HEADER_MISSING_COLUMN"}
    return erp("ERP_FILE_TYPE", field=FIELDS[field]) if marker in missing else None


def _part(
    line: int, cells: Mapping[str, str], this_year: int
) -> tuple[PartRow | None, list[Finding]]:
    read = _Cells(line, cells, PARTS_REQUIRED)
    part_no = read.number_text("part_no", key=True)
    part_type = read.choice("part_type", PART_TYPES)
    name = read.text("name")
    description = read.text("description")
    base_unit = read.choice("base_unit", UNITS)
    weight = read.number(
        "kg_per_base_unit", scale=6, minimum=Decimal("0.000001"), maximum=Decimal(100_000)
    )
    material = read.text("material")
    supplier_no = read.number_text("supplier_no")
    supplier_name = read.text("supplier_name")
    supplier_country = read.country("supplier_country")
    supplier_part_no = read.text("supplier_part_no")
    year = read.year("purchase_year", this_year)
    quantity = read.number("annual_quantity", scale=6, minimum=Decimal(0), maximum=Decimal(10) ** 9)
    value = read.number("annual_value_eur", scale=2, minimum=Decimal(0), maximum=Decimal(10) ** 12)
    if read.findings or part_no is None or part_type is None or name is None or base_unit is None:
        return None, read.findings
    hints: list[Finding] = []
    if base_unit == "KGM" and weight is not None:
        if weight != 1:
            hints.append(erp("H_ERP_KGM_WEIGHT_IGNORED", line=line, column="kg_per_base_unit"))
        weight = None
    row = PartRow(
        line=line,
        part_no=part_no,
        part_type=part_type,
        name=name,
        description=description,
        base_unit=base_unit,
        kg_per_base_unit=weight,
        material=material,
        supplier_no=supplier_no,
        supplier_name=supplier_name,
        supplier_country=supplier_country,
        supplier_part_no=supplier_part_no,
        purchase_year=year,
        annual_quantity=quantity,
        annual_value_eur=value,
    )
    return row, [*_part_rules(row, frozenset(cells)), *hints]


def _part_rules(row: PartRow, present: frozenset[str]) -> list[Finding]:
    n = row.line
    found: list[Finding] = []
    if row.part_type != "purchased" and row.base_unit != "H87":
        found.append(erp("ERP_PRODUCT_UNIT", line=n, column="base_unit", value=row.base_unit))
    if row.part_type != "purchased" and row.supplier_no is not None:
        found.append(
            erp(
                "ERP_SUPPLIER_ON_NON_PURCHASED",
                line=n,
                column="supplier_no",
                value=row.supplier_no,
            )
        )
    has_amount = row.annual_quantity is not None or row.annual_value_eur is not None
    if row.part_type != "purchased" and row.purchase_year is not None:
        # erp_part_purchase points at erp_part: a product or assembly row would pass the preview
        # and fail at the write (K81-02)
        found.append(
            erp(
                "ERP_PURCHASE_ON_NON_PURCHASED",
                line=n,
                column="purchase_year",
                value=str(row.purchase_year),
            )
        )
    elif (row.purchase_year is None) == has_amount:  # a year without amount or the reverse
        found.append(erp("ERP_PURCHASE_INCOMPLETE", line=n, column="purchase_year"))
    if row.part_type == "purchased":
        if (
            "kg_per_base_unit" in present
            and row.base_unit != "KGM"
            and row.kg_per_base_unit is None
        ):
            found.append(erp("H_ERP_NO_WEIGHT", line=n, column="kg_per_base_unit"))
        if "material" in present and row.material is None:
            found.append(erp("H_ERP_NO_MATERIAL", line=n, column="material"))
    return found


def _parts_file_rules(rows: Sequence[PartRow]) -> list[Finding]:
    """ERP_DUPLICATE_PART and ERP_SUPPLIER_INCONSISTENT; an empty supplier cell differs from
    nothing (a known supplier needs no name in every row)."""
    found: list[Finding] = []
    first: dict[str, int] = {}
    seen: dict[tuple[str, str], tuple[int, str]] = {}
    for row in rows:
        if row.part_no in first:
            found.append(
                erp(
                    "ERP_DUPLICATE_PART",
                    line=row.line,
                    column="part_no",
                    value=row.part_no,
                    n=first[row.part_no],
                )
            )
        first.setdefault(row.part_no, row.line)
        if row.supplier_no is None:
            continue
        for column, value in (
            ("supplier_name", row.supplier_name),
            ("supplier_country", row.supplier_country),
        ):
            if value is None:
                continue
            line, earlier = seen.setdefault((row.supplier_no, column), (row.line, value))
            if earlier != value:
                found.append(
                    erp(
                        "ERP_SUPPLIER_INCONSISTENT",
                        line=row.line,
                        column=column,
                        value=value,
                        number=row.supplier_no,
                        n=line,
                    )
                )
                break
    return found


def read_parts(content: bytes, *, this_year: int) -> PartsFile:
    """parts.csv: GR-10, the cells of B.1 and the in-file rules of B.2."""
    table = read_table(
        content,
        columns=PARTS_COLUMNS,
        optional=tuple(c for c in PARTS_COLUMNS if c not in PARTS_REQUIRED),
        delimiters=";,",
        max_bytes=limits.ERP_IMPORT_MAX_BYTES,
        max_rows=limits.ERP_PARTS_MAX_ROWS,
    )
    if wrong := _file_type(table, "part_type", "parts"):
        return PartsFile((), (wrong,), frozenset())
    absent = {f.column for f in table.findings if f.code == "H_CSV_OPTIONAL_COLUMN_ABSENT"}
    present = frozenset(c for c in PARTS_COLUMNS if c not in absent)
    rows: list[PartRow] = []
    findings = list(table.findings)
    for csv_row in table.rows:
        row, found = _part(csv_row.line, csv_row.cells, this_year)
        findings += found
        if row is not None:
            rows.append(row)
    findings += _parts_file_rules(rows)
    return PartsFile(tuple(rows), tuple(findings), present)


def _bom_row(
    line: int, cells: Mapping[str, str]
) -> tuple[BomRow | None, Decimal | None, list[Finding]]:
    read = _Cells(line, cells, frozenset(BOM_COLUMNS[:5]))
    parent = read.number_text("parent_no", key=True)
    pos = read.number("pos_no", scale=0, minimum=Decimal(1), maximum=Decimal(99_999))
    component = read.number_text("component_no", key=True)
    quantity = read.number("quantity", scale=6, minimum=Decimal("0.000001"), maximum=Decimal(10**6))
    unit = read.choice("unit", UNITS)
    base = read.number(
        "base_quantity", scale=6, minimum=Decimal("0.000001"), maximum=Decimal(10**6)
    )
    if (
        read.findings
        or parent is None
        or pos is None
        or component is None
        or quantity is None
        or unit is None
    ):
        return None, None, read.findings
    if component == parent:
        found = erp("ERP_SELF_REFERENCE", line=line, column="component_no", value=component)
        return None, None, [found]
    return BomRow(line, parent, int(pos), component, quantity, unit), base, []


def _bom_column_hint(found: Finding) -> Finding:
    """The absent base_quantity column means 1 for every parent of the file (03 B.1), unlike the
    parts file, where an absent column keeps the stored value."""
    if found.code == "H_CSV_OPTIONAL_COLUMN_ABSENT" and found.column == "base_quantity":
        return erp("H_ERP_BOM_BASE_QUANTITY_ABSENT", line=found.line, column="base_quantity")
    return found


def read_boms(content: bytes) -> BomFile:
    """bom.csv: GR-10, the cells of B.1 and the in-file rules of B.2; base_quantity per parent."""
    table = read_table(
        content,
        columns=BOM_COLUMNS,
        optional=("base_quantity",),
        delimiters=";,",
        max_bytes=limits.ERP_IMPORT_MAX_BYTES,
        max_rows=limits.ERP_BOM_MAX_ROWS,
    )
    if wrong := _file_type(table, "parent_no", "bom"):
        return BomFile((), (wrong,), {})
    rows: list[BomRow] = []
    findings = [_bom_column_hint(f) for f in table.findings]
    positions: set[tuple[str, int]] = set()
    bases: dict[str, Decimal] = {}
    for csv_row in table.rows:
        row, base, found = _bom_row(csv_row.line, csv_row.cells)
        findings += found
        if row is None:
            continue
        if (row.parent_no, row.pos_no) in positions:
            findings.append(
                erp("ERP_DUPLICATE_POSITION", line=row.line, column="pos_no", value=str(row.pos_no))
            )
            continue
        positions.add((row.parent_no, row.pos_no))
        base = Decimal(1) if base is None else base
        if bases.setdefault(row.parent_no, base) != base:
            findings.append(
                erp(
                    "ERP_BASE_QTY_INCONSISTENT",
                    line=row.line,
                    column="base_quantity",
                    value=str(base),
                    parent=row.parent_no,
                )
            )
        rows.append(row)
    return BomFile(tuple(rows), tuple(findings), bases)


def _row_findings(items: Mapping[str, Item], row: BomRow) -> list[Finding]:
    parent = items.get(row.parent_no)
    found: list[Finding] = []
    if parent is None or not parent.active or parent.kind == "purchased":
        found.append(
            erp("ERP_UNKNOWN_PARENT", line=row.line, column="parent_no", value=row.parent_no)
        )
    component = items.get(row.component_no)
    if component is None or not component.active:
        code = "ERP_UNKNOWN_COMPONENT"
    elif component.kind == "product":
        code = "ERP_COMPONENT_IS_PRODUCT"
    elif component.base_unit != row.unit:
        found.append(
            erp(
                "ERP_UNIT_MISMATCH",
                line=row.line,
                column="unit",
                value=row.unit,
                unit=row.unit,
                base_unit=component.base_unit,
            )
        )
        return found
    else:
        return found
    found.append(erp(code, line=row.line, column="component_no", value=row.component_no))
    return found


def _cycles(graph: Mapping[str, tuple[str, ...]]) -> list[Finding]:
    """ERP_BOM_CYCLE once per cycle, found by depth-first search from every parent in order;
    iterative, so a long chain cannot exhaust the stack (K81-04)."""
    done: set[str] = set()
    found: list[Finding] = []
    for root in sorted(graph):
        if root in done:
            continue
        path = [root]
        position = {root: 0}
        pending = [iter(graph.get(root, ()))]
        while path:
            child = next(pending[-1], None)
            if child is None:
                finished = path.pop()
                del position[finished]
                done.add(finished)
                pending.pop()
            elif child in position:
                cycle = [*path[position[child] :], child]
                found.append(erp("ERP_BOM_CYCLE", path=" \u203a ".join(cycle)))
            elif child not in done:
                position[child] = len(path)
                path.append(child)
                pending.append(iter(graph.get(child, ())))
    return found


def _levels(root: str, graph: Mapping[str, tuple[str, ...]], memo: dict[str, int]) -> int:
    """BOM levels below a number (a part without BOM has 0); only called without cycles, and
    iterative like _cycles (K81-04)."""
    pending = [root]
    while pending:
        number = pending[-1]
        if number in memo:
            pending.pop()
            continue
        children = graph.get(number, ())
        unknown = [child for child in children if child not in memo]
        if unknown:
            pending.extend(unknown)
        else:
            memo[number] = 1 + max(memo[child] for child in children) if children else 0
            pending.pop()
    return memo[root]


def _calc_inputs(
    items: Mapping[str, Item], merged: Mapping[str, BomState]
) -> tuple[dict[str, Bom], dict[str, Part]]:
    """The merged state as the BOM and part types of the core, so that the check resolves the
    quantities with the code that the run uses (05 4)."""
    boms = {
        owner: Bom(
            bom_id=owner,
            base_quantity=state.base_quantity,
            positions=tuple(
                BomPosition(pos_no=pos, part_id=component, quantity=quantity, unit=unit)
                for pos, component, quantity, unit in state.positions
            ),
        )
        for owner, state in merged.items()
    }
    parts = {
        number: Part(
            part_id=number,
            part_type=PartType.ASSEMBLY if item.kind == "assembly" else PartType.PURCHASED,
            base_unit=item.base_unit,
            bom_id=number if item.kind == "assembly" and number in merged else None,
        )
        for number, item in items.items()
        if item.active and item.kind != "product"
    }
    return boms, parts


def _too_large(
    products: Sequence[str], boms: dict[str, Bom], parts: dict[str, Part]
) -> list[Finding]:
    """ERP_BOM_QUANTITY_TOO_LARGE once per product: the first leaf whose resolved quantity is over
    the limit of the core (05 11.7), which the run would refuse as RUN_INVALID_INPUT (K81-01). A
    product over the position limit of the core is not resolved; the run reports it itself."""
    found: list[Finding] = []
    limit = f"{MAX_Q:,.0f}".replace(",", ".")
    for product in products:
        with localcontext(CALC_CONTEXT):
            leaves = resolve(product, boms, parts)
        if isinstance(leaves, BomAbort):
            continue
        leaf = next((leaf for leaf in leaves if quantity_too_large((leaf,))), None)
        if leaf is not None:
            path = "/".join(str(pos) for pos in leaf.path)
            found.append(
                erp(
                    "ERP_BOM_QUANTITY_TOO_LARGE",
                    product=product,
                    part=leaf.part_id,
                    path=path,
                    limit=limit,
                )
            )
    return found


def structure_findings(
    items: Mapping[str, Item], bom_file: BomFile, stock_boms: Mapping[str, BomState]
) -> list[Finding]:
    """The stock rules of B.2 on the merged state: the parents in the file replace their stock
    BOM (B.3), the others stay. Errors for file rows, hints for kept stock positions."""
    in_file = bom_file.states()
    merged = {**stock_boms, **in_file}
    found: list[Finding] = []
    for row in bom_file.rows:
        found += _row_findings(items, row)
    for parent in sorted(set(stock_boms) - set(in_file)):
        for pos, child, _quantity, _unit in stock_boms[parent].positions:
            item = items.get(child)
            if item is None or not item.active:
                found.append(erp("H_ERP_DISCONTINUED_IN_USE", number=child, parent=parent, pos=pos))
    if any(not f.is_hint for f in found):
        return found
    graph = {parent: state.children for parent, state in merged.items()}
    cycles = _cycles(graph)
    if cycles:
        return [*found, *cycles]
    memo: dict[str, int] = {}
    resolvable: list[str] = []
    for number in sorted(items):
        item = items[number]
        if not item.active or item.kind == "purchased":
            continue
        if not graph.get(number):
            code = "H_ERP_PRODUCT_NO_BOM" if item.kind == "product" else "H_ERP_ASSEMBLY_NO_BOM"
            found.append(erp(code, number=number))
        elif item.kind == "product":
            if _levels(number, graph, memo) > MAX_DEPTH:
                found.append(erp("ERP_BOM_TOO_DEEP", levels=MAX_DEPTH, product=number))
            else:
                resolvable.append(number)
    return [*found, *_too_large(resolvable, *_calc_inputs(items, merged))]
