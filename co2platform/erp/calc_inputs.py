"""ERP inputs of a run (05 2.1-2.5, 2.12; 06 `calc_*_inputs`): per row the highest version with
recorded_at <= cutoff, a deleted one counts as absent; returned as calc types, so calc stays pure.

Keys (Plan P06b D17): part_id = part_no, product_id and bom_id = number of the BOM owner (a number
is either a product or a part, 03 B.3), supplier_id = str(supplier_org_id). Tuples are sorted by
key; timestamps are the stored tz-aware UTC values. Callers are inside acting_as (operator, RLS K2).

Known limit (K81-07): product_inputs and purchase_inputs each load every live BOM with all its
positions, one query per call. A run over all products (P09) would repeat that once per product;
P09 decides on a collecting loader when it builds the run, with product_numbers for the list.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.db.models import Model, QuerySet

from co2platform.calc.types import Bom, BomPosition, Part, PartType, Product, Purchase, Supplier
from co2platform.erp import models as erp


@dataclass(frozen=True, slots=True)
class ProductInputs:
    """One product with every BOM and part reachable from it at the cutoff (05 2.4)."""

    product: Product
    boms: tuple[Bom, ...]
    parts: tuple[Part, ...]


@dataclass(frozen=True, slots=True)
class PurchaseInputs:
    """Purchases of a year and their parts (05 2.12); total = sum of value_eur (Q-52)."""

    purchases: tuple[Purchase, ...]
    procurement_total_eur: Decimal | None
    parts: tuple[Part, ...]


@dataclass(frozen=True, slots=True)
class PartRef:
    """The keys a stored run position names (04 runs_position_result): the part, its version at
    the cutoff (None if that version is deleted) and the base unit of that version."""

    part_id: uuid.UUID
    version: int | None
    unit: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductFacts:
    """Number and texts of a product version, as a PACT file names them (05 13.2)."""

    product_no: str
    name_company: str
    description: str


def _live[M: Model](rows: QuerySet[M], key: str, cutoff: datetime) -> list[M]:
    """Highest version per key with recorded_at <= cutoff, without the deleted ones."""
    latest = rows.filter(recorded_at__lte=cutoff).order_by(key, "-version").distinct(key)
    return list(rows.filter(pk__in=latest.values("pk"), deleted=False))


def _owner(bom: erp.Bom) -> str:
    """The number of the product or part owning the BOM (exactly one, CHECK of 04)."""
    product, part = bom.owner_product, bom.owner_part
    return product.product_no if product else part.part_no if part else ""


def _boms(cutoff: datetime) -> dict[str, Bom]:
    versions = _live(
        erp.BomVersion.objects.select_related("bom__owner_product", "bom__owner_part"),
        "bom_id",
        cutoff,
    )
    positions: dict[object, list[BomPosition]] = defaultdict(list)
    rows = erp.BomPosition.objects.filter(bom_version__in=versions).select_related("part")
    for row in rows:
        positions[row.bom_version_id].append(
            BomPosition(
                pos_no=row.pos_no, part_id=row.part.part_no, quantity=row.quantity, unit=row.unit
            )
        )
    return {
        _owner(version.bom): Bom(
            bom_id=_owner(version.bom),
            base_quantity=version.base_quantity,
            positions=tuple(sorted(positions[version.pk], key=lambda p: p.pos_no)),
        )
        for version in versions
    }


def _supplier_orgs(cutoff: datetime) -> dict[str, str]:
    numbers = _live(erp.SupplierNumber.objects.all(), "supplier_no", cutoff)
    return {number.supplier_no: str(number.supplier_org_id) for number in numbers}


def _parts(part_nos: Collection[str], cutoff: datetime, boms: Collection[str]) -> tuple[Part, ...]:
    """Parts at the cutoff; unit_history ascending with every change of the base unit (05 2.4)."""
    rows = erp.PartVersion.objects.filter(recorded_at__lte=cutoff, part__part_no__in=part_nos)
    history: dict[str, list[erp.PartVersion]] = defaultdict(list)
    for row in rows.select_related("part").order_by("part__part_no", "version"):
        history[row.part.part_no].append(row)
    orgs = _supplier_orgs(cutoff)
    parts: list[Part] = []
    for part_no, versions in sorted(history.items()):
        last = versions[-1]
        if last.deleted:
            continue
        units: list[tuple[datetime, str]] = []
        for version in versions:
            if not units or units[-1][1] != version.base_unit:
                units.append((version.recorded_at, version.base_unit))
        parts.append(
            Part(
                part_id=part_no,
                part_type=PartType(last.part_type),
                base_unit=last.base_unit,
                kg_per_base_unit=last.kg_per_base_unit,
                material=last.material_id,
                supplier_id=orgs.get(last.supplier_no or ""),
                bom_id=part_no if part_no in boms else None,
                unit_history=tuple(units),
            )
        )
    return tuple(parts)


def _reachable(root: str, boms: dict[str, Bom]) -> tuple[set[str], set[str]]:
    """BOM owners and component numbers below the root; a cycle stops at a seen BOM."""
    seen: set[str] = set()
    parts: set[str] = set()
    todo = [root]
    while todo:
        bom = boms.get(todo.pop())
        if bom is None or bom.bom_id in seen:
            continue
        seen.add(bom.bom_id)
        for position in bom.positions:
            parts.add(position.part_id)
            todo.append(position.part_id)
    return seen, parts


def product_numbers(cutoff: datetime) -> tuple[str, ...]:
    """The numbers of the products that live at the cutoff, sorted: the list "all products" of a
    run, so P09 needs no query on erp.models of its own (K81-07)."""
    versions = _live(erp.ProductVersion.objects.select_related("product"), "product_id", cutoff)
    return tuple(sorted(version.product.product_no for version in versions))


def product_no(product_id: uuid.UUID) -> str | None:
    """The number of a product (one query); None for an unknown id. The run reads it here so
    that runs needs no query on erp.models of its own (K81-07, K85-05)."""
    return erp.Product.objects.filter(pk=product_id).values_list("product_no", flat=True).first()


def product_facts(product_id: uuid.UUID, cutoff: datetime) -> ProductFacts | None:
    """The live product version at the cutoff (one query); None without one (Plan P10b)."""
    versions = _live(
        erp.ProductVersion.objects.filter(product_id=product_id).select_related("product"),
        "product_id",
        cutoff,
    )
    if not versions:
        return None
    version = versions[0]
    return ProductFacts(
        product_no=version.product.product_no,
        name_company=version.name_company,
        description=version.description,
    )


def product_id(number: str) -> uuid.UUID | None:
    """The id of a product by its number (one query); None for an unknown number. The demo
    generator reads it here instead of through erp.models."""
    return erp.Product.objects.filter(product_no=number).values_list("pk", flat=True).first()


def part_refs(part_nos: Collection[str], cutoff: datetime) -> dict[str, PartRef]:
    """Per part number the highest version recorded up to the cutoff, one query; the run writes
    them into its position rows (Plan P09b D3)."""
    rows = (
        erp.PartVersion.objects.filter(part__part_no__in=part_nos, recorded_at__lte=cutoff)
        .order_by("part_id", "-version")
        .distinct("part_id")
        .values_list("part__part_no", "part_id", "version", "deleted", "base_unit")
    )
    return {
        part_no: PartRef(part_id, None if deleted else version, unit)
        for part_no, part_id, version, deleted, unit in rows
    }


def product_inputs(product_no: str, cutoff: datetime) -> ProductInputs | None:
    """None if the product has no live version at the cutoff; a product without a live BOM gets
    root_bom_id = product_no and no BOM, so calc answers BOM_EMPTY_ROOT (05 4)."""
    versions = _live(
        erp.ProductVersion.objects.filter(product__product_no=product_no), "product_id", cutoff
    )
    if not versions:
        return None
    boms = _boms(cutoff)
    seen, part_nos = _reachable(product_no, boms)
    return ProductInputs(
        product=Product(product_id=product_no, root_bom_id=product_no),
        boms=tuple(boms[key] for key in sorted(seen)),
        parts=_parts(part_nos, cutoff, boms),
    )


def purchase_inputs(year: int, cutoff: datetime) -> PurchaseInputs:
    rows = _live(
        erp.PartPurchase.objects.filter(year=year).select_related("part"), "part_id", cutoff
    )
    purchases = sorted(
        (
            Purchase(part_id=row.part.part_no, quantity=row.quantity, value_eur=row.value_eur)
            for row in rows
        ),
        key=lambda p: p.part_id,
    )
    total = sum((p.value_eur for p in purchases), Decimal(0)) if purchases else None
    boms = _boms(cutoff)
    return PurchaseInputs(
        purchases=tuple(purchases),
        procurement_total_eur=total,
        parts=_parts({p.part_id for p in purchases}, cutoff, boms),
    )


def supplier_inputs(cutoff: datetime) -> tuple[Supplier, ...]:
    """Country and producer flag per supplier organization (05 2.5)."""
    rows = _live(erp.SupplierVersion.objects.all(), "supplier_org_id", cutoff)
    return tuple(
        sorted(
            (
                Supplier(
                    supplier_id=str(row.supplier_org_id),
                    country=row.country,
                    is_material_producer=row.is_material_producer,
                )
                for row in rows
            ),
            key=lambda s: s.supplier_id,
        )
    )
