import uuid

import django.contrib.postgres.fields
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_throttle"),
    ]

    operations = [
        migrations.CreateModel(
            name="OperatorPublic",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("company_name", models.CharField(max_length=200)),
                ("contact_label", models.CharField(max_length=100)),
                ("contact_email", models.CharField(max_length=254)),
                ("privacy_url", models.CharField(blank=True, max_length=500, null=True)),
                ("commitments_text", models.CharField(blank=True, max_length=4000, null=True)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "accounts_operator_public",
                "constraints": [
                    models.UniqueConstraint(
                        models.Value(True), name="accounts_operator_public_single"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="Configuration",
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
                ("company_name", models.CharField(max_length=200)),
                (
                    "company_ids",
                    django.contrib.postgres.fields.ArrayField(
                        base_field=models.CharField(max_length=200)
                    ),
                ),
                ("company_domain", models.CharField(max_length=253)),
                ("default_country", models.CharField(default="DE", max_length=2)),
                ("contact_email", models.CharField(max_length=254)),
                ("contact_label", models.CharField(max_length=100)),
                ("top_supplier_n", models.SmallIntegerField(default=20)),
                ("hotspot_n", models.SmallIntegerField(default=5)),
                ("deviation_threshold_percent", models.SmallIntegerField(default=30)),
                ("request_due_days_default", models.SmallIntegerField(default=42)),
                ("secondary_sources_checked", models.BooleanField(default=False)),
                ("privacy_url", models.CharField(blank=True, max_length=500, null=True)),
                ("commitments_text", models.CharField(blank=True, max_length=4000, null=True)),
                ("commitments_confirmed_at", models.DateTimeField(blank=True, null=True)),
                ("invitations_per_org_day", models.SmallIntegerField(default=20)),
                ("invitation_resend_max", models.SmallIntegerField(default=3)),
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
                "db_table": "accounts_configuration",
                "constraints": [
                    models.UniqueConstraint(
                        fields=("version",), name="accounts_configuration_version_uniq"
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="SetupStep",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("step", models.CharField(max_length=4)),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now)),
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
                "db_table": "accounts_setup_step",
                "indexes": [models.Index(fields=["step"], name="stp_step_idx")],
            },
        ),
        add_check_constraints(
            "accounts_configuration",
            [
                ("cfg_f1998671_check", "CHECK (version >= 1)"),
                ("cfg_d2a81563_check", "CHECK (default_country ~ '^[A-Z]{2}$')"),
                ("cfg_bac1422b_check", "CHECK (cardinality(company_ids) BETWEEN 1 AND 5)"),
                ("cfg_77b6dadf_check", "CHECK (top_supplier_n BETWEEN 1 AND 150)"),
                ("cfg_8cc5934b_check", "CHECK (hotspot_n BETWEEN 1 AND 50)"),
                ("cfg_bb15a11b_check", "CHECK (deviation_threshold_percent BETWEEN 1 AND 100)"),
                ("cfg_97f4177f_check", "CHECK (request_due_days_default BETWEEN 7 AND 365)"),
                (
                    "cfg_34af07f6_check",
                    "CHECK (company_domain ~ '^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$')",
                ),
            ],
        ),
        grant_app_rights("accounts_configuration", ["SELECT", "INSERT"]),
        grant_app_rights("accounts_operator_public", ["SELECT", "INSERT", "UPDATE"]),
        add_check_constraints(
            "accounts_setup_step",
            [
                ("stp_2b42e5fc_check", "CHECK (step IN ('E1','E2','E3'))"),
            ],
        ),
        grant_app_rights("accounts_setup_step", ["SELECT", "INSERT"]),
    ]
