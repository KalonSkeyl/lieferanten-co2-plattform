"""Redeeming an invitation (02 OR-3; 03 D.2, D.3; 06 8.6): once, in time, no token in the
session, no automatic login; the first supplier_admin revokes operator invitations (RV-15)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from django.core.mail import EmailMessage
from django.test import Client
from django.utils import timezone

from co2platform.accounts import services
from co2platform.accounts.middleware import actor_for_user
from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.validators import CONTEXT_WORD_FOUND
from co2platform.audit.models import AuditEvent
from co2platform.platform import limits
from co2platform.platform.access import Actor, acting_as
from tests import builders

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse as HttpResponse

pytestmark = pytest.mark.django_db(transaction=True)
ADDRESS = "neu@example.test"
NEW_PASSWORD = "lange-saetze-sind-gute-passwoerter"


@dataclass(frozen=True)
class Invited:
    token: str
    invitation_id: uuid.UUID
    org: Organization


@pytest.fixture
def admin_actor() -> Actor:
    org = builders.operator_org()
    user = builders.active_user(org, role="operator_admin", email="betreiber@example.test")
    return actor_for_user(user)


@pytest.fixture
def invited(admin_actor: Actor, mailoutbox: list[EmailMessage]) -> Invited:
    org = builders.supplier_org()
    services.invite_supplier_user(admin_actor, org_id=org.pk, email=ADDRESS, role="supplier_admin")
    invitation = Invitation.objects.get(user__email=ADDRESS)
    return Invited(builders.invitation_token(mailoutbox[-1]), invitation.pk, org)


def open_link(client: Client, invited: Invited) -> HttpResponse:
    return client.get(f"/account/invitations/{invited.token}/")


def set_up(client: Client, password: str = NEW_PASSWORD) -> HttpResponse:
    data = {"display_name": "Neue Person", "password": password}
    return client.post("/account/invitations/setup/", data)


def test_the_link_remembers_only_the_invitation(client: Client, invited: Invited) -> None:
    response = open_link(client, invited)
    assert (response.status_code, response["Location"]) == (302, "/account/invitations/setup/")
    assert response["Referrer-Policy"] == "no-referrer"
    stored = dict(client.session.items())
    assert stored["co2p_invitation_id"] == str(invited.invitation_id)
    assert invited.token not in json.dumps(stored)


def test_the_setup_page_shows_the_address(client: Client, invited: Invited) -> None:
    open_link(client, invited)
    response = client.get("/account/invitations/setup/")
    assert response.status_code == 200
    assert ADDRESS in response.content.decode()
    assert response["Referrer-Policy"] == "no-referrer"


@pytest.mark.parametrize(
    ("password", "text"),
    [
        ("zu-kurz", "Das Passwort hat 7 Zeichen; nötig sind mindestens 15."),
        (ADDRESS, "Das Passwort darf nicht Ihre E-Mail-Adresse sein."),
    ],
)
def test_a_bad_password_is_refused_with_422(
    client: Client, invited: Invited, password: str, text: str
) -> None:
    open_link(client, invited)
    response = set_up(client, password)
    assert response.status_code == 422
    assert text in response.content.decode()
    assert User.objects.get(email=ADDRESS).status == "invited"


def test_the_setup_checks_the_name_of_the_own_organization(
    client: Client, invited: Invited
) -> None:
    Organization.objects.filter(pk=invited.org.pk).update(name="Stahlwerk Nord")
    open_link(client, invited)
    response = set_up(client, "stahlwerk nord ist mein betrieb")
    assert response.status_code == 422
    assert CONTEXT_WORD_FOUND in response.content.decode()
    assert User.objects.get(email=ADDRESS).status == "invited"


def test_valid_setup_activates_once(client: Client, invited: Invited, admin_actor: Actor) -> None:
    open_link(client, invited)
    response = set_up(client)
    assert (response.status_code, response["Location"]) == (303, "/account/login/")
    user = User.objects.get(email=ADDRESS)
    assert (user.status, user.display_name) == ("active", "Neue Person")
    assert user.activated_at is not None
    assert user.check_password(NEW_PASSWORD)
    assert Invitation.objects.get(pk=invited.invitation_id).status == "redeemed"
    assert "_auth_user_id" not in client.session
    with acting_as(admin_actor):
        [event] = AuditEvent.objects.filter(action="invitation.redeemed")
    assert (event.actor_user_id, event.supplier_org_id) == (user.pk, invited.org.pk)
    assert (event.old, event.new) == (
        {"user_status": "invited"},
        {"user_status": "active", "link_shown": False},
    )


def test_a_used_link_shows_the_invalid_page(client: Client, invited: Invited) -> None:
    open_link(client, invited)
    set_up(client)
    response = open_link(client, invited)
    assert response.status_code == 404
    assert "Link nicht gültig" in response.content.decode()


def test_an_expired_link_shows_the_invalid_page(client: Client, invited: Invited) -> None:
    Invitation.objects.filter(pk=invited.invitation_id).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )
    assert open_link(client, invited).status_code == 404


def test_a_malformed_token_shows_the_invalid_page(client: Client) -> None:
    response = client.get("/account/invitations/kurz/")
    assert (response.status_code, response["Referrer-Policy"]) == (404, "no-referrer")


def test_a_logged_in_user_must_log_out_first(
    client: Client, invited: Invited, admin_actor: Actor
) -> None:
    builders.log_in(client, User.objects.get(pk=admin_actor.user_id))
    response = open_link(client, invited)
    assert response.status_code == 409
    assert "Melden Sie sich zuerst ab." in response.content.decode()


def test_a_second_tab_cannot_redeem_again(invited: Invited) -> None:
    first, second = Client(), Client()
    open_link(first, invited)
    open_link(second, invited)
    assert set_up(first).status_code == 303
    assert set_up(second).status_code == 404


def test_the_service_redeems_an_invitation_only_once(invited: Invited) -> None:
    # The race of two tabs reaches the conditional UPDATE: the view test above gets its 404 earlier.
    first = services.redeem_invitation(
        invited.invitation_id, display_name="Neue Person", password=NEW_PASSWORD
    )
    second = services.redeem_invitation(
        invited.invitation_id, display_name="Neue Person", password=NEW_PASSWORD
    )
    assert (first, second) == (True, False)


def test_a_setup_post_without_fields_asks_for_the_name(client: Client, invited: Invited) -> None:
    open_link(client, invited)
    response = client.post("/account/invitations/setup/", {})
    assert response.status_code == 422
    assert "Geben Sie Ihren Namen ein." in response.content.decode()


def test_the_first_supplier_admin_revokes_the_other_operator_invitations(
    client: Client, invited: Invited, admin_actor: Actor
) -> None:
    services.invite_supplier_user(
        admin_actor, org_id=invited.org.pk, email="zweite@example.test", role="supplier_member"
    )
    other_id = Invitation.objects.get(user__email="zweite@example.test").pk
    open_link(client, invited)
    set_up(client)
    revoked = Invitation.objects.get(pk=other_id)
    assert (revoked.status, revoked.revoke_reason) == ("revoked", "first_admin_active")
    with acting_as(admin_actor):
        events = AuditEvent.objects.filter(action="invitation.revoked", object_id=other_id)
        assert events.count() == 1


def test_the_new_supplier_admin_logs_in(client: Client, invited: Invited) -> None:
    open_link(client, invited)
    set_up(client)
    response = client.post("/account/login/", {"email": ADDRESS, "password": NEW_PASSWORD})
    assert (response.status_code, response["Location"]) == (303, "/supplier/")
    assert "Lieferant Test" in client.get("/supplier/").content.decode()


def test_an_htmx_post_with_a_session_replaces_the_whole_page(
    client: Client, invited: Invited, admin_actor: Actor
) -> None:
    # R3-05: the 409 page "log out first" is a whole page, so htmx must retarget to the body.
    builders.log_in(client, User.objects.get(pk=admin_actor.user_id))
    response = client.post(
        "/account/invitations/setup/",
        {"display_name": "Neue Person", "password": NEW_PASSWORD},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 409
    assert (response["HX-Retarget"], response["HX-Reswap"]) == ("body", "innerHTML")


def test_the_setup_page_names_the_limits_from_limits_py(
    client: Client, invited: Invited, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "PASSWORD_MIN_LENGTH", 21)
    open_link(client, invited)
    assert "Mindestens 21 Zeichen." in client.get("/account/invitations/setup/").content.decode()


def test_a_display_name_over_the_limit_is_refused(
    client: Client, invited: Invited, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "DISPLAY_NAME_MAX", 5)
    open_link(client, invited)
    response = client.post(
        "/account/invitations/setup/", {"display_name": "Sechs!", "password": NEW_PASSWORD}
    )
    assert response.status_code == 422
    assert "Höchstens 5 Zeichen." in response.content.decode()
