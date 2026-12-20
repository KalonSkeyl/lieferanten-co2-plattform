"""Locking, unlocking and removing users (02 3.2, RZ-12 to RZ-15, RZ-19 to RZ-21; 03 M.1, 4.4,
AK-350 to AK-369, AK-492, AK-494, AK-750 to AK-752, AK-790): conditions in the order NSELF,
LAST, OWNLOCK, status check of GR-06, sessions end, invitations of the issuer are revoked."""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING
from unittest import mock

import pytest
from django.contrib.sessions.models import Session
from django.core.mail import EmailMessage
from django.db import connections
from django.test import Client
from django.utils import timezone
from django.utils.html import escape

from co2platform.accounts import administration, policy, services
from co2platform.accounts.administration import change_user_status
from co2platform.accounts.middleware import actor_for_user
from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.user_actions import UserAction
from co2platform.audit.models import AuditEvent
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import Conflict
from tests import builders

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db(transaction=True)


@dataclass(frozen=True)
class World:
    operator_admin: User
    operator_member: User
    supplier: Organization
    supplier_admin: User
    member: User


@pytest.fixture
def world() -> World:
    operator = builders.operator_org()
    supplier = builders.supplier_org("Stahl Nord")
    return World(
        operator_admin=builders.active_user(
            operator, role="operator_admin", email="oa@betreiber.example.test"
        ),
        operator_member=builders.active_user(
            operator, role="operator_member", email="om@betreiber.example.test"
        ),
        supplier=supplier,
        supplier_admin=builders.active_user(
            supplier, role="supplier_admin", email="sa@stahl.example.test"
        ),
        member=builders.active_user(supplier, role="supplier_member", email="m@stahl.example.test"),
    )


def logged_in(user: User) -> Client:
    client = Client()
    builders.log_in(client, user)
    return client


def act(
    actor: User, target: User, action: str, *, seen: str = "", reason: str = "other"
) -> _MonkeyPatchedWSGIResponse:
    area = "operator" if actor.org.kind == "operator" else "supplier"
    target.refresh_from_db()
    data = {"seen_status": seen or target.status, "reason": reason}
    return logged_in(actor).post(f"/{area}/users/{target.pk}/{action}/", data)


def sessions_of(user: User) -> int:
    decoded = (session.get_decoded() for session in Session.objects.all())
    return sum(1 for data in decoded if data.get("_auth_user_id") == str(user.pk))


def status_of(user: User) -> tuple[str, str | None, str | None]:
    user.refresh_from_db()
    return user.status, user.locked_by_kind, user.lock_reason


def audit_rows(action: str) -> list[AuditEvent]:
    reader = Actor(
        user_id=uuid.uuid7(),
        org_id=uuid.uuid7(),
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_ADMIN,
    )
    with acting_as(reader):
        return list(AuditEvent.objects.filter(action=action).order_by("id"))


def second_supplier_admin(world: World) -> User:
    return builders.active_user(
        world.supplier, role="supplier_admin", email="sb@stahl.example.test"
    )


def test_operator_admin_locks_a_supplier_user_and_the_session_ends(world: World) -> None:
    session_of_member = logged_in(world.member)
    assert session_of_member.get("/supplier/").status_code == 200
    response = act(world.operator_admin, world.member, "lock", reason="link_shared")
    assert (response.status_code, response["Location"]) == (
        303,
        f"/operator/organizations/{world.supplier.pk}/users/",
    )
    assert status_of(world.member) == ("locked", "operator", "link_shared")
    assert sessions_of(world.member) == 0
    assert session_of_member.get("/supplier/").status_code == 302
    [event] = audit_rows("user.locked")
    assert (event.object_id, event.supplier_org_id, event.old, event.new) == (
        world.member.pk,
        world.supplier.pk,
        {"status": "active"},
        {
            "status": "locked",
            "locked_by_kind": "operator",
            "lock_reason": "link_shared",
            "revoked_invitations": 0,
        },
    )


