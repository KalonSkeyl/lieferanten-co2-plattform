"""Probe tables of 06 13.6 Nr. 8 for the mini run (P02 D5); never in the production schema."""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone

from co2platform.accounts.models import Organization


class ProbeParent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    label = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001
    recorded_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = "probe"
        db_table = "probe_parent"
        constraints = (
            models.UniqueConstraint(fields=["supplier_org", "id"], name="probe_parent_org_id_uniq"),
            models.UniqueConstraint(
                fields=["supplier_org", "label"],
                nulls_distinct=False,
                name="probe_parent_org_label_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"probe parent {self.id}"


class ProbeRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    parent = models.ForeignKey(
        ProbeParent,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    label = models.CharField(max_length=40, default="")
    recorded_at = models.DateTimeField(default=timezone.now)
    lock_anchor = models.BooleanField(default=False)

    class Meta:
        app_label = "probe"
        db_table = "probe_record"

    def __str__(self) -> str:
        return f"probe record {self.id}"
