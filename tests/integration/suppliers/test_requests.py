"""Requests per product (03 C.4 with C.3 Nr. 4, RZ-41, PSUP of 02 6.2, AU-25, AU-26): preview per
supplier, one open request per supplier and year, item copies, delivery quantities."""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal

import pytest
from django.test import Client
from django.utils import timezone

from co2platform.accounts.models import Organization, User
from co2platform.audit.models import AuditEvent
from co2platform.erp.request_parts import product_parts
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.suppliers.models import DataRequest, DataRequestItem
from co2platform.suppliers.requests import (
    create_product_requests,
    product_request_page,
    quantities_page,
    save_quantities,
)
from tests.builders import active_user, actor_of, ak_020_product, log_in, operator_org

pytestmark = pytest.mark.django_db(transaction=True)


@dataclass(frozen=True)
class World:
    admin: Actor
    member: User
    product_id: uuid.UUID


@pytest.fixture
def world() -> World:
    org = operator_org()
    admin = active_user(org, role="operator_admin", email="admin@example.test")
    member = active_user(org, role="operator_member", email="member@example.test")
    return World(actor_of(admin), member, ak_020_product(actor_of(admin)))


def values(**changed: str) -> dict[str, str]:
    due = timezone.localdate() + dt.timedelta(days=42)
    return {"data_year": "2025", "due_date": due.strftime("%d.%m.%Y"), "message": "", **changed}


def org(name: str) -> Organization:
    return Organization.objects.get(name=name)


def test_the_preview_lists_one_request_per_supplier(world: World) -> None:
    page = product_request_page(actor_of(world.member), world.product_id, data_year=2025)
    assert page.product_no == "PG-4711"
    assert [(r.supplier_name, r.part_nos, r.skip) for r in page.rows] == [
        ("Alu A GmbH", ("T-DECKEL-AL",), ""),
        ("Stahl S GmbH", ("T-ROHLING-ST",), ""),
    ]


def test_create_opens_one_request_per_supplier_with_copies_of_the_parts(world: World) -> None:
    member = actor_of(world.member)
    created = create_product_requests(member, world.product_id, values(message="Bitte bis März."))
    assert [c.supplier_name for c in created] == ["Alu A GmbH", "Stahl S GmbH"]
    with acting_as(member):
        request = DataRequest.objects.get(supplier_org=org("Stahl S GmbH"))
        [item] = DataRequestItem.objects.filter(data_request=request)
    assert (request.status, request.data_year, request.message) == ("open", 2025, "Bitte bis März.")
    assert (item.part_no, item.name, item.base_unit) == ("T-ROHLING-ST", "Rohling Stahl", "H87")
    assert (item.kg_per_base_unit, item.material_id) == (Decimal(10), "steel_unalloyed")
    assert re.fullmatch(r"P-[A-HJ-NP-Z2-9]{6}", item.item_ref)
    assert item.item_units_hint is None
    with acting_as(world.admin):
        event = AuditEvent.objects.get(action="request.created", object_id=request.pk)
    due = (timezone.localdate() + dt.timedelta(days=42)).isoformat()
    assert event.new == {"data_year": 2025, "due_date": due, "items": 1}


def test_a_second_create_skips_every_supplier_and_answers_409(world: World) -> None:
    member = actor_of(world.member)
    create_product_requests(member, world.product_id, values())
    page = product_request_page(member, world.product_id, data_year=2025)
    assert {r.skip for r in page.rows} == {"übersprungen: offene Anfrage für 2025 besteht"}
    with pytest.raises(Conflict) as refused:
        create_product_requests(member, world.product_id, values())
    assert refused.value.code == "ANF_DUPLICATE_OPEN"


def test_an_inactive_supplier_is_skipped(world: World) -> None:
    Organization.objects.filter(name="Alu A GmbH").update(
        status="deactivated", deactivated_at=timezone.now(), deactivation_reason="other"
    )
    created = create_product_requests(actor_of(world.member), world.product_id, values())
    assert [c.supplier_name for c in created] == ["Stahl S GmbH"]


@pytest.mark.parametrize(
    ("field", "value", "text"),
    [
        ("data_year", "1999", "Jahr zwischen 2000"),
        ("data_year", "zwei", "Jahr zwischen 2000"),
        ("due_date", "01.01.2020", "Die Frist muss zwischen"),
        ("due_date", "", "Pflichtwert fehlt."),
        ("message", "a\x00b", "Steuerzeichen"),
        ("message", "x" * 2001, "höchstens 2000 Zeichen"),
    ],
)
def test_wrong_values_are_refused_with_422(world: World, field: str, value: str, text: str) -> None:
    with pytest.raises(ValidationFailed) as refused:
        create_product_requests(actor_of(world.member), world.product_id, values(**{field: value}))
    assert list(refused.value.violations) == [field]
    assert text in refused.value.violations[field]