def test_locking_needs_a_reason_from_the_list(world: World) -> None:
    response = act(world.operator_admin, world.member, "lock", reason="")
    assert response.status_code == 422
    assert escape("Wählen Sie bei \u201aGrund' einen Eintrag.") in response.content.decode()
    assert status_of(world.member) == ("active", None, None)


def test_supplier_admin_locks_a_member_of_the_own_organization(world: World) -> None:
    response = act(world.supplier_admin, world.member, "lock", reason="no_longer_responsible")
    assert (response.status_code, response["Location"]) == (303, "/supplier/users/")
    assert status_of(world.member) == ("locked", "supplier", "no_longer_responsible")


def test_supplier_admin_sees_no_user_of_another_organization(world: World) -> None:
    other = builders.supplier_org("Andere GmbH")
    stranger = builders.active_user(other, role="supplier_member", email="x@andere.example.test")
    client = logged_in(world.supplier_admin)
    assert client.get(f"/supplier/users/{stranger.pk}/lock/").status_code == 404
    assert act(world.supplier_admin, stranger, "lock").status_code == 404
    assert act(world.supplier_admin, world.operator_member, "lock").status_code == 404
    assert client.get(f"/operator/organizations/{other.pk}/users/").status_code == 404
    assert status_of(stranger) == ("active", None, None)


def test_nobody_locks_himself(world: World) -> None:
    response = act(world.operator_admin, world.operator_admin, "lock")
    assert response.status_code == 409
    assert "Sie können sich nicht selbst sperren." in response.content.decode()


def test_self_lock_wins_over_last_admin_and_self_removal_is_last_admin(world: World) -> None:
    locked = act(world.supplier_admin, world.supplier_admin, "lock")
    assert locked.status_code == 409
    assert "Sie können sich nicht selbst sperren." in locked.content.decode()
    removed = act(world.supplier_admin, world.supplier_admin, "remove")
    assert removed.status_code == 409
    assert "Sie sind der letzte Administrator Ihrer Organisation." in removed.content.decode()
    assert act(world.supplier_admin, world.member, "remove").status_code == 303
    assert status_of(world.member)[0] == "removed"


def test_a_second_admin_may_be_removed_and_the_last_operator_admin_stays(world: World) -> None:
    other = second_supplier_admin(world)
    assert act(world.supplier_admin, other, "remove").status_code == 303
    assert status_of(other)[0] == "removed"
    response = act(world.operator_admin, world.operator_admin, "remove")
    assert response.status_code == 409
    assert "Die Plattform braucht mindestens einen aktiven Betreiber-Administrator." in (
        response.content.decode()
    )


def test_operator_admin_may_lock_the_last_supplier_admin(world: World) -> None:
    assert act(world.operator_admin, world.supplier_admin, "lock").status_code == 303
    assert status_of(world.supplier_admin)[0] == "locked"


def test_supplier_admin_cannot_lift_an_operator_lock(world: World) -> None:
    act(world.operator_admin, world.member, "lock")
    for action in ("unlock", "remove"):
        response = act(world.supplier_admin, world.member, action)
        assert response.status_code == 409
        assert "Dieser Zugang wurde von Betreiber Test gesperrt." in response.content.decode()
    assert status_of(world.member)[0] == "locked"


def test_operator_admin_lifts_a_supplier_lock_and_the_old_session_stays_ended(
    world: World,
) -> None:
    old_session = logged_in(world.member)
    act(world.supplier_admin, world.member, "lock")
    response = act(world.operator_admin, world.member, "unlock")
    assert response.status_code == 303
    assert status_of(world.member) == ("active", None, None)
    assert old_session.get("/supplier/").status_code == 302
    assert [e.new for e in audit_rows("user.unlocked")] == [{"status": "active"}]


