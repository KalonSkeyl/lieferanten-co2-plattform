"""Requests per product (03 C.4 with C.3 Nr. 4; 02 RZ-41 PSUP, RZ-105 QREQ; AU-25, AU-26).

One request per supplier of the product's purchased parts, with a copy of each part (02 OB-11);
no e-mail yet (P07a D7). Values come in as plain strings so a later CSV path can reuse
clean_request and clean_quantity row by row.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from django.utils import timezone

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.erp.request_parts import (
    ProductParts,
    RequestablePart,
    product_list,
    product_parts,
    purchase_quantities,
)
from co2platform.platform import csvio
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.suppliers.models import DataRequest, DataRequestItem, DatasetVersion

FIRST_YEAR: Final = 2000
DUE_MIN_DAYS: Final = 7
DUE_MAX_DAYS: Final = 365
DUE_DEFAULT_DAYS: Final = 42
MESSAGE_MAX: Final = 2000
QUANTITY_MIN: Final = Decimal("0.000001")
QUANTITY_MAX: Final = Decimal(10) ** 9
ITEM_REF_ALPHABET: Final = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
YEAR: Final = re.compile(r"[0-9]{4}")
DATE: Final = re.compile(r"([0-9]{2})\.([0-9]{2})\.([0-9]{4})")
TEXTS: Final[Mapping[str, str]] = {
    "VAL_REQUIRED": "Pflichtwert fehlt.",
    "VAL_YEAR": csvio.TEXTS["VAL_YEAR"],
    "VAL_DATE": csvio.TEXTS["VAL_DATE"],
    "VAL_TEXT_LENGTH": "{label}: Geben Sie höchstens {max} Zeichen ein.",
    "VAL_TEXT_CONTROL_CHAR": csvio.TEXTS["VAL_TEXT_CONTROL_CHAR"],
    "ANF_DUE_DATE_RANGE": "Die Frist muss zwischen {min} und {max} liegen.",
    "ANF_DUPLICATE_OPEN": (
        "Für jeden Lieferanten dieses Produkts gibt es schon eine offene Anfrage."
    ),
    "ANF_SUPPLIER_INACTIVE": "Für deaktivierte Lieferanten können keine Anfragen erstellt werden.",
    "ANF_PART_NOT_ELIGIBLE": "Das Produkt hat keine anfragbaren Kaufteile.",
    "ANF_CLOSED": "Diese Anfrage ist abgeschlossen. Erstellen Sie eine neue Anfrage.",
    "ANF_QTY_ITEM_STARTED": (
        "Teil {part_no}: Der Lieferant hat schon begonnen; die Liefermenge lässt sich nicht mehr"
        " vorbelegen."
    ),
}
SKIP_TEXTS: Final[Mapping[str, str]] = {
    "ANF_SUPPLIER_INACTIVE": "übersprungen: Lieferant inaktiv",
    "ANF_DUPLICATE_OPEN": "übersprungen: offene Anfrage für {year} besteht",
    "ANF_PART_NOT_ELIGIBLE": "übersprungen: keine anfragbaren Teile",
}


@dataclass(frozen=True, slots=True)
class RequestValues:
    data_year: int
    due_date: dt.date
    message: str


@dataclass(frozen=True, slots=True)
class PreviewRow:
    supplier_org_id: uuid.UUID
    supplier_name: str
    parts: tuple[RequestablePart, ...]
    skip_code: str | None
    data_year: int

    @property
    def part_nos(self) -> tuple[str, ...]:
        return tuple(part.part_no for part in self.parts)

    @property
    def skip(self) -> str:
        code = self.skip_code
        return "" if code is None else SKIP_TEXTS[code].format(year=self.data_year)


@dataclass(frozen=True, slots=True)
class ProductRequestPage:
    product_id: uuid.UUID
    product_no: str
    product_name: str
    data_year: int
    due_date: str
    rows: tuple[PreviewRow, ...]

    @property
    def creatable(self) -> int:
        return sum(1 for row in self.rows if row.skip_code is None)


@dataclass(frozen=True, slots=True)
class CreatedRequest:
    request_id: uuid.UUID
    supplier_name: str
    items: int


@dataclass(frozen=True, slots=True)
class QuantityRow:
    item_id: uuid.UUID
    part_no: str
    name: str
    base_unit: str
    suggestion: str
    value: str
    started: bool


@dataclass(frozen=True, slots=True)
class QuantitiesPage:
    request_id: uuid.UUID
    supplier_name: str
    data_year: int
    rows: tuple[QuantityRow, ...]


def plain(value: Decimal | None) -> str:
    """A stored number as the form shows it: decimal comma, no trailing zeros (GR-02)."""
    return "" if value is None else format(value.normalize(), "f").replace(".", ",")


def show_date(value: dt.date) -> str:
    return value.strftime("%d.%m.%Y")


def clean_request(values: Mapping[str, str], *, today: dt.date) -> RequestValues:
    """Data year, due date and message of 03 C.3; every wrong field at once, one text each."""
    errors: dict[str, str] = {}
    year_text = values.get("data_year", "").strip()
    year = int(year_text) if YEAR.fullmatch(year_text) else 0
    if not FIRST_YEAR <= year <= today.year:
        errors["data_year"] = TEXTS["VAL_YEAR"].format(
            label="Datenjahr", min=FIRST_YEAR, max=today.year
        )
    due = _date(values.get("due_date", ""), today=today, errors=errors)
    message = values.get("message", "")
    if csvio.has_control_character(message, allow="\t\r\n"):
        errors["message"] = TEXTS["VAL_TEXT_CONTROL_CHAR"]
    elif len(message) > MESSAGE_MAX:
        errors["message"] = TEXTS["VAL_TEXT_LENGTH"].format(label="Nachricht", max=MESSAGE_MAX)
    if errors or due is None:
        raise ValidationFailed(errors)
    return RequestValues(year, due, message.strip())


def _date(text: str, *, today: dt.date, errors: dict[str, str]) -> dt.date | None:
    low, high = today + dt.timedelta(days=DUE_MIN_DAYS), today + dt.timedelta(days=DUE_MAX_DAYS)
    found = DATE.fullmatch(text.strip())
    if not text.strip():
        errors["due_date"] = TEXTS["VAL_REQUIRED"]
        return None
    try:
        day = None if found is None else dt.date(*(int(found[n]) for n in (3, 2, 1)))
    except ValueError:
        day = None
    if day is None:
        errors["due_date"] = TEXTS["VAL_DATE"].format(
            label="Frist", min=show_date(low), max=show_date(high)
        )
    elif not low <= day <= high:
        errors["due_date"] = TEXTS["ANF_DUE_DATE_RANGE"].format(
            min=show_date(low), max=show_date(high)
        )
        return None
    return day


def clean_quantity(text: str) -> Decimal | None:
    """The delivery quantity of a position (C.3 `item_units_hint`, GR-02 Menge); empty is None."""
    if not text.strip():
        return None
    return csvio.parse_number(text, scale=6, minimum=QUANTITY_MIN, maximum=QUANTITY_MAX)


def product_rows(actor: Actor) -> tuple[tuple[uuid.UUID, str, str], ...]:
    """The live products with their request link (entry of C.4 Nr. 1)."""
    authorize(actor, "RZ-41")
    with acting_as(actor):
        return tuple((row.product_id, row.product_no, row.name) for row in product_list())


def product_request_page(
    actor: Actor, product_id: uuid.UUID, *, data_year: int | None = None
) -> ProductRequestPage:
    """C.4 Nr. 2 and 3: defaults and the preview per supplier."""
    authorize(actor, "RZ-41")
    today = timezone.localdate()
    year = today.year - 1 if data_year is None else data_year
    with acting_as(actor):
        found = _product(product_id)
        rows = _preview(found, year, lock=False)
    due = show_date(today + dt.timedelta(days=DUE_DEFAULT_DAYS))
    product = found.product
    return ProductRequestPage(product_id, product.product_no, product.name, year, due, rows)


def create_product_requests(
    actor: Actor, product_id: uuid.UUID, values: Mapping[str, str]
) -> tuple[CreatedRequest, ...]:
    """C.4 Nr. 5: every request of the preview in one transaction, PSUP under the row locks of
    the supplier organizations; with nothing to create a 409 with the code of the first skip."""
    authorize(actor, "RZ-41")
    cleaned = clean_request(values, today=timezone.localdate())
    created: list[CreatedRequest] = []
    with acting_as(actor):
        rows = _preview(_product(product_id), cleaned.data_year, lock=True)
        if all(row.skip_code is not None for row in rows):
            code = rows[0].skip_code if rows else "ANF_PART_NOT_ELIGIBLE"
            raise Conflict(code, text=TEXTS[str(code)])
        for row in rows:
            if row.skip_code is None:
                created.append(_create(actor, row, cleaned))
    return tuple(created)


def _product(product_id: uuid.UUID) -> ProductParts:
    found = product_parts(product_id)
    if found is None:
        raise NotFound()
    return found


def _preview(found: ProductParts, year: int, *, lock: bool) -> tuple[PreviewRow, ...]:
    by_org: dict[uuid.UUID, list[RequestablePart]] = defaultdict(list)
    for part in found.parts:
        by_org[part.supplier_org_id].append(part)
    states = accounts.supplier_states(by_org, lock=lock)
    open_orgs = set(
        DataRequest.objects.filter(
            supplier_org_id__in=by_org, data_year=year, status="open"
        ).values_list("supplier_org_id", flat=True)
    )
    # PSUP and the index of the items hold per supplier: a part that moved is free at the new one
    taken = set(
        DataRequestItem.objects.filter(
            part_id__in=[p.part_id for p in found.parts], data_year=year, cancelled_at=None
        ).values_list("supplier_org_id", "part_id")
    )
    rows = []
    for org_id, parts in by_org.items():
        state = states.get(org_id)
        if state is None:
            continue
        free = tuple(part for part in parts if (org_id, part.part_id) not in taken)
        code = (
            "ANF_SUPPLIER_INACTIVE"
            if not state.active
            else "ANF_DUPLICATE_OPEN"
            if org_id in open_orgs
            else "ANF_PART_NOT_ELIGIBLE"
            if not free
            else None
        )
        rows.append(PreviewRow(org_id, state.name, free or tuple(parts), code, year))
    return tuple(sorted(rows, key=lambda row: (row.supplier_name, row.supplier_org_id)))


def _create(actor: Actor, row: PreviewRow, values: RequestValues) -> CreatedRequest:
    request = DataRequest.objects.create(
        supplier_org_id=row.supplier_org_id,
        data_year=values.data_year,
        due_date=values.due_date,
        message=values.message,
    )
    refs = _item_refs(len(row.parts))
    DataRequestItem.objects.bulk_create(
        DataRequestItem(
            supplier_org_id=row.supplier_org_id,
            data_request=request,
            item_ref=ref,
            data_year=values.data_year,
            part_id=part.part_id,
            part_no=part.part_no,
            name=part.name,
            base_unit=part.base_unit,
            kg_per_base_unit=part.kg_per_base_unit,
            material_id=part.material_key,
            supplier_part_no=part.supplier_part_no,
        )
        for ref, part in zip(refs, row.parts, strict=True)
    )
    audit.record(
        action="request.created",
        object_type="data_request",
        object_id=request.pk,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        supplier_org_id=row.supplier_org_id,
        new={
            "data_year": values.data_year,
            "due_date": values.due_date.isoformat(),
            "items": len(row.parts),
        },
    )
    return CreatedRequest(request.pk, row.supplier_name, len(row.parts))


def _item_refs(count: int) -> list[str]:
    """Distinct position ids `P-` and six characters without I, O, 0, 1 (03 1.4)."""
    refs: set[str] = set()
    while len(refs) < count:
        refs.add("P-" + "".join(secrets.choice(ITEM_REF_ALPHABET) for _ in range(6)))
    return sorted(refs)


def quantities_page(actor: Actor, request_id: uuid.UUID) -> QuantitiesPage:
    """C.3 Nr. 4 for one request: suggestion = purchase quantity of the data year."""
    authorize(actor, "RZ-105")
    with acting_as(actor):
        request, items = _request_items(request_id)
        suggestions = purchase_quantities([item.part_id for item in items], request.data_year)
        started = _started(items)
        names = accounts.supplier_states([request.supplier_org_id], lock=False)
    rows = tuple(
        QuantityRow(
            item.pk,
            item.part_no,
            item.name,
            item.base_unit,
            plain(suggestions.get(item.part_id)),
            plain(item.item_units_hint),
            item.pk in started,
        )
        for item in items
    )
    name = names[request.supplier_org_id].name
    return QuantitiesPage(request.pk, name, request.data_year, rows)


def save_quantities(actor: Actor, request_id: uuid.UUID, values: Mapping[str, str]) -> int:
    """RZ-105 QREQ: the quantities of the form, all or nothing; returns the changed count."""
    authorize(actor, "RZ-105")
    with acting_as(actor):
        request, items = _request_items(request_id)
        if request.status != "open":
            raise Conflict("ANF_CLOSED", text=TEXTS["ANF_CLOSED"])
        errors: dict[str, str] = {}
        changed: dict[DataRequestItem, Decimal | None] = {}
        for item in items:
            field = f"qty-{item.pk}"
            if field not in values:
                continue
            try:
                value = clean_quantity(values[field])
            except csvio.NumberError as error:
                errors[field] = error.text
                continue
            if value != item.item_units_hint:
                changed[item] = value
        if errors:
            raise ValidationFailed(errors)
        started = _started(list(changed))
        for item in changed:
            if item.pk in started:
                text = TEXTS["ANF_QTY_ITEM_STARTED"].format(part_no=item.part_no)
                raise Conflict("ANF_QTY_ITEM_STARTED", text=text)
        for item, value in changed.items():
            DataRequestItem.objects.filter(pk=item.pk).update(item_units_hint=value)
        if changed:
            audit.record(
                action="request.updated",
                object_type="data_request",
                object_id=request.pk,
                actor_user_id=actor.user_id,
                actor_org_id=actor.org_id,
                supplier_org_id=request.supplier_org_id,
                new={f"item_units_hint.{i.part_no}": plain(v) for i, v in changed.items()},
            )
    return len(changed)


def _request_items(request_id: uuid.UUID) -> tuple[DataRequest, list[DataRequestItem]]:
    request = DataRequest.objects.filter(pk=request_id).first()
    if request is None:
        raise NotFound()
    items = DataRequestItem.objects.filter(data_request=request, cancelled_at=None)
    return request, list(items.order_by("part_no"))


def _started(items: list[DataRequestItem]) -> set[uuid.UUID]:
    """Not `requested` any more (F02-42): a draft or a version exists."""
    with_version = set(
        DatasetVersion.objects.filter(data_request_item__in=items).values_list(
            "data_request_item_id", flat=True
        )
    )
    return {item.pk for item in items if item.draft_open or item.pk in with_version}
