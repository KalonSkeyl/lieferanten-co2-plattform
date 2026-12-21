import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("accounts", "0003_setup"),
        ("factors", "0002_import_log"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Bom",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "erp_bom",
            },
        ),
        migrations.CreateModel(
            name="BomVersion",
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
                ("base_quantity", models.DecimalField(decimal_places=6, default=1, max_digits=13)),
                ("import_log_id", models.UUIDField(blank=True, null=True)),
                (
                    "bom",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="erp.bom",
                    ),
                ),
            ],
            options={
                "db_table": "erp_bom_version",
            },
        ),
        migrations.CreateModel(
            name="ImportLog",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("import_id", models.UUIDField()),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
                ("kind", models.CharField(max_length=24)),
                ("state", models.CharField(max_length=20)),
                ("staged_upload_id", models.UUIDField(blank=True, null=True)),
                ("file_name", models.CharField(max_length=100)),
                ("file_size", models.IntegerField()),
                ("row_count", models.IntegerField(default=0)),
                ("sha256", models.BinaryField()),
                ("fingerprint", models.BinaryField(blank=True, null=True)),
                ("previous_applied_import_id", models.UUIDField(blank=True, null=True)),
                ("counts", models.JSONField(default=dict)),
                ("report", models.JSONField(default=list)),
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
                "db_table": "erp_import_log",
            },
        ),
        migrations.CreateModel(
            name="Part",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("part_no", models.CharField(max_length=40)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "erp_part",
                "constraints": [
                    models.UniqueConstraint(fields=("part_no",), name="erp_part_part_no_uniq")
                ],
            },
        ),
        migrations.CreateModel(
            name="BomPosition",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("pos_no", models.IntegerField()),
                ("quantity", models.DecimalField(decimal_places=6, max_digits=13)),
                ("unit", models.CharField(max_length=3)),
                (
                    "bom_version",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="positions",
                        to="erp.bomversion",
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
            ],
            options={
                "db_table": "erp_bom_position",
            },
        ),
        migrations.AddField(
            model_name="bom",
            name="owner_part",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="erp.part",
            ),
        ),
        migrations.CreateModel(
            name="PartPurchase",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("year", models.SmallIntegerField()),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
                ("quantity", models.DecimalField(decimal_places=6, default=0, max_digits=16)),
                ("value_eur", models.DecimalField(decimal_places=2, default=0, max_digits=15)),
                ("import_log_id", models.UUIDField(blank=True, null=True)),
                (
                    "part",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="erp.part",
                    ),
                ),
            ],
            options={
                "db_table": "erp_part_purchase",
            },
        ),
        migrations.CreateModel(
            name="PartVersion",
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
                ("part_type", models.CharField(max_length=9)),
                ("name", models.CharField(max_length=200)),
                ("base_unit", models.CharField(max_length=3)),
                (
                    "kg_per_base_unit",
                    models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True),
                ),
                ("supplier_no", models.CharField(blank=True, max_length=40, null=True)),
                ("supplier_part_no", models.CharField(blank=True, max_length=40, null=True)),
                ("import_log_id", models.UUIDField(blank=True, null=True)),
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
                        related_name="versions",
                        to="erp.part",
                    ),
                ),
            ],
            options={
                "db_table": "erp_part_version",
            },
        ),
        migrations.CreateModel(
            name="Product",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("product_no", models.CharField(max_length=40)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "erp_product",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("product_no",), name="erp_product_product_no_uniq"
                    )
                ],
            },
        ),
        migrations.AddField(
            model_name="bom",
            name="owner_product",
            field=models.ForeignKey(
                blank=True,
                db_index=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="erp.product",
            ),
        ),
        migrations.CreateModel(
            name="ProductVersion",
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
                ("name_company", models.CharField(max_length=200)),
                ("description", models.CharField(max_length=1000)),
                ("import_log_id", models.UUIDField(blank=True, null=True)),
                (
                    "product",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="versions",
                        to="erp.product",
                    ),
                ),
            ],
            options={
                "db_table": "erp_product_version",
            },
        ),
        migrations.CreateModel(
            name="SupplierNumber",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("supplier_no", models.CharField(max_length=40)),
                ("version", models.IntegerField()),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("deleted", models.BooleanField(default=False)),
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
                "db_table": "erp_supplier_number",
            },
        ),
        migrations.CreateModel(
            name="SupplierVersion",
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
                ("name", models.CharField(max_length=200)),
                ("country", models.CharField(max_length=2)),
                ("is_material_producer", models.BooleanField(default=False)),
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
                "db_table": "erp_supplier_version",
            },
        ),
        migrations.AddConstraint(
            model_name="bomversion",
            constraint=models.UniqueConstraint(
                fields=("bom", "version"), name="erp_bom_version_bom_id_version_uniq"
            ),
        ),
        migrations.AddIndex(
            model_name="importlog",
            index=models.Index(fields=["kind", "-recorded_at"], name="eimp_kind_recorded_at_idx"),
        ),
        migrations.AddConstraint(
            model_name="importlog",
            constraint=models.UniqueConstraint(
                fields=("import_id", "version"), name="erp_import_log_import_id_version_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="importlog",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    (
                        "state__in",
                        ["applied", "applied_no_changes", "discarded", "expired", "invalid"],
                    )
                ),
                fields=("import_id",),
                name="erp_import_log_final",
            ),
        ),
        migrations.AddIndex(
            model_name="bomposition",
            index=models.Index(fields=["part"], name="bomp_part_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="bomposition",
            constraint=models.UniqueConstraint(
                fields=("bom_version", "pos_no"), name="erp_bom_position_bom_version_id_pos_no_uniq"
            ),
        ),
        migrations.AddIndex(
            model_name="partpurchase",
            index=models.Index(fields=["year", "part"], name="pur_year_part_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="partpurchase",
            constraint=models.UniqueConstraint(
                fields=("part", "year", "version"),
                name="erp_part_purchase_part_id_year_version_uniq",
            ),
        ),
        migrations.AddIndex(
            model_name="partversion",
            index=models.Index(fields=["supplier_no", "part"], name="prtv_supplier_no_part_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="partversion",
            constraint=models.UniqueConstraint(
                fields=("part", "version"), name="erp_part_version_part_id_version_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="bom",
            constraint=models.UniqueConstraint(
                fields=("owner_product",), name="erp_bom_owner_product_id_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="bom",
            constraint=models.UniqueConstraint(
                fields=("owner_part",), name="erp_bom_owner_part_id_uniq"
            ),
        ),
        migrations.AddConstraint(
            model_name="productversion",
            constraint=models.UniqueConstraint(
                fields=("product", "version"), name="erp_product_version_product_id_version_uniq"
            ),
        ),
        migrations.AddIndex(
            model_name="suppliernumber",
            index=models.Index(fields=["supplier_org"], name="supno_supplier_org_id_idx"),
        ),
        migrations.AddConstraint(
            model_name="suppliernumber",
            constraint=models.UniqueConstraint(
                fields=("supplier_no", "version"),
                name="erp_supplier_number_supplier_no_version_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="supplierversion",
            constraint=models.UniqueConstraint(
                fields=("supplier_org", "version"),
                name="erp_supplier_version_supplier_org_id_version_uniq",
            ),
        ),
        grant_app_rights("erp_product", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_product_version",
            [
                ("prdv_f1998671_check", "CHECK (version >= 1)"),
                ("prdv_6eabe3fd_check", "CHECK (description <> '')"),
            ],
        ),
        grant_app_rights("erp_product_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_part",
            [
                ("prt_844123e8_check", "CHECK (part_no ~ '^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$')"),
            ],
        ),
        grant_app_rights("erp_part", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_part_version",
            [
                ("prtv_f1998671_check", "CHECK (version >= 1)"),
                ("prtv_87a458d1_check", "CHECK (part_type IN ('purchased','assembly'))"),
                ("prtv_5bff508a_check", "CHECK (base_unit IN ('H87','KGM','MTR','MTK','LTR'))"),
                (
                    "prtv_b32ced45_check",
                    "CHECK (kg_per_base_unit > 0 AND kg_per_base_unit <= 100000)",
                ),
                (
                    "prtv_ed3d41dc_check",
                    "CHECK (part_type = 'purchased' OR (supplier_no IS NULL AND base_unit = 'H87'))",
                ),
            ],
        ),
        grant_app_rights("erp_part_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_bom",
            [
                ("bom_ce6ec1fe_check", "CHECK (num_nonnulls(owner_product_id, owner_part_id) = 1)"),
            ],
        ),
        grant_app_rights("erp_bom", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_bom_version",
            [
                ("bomv_f1998671_check", "CHECK (version >= 1)"),
                ("bomv_d2b95b70_check", "CHECK (base_quantity > 0 AND base_quantity <= 1000000)"),
            ],
        ),
        grant_app_rights("erp_bom_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_bom_position",
            [
                ("bomp_fc98dd08_check", "CHECK (pos_no BETWEEN 1 AND 99999)"),
                ("bomp_15ec8d84_check", "CHECK (quantity > 0 AND quantity <= 1000000)"),
                ("bomp_32e207fe_check", "CHECK (unit IN ('H87','KGM','MTR','MTK','LTR'))"),
            ],
        ),
        grant_app_rights("erp_bom_position", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_part_purchase",
            [
                ("pur_f1998671_check", "CHECK (version >= 1)"),
                ("pur_b8e9651d_check", "CHECK (year BETWEEN 2000 AND 2100)"),
                ("pur_b412feab_check", "CHECK (quantity >= 0 AND quantity <= 1000000000)"),
                ("pur_fa90b866_check", "CHECK (value_eur >= 0 AND value_eur <= 1000000000000)"),
            ],
        ),
        grant_app_rights("erp_part_purchase", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_supplier_version",
            [
                ("supv_f1998671_check", "CHECK (version >= 1)"),
                ("supv_d1f76374_check", "CHECK (country ~ '^[A-Z]{2}$')"),
            ],
        ),
        grant_app_rights("erp_supplier_version", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_supplier_number",
            [
                ("supno_f1998671_check", "CHECK (version >= 1)"),
                (
                    "supno_ca47d3bb_check",
                    "CHECK (supplier_no ~ '^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$')",
                ),
            ],
        ),
        grant_app_rights("erp_supplier_number", ["SELECT", "INSERT"]),
        add_check_constraints(
            "erp_import_log",
            [
                ("eimp_f1998671_check", "CHECK (version >= 1)"),
                (
                    "eimp_f7402cdd_check",
                    "CHECK (state IN ('invalid','validated','applied','applied_no_changes','discarded','expired'))",
                ),
                (
                    "eimp_96333f29_check",
                    "CHECK (kind IN ('erp_master','erp_purchases','invitations','request_quantities'))",
                ),
            ],
        ),
        grant_app_rights("erp_import_log", ["SELECT", "INSERT"]),
    ]