def test_quantities_show_the_purchase_and_save_a_hint(world: World) -> None:
    member = actor_of(world.member)
    created = create_product_requests(member, world.product_id, values())
    steel = next(c for c in created if c.supplier_name == "Stahl S GmbH")
    page = quantities_page(member, steel.request_id)
    [row] = page.rows
    assert (row.part_no, row.suggestion, row.value) == ("T-ROHLING-ST", "2400", "")
    assert save_quantities(member, steel.request_id, {f"qty-{row.item_id}": "2400"}) == 1
    with acting_as(member):
        assert DataRequestItem.objects.get(pk=row.item_id).item_units_hint == Decimal(2400)
    with acting_as(world.admin):
        event = AuditEvent.objects.get(action="request.updated", object_id=steel.request_id)
    assert event.new == {"item_units_hint.T-ROHLING-ST": "2400"}


def test_quantities_follow_gr_02(world: World) -> None:
    member = actor_of(world.member)
    created = create_product_requests(member, world.product_id, values())
    request_id = created[0].request_id
    [row] = quantities_page(member, request_id).rows
    with pytest.raises(ValidationFailed) as refused:
        save_quantities(member, request_id, {f"qty-{row.item_id}": "1.000"})
    assert "nicht eindeutig" in refused.value.violations[f"qty-{row.item_id}"]
    with pytest.raises(ValidationFailed):
        save_quantities(member, request_id, {f"qty-{row.item_id}": "0"})


def test_a_started_item_takes_no_quantity(world: World) -> None:
    member = actor_of(world.member)
    created = create_product_requests(member, world.product_id, values())
    steel = next(c for c in created if c.supplier_name == "Stahl S GmbH")
    [row] = quantities_page(member, steel.request_id).rows
    supplier = active_user(org("Stahl S GmbH"), role="supplier_admin", email="s@example.test")
    with acting_as(actor_of(supplier)):
        DataRequestItem.objects.filter(pk=row.item_id).update(draft_open=True)
    with pytest.raises(Conflict) as refused:
        save_quantities(member, steel.request_id, {f"qty-{row.item_id}": "5"})
    assert refused.value.code == "ANF_QTY_ITEM_STARTED"


def test_pages_from_the_product_list_to_the_quantities(client: Client, world: World) -> None:
    log_in(client, world.member)
    products = client.get("/operator/products/")
    path = f"/operator/products/{world.product_id}/data-requests/"
    assert products.status_code == 200
    assert f'href="{path}"' in products.text
    form = client.get(path)
    assert "Stahl S GmbH" in form.text
    assert 'id="requests-create"' in form.text
    refused = client.post(path, values(due_date="01.01.2020"))
    assert refused.status_code == 422
    assert "Fehler: " in refused.text
    done = client.post(path, values())
    assert done.status_code == 200
    links = re.findall(r'href="(/operator/data-requests/[0-9a-f-]{36}/quantities/)"', done.text)
    assert len(links) == 2
    quantities = client.get(links[0])
    assert quantities.status_code == 200
    assert 'id="quantities-save"' in quantities.text


def test_a_supplier_gets_404_on_operator_pages(client: Client, world: World) -> None:
    supplier = active_user(org("Stahl S GmbH"), role="supplier_admin", email="s@example.test")
    log_in(client, supplier)
    assert client.get(f"/operator/products/{world.product_id}/data-requests/").status_code == 404


def test_r7a_01_open_items_count_per_supplier_not_across_suppliers(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """02 PSUP: a part that moved to another supplier is requestable there, whatever the old
    supplier has open."""
    member = actor_of(world.member)
    with acting_as(member):
        found = product_parts(world.product_id)
    assert found is not None
    steel = [part for part in found.parts if part.part_no == "T-ROHLING-ST"]
    monkeypatch.setattr(
        "co2platform.suppliers.requests.product_parts",
        lambda _id: dataclasses.replace(found, parts=tuple(steel)),
    )
    first = create_product_requests(member, world.product_id, values())
    assert [c.supplier_name for c in first] == ["Stahl S GmbH"]
    moved = dataclasses.replace(steel[0], supplier_org_id=org("Alu A GmbH").pk)
    monkeypatch.setattr(
        "co2platform.suppliers.requests.product_parts",
        lambda _id: dataclasses.replace(found, parts=(moved,)),
    )
    page = product_request_page(member, world.product_id, data_year=2025)
    assert [(r.supplier_name, r.part_nos, r.skip) for r in page.rows] == [
        ("Alu A GmbH", ("T-ROHLING-ST",), "")
    ]
    created = create_product_requests(member, world.product_id, values())
    assert [c.supplier_name for c in created] == ["Alu A GmbH"]
