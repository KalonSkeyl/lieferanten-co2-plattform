"""MV-09 = AK07-41 (07 8.2, 10 OP10-8): the entry path of a supplier in Chromium, first browser
test of P07. Site year, Lieferweg, Anteil, Einsatzliste with line 1 saved, "Werkstoff
hinzufügen", 422, 409 after a save by another user, "Weiter" to the summary and back to the part
list. Line 2 keeps its typed value in the field (200, 422) and in the conflict box (409).
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import dataclass

import pytest
from django.db.models import F
from django.utils import timezone
from playwright.sync_api import ConsoleMessage, Error, Page, expect
from pytest_django.live_server_helper import LiveServer

from co2platform.accounts.models import Organization, User
from co2platform.platform.access import acting_as
from co2platform.suppliers.models import DatasetDraft
from co2platform.suppliers.requests import create_product_requests
from tests.builders import PASSWORD, active_user, actor_of, ak_020_product, operator_org

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@dataclass(frozen=True)
class Walk:
    supplier: User
    request_id: uuid.UUID


@pytest.fixture
def walk_data() -> Walk:
    """Rows before the browser fixture (K77-03): an open request of S-STAHL for 2025."""
    admin = actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    created = create_product_requests(
        admin, ak_020_product(admin), {"data_year": "2025", "due_date": due, "message": ""}
    )
    steel = next(c for c in created if c.supplier_name == "Stahl S GmbH")
    stahl = Organization.objects.get(name="Stahl S GmbH")
    user = active_user(stahl, role="supplier_member", email="stahl@example.test")
    return Walk(user, steel.request_id)


def fill_checked(page: Page, selector: str, value: str) -> None:
    page.fill(selector, value)
    expect(page.locator(selector)).to_have_value(value)


def save_by_another_user(walk: Walk) -> None:
    """User B saves the draft in between: line 1 gets 9 kg, the change number moves on."""
    with acting_as(actor_of(walk.supplier)):
        draft = DatasetDraft.objects.get()
        lines = [dict(line) for line in draft.content["lines"]]
        lines[0]["mass_kg_per_unit"] = "9"
        DatasetDraft.objects.filter(pk=draft.pk).update(
            content={**draft.content, "lines": lines}, lock_version=F("lock_version") + 1
        )


def test_mv_09_supplier_entry_with_200_422_409_and_next(
    walk_data: Walk, live_server: LiveServer, page: Page
) -> None:
    problems: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        if "Content Security Policy" in message.text:
            problems.append(message.text)

    def on_error(error: Error) -> None:
        problems.append(error.message)

    page.on("console", on_console)
    page.on("pageerror", on_error)
    base = live_server.url

    page.goto(f"{base}/account/login/")
    fill_checked(page, "#id_email", walk_data.supplier.email)
    fill_checked(page, "#id_password", PASSWORD)
    page.click("#login-submit")
    expect(page).to_have_url(f"{base}/supplier/")
    page.click("#supplier-requests")
    page.click(f'a[href="/supplier/data-requests/{walk_data.request_id}/"]')
    expect(page.locator("h1")).to_contain_text("Datenanfrage 2025")

    page.click("#site-year-edit")
    fill_checked(page, "#id_country", "DE")
    fill_checked(page, "#id_site_scope1", "500000")
    fill_checked(page, "#id_site_scope2_location", "300000")
    fill_checked(page, "#id_total_output", "1000000")
    page.click("#site-year-save")
    expect(page.locator("#status")).to_contain_text("Standortangaben gespeichert.")

    page.click("text=Bearbeiten")
    expect(page).to_have_title(re.compile(r"^Schritt 1 von 4: Lieferweg"))
    page.check("#id_entry_path_hybrid_site")
    page.click("#step-next")
    expect(page).to_have_title(re.compile(r"^Schritt 2 von 4: Anteil dieses Teils"))
    expect(page.locator("#id_part_output")).to_be_focused()
    fill_checked(page, "#id_part_output", "10")
    page.click("#step-next")
    expect(page).to_have_title(re.compile(r"^Schritt 3 von 4: Einsatzliste"))

    # 200: line 1 saved, then "Werkstoff hinzufügen"; the focus moves to the new line.
    expect(page.locator("#id_line-1-input_mass_kg")).to_have_value("10")
    page.click("#line-1-save")
    expect(page.locator("#id_line-1-material_key")).to_be_focused()
    page.click("#line-add-material")
    expect(page.locator("#id_line-2-material_key")).to_be_focused()
    page.select_option("#id_line-2-material_key", "aluminium_primary")
    fill_checked(page, "#id_line-2-input_mass_kg", "0,5")

    # 422: a wrong mass in line 1; line 2 keeps the typed value in its field.
    fill_checked(page, "#id_line-1-input_mass_kg", "1,1234567")
    page.click("#line-1-save")
    expect(page.locator(".form-errors")).to_contain_text("Höchstens 6 Nachkommastellen.")
    expect(page).to_have_title(re.compile(r"^Fehler: Schritt 3 von 4"))
    expect(page.locator("#id_line-1-input_mass_kg")).to_be_focused()
    expect(page.locator("#id_line-2-input_mass_kg")).to_have_value("0,5")
    fill_checked(page, "#id_line-1-input_mass_kg", "10,25")
    page.click("#line-1-save")
    expect(page.locator(".form-errors")).to_have_count(0)
    expect(page.locator("#id_line-1-material_key")).to_be_focused()
    expect(page.locator("#id_line-2-input_mass_kg")).to_have_value("0,5")

    # 409: another user saved in between; the sent value of line 2 is in the conflict box.
    save_by_another_user(walk_data)
    fill_checked(page, "#id_line-2-input_mass_kg", "0,7")
    page.click("#line-1-save")
    expect(page.locator("#conflict")).to_contain_text("Ihre Eingaben")
    expect(page.locator("#conflict")).to_contain_text("0,7")
    expect(page.locator("#id_line-1-input_mass_kg")).to_have_value("9")
    expect(page).to_have_title(re.compile(r"^Fehler: Schritt 3 von 4"))

    page.click("#step-next")
    expect(page).to_have_title(re.compile(r"^Schritt 4 von 4: Zusammenfassung"))
    expect(page.locator("#summary")).to_contain_text("Aluminium, primär")
    page.click("#step-next")
    expect(page.locator("#parts")).to_contain_text("in Bearbeitung")
    assert problems == []
