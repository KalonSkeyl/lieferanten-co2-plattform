"""Main navigation in the page frame (07 5.1, 6.2): every target opens for the role it is shown
to, the current entry carries aria-current, anonymous pages have no menu."""

from __future__ import annotations

import re

import pytest
from django.test import Client

from co2platform.accounts.models import User
from co2platform.platform.navigation import main_nav
from tests.builders import active_user, actor_of, log_in, operator_org, supplier_org

pytestmark = pytest.mark.django_db(transaction=True)

ROLES = ["operator_admin", "operator_member", "supplier_admin", "supplier_member"]


def user_with(role: str) -> User:
    if role.startswith("operator_"):
        org = operator_org()
        if role != "operator_admin":  # an operator always has an administrator
            active_user(org, role="operator_admin", email="admin@example.test")
    else:
        org = supplier_org()
    return active_user(org, role=role, email=f"{role}@example.test")


@pytest.mark.parametrize("role", ROLES)
def test_every_target_of_the_navigation_opens_for_the_role(client: Client, role: str) -> None:
    user = user_with(role)
    log_in(client, user)
    nav = main_nav(actor_of(user), "/")
    assert nav is not None
    targets = [link.url for group in nav.groups for link in group.links]
    for section in ("/operator/organizations/", "/operator/factors/"):
        if section in targets:
            tabs = main_nav(actor_of(user), section)
            assert tabs is not None
            targets += [tab.url for tab in tabs.tabs]
    assert targets
    for url in targets:
        assert (url, client.get(url).status_code) == (url, 200)


@pytest.mark.parametrize(
    ("role", "url", "label", "state"),
    [
        ("operator_admin", "/operator/dashboard/", "Übersicht", "page"),
        ("operator_member", "/operator/factor-sets/", "Faktoren", "true"),
        ("supplier_member", "/supplier/data-requests/", "Anfragen", "page"),
    ],
)
def test_the_current_entry_carries_aria_current(
    client: Client, role: str, url: str, label: str, state: str
) -> None:
    log_in(client, user_with(role))
    html = client.get(url).content.decode()
    assert html.count('aria-label="Hauptnavigation"') == 1
    marked = re.findall(r'<a href="([^"]*)" aria-current="(page|true)">([^<]*)</a>', html)
    menu = [(text, current) for _, current, text in marked if text == label]
    assert menu == [(label, state)]


def test_the_factor_section_shows_its_pages_as_tabs(client: Client) -> None:
    log_in(client, user_with("operator_member"))
    html = client.get("/operator/factor-sets/").content.decode()
    assert '<nav class="tabs" aria-label="Faktoren">' in html
    assert '<a href="/operator/factor-sets/" aria-current="page">Faktorsätze</a>' in html


def test_the_operator_member_sees_no_link_to_admin_only_pages(client: Client) -> None:
    log_in(client, user_with("operator_member"))
    html = client.get("/operator/dashboard/").content.decode()
    assert 'href="/operator/users/"' not in html
    assert 'href="/operator/setup/"' not in html


def test_anonymous_pages_have_no_navigation(client: Client) -> None:
    html = client.get("/account/login/").content.decode()
    assert 'aria-label="Hauptnavigation"' not in html
    assert 'id="menu-open"' not in html
    assert "platform/nav.js" not in html
