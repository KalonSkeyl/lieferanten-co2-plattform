"""The Scope 3 report (03 K.3, REQ-044; 05 9.3; Plan P10a): page, protocol, download and the CSV
against a fixed expected file built from the demo dataset (suppliers.demo.build_demo) with the
clock on 30.06.2026, so B = 2025 (05 2.13); only cutoff and run id are filled in. The values are
those computed by hand in tests/integration/runs/test_scope3.py: 123 097 kg CO2e, supplier data
48.4 %, estimate 51.6 %."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from co2platform.accounts.models import User
from co2platform.audit.models import AuditEvent
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.locks import try_lock_calc_run
from co2platform.reporting.dashboard import PROCUREMENT_LABEL
from co2platform.reporting.models import ReportExport
from co2platform.reporting.report import ReportRow, report_rows
from co2platform.runs.selectors import scope3_result
from co2platform.suppliers.demo import Demo
from tests.builders import interrupted_run, log_in
from tests.integration.reporting.conftest import start_scope3
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
REPORT = "/operator/reports/scope3/"
CREATE = "/operator/reports/scope3/report.csv"
EXPECTED = Path(__file__).with_name("report_scope3_demo.csv")
TODAY = dt.date(2026, 6, 30)


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today is 30.06.2026 for every reader of timezone.localdate() without a value."""
    real: Callable[..., dt.date] = timezone.localdate

    def localdate(value: dt.datetime | None = None, timezone: dt.tzinfo | None = None) -> dt.date:
        return TODAY if value is None else real(value, timezone)

    monkeypatch.setattr("django.utils.timezone.localdate", localdate)


