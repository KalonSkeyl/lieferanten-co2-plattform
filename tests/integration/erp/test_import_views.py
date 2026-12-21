"""ERP import pages (03 B.4): upload, preview, apply, discard; refusal rendered on the page."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.functions import Now
from django.test import Client

from co2platform.accounts.models import User
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.models import StagedUpload
from tests.builders import (
    AK_020_BOM,
    AK_020_PARTS,
    ERP_BOM_HEADER,
    ERP_PARTS_HEADER,
    active_user,
    csv_file,
    log_in,
    operator_org,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def member(client: Client) -> User:
    user = active_user(operator_org(), role="operator_member", email="member@example.test")
    log_in(client, user)
    return user


def files() -> dict[str, SimpleUploadedFile]:
    return {
        "parts": SimpleUploadedFile("parts.csv", csv_file(ERP_PARTS_HEADER, *AK_020_PARTS)),
        "bom": SimpleUploadedFile("bom.csv", csv_file(ERP_BOM_HEADER, *AK_020_BOM)),
    }


def test_upload_preview_apply(client: Client, member: User) -> None:
    page = client.get("/operator/erp/imports/")
    assert page.status_code == 200
    assert 'id="import-check"' in page.text
    checked = client.post("/operator/erp/imports/", files())
    assert checked.status_code == 303
    preview = client.get(checked["Location"])
    assert "Teile: 2 neu, 0 geändert" in preview.text
    assert "Lieferanten: 2 neu, 0 geändert" in preview.text
    assert "Hinweise (2)" in preview.text
    done = client.post(f"{checked['Location']}apply/")
    assert done.status_code == 303
    result = client.get(done["Location"])
    assert "Der ERP-Import ist übernommen." in result.text
    assert ">übernommen<" in result.text
    assert 'id="import-apply"' not in result.text


def test_without_files_the_form_answers_422(client: Client, member: User) -> None:
    response = client.post("/operator/erp/imports/", {})
    assert response.status_code == 422
    assert "Wählen Sie den Teilestamm, die Stückliste oder beide." in response.text


def test_r6b_04_an_empty_file_is_reported_as_empty(client: Client, member: User) -> None:
    checked = client.post("/operator/erp/imports/", {"parts": SimpleUploadedFile("parts.csv", b"")})
    assert checked.status_code == 303
    page = client.get(checked["Location"])
    assert "Die Datei ist leer." in page.text
    assert 'id="import-apply"' not in page.text


def test_report_of_an_invalid_file(client: Client, member: User) -> None:
    bad = SimpleUploadedFile(
        "parts.csv", csv_file(ERP_PARTS_HEADER, "#A1;purchased;Teil;;H87;;;;;;;;;")
    )
    checked = client.post("/operator/erp/imports/", {"parts": bad})
    page = client.get(checked["Location"])
    assert "Prüfbericht" in page.text
    assert "VAL_PATTERN" in page.text
    assert 'id="import-apply"' not in page.text


def test_stale_preview_is_a_409_page(client: Client, member: User) -> None:
    checked = client.post("/operator/erp/imports/", files())
    actor = Actor(
        user_id=member.pk,
        org_id=member.org_id,
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_MEMBER,
    )
    with acting_as(actor):
        StagedUpload.objects.update(expires_at=Now() - timedelta(seconds=1))
    response = client.post(f"{checked['Location']}apply/")
    assert response.status_code == 409
    assert "Seit der Prüfung haben sich die Daten geändert." in response.text


def test_discard_returns_to_the_upload(client: Client, member: User) -> None:
    checked = client.post("/operator/erp/imports/", files())
    response = client.post(f"{checked['Location']}discard/")
    assert response["Location"] == "/operator/erp/imports/"


def test_organization_list_links_the_erp_import(client: Client, member: User) -> None:
    assert 'href="/operator/erp/imports/"' in client.get("/operator/organizations/").text
