"""Status actions of 03 M.1 (users) and M.2 (suppliers) as data: matrix row, allowed source
statuses (FROM), target status, and one helper per condition that selector and service share
(review P03 rule 4). Services, selectors and pages read the same tables."""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Final

from co2platform.platform.access import Actor, OrgKind, Role
from co2platform.platform.errors import NotFound


class UserAction(StrEnum):
    LOCK = "lock"
    UNLOCK = "unlock"
    REMOVE = "remove"

    @classmethod
    def parse(cls, value: str) -> UserAction:
        try:
            return cls(value)
        except ValueError as error:
            raise NotFound() from error


ROWS: Final = {
    (OrgKind.OPERATOR, UserAction.LOCK): "RZ-12",
    (OrgKind.OPERATOR, UserAction.UNLOCK): "RZ-13",
    (OrgKind.OPERATOR, UserAction.REMOVE): "RZ-14",
    (OrgKind.SUPPLIER, UserAction.LOCK): "RZ-19",
    (OrgKind.SUPPLIER, UserAction.UNLOCK): "RZ-20",
    (OrgKind.SUPPLIER, UserAction.REMOVE): "RZ-21",
}
FROM_STATUS: Final = {
    UserAction.LOCK: frozenset({"active"}),
    UserAction.UNLOCK: frozenset({"locked"}),
    UserAction.REMOVE: frozenset({"created", "invited", "active", "locked"}),
}
TO_STATUS: Final = {
    UserAction.LOCK: "locked",
    UserAction.UNLOCK: "active",
    UserAction.REMOVE: "removed",
}
ACTION_LABELS: Final = {
    UserAction.LOCK: "Sperren",
    UserAction.UNLOCK: "Entsperren",
    UserAction.REMOVE: "Entfernen",
}
ADMIN_ROLES: Final = {OrgKind.OPERATOR: Role.OPERATOR_ADMIN, OrgKind.SUPPLIER: Role.SUPPLIER_ADMIN}


def is_self(actor: Actor, user_id: uuid.UUID) -> bool:
    """NSELF: the actor's own account."""
    return user_id == actor.user_id


def operator_lock_binds(actor: Actor, status: str, locked_by_kind: str | None) -> bool:
    """OWNLOCK: a supplier does not lift or remove over a lock the operator set (02 3.2)."""
    return (
        actor.org_kind is OrgKind.SUPPLIER
        and status == "locked"
        and locked_by_kind == OrgKind.OPERATOR.value
    )


class OrgAction(StrEnum):
    DEACTIVATE = "deactivate"
    REACTIVATE = "reactivate"

    @classmethod
    def parse(cls, value: str) -> OrgAction:
        try:
            return cls(value)
        except ValueError as error:
            raise NotFound() from error


ORG_FROM_STATUS: Final = {
    OrgAction.DEACTIVATE: frozenset({"active"}),
    OrgAction.REACTIVATE: frozenset({"deactivated"}),
}
ORG_TO_STATUS: Final = {OrgAction.DEACTIVATE: "deactivated", OrgAction.REACTIVATE: "active"}
ORG_ACTION_LABELS: Final = {
    OrgAction.DEACTIVATE: "Deaktivieren",
    OrgAction.REACTIVATE: "Reaktivieren",
}
