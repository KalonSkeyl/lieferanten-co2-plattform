"""Deactivating and reactivating a supplier (02 3.3, RZ-06, F02-06; 03 M.2, 4.8; AK-353, AK-355,
AK-583 to AK-585, AK-788): reason from the list, open invitations revoked, user status kept,
sessions ended, reactivation clears time and reason."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from django.contrib.sessions.models import Session
from django.test import Client
from django.utils import timezone
from django.utils.html import escape

from co2platform.accounts import services
from co2platform.accounts.middleware import actor_for_user
from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.views import LOGIN_FAILED
from co2platform.audit.models import AuditEvent
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import Conflict
from tests import builders
from tests.builders import PASSWORD

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db(transaction=True)


@dataclass(frozen=True)
class World:
    operator_admin: User
    operator_member: User
    supplier: Organization
    user_a: User
    user_b: User
    invitation: Invitation


@pytest.fixture
def world() -> World:
    operator = builders.operator_org()
    supplier = builders.supplier_org("S-ALT")
    user_a = builders.active_user(supplier, role="supplier_admin", email="a@alt.example.test")
    user_b = builders.active_user(supplier, role="supplier_member", email="b@alt.example.test")
    invited = User.objects.create(org=supplier, email="c@alt.example.test", role="supplier_member")
    invitation = Invitation.objects.create(
        org=supplier,
        user=invited,
        token_hash=bytes(32),
        expires_at=timezone.now() + dt.timedelta(days=13),
        created_by=user_a,
    )
    return World(
        operator_admin=builders.active_user(
            operator, role="operator_admin", email="oa@betreiber.example.test"
        ),
        operator_member=builders.active_user(
            operator, role="operator_member", email="om@betreiber.example.test"
        ),
        supplier=supplier,
        user_a=user_a,
        user_b=user_b,
        invitation=invitation,
    )


def logged_in(user: User) -> Client:
    client = Client()
    builders.log_in(client, user)
    return client


def post(
    user: User, org: Organization, action: str, *, reason: str = "", seen: str = ""
) -> _MonkeyPatchedWSGIResponse:
    org.refresh_from_db()
    data = {"seen_status": seen or org.status, "reason": reason}
    return logged_in(user).post(f"/operator/organizations/{org.pk}/{action}/", data)


def audit_rows(action: str) -> list[AuditEvent]:
    reader = Actor(
        user_id=uuid.uuid7(),
        org_id=uuid.uuid7(),
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_ADMIN,
    )
    with acting_as(reader):
        return list(AuditEvent.objects.filter(action=action).order_by("id"))


def test_deactivation_needs_a_reason_then_stores_time_and_reason(world: World) -> None:
    refused = post(world.operator_admin, world.supplier, "deactivate")
    assert refused.status_code == 422
    assert escape("Wählen Sie bei \u201aGrund' einen Eintrag.") in refused.content.decode()
    world.supplier.refresh_from_db()
    assert world.supplier.status == "active"
    response = post(world.operator_admin, world.supplier, "deactivate", reason="contract_ended")
    assert (response.status_code, response["Location"]) == (303, "/operator/organizations/")
    world.supplier.refresh_from_db()
    assert (world.supplier.status, world.supplier.deactivation_reason) == (
        "deactivated",
        "contract_ended",
    )
    assert world.supplier.deactivated_at is not None


def test_deactivation_revokes_invitations_keeps_users_and_ends_sessions(world: World) -> None:
    session_a = logged_in(world.user_a)
    assert session_a.get("/supplier/").status_code == 200
    post(world.operator_admin, world.supplier, "deactivate", reason="duplicate")
    world.invitation.refresh_from_db()
    assert (world.invitation.status, world.invitation.revoke_reason) == (
        "revoked",
        "org_deactivated",
    )
    statuses = set(
        User.objects.filter(pk__in=[world.user_a.pk, world.user_b.pk]).values_list(
            "status", flat=True
        )
    )
    assert statuses == {"active"}
    owners = {s.get_decoded().get("_auth_user_id") for s in Session.objects.all()}
    assert str(world.user_a.pk) not in owners
    assert session_a.get("/supplier/").status_code == 302
    [event] = audit_rows("org.deactivated")
    assert event.old == {"status": "active"}
    assert event.new is not None
    assert (
        event.new["status"],
        event.new["deactivation_reason"],
        event.new["revoked_invitations"],
    ) == (
        "deactivated",
        "duplicate",
        1,
    )
    [revoked] = audit_rows("invitation.revoked")
    assert (revoked.object_id, revoked.new) == (world.invitation.pk, {"reason": "org_deactivated"})


def test_a_deactivated_supplier_gets_no_invitation(world: World) -> None:
    post(world.operator_admin, world.supplier, "deactivate", reason="other")
    with pytest.raises(Conflict) as refused:
        services.invite_supplier_user(
            actor_for_user(world.operator_member),
            org_id=world.supplier.pk,
            email="neu@alt.example.test",
            role="supplier_admin",
        )
    assert refused.value.code == "E_SUPPLIER_INACTIVE"


def test_reactivation_clears_time_and_reason_and_lets_active_users_in(world: World) -> None:
    User.objects.filter(pk=world.user_b.pk).update(
        status="locked", locked_by_kind="supplier", lock_reason="other"
    )
    post(world.operator_admin, world.supplier, "deactivate", reason="security")
    response = post(world.operator_admin, world.supplier, "reactivate")
    assert response.status_code == 303
    world.supplier.refresh_from_db()
    assert (world.supplier.status, world.supplier.deactivated_at) == ("active", None)
    assert world.supplier.deactivation_reason is None
    world.invitation.refresh_from_db()
    assert world.invitation.status == "revoked"
    client = Client()
    login_a = client.post("/account/login/", {"email": world.user_a.email, "password": PASSWORD})
    assert login_a.status_code == 303
    login_b = Client().post("/account/login/", {"email": world.user_b.email, "password": PASSWORD})
    assert login_b.status_code == 422
    assert LOGIN_FAILED in login_b.content.decode()
    [event] = audit_rows("org.reactivated")
    assert event.old is not None
    assert (event.old["status"], event.old["deactivation_reason"]) == ("deactivated", "security")
    assert event.new == {"status": "active"}


@pytest.mark.parametrize(
    ("action", "status", "label"),
    [("deactivate", "deactivated", "deaktiviert"), ("reactivate", "active", "aktiv")],
)
def test_a_forbidden_transition_answers_409_without_arrow(
    world: World, action: str, status: str, label: str
) -> None:
    if status == "deactivated":
        post(world.operator_admin, world.supplier, "deactivate", reason="other")
    response = post(world.operator_admin, world.supplier, action, reason="other")
    assert response.status_code == 409
    expected = f"Diese Aktion ist im Status \u201a{label}' nicht möglich. Laden Sie die Seite neu."
    assert escape(expected) in response.content.decode()


def test_a_status_changed_since_loading_answers_409_with_arrow(world: World) -> None:
    post(world.operator_admin, world.supplier, "deactivate", reason="other")
    response = post(world.operator_admin, world.supplier, "reactivate", seen="active")
    assert response.status_code == 409
    assert "(aktiv → deaktiviert)" in response.content.decode()


def test_only_operator_admin_changes_and_only_suppliers(world: World) -> None:
    member = post(world.operator_member, world.supplier, "deactivate", reason="other")
    assert member.status_code == 403
    operator = Organization.objects.get(kind="operator")
    own = post(world.operator_admin, operator, "deactivate", reason="other")
    assert own.status_code == 404
    unknown = logged_in(world.operator_admin).get(
        f"/operator/organizations/{world.supplier.pk}/close/"
    )
    assert unknown.status_code == 404


def test_the_list_offers_the_action_that_fits_the_status(world: World) -> None:
    other = builders.supplier_org("S-AUS")
    Organization.objects.filter(pk=other.pk).update(
        status="deactivated", deactivated_at=timezone.now(), deactivation_reason="other"
    )
    page = logged_in(world.operator_admin).get("/operator/organizations/").content.decode()
    assert f'href="/operator/organizations/{world.supplier.pk}/deactivate/"' in page
    assert f'href="/operator/organizations/{other.pk}/reactivate/"' in page
    confirm = logged_in(world.operator_admin).get(
        f"/operator/organizations/{world.supplier.pk}/deactivate/"
    )
    assert "Dabei werden 1 offene Einladungen widerrufen." in confirm.content.decode()
    member_page = logged_in(world.operator_member).get("/operator/organizations/")
    assert "/deactivate/" not in member_page.content.decode()
