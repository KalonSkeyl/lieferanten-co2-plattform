import uuid

import django.contrib.postgres.fields
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmissionFactor",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("factor_id", models.CharField(max_length=100)),
                ("activity_key", models.CharField(max_length=64)),
                ("unit_denominator", models.CharField(max_length=3)),
                ("region", models.CharField(max_length=3)),
                ("valid_from", models.DateField()),
                ("valid_to", models.DateField(blank=True, null=True)),
                ("includes_processing", models.BooleanField()),
                ("includes_upstream", models.BooleanField()),
                ("includes_grid_losses", models.BooleanField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "factors_emission_factor",
                "indexes": [
                    models.Index(
                        fields=["activity_key", "region"], name="ef_activity_key_region_idx"
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("factor_id",), name="factors_emission_factor_factor_id_uniq"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="FactorSet",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("factor_set_id", models.CharField(max_length=40)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "factors_factor_set",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("factor_set_id",), name="factors_factor_set_factor_set_id_uniq"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="FactorSetVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("version", models.IntegerField()),
                ("status", models.CharField(default="draft", max_length=9)),
                (
                    "region_members_rer",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=2), blank=True, default=list
                    ),
                ),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("lock_version", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "factor_set_ref",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="factors.factorset",
                    ),
                ),
            ],
            options={
                "db_table": "factors_factor_set_version",
            },
        ),
        migrations.CreateModel(
            name="FactorSetEntry",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("activity_key", models.CharField(max_length=64)),
                ("region", models.CharField(max_length=3)),
                ("includes_processing", models.BooleanField()),
                (
                    "emission_factor",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="factors.emissionfactor",
                    ),
                ),
                (
                    "factor_set_version",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="entries",
                        to="factors.factorsetversion",
                    ),
                ),
            ],
            options={
                "db_table": "factors_factor_set_entry",
            },
        ),
        migrations.CreateModel(
            name="FactorSetActivation",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("activated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "activated_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "factor_set_version",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="activations",
                        to="factors.factorsetversion",
                    ),
                ),
            ],
            options={
                "db_table": "factors_factor_set_activation",
            },
        ),
        migrations.CreateModel(
            name="Material",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("material_key", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "factors_material",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("material_key",), name="factors_material_material_key_uniq"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="MaterialAlias",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("alias_text", models.CharField(max_length=50)),
                ("alias_normalized", models.CharField(max_length=50)),
                ("origin", models.CharField(max_length=20)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "material",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="aliases",
                        to="factors.material",
                    ),
                ),
            ],
            options={
                "db_table": "factors_material_alias",
            },
        ),
        migrations.CreateModel(
            name="MaterialAliasVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
                ("origin", models.CharField(max_length=20)),
                ("active", models.BooleanField(default=True)),
                (
                    "alias",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="factors.materialalias",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "factors_material_alias_version",
            },
        ),
        migrations.CreateModel(
            name="MaterialVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
                ("name", models.CharField(max_length=100)),
                (
                    "fossil_carbon_kg_per_kg",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=7, null=True),
                ),
                ("active", models.BooleanField(default=True)),
                ("requires_evidence", models.BooleanField(default=False)),
                (
                    "material",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="factors.material",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "factors_material_version",
            },
        ),
        migrations.CreateModel(
            name="EmissionFactorVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
                ("value", models.DecimalField(decimal_places=9, max_digits=15)),
                ("original_value", models.DecimalField()),
                ("original_unit", models.CharField(max_length=40)),
                ("factor_year", models.SmallIntegerField(blank=True, null=True)),
                ("source_name", models.CharField(max_length=200)),
                ("source_version", models.CharField(max_length=100)),
                ("source_dataset_id", models.CharField(max_length=200)),
                ("source_url", models.CharField(max_length=500)),
                ("licence", models.CharField(max_length=200)),
                ("technology_representativeness", models.SmallIntegerField()),
                ("gwp_basis", models.CharField(default="unknown", max_length=7)),
                (
                    "emission_factor",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="factors.emissionfactor",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "factors_emission_factor_version",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("emission_factor", "version"),
                        name="factors_emission_factor_version_emission_factor_id_version_uniq",
                    )
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="factorsetversion",
            constraint=models.UniqueConstraint(
                fields=("factor_set_ref", "version"),
                name="factors_factor_set_version_factor_set_ref_id_version_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="factorsetentry",
            constraint=models.UniqueConstraint(
                fields=("factor_set_version", "activity_key", "region", "includes_processing"),
                name="factors_factor_set_entry_0044ee81_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="factorsetactivation",
            index=models.Index(fields=["-activated_at"], name="fsa_activated_at_idx"),
        ),
        migrations.AddIndex(
            model_name="materialalias",
            index=models.Index(fields=["material"], name="als_material_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="materialalias",
            constraint=models.UniqueConstraint(
                fields=("alias_normalized",), name="factors_material_alias_alias_normalized_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="materialaliasversion",
            constraint=models.UniqueConstraint(
                fields=("alias", "version"),
                name="factors_material_alias_version_alias_id_version_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="materialversion",
            constraint=models.UniqueConstraint(
                fields=("material", "version"),
                name="factors_material_version_material_id_version_uniq",
            ),
        ),
        add_check_constraints(
            "factors_material",
            [
                ("mat_3193d532_check", "CHECK (material_key ~ '^[a-z0-9_]{1,64}$')"),
            ],
        ),
        grant_app_rights("factors_material", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_material_version",
            [
                ("matv_f1998671_check", "CHECK (version >= 1)"),
                (
                    "matv_dc5fe6f9_check",
                    "CHECK (fossil_carbon_kg_per_kg IS NULL OR fossil_carbon_kg_per_kg BETWEEN 0 AND 1)",
                ),
            ],
        ),
        grant_app_rights("factors_material_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_material_alias",
            [
                ("als_cf27779f_check", "CHECK (origin IN ('curated','from_supplier_text'))"),
                ("als_4a2a456b_check", "CHECK (char_length(alias_text) BETWEEN 1 AND 50)"),
                ("als_82bea029_check", "CHECK (char_length(alias_normalized) BETWEEN 1 AND 50)"),
            ],
        ),
        grant_app_rights("factors_material_alias", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_material_alias_version",
            [
                ("alsv_f1998671_check", "CHECK (version >= 1)"),
                ("alsv_cf27779f_check", "CHECK (origin IN ('curated','from_supplier_text'))"),
            ],
        ),
        grant_app_rights("factors_material_alias_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_emission_factor",
            [
                ("ef_88cde3a0_check", "CHECK (unit_denominator IN ('KGM','KWH','LTR'))"),
                ("ef_23231d2e_check", "CHECK (region ~ '^[A-Z]{2}$' OR region IN ('RER','GLO'))"),
                ("ef_3307c1b0_check", "CHECK (valid_to IS NULL OR valid_to > valid_from)"),
                (
                    "ef_604aa71b_check",
                    "CHECK (activity_key NOT IN ('electricity_grid','electricity_residual_mix','natural_gas_hs','heating_oil','diesel','lpg') OR NOT includes_upstream)",
                ),
                (
                    "ef_a2157675_check",
                    "CHECK ((activity_key IN ('electricity_grid','electricity_residual_mix','electricity_upstream')) = (includes_grid_losses IS NOT NULL))",
                ),
            ],
        ),
        grant_app_rights("factors_emission_factor", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_emission_factor_version",
            [
                ("efv_f1998671_check", "CHECK (version >= 1)"),
                ("efv_fd1601de_check", "CHECK (value >= 0 AND value <= 100000)"),
                ("efv_a5e2d9e4_check", "CHECK (technology_representativeness IN (3,4,5))"),
                ("efv_39a542e3_check", "CHECK (gwp_basis IN ('AR4','AR5','AR6','unknown'))"),
                (
                    "efv_518bd1b0_check",
                    "CHECK (factor_year IS NULL OR factor_year BETWEEN 1950 AND 2100)",
                ),
            ],
        ),
        grant_app_rights("factors_emission_factor_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_factor_set",
            [
                ("fs_e1d32271_check", "CHECK (factor_set_id ~ '^[A-Z0-9-]{3,40}$')"),
            ],
        ),
        grant_app_rights("factors_factor_set", ["SELECT", "INSERT"]),
        add_check_constraints(
            "factors_factor_set_version",
            [
                ("fsv_f1998671_check", "CHECK (version >= 1)"),
                ("fsv_d9639e93_check", "CHECK (status IN ('draft','published'))"),
                (
                    "fsv_724bf855_check",
                    "CHECK ((status = 'published') = (published_at IS NOT NULL))",
                ),
            ],
        ),
        grant_app_rights("factors_factor_set_version", ["SELECT", "INSERT", "UPDATE", "DELETE"]),
        grant_app_rights("factors_factor_set_entry", ["SELECT", "INSERT", "UPDATE", "DELETE"]),
        grant_app_rights("factors_factor_set_activation", ["SELECT", "INSERT"]),
    ]
