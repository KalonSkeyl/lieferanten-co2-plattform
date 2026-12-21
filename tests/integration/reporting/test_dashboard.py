"""The dashboard of the operator (03 PR-J, J.1; RZ-87; Plan P10a): the Scope 3 figures of the last
completed Scope 3 run and the products with the PCF of their last completed product run, read
from the stored runs only; empty states without a run; 404 for a supplier. The values are those
of the demo dataset computed by hand in tests/integration/runs/test_scope3.py (123 097 kg,
supplier data 48.4 %, delta 792) and test_demo.py (PCF 54.63)."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from co2platform.accounts.models import User
from co2platform.erp.calc_inputs import product_id as product_id_of
from co2platform.erp.imports import Upload, apply_erp_import, check_erp_import
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.locks import try_lock_calc_run
from co2platform.runs.selectors import latest_product_results
from co2platform.runs.services import RunNotStarted, start_run
from co2platform.suppliers.demo import Demo, erp_files
from tests.builders import interrupted_run, log_in, run_event_kinds
from tests.integration.reporting.conftest import start_scope3
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
DASHBOARD = "/operator/dashboard/"


def test_the_dashboard_without_runs_shows_the_empty_states_and_no_zero(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """AK-291: the Scope 3 tile says how to get a run and shows no number 0; a product without
    a completed run says "Noch nicht berechnet" with "PCF berechnen" (03 J.1)."""
    _, built = demo
    assert reverse("reporting:dashboard") == DASHBOARD
    start = client.get(reverse("accounts:organization-list")).content.decode()
    assert f'<a href="{DASHBOARD}">Übersicht</a>' in start
    page = client.get(DASHBOARD).content.decode()
    assert "<h1>Übersicht</h1>" in page
    empty = "Noch kein Scope-3-Lauf. \u201aScope 3 berechnen' erzeugt ihn."  # 03 J.1, AK-291
    assert f'<p id="scope3-empty">{empty}</p>' in page
    assert '<form method="post" action="/operator/runs/">' in page
    assert '<th scope="row">PG-4711</th><td>Pumpengehäuse</td><td colspan="7">Noch nicht' in page
    assert f'action="{reverse("runs:start", args=[built.product_id])}"' in page
    assert "0,0 %" not in page
    assert "<meter" not in page


def test_the_dashboard_shows_the_figures_of_the_last_completed_runs(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """03 J.1: sum in t CO2e (05 11.5: three places), the supplier data share with its split
    next to PDS (05 8.2, 8.9), coverage, comparison (05 6.5) and the hotspots by part, supplier
    and material; PG-4711 with PCF, status, PDS, supplier data share and delta_rel."""
    admin, built = demo
    product_run = start_run(admin, built.product_id)
    scope3_run = start_scope3(client)
    page = client.get(DASHBOARD).content.decode()
    assert f'href="{reverse("runs:run", args=[scope3_run])}" title="Lauf {scope3_run}, ' in page
    assert '<dd id="scope3-total-t">123,097 t CO2e</dd>' in page
    assert (
        '<th scope="row">Anteil Lieferantendaten (ohne Zeilen-Rückfälle)</th><td>48,4 %</td>'
        '<td><meter min="0" max="100" value="48.4" aria-hidden="true"></meter></td>'
    ) in page
    # 05 8.2: site 19 200 / 123 097 = 15.6 %, inputs 40 392 / 123 097 = 32.8 % (steel 10.2 kg)
    assert '<th scope="row">davon Lieferanten-PCF</th><td>0,0 %</td>' in page
    assert (
        '<th scope="row">davon Lieferant Standort (Scope 1, Scope 2, Energie-Vorkette)</th>'
        "<td>15,6 %</td>"
    ) in page
    assert '<th scope="row">davon Einsatzstoffe aus Lieferanten-Mengen</th><td>32,8 %</td>' in page
    assert '<th scope="row">Primärdatenanteil (PACT)</th><td>0,0 %</td>' in page
    assert (
        '<th scope="row">Abdeckung der erfassten Kaufteile nach Einkaufswert</th><td>100,0 %</td>'
    ) in page
    assert "<dd>0,00 EUR</dd>" in page
    # Q-52 (K87-02): the procurement total is the sum of the imported purchase values of B, so
    # the share is 100 % and is called "Anteil an den importierten Einkaufsdaten".
    assert '<th scope="row">Anteil an den importierten Einkaufsdaten</th><td>100,0 %</td>' in page
    assert "am gesamten Einkauf</th>" not in page
    assert (
        f'<p id="scope3-procurement">Summe der importierten Einkaufswerte von {built.data_year}; '
        "Dienstleistungen und Investitionsgüter sind darin nicht enthalten</p>"
    ) in page
    assert '<p id="scope3-report-text">Nicht enthalten: Dienstleistungen,' in page
    assert "enthalten nur die Materialherstellung (51,6 %); nicht erfasst" in page
    assert "weist den Teil aus Teilen mit gleicher Datenart getrennt aus.</p>" in page
    assert '<th scope="row">Differenz zum Durchschnittswert</th><td>792,00</td>' in page
    assert '<th scope="row">Scope 3 Kategorie 1</th><td>123.097,00</td>' in page
    assert "zwei Schätzungen derselben Teile aus" in page
    for dimension in ("Teil", "Lieferant", "Material"):
        assert f"<caption>Hotspots nach {dimension}</caption>" in page
    assert "<caption>Hotspots nach Position</caption>" not in page
    assert (
        '<th scope="row">Stahl S GmbH</th><td>66.192,00</td><td>53,8 %</td><td>53,8 %</td>'
        "<td>ja</td><td>S+M</td>"
    ) in page
    assert '<th scope="row">T-ROHLING-ST</th><td>59.592,00</td><td>48,4 %</td>' in page
    assert (
        '<th scope="row">PG-4711</th><td>Pumpengehäuse</td><td>54,63</td>'
        "<td>PCF Kaufteile (teilweise nur Materialherstellung)</td><td>vollständig</td>"
        "<td>0,0 %</td><td>45,5 %</td><td>0,7 %</td>"
    ) in page
    assert f'href="{reverse("runs:run", args=[product_run])}" title="Lauf {product_run}, ' in page


def test_the_dashboard_keeps_the_last_completed_scope3_run_after_unfinished_ones(
    client: Client, demo: tuple[Actor, Demo], session: Session
) -> None:
    """06 6.5, P09a review rule 3, K87-03: only runs with `completed` count. A later head with
    only `started` (a crashed run) and a later head `aborted(CALC_RUNNING)` (the calculation
    lock is held) neither empty the tile nor replace its run."""
    admin, _ = demo
    completed = start_scope3(client)
    interrupted_run(admin)
    session.begin(admin)
    assert session.run(try_lock_calc_run)
    assert client.post(reverse("runs:runs")).status_code == 409
    session.rollback()
    assert run_event_kinds(admin) == ["aborted", "completed", "started", "started"]
    page = client.get(DASHBOARD).content.decode()
    assert f'href="{reverse("runs:run", args=[completed])}"' in page
    assert '<dd id="scope3-total-t">123,097 t CO2e</dd>' in page


def test_the_latest_product_result_is_the_last_completed_run_of_each_product(
    demo: tuple[Actor, Demo], session: Session
) -> None:
    """One query for all products (04 7.3: the dashboard reads no position rows); a later head
    with only `started` and a later `aborted` run are not taken (K87-03)."""
    admin, built = demo
    start_run(admin, built.product_id)
    second = start_run(admin, built.product_id)
    interrupted_run(admin, built.product_id)
    session.begin(admin)
    assert session.run(try_lock_calc_run)
    with pytest.raises(RunNotStarted):
        start_run(admin, built.product_id)
    session.rollback()
    assert run_event_kinds(admin) == [
        "aborted",
        "completed",
        "completed",
        "started",
        "started",
        "started",
    ]
    with acting_as(admin), CaptureQueriesContext(connection) as captured:
        found = latest_product_results()
    assert len(captured.captured_queries) == 1
    assert list(found) == [built.product_id]
    assert found[built.product_id].run_id == second


def add_products(admin: Actor, year: int, numbers: tuple[str, ...]) -> None:
    """The ERP files of the demo plus one product per number with T-ROHLING-ST in its list."""
    parts, bom = erp_files(year)
    more_parts = "".join(f"{no};product;Pumpe {no};;H87;;;;;;;;;\r\n" for no in numbers)
    more_bom = "".join(f"{no};10;T-ROHLING-ST;1;H87;1\r\n" for no in numbers)
    imported = check_erp_import(
        admin,
        parts=Upload(parts.name, parts.content + more_parts.encode()),
        bom=Upload(bom.name, bom.content + more_bom.encode()),
    )
    assert apply_erp_import(admin, imported).code is None


def dashboard_reads(client: Client) -> list[str]:
    """The SELECT statements of one request; context and transaction statements (set_config,
    SAVEPOINT) are not reads."""
    with CaptureQueriesContext(connection) as captured:
        assert client.get(DASHBOARD).status_code == 200
    return [
        q["sql"]
        for q in captured.captured_queries
        if q["sql"].startswith("SELECT") and "set_config" not in q["sql"]
    ]


def test_the_dashboard_reads_a_fixed_number_of_queries(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """06 4 (dashboard <= 1 s) needs a fixed number of reads: session and user (2), the last
    Scope 3 run, its result, the comparison (product result check and positions, 2), the
    hotspots of three dimensions (3), supplier names, products and their latest results (1 each);
    products and results are one query each, whatever their number (04 7.3: no position rows of
    product runs). K87-06: the number is the same with one product and with three, each with a
    completed run."""
    admin, built = demo
    start_run(admin, built.product_id)
    start_scope3(client)
    one = dashboard_reads(client)
    assert len(one) == 12
    assert sum('FROM "runs_position_result"' in sql for sql in one) == 1
    numbers = ("PG-4712", "PG-4713")
    add_products(admin, built.data_year, numbers)
    for number in numbers:
        with acting_as(admin):
            product_id = product_id_of(number)
        assert product_id is not None
        start_run(admin, product_id)
    page = client.get(DASHBOARD).content.decode()
    assert all(f'<th scope="row">{number}</th>' in page for number in numbers)
    assert len(dashboard_reads(client)) == len(one)


def test_a_supplier_does_not_reach_the_dashboard(client: Client, demo: tuple[Actor, Demo]) -> None:
    """AK-296: 404 for a supplier_member (accounts.middleware AREAS)."""
    supplier = Client()
    user = User.objects.filter(role="supplier_member").first()
    assert user is not None
    log_in(supplier, user)
    assert supplier.get(DASHBOARD).status_code == 404
