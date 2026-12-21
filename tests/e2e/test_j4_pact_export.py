"""J4 short walk in Chromium (03 5.4 Nr. 12 and 19, REQ-045, REQ-051; Plan P11 T3): an
operator_admin goes from the login over "Übersicht" and "PCF berechnen" to the downloaded PACT
file of PG-4711. 03 names no click count for J4; the walk counts its clicks and typed fields,
prints them and holds the path it wrote (5 clicks, 2 fields), which is no measured goal. REQ-045
rests on the expectations around the click on "PCF berechnen" (the dashboard shows "Noch nicht
berechnet", one click later the run page shows 59,13) and on the browser sending exactly one
POST for it (K89-04). The browser reports no CSP violation and no script error.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from playwright.sync_api import ConsoleMessage, Error, Page, expect
from pytest_django.live_server_helper import LiveServer

from co2platform.accounts.models import User
from co2platform.calc.types import GwpBasis
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.demo import build_demo
from tests.builders import PASSWORD, active_user, actor_of, company_config, operator_org
from tests.integration.suppliers.test_demo import member

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]
CLICKS = 5
FIELDS = 2


@pytest.fixture
def walk_data() -> tuple[User, int]:
    """Rows before the browser fixture (K77-03): the demo with company data and own
    manufacturing of B (review P10b rule 1), no run yet; the admin and B."""
    user = active_user(operator_org(), role="operator_admin", email="betreiber@example.test")
    admin = actor_of(user)
    built = build_demo(admin, member)
    company_config(admin)
    year = built.data_year
    own = OwnManufacturing(
        value=Decimal("4.5"),
        gwp=GwpBasis.AR6,
        data_year=year,
        period_start=dt.date(year, 1, 1),
        period_end=dt.date(year, 12, 31),
        source_name="Energy bill of the plant",
        source_version=str(year),
    )
    set_own_manufacturing(admin, built.product_id, own)
    return user, year


def fill_checked(page: Page, selector: str, value: str) -> None:
    """Fill a field and prove the text sits in that field before the form is sent."""
    page.fill(selector, value)
    expect(page.locator(selector)).to_have_value(value)


def test_j4_from_the_login_to_the_downloaded_pact_file(
    walk_data: tuple[User, int], live_server: LiveServer, page: Page
) -> None:
    user, year = walk_data
    problems: list[str] = []
    clicks: list[str] = []
    posts: list[str] = []
    fields: list[str] = []

    def on_console(message: ConsoleMessage) -> None:
        if "Content Security Policy" in message.text:
            problems.append(message.text)

    def on_error(error: Error) -> None:
        problems.append(error.message)

    def click(selector: str) -> None:
        page.click(selector)
        clicks.append(selector)

    def fill(selector: str, value: str) -> None:
        fill_checked(page, selector, value)
        fields.append(selector)

    page.on(
        "request", lambda request: posts.append(request.url) if request.method == "POST" else None
    )
    page.on("console", on_console)
    page.on("pageerror", on_error)
    base = live_server.url

    page.goto(f"{base}/account/login/")
    fill("#id_email", user.email)
    fill("#id_password", PASSWORD)
    click("#login-submit")
    expect(page).to_have_url(f"{base}/operator/organizations/")

    click("text=Übersicht")
    expect(page.locator("#dashboard-products")).to_contain_text("Noch nicht berechnet")
    before = len(posts)
    click("text=PCF berechnen")
    expect(page).to_have_url(re.compile(r"/operator/runs/[0-9a-f-]{36}/$"))
    expect(page.locator("#run-pcf")).to_have_text("59,13 kg CO2e je Stück")
    assert len(posts) - before == 1

    click("#run-pact-export")
    expect(page).to_have_title(re.compile(r"^PACT-Export PG-4711"))
    with page.expect_download() as download:
        click("text=Datei erzeugen")
    file = download.value
    assert re.fullmatch(rf"pact_PG-4711_{year}_[0-9a-f]{{8}}\.json", file.suggested_filename)
    footprint = json.loads(Path(file.path()).read_text(encoding="utf-8"))["data"][0]
    assert footprint["pcf"]["pcfExcludingBiogenicUptake"] == "59.13"

    print(f"J4 Kurzweg: {len(clicks)} Klicks, {len(fields)} Eingaben bis zur PACT-Datei")  # noqa: T201
    assert (len(clicks), len(fields)) == (CLICKS, FIELDS)
    assert problems == []
