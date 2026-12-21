"""Import staging of 06 10.4: the only access to platform_staged_upload (import-linter).

RLS (K11) shows a caller only its own uploads; operator imports have no supplier organization.
Expiry is decided on access with database time (02 NEXP); stage() deletes the caller's expired
uploads first, so no raw file outlives its preview by more than one upload (Plan P06b D11).
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from django.db.models import BooleanField, Case, Q, Value, When
from django.db.models.functions import Now

from co2platform.platform import limits
from co2platform.platform.db_context import require_transaction
from co2platform.platform.models import StagedUpload


@dataclass(frozen=True, slots=True)
class Staged:
    id: uuid.UUID
    kind: str
    content: bytes
    sha256: bytes
    expired: bool


def sha256(content: bytes) -> bytes:
    return hashlib.sha256(content).digest()


def stage(
    kind: str, content: bytes, *, created_by_id: uuid.UUID, supplier_org_id: uuid.UUID | None = None
) -> uuid.UUID:
    """Store the checked file for IMPORT_PREVIEW_TTL, measured from database time; the caller's
    expired uploads go first (RLS limits the delete to them)."""
    require_transaction()
    StagedUpload.objects.filter(expires_at__lte=Now()).delete()
    upload = StagedUpload.objects.create(
        kind=kind,
        supplier_org_id=supplier_org_id,
        created_by_id=created_by_id,
        expires_at=Now() + Value(limits.IMPORT_PREVIEW_TTL),
        size=len(content),
        sha256=sha256(content),
        content=content,
    )
    return upload.pk


def load(upload_id: uuid.UUID | None, kind: str) -> Staged | None:
    """The caller's upload of this kind, or None when it is gone or not visible (OWNSTG)."""
    if upload_id is None:
        return None
    row = (
        StagedUpload.objects.filter(pk=upload_id, kind=kind)
        .annotate(
            expired=Case(
                When(Q(expires_at__lte=Now()), then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            )
        )
        .values_list("id", "kind", "content", "sha256", "expired")
        .first()
    )
    if row is None:
        return None
    return Staged(row[0], row[1], bytes(row[2]), bytes(row[3]), bool(row[4]))


def discard(upload_id: uuid.UUID | None) -> None:
    """Delete after apply, discard or expiry (06 10.6: no lasting raw file)."""
    if upload_id is not None:
        StagedUpload.objects.filter(pk=upload_id).delete()
