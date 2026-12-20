import uuid

from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Throttle",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("kind", models.CharField(max_length=24)),
                ("key_hash", models.BinaryField()),
                ("window_start", models.DateTimeField()),
                ("count", models.IntegerField(default=1)),
                ("last_at", models.DateTimeField()),
            ],
            options={
                "db_table": "accounts_throttle",
                "indexes": [models.Index(fields=["window_start"], name="thr_window_start_idx")],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("kind", "key_hash", "window_start"),
                        name="accounts_throttle_kind_key_hash_window_start_uniq",
                    )
                ],
            },
        ),
        add_check_constraints(
            "accounts_throttle",
            [
                (
                    "thr_ca2c29b0_check",
                    "CHECK (kind IN ('login_account_source','login_source','mail_address','request_source','redeem_token','redeem_source'))",
                ),
                ("thr_2091e894_check", "CHECK (count >= 1)"),
            ],
        ),
        grant_app_rights("accounts_throttle", ["SELECT", "INSERT", "UPDATE", "DELETE"]),
    ]
