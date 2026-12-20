"""Login and logout (02 OR-1, OR-2; 06 8.6): one text for every failure, safe `next`."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from django.contrib.auth import authenticate, base_user
from django.contrib.auth.hashers import make_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.test import Client

from co2platform.accounts import forms
from co2platform.accounts.forms import BREACHED, SetupForm
from co2platform.accounts.models import User
from co2platform.accounts.views import LOGIN_FAILED
from tests import builders
from tests.builders import PASSWORD

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db(transaction=True)
HOME = "/operator/organizations/"


@pytest.fixture
def operator_admin() -> User:
    org = builders.operator_org()
    return builders.active_user(org, role="operator_admin", email="betreiber@example.test")


def post_login(
    client: Client, email: str, password: str, **extra: str
) -> _MonkeyPatchedWSGIResponse:
    return client.post("/account/login/", {"email": email, "password": password, **extra})


def test_login_page_shows_the_form(client: Client) -> None:
    response = client.get("/account/login/")
    assert response.status_code == 200
    assert 'autocomplete="current-password"' in response.content.decode()


def test_operator_logs_in_and_lands_on_the_organization_list(
    client: Client, operator_admin: User
) -> None:
    response = post_login(client, " Betreiber@Example.test", PASSWORD)
    assert (response.status_code, response["Location"]) == (303, HOME)
    assert client.session["_auth_user_id"] == str(operator_admin.pk)


def test_htmx_login_answers_with_hx_redirect(client: Client, operator_admin: User) -> None:
    response = client.post(
        "/account/login/",
        {"email": operator_admin.email, "password": PASSWORD},
        headers={"HX-Request": "true"},
    )
    assert (response.status_code, response["HX-Redirect"]) == (200, HOME)


@pytest.mark.parametrize("case", ["wrong_password", "unknown_email", "invited_user"])
def test_every_failed_login_shows_the_same_text(
    client: Client, operator_admin: User, case: str
) -> None:
    if case == "invited_user":
        User.objects.filter(pk=operator_admin.pk).update(status="invited")
    email = "niemand@example.test" if case == "unknown_email" else operator_admin.email
    password = "falsch-aber-lang-genug" if case == "wrong_password" else PASSWORD
    response = post_login(client, email, password)
    assert response.status_code == 422
    assert LOGIN_FAILED in response.content.decode()
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/operator/organizations/?page=2", "/operator/organizations/?page=2"),
        ("/account/logout/", HOME),
        ("https://evil.example/", HOME),
        ("//evil.example", HOME),
        ("/\\evil.example", HOME),
    ],
)
def test_login_follows_only_a_safe_next(
    client: Client, operator_admin: User, target: str, expected: str
) -> None:
    response = post_login(client, operator_admin.email, PASSWORD, next=target)
    assert response["Location"] == expected


def test_a_logged_in_user_is_sent_home_from_the_login_page(
    client: Client, operator_admin: User
) -> None:
    builders.log_in(client, operator_admin)
    response = client.get("/account/login/")
    assert (response.status_code, response["Location"]) == (302, HOME)


def test_logout_deletes_the_session_row(client: Client, operator_admin: User) -> None:
    # ML-04-13: co2p_app deletes rows only where it has DELETE, here django_session.
    builders.log_in(client, operator_admin)
    key = client.session.session_key
    assert Session.objects.filter(session_key=key).exists()
    response = client.post("/account/logout/")
    assert (response.status_code, response["Location"]) == (303, "/account/login/")
    assert not Session.objects.filter(session_key=key).exists()


def test_a_post_without_a_csrf_token_is_refused(operator_admin: User) -> None:
    # The test client skips the CSRF check by default; here it is switched on (06 8.1).
    client = Client(enforce_csrf_checks=True)
    builders.log_in(client, operator_admin)
    response = client.post("/account/logout/")
    assert response.status_code == 403
    assert response.content
    assert client.session["_auth_user_id"] == str(operator_admin.pk)


def test_a_post_without_fields_is_a_failed_login_not_a_crash(client: Client) -> None:
    response = client.post("/account/login/", {})
    assert response.status_code == 422
    assert LOGIN_FAILED in response.content.decode()


def test_a_user_without_a_password_still_costs_one_hash(
    operator_admin: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 02 OR-1: the run time must not tell an invited user (empty password) from a known one.
    User.objects.filter(pk=operator_admin.pk).update(status="invited", password="")
    calls: list[str] = []
    real_make_password = make_password

    def counting_make_password(
        password: str | None, salt: str | None = None, hasher: str = "default"
    ) -> str:
        calls.append("hash")
        return real_make_password(password, salt, hasher)

    monkeypatch.setattr(base_user, "make_password", counting_make_password)
    assert authenticate(username=operator_admin.email, password=PASSWORD) is None
    assert calls == ["hash"]


def test_login_changes_the_session_key(client: Client, operator_admin: User) -> None:
    # Session fixation: a key known before the login must not survive it.
    session = client.session
    session["vorher"] = "1"
    session.save()
    before = client.session.session_key
    assert before
    post_login(client, operator_admin.email, PASSWORD)
    assert client.session.session_key != before
    assert not Session.objects.filter(session_key=before).exists()


def test_logout_by_get_is_not_allowed(client: Client, operator_admin: User) -> None:
    builders.log_in(client, operator_admin)
    response = client.get("/account/logout/")
    assert response.status_code == 405
    assert client.session["_auth_user_id"] == str(operator_admin.pk)


def test_a_common_password_gets_the_breached_text(monkeypatch: pytest.MonkeyPatch) -> None:
    # The Django list of common passwords decides; the test names no password but fakes its answer.
    def refuse(password: str, user: object = None, password_validators: object = None) -> None:
        raise ValidationError("zu gewoehnlich", code="password_too_common")

    monkeypatch.setattr(forms, "validate_password", refuse)
    form = SetupForm(
        {"display_name": "Name", "password": PASSWORD}, email="a@example.test", org_name="L"
    )
    assert not form.is_valid()
    assert form.errors["password"] == [BREACHED]
