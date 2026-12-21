"""REQ-051 (00 Exposé, 03 5.4 J4; Plan P11 T2): the pilot product PG-4711 runs through all four
modules on an empty platform, over HTTP as operator and supplier, without the demo generator.

1. Stammdaten und ERP: company data (E1), seed factor set loaded, published and activated (E2),
   ERP import of parts and BOM (the files of suppliers.demo.erp_files).
2. Lieferantendaten: request for PG-4711, invitation of the S-STAHL administrator, redemption
   and login, site year and the hybrid entry of T-ROHLING-ST, submission, approval.
3. Berechnung: own manufacturing of B (service, the only way, Plan P10b D2), product run and
   Scope 3 run with one click each (REQ-045).
4. Dashboard und Export: dashboard, target tracking, report CSV and PACT file.

The expected figures are the acceptance values of reviews P09b, P10a and P10b (computed by hand
in tests/integration/suppliers/test_demo.py and tests/integration/runs/test_scope3.py): PCF 59.13
with own manufacturing, Scope 3 123 097 kg, delta 792, supplier data 48.4 %, data coverage
71.9 %; report and PACT file equal the golden files of P10a and P10b. The clock stands on
30.06.2026 (B = 2025) as for those files.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from collections.abc import Callable, Mapping
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.mail import EmailMessage
from django.test import Client
from django.utils import timezone

from co2platform.accounts.setup import COMMITMENTS_TEMPLATE
from co2platform.calc.types import GwpBasis
from co2platform.factors.sets import factor_sets
from co2platform.platform.access import Actor, acting_as
from co2platform.runs.selectors import scope3_result
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.demo import SITE_YEAR, erp_files
from tests.builders import (
    COMPANY_VALUES,
    NEW_PASSWORD,
    PASSWORD,
    active_user,
    actor_of,
    invitation_token,
    operator_org,
)

pytestmark = pytest.mark.django_db(transaction=True)
TODAY = dt.date(2026, 6, 30)
YEAR = 2025
REPORTING = Path(__file__).parent / "reporting"
REPORT_FILE = REPORTING / "report_scope3_demo.csv"
PACT_FILE = REPORTING / "pact_pg4711_demo.json"
UUID = "[0-9a-f-]{36}"


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today is 30.06.2026 for every reader of timezone.localdate() without a value."""
    real: Callable[..., dt.date] = timezone.localdate

    def localdate(value: dt.datetime | None = None, timezone: dt.tzinfo | None = None) -> dt.date:
        return TODAY if value is None else real(value, timezone)

    monkeypatch.setattr("django.utils.timezone.localdate", localdate)


def found(pattern: str, html: str) -> str:
    match = re.search(pattern, html, re.DOTALL)
    assert match is not None, pattern
    return match.group(1)


def post(client: Client, path: str, data: Mapping[str, object] | None = None) -> str:
    """A form sent as the browser does without htmx: Post/Redirect/Get, the target address."""
    answer = client.post(path, data or {})
    assert answer.status_code == 303, (path, answer.status_code)
    return str(answer["Location"])


def log_in(client: Client, email: str, password: str, home: str) -> None:
    sent = post(client, "/account/login/", {"email": email, "password": password})
    assert sent == home


def master_data_and_erp(operator: Client, admin: Actor) -> uuid.UUID:
    """Module 1: E1 and E2 complete the setup; the ERP import creates PG-4711, four purchased
    parts of B and the suppliers S-STAHL, S-ALU and S-KUPFER."""
    settings = {
        **COMPANY_VALUES,
        "privacy_url": "https://example.test/datenschutz",
        "commitments": COMMITMENTS_TEMPLATE,
        "confirm_commitments": "on",
        "version": "0",
    }
    assert post(operator, "/operator/settings/", settings) == "/operator/settings/"
    assert post(operator, "/operator/factor-sets/seed/") == "/operator/factor-sets/"
    seed = next(row.id for row in factor_sets(admin).rows if row.factor_set_id == "SEED")
    post(operator, f"/operator/factor-sets/{seed}/publish/")
    post(operator, f"/operator/factor-sets/{seed}/activate/", {"hints_checked": "on"})
    setup = operator.get("/operator/setup/").text
    assert '<td id="setup-e1">erledigt</td>' in setup
    assert '<td id="setup-e2">erledigt</td>' in setup
    parts, bom = erp_files(YEAR)
    files = {
        "parts": SimpleUploadedFile(parts.name, parts.content),
        "bom": SimpleUploadedFile(bom.name, bom.content),
    }
    checked = post(operator, "/operator/erp/imports/", files)
    applied = post(operator, f"{checked}apply/")
    assert "Der ERP-Import ist übernommen." in operator.get(applied).text
    products = operator.get("/operator/products/").text
    return uuid.UUID(found(rf'href="/operator/products/({UUID})/data-requests/"', products))


