"""Main navigation of the page frame (07 5.1, 6.2): entries per role, current entry, tabs."""

from __future__ import annotations

import uuid

import pytest

from co2platform.platform.access import Actor, OrgKind, Role
from co2platform.platform.navigation import Navigation, main_nav

OPERATOR_ADMIN_LINKS = [
    ("", ["Übersicht"]),
    ("Daten", ["Lieferanten", "Prüfliste", "Produkte", "Läufe", "Bericht"]),
    ("Stammdaten", ["Faktoren", "ERP-Import"]),
    ("Verwaltung", ["Einstellungen", "Nutzer", "Einrichtung"]),
]


def actor(role: Role) -> Actor:
    kind = OrgKind.OPERATOR if role.value.startswith("operator_") else OrgKind.SUPPLIER
    return Actor(uuid.uuid4(), uuid.uuid4(), kind, role)


def nav_of(role: Role, path: str) -> Navigation:
    found = main_nav(actor(role), path)
    assert found is not None
    return found


def labels(nav: Navigation) -> list[tuple[str, list[str]]]:
    return [(group.title, [link.label for link in group.links]) for group in nav.groups]


def urls(nav: Navigation) -> set[str]:
    return {link.url for group in nav.groups for link in group.links} | {t.url for t in nav.tabs}


def current(nav: Navigation) -> list[tuple[str, str]]:
    return [
        (link.label, link.current) for group in nav.groups for link in group.links if link.current
    ]


def test_anonymous_visitors_get_no_navigation() -> None:
    assert main_nav(None, "/account/login/") is None


def test_the_operator_admin_sees_four_groups_with_administration() -> None:
    nav = nav_of(Role.OPERATOR_ADMIN, "/operator/dashboard/")
    assert labels(nav) == OPERATOR_ADMIN_LINKS
    assert (nav.kind, nav.home_url) == ("operator", "/operator/dashboard/")
    assert nav.account_label == "Betreiber · Administrator"


def test_the_operator_member_sees_no_target_that_refuses_the_role() -> None:
    """RZ-09 (operator users) and RZ-112 (setup) are operator_admin only: no entry for them."""
    nav = nav_of(Role.OPERATOR_MEMBER, "/operator/dashboard/")
    assert labels(nav)[-1] == ("Verwaltung", ["Einstellungen"])
    assert "/operator/users/" not in urls(nav)
    assert "/operator/setup/" not in urls(nav)
    assert nav.account_label == "Betreiber · Mitglied"


@pytest.mark.parametrize("role", [Role.SUPPLIER_ADMIN, Role.SUPPLIER_MEMBER])
def test_suppliers_see_their_three_entries_and_no_operator_target(role: Role) -> None:
    nav = nav_of(role, "/supplier/")
    assert labels(nav) == [("", ["Start", "Anfragen", "Nutzer"])]
    assert all(url.startswith("/supplier/") for url in urls(nav))
    assert (nav.kind, nav.home_url, nav.tabs) == ("supplier", "/supplier/", ())


def test_the_exact_page_is_current_page_and_a_page_below_it_current_true() -> None:
    assert current(nav_of(Role.OPERATOR_ADMIN, "/operator/dashboard/")) == [("Übersicht", "page")]
    assert current(nav_of(Role.OPERATOR_ADMIN, "/operator/runs/")) == [("Läufe", "page")]
    run = f"/operator/runs/{uuid.uuid4()}/"
    assert current(nav_of(Role.OPERATOR_ADMIN, run)) == [("Läufe", "true")]


def test_the_supplier_start_page_does_not_swallow_the_other_supplier_pages() -> None:
    assert current(nav_of(Role.SUPPLIER_MEMBER, "/supplier/")) == [("Start", "page")]
    step = f"/supplier/data-requests/{uuid.uuid4()}/items/{uuid.uuid4()}/steps/path/"
    assert current(nav_of(Role.SUPPLIER_MEMBER, step)) == [("Anfragen", "true")]


def test_ranking_and_progress_are_tabs_of_the_supplier_section() -> None:
    nav = nav_of(Role.OPERATOR_MEMBER, "/operator/suppliers/progress/")
    assert current(nav) == [("Lieferanten", "true")]
    assert nav.tabs_label == "Lieferanten"
    assert [(t.label, t.url, t.current) for t in nav.tabs] == [
        ("Alle Lieferanten", "/operator/organizations/", ""),
        ("Rangfolge", "/operator/suppliers/", ""),
        ("Zielverfolgung", "/operator/suppliers/progress/", "page"),
    ]


def test_factor_sets_are_a_tab_of_the_factor_section() -> None:
    nav = nav_of(Role.OPERATOR_ADMIN, "/operator/factor-sets/")
    assert current(nav) == [("Faktoren", "true")]
    assert [(t.label, t.current) for t in nav.tabs] == [
        ("Faktor-Datenbank", ""),
        ("Faktorsätze", "page"),
    ]


def test_pages_without_tabs_get_no_tabs() -> None:
    nav = nav_of(Role.OPERATOR_ADMIN, "/operator/reviews/")
    assert (nav.tabs, nav.tabs_label) == ((), "")


def test_a_page_outside_every_section_marks_nothing() -> None:
    assert current(nav_of(Role.OPERATOR_ADMIN, "/account/password/")) == []