def test_the_report_page_without_a_scope3_run_names_the_year(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """AK-318 for the reference year: RPT_NO_SCOPE3_RUN on the page and as 409 on POST."""
    assert (reverse("reporting:report"), reverse("reporting:report-create")) == (REPORT, CREATE)
    page = client.get(REPORT).content.decode()
    assert '<p id="report-blocked">Für 2025 gibt es keinen Scope-3-Lauf.</p>' in page
    assert "Bericht erzeugen" not in page
    answer = client.post(CREATE)
    assert answer.status_code == 409
    assert "Für 2025 gibt es keinen Scope-3-Lauf." in answer.content.decode()
    with acting_as(demo[0]):
        assert ReportExport.objects.count() == 0


def test_the_report_csv_is_the_expected_file_of_the_demo(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """AK-322, AK-319: file name, header "Kennzahl; Wert; Einheit; Erläuterung", one row per
    figure of 05 9.3, emissions in t and kg; numbers in the export normal form (05 11.5) after
    the places of K.3; UTF-8 with BOM and CRLF (06 10.6). AK-865: no prefill row at k = 0. A
    second GET gives the same bytes and no new protocol row or audit entry (R10a-04)."""
    admin, _ = demo
    run_id = start_scope3(client)
    answer = client.post(CREATE, {"run_id": str(run_id)})
    assert answer.status_code == 303
    with acting_as(admin):
        export = ReportExport.objects.get()
        event = AuditEvent.objects.get(action="export.created")
        values = scope3_result(run_id)
    assert values is not None
    assert answer["Location"] == f"/operator/reports/scope3/{export.pk}/report.csv"
    assert (export.run_id, event.object_id, event.new) == (
        run_id,
        export.pk,
        {"run_id": str(run_id), "format": "report"},
    )
    download = client.get(answer["Location"])
    assert download.status_code == 200
    assert download["Content-Type"] == "text/csv; charset=utf-8"
    name = f"bericht_scope3_2025_{str(run_id)[:8]}.csv"
    assert download["Content-Disposition"] == f'attachment; filename="{name}"'
    content = download.content
    assert content.startswith(b"\xef\xbb\xbfKennzahl;Wert;Einheit;Erl\xc3\xa4uterung\r\n")
    cutoff = timezone.localtime(values.cutoff).isoformat(timespec="seconds")
    expected = EXPECTED.read_text(encoding="utf-8").format(cutoff=cutoff, run_id=run_id)
    assert content.decode("utf-8-sig") == expected.replace("\n", "\r\n")
    assert "davon unverändert bestätigte Vorbelegungen" not in expected
    assert "Stahl S GmbH" not in expected
    again = client.get(answer["Location"])
    assert again.content == content
    with acting_as(admin):
        assert ReportExport.objects.count() == 1
        assert AuditEvent.objects.filter(action="export.created").count() == 1
    # Q-52 (K87-02): not "am gesamten Einkauf"; the sum of the imported purchase values of B
    # (the fixed report text of 05 9 keeps its words).
    assert "Anteil an den importierten Einkaufsdaten;100;%;" in expected
    assert "%;Anteil der erfassten Kaufteile am gesamten Einkauf" not in expected
    assert "\nAnteil der erfassten Kaufteile am gesamten Einkauf" not in expected


def test_the_rows_name_prefills_missing_totals_and_uncaptured_codes(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """The branches the demo does not reach, on its stored values: AK-821 (prefill row at
    k > 0, 05 9.3 wording), the fixed sentence without a procurement total in value and note
    (05 8.9), "nicht bestimmbar" without captured parts, AK-837 (count and purchase value per
    main code, no part number) and "nicht definiert" instead of 0 (03 J Fehlerfälle)."""
    admin, _ = demo
    run_id = start_scope3(client)
    with acting_as(admin):
        stored = scope3_result(run_id)
    assert stored is not None
    values = replace(
        stored,
        input_lines_prefill_unchanged=5,
        input_lines_total=12,
        procurement_coverage=None,
        subset_complete=None,
        pds_percent=None,
        uncaptured_by_code=(("NC_NO_WEIGHT", 2, Decimal("5000.00")),),
    )
    rows = report_rows(values)
    sentence = "Gesamteinkauf nicht angegeben: Anteil der erfassten Kaufteile am Einkauf unbekannt"
    prefill = "davon unverändert bestätigte Vorbelegungen: 5 von 12 Einsatzzeilen"
    assert ReportRow(prefill, "5", "Einsatzzeilen", "") in rows
    assert ReportRow(PROCUREMENT_LABEL, sentence, "", sentence) in rows
    assert ReportRow("alle erfassten Kaufteile berechnet", "nicht bestimmbar", "", "") in rows
    assert ReportRow("Primärdatenanteil (PACT)", "nicht definiert", "%", "") in rows
    assert rows[-1] == ReportRow("nicht berechenbar: NC_NO_WEIGHT", "2", "Kaufteile", "5000 EUR")
    page_rows = report_rows(values, display=True)
    assert page_rows[-1] == ReportRow(
        "nicht berechenbar: NC_NO_WEIGHT", "2", "Kaufteile", "5.000,00 EUR"
    )
    assert ReportRow("Primärdatenanteil (PACT)", "nicht definiert", "%", "") in page_rows
    labels = [row.label for row in rows]
    assert labels.index(prefill) == labels.index("davon Einsatzstoffe aus Lieferanten-Mengen") + 1


def test_the_report_page_shows_the_rows_of_the_csv(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """AK-777: the same rows as a table, K87-04: with the display form of 05 11.5 (decimal
    comma, as on the dashboard) and a caption, the file keeps the export normal form; the
    dashboard leads to the page (K.3 Nr. 1)."""
    admin, _ = demo
    run_id = start_scope3(client)
    dashboard = client.get(reverse("reporting:dashboard")).content.decode()
    assert f'<a href="{REPORT}">Bericht Scope 3 ansehen und erzeugen</a>' in dashboard
    page = client.get(REPORT).content.decode()
    assert f'<form method="post" action="{CREATE}">' in page
    assert f'<input type="hidden" name="run_id" value="{run_id}">' in page
    assert f'<th scope="row">Lauf-ID</th><td>{run_id}</td>' in page
    assert "<caption>Bericht Scope 3</caption>" in page
    assert '<th scope="row">Emissionen</th><td>123,097</td><td>t CO2e</td>' in page
    assert '<th scope="row">Emissionen</th><td>123.097,00</td><td>kg CO2e</td>' in page
    assert (
        '<th scope="row">Anteil Lieferantendaten (ohne Zeilen-Rückfälle)</th><td>48,4</td>'
        "<td>%</td>"
    ) in page
    assert (
        '<th scope="row">Datenqualität (PACT)</th><td>1,2</td><td></td><td>geografisch</td>' in page
    )
    assert "<td>123.097</td>" not in page
    assert (
        f'<th scope="row">{PROCUREMENT_LABEL}</th><td>100,0</td><td>%</td>'
        "<td>Summe der importierten Einkaufswerte von 2025; Dienstleistungen und "
        "Investitionsgüter sind darin nicht enthalten</td>"
    ) in page
    with acting_as(admin):
        values = scope3_result(run_id)
    assert values is not None
    shown = report_rows(values, display=True)
    assert [(r.label, r.unit) for r in shown] == [(r.label, r.unit) for r in report_rows(values)]


def test_the_report_keeps_the_last_completed_scope3_run_after_unfinished_ones(
    client: Client, demo: tuple[Actor, Demo], session: Session
) -> None:
    """K87-03: a later head with only `started` and a later `aborted(CALC_RUNNING)` run do not
    replace the completed run, neither on the page nor in the protocol row."""
    admin, _ = demo
    completed = start_scope3(client)
    interrupted_run(admin)
    session.begin(admin)
    assert session.run(try_lock_calc_run)
    assert client.post(reverse("runs:runs")).status_code == 409
    session.rollback()
    page = client.get(REPORT).content.decode()
    assert f'<th scope="row">Lauf-ID</th><td>{completed}</td>' in page
    assert client.post(CREATE, {"run_id": str(completed)}).status_code == 303
    with acting_as(admin):
        assert ReportExport.objects.get().run_id == completed


def test_a_report_is_only_created_for_the_run_the_page_showed(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """R10a-02: the form names the shown run; a missing, malformed, unknown or no longer
    current run id is 409 as an error page with neither protocol row nor audit entry, and the
    run of the form is the run of the row (not the last one at the time of the POST)."""
    admin, _ = demo
    shown = start_scope3(client)
    newer = start_scope3(client)
    assert newer != shown
    for data in (
        {},
        {"run_id": "not-a-uuid"},
        {"run_id": str(uuid.uuid7())},
        {"run_id": str(shown)},
    ):
        answer = client.post(CREATE, data)
        assert answer.status_code == 409, data
        assert "<html" in answer.content.decode()
    with acting_as(admin):
        assert ReportExport.objects.count() == 0
        assert AuditEvent.objects.filter(action="export.created").count() == 0
    assert client.post(CREATE, {"run_id": str(newer)}).status_code == 303
    with acting_as(admin):
        assert ReportExport.objects.get().run_id == newer


def test_an_unknown_export_and_a_supplier_get_404(client: Client, demo: tuple[Actor, Demo]) -> None:
    """An export id without a row is 404; a supplier_member gets 404 for every report address
    (accounts.middleware AREAS; RZ-89 has no supplier cells)."""
    run_id = start_scope3(client)
    location = client.post(CREATE, {"run_id": str(run_id)})["Location"]
    unknown = f"/operator/reports/scope3/{uuid.uuid7()}/report.csv"
    assert client.get(unknown).status_code == 404
    supplier = Client()
    user = User.objects.filter(role="supplier_member").first()
    assert user is not None
    log_in(supplier, user)
    assert [supplier.get(REPORT).status_code, supplier.get(location).status_code] == [404, 404]
    assert supplier.post(CREATE).status_code == 404


def test_creating_a_report_needs_the_csrf_token(demo: tuple[Actor, Demo]) -> None:
    """06 8.4: POST without token is refused with 403; nothing is protocolled."""
    admin, _ = demo
    strict = Client(enforce_csrf_checks=True)
    log_in(strict, User.objects.get(pk=admin.user_id))
    assert strict.post(CREATE).status_code == 403
    with acting_as(admin):
        assert ReportExport.objects.count() == 0
