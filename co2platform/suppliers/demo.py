"""A small fixed demo dataset (Plan P09b D10): the seed factors as the active factor set, one ERP
import with product PG-4711 and four purchased parts of reference year B, the requests for
PG-4711, one site year and one approved hybrid dataset of S-STAHL. Everything goes through the
services an operator and a supplier use, so the rules, the stamps and the audit apply; the
management command seed_demo and the users of the suppliers come with P11 (the caller gives a
supplier actor per organization)."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from django.utils import timezone

from co2platform.erp.calc_inputs import product_id as product_id_of
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.factors.services import load_seed
from co2platform.factors.sets import activate_factor_set, factor_sets, publish_factor_set
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, NotFound
from co2platform.suppliers.entry import save_entry, save_site_year
from co2platform.suppliers.models import DataRequest, DataRequestItem
from co2platform.suppliers.requests import create_product_requests
from co2platform.suppliers.review import decide_version, submit_part
from co2platform.suppliers.status import Action

DEMO_PRODUCT: Final = "PG-4711"
HYBRID_PART: Final = "T-ROHLING-ST"
PARTS_HEADER: Final = (
    "part_no;part_type;name;description;base_unit;kg_per_base_unit;material;supplier_no;"
    "supplier_name;supplier_country;supplier_part_no;purchase_year;annual_quantity;"
    "annual_value_eur"
)
BOM_HEADER: Final = "parent_no;pos_no;component_no;quantity;unit;base_quantity"
# part, name, kg per piece, material, supplier, purchase quantity and value in year B
PARTS: Final = (
    ("T-ROHLING-ST", "Rohling Stahl", "10", "steel_unalloyed", "S-STAHL", "2400", "86400"),
    ("T-DECKEL-AL", "Deckel Alu", "2", "aluminium_primary", "S-ALU", "2400", "19200"),
    ("T-WELLE-ST", "Welle Stahl", "4", "steel_unalloyed", "S-STAHL", "1000", "12000"),
    ("T-KABEL-CU", "Kabel Kupfer", "0.5", "copper_primary", "S-KUPFER", "500", "2500"),
)
SUPPLIERS: Final = {
    "S-STAHL": "Stahl S GmbH",
    "S-ALU": "Alu A GmbH",
    "S-KUPFER": "Kupfer K GmbH",
}
BOM: Final = (
    "PG-4711;10;T-ROHLING-ST;1;H87;1",
    "PG-4711;20;T-DECKEL-AL;1;H87;1",
    "PG-4711;30;T-WELLE-ST;1;H87;1",
)
# 03 E.2: a site year with finished values, mass key, total output 1 000 000 kg.
SITE_YEAR: Final = {
    "site_ref": "Hauptstandort",
    "country": "DE",
    "site_scope1": "500000",
    "site_scope2_location": "300000",
    "allocation_key": "mass",
    "total_output": "1000000",
    "scrap_allowance_percent": "2,5",
}


@dataclass(frozen=True, slots=True)
class Demo:
    """What the demo created: reference year B, the active factor set, the product and the
    approved hybrid version of T-ROHLING-ST."""

    data_year: int
    factor_set_version_id: uuid.UUID
    product_id: uuid.UUID
    dataset_version_id: uuid.UUID


def reference_year() -> int:
    """B of 05 9.1 for the demo: the last full calendar year (03 C.4 offers it as default)."""
    return timezone.localdate().year - 1


def erp_files(year: int) -> tuple[Upload, Upload]:
    """The two ERP files of 03 B.6: PG-4711 with three parts, T-KABEL-CU only purchased."""
    lines = [
        "PG-4711;product;Pumpengehäuse;;H87;;;;;;;;;",
        *(
            f"{part};purchased;{name};;H87;{kg};{material};{supplier};{SUPPLIERS[supplier]};DE;;"
            f"{year};{quantity};{value}"
            for part, name, kg, material, supplier, quantity, value in PARTS
        ),
    ]
    parts = "\r\n".join([PARTS_HEADER, *lines, ""]).encode()
    bom = "\r\n".join([BOM_HEADER, *BOM, ""]).encode()
    return Upload("parts.csv", parts), Upload("bom.csv", bom)


def _active_seed(admin: Actor) -> uuid.UUID:
    load_seed(admin)
    seed = next(row.id for row in factor_sets(admin).rows if row.factor_set_id == "SEED")
    publish_factor_set(admin, seed)
    activate_factor_set(admin, seed, hints_checked=True)
    return seed


def _hybrid_rohling(supplier: Actor, request_id: uuid.UUID, item_id: uuid.UUID) -> uuid.UUID:
    """03 E.2 to E.8: site year, path hybrid_site, 10 kg of the 1 000 000 kg output, one line
    of 10.2 kg steel (2 % scrap, within the allowance of 2.5 %), submitted."""
    save_site_year(supplier, request_id, {**SITE_YEAR, "lock_version": "0"})

    def step(name: str, version: int, **values: str) -> int:
        form = {"action": "next", "lock_version": str(version), **values}
        return save_entry(supplier, request_id, item_id, name, form).lock_version

    version = step("path", 0, entry_path="hybrid_site")
    version = step("share", version, part_output="10", units_per_year="1000")
    lines = {"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "10,2"}
    version = step("materials", version, **lines)
    form = {"lock_version": str(version), "confirmed": "1"}
    return submit_part(supplier, request_id, item_id, form).version_id


def build_demo(admin: Actor, supplier_member: Callable[[uuid.UUID], Actor]) -> Demo:
    """The demo dataset for an empty platform whose operator setup is complete; `admin` is an
    operator_admin, `supplier_member` gives an active supplier user of an organization. Raises
    Conflict if the ERP import is refused (the data exist already)."""
    year = reference_year()
    seed = _active_seed(admin)
    parts, bom = erp_files(year)
    result = apply_erp_import(admin, check_erp_import(admin, parts=parts, bom=bom))
    if result.code is not None:
        raise Conflict(result.code)
    with acting_as(admin):
        product_id = product_id_of(DEMO_PRODUCT)
    if product_id is None:
        raise NotFound()
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    created = create_product_requests(
        admin, product_id, {"data_year": str(year), "due_date": due, "message": ""}
    )
    request_id = next(c.request_id for c in created if c.supplier_name == SUPPLIERS["S-STAHL"])
    with acting_as(admin):
        org_id = DataRequest.objects.get(pk=request_id).supplier_org_id
        item_id = DataRequestItem.objects.get(data_request_id=request_id, part_no=HYBRID_PART).pk
    version_id = _hybrid_rohling(supplier_member(org_id), request_id, item_id)
    decide_version(admin, version_id, Action.APPROVE, {})
    return Demo(year, seed, product_id, version_id)
