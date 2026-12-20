import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

from co2platform.platform.migration_ops import add_check_constraints, grant_app_rights


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Organization",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("kind", models.CharField(max_length=8)),
                ("name", models.CharField(max_length=200)),
                ("status", models.CharField(default="active", max_length=12)),
                ("setup_completed_at", models.DateTimeField(blank=True, null=True)),
                ("deactivated_at", models.DateTimeField(blank=True, null=True)),
                ("deactivation_reason", models.CharField(blank=True, max_length=14, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "db_table": "accounts_organization",
                "indexes": [models.Index(fields=["kind", "status"], name="org_kind_status_idx")],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("kind", "operator")),
                        fields=("kind",),
                        name="accounts_organization_one_operator",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="User",
            fields=[
                (
                    "last_login",
                    models.DateTimeField(blank=True, null=True, verbose_name="last login"),
                ),
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("email", models.EmailField(max_length=254)),
                ("display_name", models.CharField(blank=True, default="", max_length=100)),
                ("role", models.CharField(max_length=16)),
                ("status", models.CharField(default="invited", max_length=8)),
                ("locked_by_kind", models.CharField(blank=True, max_length=8, null=True)),
                ("lock_reason", models.CharField(blank=True, max_length=24, null=True)),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("password", models.CharField(default="", max_length=128)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="users",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={
                "db_table": "accounts_user",
                "indexes": [models.Index(fields=["org", "status"], name="usr_org_id_status_idx")],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("status", "removed"), _negated=True),
                        fields=("email",),
                        name="accounts_user_email_live",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="Invitation",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("is_placeholder", models.BooleanField(default=False)),
                ("email", models.EmailField(blank=True, max_length=254, null=True)),
                ("role", models.CharField(blank=True, max_length=16, null=True)),
                ("token_hash", models.BinaryField(blank=True, null=True)),
                ("status", models.CharField(default="open", max_length=10)),
                ("expires_at", models.DateTimeField()),
                ("revoke_reason", models.CharField(blank=True, max_length=18, null=True)),
                ("link_shown_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "org",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invitations",
                        to="accounts.organization",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invitations",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "conflict_user",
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
                    "supersedes",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.invitation",
                    ),
                ),
                (
                    "chain_issuer",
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
                    "reissue_of",
                    models.ForeignKey(
                        blank=True,
                        db_index=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="accounts.invitation",
                    ),
                ),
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
            ],
            options={
                "db_table": "accounts_invitation",
                "indexes": [
                    models.Index(fields=["org", "status"], name="inv_org_id_status_idx"),
                    models.Index(fields=["user"], name="inv_user_id_idx"),
                    models.Index(fields=["expires_at"], name="inv_expires_at_idx"),
                    models.Index(
                        condition=models.Q(("status", "open")),
                        fields=["chain_issuer"],
                        name="inv_e127a026_idx",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("token_hash",), name="accounts_invitation_token_hash_uniq"
                    ),
                    models.UniqueConstraint(
                        fields=("supersedes",), name="accounts_invitation_supersedes_id_uniq"
                    ),
                ],
            },
        ),
        add_check_constraints(
            "accounts_organization",
            [
                ("org_606f09ce_check", "CHECK (kind IN ('operator','supplier'))"),
                ("org_23a78a6b_check", "CHECK (status IN ('active','deactivated'))"),
                ("org_3c5a7443_check", "CHECK (kind = 'operator' OR setup_completed_at IS NULL)"),
                ("org_5cefda04_check", "CHECK (kind = 'supplier' OR status = 'active')"),
                (
                    "org_ca1943eb_check",
                    "CHECK ((status = 'deactivated') = (deactivated_at IS NOT NULL))",
                ),
                (
                    "org_f5d30b7a_check",
                    "CHECK ((status = 'deactivated') = (deactivation_reason IS NOT NULL))",
                ),
                (
                    "org_b501e726_check",
                    "CHECK (deactivation_reason IS NULL OR deactivation_reason IN ('contract_ended','duplicate','security','other'))",
                ),
            ],
        ),
        add_check_constraints(
            "accounts_user",
            [
                (
                    "usr_b89a182a_check",
                    "CHECK (role IN ('operator_admin','operator_member','supplier_admin','supplier_member'))",
                ),
                (
                    "usr_baa6d28a_check",
                    "CHECK (status IN ('created','invited','active','locked','removed'))",
                ),
                (
                    "usr_89844b79_check",
                    "CHECK ((status = 'locked') = (locked_by_kind IS NOT NULL))",
                ),
                (
                    "usr_0a9de059_check",
                    "CHECK (locked_by_kind IS NULL OR locked_by_kind IN ('operator','supplier'))",
                ),
                ("usr_1d1de744_check", "CHECK ((status = 'locked') = (lock_reason IS NOT NULL))"),
                (
                    "usr_67fe048c_check",
                    "CHECK (lock_reason IS NULL OR lock_reason IN ('security_incident','link_shared','no_longer_responsible','other'))",
                ),
                ("usr_b292cc59_check", "CHECK (email = lower(email))"),
            ],
        ),
        add_check_constraints(
            "accounts_invitation",
            [
                (
                    "inv_df522cb2_check",
                    "CHECK (status IN ('open','redeemed','revoked','superseded','removed'))",
                ),
                ("inv_6563bca9_check", "CHECK (is_placeholder = (user_id IS NULL))"),
                ("inv_5d1c2aaa_check", "CHECK (is_placeholder = (token_hash IS NULL))"),
                (
                    "inv_d1b29161_check",
                    "CHECK (is_placeholder = (email IS NOT NULL AND role IS NOT NULL))",
                ),
                ("inv_11652471_check", "CHECK (is_placeholder OR status <> 'removed')"),
                ("inv_eee5511e_check", "CHECK (NOT is_placeholder OR status <> 'redeemed')"),
                (
                    "inv_124dfcdc_check",
                    "CHECK (token_hash IS NULL OR octet_length(token_hash) = 32)",
                ),
                (
                    "inv_2a6714f5_check",
                    "CHECK (role IS NULL OR role IN ('supplier_admin','supplier_member'))",
                ),
                (
                    "inv_6b822bec_check",
                    "CHECK ((status = 'revoked') = (revoke_reason IS NOT NULL))",
                ),
                (
                    "inv_f89c5ad3_check",
                    "CHECK (revoke_reason IS NULL OR revoke_reason IN ('manual','first_admin_active','issuer_removed','org_deactivated'))",
                ),
                ("inv_71e34ce0_check", "CHECK (reissue_of_id IS NULL OR supersedes_id IS NULL)"),
                ("inv_2cd07dbb_check", "CHECK (expires_at <= created_at + interval '14 days')"),
            ],
        ),
        grant_app_rights("accounts_organization", ["SELECT", "INSERT", "UPDATE"]),
        grant_app_rights("accounts_user", ["SELECT", "INSERT", "UPDATE"]),
        grant_app_rights("accounts_invitation", ["SELECT", "INSERT", "UPDATE"]),
    ]
