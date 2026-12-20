"""Changing the own password (02 RZ-24; 03 D.5 Nr. 5, 6.5; 08 M08-01, M08-03) and the third
password validator with the context words (Q-38)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.test import Client

from co2platform.accounts.forms import password_probe
from co2platform.accounts.models import Throttle, User
from co2platform.accounts.validators import CONTEXT_WORD_FOUND, ContextWordsValidator
from co2platform.audit.models import AuditEvent
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from tests import builders
from tests.builders import NEW_PASSWORD, PASSWORD, WRONG_PASSWORD

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db(transaction=True)
ADDRESS = "s@stahlwerk-nord.example.test"


@pytest.fixture
def member() -> User:
    builders.operator_org()
    org = builders.supplier_org("Stahlwerk Nord")
    return builders.active_user(org, role="supplier_member", email=ADDRESS)


def change(client: Client, current: str, new: str) -> _MonkeyPatchedWSGIResponse:
    return client.post("/account/password/", {"current_password": current, "password": new})


def audit_rows(action: str) -> list[AuditEvent]:
    reader = Actor(
        user_id=uuid.uuid7(),
        org_id=uuid.uuid7(),
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_ADMIN,
    )
    with acting_as(reader):
        return list(AuditEvent.objects.filter(action=action))


def test_the_page_needs_a_login(client: Client) -> None:
    response = client.get("/account/password/")
    assert (response.status_code, response["Location"]) == (302, "/account/login/")


def test_the_page_asks_for_the_current_and_the_new_password(client: Client, member: User) -> None:
    builders.log_in(client, member)
    page = client.get("/account/password/").content.decode()
    assert 'autocomplete="current-password"' in page
    assert 'autocomplete="new-password"' in page
    assert 'href="/account/password/"' in client.get("/supplier/").content.decode()


def test_a_wrong_current_password_answers_422(client: Client, member: User) -> None:
    builders.log_in(client, member)
    response = change(client, WRONG_PASSWORD, NEW_PASSWORD)
    assert response.status_code == 422
    assert "Das aktuelle Passwort ist nicht richtig." in response.content.decode()
    member.refresh_from_db()
    assert member.check_password(PASSWORD)
    assert audit_rows("user.password_changed") == []


def test_the_new_password_follows_the_rules_of_d2(client: Client, member: User) -> None:
    builders.log_in(client, member)
    response = change(client, PASSWORD, ADDRESS)
    assert response.status_code == 422
    assert "Das Passwort darf nicht Ihre E-Mail-Adresse sein." in response.content.decode()


def test_a_change_ends_every_session_and_sends_mail_6_5(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    other_device = Client()
    builders.log_in(other_device, member)
    builders.log_in(client, member)
    response = change(client, PASSWORD, NEW_PASSWORD)
    assert (response.status_code, response["Location"]) == (303, "/account/login/")
    assert "_auth_user_id" not in client.session
    assert other_device.get("/supplier/").status_code == 302
    assert client.get("/supplier/").status_code == 302
    login = client.get("/account/login/").content.decode()
    assert "Ihr Passwort wurde geändert. Melden Sie sich mit dem neuen Passwort an." in login
    member.refresh_from_db()
    assert member.check_password(NEW_PASSWORD)
    [mail] = mailoutbox
    assert (mail.to, mail.subject) == ([ADDRESS], "[Betreiber Test] Ihr Passwort wurde geändert")
    assert "wenden Sie sich sofort an Betreiber Test." in str(mail.body)
    [event] = audit_rows("user.password_changed")
    assert (event.actor_user_id, event.supplier_org_id, event.new) == (
        member.pk,
        member.org_id,
        {"reason": "profile"},
    )


@pytest.mark.parametrize(
    "password",
    [
        "betreiber-test-ist-mein-passwort",
        "BetreiberTest und noch viel mehr",
        "meine lieferanten-co2-plattform 1",
        "lieferantenco2plattform-merken",
        "ein langes Passwort mit CO2P drin",
        "stahlwerk nord ist mein betrieb",
        "stahlwerk-nord.example.test-2026",
    ],
)
def test_the_third_validator_refuses_context_words(member: User, password: str) -> None:
    with pytest.raises(ValidationError) as refused:
        validate_password(password, user=member)
    assert CONTEXT_WORD_FOUND in refused.value.messages


def test_the_third_validator_lets_other_passwords_pass(member: User) -> None:
    ContextWordsValidator().validate(PASSWORD, user=member)
    probe = password_probe(email="neu@example.test", display_name="Neu", org_name="AB")
    ContextWordsValidator().validate("abgelegene ab-zweigung am see", user=probe)


def test_the_change_form_checks_the_own_organization_name(client: Client, member: User) -> None:
    builders.log_in(client, member)
    response = change(client, PASSWORD, "stahlwerk nord ist mein betrieb")
    assert response.status_code == 422
    assert CONTEXT_WORD_FOUND in response.content.decode()
    member.refresh_from_db()
    assert member.check_password(PASSWORD)


def test_the_check_of_the_current_password_counts_like_a_login(
    client: Client, member: User
) -> None:
    builders.log_in(client, member)
    for _ in range(limits.LOGIN_FREE_FAILURES):
        assert change(client, WRONG_PASSWORD, NEW_PASSWORD).status_code == 422
    response = change(client, PASSWORD, NEW_PASSWORD)
    assert response.status_code == 429
    assert "Zu viele Versuche." in response.content.decode()
    member.refresh_from_db()
    assert member.check_password(PASSWORD)
    assert audit_rows("user.password_changed") == []


def test_a_successful_change_clears_the_counter(client: Client, member: User) -> None:
    builders.log_in(client, member)
    change(client, WRONG_PASSWORD, NEW_PASSWORD)
    assert Throttle.objects.filter(kind="login_account_source").count() == 1
    assert change(client, PASSWORD, NEW_PASSWORD).status_code == 303
    assert not Throttle.objects.filter(kind="login_account_source").exists()
