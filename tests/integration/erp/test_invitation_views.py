"""Sammeleinladung pages (03 D.7): upload, preview, send, discard; AK-119 for operator_member."""

from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from co2platform.accounts.models import User
from co2platform.erp.models import SupplierNumber
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from tests.builders import active_user, csv_file, log_in, operator_org, supplier_org

pytestmark = pytest.mark.django_db(transaction=True)

HEADER = "ERP-Lieferantennummer;E-Mail-Adresse"


@pytest.fixture
def admin(client: Client) -> User:
    user = active_user(operator_org(), role="operator_admin", email="admin@example.test")
    actor = Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )
    with acting_as(actor):
        for number in ("S-STAHL", "S-DREH"):
            SupplierNumber.objects.create(
                supplier_no=number, version=1, supplier_org=supplier_org(number)
            )
    log_in(client, user)
    return user


def upload(*lines: str) -> dict[str, SimpleUploadedFile]:
    return {"file": SimpleUploadedFile("einladungen.csv", csv_file(HEADER, *lines))}


def test_upload_preview_send(client: Client, admin: User) -> None:
    page = client.get("/operator/invitations/imports/")
    assert 'id="invitations-check"' in page.text
    checked = client.post(
        "/operator/invitations/imports/",
        upload("S-STAHL;a@stahl.example", "S-STAHL;b@stahl.example", "S-DREH;c@dreh.example"),
    )
    assert checked.status_code == 303
    preview = client.get(checked["Location"])
    assert "3 Einladungen an 2 Lieferanten" in preview.text
    done = client.post(f"{checked['Location']}apply/")
    assert done.status_code == 303
    result = client.get(done["Location"])
    assert "3 Einladungen angelegt. Die E-Mails sind unterwegs." in result.text
    assert 'id="invitations-apply"' not in result.text


def test_report_names_row_and_column(client: Client, admin: User) -> None:
    checked = client.post("/operator/invitations/imports/", upload("S-XYZ;a@x.example"))
    page = client.get(checked["Location"])
    assert "Lieferantennummer S-XYZ ist unbekannt." in page.text
    assert "<td>ERP-Lieferantennummer</td>" in page.text
    assert 'id="invitations-apply"' not in page.text


def test_without_file_the_form_answers_422(client: Client, admin: User) -> None:
    response = client.post("/operator/invitations/imports/", {})
    assert response.status_code == 422
    assert "Wählen Sie eine CSV-Datei aus." in response.text


def test_r6b_04_an_empty_file_makes_the_form_invalid_and_answers_422(
    client: Client, admin: User
) -> None:
    empty = {"file": SimpleUploadedFile("einladungen.csv", b"")}
    response = client.post("/operator/invitations/imports/", empty)
    assert response.status_code == 422


def test_discard_returns_to_the_upload(client: Client, admin: User) -> None:
    checked = client.post("/operator/invitations/imports/", upload("S-DREH;c@dreh.example"))
    response = client.post(f"{checked['Location']}discard/")
    assert response["Location"] == "/operator/invitations/imports/"


def test_organization_list_links_the_sammeleinladung(client: Client, admin: User) -> None:
    assert 'href="/operator/invitations/imports/"' in client.get("/operator/organizations/").text


def test_ak_119_operator_member_gets_403(client: Client) -> None:
    org = operator_org()
    log_in(client, active_user(org, role="operator_member", email="m@example.test"))
    response = client.get("/operator/invitations/imports/")
    assert response.status_code == 403
    assert "Für diese Aktion fehlt Ihnen die Berechtigung." in response.text
    assert (
        'href="/operator/invitations/imports/"' not in client.get("/operator/organizations/").text
    )