@pytest.mark.parametrize(
    ("status", "action", "label"),
    [
        ("invited", "lock", "eingeladen"),
        ("locked", "lock", "gesperrt"),
        ("removed", "lock", "entfernt"),
        ("invited", "unlock", "eingeladen"),
        ("active", "unlock", "aktiv"),
        ("removed", "unlock", "entfernt"),
        ("removed", "remove", "entfernt"),
    ],
)
def test_every_forbidden_cell_answers_409_without_arrow(
    world: World, status: str, action: str, label: str
) -> None:
    locked = status == "locked"
    User.objects.filter(pk=world.member.pk).update(
        status=status,
        locked_by_kind="supplier" if locked else None,
        lock_reason="other" if locked else None,
    )
    response = act(world.operator_admin, world.member, action)
    assert response.status_code == 409
    expected = f"Diese Aktion ist im Status \u201a{label}' nicht möglich. Laden Sie die Seite neu."
    assert escape(expected) in response.content.decode()
    assert status_of(world.member)[0] == status


def test_a_status_changed_since_loading_answers_409_with_arrow(world: World) -> None:
    act(world.supplier_admin, world.member, "lock")
    response = act(world.operator_admin, world.member, "remove", seen="active")
    assert response.status_code == 409
    assert "Der Status hat sich inzwischen geändert (aktiv → gesperrt)." in (
        response.content.decode()
    )
    assert status_of(world.member)[0] == "locked"


def test_removing_an_issuer_revokes_his_open_invitations(
    world: World, mailoutbox: list[EmailMessage]
) -> None:
    target = builders.supplier_org("Neu GmbH")
    services.invite_supplier_user(
        actor_for_user(world.operator_member),
        org_id=target.pk,
        email="erste@neu.example.test",
        role="supplier_admin",
    )
    page = logged_in(world.operator_admin).get(
        f"/operator/users/{world.operator_member.pk}/remove/"
    )
    text = page.content.decode()
    assert "wird endgültig entfernt. Das kann nicht rückgängig gemacht werden." in text
    assert "Dabei werden 1 offene Einladungen widerrufen" in text
    response = act(world.operator_admin, world.operator_member, "remove")
    assert response.status_code == 303
    invitation = Invitation.objects.get(org=target)
    assert (invitation.status, invitation.revoke_reason) == ("revoked", "issuer_removed")
    [removed] = audit_rows("user.removed")
    assert removed.new == {"status": "removed", "revoked_invitations": 1}
    [revoked] = audit_rows("invitation.revoked")
    assert (revoked.object_id, revoked.supplier_org_id, revoked.new) == (
        invitation.pk,
        target.pk,
        {"reason": "issuer_removed"},
    )


def test_an_invitation_redeemed_between_read_and_update_is_neither_counted_nor_audited(
    world: World,
) -> None:
    target = builders.supplier_org("Neu GmbH")
    services.invite_supplier_user(
        actor_for_user(world.operator_member),
        org_id=target.pk,
        email="erste@neu.example.test",
        role="supplier_admin",
    )
    real_revoke = administration._revoke

    def redeemed_first(invitations: list[Invitation], reason: str) -> list[Invitation]:
        ids = [item.pk for item in invitations]
        Invitation.objects.filter(pk__in=ids).update(status="redeemed")
        return real_revoke(invitations, reason)

    actor = actor_for_user(world.operator_admin)
    with mock.patch.object(administration, "_revoke", side_effect=redeemed_first):
        result = change_user_status(
            actor, world.operator_member.pk, UserAction.REMOVE, seen_status="active"
        )
    assert result.revoked_invitations == 0
    assert audit_rows("invitation.revoked") == []
    [removed] = audit_rows("user.removed")
    assert removed.new == {"status": "removed", "revoked_invitations": 0}
    assert Invitation.objects.get(org=target).status == "redeemed"


def test_the_confirmation_for_an_invited_user_names_his_own_open_invitation(
    world: World,
) -> None:
    target = User.objects.create(
        org=world.supplier, email="neu@stahl.example.test", role="supplier_member"
    )
    Invitation.objects.create(
        org=world.supplier,
        user=target,
        token_hash=bytes(32),
        expires_at=timezone.now() + dt.timedelta(days=13),
        created_by=world.supplier_admin,
    )
    page = logged_in(world.supplier_admin).get(f"/supplier/users/{target.pk}/remove/")
    assert "Dabei werden 1 offene Einladungen widerrufen" in page.content.decode()


