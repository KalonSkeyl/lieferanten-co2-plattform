"""The PACT pages (Plan P10b T4; 03 K.2 Nr. 1 to 4, 06 10.6): the link on the run page, the
preview with blocks or with figures, comment and warnings, the file as download, the refusal as
409 page, the rights of RZ-87 and RZ-88 and the CSRF check."""

from __future__ import annotations

import datetime as dt
import html
import json
import uuid
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from co2platform.accounts.models import User
from co2platform.audit.models import AuditEvent
from co2platform.calc.types import GwpBasis
from co2platform.platform.access import Actor, acting_as
from co2platform.reporting import pact
from co2platform.reporting.models import PactExport
from co2platform.runs.services import start_run
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.demo import Demo
from tests.builders import company_config, log_in

pytestmark = pytest.mark.django_db(transaction=True)
LINK = "Exportieren (PACT-Datenmodell 3.0.3)"
BUTTON = "Datei erzeugen"
NEWER = "Für dieses Produkt gibt es einen neueren Lauf"


def preview_url(run_id: uuid.UUID) -> str:
    return reverse("reporting:pact-preview", args=[run_id])


def create_url(run_id: uuid.UUID) -> str:
    return reverse("reporting:pact-create", args=[run_id])


def make_exportable(admin: Actor, built: Demo) -> None:
    company_config(admin)
    own = OwnManufacturing(
        value=Decimal("4.5"),
        gwp=GwpBasis.AR6,
        data_year=built.data_year,
        period_start=dt.date(built.data_year, 1, 1),
        period_end=dt.date(built.data_year, 12, 31),
        source_name="Energy bill of the plant",
        source_version=str(built.data_year),
    )
    set_own_manufacturing(admin, built.product_id, own)


def text_of(client: Client, url: str) -> str:
    answer = client.get(url)
    assert answer.status_code == 200
    return html.unescape(answer.content.decode())


def test_the_run_page_links_to_the_preview(client: Client, demo: tuple[Actor, Demo]) -> None:
    admin, built = demo
    run_id = start_run(admin, built.product_id)
    page = text_of(client, reverse("runs:run", args=[run_id]))
    assert LINK in page
    assert f'href="{preview_url(run_id)}"' in page


def test_the_preview_of_the_demo_lists_every_block_and_offers_no_file(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    admin, built = demo
    company_config(admin)
    page = text_of(client, preview_url(start_run(admin, built.product_id)))
    assert pact.TEXTS["EXP_NO_OWN_MANUFACTURING"] in page
    assert pact.TEXTS["EXP_GWP_NONE_KNOWN"] in page
    assert BUTTON not in page


def test_the_preview_without_block_shows_figures_comment_and_warnings(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    admin, built = demo
    make_exportable(admin, built)
    page = text_of(client, preview_url(start_run(admin, built.product_id)))
    assert pact.LABEL in page
    assert "59,13 kg CO2e je Stück" in page
    assert (
        "Ausschlussanteil ab 3 %: Abweichung von PACT 3.3.1.2 wird im Kommentar offengelegt."
        in page
    )
    assert "Schätzanteil (nur Materialherstellung) 50,4 %: Hinweis im Kommentar." in page
    assert pact.C0 in page and pact.C12 in page
    assert BUTTON in page
    assert "PACT-konform" not in page


def test_creating_the_file_answers_with_the_download(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    admin, built = demo
    make_exportable(admin, built)
    run_id = start_run(admin, built.product_id)
    answer = client.post(create_url(run_id))
    assert answer.status_code == 200
    assert answer["Content-Type"] == "application/json"
    name = f"pact_PG-4711_{built.data_year}_{str(run_id)[:8]}.json"
    assert answer["Content-Disposition"] == f'attachment; filename="{name}"'
    document = json.loads(answer.content)
    assert pact.schema_errors(document) == []
    assert b"PACT-konform" not in answer.content


def test_a_block_at_creation_answers_409_with_the_block_list(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    admin, built = demo
    company_config(admin)
    run_id = start_run(admin, built.product_id)
    answer = client.post(create_url(run_id))
    page = html.unescape(answer.content.decode())
    assert answer.status_code == 409
    assert pact.TEXTS["EXP_NO_OWN_MANUFACTURING"] in page
    assert BUTTON not in page
    with acting_as(admin):
        assert not PactExport.objects.exists()
        blocked = list(
            AuditEvent.objects.filter(action="export.blocked").values_list("new", flat=True)
        )
    assert blocked == [
        {
            "run_id": str(run_id),
            "format": "pact",
            "codes": "EXP_NO_OWN_MANUFACTURING, EXP_GWP_NONE_KNOWN",
        }
    ]


def test_a_newer_completed_run_is_named_as_a_note_of_the_preview_of_the_older_one(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    """K88-04: 03 PR-K.A2 allows the export of the older run but asks for the note; it is no
    block, the button stays."""
    admin, built = demo
    make_exportable(admin, built)
    older = start_run(admin, built.product_id)
    assert NEWER not in text_of(client, preview_url(older))
    newer = start_run(admin, built.product_id)
    page = text_of(client, preview_url(older))
    assert NEWER in page and BUTTON in page
    assert "Die Datei zeigt den älteren Stand als aktiv." in page
    assert NEWER not in text_of(client, preview_url(newer))


def test_a_supplier_gets_404_for_preview_and_creation(
    client: Client, demo: tuple[Actor, Demo]
) -> None:
    admin, built = demo
    make_exportable(admin, built)
    run_id = start_run(admin, built.product_id)
    supplier = Client()
    user = User.objects.filter(role="supplier_member").first()
    assert user is not None
    log_in(supplier, user)
    assert supplier.get(preview_url(run_id)).status_code == 404
    assert supplier.post(create_url(run_id)).status_code == 404


def test_an_unknown_run_gets_404(client: Client, demo: tuple[Actor, Demo]) -> None:
    assert client.get(preview_url(uuid.uuid7())).status_code == 404
    assert client.post(create_url(uuid.uuid7())).status_code == 404


def test_creating_the_file_needs_the_csrf_token(demo: tuple[Actor, Demo]) -> None:
    admin, built = demo
    make_exportable(admin, built)
    run_id = start_run(admin, built.product_id)
    strict = Client(enforce_csrf_checks=True)
    log_in(strict, User.objects.get(pk=admin.user_id))
    assert strict.post(create_url(run_id)).status_code == 403
    with acting_as(admin):
        assert not PactExport.objects.exists()