def supplier_data(
    operator: Client, supplier: Client, product: uuid.UUID, mailoutbox: list[EmailMessage]
) -> None:
    """Module 2: request of B for PG-4711, the S-STAHL administrator comes in through the mail
    and enters the site year and T-ROHLING-ST (hybrid_site, 10.2 kg steel, 03 E.2 to E.8);
    the operator approves the submitted version."""
    due = (TODAY + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    created = operator.post(
        f"/operator/products/{product}/data-requests/",
        {"data_year": str(YEAR), "due_date": due, "message": ""},
    )
    assert created.status_code == 200
    organizations = operator.get("/operator/organizations/").text
    stahl = found(
        rf"<tr><td>Stahl S GmbH</td>.*?/operator/organizations/({UUID})/invite/", organizations
    )
    invited = operator.post(
        f"/operator/organizations/{stahl}/invite/",
        {"email": "stahl@example.test", "role": "supplier_admin"},
    )
    assert "Einladung an stahl@example.test angelegt." in invited.text
    [mail] = [message for message in mailoutbox if message.to == ["stahl@example.test"]]
    opened = supplier.get(f"/account/invitations/{invitation_token(mail)}/")
    assert opened["Location"] == "/account/invitations/setup/"
    set_up = {"display_name": "Einkauf Stahl", "password": NEW_PASSWORD}
    assert post(supplier, "/account/invitations/setup/", set_up) == "/account/login/"
    log_in(supplier, "stahl@example.test", NEW_PASSWORD, "/supplier/")

    listed = supplier.get("/supplier/data-requests/").text
    request = found(rf'href="/supplier/data-requests/({UUID})/"', listed)
    base = f"/supplier/data-requests/{request}/"
    start = supplier.get(base).text
    item = found(rf"<td>T-ROHLING-ST</td>.*?{base}parts/({UUID})/steps/path/", start)
    assert post(supplier, f"{base}site-year/", {**SITE_YEAR, "lock_version": "0"}) == base
    steps = (
        ("path", {"entry_path": "hybrid_site"}),
        ("share", {"part_output": "10", "units_per_year": "1000"}),
        ("materials", {"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "10,2"}),
    )
    for lock_version, (step, values) in enumerate(steps):
        form = {"action": "next", "lock_version": str(lock_version), **values}
        post(supplier, f"{base}parts/{item}/steps/{step}/", form)
    submitted = {"lock_version": str(len(steps)), "confirmed": "1"}
    assert post(supplier, f"{base}parts/{item}/submit/", submitted) == base

    inbox = operator.get("/operator/reviews/").text
    version = found(rf'href="/operator/reviews/({UUID})/">T-ROHLING-ST</a>', inbox)
    assert post(operator, f"/operator/reviews/{version}/approve/") == "/operator/reviews/"


def calculation(operator: Client, admin: Actor, product: uuid.UUID) -> tuple[str, str]:
    """Module 3: own manufacturing of B before the product run (review P10b rule 1), then one
    click per run (REQ-045); the run page shows the PCF with own manufacturing."""
    own = OwnManufacturing(
        value=Decimal("4.5"),
        gwp=GwpBasis.AR6,
        data_year=YEAR,
        period_start=dt.date(YEAR, 1, 1),
        period_end=dt.date(YEAR, 12, 31),
        source_name="Energy bill of the plant",
        source_version=str(YEAR),
    )
    set_own_manufacturing(admin, product, own)
    product_run = post(operator, f"/operator/products/{product}/runs/")
    page = operator.get(product_run).text
    assert '<dd id="run-pcf">59,13 kg CO2e je Stück</dd>' in page
    scope3_run = post(operator, "/operator/runs/")
    return product_run, scope3_run


def test_the_pilot_product_runs_through_all_four_modules(
    client: Client, mailoutbox: list[EmailMessage]
) -> None:
    user = active_user(operator_org(set_up=False), role="operator_admin", email="a@example.test")
    admin = actor_of(user)
    operator, supplier = client, Client()
    log_in(operator, user.email, PASSWORD, "/operator/organizations/")

    product = master_data_and_erp(operator, admin)
    supplier_data(operator, supplier, product, mailoutbox)
    product_run, scope3_run = calculation(operator, admin, product)

    # Module 4: dashboard and target tracking from the stored runs.
    dashboard = operator.get("/operator/dashboard/").text
    assert '<dd id="scope3-total-t">123,097 t CO2e</dd>' in dashboard
    share = '<th scope="row">Anteil Lieferantendaten (ohne Zeilen-Rückfälle)</th><td>48,4 %</td>'
    assert share in dashboard
    assert '<th scope="row">Differenz zum Durchschnittswert</th><td>792,00</td>' in dashboard
    assert "<td>Pumpengehäuse</td><td>59,13</td>" in dashboard
    progress = operator.get("/operator/suppliers/progress/").text
    assert "<li>Datenabdeckung nach Einkaufswert der erfassten Kaufteile 71,9 % " in progress

    # Report CSV (P10a golden file): cutoff and run id are the only filled-in values.
    run_id = uuid.UUID(scope3_run.rstrip("/").rpartition("/")[2])
    report = post(operator, "/operator/reports/scope3/report.csv", {"run_id": str(run_id)})
    csv = operator.get(report)
    assert csv["Content-Disposition"] == (
        f'attachment; filename="bericht_scope3_{YEAR}_{str(run_id)[:8]}.csv"'
    )
    with acting_as(admin):
        values = scope3_result(run_id)
    assert values is not None
    cutoff = timezone.localtime(values.cutoff).isoformat(timespec="seconds")
    expected = REPORT_FILE.read_text(encoding="utf-8").format(cutoff=cutoff, run_id=run_id)
    assert csv.content.decode("utf-8-sig") == expected.replace("\n", "\r\n")

    # PACT file (P10b golden file): no block, id and created are the only filled-in values.
    preview = operator.get(f"{product_run}exports/pact/").text
    assert 'id="pact-blocks"' not in preview
    answer = operator.post(f"{product_run}exports/pact.json")
    assert answer.status_code == 200
    assert answer["Content-Type"] == "application/json"
    actual = json.loads(answer.content)
    footprint = actual["data"][0]
    golden = (
        PACT_FILE.read_text(encoding="utf-8")
        .replace("{{id}}", footprint["id"])
        .replace("{{created}}", footprint["created"])
    )
    assert actual == json.loads(golden)
