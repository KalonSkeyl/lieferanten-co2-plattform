"""Account services of 06 7.2 and 13.8: organizations, invitations, bootstrap, passwords.

Every service authorizes through the matrix, works inside acting_as, writes the audit row in the
same transaction and sends mail only after the commit. A token exists only inside the mail built
by _create_invitation; no return value and no template context carries it, and the database
keeps its SHA-256.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import time
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, models, transaction
from django.db.models import ExpressionWrapper, Value
from django.db.models.functions import Now
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import base36_to_int, urlsafe_base64_decode, urlsafe_base64_encode

from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import (
    OperatorData,
    active_user,
    known_supplier_admins,
    open_invitations,
    operator_data,
    orgs_with_known_admins,
    password_fingerprint,
    setup_complete,
)
from co2platform.audit import api as audit
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_context import short_transaction
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import lock_rows
from co2platform.platform.mail import OutgoingMail, send_after_commit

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
    "E_PASSWORD_CURRENT_WRONG": "Das aktuelle Passwort ist nicht richtig.",
}


# Row errors of the Sammeleinladung (03 D.7, CT-D7); NDUP has no code there (Plan P06b D14).
BULK_TEXTS: Final = {
    "INV_SUPPLIER_INACTIVE": "Lieferant {number} ist deaktiviert.",
    "INV_SUPPLIER_HAS_ADMIN": (
        "Lieferant {number} hat einen aktiven Administrator; weitere Personen lädt dieser ein."
    ),
    "INV_EMAIL_INVALID": "Keine gültige E-Mail-Adresse.",
    "INV_EMAIL_DUPLICATE": "Adresse kommt auch in Dateizeile {n} vor.",
    "INV_EMAIL_IN_ORG": "Adresse hat bereits einen Zugang bei Lieferant {number}.",
    "INV_EMAIL_TAKEN": "Adresse hat bereits einen Zugang bei {org}.",
}


@dataclass(frozen=True, slots=True)
class BulkLine:
    """One data row of the Sammeleinladung with the organization of its ERP number."""

    line: int
    number: str
    org_id: uuid.UUID
    email: str


@dataclass(frozen=True, slots=True)
class BulkRow:
    line: int
    number: str
    org_id: uuid.UUID
    email: str
    role: str


@dataclass(frozen=True, slots=True)
class BulkRefusal:
    """A row error; the caller words it with BULK_TEXTS[code].format(**params)."""

    line: int
    field: str
    value: str
    code: str
    params: dict[str, str]


@dataclass(frozen=True)
class InvitationResult:
    """What the answer may show; no token (Plan P03 D9)."""

    email: str


def conflict(code: str, **params: str) -> Conflict:
    return Conflict(code, text=TEXTS[code].format(**params))


def new_token() -> str:
    return secrets.token_urlsafe(limits.TOKEN_BYTES)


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
    *, email: str, org: Organization, operator: OperatorData, token: str, expires_at: datetime
) -> OutgoingMail:
    """E-Mail 6.1 of 03 without what P06a does not have yet: deadline (no request), F02-22 and
    the self-service sentence. Contact and privacy line once operator_public exists (6.0)."""
    kind = OrgKind(org.kind)
    body = render_to_string(
        "accounts/mail/invitation.txt",
        {
            "org_kind": kind.value,
            "org_name": org.name,
            "company_name": operator.company_name,
            "contact_label": operator.contact_label,
            "contact_email": operator.contact_email,
            "privacy_url": operator.privacy_url,
            "link": invitation_link(token),
            "validity_days": limits.INVITATION_VALIDITY.days,
            "expires_at": expires_at,
        },
    )
    subject = SUBJECTS[kind].format(company=operator.company_name)
    return OutgoingMail(to=email, subject=subject, body=body, reply_to=operator.contact_email)


def _orgs_with_active_admin(org_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """NOADM (03 D.1 Nr. 4): the organizations among these that have an active administrator."""
    return set(
        User.objects.filter(
            org_id__in=org_ids, role=Role.SUPPLIER_ADMIN.value, status="active"
        ).values_list("org_id", flat=True)
    )


def _address_holders(emails: Collection[str]) -> dict[str, tuple[uuid.UUID, str]]:
    """NDUP and NCONF (03 D.1 Nr. 6-8): address -> (organization id, name) of the live user
    holding it."""
    return {
        email: (org_id, name)
        for email, org_id, name in User.objects.filter(email__in=emails)
        .exclude(status="removed")
        .values_list("email", "org_id", "org__name")
    }


def _holder_conflict(email: str, org: Organization) -> Conflict | None:
    """NDUP and NCONF (03 D.1 Nr. 6-8): a live user with the address blocks it."""
    holder = _address_holders([email]).get(email)
    if holder is None:
        return None
    if holder[0] == org.pk:
        return conflict("E_EMAIL_IN_ORG")
    return conflict("E_EMAIL_TAKEN", org=holder[1])


def _create_invitation(
    *,
    org: Organization,
    email: str,
    role: Role,
    created_by: uuid.UUID | None,
    operator: OperatorData,
) -> tuple[User, Invitation, OutgoingMail]:
    """User, invitation row (hash only) and the mail; the token lives only in that mail body."""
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
    mail = _invitation_mail(
        email=email,
        org=org,
        operator=operator,
        token=token,
        expires_at=invitation.expires_at,
    )
    return user, invitation, mail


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


def create_supplier_from_import(
    actor: Actor, *, name: str, country: str, supplier_no: str
) -> uuid.UUID:
    """RZ-04 IMP (03 B.3 "Lieferant neu"): the supplier organization of an unknown ERP number,
    active and without users; only the parts import calls it, inside its transaction. Audit
    org.created with country, number and way, without the name (02 AU-04, PF-15)."""
    authorize(actor, "RZ-04")
    with acting_as(actor):
        org = Organization.objects.create(kind=OrgKind.SUPPLIER.value, name=clean_name(name))
        audit.record(
            action="org.created",
            object_type="organization",
            object_id=org.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            supplier_org_id=org.pk,
            new={
                "kind": "supplier",
                "status": "active",
                "country": country,
                "erp_supplier_nos": supplier_no,
                "way": "import",
            },
        )
    return org.pk


def lock_supplier_org(org_id: uuid.UUID) -> str:
    """The name of a supplier organization under its row lock (RV-14), for a caller that attaches
    ERP data to it (RZ-05 ERP number, Plan P06b K81-03); NotFound for any other id. The caller
    is inside acting_as and holds its own import lock first (06 6.5)."""
    locked = lock_rows(Organization.objects.filter(pk=org_id, kind="supplier"), no_key=True)
    if not locked:
        raise NotFound()
    return locked[0].name


@dataclass(frozen=True, slots=True)
class SupplierState:
    name: str
    active: bool


def supplier_states(
    org_ids: Collection[uuid.UUID], *, lock: bool
) -> dict[uuid.UUID, SupplierState]:
    """Name and status of supplier organizations for the PSUP check of 02 6.2 (RZ-41); with
    lock=True under the row locks in ID order (RV-14), so a concurrent request waits. The
    caller is inside acting_as."""
    query = Organization.objects.filter(pk__in=org_ids, kind="supplier")
    rows = lock_rows(query, no_key=True) if lock else query.order_by("pk")
    return {org.pk: SupplierState(org.name, org.status == "active") for org in rows}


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
        if "SETUP" in conditions and not setup_complete():
            raise Conflict("E_SETUP_INCOMPLETE")
        if "SUPR" in conditions and role not in SUPPLIER_ROLES:
            raise conflict("E_ROLE_INVALID", org=org.name)
        if "ACT" in conditions and org.status != "active":
            raise conflict("E_SUPPLIER_INACTIVE")
        if "NOADM" in conditions and org.pk in _orgs_with_active_admin([org.pk]):
            raise conflict("E_SUPPLIER_HAS_ADMIN")
        address = clean_email(email)
        first = not known_supplier_admins(org.pk).exists()
        if "FIRST" in conditions and role != Role.SUPPLIER_ADMIN.value and first:
            raise conflict("E_FIRST_ADMIN_REQUIRED")
        if "NDUP" in conditions or "NCONF" in conditions:
            refusal = _holder_conflict(address, org)
            if refusal is not None:
                raise refusal
        user, invitation, mail = _create_invitation(
            org=org,
            email=address,
            role=Role(role),
            created_by=actor.user_id,
            operator=operator_data(),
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
        send_after_commit([mail])
    return InvitationResult(email=address)


def check_bulk_invitations(
    lines: Sequence[BulkLine], *, lock: bool
) -> tuple[list[BulkRow], list[BulkRefusal]]:
    """RZ-17 per file row (ACT, NOADM, NDUP, NCONF, address, duplicates) and the role of RV-04
    in file order: supplier_admin while the organization has no known admin, counting earlier
    rows. With lock=True under the row locks of the organizations (RV-14, apply)."""
    orgs_query = Organization.objects.filter(
        pk__in={line.org_id for line in lines}, kind=OrgKind.SUPPLIER.value
    )
    orgs = {org.pk: org for org in (lock_rows(orgs_query, no_key=True) if lock else orgs_query)}
    with_admin = _orgs_with_active_admin(orgs.keys())
    known = orgs_with_known_admins(orgs.keys())
    addresses: dict[int, str] = {}
    refusals: list[BulkRefusal] = []

    def refuse(line: BulkLine, field: str, value: str, code: str, **params: str) -> None:
        refusals.append(BulkRefusal(line.line, field, value, code, params))

    for line in lines:
        org = orgs[line.org_id]
        if org.status != "active":
            refuse(line, "number", line.number, "INV_SUPPLIER_INACTIVE", number=line.number)
        elif org.pk in with_admin:
            refuse(line, "number", line.number, "INV_SUPPLIER_HAS_ADMIN", number=line.number)
        try:
            addresses[line.line] = clean_email(line.email)
        except ValidationFailed:
            refuse(line, "email", line.email, "INV_EMAIL_INVALID")
    first_line: dict[str, int] = {}
    for line in lines:
        if line.line in addresses:
            first_line.setdefault(addresses[line.line], line.line)
    holders = _address_holders(first_line)
    rows: list[BulkRow] = []
    refused = {refusal.line for refusal in refusals}
    for line in lines:
        address = addresses.get(line.line)
        if address is None:
            continue
        if first_line[address] != line.line:
            refuse(line, "email", line.email, "INV_EMAIL_DUPLICATE", n=str(first_line[address]))
        elif address in holders and holders[address][0] == line.org_id:
            refuse(line, "email", line.email, "INV_EMAIL_IN_ORG", number=line.number)
        elif address in holders:
            refuse(line, "email", line.email, "INV_EMAIL_TAKEN", org=str(holders[address][1]))
        elif line.line not in refused:
            first = line.org_id not in known
            known.add(line.org_id)
            role = Role.SUPPLIER_ADMIN if first else Role.SUPPLIER_MEMBER
            rows.append(BulkRow(line.line, line.number, line.org_id, address, role.value))
    return rows, sorted(refusals, key=lambda r: (r.line, r.field))


def create_bulk_invitations(
    actor: Actor, rows: Sequence[BulkRow], *, import_id: uuid.UUID, sha256_hex: str, row_count: int
) -> None:
    """RZ-101 apply (03 D.7): all invitations of a checked file in the caller's transaction, the
    rows checked by check_bulk_invitations(lock=True) just before; user.invited per row and
    invitation.bulk_created once (AU-08, AU-09); all mails in one batch after commit."""
    authorize(actor, "RZ-17")
    operator = operator_data()
    orgs = {org.pk: org for org in Organization.objects.filter(pk__in={r.org_id for r in rows})}
    mails: list[OutgoingMail] = []
    for row in rows:
        user, invitation, mail = _create_invitation(
            org=orgs[row.org_id],
            email=row.email,
            role=Role(row.role),
            created_by=actor.user_id,
            operator=operator,
        )
        mails.append(mail)
        audit.record(
            action="user.invited",
            object_type="user",
            object_id=user.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            supplier_org_id=row.org_id,
            new={
                "role": row.role,
                "expires_at": invitation.expires_at.isoformat(),
                "inviter_org_kind": actor.org_kind.value,
                "inviter_role": actor.role.value,
                "email_domain": row.email.partition("@")[2],
            },
        )
    audit.record(
        action="invitation.bulk_created",
        object_type="invitation_import",
        object_id=import_id,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        new={"sha256": sha256_hex, "rows": row_count, "invitations": len(rows)},
    )
    send_after_commit(mails)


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
        user, _invitation, mail = _create_invitation(
            org=org,
            email=address,
            role=Role.OPERATOR_ADMIN,
            created_by=None,
            operator=OperatorData(name),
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
        send_after_commit([mail])
    return True


# token_urlsafe(n) is unpadded base64url: 4 characters per 3 bytes, rounded up.
TOKEN_LENGTH: Final = -(-limits.TOKEN_BYTES * 4 // 3)
TOKEN_PATTERN: Final = re.compile(rf"[A-Za-z0-9_-]{{{TOKEN_LENGTH}}}")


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


@dataclass(frozen=True)
class ResetGrant:
    """What the session keeps after a valid reset link (06 8.6): user, fingerprint of password and
    last login, and the end of the permission (Unix seconds, never later than the token's end)."""

    user_id: uuid.UUID
    fingerprint: str
    until: int


def reset_link(user: User) -> str:
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return f"{settings.PUBLIC_BASE_URL}/account/password-reset/{uidb64}/{token}/"


def _token_age_seconds(token: str) -> int:
    """Seconds since Django minted the token: its public part is the time in base 36 (seconds
    since 2001-01-01), compared with the clock of the generator itself (K79-03)."""
    generator = default_token_generator
    issued = base36_to_int(token.split("-", 1)[0])
    return int(generator._num_seconds(generator._now())) - issued


def request_password_reset(email: str, *, send_mail: bool) -> None:
    """03 D.5 Nr. 3: a mail 6.2 only to an active user of an active organization and only while
    the address counter allows it; the same lookup for every address, no answer differs."""
    address = email.strip().lower()
    with short_transaction():
        operator = operator_data()
        user = (
            User.objects.select_related("org")
            .filter(email=address, status="active", org__status="active")
            .first()
        )
        if user is None or not send_mail:
            return
        body = render_to_string(
            "accounts/mail/password_reset.txt",
            {
                "link": reset_link(user),
                "validity_minutes": int(limits.PASSWORD_RESET_TIMEOUT.total_seconds() // 60),
                "privacy_url": operator.privacy_url,
            },
        )
        subject = f"[{operator.company_name}] Passwort zurücksetzen"
        mail = OutgoingMail(
            to=user.email, subject=subject, body=body, reply_to=operator.contact_email
        )
        send_after_commit([mail])


def open_reset_link(uidb64: str, token: str) -> ResetGrant | None:
    """GET of the reset link (06 8.6): Django's token check for an active user; None for every
    other case alike."""
    try:
        user_id = uuid.UUID(force_str(urlsafe_base64_decode(uidb64)))
    except ValueError:
        return None
    user = active_user(user_id)
    if user is None or not default_token_generator.check_token(user, token):
        return None
    left = limits.PASSWORD_RESET_TIMEOUT.total_seconds() - max(0, _token_age_seconds(token))
    return ResetGrant(
        user_id=user.pk,
        fingerprint=password_fingerprint(user.password, user.last_login),
        until=int(time.time() + left),
    )


def reset_password(grant: ResetGrant, password: str) -> bool:
    """POST of the set page: writes only if the hash is still the one of the check; False means
    the link is used up (06 8.6). Audit AU-61 with reason reset, then mail 6.5."""
    with transaction.atomic(using=APP_ALIAS):
        user = active_user(grant.user_id)
        if (
            user is None
            or password_fingerprint(user.password, user.last_login) != grant.fingerprint
        ):
            return False
        written = User.objects.filter(pk=user.pk, password=user.password, status="active").update(
            password=make_password(password)
        )
        if written != 1:
            return False
        _password_changed(user, reason="reset")
    return True


def change_password(actor: Actor, *, current: str, new: str) -> None:
    """RZ-24 (SELF): the own password only, after the current one (03 D.5 Nr. 5); the new one
    has passed the rules of D.2 in the form. Conditional write like the reset (06 8.6)."""
    authorize(actor, "RZ-24")
    with short_transaction():
        user = active_user(actor.user_id)
        if user is None or not user.check_password(current):
            raise ValidationFailed({"current_password": TEXTS["E_PASSWORD_CURRENT_WRONG"]})
        written = User.objects.filter(pk=user.pk, password=user.password).update(
            password=make_password(new)
        )
        if written != 1:
            raise ValidationFailed({"current_password": TEXTS["E_PASSWORD_CURRENT_WRONG"]})
        _password_changed(user, reason="profile")


def _password_changed(user: User, *, reason: str) -> None:
    """AU-61 in the context of the user's organization and mail 6.5 after the commit."""
    actor = Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind(user.org.kind), role=Role(user.role)
    )
    supplier_org_id = user.org_id if actor.org_kind is OrgKind.SUPPLIER else None
    with acting_as(actor):
        audit.record(
            action="user.password_changed",
            object_type="user",
            object_id=user.pk,
            actor_user_id=user.pk,
            actor_org_id=user.org_id,
            supplier_org_id=supplier_org_id,
            new={"reason": reason},
        )
    operator = operator_data()
    body = render_to_string(
        "accounts/mail/password_changed.txt",
        {
            "changed_at": timezone.now(),
            "company_name": operator.company_name,
            "contact_label": operator.contact_label,
            "contact_email": operator.contact_email,
            "privacy_url": operator.privacy_url,
        },
    )
    subject = f"[{operator.company_name}] Ihr Passwort wurde geändert"
    mail = OutgoingMail(to=user.email, subject=subject, body=body, reply_to=operator.contact_email)
    send_after_commit([mail])
