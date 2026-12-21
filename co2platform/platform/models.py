"""Import staging of 06 10.4 (04 platform_staged_upload); only platform.staging uses it."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class StagedUpload(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    kind = models.CharField(max_length=24)
    supplier_org = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    size = models.IntegerField()
    sha256 = models.BinaryField()
    content = models.BinaryField()

    class Meta:
        db_table = "platform_staged_upload"
        indexes = (
            models.Index(fields=["created_by", "kind"], name="upl_created_by_id_kind_idx"),
            models.Index(fields=["expires_at"], name="upl_expires_at_idx"),
        )

    def __str__(self) -> str:
        return f"{self.kind} {self.id}"
