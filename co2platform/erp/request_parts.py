"""ERP reads for data requests (03 C.4, C.3 Nr. 4): products, the requestable purchased parts of
a product and the purchase quantity of a year; suppliers imports no erp model (06 5.4).

Callers are inside acting_as (operator, RLS K2). "Live" is the highest version that is not
deleted, as in calc_inputs, at the time of the call.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from django.utils import timezone

from co2platform.calc.types import PartType
from co2platform.erp import models as erp
from co2platform.erp.calc_inputs import _live, product_inputs


@dataclass(frozen=True, slots=True)
class ProductRow:
    product_id: uuid.UUID
    product_no: str
    name: str


@dataclass(frozen=True, slots=True)
class RequestablePart:
    """The copy a request item takes of the part (02 OB-11) and the supplier it belongs to."""

    part_id: uuid.UUID
    part_no: str
    name: str
    base_unit: str
    kg_per_base_unit: Decimal | None
    material_key: str | None
    supplier_part_no: str | None
    supplier_org_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ProductParts:
    product: ProductRow
    parts: tuple[RequestablePart, ...]


def product_list() -> tuple[ProductRow, ...]:
    """Live products by number."""
    versions = _live(
        erp.ProductVersion.objects.select_related("product"), "product_id", timezone.now()
    )
    rows = (ProductRow(v.product_id, v.product.product_no, v.name_company) for v in versions)
    return tuple(sorted(rows, key=lambda row: row.product_no))


def product_parts(product_id: uuid.UUID) -> ProductParts | None:
    """The live purchased parts with a supplier in the resolved BOM of the product (C.4 Nr. 1);
    None if the product does not live."""
    now = timezone.now()
    product = next((p for p in product_list() if p.product_id == product_id), None)
    inputs = None if product is None else product_inputs(product.product_no, now)
    if product is None or inputs is None:
        return None
    orgs = {
        part.part_id: uuid.UUID(part.supplier_id)
        for part in inputs.parts
        if part.part_type is PartType.PURCHASED and part.supplier_id is not None
    }
    versions = _live(
        erp.PartVersion.objects.filter(part__part_no__in=orgs).select_related("part"),
        "part_id",
        now,
    )
    parts = (
        RequestablePart(
            part_id=v.part_id,
            part_no=v.part.part_no,
            name=v.name,
            base_unit=v.base_unit,
            kg_per_base_unit=v.kg_per_base_unit,
            material_key=v.material_id,
            supplier_part_no=v.supplier_part_no,
            supplier_org_id=orgs[v.part.part_no],
        )
        for v in versions
    )
    return ProductParts(product, tuple(sorted(parts, key=lambda part: part.part_no)))


def purchase_quantities(part_ids: Collection[uuid.UUID], year: int) -> dict[uuid.UUID, Decimal]:
    """The purchase quantity per part in the year, the suggestion of C.3 Nr. 4."""
    rows = erp.PartPurchase.objects.filter(part_id__in=part_ids, year=year)
    return {row.part_id: row.quantity for row in _live(rows, "part_id", timezone.now())}
