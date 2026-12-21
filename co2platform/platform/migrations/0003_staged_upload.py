import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("accounts", "0002_throttle"),
        ("platform", "0002_django_table_grants"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="StagedUpload",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("kind", models.CharField(max_length=24)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("expires_at", models.DateTimeField()),
                ("size", models.IntegerField()),
                ("sha256", models.BinaryField()),
                ("content", models.BinaryField()),
                (
                    "created_by",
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
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "platform_staged_upload",
                "indexes": [
                    models.Index(fields=["created_by", "kind"], name="upl_created_by_id_kind_idx"),
                    models.Index(fields=["expires_at"], name="upl_expires_at_idx"),
                ],
            },
        ),
        add_check_constraints(
            "platform_staged_upload",
            [
                (
                    "upl_47b0b636_check",
                    "CHECK (kind IN ('erp_master','erp_purchases','invitations','request_quantities','factors','supplier_values','supplier_site_years'))",
                ),
                ("upl_c4bde91e_check", "CHECK (size BETWEEN 1 AND 10000000)"),
                ("upl_fc5858e9_check", "CHECK (octet_length(sha256) = 32)"),
                (
                    "upl_8d8aa520_check",
                    "CHECK ((kind IN ('supplier_values','supplier_site_years')) = (supplier_org_id IS NOT NULL))",
                ),
                ("upl_4e63a7b8_check", "CHECK (expires_at <= created_at + interval '60 minutes')"),
            ],
        ),
        grant_app_rights("platform_staged_upload", ["SELECT", "INSERT", "UPDATE", "DELETE"]),
    ]
