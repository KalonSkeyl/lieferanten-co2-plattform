"""ML-17 (06 13.6 Nr. 4; 07 2.6): login and the reference cut in Chromium.

Login with an error, login, create a supplier (error, then valid), invite, read the link from the
mail, log out, redeem, log in as supplier_admin. htmx swaps the fragments; the browser reports
no CSP violation and no script error.
"""

from __future__ import annotations

import re

import pytest
from django.core.mail import EmailMessage
from playwright.sync_api import ConsoleMessage, Error, Page, expect
from pytest_django.live_server_helper import LiveServer

from co2platform.accounts import services
from co2platform.accounts.models import User
from co2platform.accounts.views import LOGIN_FAILED
from tests import builders
from tests.builders import PASSWORD

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
LINK = re.compile(r"/account/invitations/[A-Za-z0-9_-]{43}/")
NEW_PASSWORD = "lange-saetze-sind-gute-passwoerter"


@pytest.fixture
def walk_data() -> User:
    """Database rows before the browser fixture (K77-03: keep ORM access before `page` anyway)."""
    org = builders.operator_org()
    return builders.active_user(org, role="operator_admin", email="betreiber@example.test")


def fill_checked(page: Page, selector: str, value: str) -> None:
    """Fill a field and prove the text sits in that field before the form is sent."""
    page.fill(selector, value)
    expect(page.locator(selector)).to_have_value(value)


def log_in(page: Page, base: str, email: str, password: str) -> None:
    page.goto(f"{base}/account/login/")
    fill_checked(page, "#id_email", email)
    fill_checked(page, "#id_password", password)
    page.click("#login-submit")


def test_ml_17_login_and_reference_cut(
    walk_data: User, live_server: LiveServer, mailoutbox: list[EmailMessage], page: Page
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

    log_in(page, base, walk_data.email, "falsch-aber-lang-genug")
    expect(page.locator(".form-errors")).to_contain_text(LOGIN_FAILED)
    expect(page).to_have_title("Fehler: Anmelden \u2013 CO2-Plattform")

    # htmx moves the focus to the `autofocus` field about 20 ms after the swap (defaultSettleDelay),
    # also after the error text is visible; fill() in between would type into the wrong field.
    expect(page.locator("#id_email")).to_be_focused()
    expect(page.locator("#id_email")).to_have_value(walk_data.email)
    fill_checked(page, "#id_password", PASSWORD)
    page.click("#login-submit")
    expect(page).to_have_url(f"{base}/operator/organizations/")

    page.click("text=Lieferant anlegen")
    page.click("#organization-create")
    expect(page.locator(".form-errors")).to_contain_text(services.TEXTS["E_NAME_REQUIRED"])
    expect(page.locator("#id_name")).to_be_focused()
    fill_checked(page, "#id_name", "Lieferant Browser")
    page.click("#organization-create")
    expect(page).to_have_url(re.compile(r"/operator/organizations/[0-9a-f-]{36}/invite/$"))

    fill_checked(page, "#id_email", "neu@example.test")
    page.click("#invite-submit")
    expect(page.locator("body")).to_contain_text("Einladung an neu@example.test angelegt.")

    [message] = mailoutbox
    found = LINK.search(str(message.body))
    assert found is not None
    page.click("#logout")
    expect(page).to_have_url(f"{base}/account/login/")

    page.goto(f"{base}{found.group(0)}")
    expect(page).to_have_url(f"{base}/account/invitations/setup/")
    fill_checked(page, "#id_display_name", "Neue Person")
    fill_checked(page, "#id_password", NEW_PASSWORD)
    page.click("#setup-submit")
    expect(page.locator("body")).to_contain_text("Ihr Zugang ist eingerichtet.")

    log_in(page, base, "neu@example.test", NEW_PASSWORD)
    expect(page).to_have_url(f"{base}/supplier/")
    expect(page.locator("h1")).to_have_text("Lieferant Browser")
    assert problems == []
