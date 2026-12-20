"""Write access to the audit log (04 3.3). Callers are inside acting_as; the policy p_ins checks
the context. old and new carry no personal data (02 AU catalog)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping

from co2platform.audit.models import AuditEvent
from co2platform.platform.db_context import require_transaction
from co2platform.platform.logging import correlation_id

type JsonValue = str | int | bool | None


def record(
    *,
    action: str,
    object_type: str,
    object_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    actor_org_id: uuid.UUID | None,
    supplier_org_id: uuid.UUID | None = None,
    old: Mapping[str, JsonValue] | None = None,
    new: Mapping[str, JsonValue] | None = None,
) -> None:
    """One audit row; without actor_user_id the actor is the system (CHECK aud_88557a72)."""
    require_transaction()
    AuditEvent.objects.create(
        actor_kind="system" if actor_user_id is None else "user",
        actor_user_id=actor_user_id,
        actor_org_id=actor_org_id,
        supplier_org_id=supplier_org_id,
        action=action,
        object_type=object_type,
        object_id=object_id,
        old=None if old is None else dict(old),
        new=None if new is None else dict(new),
        correlation_id=correlation_id.get() or None,
    )
