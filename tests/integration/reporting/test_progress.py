"""Target tracking of the Top-n suppliers (03 J.1 "Top-{n}-Lieferanten", REQ-046, 05 9.2; Plan
P10a): ranking and denominator from the last completed Scope 3 run (purchase values of the ERP
data, V_total 120 100 EUR of the demo), the delivery state of each supplier live from the
requests of B, the exposé target of about 80 % supplier data by purchase value."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from co2platform.accounts.models import User
from co2platform.platform.access import Actor, acting_as
from co2platform.reporting.progress import target_text
from co2platform.runs.selectors import PLACEHOLDER
from co2platform.suppliers.demo import Demo
from co2platform.suppliers.progress import request_status_by_supplier
from tests.builders import log_in
from tests.integration.reporting.conftest import start_scope3

pytestmark = pytest.mark.django_db(transaction=True)
PROGRESS = "/operator/suppliers/progress/"


def test_the_progress_page_without_a_scope3_run_shows_the_empty_state(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """03 J.1: the Top-n tile has the empty state of the Scope 3 tile, no number 0."""
    assert reverse("reporting:progress") == PROGRESS
    page = client.get(PROGRESS).content.decode()
    assert "<h1>Zielverfolgung Top-Lieferanten</h1>" in page
    empty = "Noch kein Scope-3-Lauf. \u201aScope 3 berechnen' erzeugt ihn."
    assert f'<p id="progress-empty">{empty}</p>' in page
    assert "<meter" not in page


def test_the_progress_page_shows_the_ranking_the_target_and_the_request_state(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """05 9.2 with the demo: V_total 120 100 EUR, three ranked suppliers, so n = 3; S-STAHL
    98 400 EUR = 81.9 % with 1 of 2 parts on supplier data ("teilweise"), the supplier data cover
    71.9 % of the purchase value, so the target of about 80 % is not reached (K87-01) although the
    Top-3 cover 100 % of the purchase value. AK-294:
    a Top-n supplier with status partial and an open request shows "teilweise" and "Anfrage
    offen, Frist {Datum}"; T-ROHLING-ST of S-STAHL is approved; S-KUPFER has no request."""
    run_id = start_scope3(client)
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    today = timezone.localdate().strftime("%d.%m.%Y")
    page = client.get(PROGRESS).content.decode()
    dashboard = client.get(reverse("reporting:dashboard")).content.decode()
    assert f'<a href="{PROGRESS}">Zielverfolgung Top-Lieferanten</a>' in dashboard
    assert f'href="{reverse("runs:run", args=[run_id])}"' in page
    assert "Einkaufswert der erfassten Kaufteile laut Einkaufsdaten: 120.100,00 EUR" in page
    assert (
        "<li>Top-3 decken 100,0 % des Einkaufswerts der erfassten Kaufteile "
        '<meter min="0" max="100" value="100.0" aria-hidden="true"></meter></li>'
    ) in page
    assert (
        f"<li>0 von 3 Top-Lieferanten mit vollständigen Lieferantendaten (Lauf vom {today})</li>"
    ) in page
    assert (
        "<li>Datenabdeckung nach Einkaufswert der erfassten Kaufteile 71,9 % "
        '<meter min="0" max="100" value="71.9" aria-hidden="true"></meter></li>'
    ) in page
    assert (
        '<p id="progress-target">Ziel laut Exposé: Lieferantendaten für rund 80 % des'
        " Einkaufswerts der erfassten Kaufteile. Ziel nicht erreicht.</p>"
    ) in page
    assert "<caption>Top-3-Lieferanten nach Einkaufswert</caption>" in page
    assert (
        '<tr><td>1</td><th scope="row">Stahl S GmbH</th><td>81,9 %</td><td>teilweise</td>'
        f"<td>1 von 2</td><td>Anfrage offen, Frist {due}</td><td>2</td><td>0</td><td>1</td></tr>"
    ) in page
    assert (
        '<tr><td>2</td><th scope="row">Alu A GmbH</th><td>16,0 %</td><td>keine</td>'
        f"<td>0 von 1</td><td>Anfrage offen, Frist {due}</td><td>1</td><td>0</td><td>0</td></tr>"
    ) in page
    assert (
        '<tr><td>3</td><th scope="row">Kupfer K GmbH</th><td>2,1 %</td><td>keine</td>'
        f"<td>0 von 1</td><td>keine Anfrage</td>{f'<td>{PLACEHOLDER}</td>' * 3}</tr>"
    ) in page


def test_the_target_is_reached_by_the_data_coverage_and_not_by_the_purchase_share() -> None:
    """K87-01, exposé slide 7 and REQ-046: the Top suppliers deliver real data for about 80 % of
    the purchase value; the measure is the data coverage by purchase value (05 9.2
    value_share_supplier_data), whatever share of the purchase the Top-n make up."""
    sentence = "Ziel laut Exposé: Lieferantendaten für rund 80 % des Einkaufswerts der erfassten"
    assert target_text(Decimal("81.9000")).startswith(sentence)
    assert target_text(Decimal("81.9000")).endswith("Kaufteile. Ziel erreicht.")
    assert target_text(Decimal("80.0000")).endswith("Ziel erreicht.")
    assert target_text(Decimal("79.9999")).endswith("Ziel nicht erreicht.")
    assert target_text(Decimal("71.9400")).endswith("Ziel nicht erreicht.")
    assert target_text(None).endswith("Ziel nicht erreicht.")


def test_the_delivery_state_counts_only_items_of_the_year(
    demo: tuple[Actor, Demo],
) -> None:
    """06 5.3: one entry per supplier organization with items of B (the demo requests the parts
    of PG-4711 from S-STAHL and S-ALU, T-KABEL-CU is only purchased); another year is empty. The
    filter on `cancelled_at` is not exercised here: no service cancels an item and the tests of
    this app create no rows of suppliers."""
    admin, built = demo
    with acting_as(admin):
        found = request_status_by_supplier(built.data_year)
        other = request_status_by_supplier(built.data_year + 1)
    assert sorted((p.requested, p.submitted, p.approved) for p in found.values()) == [
        (1, 0, 0),
        (2, 0, 1),
    ]
    assert other == {}


def test_a_supplier_does_not_reach_the_progress_page(demo: tuple[Actor, Demo]) -> None:
    """Lieferanten haben kein Dashboard (03 PR-J): 404 under /operator/ (accounts.middleware)."""
    supplier = Client()
    user = User.objects.filter(role="supplier_member").first()
    assert user is not None
    log_in(supplier, user)
    assert supplier.get(PROGRESS).status_code == 404
