"""Pages of the supplier CSV (03 F.2, F.3, GR-11, GR-12; 06 route list; 07 OP07-1): download,
upload, report, preview, apply with "Trotzdem übernehmen", discard."""

from __future__ import annotations

import re
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from co2platform.accounts.models import User
from co2platform.platform.access import acting_as
from co2platform.suppliers.entry import save_entry, save_site_year
from co2platform.suppliers.imports import Upload, apply_supplier_csv, check_supplier_csv
from co2platform.suppliers.models import ImportLog
from co2platform.suppliers.template import MASS
from tests.builders import SITE_2025, StahlRequest, log_in, stahl_request
from tests.integration.suppliers.test_csv_check import csv, line, rohling

pytestmark = pytest.mark.django_db(transaction=True)
HTMX = {"HX-Request": "true"}
# 07 OP07-1: the materials step with 50 lines, as page and as the answer to a line action.
PAGE_MAX_BYTES = 250_000


@pytest.fixture
def world(client: Client) -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    log_in(client, User.objects.get(pk=found.supplier.user_id))
    return found


def base(world: StahlRequest) -> str:
    return f"/supplier/data-requests/{world.request_id}/"


def upload(client: Client, world: StahlRequest, content: bytes) -> str:
    file = SimpleUploadedFile("werte.csv", content, content_type="text/csv")
    response = client.post(f"{base(world)}imports/", {"file": file})
    assert response.status_code == 303
    return str(response["Location"])


def test_start_page_links_template_and_upload(client: Client, world: StahlRequest) -> None:
    html = client.get(base(world)).content.decode()
    assert f'href="{base(world)}template.csv"' in html
    assert f'href="{base(world)}imports/"' in html
    response = client.get(f"{base(world)}template.csv")
    assert response.status_code == 200
    assert response["Content-Type"] == "text/csv; charset=utf-8"
    assert response["Content-Disposition"] == 'attachment; filename="co2-rechenhilfe_2025.csv"'
    assert response.content.startswith(b"\xef\xbb\xbf")


def test_upload_without_file_and_with_errors(client: Client, world: StahlRequest) -> None:
    page = client.get(f"{base(world)}imports/")
    assert page.status_code == 200
    assert 'id="import-check"' in page.content.decode()
    missing = client.post(f"{base(world)}imports/", {})
    assert missing.status_code == 422
    assert "Wählen Sie eine CSV-Datei aus." in missing.content.decode()
    location = upload(client, world, csv(rohling(world, **{MASS: "abc"})))
    assert re.fullmatch(rf"{base(world)}imports/[0-9a-f-]{{36}}/", location)
    report = client.get(location).content.decode()
    assert "Prüfbericht" in report
    assert "VAL_NUMBER_FORMAT" in report
    assert 'id="import-apply"' not in report


def test_k83_01_an_empty_file_is_csv_empty_not_no_file(client: Client, world: StahlRequest) -> None:
    """P06b rule 7: a present file of 0 bytes reaches the check, is logged and named CSV_EMPTY."""
    location = upload(client, world, b"")
    report = client.get(location).content.decode()
    assert "CSV_EMPTY" in report
    assert "The submitted file is empty" not in report
    with acting_as(world.supplier):
        log = ImportLog.objects.get()
    assert (log.state, [e["code"] for e in log.report], log.file_size) == (
        "invalid",
        ["CSV_EMPTY"],
        0,
    )


def test_preview_apply_and_discard(client: Client, world: StahlRequest) -> None:
    location = upload(client, world, csv(rohling(world, **{MASS: "9"})))
    preview = client.get(location).content.decode()
    assert "T-ROHLING-ST</td><td>neuer Entwurf</td><td>1</td>" in preview
    assert "Hinweise (1)" in preview
    assert "H_MASS_BELOW_PART" in preview
    applied = client.post(f"{location}apply/")
    assert (applied.status_code, applied["Location"]) == (303, base(world))
    assert "Die Datei ist übernommen" in client.get(base(world)).content.decode()
    again = upload(client, world, csv(rohling(world)))
    assert "ersetzt Ihren Entwurf" in client.get(again).content.decode()
    discarded = client.post(f"{again}discard/")
    assert (discarded.status_code, discarded["Location"]) == (303, base(world))
    assert client.get(again).content.decode().count('id="import-apply"') == 0


def test_a_changed_draft_offers_trotzdem_uebernehmen(client: Client, world: StahlRequest) -> None:
    item_id = world.items["T-ROHLING-ST"].pk
    form = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, item_id, "path", form)
    location = upload(client, world, csv(rohling(world)))
    form = {"action": "save_draft", "lock_version": "1", "entry_path": "trade_goods"}
    save_entry(world.supplier, world.request_id, item_id, "path", form)
    refused = client.post(f"{location}apply/")
    html = refused.content.decode()
    assert refused.status_code == 409
    assert "Seit der Prüfung wurde der Entwurf von 1 Teil geändert: T-ROHLING-ST." in html
    assert 'id="import-force"' in html
    assert 'id="import-cancel"' in html
    forced = client.post(f"{location}apply/", {"force": "1"})
    assert forced.status_code == 303


def test_another_request_or_user_sees_no_import(client: Client, world: StahlRequest) -> None:
    location = upload(client, world, csv(rohling(world)))
    other = location.replace(str(world.request_id), str(uuid.uuid4()))
    assert client.get(other).status_code == 404


def test_op07_1_fifty_lines_stay_below_250_kb(client: Client, world: StahlRequest) -> None:
    lines = [line(world, "steel_unalloyed", f"0,{index + 10}") for index in range(49)]
    import_id = check_supplier_csv(
        world.supplier, world.request_id, Upload("werte.csv", csv(rohling(world), *lines))
    )
    assert apply_supplier_csv(world.supplier, import_id).code is None
    step = f"{base(world)}parts/{world.items['T-ROHLING-ST'].pk}/steps/materials/"
    page = client.get(step)
    assert page.status_code == 200
    assert page.content.decode().count('name="line-50-input_mass_kg"') == 1
    assert len(page.content) <= PAGE_MAX_BYTES
    values = {"action": "line_save:50", "lock_version": "1", "line-50-input_mass_kg": "0,7"}
    answer = client.post(step, values, headers=HTMX)
    assert answer.status_code == 200
    assert len(answer.content) <= PAGE_MAX_BYTES
