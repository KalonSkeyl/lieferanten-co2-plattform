"""Account services of 06 7.2 and 13.8: organizations, invitations, bootstrap.

Every service authorizes through the matrix, works inside acting_as, writes the audit row in the
same transaction and sends mail only after the commit. Tokens exist only in the return value and
the mail; the database keeps their SHA-256.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, models, transaction
from django.db.models import ExpressionWrapper, Value
from django.db.models.functions import Now
from django.template.loader import render_to_string

from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import open_invitations
from co2platform.audit import api as audit
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import lock_rows
from co2platform.platform.mail import OutgoingMail, send_after_commit

TOKEN_BYTES: Final = 32
NAME_MAX: Final = 200
EMAIL_MAX: Final = 254
SUPPLIER_ROLES: Final = frozenset({Role.SUPPLIER_ADMIN.value, Role.SUPPLIER_MEMBER.value})
TEXTS: Final = {
    "E_ROLE_INVALID": "Diese Rolle gibt es für {org} nicht. Wählen Sie eine Rolle aus der Liste.",
    "E_SUPPLIER_INACTIVE": "Der Lieferant ist deaktiviert.",
    "E_SUPPLIER_HAS_ADMIN": (
        "Diese Organisation hat einen aktiven Administrator. Weitere Personen lädt der"
        " Administrator des Lieferanten ein."
    ),
    "E_FIRST_ADMIN_REQUIRED": "Die erste Person eines Lieferanten muss Administrator sein.",
    "E_EMAIL_IN_ORG": "Diese Person hat bereits einen Zugang in Ihrer Organisation.",
    "E_EMAIL_TAKEN": (
        "Diese Adresse hat bereits einen Zugang bei {org}. Verwenden Sie eine andere Adresse."
    ),
    "E_EMAIL_INVALID": "Geben Sie eine E-Mail-Adresse in der Form name@beispiel.de ein.",
    "E_EMAIL_TOO_LONG": "Die Adresse ist zu lang (höchstens 254 Zeichen).",
    "E_NAME_REQUIRED": "Geben Sie den Namen der Organisation ein.",
    "E_NAME_TOO_LONG": "Der Name ist zu lang (höchstens 200 Zeichen).",
    "E_OPERATOR_EXISTS": "Betreiber besteht bereits.",
}


@dataclass(frozen=True)
class InvitationResult:
    invitation_id: uuid.UUID
    email: str
    token: str
    expires_at: datetime


def conflict(code: str, **params: str) -> Conflict:
    return Conflict(code, text=TEXTS[code].format(**params))


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


def invitation_link(token: str) -> str:
    return f"{settings.PUBLIC_BASE_URL}/account/invitations/{token}/"


def clean_name(value: str) -> str:
    name = " ".join(value.split())
    if not name:
        raise ValidationFailed({"name": TEXTS["E_NAME_REQUIRED"]})
    if len(name) > NAME_MAX:
        raise ValidationFailed({"name": TEXTS["E_NAME_TOO_LONG"]})
    return name


def clean_email(value: str) -> str:
    """Lower case, Django's address check, a dot in the domain (03 D.1 Nr. 3).

    validate_email refuses control characters, which would make EmailMessage.send raise
    BadHeaderError after the commit (K77-07).
    """
    email = value.strip().lower()
    if len(email) > EMAIL_MAX:
        raise ValidationFailed({"email": TEXTS["E_EMAIL_TOO_LONG"]})
    try:
        validate_email(email)
    except ValidationError as error:
        raise ValidationFailed({"email": TEXTS["E_EMAIL_INVALID"]}) from error
    if "." not in email.rpartition("@")[2]:
        raise ValidationFailed({"email": TEXTS["E_EMAIL_INVALID"]})
    return email


SUBJECTS: Final = {
    OrgKind.SUPPLIER: (
        "[{company}] Anfrage nach CO2-Angaben: Einladung zur Lieferanten-CO2-Plattform"
    ),
    OrgKind.OPERATOR: "[{company}] Einladung zur Lieferanten-CO2-Plattform",
}


def _invitation_mail(
    *, email: str, org: Organization, company_name: str, token: str, expires_at: datetime
) -> OutgoingMail:
    """E-Mail 6.1 of 03 without what P03 does not have yet: deadline (no request), F02-22,
    contact, privacy link and the self-service sentence (P05). The company name is the name of
    the operator organization until operator_public exists (02 F02-32)."""
    kind = OrgKind(org.kind)
    body = render_to_string(
        "accounts/mail/invitation.txt",
        {
            "org_kind": kind.value,
            "org_name": org.name,
            "company_name": company_name,
            "link": invitation_link(token),
            "validity_days": limits.INVITATION_VALIDITY.days,
            "expires_at": expires_at,
        },
    )
    return OutgoingMail(to=email, subject=SUBJECTS[kind].format(company=company_name), body=body)


def _holder_conflict(email: str, org: Organization) -> Conflict | None:
    """NDUP and NCONF (03 D.1 Nr. 6-8): a live user with the address blocks it."""
    holder = (
        User.objects.select_related("org").filter(email=email).exclude(status="removed").first()
    )
    if holder is None:
        return None
    if holder.org_id == org.pk:
        return conflict("E_EMAIL_IN_ORG")
    return conflict("E_EMAIL_TAKEN", org=holder.org.name)


def _create_invitation(
    *, org: Organization, email: str, role: Role, created_by: uuid.UUID | None
) -> tuple[User, Invitation, str]:
    try:
        with transaction.atomic(using=APP_ALIAS):
            user = User.objects.create(org=org, email=email, role=role.value)
    except IntegrityError as error:
        # A parallel invitation took the address first (accounts_user_email_live).
        raise _holder_conflict(email, org) or conflict("E_EMAIL_IN_ORG") from error
    token = new_token()
    # now() + 14 days in the database: created_at comes from clock_timestamp() (Plan P03 D7).
    expiry = ExpressionWrapper(
        Now() + Value(limits.INVITATION_VALIDITY), output_field=models.DateTimeField()
    )
    invitation = Invitation.objects.create(
        org=org,
        user=user,
        token_hash=token_digest(token),
        expires_at=expiry,
        created_by_id=created_by,
    )
    invitation.refresh_from_db(fields=["expires_at"])
    return user, invitation, token


def create_supplier_org(actor: Actor, *, name: str) -> uuid.UUID:
    """RZ-03: a new active supplier organization; audit org.created without the name."""
    authorize(actor, "RZ-03")
    clean = clean_name(name)
    with acting_as(actor):
        org = Organization.objects.create(kind=OrgKind.SUPPLIER.value, name=clean)
        audit.record(
            action="org.created",
            object_type="organization",
            object_id=org.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            supplier_org_id=org.pk,
            new={"kind": "supplier", "status": "active"},
        )
    return org.pk


def invite_supplier_user(
    actor: Actor, *, org_id: uuid.UUID, email: str, role: str
) -> InvitationResult:
    """RZ-16 for operator users: checks of 03 D.1 in order, under the row lock of the org."""
    conditions = authorize(actor, "RZ-16").conditions
    with acting_as(actor):
        locked = lock_rows(Organization.objects.filter(pk=org_id, kind="supplier"), no_key=True)
        if not locked:
            raise NotFound()
        org = locked[0]
        if "SUPR" in conditions and role not in SUPPLIER_ROLES:
            raise conflict("E_ROLE_INVALID", org=org.name)
        if "ACT" in conditions and org.status != "active":
            raise conflict("E_SUPPLIER_INACTIVE")
        admins = User.objects.filter(org=org, role=Role.SUPPLIER_ADMIN.value)
        if "NOADM" in conditions and admins.filter(status="active").exists():
            raise conflict("E_SUPPLIER_HAS_ADMIN")
        address = clean_email(email)
        pending = admins.filter(
            status="invited", invitations__status="open", invitations__expires_at__gt=Now()
        )
        if "FIRST" in conditions and role != Role.SUPPLIER_ADMIN.value and not pending.exists():
            raise conflict("E_FIRST_ADMIN_REQUIRED")
        if "NDUP" in conditions or "NCONF" in conditions:
            refusal = _holder_conflict(address, org)
            if refusal is not None:
                raise refusal
        user, invitation, token = _create_invitation(
            org=org, email=address, role=Role(role), created_by=actor.user_id
        )
        audit.record(
            action="user.invited",
            object_type="user",
            object_id=user.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            supplier_org_id=org.pk,
            new={
                "role": role,
                "expires_at": invitation.expires_at.isoformat(),
                "inviter_org_kind": actor.org_kind.value,
                "inviter_role": actor.role.value,
                "email_domain": address.partition("@")[2],
            },
        )
        company = Organization.objects.values_list("name", flat=True).get(pk=actor.org_id)
        send_after_commit(
            [
                _invitation_mail(
                    email=address,
                    org=org,
                    company_name=company,
                    token=token,
                    expires_at=invitation.expires_at,
                )
            ]
        )
    return InvitationResult(
        invitation_id=invitation.pk,
        email=address,
        token=token,
        expires_at=invitation.expires_at,
    )


def bootstrap_operator(*, company_name: str, email: str, skip_existing: bool) -> bool:
    """Operator organization and its first operator_admin (06 11.10); False if it exists and
    skip_existing is set. Audit AU-01 runs in the context of the new operator (Plan P03 D10)."""
    name = clean_name(company_name)
    address = clean_email(email)
    with transaction.atomic(using=APP_ALIAS):
        if Organization.objects.filter(kind=OrgKind.OPERATOR.value).exists():
            if skip_existing:
                return False
            raise conflict("E_OPERATOR_EXISTS")
        org = Organization.objects.create(kind=OrgKind.OPERATOR.value, name=name)
        user, invitation, token = _create_invitation(
            org=org, email=address, role=Role.OPERATOR_ADMIN, created_by=None
        )
        target = Actor(
            user_id=user.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
        )
        with acting_as(target):
            audit.record(
                action="system.bootstrap_admin",
                object_type="user",
                object_id=user.pk,
                actor_user_id=None,
                actor_org_id=None,
                new={
                    "role": Role.OPERATOR_ADMIN.value,
                    "org_id": str(org.pk),
                    "email_domain": address.partition("@")[2],
                },
            )
        send_after_commit(
            [
                _invitation_mail(
                    email=address,
                    org=org,
                    company_name=name,
                    token=token,
                    expires_at=invitation.expires_at,
                )
            ]
        )
    return True


TOKEN_PATTERN: Final = re.compile(r"[A-Za-z0-9_-]{43}")


class _NotOpen(Exception):
    """The invitation is no longer open; the caller answers like a bad link (03 D.3)."""


def open_invitation_id(token: str) -> uuid.UUID | None:
    """The open invitation of a link (03 D.2 Nr. 2); None for every other case alike."""
    if not TOKEN_PATTERN.fullmatch(token):
        return None
    found: uuid.UUID | None = (
        open_invitations()
        .filter(token_hash=token_digest(token))
        .values_list("pk", flat=True)
        .first()
    )
    return found


def redeem_invitation(invitation_id: uuid.UUID, *, display_name: str, password: str) -> bool:
    """Activate the invited user once (03 D.2 Nr. 5, 6); False if the invitation is not open."""
    try:
        with transaction.atomic(using=APP_ALIAS):
            _redeem(invitation_id, display_name=display_name, password=password)
    except _NotOpen:
        return False
    return True


def _redeem(invitation_id: uuid.UUID, *, display_name: str, password: str) -> None:
    invitation = Invitation.objects.select_related("user").filter(pk=invitation_id).first()
    if invitation is None or invitation.user is None:
        raise _NotOpen
    locked = lock_rows(
        Organization.objects.filter(pk=invitation.org_id, status="active"), no_key=True
    )
    if not locked:
        raise _NotOpen
    org, user = locked[0], invitation.user
    claimed = Invitation.objects.filter(
        pk=invitation_id, status="open", expires_at__gt=Now()
    ).update(status="redeemed")
    if claimed != 1:
        raise _NotOpen
    activated = User.objects.filter(pk=user.pk, status="invited").update(
        status="active",
        display_name=display_name,
        password=make_password(password),
        activated_at=Now(),
    )
    if activated != 1:
        raise _NotOpen
    revoked = _revoke_operator_invitations(org, user, invitation_id)
    supplier_org_id = org.pk if org.kind == OrgKind.SUPPLIER.value else None
    actor = Actor(user_id=user.pk, org_id=org.pk, org_kind=OrgKind(org.kind), role=Role(user.role))
    with acting_as(actor):
        audit.record(
            action="invitation.redeemed",
            object_type="invitation",
            object_id=invitation_id,
            actor_user_id=user.pk,
            actor_org_id=org.pk,
            supplier_org_id=supplier_org_id,
            old={"user_status": "invited"},
            new={"user_status": "active", "link_shown": invitation.link_shown_at is not None},
        )
        for revoked_id in revoked:
            audit.record(
                action="invitation.revoked",
                object_type="invitation",
                object_id=revoked_id,
                actor_user_id=user.pk,
                actor_org_id=org.pk,
                supplier_org_id=supplier_org_id,
                new={"reason": "first_admin_active"},
            )


def _revoke_operator_invitations(
    org: Organization, user: User, invitation_id: uuid.UUID
) -> list[uuid.UUID]:
    """RV-15: the first active supplier_admin ends the other invitations of operator users."""
    if org.kind != OrgKind.SUPPLIER.value or user.role != Role.SUPPLIER_ADMIN.value:
        return []
    admins = User.objects.filter(org=org, role=Role.SUPPLIER_ADMIN.value, status="active")
    if admins.exclude(pk=user.pk).exists():
        return []
    issued = Invitation.objects.filter(
        org=org, status="open", created_by__org__kind=OrgKind.OPERATOR.value
    ).exclude(pk=invitation_id)
    revoked = list(issued.values_list("pk", flat=True))
    Invitation.objects.filter(pk__in=revoked, status="open").update(
        status="revoked", revoke_reason="first_admin_active"
    )
    return revoked
