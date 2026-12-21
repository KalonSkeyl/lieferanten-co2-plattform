"""Pages of the factor import (03 L.1, 06 10.4): upload, report or preview, apply, discard."""

from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from co2platform.accounts.models import Organization, User
from tests import builders

pytestmark = pytest.mark.django_db(transaction=True)
UPLOAD = "/operator/factors/imports/"


@pytest.fixture
def operator_org() -> Organization:
    return builders.operator_org()


@pytest.fixture
def admin(operator_org: Organization) -> User:
    return builders.active_user(operator_org, role="operator_admin", email="betreiber@example.test")


def upload(client: Client, content: bytes, draft: str = "") -> str:
    response = client.post(
        UPLOAD,
        {"file": SimpleUploadedFile("faktoren.csv", content), "factor_set_id": draft},
    )
    assert response.status_code == 303
    return response["Location"]


def test_check_shows_preview_and_apply_takes_it(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    page_url = upload(client, builders.factor_file(builders.factor_line()), draft="TEST-2026")
    page = client.get(page_url).content.decode()
    assert "1 neue Faktoren, 0 neue Versionen, 0 unverändert" in page
    assert "TEST-2026" in page
    response = client.post(f"{page_url}apply/")
    assert (response.status_code, response["Location"]) == (303, page_url)
    page = client.get(page_url).content.decode()
    assert "Der Import ist übernommen." in page
    assert '<dd id="import-state">übernommen</dd>' in page
    assert 'id="import-apply"' not in page


def test_invalid_file_shows_the_report(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    content = builders.factor_file(builders.factor_line(licence=""))
    page = client.get(upload(client, content)).content.decode()
    assert "fehlerhaft, nichts übernommen" in page
    assert "<td>2</td><td>licence</td><td></td>" in page
    assert "FAC_LICENCE_MISSING" in page
    assert 'id="import-apply"' not in page


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"\xef\xbb\xbf", "CSV_EMPTY"),
        (
            builders.factor_file(builders.factor_line()).replace(b"Stahl", b"St\xe4hl\x00"),
            "CSV_ENCODING",
        ),
    ],
    ids=["only-bom", "nul-in-cp1252"],
)
def test_r6a_02_an_undecodable_file_gives_a_report_page_not_an_error(
    client: Client, admin: User, content: bytes, code: str
) -> None:
    builders.log_in(client, admin)
    page = client.get(upload(client, content)).content.decode()
    assert code in page
    assert 'id="import-apply"' not in page


def test_bad_draft_id_stays_on_the_form(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    response = client.post(
        UPLOAD, {"file": SimpleUploadedFile("f.csv", b"x"), "factor_set_id": "klein"}
    )
    assert response.status_code == 422
    assert "Die Kennung darf nur Großbuchstaben" in response.content.decode()


def test_discard_returns_to_the_upload(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    page_url = upload(client, builders.factor_file(builders.factor_line()))
    response = client.post(f"{page_url}discard/", follow=True)
    assert response.redirect_chain == [(UPLOAD, 303)]
    assert "Der Import ist verworfen; die Datei ist gelöscht." in response.content.decode()


def test_member_may_not_import(client: Client, operator_org: Organization) -> None:
    member = builders.active_user(
        operator_org, role="operator_member", email="mitglied@example.test"
    )
    builders.log_in(client, member)
    response = client.post(UPLOAD, {"file": SimpleUploadedFile("f.csv", b"x")})
    assert response.status_code == 403


def test_stale_preview_answers_409_and_keeps_expired(client: Client, admin: User) -> None:
    builders.log_in(client, admin)
    first = upload(client, builders.factor_file(builders.factor_line()))
    second = upload(client, builders.factor_file(builders.factor_line(factor_id="F-2")))
    client.post(f"{first}apply/")
    response = client.post(f"{second}apply/")
    assert response.status_code == 409
    assert "Seit der Prüfung haben sich die Daten geändert." in response.content.decode()
    assert '<dd id="import-state">abgelaufen</dd>' in client.get(second).content.decode()
