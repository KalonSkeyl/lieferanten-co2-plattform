"""Supplier ranking by purchase value (03 C.2, AK-060, AK-061; 05 9.2), live from the ERP data."""

from __future__ import annotations

import uuid
from decimal import Context, Decimal, localcontext

import pytest
from django.test import Client

from co2platform.accounts.models import Configuration, Organization, User
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.erp.request_parts import supplier_purchases
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Forbidden
from co2platform.suppliers.demo import build_demo
from co2platform.suppliers.ranking import supplier_ranking
from tests.builders import (
    ERP_PARTS_HEADER,
    active_user,
    actor_of,
    csv_file,
    log_in,
    operator_org,
    supplier_org,
)

pytestmark = pytest.mark.django_db(transaction=True)


def part(no: str, supplier_no: str, name: str, value: str) -> str:
    """A purchased part of the supplier; an empty value means no purchase in 2025."""
    purchase = f"2025;10;{value}" if value else ";;"
    return f"{no};purchased;Teil {no};;H87;;;{supplier_no};{name};DE;;{purchase}"


def import_parts(admin: Actor, *lines: str) -> None:
    import_id = check_erp_import(
        admin, parts=Upload("parts.csv", csv_file(ERP_PARTS_HEADER, *lines)), bom=None
    )
    assert apply_erp_import(admin, import_id).code is None


def top_n(admin: Actor, n: int) -> None:
    with acting_as(admin):
        Configuration.objects.create(
            version=1,
            company_name="Betreiber Test",
            company_ids=["urn:pact:example.test:company:1"],
            company_domain="example.test",
            contact_email="co2@example.test",
            contact_label="CO2-Team",
            top_supplier_n=n,
        )


@pytest.fixture
def member() -> User:
    org = operator_org()
    active_user(org, role="operator_admin", email="admin@example.test")
    return active_user(org, role="operator_member", email="member@example.test")


def admin_of(member: User) -> Actor:
    return actor_of(User.objects.get(org=member.org, role="operator_admin"))


def test_ak_060_ranks_top_n_unranked_and_without_purchase(member: User) -> None:
    admin = admin_of(member)
    import_parts(
        admin,
        part("T-A1", "S-A", "Alpha Teile GmbH", "300000"),
        part("T-A2", "S-A", "Alpha Teile GmbH", "200000"),
        part("T-B1", "S-B", "Beta Teile GmbH", "300000"),
        part("T-C1", "S-C", "Gamma Teile GmbH", "0"),
        part("T-D1", "S-D", "Delta Teile GmbH", ""),
    )
    top_n(admin, 2)
    page = supplier_ranking(actor_of(member), year=None)
    assert (page.year, page.years, page.top_n, page.top_share) == (2025, (2025,), 2, "100,0")
    assert [(r.rank, r.supplier_no, r.top, r.parts) for r in page.rows] == [
        ("1", "S-A", True, 2),
        ("2", "S-B", True, 1),
        ("nicht gereiht", "S-C", False, 1),
        ("kein Einkauf", "S-D", False, 0),
    ]
    assert [(r.value_eur, r.share, r.cumulative) for r in page.rows[:2]] == [
        ("500 000,00", "62,5", "62,5"),
        ("300 000,00", "37,5", "100,0"),
    ]
    assert page.rows[3].name == "Delta Teile GmbH"


def test_ak_061_a_tie_puts_the_lower_supplier_number_first(member: User) -> None:
    import_parts(
        admin_of(member),
        part("T-1", "S-200", "Zweihundert GmbH", "1000"),
        part("T-2", "S-100", "Einhundert GmbH", "1000"),
    )
    page = supplier_ranking(actor_of(member), year=2025)
    assert [(r.rank, r.supplier_no) for r in page.rows] == [("1", "S-100"), ("2", "S-200")]
    assert page.top_n == 20


def test_the_sums_of_the_purchase_values_are_exact_in_any_ambient_context(member: User) -> None:
    """05 11 (E6): the sum per supplier runs in CALC_CONTEXT, not in the ambient precision."""
    import_parts(
        admin_of(member),
        part("T-1", "S-A", "Alpha Teile GmbH", "100000.01"),
        part("T-2", "S-A", "Alpha Teile GmbH", "200000.02"),
    )
    with acting_as(actor_of(member)), localcontext(Context(prec=6)):
        bought = supplier_purchases(2025)
    assert list(bought.values.values()) == [Decimal("300000.03")]


def test_a_year_without_purchases_ranks_nobody(member: User) -> None:
    supplier_org("Ohne Einkauf GmbH")
    page = supplier_ranking(actor_of(member), year=None)
    assert (page.year, page.top_share) == (None, "")
    assert [(r.rank, r.name) for r in page.rows] == [("kein Einkauf", "Ohne Einkauf GmbH")]


def test_a_supplier_may_not_see_the_ranking(member: User) -> None:
    supplier = active_user(supplier_org(), role="supplier_admin", email="s@example.test")
    with pytest.raises(Forbidden):
        supplier_ranking(actor_of(supplier), year=None)


def test_the_page_shows_the_header_of_ak_060(member: User, client: Client) -> None:
    admin = admin_of(member)
    import_parts(
        admin,
        part("T-A1", "S-A", "Alpha Teile GmbH", "500000"),
        part("T-B1", "S-B", "Beta Teile GmbH", "300000"),
    )
    top_n(admin, 2)
    log_in(client, member)
    response = client.get("/operator/suppliers/?year=2025")
    assert response.status_code == 200
    text = response.content.decode()
    assert "Top-2 decken 100,0 % des Einkaufswerts der erfassten Kaufteile 2025 ab." in text
    assert "Alpha Teile GmbH" in text
    assert client.get("/operator/suppliers/?year=abc").status_code == 200


def test_shares_without_an_exact_first_place_are_rounded_half_up(member: User) -> None:
    """03 C.2 "mit einer Nachkommastelle": 2:1 gives 66,6667 % and 33,3333 % in PERCENT_SCALE;
    the display rounds them once (05 11.2) instead of raising decimal.Inexact."""
    import_parts(
        admin_of(member),
        part("T-A1", "S-A", "Alpha Teile GmbH", "200000"),
        part("T-B1", "S-B", "Beta Teile GmbH", "100000"),
    )
    page = supplier_ranking(actor_of(member), year=2025)
    assert [(r.share, r.cumulative) for r in page.rows] == [("66,7", "66,7"), ("33,3", "100,0")]
    assert page.top_share == "100,0"


def demo_supplier_member(org_id: uuid.UUID) -> Actor:
    org = Organization.objects.get(pk=org_id)
    return actor_of(active_user(org, role="supplier_member", email=f"{org_id}@example.test"))


def test_the_page_opens_on_the_demo_data(member: User, client: Client) -> None:
    """The demo purchases give shares like 53,8462 %; the page answered 500 before (UI audit
    2026-12-22, decimal.Inexact in _percent)."""
    build_demo(admin_of(member), demo_supplier_member)
    supplier_org("Lieferant ohne Einkauf")
    log_in(client, member)
    response = client.get("/operator/suppliers/")
    assert response.status_code == 200
    assert "Stahl S GmbH" in response.content.decode()
