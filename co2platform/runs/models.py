"""Tables of the runs module that P09a builds (04 3.8, Plan P09a D1): run head, run events, run
copy and the result per product. Operator tables (RLS K2, 02 IS-12), append only (co2p_40)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Run(models.Model):
    """Run head with parameters and cutoff, stored before the calculation (05 10.4, 12.1 Nr. 1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run_type = models.CharField(max_length=7)
    product = models.ForeignKey(
        "erp.Product",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    # The batch table comes with "Alle berechnen" (Plan P09a D2); until then no foreign key.
    batch_id = models.UUIDField(null=True, blank=True)
    run_year = models.SmallIntegerField()
    factor_set_version = models.ForeignKey(
        "factors.FactorSetVersion", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    hotspot_n = models.SmallIntegerField()
    top_supplier_n = models.SmallIntegerField()
    time_budget_s = models.IntegerField()
    engine_spec_version = models.CharField(max_length=20)
    cutoff = models.DateTimeField(default=timezone.now)
    predecessor_run = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "runs_run"
        constraints = (
            models.UniqueConstraint(
                fields=["batch_id", "product"],
                name="runs_run_batch_product",
                condition=Q(batch_id__isnull=False),
                nulls_distinct=False,
            ),
        )
        indexes = (
            models.Index(fields=["product", "-created_at"], name="run_product_id_created_at_idx"),
            models.Index(fields=["run_type", "-created_at"], name="run_run_type_created_at_idx"),
        )

    def __str__(self) -> str:
        return f"runs_run {self.id}"


class RunEvent(models.Model):
    """Event started, completed or aborted of a run; at most one end event (05 10.4)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    kind = models.CharField(max_length=9)
    occurred_at = models.DateTimeField(default=timezone.now)
    code = models.CharField(max_length=32, null=True, blank=True)  # noqa: DJ001
    checkpoint = models.CharField(max_length=420, null=True, blank=True)  # noqa: DJ001
    detail = models.CharField(max_length=400, null=True, blank=True)  # noqa: DJ001

    class Meta:
        db_table = "runs_run_event"
        constraints = (
            models.UniqueConstraint(fields=["run", "kind"], name="runs_run_event_run_id_kind_uniq"),
            models.UniqueConstraint(
                fields=["run"], name="runs_run_event_one_end", condition=~Q(kind="started")
            ),
        )
        indexes = (
            models.Index(
                fields=["occurred_at"], name="rev_123f9206_idx", condition=Q(kind="completed")
            ),
        )

    def __str__(self) -> str:
        return f"runs_run_event {self.id}"


class RunSnapshot(models.Model):
    """The run copy of a completed run: every input of the calculation as one document (05 12.1
    Nr. 2), with the versions whose content it holds (04 4.5)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    content = models.JSONField()
    config = models.JSONField()
    dataset_version_ids = ArrayField(models.UUIDField(), default=list)
    site_year_version_ids = ArrayField(models.UUIDField(), default=list)

    class Meta:
        db_table = "runs_run_snapshot"
        constraints = (
            models.UniqueConstraint(fields=["run"], name="runs_run_snapshot_run_id_uniq"),
        )
        indexes = (
            GinIndex(fields=["dataset_version_ids"], name="rsnp_dataset_version_ids_idx"),
            GinIndex(fields=["site_year_version_ids"], name="rsnp_site_year_version_ids_idx"),
        )

    def __str__(self) -> str:
        return f"runs_run_snapshot {self.id}"


class ProductResult(models.Model):
    """Result of a product run (05 12.1 Nr. 4); not_calculable keeps only status, codes, path."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    product = models.ForeignKey(
        "erp.Product", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    pcf = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    pcf_supplier_pcf = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    pcf_supplier_site = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    pcf_supplier_inputs = models.DecimalField(
        max_digits=30, decimal_places=6, null=True, blank=True
    )
    pcf_suppliers = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    pcf_line_fallback = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    pcf_estimated = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    pcf_additional = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    status = models.CharField(max_length=14)
    label = models.CharField(max_length=60, null=True, blank=True)  # noqa: DJ001
    main_codes = ArrayField(models.CharField(max_length=40), default=list)
    detail = models.CharField(max_length=400, null=True, blank=True)  # noqa: DJ001
    uses_average_positions = models.BooleanField(null=True, blank=True)
    uses_secondary_factors = models.BooleanField(null=True, blank=True)
    pds_percent = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    pds_sites_percent = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    sd_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    est_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    add_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    dqr_technological = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_geographical = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_temporal = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_unrated_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    gwp_unknown_share = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    coverage_positions = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    coverage_mass = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    product_mass = models.DecimalField(max_digits=27, decimal_places=9, null=True, blank=True)
    processing_gap_kg = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    processing_gap_share = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    supplier_exempted_share = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    metrics = models.JSONField(default=dict)
    additional_components = models.JSONField(default=list)

    class Meta:
        db_table = "runs_product_result"
        constraints = (
            models.UniqueConstraint(fields=["run"], name="runs_product_result_run_id_uniq"),
        )
        indexes = (models.Index(fields=["product", "-run"], name="rprd_product_id_run_id_idx"),)

    def __str__(self) -> str:
        return f"runs_product_result {self.id}"
