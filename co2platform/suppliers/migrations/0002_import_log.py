import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_setup"),
        ("suppliers", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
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
                "db_table": "suppliers_import_log",
                "indexes": [
                    models.Index(
                        fields=["supplier_org", "kind", "-recorded_at"], name="simp_80711691_idx"
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("import_id", "version"),
                        name="suppliers_import_log_import_id_version_uniq",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(
                            (
                                "state__in",
                                [
                                    "applied",
                                    "applied_no_changes",
                                    "discarded",
                                    "expired",
                                    "invalid",
                                ],
                            )
                        ),
                        fields=("import_id",),
                        name="suppliers_import_log_final",
                    ),
                ],
            },
        ),
        add_check_constraints(
            "suppliers_import_log",
            [
                ("simp_f1998671_check", "CHECK (version >= 1)"),
                (
                    "simp_f7402cdd_check",
                    "CHECK (state IN ('invalid','validated','applied','applied_no_changes','discarded','expired'))",
                ),
                (
                    "simp_244fe229_check",
                    "CHECK (kind IN ('supplier_values','supplier_site_years'))",
                ),
            ],
        ),
        grant_app_rights("suppliers_import_log", ["SELECT", "INSERT"]),
    ]
