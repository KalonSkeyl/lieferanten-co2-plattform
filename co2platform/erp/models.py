"""ERP master data of package 3 (04 3.6): products, parts, BOMs, purchases, supplier data and
supplier numbers, each append-only with versions (05 2.1-2.5, 2.12); the import log of 06 10.4.
RLS K2 (operator only) and K7 for erp_supplier_version (02 IS-12, IS-31)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Product(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    product_no = models.CharField(max_length=40)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "erp_product"
        constraints = (
            models.UniqueConstraint(fields=["product_no"], name="erp_product_product_no_uniq"),
        )

    def __str__(self) -> str:
        return self.product_no


class ProductVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    name_company = models.CharField(max_length=200)
    description = models.CharField(max_length=1000)
    import_log_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "erp_product_version"
        constraints = (
            models.UniqueConstraint(
                fields=["product", "version"], name="erp_product_version_product_id_version_uniq"
            ),
        )

    def __str__(self) -> str:
        return f"{self.name_company} v{self.version}"


class Part(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    part_no = models.CharField(max_length=40)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "erp_part"
        constraints = (models.UniqueConstraint(fields=["part_no"], name="erp_part_part_no_uniq"),)

    def __str__(self) -> str:
        return self.part_no


class PartVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    part = models.ForeignKey(
        Part, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    part_type = models.CharField(max_length=9)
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
    supplier_no = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001
    supplier_part_no = models.CharField(max_length=40, null=True, blank=True)  # noqa: DJ001
    import_log_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "erp_part_version"
        constraints = (
            models.UniqueConstraint(
                fields=["part", "version"], name="erp_part_version_part_id_version_uniq"
            ),
        )
        indexes = (
            models.Index(fields=["supplier_no", "part"], name="prtv_supplier_no_part_id_idx"),
        )

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"


class Bom(models.Model):
    """A BOM with exactly one owner: a product (root) or an assembly (05 2.3)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    owner_product = models.ForeignKey(
        Product, on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    owner_part = models.ForeignKey(
        Part, on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "erp_bom"
        constraints = (
            models.UniqueConstraint(fields=["owner_product"], name="erp_bom_owner_product_id_uniq"),
            models.UniqueConstraint(fields=["owner_part"], name="erp_bom_owner_part_id_uniq"),
        )

    def __str__(self) -> str:
        return f"bom {self.id}"


class BomVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    bom = models.ForeignKey(Bom, on_delete=models.PROTECT, related_name="versions", db_index=False)
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    base_quantity = models.DecimalField(max_digits=13, decimal_places=6, default=1)
    import_log_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "erp_bom_version"
        constraints = (
            models.UniqueConstraint(
                fields=["bom", "version"], name="erp_bom_version_bom_id_version_uniq"
            ),
        )

    def __str__(self) -> str:
        return f"bom v{self.version}"


class BomPosition(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    bom_version = models.ForeignKey(
        BomVersion, on_delete=models.PROTECT, related_name="positions", db_index=False
    )
    pos_no = models.IntegerField()
    part = models.ForeignKey(Part, on_delete=models.PROTECT, related_name="+", db_index=False)
    quantity = models.DecimalField(max_digits=13, decimal_places=6)
    unit = models.CharField(max_length=3)

    class Meta:
        db_table = "erp_bom_position"
        constraints = (
            models.UniqueConstraint(
                fields=["bom_version", "pos_no"],
                name="erp_bom_position_bom_version_id_pos_no_uniq",
            ),
        )
        indexes = (models.Index(fields=["part"], name="bomp_part_id_idx"),)

    def __str__(self) -> str:
        return f"pos {self.pos_no}"


class PartPurchase(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    part = models.ForeignKey(Part, on_delete=models.PROTECT, related_name="+", db_index=False)
    year = models.SmallIntegerField()
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    quantity = models.DecimalField(max_digits=16, decimal_places=6, default=0)
    value_eur = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    import_log_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "erp_part_purchase"
        constraints = (
            models.UniqueConstraint(
                fields=["part", "year", "version"],
                name="erp_part_purchase_part_id_year_version_uniq",
            ),
        )
        indexes = (models.Index(fields=["year", "part"], name="pur_year_part_id_idx"),)

    def __str__(self) -> str:
        return f"purchase {self.year} v{self.version}"


class SupplierVersion(models.Model):
    """The supplier as a calc input (05 2.5); the key is the supplier organization."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    name = models.CharField(max_length=200)
    country = models.CharField(max_length=2)
    is_material_producer = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "erp_supplier_version"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_org", "version"],
                name="erp_supplier_version_supplier_org_id_version_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"


class SupplierNumber(models.Model):
    """An ERP supplier number and its organization per version (02 OB-38, 03 C.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    supplier_no = models.CharField(max_length=40)
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    supplier_org = models.ForeignKey(
        "accounts.Organization", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "erp_supplier_number"
        constraints = (
            models.UniqueConstraint(
                fields=["supplier_no", "version"],
                name="erp_supplier_number_supplier_no_version_uniq",
            ),
        )
        indexes = (models.Index(fields=["supplier_org"], name="supno_supplier_org_id_idx"),)

    def __str__(self) -> str:
        return f"{self.supplier_no} v{self.version}"


class ImportLog(models.Model):
    """One version per state of an ERP or invitation import (03 4.6); final states once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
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
        db_table = "erp_import_log"
        constraints = (
            models.UniqueConstraint(
                fields=["import_id", "version"], name="erp_import_log_import_id_version_uniq"
            ),
            models.UniqueConstraint(
                fields=["import_id"],
                condition=models.Q(
                    state__in=["applied", "applied_no_changes", "discarded", "expired", "invalid"]
                ),
                name="erp_import_log_final",
            ),
        )
        indexes = (models.Index(fields=["kind", "-recorded_at"], name="eimp_kind_recorded_at_idx"),)

    def __str__(self) -> str:
        return f"{self.import_id} v{self.version} {self.state}"
