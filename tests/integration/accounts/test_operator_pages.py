"""Operator pages (06 13.8 Referenzschnitt): list, create, invite."""

from __future__ import annotations

import pytest
from django.test import Client

from co2platform.accounts import services
from co2platform.accounts.models import Organization, User
from co2platform.platform import limits
from tests import builders

pytestmark = pytest.mark.django_db(transaction=True)
HTMX = {"HX-Request": "true"}


@pytest.fixture
def operator_org() -> Organization:
    return builders.operator_org()


@pytest.fixture
def admin(operator_org: Organization) -> User:
    return builders.active_user(operator_org, role="operator_admin", email="betreiber@example.test")


@pytest.fixture
def member(operator_org: Organization) -> User:
    return builders.active_user(operator_org, role="operator_member", email="mitglied@example.test")


@pytest.fixture
def supplier() -> Organization:
    return builders.supplier_org()


def invite_url(org: Organization) -> str:
    return f"/operator/organizations/{org.pk}/invite/"


def test_the_list_shows_suppliers_and_the_create_link(
    client: Client, admin: User, supplier: Organization
) -> None:
    builders.log_in(client, admin)
    page = client.get("/operator/organizations/").content.decode()
    assert "Lieferant Test" in page
    assert "Lieferant anlegen" in page


def test_a_member_may_not_open_the_create_page(client: Client, member: User) -> None:
    builders.log_in(client, member)
    assert client.get("/operator/organizations/new/").status_code == 403


def test_creating_an_org_redirects_to_the_invite_page(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    response = client.post("/operator/organizations/new/", {"name": "Lieferant Neu"})
    org = Organization.objects.get(name="Lieferant Neu")
    assert (response.status_code, response["Location"]) == (303, invite_url(org))


def test_htmx_create_answers_with_hx_redirect(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    response = client.post("/operator/organizations/new/", {"name": "Lieferant Neu"}, headers=HTMX)
    org = Organization.objects.get(name="Lieferant Neu")
    assert (response.status_code, response["HX-Redirect"]) == (200, invite_url(org))


def test_an_empty_name_is_swapped_back_with_422(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    response = client.post("/operator/organizations/new/", {"name": " "}, headers=HTMX)
    body = response.content.decode()
    assert response.status_code == 422
    assert body.startswith("<title>Fehler: ")
    assert services.TEXTS["E_NAME_REQUIRED"] in body


@pytest.mark.parametrize("who", ["admin", "member"])
def test_an_operator_user_gets_the_invitation_result(
    client: Client, admin: User, member: User, supplier: Organization, who: str
) -> None:
    builders.log_in(client, admin if who == "admin" else member)
    data = {"email": "neu@example.test", "role": "supplier_admin"}
    response = client.post(invite_url(supplier), data)
    assert response.status_code == 200
    assert "Einladung an neu@example.test angelegt." in response.content.decode()


def test_a_conflict_is_swapped_back_with_409(
    client: Client, admin: User, supplier: Organization
) -> None:
    builders.log_in(client, admin)
    data = {"email": "neu@example.test", "role": "supplier_member"}
    response = client.post(invite_url(supplier), data, headers=HTMX)
    assert response.status_code == 409
    assert services.TEXTS["E_FIRST_ADMIN_REQUIRED"] in response.content.decode()
    assert not User.objects.filter(email="neu@example.test").exists()


def test_a_post_without_fields_is_swapped_back_like_an_empty_name(
    client: Client, admin: User
) -> None:
    # An empty POST must give a bound form; an unbound one has no cleaned_data (K77-05).
    builders.log_in(client, admin)
    response = client.post("/operator/organizations/new/", {})
    assert response.status_code == 422
    assert services.TEXTS["E_NAME_REQUIRED"] in response.content.decode()


def test_an_invite_post_without_fields_is_a_conflict_not_a_crash(
    client: Client, admin: User, supplier: Organization
) -> None:
    builders.log_in(client, admin)
    response = client.post(invite_url(supplier), {})
    assert response.status_code == 409
    expected = services.TEXTS["E_ROLE_INVALID"].format(org=supplier.name)
    assert expected in response.content.decode()


def test_the_list_is_cut_at_the_limit_with_a_notice(
    client: Client, admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "ORGANIZATION_LIST_MAX", 1)
    builders.supplier_org("Lieferant A")
    builders.supplier_org("Lieferant B")
    builders.log_in(client, admin)
    page = client.get("/operator/organizations/").content.decode()
    assert "Lieferant A" in page
    assert "Lieferant B" not in page
    assert "Die Liste ist gekürzt" in page
