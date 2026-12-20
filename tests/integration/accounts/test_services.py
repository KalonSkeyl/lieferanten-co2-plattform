"""Account services (06 7.2, 13.8; 03 D.1): matrix, conditions in order, hash only, mail after
commit, audit without personal data (ML-04-7)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid

import pytest
from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models.functions import Now

from co2platform.accounts import services
from co2platform.accounts.models import Invitation, Organization, User
from co2platform.audit.models import AuditEvent
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, Forbidden, NotFound, ValidationFailed
from tests import builders

pytestmark = pytest.mark.django_db(transaction=True)
ADDRESS = "neu@example.test"


def operator(role: Role) -> Actor:
    org = Organization.objects.filter(kind="operator").first() or builders.operator_org()
    user = builders.active_user(org, role=role.value, email=f"{role.value}@example.test")
    return Actor(user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=role)


@pytest.fixture
def admin() -> Actor:
    return operator(Role.OPERATOR_ADMIN)


@pytest.fixture
def supplier() -> Organization:
    return builders.supplier_org()


def audit_rows(actor: Actor, action: str) -> list[AuditEvent]:
    with acting_as(actor):
        return list(AuditEvent.objects.filter(action=action))


def invite(
    actor: Actor, org: Organization, role: str = "supplier_admin", email: str = ADDRESS
) -> services.InvitationResult:
    return services.invite_supplier_user(actor, org_id=org.pk, email=email, role=role)


def test_create_supplier_org_writes_org_and_audit(admin: Actor) -> None:
    org_id = services.create_supplier_org(admin, name="  Lieferant   Neu ")
    assert Organization.objects.values_list("name", "kind", "status").get(pk=org_id) == (
        "Lieferant Neu",
        "supplier",
        "active",
    )
    [event] = audit_rows(admin, "org.created")
    assert (event.object_id, event.supplier_org_id, event.actor_kind) == (org_id, org_id, "user")
    assert event.new == {"kind": "supplier", "status": "active"}


def test_an_operator_member_may_not_create_an_org() -> None:
    member = operator(Role.OPERATOR_MEMBER)
    with pytest.raises(Forbidden):
        services.create_supplier_org(member, name="Lieferant Neu")
    assert not Organization.objects.filter(kind="supplier").exists()


def test_an_empty_name_is_refused(admin: Actor) -> None:
    with pytest.raises(ValidationFailed) as caught:
        services.create_supplier_org(admin, name="   ")
    assert caught.value.violations == {"name": services.TEXTS["E_NAME_REQUIRED"]}


def test_invite_writes_user_and_hash_and_mails_after_commit(
    admin: Actor, supplier: Organization, mailoutbox: list[EmailMessage]
) -> None:
    result = invite(admin, supplier, email=" Neu@Example.test")
    user = User.objects.get(email=ADDRESS)
    invitation = Invitation.objects.get(user=user)
    [message] = mailoutbox
    token = builders.invitation_token(message)
    assert (user.status, user.role, user.org_id) == ("invited", "supplier_admin", supplier.pk)
    assert invitation.token_hash is not None
    assert bytes(invitation.token_hash) == hashlib.sha256(token.encode()).digest()
    assert token not in json.dumps(Invitation.objects.values().get(pk=invitation.pk), default=str)
    assert invitation.expires_at <= invitation.created_at + limits.INVITATION_VALIDITY
    assert result == services.InvitationResult(email=ADDRESS)
    assert message.to == [ADDRESS]
    assert f"/account/invitations/{token}/" in message.body
    [event] = audit_rows(admin, "user.invited")
    assert event.new is not None
    assert event.new["email_domain"] == "example.test"
    assert ADDRESS not in json.dumps(event.new)


def test_the_result_carries_no_token(admin: Actor, supplier: Organization) -> None:
    result = invite(admin, supplier)
    assert [field.name for field in dataclasses.fields(result)] == ["email"]
    assert not hasattr(result, "token")


def test_the_first_person_must_be_an_admin(admin: Actor, supplier: Organization) -> None:
    with pytest.raises(Conflict) as caught:
        invite(admin, supplier, role="supplier_member")
    assert caught.value.code == "E_FIRST_ADMIN_REQUIRED"
    assert not User.objects.filter(email=ADDRESS).exists()


def test_a_member_may_follow_a_pending_admin(admin: Actor, supplier: Organization) -> None:
    invite(admin, supplier, email="erster@example.test")
    invite(admin, supplier, role="supplier_member")
    assert User.objects.get(email=ADDRESS).role == "supplier_member"


def test_an_active_admin_blocks_operator_invitations(admin: Actor, supplier: Organization) -> None:
    builders.active_user(supplier, role="supplier_admin", email="aktiv@example.test")
    with pytest.raises(Conflict) as caught:
        invite(admin, supplier)
    assert caught.value.code == "E_SUPPLIER_HAS_ADMIN"


def test_a_deactivated_supplier_gets_no_invitation(admin: Actor, supplier: Organization) -> None:
    Organization.objects.filter(pk=supplier.pk).update(
        status="deactivated", deactivated_at=Now(), deactivation_reason="other"
    )
    with pytest.raises(Conflict) as caught:
        invite(admin, supplier)
    assert caught.value.code == "E_SUPPLIER_INACTIVE"


def test_an_address_of_the_same_org_is_taken(admin: Actor, supplier: Organization) -> None:
    invite(admin, supplier)
    with pytest.raises(Conflict) as caught:
        invite(admin, supplier)
    assert caught.value.code == "E_EMAIL_IN_ORG"


def test_an_address_of_another_org_names_that_org(admin: Actor, supplier: Organization) -> None:
    other = builders.supplier_org("Anderer Lieferant")
    builders.active_user(other, role="supplier_member", email=ADDRESS)
    with pytest.raises(Conflict) as caught:
        invite(admin, supplier)
    assert caught.value.code == "E_EMAIL_TAKEN"
    assert "Anderer Lieferant" in caught.value.text


def test_an_operator_role_is_refused(admin: Actor, supplier: Organization) -> None:
    with pytest.raises(Conflict) as caught:
        invite(admin, supplier, role="operator_admin")
    assert caught.value.code == "E_ROLE_INVALID"


@pytest.mark.parametrize(
    "address", ["kein-at-zeichen", "a\nb@example.test"], ids=["no-at", "newline"]
)
def test_a_malformed_address_is_refused(admin: Actor, supplier: Organization, address: str) -> None:
    # A control character would make EmailMessage.send raise BadHeaderError after the commit,
    # and the robust hook would swallow it (K77-07).
    with pytest.raises(ValidationFailed) as caught:
        invite(admin, supplier, email=address)
    assert caught.value.violations == {"email": services.TEXTS["E_EMAIL_INVALID"]}
    assert not User.objects.filter(org=supplier).exists()


@pytest.mark.parametrize("target", ["unknown", "operator"])
def test_only_an_existing_supplier_org_can_be_the_target(admin: Actor, target: str) -> None:
    org_id = uuid.uuid7() if target == "unknown" else admin.org_id
    with pytest.raises(NotFound):
        services.invite_supplier_user(admin, org_id=org_id, email=ADDRESS, role="supplier_admin")


def test_a_rolled_back_invitation_sends_no_mail(
    admin: Actor, supplier: Organization, mailoutbox: list[EmailMessage]
) -> None:
    with pytest.raises(RuntimeError), transaction.atomic(using=APP_ALIAS):
        invite(admin, supplier)
        raise RuntimeError("rollback")
    assert mailoutbox == []
    assert not User.objects.filter(email=ADDRESS).exists()


def test_a_new_token_matches_the_pattern_derived_from_the_byte_count() -> None:
    assert services.TOKEN_PATTERN.fullmatch(services.new_token())
    assert services.TOKEN_LENGTH == 43
