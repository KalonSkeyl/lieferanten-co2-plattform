"""Audit log of package 0 (04 3.3): append-only, RLS class K12."""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    occurred_at = models.DateTimeField(default=timezone.now)
    actor_kind = models.CharField(max_length=6)
    actor_user_id = models.UUIDField(null=True, blank=True)
    actor_org_id = models.UUIDField(null=True, blank=True)
    supplier_org_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=64)
    object_id = models.UUIDField(null=True, blank=True)
    old = models.JSONField(null=True, blank=True)
    new = models.JSONField(null=True, blank=True)
    correlation_id = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001

    class Meta:
        db_table = "audit_event"
        indexes = (
            models.Index(fields=["supplier_org_id", "occurred_at"], name="aud_a6c7b361_idx"),
            models.Index(fields=["occurred_at"], name="aud_occurred_at_idx"),
            models.Index(fields=["object_type", "object_id"], name="aud_object_type_object_id_idx"),
        )

    def __str__(self) -> str:
        return f"{self.action} on {self.object_type}"
