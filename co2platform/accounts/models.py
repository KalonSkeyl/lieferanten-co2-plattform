"""Account tables of package 0 and the throttle table of package 1 (04 3.4, 06 17.3 Nr. 16);
no RLS (02 IS-14)."""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Organization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    kind = models.CharField(max_length=8)
    name = models.CharField(max_length=200)
    status = models.CharField(max_length=12, default="active")
    setup_completed_at = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivation_reason = models.CharField(max_length=14, null=True, blank=True)  # noqa: DJ001
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "accounts_organization"
        indexes = (models.Index(fields=["kind", "status"], name="org_kind_status_idx"),)
        constraints = (
            models.UniqueConstraint(
                fields=["kind"],
                condition=Q(kind="operator"),
                name="accounts_organization_one_operator",
            ),
        )

    def __str__(self) -> str:
        return self.name


class User(AbstractBaseUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    org = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="users", db_index=False
    )
    email = models.EmailField(max_length=254)
    display_name = models.CharField(max_length=100, default="", blank=True)
    role = models.CharField(max_length=16)
    status = models.CharField(max_length=8, default="invited")
    locked_by_kind = models.CharField(max_length=8, null=True, blank=True)  # noqa: DJ001
    lock_reason = models.CharField(max_length=24, null=True, blank=True)  # noqa: DJ001
    activated_at = models.DateTimeField(null=True, blank=True)
    password = models.CharField(max_length=128, default="")
    created_at = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    class Meta:
        db_table = "accounts_user"
        indexes = (models.Index(fields=["org", "status"], name="usr_org_id_status_idx"),)
        constraints = (
            models.UniqueConstraint(
                fields=["email"], condition=~Q(status="removed"), name="accounts_user_email_live"
            ),
        )

    def __str__(self) -> str:
        return self.email

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.email = self.email.lower()
        super().save(*args, **kwargs)


class Invitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    org = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="invitations", db_index=False
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invitations",
        db_index=False,
    )
    is_placeholder = models.BooleanField(default=False)
    email = models.EmailField(max_length=254, null=True, blank=True)  # noqa: DJ001
    role = models.CharField(max_length=16, null=True, blank=True)  # noqa: DJ001
    conflict_user = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    token_hash = models.BinaryField(null=True, blank=True)
    status = models.CharField(max_length=10, default="open")
    expires_at = models.DateTimeField()
    supersedes = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    revoke_reason = models.CharField(max_length=18, null=True, blank=True)  # noqa: DJ001
    chain_issuer = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    reissue_of = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    link_shown_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        User, on_delete=models.PROTECT, null=True, blank=True, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "accounts_invitation"
        indexes = (
            models.Index(fields=["org", "status"], name="inv_org_id_status_idx"),
            models.Index(fields=["user"], name="inv_user_id_idx"),
            models.Index(fields=["expires_at"], name="inv_expires_at_idx"),
            models.Index(
                fields=["chain_issuer"], condition=Q(status="open"), name="inv_e127a026_idx"
            ),
        )
        constraints = (
            models.UniqueConstraint(
                fields=["token_hash"], name="accounts_invitation_token_hash_uniq"
            ),
            models.UniqueConstraint(
                fields=["supersedes"], name="accounts_invitation_supersedes_id_uniq"
            ),
        )

    def __str__(self) -> str:
        return f"{self.status} invitation {self.id}"


class Throttle(models.Model):
    """Counter per kind, key HMAC and window (06 8.6); written only by platform.counters."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    kind = models.CharField(max_length=24)
    key_hash = models.BinaryField()
    window_start = models.DateTimeField()
    count = models.IntegerField(default=1)
    last_at = models.DateTimeField()

    class Meta:
        db_table = "accounts_throttle"
        indexes = (models.Index(fields=["window_start"], name="thr_window_start_idx"),)
        constraints = (
            models.UniqueConstraint(
                fields=("kind", "key_hash", "window_start"),
                name="accounts_throttle_kind_key_hash_window_start_uniq",
            ),
        )

    def __str__(self) -> str:
        return f"{self.kind} {self.window_start:%Y-%m-%d %H:%M}"
