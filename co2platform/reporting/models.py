"""Tables of the reporting module (04 3.9): the protocol of the report exports (Plan P10a) and
the PACT exports (Plan P10b). An
operator table (RLS K2, 02 IS-12), append only through the rights SELECT and INSERT (the trigger
co2p_40 covers only runs_* and audit_event); the file is not stored, it is generated again from
the run (04 3.9, 05 13.7)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.utils import timezone


class ReportExport(models.Model):
    """One report export of a Scope 3 run (OB-27, REQ-044; audit export.created, AU-48)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("runs.Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    format = models.CharField(max_length=8)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "reporting_report_export"
        indexes = (models.Index(fields=["run"], name="rexp_run_id_idx"),)

    def __str__(self) -> str:
        return f"reporting_report_export {self.id}"


class PactExport(models.Model):
    """One PACT export of a product run (04 reporting_pact_export, 06 10.6): the PACT id of 05
    13.2 as key (UUID v4), the configuration version at the cutoff, the checksum of the file and
    the predecessors oldest first. A later export naming this id makes it Deprecated (05 13.7).
    Without erp_product_detail the column product_detail_id is left out (Plan P10b D7)."""

    export_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey("runs.Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    product = models.ForeignKey(
        "erp.Product", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    configuration = models.ForeignKey(
        "accounts.Configuration", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    file_sha256 = models.CharField(max_length=64)
    preceding_export_ids = ArrayField(models.UUIDField(), default=list)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )

    class Meta:
        db_table = "reporting_pact_export"
        constraints = (
            models.UniqueConstraint(
                fields=["run", "product"], name="reporting_pact_export_run_id_product_id_uniq"
            ),
        )
        indexes = (
            models.Index(fields=["product", "-created_at"], name="pact_product_id_created_at_idx"),
            GinIndex(fields=["preceding_export_ids"], name="pact_preceding_export_ids_idx"),
        )

    def __str__(self) -> str:
        return f"pact_export {self.export_id}"
