"""Factor database of package 2 (04 3.5): materials with aliases, emission factors and factor
sets, each append-only with versions (05 2.8-2.10); RLS classes K1 and K10 (02 IS-15); the import
log of 06 10.4 (K2)."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.utils import timezone


class Material(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    material_key = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "factors_material"
        constraints = (
            models.UniqueConstraint(
                fields=["material_key"], name="factors_material_material_key_uniq"
            ),
        )

    def __str__(self) -> str:
        return self.material_key


class MaterialVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    material = models.ForeignKey(
        Material, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    name = models.CharField(max_length=100)
    fossil_carbon_kg_per_kg = models.DecimalField(
        max_digits=7, decimal_places=6, null=True, blank=True
    )
    active = models.BooleanField(default=True)
    requires_evidence = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "factors_material_version"
        constraints = (
            models.UniqueConstraint(
                fields=["material", "version"],
                name="factors_material_version_material_id_version_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"


class MaterialAlias(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    material = models.ForeignKey(
        Material, on_delete=models.PROTECT, related_name="aliases", db_index=False
    )
    alias_text = models.CharField(max_length=50)
    alias_normalized = models.CharField(max_length=50)
    origin = models.CharField(max_length=20)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "factors_material_alias"
        indexes = (models.Index(fields=["material"], name="als_material_id_idx"),)
        constraints = (
            models.UniqueConstraint(
                fields=["alias_normalized"], name="factors_material_alias_alias_normalized_uniq"
            ),
        )

    def __str__(self) -> str:
        return self.alias_text


class MaterialAliasVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    alias = models.ForeignKey(
        MaterialAlias, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    origin = models.CharField(max_length=20)
    active = models.BooleanField(default=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "factors_material_alias_version"
        constraints = (
            models.UniqueConstraint(
                fields=["alias", "version"],
                name="factors_material_alias_version_alias_id_version_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"alias v{self.version}"


class EmissionFactor(models.Model):
    """Identity of a factor; the attributes here never change (05 2.9, FAC_IMMUTABLE_CHANGED)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    factor_id = models.CharField(max_length=100)
    activity_key = models.CharField(max_length=64)
    unit_denominator = models.CharField(max_length=3)
    region = models.CharField(max_length=3)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    includes_processing = models.BooleanField()
    includes_upstream = models.BooleanField()
    includes_grid_losses = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "factors_emission_factor"
        indexes = (
            models.Index(fields=["activity_key", "region"], name="ef_activity_key_region_idx"),
        )
        constraints = (
            models.UniqueConstraint(
                fields=["factor_id"], name="factors_emission_factor_factor_id_uniq"
            ),
        )

    def __str__(self) -> str:
        return self.factor_id


class EmissionFactorVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    emission_factor = models.ForeignKey(
        EmissionFactor, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    value = models.DecimalField(max_digits=15, decimal_places=9)
    original_value = models.DecimalField()  # numeric without scale: the value as in the source
    original_unit = models.CharField(max_length=40)
    factor_year = models.SmallIntegerField(null=True, blank=True)
    source_name = models.CharField(max_length=200)
    source_version = models.CharField(max_length=100)
    source_dataset_id = models.CharField(max_length=200)
    source_url = models.CharField(max_length=500)
    licence = models.CharField(max_length=200)
    technology_representativeness = models.SmallIntegerField()
    gwp_basis = models.CharField(max_length=7, default="unknown")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "factors_emission_factor_version"
        constraints = (
            models.UniqueConstraint(
                fields=["emission_factor", "version"],
                name="factors_emission_factor_version_emission_factor_id_version_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"factor v{self.version}"


class FactorSet(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    factor_set_id = models.CharField(max_length=40)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "factors_factor_set"
        constraints = (
            models.UniqueConstraint(
                fields=["factor_set_id"], name="factors_factor_set_factor_set_id_uniq"
            ),
        )

    def __str__(self) -> str:
        return self.factor_set_id


class FactorSetVersion(models.Model):
    """draft -> published (03 L.2); co2p_50 and co2p_46 refuse changes after publishing."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    factor_set_ref = models.ForeignKey(
        FactorSet, on_delete=models.PROTECT, related_name="versions", db_index=False
    )
    version = models.IntegerField()
    status = models.CharField(max_length=9, default="draft")
    region_members_rer = ArrayField(models.CharField(max_length=2), default=list, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    lock_version = models.IntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "factors_factor_set_version"
        constraints = (
            models.UniqueConstraint(
                fields=["factor_set_ref", "version"],
                name="factors_factor_set_version_factor_set_ref_id_version_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"v{self.version} {self.status}"


class FactorSetEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    factor_set_version = models.ForeignKey(
        FactorSetVersion, on_delete=models.PROTECT, related_name="entries", db_index=False
    )
    activity_key = models.CharField(max_length=64)
    region = models.CharField(max_length=3)
    includes_processing = models.BooleanField()
    emission_factor = models.ForeignKey(
        EmissionFactor, on_delete=models.PROTECT, related_name="+", db_index=False
    )

    class Meta:
        db_table = "factors_factor_set_entry"
        constraints = (
            models.UniqueConstraint(
                fields=["factor_set_version", "activity_key", "region", "includes_processing"],
                name="factors_factor_set_entry_0044ee81_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"{self.activity_key} {self.region}"


class FactorSetActivation(models.Model):
    """The active factor set at t is the one of the latest activation <= t (05 2.10)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    factor_set_version = models.ForeignKey(
        FactorSetVersion, on_delete=models.PROTECT, related_name="activations", db_index=False
    )
    activated_at = models.DateTimeField(default=timezone.now)
    activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        db_index=False,
    )

    class Meta:
        db_table = "factors_factor_set_activation"
        indexes = (models.Index(fields=["-activated_at"], name="fsa_activated_at_idx"),)

    def __str__(self) -> str:
        return f"activation {self.activated_at:%Y-%m-%d %H:%M}"


class ImportLog(models.Model):
    """One version per state of a factor import (03 4.6); final states once (partial index)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    import_id = models.UUIDField()
    version = models.IntegerField()
    recorded_at = models.DateTimeField(default=timezone.now)
    deleted = models.BooleanField(default=False)
    kind = models.CharField(max_length=24, default="factors")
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
        db_table = "factors_import_log"
        constraints = (
            models.UniqueConstraint(
                fields=["import_id", "version"], name="factors_import_log_import_id_version_uniq"
            ),
            models.UniqueConstraint(
                fields=["import_id"],
                condition=models.Q(
                    state__in=["applied", "applied_no_changes", "discarded", "expired", "invalid"]
                ),
                name="factors_import_log_final",
            ),
        )
        indexes = (models.Index(fields=["kind", "-recorded_at"], name="fimp_kind_recorded_at_idx"),)

    def __str__(self) -> str:
        return f"{self.import_id} v{self.version} {self.state}"
