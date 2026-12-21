"""Run list and Scope 3 result page (03 I.2, I.3 Laufliste, I.5; 06 6.5 POST /operator/runs/;
02 RZ-86, RZ-87; Plan P09b D11): the operator starts "Scope 3 berechnen", sees every run newest
first with start, trigger and state, and the Scope 3 result with sum, shares, comparison,
hotspots and ranking of the demo dataset as computed by hand in test_scope3."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from co2platform.accounts.models import User
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.locks import try_lock_calc_run
from co2platform.runs.models import Run
from co2platform.runs.services import start_run
from co2platform.suppliers.demo import Demo, build_demo
from tests.builders import active_user, actor_of, log_in, operator_org
from tests.integration.suppliers.test_demo import member
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def demo(client: Client) -> tuple[Actor, Demo]:
    admin = actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))
    built = build_demo(admin, member)
    log_in(client, User.objects.get(pk=admin.user_id))
    return admin, built


@pytest.fixture
def session() -> Iterator[Session]:
    opened = Session()
    yield opened
    opened.close()


def start_scope3(client: Client) -> uuid.UUID:
    answer = client.post(reverse("runs:runs"))
    assert answer.status_code == 303
    return uuid.UUID(answer["Location"].rstrip("/").rpartition("/")[2])


def test_the_run_list_shows_every_run_newest_first_with_trigger_and_state(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    admin, built = demo
    products = client.get(reverse("suppliers:products")).content.decode()
    assert f'href="{reverse("runs:runs")}"' in products
    product_run = start_run(admin, built.product_id)
    scope3_run = start_scope3(client)
    page = client.get(reverse("runs:runs")).content.decode()
    assert '<form method="post" action="/operator/runs/">' in page
    first = page.index(reverse("runs:run", args=[scope3_run]))
    second = page.index(reverse("runs:run", args=[product_run]))
    assert first < second
    year = built.data_year
    assert f"<td>Scope 3 Kategorie 1</td><td>{year}</td><td>a@example.test</td>" in page
    assert f"<td>Produkt PG-4711</td><td>{year}</td><td>a@example.test</td>" in page
    assert page.count("<td>abgeschlossen</td>") == 2


def test_the_scope3_page_shows_sum_shares_comparison_hotspots_and_ranking(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    run_id = start_scope3(client)
    page = client.get(reverse("runs:run", args=[run_id])).content.decode()
    assert "<h1>Berechnung Scope 3</h1>" in page
    assert (
        "<dt>Scope 3 Kategorie 1 – Teilmenge produktionsbezogene Kaufteile</dt>"  # noqa: RUF001
        '<dd id="scope3-total">123.097,00 kg CO2e</dd>'
    ) in page
    assert '<dd id="run-pds">0,0 %</dd>' in page
    assert "<dt>Anteil Lieferantendaten (ohne Zeilen-Rückfälle)</dt><dd>48,4 %</dd>" in page
    # 05 8.2: 0 + site 19 200 / 123 097 = 15.6 % + inputs 40 392 / 123 097 = 32.8 % (steel 10.2 kg)
    assert "<dt>davon Lieferanten-PCF</dt><dd>0,0 %</dd>" in page
    assert (
        "<dt>davon Lieferant Standort (Scope 1, Scope 2, Energie-Vorkette)</dt><dd>15,6 %</dd>"
    ) in page
    assert "<dt>davon Einsatzstoffe aus Lieferanten-Mengen</dt><dd>32,8 %</dd>" in page
    assert "<dd>120.100,00 EUR</dd>" in page
    assert '<th scope="row">Differenz zum Durchschnittswert</th><td>792,00</td>' in page
    assert '<th scope="row">nur Durchschnittswerte (Materialgrenze)</th><td>103.105,00</td>' in page
    assert '<th scope="row">Scope 3 Kategorie 1</th><td>123.097,00</td>' in page
    assert "zwei Schätzungen derselben Teile aus" in page
    assert "<caption>Hotspots nach Lieferant</caption>" in page
    assert "<caption>Hotspots nach Position</caption>" not in page
    assert (
        '<th scope="row">Stahl S GmbH</th><td>66.192,00</td><td>53,8 %</td><td>53,8 %</td>'
        "<td>ja</td><td>S+M</td>"
    ) in page
    assert (
        '<tr><td>1</td><th scope="row">Stahl S GmbH</th><td>98.400,00</td><td>81,9 %</td>'
        "<td>teilweise</td><td>1 von 2</td></tr>"
    ) in page
    assert '<th scope="row">T-KABEL-CU</th><td>500,000 H87</td>' in page


def test_a_scope3_start_during_another_run_answers_409_and_is_listed_as_failed(
    client: Client, demo: tuple[Actor, Demo], session: Session
) -> None:
    admin, _ = demo
    session.begin(admin)
    assert session.run(try_lock_calc_run)
    answer = client.post(reverse("runs:runs"))
    assert answer.status_code == 409
    assert "Gerade läuft eine Berechnung" in answer.content.decode()
    session.rollback()
    page = client.get(reverse("runs:runs")).content.decode()
    assert "<td>Scope 3 Kategorie 1</td>" in page
    assert "<td>fehlgeschlagen: CALC_RUNNING</td>" in page
    with acting_as(admin):
        (failed,) = Run.objects.all()
    run_page = client.get(reverse("runs:run", args=[failed.pk])).content.decode()
    assert "fehlgeschlagen: CALC_RUNNING" in run_page


def test_a_supplier_does_not_reach_the_run_list(client: Client, demo: tuple[Actor, Demo]) -> None:
    """The operator area answers 404 to a supplier (accounts.middleware AREAS), as everywhere."""
    admin, _ = demo
    supplier = Client()
    user = User.objects.filter(role="supplier_member").first()
    assert user is not None
    log_in(supplier, user)
    assert supplier.get(reverse("runs:runs")).status_code == 404
    assert supplier.post(reverse("runs:runs")).status_code == 404
    with acting_as(admin):
        assert not Run.objects.exists()


def test_a_run_page_leaves_the_json_columns_of_the_positions_out(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """No page shows `components` and `details`; a Scope 3 page has no reasons and leaves out
    `candidates` too, a product page needs it for them (P09b review K86-08)."""
    admin, built = demo
    product_run = start_run(admin, built.product_id)
    scope3_run = start_scope3(client)
    reads = {}
    for name, run_id in (("product", product_run), ("scope3", scope3_run)):
        with CaptureQueriesContext(connection) as captured:
            assert client.get(reverse("runs:run", args=[run_id])).status_code == 200
        (sql,) = [
            q["sql"]
            for q in captured.captured_queries
            if q["sql"].startswith("SELECT") and 'FROM "runs_position_result"' in q["sql"]
        ]
        reads[name] = [c for c in ("components", "candidates", "details") if f'"{c}"' in sql]
    assert reads == {"product": ["candidates"], "scope3": []}
