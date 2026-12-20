"""Administration of 03 PR-M.1: lock, unlock and remove users (02 3.2, RZ-12 to RZ-14,
RZ-19 to RZ-21; RV-05 to RV-07, RV-12, RV-14).

Each action locks the row of the target's organization first (RV-14), checks the status the
page showed (GR-06 Stufe S) and the conditions of the cell in the order NSELF, LAST, OWNLOCK
(AK-360), writes conditionally, revokes the open invitations the target issued (issuer_removed),
ends the target's sessions and writes the audit rows in the same transaction.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Final

from django.db.models import Q

from co2platform.accounts.labels import LOCK_REASON_LABELS, USER_STATUS_LABELS
from co2platform.accounts.models import Invitation, Organization, User
from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import operator_company_name, visible_user
from co2platform.accounts.sessions import end_sessions
from co2platform.accounts.user_actions import (
    ADMIN_ROLES,
    FROM_STATUS,
    ROWS,
    TO_STATUS,
    UserAction,
    is_self,
    operator_lock_binds,
)
from co2platform.audit import api as audit
from co2platform.platform.access import Actor, OrgKind, acting_as
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.platform.locks import lock_rows

TEXTS: Final = {
    "E_SELF_ACTION": "Sie können sich nicht selbst sperren.",
    "E_LAST_ADMIN": (
        "Sie sind der letzte Administrator Ihrer Organisation. Ernennen Sie zuerst eine weitere"
        " Person zum Administrator."
    ),
    "E_LAST_OPERATOR_ADMIN": (
        "Die Plattform braucht mindestens einen aktiven Betreiber-Administrator."
    ),
    "E_LOCK_ORIGIN": "Dieser Zugang wurde von {company} gesperrt. Wenden Sie sich an {company}.",
    "E_STATUS_CHANGED": (
        "Der Status hat sich inzwischen geändert ({old} → {new}). Laden Sie die Seite neu."
    ),
    "E_STATUS_NOT_ALLOWED": (
        "Diese Aktion ist im Status \u201a{status}' nicht möglich. Laden Sie die Seite neu."
    ),
    "VAL_REQUIRED": "Wählen Sie bei \u201aGrund' einen Eintrag.",
}
AUDIT_ACTIONS: Final = {
    UserAction.LOCK: "user.locked",
    UserAction.UNLOCK: "user.unlocked",
    UserAction.REMOVE: "user.removed",
}


@dataclass(frozen=True)
class StatusChangeResult:
    email: str
    status: str
    revoked_invitations: int


def status_conflict(current: str, seen: str, allowed: frozenset[str]) -> Conflict | None:
    """GR-06 Stufe S: not allowed from the stored status (without arrow, AK-359, AK-492), or
    changed since the page was loaded (with arrow, AK-059)."""
    if current not in allowed:
        text = TEXTS["E_STATUS_NOT_ALLOWED"].format(status=USER_STATUS_LABELS[current])
        return Conflict("E_STATUS_CHANGED", text=text)
    if current != seen:
        old = USER_STATUS_LABELS.get(seen, seen)
        text = TEXTS["E_STATUS_CHANGED"].format(old=old, new=USER_STATUS_LABELS[current])
        return Conflict("E_STATUS_CHANGED", text=text)
    return None


def _check_conditions(
    actor: Actor, target: User, action: UserAction, conditions: tuple[str, ...]
) -> None:
    """NSELF before LAST before OWNLOCK (03 4.4, AK-360)."""
    kind = OrgKind(target.org.kind)
    if "NSELF" in conditions and is_self(actor, target.pk):
        raise Conflict("E_SELF_ACTION", text=TEXTS["E_SELF_ACTION"])
    admin = ADMIN_ROLES[kind].value
    if (
        "LAST" in conditions
        and action is not UserAction.UNLOCK
        and target.role == admin
        and target.status == "active"
    ):
        others = User.objects.filter(org_id=target.org_id, role=admin, status="active")
        if not others.exclude(pk=target.pk).exists():
            code = "E_LAST_OPERATOR_ADMIN" if kind is OrgKind.OPERATOR else "E_LAST_ADMIN"
            raise Conflict(code, text=TEXTS[code])
    if "OWNLOCK" in conditions and operator_lock_binds(actor, target.status, target.locked_by_kind):
        text = TEXTS["E_LOCK_ORIGIN"].format(company=operator_company_name())
        raise Conflict("E_LOCK_ORIGIN", text=text)


def _supplier_org(invitation: Invitation) -> uuid.UUID | None:
    return invitation.org_id if invitation.org.kind == OrgKind.SUPPLIER.value else None


def _revoke(invitations: list[Invitation], reason: str) -> list[Invitation]:
    ids = [invitation.pk for invitation in invitations]
    Invitation.objects.filter(pk__in=ids, status="open").update(
        status="revoked", revoke_reason=reason
    )
    return invitations


def _revoke_for(target: User, action: UserAction) -> list[tuple[Invitation, str]]:
    """Locking and removing revoke the open invitations the target issued (02 3.2, RZ-108);
    removing an invited user also revokes his own open invitation (AK-494)."""
    if action is UserAction.UNLOCK:
        return []
    issued = (
        Invitation.objects.select_related("org")
        .filter(status="open")
        .filter(Q(chain_issuer=target) | Q(chain_issuer__isnull=True, created_by=target))
    )
    revoked = [(item, "issuer_removed") for item in _revoke(list(issued), "issuer_removed")]
    if action is UserAction.REMOVE:
        own = Invitation.objects.select_related("org").filter(user=target, status="open")
        revoked += [(item, "manual") for item in _revoke(list(own), "manual")]
    return revoked


def change_user_status(
    actor: Actor,
    user_id: uuid.UUID,
    action: UserAction,
    *,
    seen_status: str,
    reason: str = "",
) -> StatusChangeResult:
    with acting_as(actor):
        target = visible_user(actor, user_id)
        kind = OrgKind(target.org.kind)
        conditions = authorize(actor, ROWS[(kind, action)]).conditions
        if action is UserAction.LOCK and reason not in LOCK_REASON_LABELS:
            raise ValidationFailed({"reason": TEXTS["VAL_REQUIRED"]})
        lock_rows(Organization.objects.filter(pk=target.org_id), no_key=True)
        target = User.objects.select_related("org").get(pk=target.pk)
        refusal = status_conflict(target.status, seen_status, FROM_STATUS[action])
        if refusal is not None:
            raise refusal
        _check_conditions(actor, target, action, conditions)
        new_status = TO_STATUS[action]
        locked = action is UserAction.LOCK
        changed = User.objects.filter(pk=target.pk, status=target.status).update(
            status=new_status,
            locked_by_kind=actor.org_kind.value if locked else None,
            lock_reason=reason if locked else None,
        )
        if changed != 1:
            raise Conflict("E_STATUS_CHANGED")
        revoked = _revoke_for(target, action)
        if action is not UserAction.UNLOCK:
            end_sessions([target.pk])
        supplier_org_id = target.org_id if kind is OrgKind.SUPPLIER else None
        new: dict[str, str | int | None] = {"status": new_status}
        if locked:
            new |= {"locked_by_kind": actor.org_kind.value, "lock_reason": reason}
        if action is not UserAction.UNLOCK:
            new["revoked_invitations"] = len(revoked)
        audit.record(
            action=AUDIT_ACTIONS[action],
            object_type="user",
            object_id=target.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            supplier_org_id=supplier_org_id,
            old={"status": target.status},
            new=new,
        )
        for invitation, why in revoked:
            audit.record(
                action="invitation.revoked",
                object_type="invitation",
                object_id=invitation.pk,
                actor_user_id=actor.user_id,
                actor_org_id=actor.org_id,
                supplier_org_id=_supplier_org(invitation),
                new={"reason": why},
            )
    return StatusChangeResult(
        email=target.email, status=new_status, revoked_invitations=len(revoked)
    )
