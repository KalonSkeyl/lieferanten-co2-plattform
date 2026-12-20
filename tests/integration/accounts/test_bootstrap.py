"""bootstrap_operator (06 11.10): operator org, invited operator_admin, mail, no link printed."""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.mail import EmailMessage
from django.core.management import CommandError, call_command

from co2platform.accounts.models import Invitation, Organization, User
from co2platform.audit.models import AuditEvent
from co2platform.platform.access import Actor, OrgKind, Role, acting_as

pytestmark = pytest.mark.django_db(transaction=True)
ARGS = ("--company-name", "Betreiber (Test)", "--email", "admin@example.test")


def run(*extra: str) -> str:
    out = StringIO()
    call_command("bootstrap_operator", *ARGS, *extra, stdout=out)
    return out.getvalue()


def test_bootstrap_creates_operator_admin_and_sends_the_invitation(
    mailoutbox: list[EmailMessage],
) -> None:
    out = run()
    user = User.objects.select_related("org").get(email="admin@example.test")
    assert (user.role, user.status, user.org.kind) == ("operator_admin", "invited", "operator")
    assert Invitation.objects.filter(user=user, status="open").count() == 1
    assert "Betreiber angelegt" in out
    assert "/account/invitations/" not in out
    [message] = mailoutbox
    assert "/account/invitations/" in message.body
    reader = Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )
    with acting_as(reader):
        event = AuditEvent.objects.get(action="system.bootstrap_admin")
    assert (event.actor_kind, event.actor_user_id, event.object_id) == ("system", None, user.pk)


def test_a_second_bootstrap_fails(mailoutbox: list[EmailMessage]) -> None:
    run()
    with pytest.raises(CommandError, match="Betreiber besteht bereits"):
        run()
    assert len(mailoutbox) == 1


def test_skip_existing_changes_nothing(mailoutbox: list[EmailMessage]) -> None:
    run()
    assert "nichts geändert" in run("--skip-existing")
    assert Organization.objects.filter(kind="operator").count() == 1
    assert len(mailoutbox) == 1
