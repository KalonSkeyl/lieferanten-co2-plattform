"""ERP files against the stock (03 B.3): read the effective versions, plan the new versions,
write them in one go. Callers are inside acting_as and hold the ERP import lock."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Final

from django.db.models import Model, QuerySet
from django.db.models.functions import Coalesce

from co2platform.accounts import services as accounts
from co2platform.erp.models import (
    Bom,
    BomPosition,
    BomVersion,
    Part,
    PartPurchase,
    PartVersion,
    Product,
    ProductVersion,
    SupplierNumber,
    SupplierVersion,
)
from co2platform.erp.rows import (
    BomFile,
    BomState,
    Item,
    PartRow,
    PartsFile,
    erp,
    structure_findings,
)
from co2platform.factors.models import Material, MaterialAlias
from co2platform.factors.services import normalize_alias
from co2platform.platform.access import Actor
from co2platform.platform.csvio import Finding, finding

type Values = dict[str, str | None]
PART_VALUES: Final = (
    "part_type",
    "name",
    "base_unit",
    "kg_per_base_unit",
    "material_key",
    "supplier_no",
    "supplier_part_no",
)
PRODUCT_VALUES: Final = ("name", "description")
COUNTS: Final = (
    *(
        f"{group}_{what}"
        for group in ("parts", "products")
        for what in ("new", "changed", "deleted", "reactivated", "unchanged")
    ),
    "suppliers_new",
    "suppliers_changed",
    "purchases_new",
    "purchases_changed",
    "boms_changed",
    "positions_new",
    "positions_changed",
    "positions_removed",
)
# Share of discontinued items above which H_ERP_MANY_DISCONTINUED is shown (03 B.2: 20 %).
MANY_DISCONTINUED_PERCENT: Final = 20
NONE_SHOWN: Final = "\u2013"
TEXTS: Final = {
    "ERP_SUPPLIER_NEW_INCOMPLETE": (
        "Neuer Lieferant braucht Name und Land. supplier_name und supplier_country eintragen."
    ),
    "ERP_TYPE_CHANGE_PRODUCT": (
        "Produkt und Teil können nicht ineinander umgewandelt werden. Neue Nummer vergeben; die"
        " alte entfällt."
    ),
    "H_ERP_MATERIAL_UNKNOWN": (
        "Material \u201a{material}' nicht im Katalog; das Teil wird ohne Material gespeichert."
        " Alias anlegen (Faktor-Datenbank \u203a Materialkatalog) und Import wiederholen."
    ),
    "H_ERP_SUPPLIER_CHANGED": "Lieferantenwechsel {part}: {old} \u2192 {new}.",
    "H_ERP_SUPPLIER_DATA_CHANGED": "Lieferant {number}: {field} {old} \u2192 {new}.",
    "H_ERP_MANY_DISCONTINUED": (
        "{n} von {m} Teilen und Produkten entfallen ({p} %). Ist die Datei vollständig?"
    ),
}


def _num(value: Decimal) -> str:
    """Canonical text of a decimal: 10.000000 and 10 are equal (fingerprint, comparison)."""
    return format(value.normalize(), "f")


def _opt(value: Decimal | None) -> str | None:
    return None if value is None else _num(value)


def _dec(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


@dataclass(frozen=True, slots=True)
class StockItem:
    """Effective (highest) version of a part or product; kind is product, assembly, purchased."""

    kind: str
    id: uuid.UUID
    version: int
    deleted: bool
    values: Values


@dataclass(frozen=True, slots=True)
class StockSupplier:
    org_id: uuid.UUID
    version: int
    name: str
    country: str


@dataclass(frozen=True, slots=True)
class StockBom:
    bom_id: uuid.UUID
    version: int
    base_quantity: str
    positions: tuple[tuple[int, str, str, str], ...]


@dataclass(frozen=True, slots=True)
class Stock:
    items: dict[str, StockItem]
    suppliers: dict[str, StockSupplier]
    purchases: dict[tuple[str, int], tuple[int, str, str]]
    boms: dict[str, StockBom]
    materials: dict[str, str]
    aliases: dict[str, str]


@dataclass(frozen=True, slots=True)
class ItemOp:
    number: str
    kind: str
    version: int
    deleted: bool
    values: Values


@dataclass(frozen=True, slots=True)
class SupplierOp:
    supplier_no: str
    org_id: str | None
    version: int
    name: str
    country: str


@dataclass(frozen=True, slots=True)
class PurchaseOp:
    part_no: str
    year: int
    version: int
    quantity: str
    value_eur: str


@dataclass(frozen=True, slots=True)
class BomOp:
    parent_no: str
    version: int
    base_quantity: str
    positions: tuple[tuple[int, str, str, str], ...]


@dataclass(slots=True)
class Plan:
    """The new versions of one import, the stock findings and the counts of the preview."""

    items: list[ItemOp] = field(default_factory=list)
    suppliers: list[SupplierOp] = field(default_factory=list)
    purchases: list[PurchaseOp] = field(default_factory=list)
    boms: list[BomOp] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    bom_findings: list[Finding] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def has_changes(self) -> bool:
        return bool(self.items or self.suppliers or self.purchases or self.boms)

    def fingerprint(self) -> bytes:
        """SHA-256 over the canonical planned versions (06 10.4); a changed stock changes it."""
        ops = {
            "items": [asdict(op) for op in self.items],
            "suppliers": [asdict(op) for op in self.suppliers],
            "purchases": [asdict(op) for op in self.purchases],
            "boms": [asdict(op) for op in self.boms],
        }
        text = json.dumps(ops, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(text.encode()).digest()


def _latest[M: Model](queryset: QuerySet[M], key: str) -> list[M]:
    """Highest version per key in one query (DISTINCT ON, 06 6.4)."""
    return list(queryset.order_by(key, "-version").distinct(key))


def read_stock() -> Stock:
    """The effective versions of every ERP object and the material catalog, query by query."""
    items: dict[str, StockItem] = {}
    for part in _latest(PartVersion.objects.select_related("part"), "part_id"):
        items[part.part.part_no] = StockItem(
            kind=part.part_type,
            id=part.part_id,
            version=part.version,
            deleted=part.deleted,
            values={
                "part_type": part.part_type,
                "name": part.name,
                "base_unit": part.base_unit,
                "kg_per_base_unit": _opt(part.kg_per_base_unit),
                "material_key": part.material_id,
                "supplier_no": part.supplier_no,
                "supplier_part_no": part.supplier_part_no,
            },
        )
    for product in _latest(ProductVersion.objects.select_related("product"), "product_id"):
        items[product.product.product_no] = StockItem(
            kind="product",
            id=product.product_id,
            version=product.version,
            deleted=product.deleted,
            values={"name": product.name_company, "description": product.description},
        )
    names = {
        row.supplier_org_id: row
        for row in _latest(SupplierVersion.objects.all(), "supplier_org_id")
    }
    suppliers = {
        number.supplier_no: StockSupplier(
            org_id=number.supplier_org_id,
            version=names[number.supplier_org_id].version,
            name=names[number.supplier_org_id].name,
            country=names[number.supplier_org_id].country,
        )
        for number in _latest(SupplierNumber.objects.all(), "supplier_no")
        if not number.deleted and number.supplier_org_id in names
    }
    purchases = {
        (row.part.part_no, row.year): (row.version, _num(row.quantity), _num(row.value_eur))
        for row in PartPurchase.objects.select_related("part")
        .order_by("part_id", "year", "-version")
        .distinct("part_id", "year")
    }
    heads = list(
        BomVersion.objects.order_by("bom_id", "-version")
        .distinct("bom_id")
        .annotate(owner_no=Coalesce("bom__owner_product__product_no", "bom__owner_part__part_no"))
        .values_list("pk", "bom_id", "version", "base_quantity", "owner_no")
    )
    positions: dict[uuid.UUID, list[tuple[int, str, str, str]]] = {head[0]: [] for head in heads}
    for position in BomPosition.objects.filter(bom_version__in=positions).select_related("part"):
        positions[position.bom_version_id].append(
            (position.pos_no, position.part.part_no, _num(position.quantity), position.unit)
        )
    boms = {
        str(owner_no): StockBom(
            bom_id=bom_id,
            version=version,
            base_quantity=_num(base_quantity),
            positions=tuple(sorted(positions[pk])),
        )
        for pk, bom_id, version, base_quantity, owner_no in heads
    }
    materials = {key: key for key in Material.objects.values_list("material_key", flat=True)}
    aliases = dict(MaterialAlias.objects.values_list("alias_normalized", "material__material_key"))
    return Stock(items, suppliers, purchases, boms, materials, aliases)


def _finding(
    code: str, *, line: int = 0, column: str = "", value: str = "", **params: object
) -> Finding:
    return finding(code, line=line, column=column, value=value, texts=TEXTS, **params)


class _Planner:
    def __init__(self, stock: Stock, parts: PartsFile | None, boms: BomFile | None) -> None:
        self.stock = stock
        self.parts = parts
        self.bom_file = boms
        self.plan = Plan()
        self.counts = dict.fromkeys(COUNTS, 0)
        self.merged: dict[str, Item] = {
            number: Item(item.kind, item.values.get("base_unit") or "H87", not item.deleted)
            for number, item in stock.items.items()
        }

    def material(self, row: PartRow, existing: StockItem | None) -> str | None:
        if "material" not in self.present:
            return existing.values["material_key"] if existing else None
        if row.material is None:
            return None
        key = self.stock.materials.get(row.material) or self.stock.aliases.get(
            normalize_alias(row.material)
        )
        if key is None:
            self.plan.findings.append(
                _finding(
                    "H_ERP_MATERIAL_UNKNOWN",
                    line=row.line,
                    column="material",
                    value=row.material,
                    material=row.material,
                )
            )
        return key

    @property
    def present(self) -> frozenset[str]:
        return frozenset() if self.parts is None else self.parts.present

    def kept(self, column: str, given: str | None, existing: StockItem | None) -> str | None:
        """An absent optional column keeps the stored value (03 B.1); a present one sets it."""
        if column in self.present:
            return given
        return existing.values.get(column) if existing else None

    def values(self, row: PartRow, existing: StockItem | None) -> Values:
        if row.part_type == "product":
            description = self.kept("description", row.description, existing)
            return {"name": row.name, "description": description or row.name}
        purchased = row.part_type == "purchased"
        return {
            "part_type": row.part_type,
            "name": row.name,
            "base_unit": row.base_unit,
            "kg_per_base_unit": self.kept("kg_per_base_unit", _opt(row.kg_per_base_unit), existing),
            "material_key": self.material(row, existing),
            "supplier_no": self.kept("supplier_no", row.supplier_no, existing)
            if purchased
            else None,
            "supplier_part_no": self.kept("supplier_part_no", row.supplier_part_no, existing),
        }

    def item(self, row: PartRow) -> None:
        existing = self.stock.items.get(row.part_no)
        group = "products" if row.part_type == "product" else "parts"
        if existing and (existing.kind == "product") != (row.part_type == "product"):
            self.plan.findings.append(
                _finding(
                    "ERP_TYPE_CHANGE_PRODUCT",
                    line=row.line,
                    column="part_type",
                    value=row.part_type,
                )
            )
            return
        values = self.values(row, existing)
        self.merged[row.part_no] = Item(row.part_type, row.base_unit, True)
        if existing is None:
            self.counts[f"{group}_new"] += 1
            self.plan.items.append(ItemOp(row.part_no, row.part_type, 1, False, values))
        elif existing.deleted or existing.values != values:
            self.counts[f"{group}_{'reactivated' if existing.deleted else 'changed'}"] += 1
            self.plan.items.append(
                ItemOp(row.part_no, row.part_type, existing.version + 1, False, values)
            )
        else:
            self.counts[f"{group}_unchanged"] += 1
        old = None if existing is None or existing.deleted else existing.values.get("supplier_no")
        new = values.get("supplier_no")
        if existing and existing.kind == "purchased" and not existing.deleted and old != new:
            self.plan.findings.append(
                _finding(
                    "H_ERP_SUPPLIER_CHANGED",
                    line=row.line,
                    column="supplier_no",
                    value=new or "",
                    part=row.part_no,
                    old=old or NONE_SHOWN,
                    new=new or NONE_SHOWN,
                )
            )

    def purchase(self, row: PartRow) -> None:
        if row.purchase_year is None:
            return
        quantity = _num(row.annual_quantity or Decimal(0))
        value = _num(row.annual_value_eur or Decimal(0))
        known = self.stock.purchases.get((row.part_no, row.purchase_year))
        if known is not None and known[1:] == (quantity, value):
            return
        self.counts["purchases_changed" if known else "purchases_new"] += 1
        version = 1 if known is None else known[0] + 1
        self.plan.purchases.append(
            PurchaseOp(row.part_no, row.purchase_year, version, quantity, value)
        )

    def suppliers(self, rows: tuple[PartRow, ...]) -> None:
        """Lieferant neu / geändert of B.3; name and country from the first row that has them."""
        first: dict[str, int] = {}
        names: dict[str, str] = {}
        countries: dict[str, str] = {}
        for row in rows:
            if row.supplier_no is None or row.part_type != "purchased":
                continue
            first.setdefault(row.supplier_no, row.line)
            if row.supplier_name is not None:
                names.setdefault(row.supplier_no, row.supplier_name)
            if row.supplier_country is not None:
                countries.setdefault(row.supplier_no, row.supplier_country)
        wanted: dict[uuid.UUID, tuple[str, str, str, int]] = {}
        ops: dict[uuid.UUID, SupplierOp] = {}
        for number, line in sorted(first.items()):
            known = self.stock.suppliers.get(number)
            name, country = names.get(number), countries.get(number)
            if known is None:
                if name is None or country is None:
                    self.plan.findings.append(
                        _finding(
                            "ERP_SUPPLIER_NEW_INCOMPLETE",
                            line=line,
                            column="supplier_no",
                            value=number,
                        )
                    )
                    continue
                self.counts["suppliers_new"] += 1
                self.plan.suppliers.append(SupplierOp(number, None, 1, name, country))
                continue
            new_name, new_country = name or known.name, country or known.country
            # One organization may carry several numbers; its data are planned once (R6b-01).
            earlier = wanted.setdefault(known.org_id, (new_name, new_country, number, line))
            if earlier[:2] != (new_name, new_country):
                self.plan.findings.append(
                    erp(
                        "ERP_SUPPLIER_INCONSISTENT",
                        line=line,
                        column="supplier_no",
                        value=number,
                        number=number,
                        n=earlier[3],
                    )
                )
                continue
            if known.org_id in ops:
                continue
            changed = [
                (label, old, new)
                for label, old, new in (
                    ("Name", known.name, new_name),
                    ("Land", known.country, new_country),
                )
                if old != new
            ]
            if not changed:
                continue
            self.plan.findings += [
                _finding(
                    "H_ERP_SUPPLIER_DATA_CHANGED",
                    line=line,
                    column="supplier_no",
                    value=number,
                    number=number,
                    field=label,
                    old=old,
                    new=new,
                )
                for label, old, new in changed
            ]
            self.counts["suppliers_changed"] += 1
            op = SupplierOp(number, str(known.org_id), known.version + 1, new_name, new_country)
            ops[known.org_id] = op
            self.plan.suppliers.append(op)

    def discontinued(self, rows: tuple[PartRow, ...]) -> None:
        listed = {row.part_no for row in rows}
        active = [n for n, item in self.stock.items.items() if not item.deleted]
        gone = sorted(n for n in active if n not in listed)
        for number in gone:
            item = self.stock.items[number]
            group = "products" if item.kind == "product" else "parts"
            self.counts[f"{group}_deleted"] += 1
            self.plan.items.append(ItemOp(number, item.kind, item.version + 1, True, item.values))
            self.merged[number] = Item(item.kind, self.merged[number].base_unit, False)
        if gone and len(gone) * 100 > MANY_DISCONTINUED_PERCENT * len(active):
            self.plan.findings.append(
                _finding(
                    "H_ERP_MANY_DISCONTINUED",
                    n=len(gone),
                    m=len(active),
                    p=round(len(gone) * 100 / len(active)),
                )
            )

    def boms(self) -> None:
        if self.bom_file is None:
            return
        rows: dict[str, list[tuple[int, str, str, str]]] = {}
        for row in self.bom_file.rows:
            rows.setdefault(row.parent_no, []).append(
                (row.pos_no, row.component_no, _num(row.quantity), row.unit)
            )
        for parent, positions in sorted(rows.items()):
            base = _num(self.bom_file.base_quantity[parent])
            known = self.stock.boms.get(parent)
            planned = tuple(sorted(positions))
            if known is not None and (known.base_quantity, known.positions) == (base, planned):
                continue
            before = {} if known is None else {p[0]: p[1:] for p in known.positions}
            after = {p[0]: p[1:] for p in planned}
            self.counts["boms_changed"] += 1
            self.counts["positions_new"] += len(after.keys() - before.keys())
            self.counts["positions_removed"] += len(before.keys() - after.keys())
            self.counts["positions_changed"] += sum(
                1 for pos in after.keys() & before.keys() if after[pos] != before[pos]
            )
            version = 1 if known is None else known.version + 1
            self.plan.boms.append(BomOp(parent, version, base, planned))

    def run(self) -> Plan:
        if self.parts is not None:
            for row in self.parts.rows:
                self.item(row)
                self.purchase(row)
            self.suppliers(self.parts.rows)
            self.discontinued(self.parts.rows)
        self.boms()
        stock_boms = {
            parent: BomState(
                Decimal(bom.base_quantity),
                tuple(
                    (pos, component, Decimal(quantity), unit)
                    for pos, component, quantity, unit in bom.positions
                ),
            )
            for parent, bom in self.stock.boms.items()
        }
        empty = BomFile((), (), {})
        self.plan.bom_findings = structure_findings(self.merged, self.bom_file or empty, stock_boms)
        self.plan.counts = self.counts
        return self.plan


def plan_changes(stock: Stock, parts: PartsFile | None, boms: BomFile | None) -> Plan:
    """B.3 against the stock: one version per new, changed, discontinued or reactivated object."""
    return _Planner(stock, parts, boms).run()


def write_changes(plan: Plan, stock: Stock, *, actor: Actor, import_id: uuid.UUID) -> None:
    """Write the plan with bulk inserts; new suppliers through accounts (RZ-04 IMP, org.created)."""
    ids = {number: (item.kind, item.id) for number, item in stock.items.items()}
    for op in plan.suppliers:
        if op.org_id is None:
            org_id = accounts.create_supplier_from_import(
                actor, name=op.name, country=op.country, supplier_no=op.supplier_no
            )
            SupplierNumber.objects.create(
                supplier_no=op.supplier_no, version=1, supplier_org_id=org_id
            )
        else:
            org_id = uuid.UUID(op.org_id)
        SupplierVersion.objects.create(
            supplier_org_id=org_id, version=op.version, name=op.name, country=op.country
        )
    new_products = [
        Product(product_no=op.number)
        for op in plan.items
        if op.kind == "product" and op.number not in ids
    ]
    new_parts = [
        Part(part_no=op.number)
        for op in plan.items
        if op.kind != "product" and op.number not in ids
    ]
    Product.objects.bulk_create(new_products)
    Part.objects.bulk_create(new_parts)
    ids.update({p.product_no: ("product", p.pk) for p in new_products})
    ids.update({p.part_no: ("part", p.pk) for p in new_parts})
    ProductVersion.objects.bulk_create(
        ProductVersion(
            product_id=ids[op.number][1],
            version=op.version,
            deleted=op.deleted,
            name_company=str(op.values["name"]),
            description=str(op.values["description"]),
            import_log_id=import_id,
        )
        for op in plan.items
        if op.kind == "product"
    )
    PartVersion.objects.bulk_create(
        PartVersion(
            part_id=ids[op.number][1],
            version=op.version,
            deleted=op.deleted,
            part_type=str(op.values["part_type"]),
            name=str(op.values["name"]),
            base_unit=str(op.values["base_unit"]),
            kg_per_base_unit=_dec(op.values["kg_per_base_unit"]),
            material_id=op.values["material_key"],
            supplier_no=op.values["supplier_no"],
            supplier_part_no=op.values["supplier_part_no"],
            import_log_id=import_id,
        )
        for op in plan.items
        if op.kind != "product"
    )
    PartPurchase.objects.bulk_create(
        PartPurchase(
            part_id=ids[op.part_no][1],
            year=op.year,
            version=op.version,
            quantity=Decimal(op.quantity),
            value_eur=Decimal(op.value_eur),
            import_log_id=import_id,
        )
        for op in plan.purchases
    )
    _write_boms(plan, stock, ids, import_id)


def _write_boms(
    plan: Plan, stock: Stock, ids: Mapping[str, tuple[str, uuid.UUID]], import_id: uuid.UUID
) -> None:
    heads: list[BomVersion] = []
    positions: list[BomPosition] = []
    for op in plan.boms:
        known = stock.boms.get(op.parent_no)
        if known is None:
            kind, owner = ids[op.parent_no]
            bom = Bom.objects.create(
                owner_product_id=owner if kind == "product" else None,
                owner_part_id=None if kind == "product" else owner,
            )
            bom_id = bom.pk
        else:
            bom_id = known.bom_id
        head = BomVersion(
            bom_id=bom_id,
            version=op.version,
            base_quantity=Decimal(op.base_quantity),
            import_log_id=import_id,
        )
        heads.append(head)
        positions += [
            BomPosition(
                bom_version=head,
                pos_no=pos,
                part_id=ids[component][1],
                quantity=Decimal(quantity),
                unit=unit,
            )
            for pos, component, quantity, unit in op.positions
        ]
    BomVersion.objects.bulk_create(heads)
    BomPosition.objects.bulk_create(positions)
