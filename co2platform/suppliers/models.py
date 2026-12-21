"""Tables of the suppliers module that P07a builds (04 3.7, Plan P07a D4): data requests with
items, datasets with drafts, versions, lines and revocations, site years with versions; P07b adds
the import log of the supplier CSV, P08 the review decision and the comment. RLS K4 to K9 (02
IS-04 to IS-08, IS-10); composite keys to the tenant column come from same_org_fk (04 4.4)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.utils import timezone


class DataRequest(models.Model):
    """A request to one supplier for one data year (03 C.3, 4.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    data_year = models.SmallIntegerField()
    due_date = models.DateField()
    status = models.CharField(max_length=9, default="open")
    message = models.CharField(max_length=2000, default="")
    cancel_reason = models.CharField(max_length=500, null=True, blank=True)  # noqa: DJ001
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_data_request"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"], name="suppliers_data_request_supplier_org_id_id_uniq"
            ),
            models.UniqueConstraint(
                fields=["id", "data_year"], name="suppliers_data_request_id_data_year_uniq"
            ),
            models.UniqueConstraint(
                fields=["supplier_org", "data_year"],
                name="suppliers_data_request_open",
                condition=Q(status="open"),
            ),
        )
        indexes = (models.Index(fields=["data_year", "status"], name="req_data_year_status_idx"),)

    def __str__(self) -> str:
        return f"suppliers_data_request {self.id}"


class DataRequestItem(models.Model):
    """One part of a request with the copy of the part the supplier sees (02 OB-11)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    data_request = models.ForeignKey(
        "DataRequest", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    item_ref = models.CharField(max_length=8)
    data_year = models.SmallIntegerField()
    part = models.ForeignKey("erp.Part", on_delete=models.PROTECT, related_name="+", db_index=False)
    part_no = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    base_unit = models.CharField(max_length=3)
    kg_per_base_unit = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    material = models.ForeignKey(
        "factors.Material",
        to_field="material_key",
        db_column="material_key",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    supplier_part_no = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001
    item_units_hint = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    supplied_parts = models.JSONField(default=list)
    prefill_source_version = models.ForeignKey(
        "DatasetVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    draft_open = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_reason = models.CharField(max_length=21, null=True, blank=True)  # noqa: DJ001
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_data_request_item"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"],
                name="suppliers_data_request_item_supplier_org_id_id_uniq",
            ),
            models.UniqueConstraint(
                fields=["data_request", "item_ref"],
                name="suppliers_data_request_item_data_request_id_item_ref_uniq",
            ),
            models.UniqueConstraint(
                fields=["supplier_org", "part", "data_year"],
                name="suppliers_data_request_item_psup",
                condition=Q(cancelled_at__isnull=True),
            ),
        )
        indexes = (
            models.Index(fields=["supplier_org", "data_request"], name="reqi_571f7a4c_idx"),
            models.Index(fields=["part"], name="reqi_part_id_idx"),
            models.Index(fields=["prefill_source_version"], name="reqi_56a758e8_idx"),
        )

    def __str__(self) -> str:
        return f"suppliers_data_request_item {self.id}"


class DatasetDraft(models.Model):
    """The draft of one item as one document with raw values (02 IS-04, SR-02)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    data_request_item = models.ForeignKey(
        "DataRequestItem", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    dataset = models.ForeignKey(
        "Dataset", on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    entry_path = models.CharField(max_length=16, null=True, blank=True)  # noqa: DJ001
    current_step = models.SmallIntegerField(default=1)
    content = models.JSONField(default=dict)
    lock_version = models.IntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )

    class Meta:
        db_table = "suppliers_dataset_draft"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "data_request_item"],
                name="suppliers_dataset_draft_7e87759a_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"suppliers_dataset_draft {self.id}"


class Dataset(models.Model):
    """Dataset per part, supplier, data year and variant (05 2.6)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    part = models.ForeignKey("erp.Part", on_delete=models.PROTECT, related_name="+", db_index=False)
    data_year = models.SmallIntegerField()
    variant = models.CharField(max_length=17)
    first_submitted_at = models.DateTimeField(null=True, blank=True)
    lock_anchor = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_dataset"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"], name="suppliers_dataset_supplier_org_id_id_uniq"
            ),
            models.UniqueConstraint(
                fields=["part", "supplier_org", "data_year", "variant"],
                name="suppliers_dataset_5f05602e_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"suppliers_dataset {self.id}"


class DatasetRevocation(models.Model):
    """Revocation of a dataset, append only (05 2.6)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    dataset = models.ForeignKey(
        "Dataset", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    revoked_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=4000)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )

    class Meta:
        db_table = "suppliers_dataset_revocation"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"],
                name="suppliers_dataset_revocation_supplier_org_id_id_uniq",
            ),
        )
        indexes = (
            models.Index(fields=["dataset", "revoked_at"], name="dsr_dataset_id_revoked_at_idx"),
            models.Index(fields=["supplier_org"], name="dsr_supplier_org_id_idx"),
        )

    def __str__(self) -> str:
        return f"suppliers_dataset_revocation {self.id}"


