"""Tables of the runs module (04 3.8): run head, run events, run copy and the result per product
(Plan P09a D1); results per position, hotspots, the Scope 3 result and the supplier ranking
(Plan P09b D1). Operator tables (RLS K2, 02 IS-12), append only (co2p_40)."""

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


class PositionResult(models.Model):
    """Result per position of a product run or per part of a Scope 3 run (05 12.1 Nr. 3), with
    the comparison values of 05 6.5; columns the core does not give stay empty (Plan P09b D3)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    seq = models.IntegerField()
    path = models.CharField(max_length=400, blank=True)
    part = models.ForeignKey("erp.Part", on_delete=models.PROTECT, related_name="+", db_index=False)
    part_version = models.IntegerField(null=True, blank=True)
    q_k = models.DecimalField(max_digits=27, decimal_places=9, null=True, blank=True)
    unit = models.CharField(max_length=3)
    w_p = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    m_k = models.DecimalField(max_digits=27, decimal_places=9, null=True, blank=True)
    supplier_org_id = models.UUIDField(null=True, blank=True)
    g = models.CharField(max_length=2, null=True, blank=True)  # noqa: DJ001
    boundary = models.CharField(max_length=27, null=True, blank=True)  # noqa: DJ001
    bom_position = models.ForeignKey(
        "erp.BomPosition",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    dataset = models.ForeignKey(
        "suppliers.Dataset",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    dataset_version = models.ForeignKey(
        "suppliers.DatasetVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    site_year_version = models.ForeignKey(
        "suppliers.SiteYearVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    variant = models.CharField(max_length=17, null=True, blank=True)  # noqa: DJ001
    data_origin = models.CharField(max_length=18)
    main_code = models.CharField(max_length=40)
    detail_codes = ArrayField(models.CharField(max_length=40), default=list)
    candidates = models.JSONField(default=list)
    components = models.JSONField(default=list)
    e_k = models.DecimalField(max_digits=30, decimal_places=6)
    f_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    a_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    a_prime_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    v_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    mass_effect_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    upstream_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    rest_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    am_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    am_factor_id = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    am_factor_version = models.IntegerField(null=True, blank=True)
    a_factor_id = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    a_factor_version = models.IntegerField(null=True, blank=True)
    processing_gap_k = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    supplier_exempted_percent = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    purchase_quantity = models.DecimalField(max_digits=16, decimal_places=6, null=True, blank=True)
    purchase_value_eur = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    details = models.JSONField(default=dict)

    class Meta:
        db_table = "runs_position_result"
        constraints = (
            models.UniqueConstraint(
                fields=["run", "seq"], name="runs_position_result_run_id_seq_uniq"
            ),
        )
        indexes = (
            models.Index(fields=["supplier_org_id", "run"], name="rpos_7c0a87aa_idx"),
            models.Index(fields=["dataset_version"], name="rpos_dataset_version_id_idx"),
            models.Index(fields=["run", "path"], name="rpos_run_id_path_idx"),
        )

    def __str__(self) -> str:
        return f"runs_position_result {self.id}"


class Hotspot(models.Model):
    """One group of a hotspot list of a run (05 8.7): the whole list per dimension, ranked."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    dimension = models.CharField(max_length=8)
    boundary = models.CharField(max_length=7)
    rank = models.IntegerField()
    group_key = models.CharField(max_length=420)
    e = models.DecimalField(max_digits=30, decimal_places=6)
    share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    cum = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    pareto80 = models.BooleanField(null=True, blank=True)

    class Meta:
        db_table = "runs_hotspot"
        constraints = (
            models.UniqueConstraint(
                fields=["run", "dimension", "rank"],
                name="runs_hotspot_run_id_dimension_rank_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"runs_hotspot {self.id}"


class Scope3Result(models.Model):
    """Result of a Scope 3 run (05 9, 12.1 Nr. 5): the figures with a column, the rest of the
    part `report` and the part `internal` without the ranking (04 runs_scope3_result)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    scope3_cat1_kg = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    subset_coverage_parts = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    subset_coverage_value = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    procurement_coverage = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    subset_complete = models.BooleanField(null=True, blank=True)
    v_total_eur = models.DecimalField(max_digits=19, decimal_places=2)
    sd_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    est_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    pds_percent = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    pds_sites_percent = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    dqr_technological = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_geographical = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_temporal = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    older_data_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    data_year_min = models.SmallIntegerField(null=True, blank=True)
    data_year_max = models.SmallIntegerField(null=True, blank=True)
    uncaptured_value_eur = models.DecimalField(max_digits=19, decimal_places=2)
    top_n_value_share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    top_n_value_share_total = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    top_n_complete = models.SmallIntegerField()
    value_share_supplier_data = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    value_share_supplier_data_total = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    report = models.JSONField()
    internal = models.JSONField()

    class Meta:
        db_table = "runs_scope3_result"
        constraints = (
            models.UniqueConstraint(fields=["run"], name="runs_scope3_result_run_id_uniq"),
        )

    def __str__(self) -> str:
        return f"runs_scope3_result {self.id}"


class SupplierRank(models.Model):
    """One supplier of the ranking by purchase value of a Scope 3 run (05 9.2, REQ-046)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    run = models.ForeignKey("Run", on_delete=models.PROTECT, related_name="+", db_index=False)
    rank = models.IntegerField()
    supplier_org_id = models.UUIDField()
    value_eur = models.DecimalField(max_digits=19, decimal_places=2)
    share_value = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    value_covered = models.DecimalField(max_digits=7, decimal_places=4)
    cum_share_value = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    supplier_data_status = models.CharField(max_length=8)
    parts_supplier_data = models.IntegerField()
    parts_total = models.IntegerField()

    class Meta:
        db_table = "runs_supplier_rank"
        constraints = (
            models.UniqueConstraint(
                fields=["run", "rank"], name="runs_supplier_rank_run_id_rank_uniq"
            ),
        )

    def __str__(self) -> str:
        return f"runs_supplier_rank {self.id}"
