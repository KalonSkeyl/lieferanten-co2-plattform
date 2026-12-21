import uuid

import django.contrib.postgres.fields
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import (
    add_check_constraints,
    grant_app_rights,
    same_org_fk,
)


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("accounts", "0003_setup"),
        ("erp", "0001_initial"),
        ("factors", "0002_import_log"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DataRequest",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("data_year", models.SmallIntegerField()),
                ("due_date", models.DateField()),
                ("status", models.CharField(default="open", max_length=9)),
                ("message", models.CharField(default="", max_length=2000)),
                ("cancel_reason", models.CharField(blank=True, max_length=500, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_data_request",
            },
        ),
        migrations.CreateModel(
            name="DataRequestItem",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("item_ref", models.CharField(max_length=8)),
                ("data_year", models.SmallIntegerField()),
                ("part_no", models.CharField(max_length=40)),
                ("name", models.CharField(max_length=200)),
                ("base_unit", models.CharField(max_length=3)),
                (
                    "kg_per_base_unit",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True),
                ),
                ("supplier_part_no", models.CharField(blank=True, max_length=40, null=True)),
                (
                    "item_units_hint",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                ("supplied_parts", models.JSONField(default=list)),
                ("draft_open", models.BooleanField(default=False)),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                ("cancelled_reason", models.CharField(blank=True, max_length=21, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "data_request",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.datarequest",
                    ),
                ),
                (
                    "material",
                    models.ForeignKey(
                        blank=True,
                        db_column="material_key",
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="factors.material",
                        to_field="material_key",
                    ),
                ),
                (
                    "part",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="erp.part",
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_data_request_item",
            },
        ),
        migrations.CreateModel(
            name="Dataset",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("data_year", models.SmallIntegerField()),
                ("variant", models.CharField(max_length=17)),
                ("first_submitted_at", models.DateTimeField(blank=True, null=True)),
                ("lock_anchor", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "part",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="erp.part",
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_dataset",
            },
        ),
        migrations.CreateModel(
            name="DatasetDraft",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("entry_path", models.CharField(blank=True, max_length=16, null=True)),
                ("current_step", models.SmallIntegerField(default=1)),
                ("content", models.JSONField(default=dict)),
                ("lock_version", models.IntegerField(default=0)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "data_request_item",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.datarequestitem",
                    ),
                ),
                (
                    "dataset",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.dataset",
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_dataset_draft",
            },
        ),
        migrations.CreateModel(
            name="DatasetRevocation",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("revoked_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("reason", models.CharField(max_length=4000)),
                (
                    "dataset",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.dataset",
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_dataset_revocation",
            },
        ),
        migrations.CreateModel(
            name="DatasetVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("submitted_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("changes_requested_at", models.DateTimeField(blank=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("retracted_at", models.DateTimeField(blank=True, null=True)),
                ("line_count", models.SmallIntegerField()),
                ("evidence_count", models.SmallIntegerField()),
                ("derivation_count", models.SmallIntegerField()),
                ("supplier_comment", models.CharField(blank=True, max_length=2000, null=True)),
                ("carried_over_from_version", models.IntegerField(blank=True, null=True)),
                ("unit", models.CharField(max_length=3)),
                ("reference_period_end", models.DateField()),
                ("entry_path", models.CharField(max_length=16)),
                (
                    "pcf_per_declared_unit",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=13, null=True),
                ),
                ("declared_unit", models.CharField(blank=True, max_length=3, null=True)),
                ("boundary_confirmed", models.BooleanField(blank=True, null=True)),
                ("pcf_origin", models.CharField(blank=True, max_length=14, null=True)),
                (
                    "reported_pds",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=7, null=True),
                ),
                (
                    "reported_dqr_technological",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True),
                ),
                (
                    "reported_dqr_geographical",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True),
                ),
                (
                    "reported_dqr_temporal",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True),
                ),
                ("gwp_basis", models.CharField(blank=True, max_length=7, null=True)),
                (
                    "supplier_exempted_percent",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=7, null=True),
                ),
                ("customer_supplied_included", models.BooleanField(blank=True, null=True)),
                (
                    "customer_part_ids",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=40), blank=True, null=True
                    ),
                ),
                ("pcf_standard", models.CharField(blank=True, max_length=20, null=True)),
                ("pcf_source_short_name", models.CharField(blank=True, max_length=30, null=True)),
                (
                    "pcf_source_manufacturer",
                    models.CharField(blank=True, max_length=200, null=True),
                ),
                ("pcf_source", models.CharField(blank=True, max_length=300, null=True)),
                ("trading_goods_confirmed", models.BooleanField(default=False)),
                (
                    "part_output",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                (
                    "units_per_year",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                (
                    "scope1",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                (
                    "scope1_other",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                ("scope1_basis", models.CharField(blank=True, max_length=18, null=True)),
                (
                    "s2_location",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                (
                    "market_coverage_percent",
                    models.DecimalField(decimal_places=4, default=0, max_digits=7),
                ),
                (
                    "s2_market",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                (
                    "s2_rest",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                ("s2_rest_basis", models.CharField(blank=True, max_length=12, null=True)),
                (
                    "energy_upstream",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                ("energy_upstream_complete", models.BooleanField(blank=True, null=True)),
                ("grid_geo", models.SmallIntegerField(blank=True, null=True)),
                ("upstream_geo", models.SmallIntegerField(blank=True, null=True)),
                (
                    "gwp_s1",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=7), blank=True, null=True
                    ),
                ),
                (
                    "gwp_s1_other",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=7), blank=True, null=True
                    ),
                ),
                (
                    "gwp_s2_market",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=7), blank=True, null=True
                    ),
                ),
                (
                    "gwp_s2_rest",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=7), blank=True, null=True
                    ),
                ),
                (
                    "gwp_energy_upstream",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=7), blank=True, null=True
                    ),
                ),
                (
                    "data_request_item",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.datarequestitem",
                    ),
                ),
                (
                    "dataset",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.dataset",
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_dataset_version",
            },
        ),
        migrations.AddField(
            model_name="datarequestitem",
            name="prefill_source_version",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="suppliers.datasetversion",
            ),
        ),
        migrations.CreateModel(
            name="SiteYear",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("site_id", models.CharField(default="Hauptstandort", max_length=60)),
                ("data_year", models.SmallIntegerField()),
                ("content", models.JSONField(default=dict)),
                ("lock_version", models.IntegerField(default=0)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_site_year",
            },
        ),
        migrations.CreateModel(
            name="SiteYearVersion",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("site_id", models.CharField(max_length=60)),
                ("data_year", models.SmallIntegerField()),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
                ("evidence_count", models.SmallIntegerField(default=0)),
                ("country", models.CharField(max_length=2)),
                ("reference_period_start", models.DateField()),
                ("reference_period_end", models.DateField()),
                ("input_mode", models.CharField(max_length=11)),
                (
                    "electricity_kwh",
                    models.DecimalField(blank=True, decimal_places=3, max_digits=16, null=True),
                ),
                (
                    "natural_gas_kwh_hs",
                    models.DecimalField(blank=True, decimal_places=3, max_digits=16, null=True),
                ),
                (
                    "heating_oil_l",
                    models.DecimalField(blank=True, decimal_places=3, max_digits=16, null=True),
                ),
                (
                    "diesel_l",
                    models.DecimalField(blank=True, decimal_places=3, max_digits=16, null=True),
                ),
                (
                    "lpg_l",
                    models.DecimalField(blank=True, decimal_places=3, max_digits=16, null=True),
                ),
                (
                    "other_direct_kgco2e",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=19, null=True),
                ),
                ("other_direct_gwp_basis", models.CharField(blank=True, max_length=7, null=True)),
                ("site_scope1", models.DecimalField(decimal_places=6, max_digits=19)),
                (
                    "site_scope1_other",
                    models.DecimalField(decimal_places=6, default=0, max_digits=19),
                ),
                ("site_s2_location", models.DecimalField(decimal_places=6, max_digits=19)),
                ("site_s2_market", models.DecimalField(decimal_places=6, default=0, max_digits=19)),
                ("site_s2_rest", models.DecimalField(decimal_places=6, default=0, max_digits=19)),
                (
                    "site_energy_upstream",
                    models.DecimalField(decimal_places=6, default=0, max_digits=19),
                ),
                ("scope1_basis", models.CharField(max_length=18)),
                ("gwp_basis", models.CharField(blank=True, max_length=7, null=True)),
                (
                    "grid_factor_source_name",
                    models.CharField(blank=True, max_length=200, null=True),
                ),
                (
                    "grid_factor_source_version",
                    models.CharField(blank=True, max_length=100, null=True),
                ),
                ("market_answer", models.CharField(blank=True, max_length=7, null=True)),
                (
                    "market_coverage_percent",
                    models.DecimalField(decimal_places=4, default=0, max_digits=7),
                ),
                (
                    "market_factor",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True),
                ),
                ("market_factor_gwp_basis", models.CharField(blank=True, max_length=7, null=True)),
                ("instrument_type", models.CharField(blank=True, max_length=28, null=True)),
                (
                    "criteria_confirmed",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.SmallIntegerField(), default=list
                    ),
                ),
                ("allocation_key", models.CharField(max_length=13)),
                ("total_output", models.DecimalField(decimal_places=6, max_digits=19)),
                (
                    "scrap_allowance_percent",
                    models.DecimalField(decimal_places=1, default=0, max_digits=4),
                ),
                ("energy_upstream_complete", models.BooleanField()),
                ("s2_rest_basis", models.CharField(blank=True, max_length=12, null=True)),
                ("engine_spec_version", models.CharField(max_length=20)),
                ("factors_used", models.JSONField(default=list)),
                ("intermediate_values", models.JSONField(default=dict)),
                (
                    "warnings",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=40), default=list
                    ),
                ),
                (
                    "factor_set_version",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="factors.factorsetversion",
                    ),
                ),
                (
                    "site_year",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.siteyear",
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_site_year_version",
            },
        ),
        migrations.AddField(
            model_name="datasetversion",
            name="site_year_version",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="suppliers.siteyearversion",
            ),
        ),
        migrations.CreateModel(
            name="VersionLine",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("line_no", models.SmallIntegerField()),
                ("line_type", models.CharField(max_length=9)),
                ("material_text", models.CharField(blank=True, max_length=100, null=True)),
                (
                    "mass_kg_per_unit",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True),
                ),
                ("origin_country", models.CharField(blank=True, max_length=2, null=True)),
                ("customer_supplied", models.BooleanField(default=False)),
                ("customer_part_id", models.CharField(blank=True, max_length=40, null=True)),
                ("component_name", models.CharField(blank=True, max_length=200, null=True)),
                ("component_manufacturer", models.CharField(blank=True, max_length=200, null=True)),
                ("component_article_no", models.CharField(blank=True, max_length=100, null=True)),
                ("component_source", models.CharField(blank=True, max_length=300, null=True)),
                (
                    "pieces_per_unit",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True),
                ),
                (
                    "upstream_pcf",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=13, null=True),
                ),
                (
                    "upstream_pds",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=7, null=True),
                ),
                (
                    "upstream_dqr_technological",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True),
                ),
                (
                    "upstream_dqr_geographical",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True),
                ),
                (
                    "upstream_dqr_temporal",
                    models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True),
                ),
                ("upstream_gwp_basis", models.CharField(blank=True, max_length=7, null=True)),
                (
                    "mass_kg_per_piece",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True),
                ),
                ("prefill_unchanged", models.BooleanField(default=False)),
                ("customer_supplied_disputed", models.BooleanField(default=False)),
                (
                    "dataset_version",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="suppliers.datasetversion",
                    ),
                ),
                (
                    "material",
                    models.ForeignKey(
                        blank=True,
                        db_column="material_key",
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="factors.material",
                        to_field="material_key",
                    ),
                ),
                (
                    "supplier_org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "suppliers_version_line",
            },
        ),
        migrations.AddIndex(
            model_name="datarequest",
            index=models.Index(fields=["data_year", "status"], name="req_data_year_status_idx"),
        ),
        migrations.AddConstraint(
            model_name="datarequest",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"), name="suppliers_data_request_supplier_org_id_id_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="datarequest",
            constraint=models.UniqueConstraint(
                fields=("id", "data_year"), name="suppliers_data_request_id_data_year_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="datarequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "open")),
                fields=("supplier_org", "data_year"),
                name="suppliers_data_request_open",
            ),
        ),
        migrations.AddConstraint(
            model_name="dataset",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"), name="suppliers_dataset_supplier_org_id_id_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="dataset",
            constraint=models.UniqueConstraint(
                fields=("part", "supplier_org", "data_year", "variant"),
                name="suppliers_dataset_5f05602e_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="datasetdraft",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "data_request_item"),
                name="suppliers_dataset_draft_7e87759a_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="datasetrevocation",
            index=models.Index(
                fields=["dataset", "revoked_at"], name="dsr_dataset_id_revoked_at_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="datasetrevocation",
            index=models.Index(fields=["supplier_org"], name="dsr_supplier_org_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="datasetrevocation",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"),
                name="suppliers_dataset_revocation_supplier_org_id_id_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="datarequestitem",
            index=models.Index(fields=["supplier_org", "data_request"], name="reqi_571f7a4c_idx"),
        ),
        migrations.AddIndex(
            model_name="datarequestitem",
            index=models.Index(fields=["part"], name="reqi_part_id_idx"),
        ),
        migrations.AddIndex(
            model_name="datarequestitem",
            index=models.Index(fields=["prefill_source_version"], name="reqi_56a758e8_idx"),
        ),
        migrations.AddConstraint(
            model_name="datarequestitem",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"),
                name="suppliers_data_request_item_supplier_org_id_id_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="datarequestitem",
            constraint=models.UniqueConstraint(
                fields=("data_request", "item_ref"),
                name="suppliers_data_request_item_data_request_id_item_ref_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="datarequestitem",
            constraint=models.UniqueConstraint(
                condition=models.Q(("cancelled_at__isnull", True)),
                fields=("supplier_org", "part", "data_year"),
                name="suppliers_data_request_item_psup",
            ),
        ),
        migrations.AddConstraint(
            model_name="siteyear",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"), name="suppliers_site_year_supplier_org_id_id_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="siteyear",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "site_id", "data_year"),
                name="suppliers_site_year_supplier_org_id_site_id_data_year_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="siteyearversion",
            index=models.Index(fields=["supplier_org", "data_year"], name="syv_6b05b57d_idx"),
        ),
        migrations.AddConstraint(
            model_name="siteyearversion",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"),
                name="suppliers_site_year_version_supplier_org_id_id_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="siteyearversion",
            constraint=models.UniqueConstraint(
                fields=("site_year", "version"),
                name="suppliers_site_year_version_site_year_id_version_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="datasetversion",
            index=models.Index(
                fields=["supplier_org", "data_request_item"], name="dsv_e18323bf_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="datasetversion",
            index=models.Index(
                condition=models.Q(
                    ("approved_at__isnull", True),
                    ("changes_requested_at__isnull", True),
                    ("retracted_at__isnull", True),
                ),
                fields=["submitted_at"],
                name="dsv_cec6bfe6_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="datasetversion",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "id"),
                name="suppliers_dataset_version_supplier_org_id_id_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="datasetversion",
            constraint=models.UniqueConstraint(
                fields=("dataset", "version"),
                name="suppliers_dataset_version_dataset_id_version_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="versionline",
            index=models.Index(fields=["supplier_org"], name="vln_supplier_org_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="versionline",
            constraint=models.UniqueConstraint(
                fields=("dataset_version", "line_no"),
                name="suppliers_version_line_dataset_version_id_line_no_uniq",
            ),
        ),
        add_check_constraints(
            "suppliers_data_request",
            [
                ("req_41da581b_check", "CHECK (status IN ('open','closed','cancelled'))"),
                (
                    "req_9c98962c_check",
                    "CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL))",
                ),
                ("req_90ef1e5d_check", "CHECK (data_year BETWEEN 2000 AND 2100)"),
                (
                    "req_62622bea_check",
                    "CHECK (cancel_reason IS NULL OR char_length(cancel_reason) BETWEEN 10 AND 500)",
                ),
            ],
        ),
        grant_app_rights("suppliers_data_request", ["SELECT", "INSERT", "UPDATE"]),
        add_check_constraints(
            "suppliers_data_request_item",
            [
                ("reqi_58ea7072_check", "CHECK (item_ref ~ '^P-[A-HJ-NP-Z2-9]{6}$')"),
                (
                    "reqi_9de17ccd_check",
                    "CHECK ((cancelled_at IS NULL) = (cancelled_reason IS NULL))",
                ),
                (
                    "reqi_92efbd41_check",
                    "CHECK (cancelled_reason IS NULL OR cancelled_reason IN ('request_cancelled','part_discontinued','part_supplier_changed','part_type_changed'))",
                ),
                ("reqi_5bff508a_check", "CHECK (base_unit IN ('H87','KGM','MTR','MTK','LTR'))"),
                ("reqi_41f78656_check", "CHECK (jsonb_array_length(supplied_parts) <= 10)"),
                (
                    "reqi_c69d49db_check",
                    "CHECK (item_units_hint IS NULL OR (item_units_hint > 0 AND item_units_hint <= 1000000000000))",
                ),
            ],
        ),
        grant_app_rights(
            "suppliers_data_request_item",
            ["SELECT", "INSERT", "DELETE"],
            [
                "cancelled_at",
                "cancelled_reason",
                "draft_open",
                "item_units_hint",
                "supplied_parts",
                "part_no",
                "name",
                "base_unit",
                "kg_per_base_unit",
                "material_key",
                "supplier_part_no",
            ],
        ),
        add_check_constraints(
            "suppliers_dataset",
            [
                ("ds_bcda46da_check", "CHECK (variant IN ('supplier_specific','hybrid'))"),
                ("ds_90ef1e5d_check", "CHECK (data_year BETWEEN 2000 AND 2100)"),
            ],
        ),
        grant_app_rights(
            "suppliers_dataset", ["SELECT", "INSERT"], ["first_submitted_at", "lock_anchor"]
        ),
        add_check_constraints(
            "suppliers_dataset_draft",
            [
                (
                    "dsd_cf0ecd70_check",
                    "CHECK (entry_path IS NULL OR entry_path IN ('pcf','hybrid_site','hybrid_per_unit','trade_goods'))",
                ),
                ("dsd_4c638183_check", "CHECK (current_step BETWEEN 1 AND 4)"),
            ],
        ),
        grant_app_rights("suppliers_dataset_draft", ["SELECT", "INSERT", "UPDATE", "DELETE"]),
        grant_app_rights("suppliers_dataset_revocation", ["SELECT", "INSERT"]),
        add_check_constraints(
            "suppliers_dataset_version",
            [
                ("dsv_f1998671_check", "CHECK (version >= 1)"),
                (
                    "dsv_28c1cf37_check",
                    "CHECK (num_nonnulls(changes_requested_at, approved_at, retracted_at) <= 1)",
                ),
                ("dsv_3ec00b36_check", "CHECK (line_count BETWEEN 0 AND 50)"),
                ("dsv_d77eac82_check", "CHECK (evidence_count BETWEEN 0 AND 60)"),
                ("dsv_d6432546_check", "CHECK (derivation_count IN (0,1))"),
                (
                    "dsv_3c173e5a_check",
                    "CHECK (carried_over_from_version IS NULL OR (carried_over_from_version >= 1 AND carried_over_from_version < version))",
                ),
                ("dsv_fa64ed62_check", "CHECK (approved_at IS NULL OR approved_at >= recorded_at)"),
                ("dsv_32e207fe_check", "CHECK (unit IN ('H87','KGM','MTR','MTK','LTR'))"),
                (
                    "dsv_c88cd387_check",
                    "CHECK (entry_path IN ('pcf','hybrid_site','hybrid_per_unit','trade_goods'))",
                ),
                (
                    "dsv_0317495d_check",
                    "CHECK (entry_path <> 'pcf' OR approved_at IS NULL OR (pcf_per_declared_unit IS NOT NULL AND declared_unit IS NOT NULL AND boundary_confirmed IS TRUE AND pcf_origin IS NOT NULL AND customer_supplied_included IS NOT NULL))",
                ),
                (
                    "dsv_0fb16c22_check",
                    "CHECK (entry_path = 'pcf' OR (pcf_per_declared_unit IS NULL AND boundary_confirmed IS NULL AND pcf_origin IS NULL))",
                ),
                (
                    "dsv_f2ebdd3e_check",
                    "CHECK (declared_unit IS NULL OR declared_unit IN ('H87','KGM','MTR','MTK','LTR'))",
                ),
                (
                    "dsv_8208ab37_check",
                    "CHECK (pcf_per_declared_unit IS NULL OR (pcf_per_declared_unit >= 0 AND pcf_per_declared_unit <= 1000000))",
                ),
                (
                    "dsv_00e5df37_check",
                    "CHECK (pcf_origin IS NULL OR pcf_origin IN ('own','passed_through'))",
                ),
                (
                    "dsv_8d77616d_check",
                    "CHECK (num_nulls(reported_dqr_technological, reported_dqr_geographical, reported_dqr_temporal) IN (0,3))",
                ),
                (
                    "dsv_0ed2d20e_check",
                    "CHECK (reported_dqr_technological IS NULL OR reported_dqr_technological BETWEEN 1 AND 5)",
                ),
                (
                    "dsv_34e08c18_check",
                    "CHECK (reported_pds IS NULL OR reported_pds BETWEEN 0 AND 100)",
                ),
                (
                    "dsv_5eeba8f1_check",
                    "CHECK (customer_supplied_included IS NOT TRUE OR coalesce(cardinality(customer_part_ids), 0) >= 1)",
                ),
                (
                    "dsv_0d8a970f_check",
                    "CHECK ((entry_path = 'trade_goods') = trading_goods_confirmed)",
                ),
                (
                    "dsv_393f292f_check",
                    "CHECK ((entry_path = 'hybrid_site') = (part_output IS NOT NULL))",
                ),
                (
                    "dsv_e47ef0e7_check",
                    "CHECK (entry_path = 'hybrid_site' OR units_per_year IS NULL)",
                ),
                (
                    "dsv_14b29863_check",
                    "CHECK (part_output IS NULL OR (part_output > 0 AND part_output <= 1000000000000))",
                ),
                (
                    "dsv_c7cb4655_check",
                    "CHECK (units_per_year IS NULL OR (units_per_year > 0 AND units_per_year <= 1000000000000))",
                ),
                (
                    "dsv_641a7c26_check",
                    "CHECK ((entry_path IN ('hybrid_site','hybrid_per_unit')) = (site_year_version_id IS NOT NULL))",
                ),
                (
                    "dsv_62c63d3d_check",
                    "CHECK ((entry_path IN ('hybrid_site','hybrid_per_unit')) = (scope1 IS NOT NULL AND s2_location IS NOT NULL AND scope1_basis IS NOT NULL))",
                ),
                (
                    "dsv_39d17ba1_check",
                    "CHECK (entry_path IN ('hybrid_site','hybrid_per_unit') OR num_nonnulls(scope1, scope1_other, scope1_basis, s2_location, s2_market, s2_rest, s2_rest_basis, energy_upstream, energy_upstream_complete, grid_geo, upstream_geo, gwp_s1, gwp_s1_other, gwp_s2_market, gwp_s2_rest, gwp_energy_upstream) = 0)",
                ),
                (
                    "dsv_035e8e03_check",
                    "CHECK (scope1_basis IS NULL OR scope1_basis IN ('fuel_consumption','own_data_confirmed','unconfirmed'))",
                ),
                ("dsv_8b75f4f6_check", "CHECK (market_coverage_percent BETWEEN 0 AND 100)"),
                (
                    "dsv_43fcc300_check",
                    "CHECK (market_coverage_percent = 0 OR s2_market IS NOT NULL)",
                ),
                (
                    "dsv_678e077a_check",
                    "CHECK (reported_dqr_technological IS NULL OR (reported_dqr_geographical BETWEEN 1 AND 5 AND reported_dqr_temporal BETWEEN 1 AND 5))",
                ),
                (
                    "dsv_6886f0e7_check",
                    "CHECK (supplier_exempted_percent IS NULL OR supplier_exempted_percent BETWEEN 0 AND 100)",
                ),
                (
                    "dsv_533bff2a_check",
                    "CHECK (s2_rest_basis IS NULL OR s2_rest_basis IN ('residual_mix','location'))",
                ),
                ("dsv_6af56ae5_check", "CHECK (grid_geo IS NULL OR grid_geo BETWEEN 1 AND 5)"),
                (
                    "dsv_a1a327b3_check",
                    "CHECK (upstream_geo IS NULL OR upstream_geo BETWEEN 1 AND 5)",
                ),
                (
                    "dsv_163f2b4e_check",
                    "CHECK (gwp_basis IS NULL OR gwp_basis IN ('AR4','AR5','AR6','unknown'))",
                ),
            ],
        ),
        grant_app_rights(
            "suppliers_dataset_version",
            ["SELECT", "INSERT"],
            ["changes_requested_at", "approved_at", "retracted_at"],
        ),
        add_check_constraints(
            "suppliers_version_line",
            [
                ("vln_4a58bcb0_check", "CHECK (line_no BETWEEN 1 AND 50)"),
                ("vln_6db43b98_check", "CHECK (line_type IN ('material','component'))"),
                (
                    "vln_01f323c1_check",
                    "CHECK (line_type <> 'material' OR (mass_kg_per_unit IS NOT NULL AND num_nonnulls(material_key, material_text) = 1))",
                ),
                (
                    "vln_b17bacbc_check",
                    "CHECK (line_type <> 'component' OR (component_name IS NOT NULL AND pieces_per_unit IS NOT NULL AND mass_kg_per_unit IS NULL AND num_nonnulls(material_key, material_text) <= 1))",
                ),
                (
                    "vln_604d7fbd_check",
                    "CHECK (mass_kg_per_unit IS NULL OR (mass_kg_per_unit > 0 AND mass_kg_per_unit <= 100000))",
                ),
                (
                    "vln_35911aac_check",
                    "CHECK (pieces_per_unit IS NULL OR (pieces_per_unit > 0 AND pieces_per_unit <= 100000))",
                ),
                (
                    "vln_89098cda_check",
                    "CHECK (mass_kg_per_piece IS NULL OR (mass_kg_per_piece > 0 AND mass_kg_per_piece <= 100000))",
                ),
                (
                    "vln_017617b1_check",
                    "CHECK (upstream_pcf IS NULL OR (upstream_pcf >= 0 AND upstream_pcf <= 1000000))",
                ),
                (
                    "vln_a9a8a54a_check",
                    "CHECK (upstream_pcf IS NOT NULL OR (upstream_pds IS NULL AND upstream_gwp_basis IS NULL AND upstream_dqr_technological IS NULL))",
                ),
                (
                    "vln_c2329fec_check",
                    "CHECK (num_nulls(upstream_dqr_technological, upstream_dqr_geographical, upstream_dqr_temporal) IN (0,3))",
                ),
                (
                    "vln_d4185a12_check",
                    "CHECK (customer_supplied OR customer_supplied_disputed OR customer_part_id IS NULL)",
                ),
                (
                    "vln_d25121c1_check",
                    "CHECK (NOT (customer_supplied AND customer_supplied_disputed))",
                ),
                (
                    "vln_d6e48996_check",
                    "CHECK (origin_country IS NULL OR origin_country ~ '^[A-Z]{2}$')",
                ),
            ],
        ),
        grant_app_rights("suppliers_version_line", ["SELECT", "INSERT"]),
        add_check_constraints(
            "suppliers_site_year",
            [
                ("sy_90ef1e5d_check", "CHECK (data_year BETWEEN 2000 AND 2100)"),
            ],
        ),
        grant_app_rights(
            "suppliers_site_year",
            ["SELECT", "INSERT", "DELETE"],
            ["content", "lock_version", "updated_at", "updated_by_id"],
        ),
        add_check_constraints(
            "suppliers_site_year_version",
            [
                ("syv_f1998671_check", "CHECK (version >= 1)"),
                ("syv_90ef1e5d_check", "CHECK (data_year BETWEEN 2000 AND 2100)"),
                ("syv_7a81d956_check", "CHECK (evidence_count BETWEEN 0 AND 10)"),
                ("syv_d1f76374_check", "CHECK (country ~ '^[A-Z]{2}$')"),
                ("syv_a32722f8_check", "CHECK (input_mode IN ('consumption','site_values'))"),
                (
                    "syv_21d3eb64_check",
                    "CHECK (input_mode <> 'consumption' OR electricity_kwh IS NOT NULL)",
                ),
                (
                    "syv_f4274535_check",
                    "CHECK (input_mode <> 'consumption' OR scope1_basis = 'fuel_consumption')",
                ),
                (
                    "syv_31ea74d3_check",
                    "CHECK (input_mode <> 'site_values' OR (scope1_basis IN ('own_data_confirmed','unconfirmed') AND energy_upstream_complete IS FALSE AND gwp_basis IS NOT NULL))",
                ),
                ("syv_8b75f4f6_check", "CHECK (market_coverage_percent BETWEEN 0 AND 100)"),
                (
                    "syv_c1e1114c_check",
                    "CHECK (market_coverage_percent = 0 OR instrument_type IS NOT NULL)",
                ),
                (
                    "syv_58f20eae_check",
                    "CHECK (instrument_type IS NULL OR instrument_type IN ('energy_attribute_certificate','direct_contract','supplier_specific_rate'))",
                ),
                (
                    "syv_ef25eff6_check",
                    "CHECK (criteria_confirmed <@ ARRAY[1,2,3,4,5,6,7]::smallint[])",
                ),
                (
                    "syv_c6ab9330_check",
                    "CHECK (allocation_key IN ('mass','units','machine_hours'))",
                ),
                (
                    "syv_80b4e282_check",
                    "CHECK (total_output > 0 AND total_output <= 1000000000000)",
                ),
                ("syv_1aebb223_check", "CHECK (scrap_allowance_percent BETWEEN 0 AND 300)"),
                ("syv_762598c1_check", "CHECK (reference_period_end >= reference_period_start)"),
                (
                    "syv_131944ff_check",
                    "CHECK (market_answer IS NULL OR market_answer IN ('yes','no','unknown'))",
                ),
            ],
        ),
        grant_app_rights("suppliers_site_year_version", ["SELECT", "INSERT"]),
        same_org_fk(
            "suppliers_data_request_item",
            "data_request_id",
            "suppliers_data_request",
            name="suppliers_data_request_item_data_request_same_org_fk",
        ),
        same_org_fk(
            "suppliers_data_request_item",
            "prefill_source_version_id",
            "suppliers_dataset_version",
            name="suppliers_data_request_item_prefill_source_version_same_org_fk",
        ),
        same_org_fk(
            "suppliers_dataset_draft",
            "data_request_item_id",
            "suppliers_data_request_item",
            name="suppliers_dataset_draft_data_request_item_same_org_fk",
        ),
        same_org_fk(
            "suppliers_dataset_draft",
            "dataset_id",
            "suppliers_dataset",
            name="suppliers_dataset_draft_dataset_same_org_fk",
        ),
        same_org_fk(
            "suppliers_dataset_revocation",
            "dataset_id",
            "suppliers_dataset",
            name="suppliers_dataset_revocation_dataset_same_org_fk",
        ),
        same_org_fk(
            "suppliers_dataset_version",
            "dataset_id",
            "suppliers_dataset",
            name="suppliers_dataset_version_dataset_same_org_fk",
        ),
        same_org_fk(
            "suppliers_dataset_version",
            "data_request_item_id",
            "suppliers_data_request_item",
            name="suppliers_dataset_version_data_request_item_same_org_fk",
        ),
        same_org_fk(
            "suppliers_dataset_version",
            "site_year_version_id",
            "suppliers_site_year_version",
            name="suppliers_dataset_version_site_year_version_same_org_fk",
        ),
        same_org_fk(
            "suppliers_version_line",
            "dataset_version_id",
            "suppliers_dataset_version",
            name="suppliers_version_line_dataset_version_same_org_fk",
        ),
        same_org_fk(
            "suppliers_site_year_version",
            "site_year_id",
            "suppliers_site_year",
            name="suppliers_site_year_version_site_year_same_org_fk",
        ),
        migrations.RunSQL(
            sql=[
                "ALTER TABLE public.suppliers_data_request_item"
                " ADD CONSTRAINT suppliers_data_request_item_request_year_fk"
                " FOREIGN KEY (data_request_id, data_year)"
                " REFERENCES public.suppliers_data_request (id, data_year);"
            ],
            reverse_sql=[
                "ALTER TABLE public.suppliers_data_request_item"
                " DROP CONSTRAINT IF EXISTS suppliers_data_request_item_request_year_fk;"
            ],
        ),
    ]
