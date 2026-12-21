"""Read access of the accounts pages (06 7.2). Reads of an actor run inside acting_as; the
redemption pages have no actor yet and read only account tables, which have no RLS (02 IS-14)."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from django.db.models import Q, QuerySet
from django.db.models.functions import Now

from co2platform.accounts.labels import (
    LOCK_ORIGIN_LABELS,
    LOCK_REASON_LABELS,
    ORG_STATUS_LABELS,
    ROLE_LABELS,
    USER_STATUS_LABELS,
)
from co2platform.accounts.models import Invitation, OperatorPublic, Organization, User
from co2platform.accounts.policy import authorize, can, decide
from co2platform.accounts.user_actions import (
    ACTION_LABELS,
    FROM_STATUS,
    ORG_ACTION_LABELS,
    ORG_FROM_STATUS,
    ROWS,
    OrgAction,
    UserAction,
    is_self,
    operator_lock_binds,
)
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import NotFound


@dataclass(frozen=True)
class OrganizationRow:
    id: uuid.UUID
    name: str
    status: str
    actions: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class OrganizationList:
    rows: tuple[OrganizationRow, ...]
    truncated: bool
    may_create: bool
    may_list_operator_users: bool
    may_assign_erp_number: bool
    may_import_erp: bool
    may_invite_bulk: bool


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
    return User.objects.filter(org_id=org_id).filter(_known_admin())


def orgs_with_known_admins(org_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """FIRST for many suppliers in one query (Sammeleinladung, RV-04)."""
    found = User.objects.filter(org_id__in=org_ids).filter(_known_admin())
    return set(found.values_list("org_id", flat=True))


def _known_admin() -> Q:
    return Q(role=Role.SUPPLIER_ADMIN.value) & (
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
    may_change = can(actor, "RZ-06")
    rows = tuple(
        OrganizationRow(
            id=pk,
            name=name,
            status=status,
            actions=tuple(
                (action.value, ORG_ACTION_LABELS[action])
                for action in OrgAction
                if may_change and status in ORG_FROM_STATUS[action]
            ),
        )
        for pk, name, status in found[:limit]
    )
    return OrganizationList(
        rows=rows,
        truncated=len(found) > limit,
        may_create=can(actor, "RZ-03"),
        may_list_operator_users=can(actor, "RZ-09"),
        may_assign_erp_number=can(actor, "RZ-05"),
        may_import_erp=can(actor, "RZ-33"),
        may_invite_bulk=can(actor, "RZ-17"),
    )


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
        company_name=operator_data().company_name,
    )


@dataclass(frozen=True, slots=True)
class OperatorData:
    """{company_name}, contact and privacy link of 03 6.0; before E1 only the org name."""

    company_name: str
    contact_label: str = ""
    contact_email: str = ""
    privacy_url: str = ""


def operator_data() -> OperatorData:
    """Public operator data (02 FL-15; K1, readable without context; Plan P05 D2 placeholder
    replaced in P06a); the name of the operator organization until the first configuration."""
    public = OperatorPublic.objects.values_list(
        "company_name", "contact_label", "contact_email", "privacy_url"
    ).first()
    if public is not None:
        return OperatorData(public[0], public[1], public[2], public[3] or "")
    name = (
        Organization.objects.filter(kind=OrgKind.OPERATOR.value)
        .values_list("name", flat=True)
        .first()
    )
    return OperatorData(str(name or ""))


def setup_complete() -> bool:
    """SETUP (02): the setup time of the operator organization is set; shared by the invite
    service and the pages."""
    return Organization.objects.filter(
        kind=OrgKind.OPERATOR.value, setup_completed_at__isnull=False
    ).exists()


def system_operator_actor() -> Actor | None:
    """Context of the commands of 06 11.10 (system, 02 IS-19): the first operator_admin of the
    operator organization, as bootstrap_operator acts (Plan P03 D10); None before bootstrap."""
    admin = (
        User.objects.filter(org__kind=OrgKind.OPERATOR.value, role=Role.OPERATOR_ADMIN.value)
        .exclude(status="removed")
        .order_by("created_at", "pk")
        .values_list("pk", "org_id")
        .first()
    )
    if admin is None:
        return None
    return Actor(
        user_id=admin[0], org_id=admin[1], org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN
    )


def active_user(user_id: uuid.UUID) -> User | None:
    """The user if he and his organization are active; None for every other case alike."""
    return (
        User.objects.select_related("org")
        .filter(pk=user_id, status="active", org__status="active")
        .first()
    )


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
    user = active_user(user_id)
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


ONE_OPERATOR_ADMIN: Final = (
    "Nur ein aktiver Administrator. Laden Sie eine zweite Person als Administrator ein, damit der"
    " Zugang nicht an einer Person hängt."
)
TWO_SUPPLIER_ADMINS: Final = (
    "Empfehlung: Mindestens zwei Personen mit Rolle Administrator, damit der Zugang Ihres"
    " Unternehmens nicht an einer Person hängt."
)


@dataclass(frozen=True)
class UserFields:
    """What FL-01 lets a role read of the users of an organization kind: the statuses, the
    activation time, the last login (operator users, operator_admin only) and how much of a lock
    shows ("full": origin and reason; "origin": reason only of a supplier lock, for an operator
    lock the sentence of 03 M.1; "none": nothing)."""

    statuses: frozenset[str]
    activated: bool
    last_login: bool
    lock: str


_ALL_BUT_REMOVED: Final = frozenset({"created", "invited", "active", "locked"})
USER_FIELDS: Final = {
    (Role.OPERATOR_ADMIN, OrgKind.OPERATOR): UserFields(_ALL_BUT_REMOVED, True, True, "full"),
    (Role.OPERATOR_ADMIN, OrgKind.SUPPLIER): UserFields(_ALL_BUT_REMOVED, True, False, "full"),
    (Role.OPERATOR_MEMBER, OrgKind.SUPPLIER): UserFields(_ALL_BUT_REMOVED, True, False, "none"),
    (Role.SUPPLIER_ADMIN, OrgKind.SUPPLIER): UserFields(_ALL_BUT_REMOVED, True, False, "origin"),
    (Role.SUPPLIER_MEMBER, OrgKind.SUPPLIER): UserFields(
        frozenset({"active", "locked"}), False, False, "none"
    ),
}


@dataclass(frozen=True)
class UserRow:
    user_id: uuid.UUID
    display_name: str
    email: str
    role: str
    status: str
    status_label: str
    lock: str
    activated_at: datetime | None
    last_login: datetime | None
    actions: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class UserList:
    org_id: uuid.UUID
    org_name: str
    org_kind: OrgKind
    rows: tuple[UserRow, ...]
    show_last_login: bool
    show_activated: bool
    hint: str
    status_route: str


@dataclass(frozen=True)
class StatusTarget:
    user_id: uuid.UUID
    org_id: uuid.UUID
    org_kind: OrgKind
    email: str
    display_name: str
    status: str
    status_label: str
    issued_open: int


def visible_user(actor: Actor, user_id: uuid.UUID) -> User:
    """The target of an action, read inside acting_as of the caller; a supplier actor sees only
    users of his own organization (ORG), everyone else is NotFound like an unknown id."""
    user = User.objects.select_related("org").filter(pk=user_id).first()
    if user is None or outside_own_org(actor, user.org_id):
        raise NotFound()
    return user


def outside_own_org(actor: Actor, org_id: uuid.UUID) -> bool:
    """ORG: a supplier actor reaches only his own organization; the operator reaches all."""
    return actor.org_kind is OrgKind.SUPPLIER and org_id != actor.org_id


def revocable_invitations(user: User, action: UserAction) -> list[tuple[Invitation, str]]:
    """The open invitations locking or removing the user revokes, with the reason: those he
    issued (02 3.2, RZ-108), and for removal his own (AK-494). Page and service read the same."""
    if action is UserAction.UNLOCK:
        return []
    issued = (
        Invitation.objects.select_related("org")
        .filter(status="open")
        .filter(Q(chain_issuer=user) | Q(chain_issuer__isnull=True, created_by=user))
    )
    found = [(item, "issuer_removed") for item in issued]
    if action is UserAction.REMOVE:
        own = Invitation.objects.select_related("org").filter(user=user, status="open")
        found += [(item, "manual") for item in own]
    return found


def _row_actions(actor: Actor, user: User, kind: OrgKind) -> tuple[tuple[str, str], ...]:
    """Actions shown in a row: the cell allows it, the status is a source status and the
    conditions NSELF and OWNLOCK, if the cell names them, hold (the service checks again)."""
    found: list[tuple[str, str]] = []
    for action in UserAction:
        decision = decide(actor, ROWS[(kind, action)])
        if not decision.allowed or user.status not in FROM_STATUS[action]:
            continue
        if "NSELF" in decision.conditions and is_self(actor, user.pk):
            continue
        if "OWNLOCK" in decision.conditions and operator_lock_binds(
            actor, user.status, user.locked_by_kind
        ):
            continue
        found.append((action.value, ACTION_LABELS[action]))
    return tuple(found)


def list_users(actor: Actor, org_id: uuid.UUID) -> UserList:
    """RZ-09 (operator users) and RZ-15 (supplier users) with the fields of FL-01 for the role
    and the organization kind (USER_FIELDS); never removed users."""
    with acting_as(actor):
        org = Organization.objects.filter(pk=org_id).first()
        if org is None or outside_own_org(actor, org.pk):
            raise NotFound()
        kind = OrgKind(org.kind)
        authorize(actor, "RZ-09" if kind is OrgKind.OPERATOR else "RZ-15")
        fields = USER_FIELDS[(actor.role, kind)]
        users = list(
            User.objects.select_related("org")
            .filter(org=org, status__in=fields.statuses)
            .order_by("email")
        )
    rows = tuple(
        UserRow(
            user_id=user.pk,
            display_name=user.display_name,
            email=user.email,
            role=ROLE_LABELS[user.role],
            status=user.status,
            status_label=USER_STATUS_LABELS[user.status],
            lock=_lock_text(user, fields.lock),
            activated_at=user.activated_at if fields.activated else None,
            last_login=user.last_login if fields.last_login else None,
            actions=_row_actions(actor, user, kind),
        )
        for user in users
    )
    return UserList(
        org_id=org.pk,
        org_name=org.name,
        org_kind=kind,
        rows=rows,
        show_last_login=fields.last_login,
        show_activated=fields.activated,
        hint=_admin_hint(kind, users),
        status_route=f"accounts:{actor.org_kind.value}-user-status",
    )


def _lock_text(user: User, shown: str) -> str:
    """The lock as FL-01 lets the role read it; a supplier sees no reason of an operator lock
    but the sentence of 03 M.1 (with the operator's name for company and contact, Plan P05 D2)."""
    if shown == "none" or user.status != "locked" or user.locked_by_kind is None:
        return ""
    if shown == "origin" and user.locked_by_kind == OrgKind.OPERATOR.value:
        company = operator_data().company_name
        return f"Gesperrt durch {company}. Wenden Sie sich an {company}."
    if user.lock_reason is None:
        return ""
    origin = LOCK_ORIGIN_LABELS[user.locked_by_kind]
    return f"durch {origin}: {LOCK_REASON_LABELS[user.lock_reason]}"


def _admin_hint(kind: OrgKind, users: list[User]) -> str:
    if kind is OrgKind.SUPPLIER:
        return TWO_SUPPLIER_ADMINS
    admins = [u for u in users if u.role == Role.OPERATOR_ADMIN.value and u.status == "active"]
    return ONE_OPERATOR_ADMIN if len(admins) == 1 else ""


def status_change_target(actor: Actor, user_id: uuid.UUID, action: UserAction) -> StatusTarget:
    """The confirmation page of M.1: the target and the number of open invitations it issued."""
    with acting_as(actor):
        user = visible_user(actor, user_id)
        kind = OrgKind(user.org.kind)
        authorize(actor, ROWS[(kind, action)])
        count = len(revocable_invitations(user, action))
    return StatusTarget(
        user_id=user.pk,
        org_id=user.org_id,
        org_kind=kind,
        email=user.email,
        display_name=user.display_name,
        status=user.status,
        status_label=USER_STATUS_LABELS[user.status],
        issued_open=count,
    )


@dataclass(frozen=True)
class OrgStatusTarget:
    org_id: uuid.UUID
    name: str
    status: str
    status_label: str
    open_invitations: int


def org_status_target(actor: Actor, org_id: uuid.UUID, action: OrgAction) -> OrgStatusTarget:
    """The confirmation page of M.2 with the number of open invitations deactivation revokes."""
    authorize(actor, "RZ-06")
    with acting_as(actor):
        org = Organization.objects.filter(pk=org_id, kind=OrgKind.SUPPLIER.value).first()
        if org is None:
            raise NotFound()
        count = Invitation.objects.filter(org=org, status="open").count()
    return OrgStatusTarget(
        org_id=org.pk,
        name=org.name,
        status=org.status,
        status_label=ORG_STATUS_LABELS[org.status],
        open_invitations=count if action is OrgAction.DEACTIVATE else 0,
    )