def test_removing_an_invited_user_revokes_the_invitation_and_frees_the_address(
    world: World,
) -> None:
    invitee = "neu@stahl.example.test"
    actor = actor_for_user(world.supplier_admin)
    target = User.objects.create(org=world.supplier, email=invitee, role="supplier_member")
    Invitation.objects.create(
        org=world.supplier,
        user=target,
        token_hash=bytes(32),
        expires_at=timezone.now() + dt.timedelta(days=13),
        created_by=world.supplier_admin,
    )
    result = change_user_status(actor, target.pk, UserAction.REMOVE, seen_status="invited")
    assert (result.status, result.revoked_invitations) == ("removed", 1)
    invitation = Invitation.objects.get(user=target)
    assert (invitation.status, invitation.revoke_reason) == ("revoked", "manual")
    assert not User.objects.filter(email=invitee).exclude(status="removed").exists()


def test_two_admins_locking_each_other_leave_one_active(world: World) -> None:
    other = second_supplier_admin(world)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def lock(actor_user: User, target: User) -> None:
        try:
            barrier.wait()
            change_user_status(
                actor_for_user(actor_user),
                target.pk,
                UserAction.LOCK,
                seen_status="active",
                reason="other",
            )
            outcomes.append("locked")
        except Conflict as error:
            outcomes.append(error.code)
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=lock, args=(world.supplier_admin, other)),
        threading.Thread(target=lock, args=(other, world.supplier_admin)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["E_LAST_ADMIN", "locked"]
    admins = User.objects.filter(org=world.supplier, role="supplier_admin", status="active")
    assert admins.count() == 1


def test_operator_list_shows_last_login_and_the_single_admin_hint(world: World) -> None:
    page = logged_in(world.operator_admin).get("/operator/users/").content.decode()
    assert "Letzte Anmeldung" in page
    assert "Nur ein aktiver Administrator." in page
    assert f'href="/operator/users/{world.operator_member.pk}/lock/"' in page
    assert f'href="/operator/users/{world.operator_admin.pk}/lock/"' not in page


def test_supplier_lists_hide_last_login_and_actions_for_members(world: World) -> None:
    admin_page = logged_in(world.supplier_admin).get("/supplier/users/").content.decode()
    assert "Letzte Anmeldung" not in admin_page
    assert "Empfehlung: Mindestens zwei Personen mit Rolle Administrator" in admin_page
    assert f'href="/supplier/users/{world.member.pk}/lock/"' in admin_page
    member_page = logged_in(world.member).get("/supplier/users/").content.decode()
    assert "sa@stahl.example.test" in member_page
    assert "/lock/" not in member_page
    assert (
        logged_in(world.member).get(f"/supplier/users/{world.supplier_admin.pk}/lock/").status_code
        == 403
    )


def test_operator_member_sees_supplier_users_but_not_operator_users(world: World) -> None:
    client = logged_in(world.operator_member)
    page = client.get(f"/operator/organizations/{world.supplier.pk}/users/")
    assert page.status_code == 200
    assert "/lock/" not in page.content.decode()
    assert client.get("/operator/users/").status_code == 403


def test_an_administrator_removes_himself_and_lands_on_the_login(world: World) -> None:
    second_supplier_admin(world)
    client = logged_in(world.supplier_admin)
    response = client.post(
        f"/supplier/users/{world.supplier_admin.pk}/remove/", {"seen_status": "active"}
    )
    assert (response.status_code, response["Location"]) == (303, "/account/login/")
    assert status_of(world.supplier_admin)[0] == "removed"
    assert sessions_of(world.supplier_admin) == 0
    assert client.get("/supplier/").status_code == 302
    assert "sa@stahl.example.test: entfernt." in client.get("/account/login/").content.decode()


def test_an_administrator_lifts_a_lock_of_his_own_organization(world: World) -> None:
    act(world.supplier_admin, world.member, "lock", reason="link_shared")
    page = logged_in(world.supplier_admin).get("/supplier/users/").content.decode()
    assert f'href="/supplier/users/{world.member.pk}/unlock/"' in page
    response = act(world.supplier_admin, world.member, "unlock")
    assert (response.status_code, response["Location"]) == (303, "/supplier/users/")
    assert status_of(world.member) == ("active", None, None)


def test_the_row_buttons_follow_the_conditions_of_the_matrix_cell(world: World) -> None:
    own_page = f'href="/operator/users/{world.operator_admin.pk}/lock/"'
    client = logged_in(world.operator_admin)
    assert own_page not in client.get("/operator/users/").content.decode()
    cells = {
        row: {
            role: tuple(c for c in conditions if c != "NSELF") for role, conditions in cell.items()
        }
        for row, cell in policy.matrix().items()
    }
    with mock.patch.object(policy, "matrix", return_value=cells):
        assert own_page in client.get("/operator/users/").content.decode()


def add_user(
    world: World, email: str, *, status: str, locked_by: str = "", reason: str = ""
) -> User:
    user = User.objects.create(org=world.supplier, email=email, role="supplier_member")
    User.objects.filter(pk=user.pk).update(
        status=status,
        locked_by_kind=locked_by or None,
        lock_reason=reason or None,
        last_login=timezone.now(),
    )
    return user


def users_page(viewer: User, path: str) -> str:
    return logged_in(viewer).get(path).content.decode()


def test_lists_follow_the_field_lists_of_fl_01_for_operator_admin(world: World) -> None:
    add_user(world, "inv@stahl.example.test", status="invited")
    add_user(
        world, "lo@stahl.example.test", status="locked", locked_by="operator", reason="link_shared"
    )
    supplier_users = users_page(
        world.operator_admin, f"/operator/organizations/{world.supplier.pk}/users/"
    )
    assert "Letzte Anmeldung" not in supplier_users
    assert "inv@stahl.example.test" in supplier_users
    assert "Aktiviert" in supplier_users
    assert "durch Betreiber: Link weitergegeben" in supplier_users
    assert "Letzte Anmeldung" in users_page(world.operator_admin, "/operator/users/")


def test_lists_follow_the_field_lists_of_fl_01_for_operator_member(world: World) -> None:
    add_user(world, "inv@stahl.example.test", status="invited")
    add_user(world, "lo@stahl.example.test", status="locked", locked_by="supplier", reason="other")
    page = users_page(world.operator_member, f"/operator/organizations/{world.supplier.pk}/users/")
    assert "inv@stahl.example.test" in page
    assert "lo@stahl.example.test" in page
    assert "Aktiviert" in page
    assert "Letzte Anmeldung" not in page
    assert "sonstiger Grund" not in page
    assert "durch Lieferant" not in page


def test_lists_follow_the_field_lists_of_fl_01_for_supplier_admin(world: World) -> None:
    add_user(world, "inv@stahl.example.test", status="invited")
    add_user(
        world, "lo@stahl.example.test", status="locked", locked_by="operator", reason="link_shared"
    )
    add_user(world, "ls@stahl.example.test", status="locked", locked_by="supplier", reason="other")
    page = users_page(world.supplier_admin, "/supplier/users/")
    assert "inv@stahl.example.test" in page
    assert "Aktiviert" in page
    assert "Letzte Anmeldung" not in page
    assert "Gesperrt durch Betreiber Test. Wenden Sie sich an Betreiber Test." in page
    assert "Link weitergegeben" not in page
    assert "durch Lieferant: sonstiger Grund" in page


def test_lists_follow_the_field_lists_of_fl_01_for_supplier_member(world: World) -> None:
    add_user(world, "inv@stahl.example.test", status="invited")
    add_user(world, "cr@stahl.example.test", status="created")
    add_user(world, "ls@stahl.example.test", status="locked", locked_by="supplier", reason="other")
    page = users_page(world.member, "/supplier/users/")
    assert "ls@stahl.example.test" in page
    assert "sa@stahl.example.test" in page
    assert "inv@stahl.example.test" not in page
    assert "cr@stahl.example.test" not in page
    assert "Aktiviert" not in page
    assert "Letzte Anmeldung" not in page
    assert "sonstiger Grund" not in page
    assert "durch Lieferant" not in page