class DatasetVersion(models.Model):
    """Submitted, immutable version of a dataset with review stamps (05 2.6)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    dataset = models.ForeignKey(
        "Dataset", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    data_request_item = models.ForeignKey(
        "DataRequestItem", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    changes_requested_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    retracted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    line_count = models.SmallIntegerField()
    evidence_count = models.SmallIntegerField()
    derivation_count = models.SmallIntegerField()
    supplier_comment = models.CharField(max_length=2000, null=True, blank=True)  # noqa: DJ001
    carried_over_from_version = models.IntegerField(null=True, blank=True)
    unit = models.CharField(max_length=3)
    reference_period_end = models.DateField()
    entry_path = models.CharField(max_length=16)
    pcf_per_declared_unit = models.DecimalField(
        max_digits=13, decimal_places=6, null=True, blank=True
    )
    declared_unit = models.CharField(max_length=3, null=True, blank=True)  # noqa: DJ001
    boundary_confirmed = models.BooleanField(null=True, blank=True)
    pcf_origin = models.CharField(max_length=14, null=True, blank=True)  # noqa: DJ001
    reported_pds = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    reported_dqr_technological = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    reported_dqr_geographical = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    reported_dqr_temporal = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    gwp_basis = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    supplier_exempted_percent = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    customer_supplied_included = models.BooleanField(null=True, blank=True)
    customer_part_ids = ArrayField(models.CharField(max_length=40), null=True, blank=True)
    pcf_standard = models.CharField(max_length=20, null=True, blank=True)  # noqa: DJ001
    pcf_source_short_name = models.CharField(max_length=30, null=True, blank=True)  # noqa: DJ001
    pcf_source_manufacturer = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    pcf_source = models.CharField(max_length=300, null=True, blank=True)  # noqa: DJ001
    trading_goods_confirmed = models.BooleanField(default=False)
    site_year_version = models.ForeignKey(
        "SiteYearVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    part_output = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    units_per_year = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    scope1 = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    scope1_other = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    scope1_basis = models.CharField(max_length=18, null=True, blank=True)  # noqa: DJ001
    s2_location = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    market_coverage_percent = models.DecimalField(max_digits=7, decimal_places=4, default=0)
    s2_market = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    s2_rest = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    s2_rest_basis = models.CharField(max_length=12, null=True, blank=True)  # noqa: DJ001
    energy_upstream = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    energy_upstream_complete = models.BooleanField(null=True, blank=True)
    grid_geo = models.SmallIntegerField(null=True, blank=True)
    upstream_geo = models.SmallIntegerField(null=True, blank=True)
    gwp_s1 = ArrayField(models.CharField(max_length=7), null=True, blank=True)
    gwp_s1_other = ArrayField(models.CharField(max_length=7), null=True, blank=True)
    gwp_s2_market = ArrayField(models.CharField(max_length=7), null=True, blank=True)
    gwp_s2_rest = ArrayField(models.CharField(max_length=7), null=True, blank=True)
    gwp_energy_upstream = ArrayField(models.CharField(max_length=7), null=True, blank=True)

    class Meta:
        db_table = "suppliers_dataset_version"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"],
                name="suppliers_dataset_version_supplier_org_id_id_uniq",
            ),
            models.UniqueConstraint(
                fields=["dataset", "version"],
                name="suppliers_dataset_version_dataset_id_version_uniq",
            ),
        )
        indexes = (
            models.Index(fields=["supplier_org", "data_request_item"], name="dsv_e18323bf_idx"),
            models.Index(
                fields=["submitted_at"],
                name="dsv_cec6bfe6_idx",
                condition=Q(
                    changes_requested_at__isnull=True,
                    approved_at__isnull=True,
                    retracted_at__isnull=True,
                ),
            ),
        )

    def __str__(self) -> str:
        return f"suppliers_dataset_version {self.id}"


class VersionLine(models.Model):
    """One line of the input list of a version (05 2.6.2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    dataset_version = models.ForeignKey(
        "DatasetVersion", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    line_no = models.SmallIntegerField()
    line_type = models.CharField(max_length=9)
    material = models.ForeignKey(
        "factors.Material",
        to_field="material_key",
        db_column="material_key",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    material_text = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    mass_kg_per_unit = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    origin_country = models.CharField(max_length=2, null=True, blank=True)  # noqa: DJ001
    customer_supplied = models.BooleanField(default=False)
    customer_part_id = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001
    component_name = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    component_manufacturer = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    component_article_no = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    component_source = models.CharField(max_length=300, null=True, blank=True)  # noqa: DJ001
    pieces_per_unit = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    upstream_pcf = models.DecimalField(max_digits=13, decimal_places=6, null=True, blank=True)
    upstream_pds = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    upstream_dqr_technological = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    upstream_dqr_geographical = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    upstream_dqr_temporal = models.DecimalField(
        max_digits=5, decimal_places=4, null=True, blank=True
    )
    upstream_gwp_basis = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    mass_kg_per_piece = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    prefill_unchanged = models.BooleanField(default=False)
    customer_supplied_disputed = models.BooleanField(default=False)

    class Meta:
        db_table = "suppliers_version_line"
        constraints = (
            models.UniqueConstraint(
                fields=["dataset_version", "line_no"],
                name="suppliers_version_line_dataset_version_id_line_no_uniq",
            ),
        )
        indexes = (models.Index(fields=["supplier_org"], name="vln_supplier_org_id_idx"),)

    def __str__(self) -> str:
        return f"suppliers_version_line {self.id}"


class SiteYear(models.Model):
    """Editable site year per owner, site and data year with raw values (05 2.7)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    site_id = models.CharField(max_length=60, default="Hauptstandort")
    data_year = models.SmallIntegerField()
    content = models.JSONField(default=dict)
    lock_version = models.IntegerField(default=0)
    updated_at = models.DateTimeField(default=timezone.now)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_site_year"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"], name="suppliers_site_year_supplier_org_id_id_uniq"
            ),
            models.UniqueConstraint(
                fields=["supplier_org", "site_id", "data_year"],
                name="suppliers_site_year_supplier_org_id_site_id_data_year_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"suppliers_site_year {self.id}"


class SiteYearVersion(models.Model):
    """Frozen version of a site year, append only (05 2.7, 02 SR-16)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    site_year = models.ForeignKey(
        "SiteYear", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    site_id = models.CharField(max_length=60)
    data_year = models.SmallIntegerField()
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    evidence_count = models.SmallIntegerField(default=0)
    country = models.CharField(max_length=2)
    reference_period_start = models.DateField()
    reference_period_end = models.DateField()
    input_mode = models.CharField(max_length=11)
    electricity_kwh = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    natural_gas_kwh_hs = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    heating_oil_l = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    diesel_l = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    lpg_l = models.DecimalField(max_digits=16, decimal_places=3, null=True, blank=True)
    other_direct_kgco2e = models.DecimalField(
        max_digits=19, decimal_places=6, null=True, blank=True
    )
    other_direct_gwp_basis = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    site_scope1 = models.DecimalField(max_digits=19, decimal_places=6)
    site_scope1_other = models.DecimalField(max_digits=19, decimal_places=6, default=0)
    site_s2_location = models.DecimalField(max_digits=19, decimal_places=6)
    site_s2_market = models.DecimalField(max_digits=19, decimal_places=6, default=0)
    site_s2_rest = models.DecimalField(max_digits=19, decimal_places=6, default=0)
    site_energy_upstream = models.DecimalField(max_digits=19, decimal_places=6, default=0)
    scope1_basis = models.CharField(max_length=18)
    gwp_basis = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    grid_factor_source_name = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    grid_factor_source_version = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    market_answer = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    market_coverage_percent = models.DecimalField(max_digits=7, decimal_places=4, default=0)
    market_factor = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    market_factor_gwp_basis = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    instrument_type = models.CharField(max_length=28, null=True, blank=True)  # noqa: DJ001
    criteria_confirmed = ArrayField(models.SmallIntegerField(), default=list)
    allocation_key = models.CharField(max_length=13)
    total_output = models.DecimalField(max_digits=19, decimal_places=6)
    scrap_allowance_percent = models.DecimalField(max_digits=4, decimal_places=1, default=0)
    energy_upstream_complete = models.BooleanField()
    s2_rest_basis = models.CharField(max_length=12, null=True, blank=True)  # noqa: DJ001
    factor_set_version = models.ForeignKey(
        "factors.FactorSetVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    engine_spec_version = models.CharField(max_length=20)
    factors_used = models.JSONField(default=list)
    intermediate_values = models.JSONField(default=dict)
    warnings = ArrayField(models.CharField(max_length=40), default=list)

    class Meta:
        db_table = "suppliers_site_year_version"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"],
                name="suppliers_site_year_version_supplier_org_id_id_uniq",
            ),
            models.UniqueConstraint(
                fields=["site_year", "version"],
                name="suppliers_site_year_version_site_year_id_version_uniq",
            ),
        )
        indexes = (models.Index(fields=["supplier_org", "data_year"], name="syv_6b05b57d_idx"),)

    def __str__(self) -> str:
        return f"suppliers_site_year_version {self.id}"


class ImportLog(models.Model):
    """One version per state of a supplier CSV import (03 4.6, 06 10.4); final states once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    import_id = models.UUIDField()
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    kind = models.CharField(max_length=24)
    state = models.CharField(max_length=20)
    staged_upload_id = models.UUIDField(null=True, blank=True)
    file_name = models.CharField(max_length=100)
    file_size = models.IntegerField()
    row_count = models.IntegerField(default=0)
    sha256 = models.BinaryField()
    fingerprint = models.BinaryField(null=True, blank=True)
    previous_applied_import_id = models.UUIDField(null=True, blank=True)
    counts = models.JSONField(default=dict)
    report = models.JSONField(default=list)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "suppliers_import_log"
        constraints = (
            models.UniqueConstraint(
                fields=["import_id", "version"], name="suppliers_import_log_import_id_version_uniq"
            ),
            models.UniqueConstraint(
                fields=["import_id"],
                condition=Q(
                    state__in=["applied", "applied_no_changes", "discarded", "expired", "invalid"]
                ),
                name="suppliers_import_log_final",
            ),
        )
        indexes = (
            models.Index(fields=["supplier_org", "kind", "-recorded_at"], name="simp_80711691_idx"),
        )

    def __str__(self) -> str:
        return f"{self.import_id} v{self.version} {self.state}"


class Comment(models.Model):
    """A comment, return reason or field comment on an item (03 E.13, G.4); P08 writes `return`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    data_request_item = models.ForeignKey(
        "DataRequestItem", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    dataset_version = models.ForeignKey(
        "DatasetVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    kind = models.CharField(max_length=10, default="comment")
    field_ref = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001
    line_no = models.SmallIntegerField(null=True, blank=True)
    text = models.CharField(max_length=4000)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_comment"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"], name="suppliers_comment_supplier_org_id_id_uniq"
            ),
        )
        indexes = (
            models.Index(
                fields=["supplier_org", "data_request_item", "created_at"],
                name="cmt_7e4b5c4f_idx",
            ),
        )

    def __str__(self) -> str:
        return f"suppliers_comment {self.id}"


class ReviewDecision(models.Model):
    """The decision on one version: approved, or changes_requested with its comment (03 G.3,
    G.4)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    dataset_version = models.ForeignKey(
        "DatasetVersion", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    decision = models.CharField(max_length=17)
    comment = models.ForeignKey(
        "Comment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_review_decision"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "id"],
                name="suppliers_review_decision_supplier_org_id_id_uniq",
            ),
            models.UniqueConstraint(
                fields=["dataset_version"],
                name="suppliers_review_decision_dataset_version_id_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"suppliers_review_decision {self.id}"


class AdditionalComponent(models.Model):
    """Identity of an additional component of a product (05 2.11; Plan P10b D2: only the single
    value of own manufacturing is entered so far)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    product = models.ForeignKey(
        "erp.Product", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    component_id = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "suppliers_additional_component"
        constraints = (
            models.UniqueConstraint(
                fields=["product", "component_id"],
                name="suppliers_additional_component_product_id_component_id_uniq",
            ),
        )

    def __str__(self) -> str:
        return self.component_id


class AdditionalComponentVersion(models.Model):
    """Content of an additional component per version, append only (05 2.11, 04 pattern 4.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    additional_component = models.ForeignKey(
        AdditionalComponent, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=17)
    data_year = models.SmallIntegerField()
    reference_period_start = models.DateField()
    reference_period_end = models.DateField()
    own_site_year_version = models.ForeignKey(
        SiteYearVersion,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )
    part_output = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    units_per_year = models.DecimalField(max_digits=19, decimal_places=6, null=True, blank=True)
    value_kgco2e_per_piece = models.DecimalField(
        max_digits=13, decimal_places=6, null=True, blank=True
    )
    is_primary = models.BooleanField(null=True, blank=True)
    dqr_technological = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_geographical = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    dqr_temporal = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    gwp_basis = models.CharField(max_length=7, null=True, blank=True)  # noqa: DJ001
    secondary_source_name = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    secondary_source_version = models.CharField(  # noqa: DJ001
        max_length=200, null=True, blank=True
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )

    class Meta:
        db_table = "suppliers_additional_component_version"
        constraints = (
            models.UniqueConstraint(
                fields=["additional_component", "version"],
                name="suppliers_additional_component_version_b907b002_uniq",
            ),
        )
        indexes = (models.Index(fields=["own_site_year_version"], name="adcv_29aa3de3_idx"),)

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"
