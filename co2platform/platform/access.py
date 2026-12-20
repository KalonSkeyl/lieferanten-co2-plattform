"""Actor and the only way to the database context (06 7.4, 8.1)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum

from django.db import transaction

from co2platform.platform.db_context import (
    apply_transaction_limits,
    require_transaction,
    set_db_context,
)
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Forbidden


class OrgKind(StrEnum):
    OPERATOR = "operator"
    SUPPLIER = "supplier"


class Role(StrEnum):
    OPERATOR_ADMIN = "operator_admin"
    OPERATOR_MEMBER = "operator_member"
    SUPPLIER_ADMIN = "supplier_admin"
    SUPPLIER_MEMBER = "supplier_member"


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: uuid.UUID
    org_id: uuid.UUID
    org_kind: OrgKind
    role: Role

    def __post_init__(self) -> None:
        # The policies trust app.org_kind and app.role together: an operator kind with a
        # supplier role would see every tenant.
        if not self.role.value.startswith(f"{self.org_kind.value}_"):
            raise ValueError(f"role {self.role} does not belong to org kind {self.org_kind}")


current_actor: ContextVar[Actor | None] = ContextVar("current_actor", default=None)


@contextmanager
def _bind_actor(actor: Actor) -> Iterator[Actor]:
    """Bind the actor to the running transaction; the variable is reset in any case.

    Private: it resets only the variable, not app.*; acting_as sets the outer context again.
    """
    require_transaction()
    token = current_actor.set(actor)
    try:
        set_db_context(actor)
        yield actor
    finally:
        current_actor.reset(token)


@contextmanager
def acting_as(actor: Actor) -> Iterator[Actor]:
    """Open a transaction or savepoint, apply the limits, bind the actor (06 8.1).

    On success the outer context is set again, because a released savepoint keeps its
    settings; on an exception the savepoint rollback cancels them.
    """
    outer = current_actor.get()
    with transaction.atomic(using=APP_ALIAS):
        apply_transaction_limits()
        with _bind_actor(actor):
            yield actor
        set_db_context(outer)


@contextmanager
def bind_request_actor(actor: Actor | None) -> Iterator[None]:
    """Bind the actor of a request to the ContextVar only (Q-57); no database access.

    The database context comes from acting_as alone. After an acting_as block the transaction
    keeps the context of this outer actor (acting_as restores it), which is the same tenant.
    """
    token = current_actor.set(actor)
    try:
        yield
    finally:
        current_actor.reset(token)


def require_actor() -> Actor:
    """The actor of the running request; the prefix gate has already refused anonymous users."""
    actor = current_actor.get()
    if actor is None:
        raise Forbidden()
    return actor
