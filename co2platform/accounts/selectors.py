"""Read access of the accounts pages (06 7.2). Reads of an actor run inside acting_as; the
redemption pages have no actor yet and read only account tables, which have no RLS (02 IS-14)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q, QuerySet
from django.db.models.functions import Now

from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.policy import authorize, can
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import NotFound


@dataclass(frozen=True)
class OrganizationRow:
    id: uuid.UUID
    name: str
    status: str


@dataclass(frozen=True)
class OrganizationList:
    rows: tuple[OrganizationRow, ...]
    truncated: bool
    may_create: bool


@dataclass(frozen=True)
class InviteTarget:
    org_id: uuid.UUID
    name: str
    admin_required: bool


@dataclass(frozen=True)
class SetupInfo:
    invitation_id: uuid.UUID
    email: str
    org_name: str
    org_kind: OrgKind
    company_name: str


def open_invitations() -> QuerySet[Invitation]:
    """„Offen" of 03 D.2 Nr. 2: status open, not expired, organization active, user invited."""
    return Invitation.objects.filter(
        status="open", expires_at__gt=Now(), org__status="active", user__status="invited"
    )


def known_supplier_admins(org_id: uuid.UUID) -> QuerySet[User]:
    """The administrators that make a supplier "not first" (03 D.1 FIRST): active ones and
    invited ones with an open, unexpired invitation. Form and service share this one condition
    (R3-06); it reads only account tables, so it runs with or without an actor."""
    return User.objects.filter(org_id=org_id, role=Role.SUPPLIER_ADMIN.value).filter(
        Q(status="active")
        | Q(status="invited", invitations__status="open", invitations__expires_at__gt=Now())
    )


def organization_name(actor: Actor) -> str:
    with acting_as(actor):
        return str(Organization.objects.values_list("name", flat=True).get(pk=actor.org_id))


def list_organizations(actor: Actor) -> OrganizationList:
    """RZ-02: supplier organizations by name, at most ORGANIZATION_LIST_MAX (one more is read to
    know that the list is cut); paging comes with P06."""
    authorize(actor, "RZ-02")
    limit = limits.ORGANIZATION_LIST_MAX
    with acting_as(actor):
        found = list(
            Organization.objects.filter(kind=OrgKind.SUPPLIER.value)
            .order_by("name", "id")
            .values_list("id", "name", "status")[: limit + 1]
        )
    rows = tuple(
        OrganizationRow(id=pk, name=name, status=status) for pk, name, status in found[:limit]
    )
    return OrganizationList(rows=rows, truncated=len(found) > limit, may_create=can(actor, "RZ-03"))


def invite_target(actor: Actor, org_id: uuid.UUID) -> InviteTarget:
    """The supplier of the invite form; the role is fixed while no admin is known (FIRST)."""
    authorize(actor, "RZ-16")
    with acting_as(actor):
        name = (
            Organization.objects.filter(pk=org_id, kind=OrgKind.SUPPLIER.value)
            .values_list("name", flat=True)
            .first()
        )
        if name is None:
            raise NotFound()
        known = known_supplier_admins(org_id).exists()
    return InviteTarget(org_id=org_id, name=str(name), admin_required=not known)


def invitation_for_setup(raw_id: object) -> SetupInfo | None:
    """The open invitation remembered in the session; None looks like a bad link (03 D.3)."""
    if not isinstance(raw_id, str):
        return None
    try:
        invitation_id = uuid.UUID(raw_id)
    except ValueError:
        return None
    invitation = open_invitations().select_related("org", "user").filter(pk=invitation_id).first()
    if invitation is None or invitation.user is None:
        return None
    return SetupInfo(
        invitation_id=invitation.pk,
        email=invitation.user.email,
        org_name=invitation.org.name,
        org_kind=OrgKind(invitation.org.kind),
        company_name=operator_company_name(),
    )


def operator_company_name() -> str:
    """{company_name} of 03 6.0: the name of the operator organization until the configuration
    of PR-A exists (P06, Plan P05 D2); reads only the account table."""
    name = (
        Organization.objects.filter(kind=OrgKind.OPERATOR.value)
        .values_list("name", flat=True)
        .first()
    )
    return str(name or "")


@dataclass(frozen=True)
class ResetTarget:
    """The user of a checked reset link (03 D.5 Nr. 5); no token, no hash."""

    user_id: uuid.UUID
    email: str
    display_name: str
    org_name: str


def reset_target(user_id: uuid.UUID, fingerprint: str) -> ResetTarget | None:
    """The active user of an active organization whose password is still the one of the check;
    None looks like a bad link (06 8.6)."""
    user = (
        User.objects.select_related("org")
        .filter(pk=user_id, status="active", org__status="active")
        .first()
    )
    if user is None or password_fingerprint(user.password, user.last_login) != fingerprint:
        return None
    return ResetTarget(
        user_id=user.pk, email=user.email, display_name=user.display_name, org_name=user.org.name
    )


def password_fingerprint(encoded: str, last_login: datetime | None) -> str:
    """SHA-256 of the stored password hash and the last login: what the session keeps instead of
    the token. A new password or a login in between changes it, as it does Django's token."""
    stamp = "" if last_login is None else last_login.isoformat()
    return hashlib.sha256(f"{encoded}\n{stamp}".encode()).hexdigest()
