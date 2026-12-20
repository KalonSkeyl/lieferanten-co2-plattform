import uuid

import django.utils.timezone
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("occurred_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("actor_kind", models.CharField(max_length=6)),
                ("actor_user_id", models.UUIDField(blank=True, null=True)),
                ("actor_org_id", models.UUIDField(blank=True, null=True)),
                ("supplier_org_id", models.UUIDField(blank=True, null=True)),
                ("action", models.CharField(max_length=64)),
                ("object_type", models.CharField(max_length=64)),
                ("object_id", models.UUIDField(blank=True, null=True)),
                ("old", models.JSONField(blank=True, null=True)),
                ("new", models.JSONField(blank=True, null=True)),
                ("correlation_id", models.CharField(blank=True, max_length=64, null=True)),
            ],
            options={
                "db_table": "audit_event",
                "indexes": [
                    models.Index(
                        fields=["supplier_org_id", "occurred_at"], name="aud_a6c7b361_idx"
                    ),
                    models.Index(fields=["occurred_at"], name="aud_occurred_at_idx"),
                    models.Index(
                        fields=["object_type", "object_id"], name="aud_object_type_object_id_idx"
                    ),
                ],
            },
        ),
        add_check_constraints(
            "audit_event",
            [
                ("aud_971eb9a5_check", "CHECK (actor_kind IN ('user','system'))"),
                ("aud_88557a72_check", "CHECK ((actor_kind = 'system') = (actor_user_id IS NULL))"),
            ],
        ),
        grant_app_rights("audit_event", ["SELECT", "INSERT"]),
    ]
