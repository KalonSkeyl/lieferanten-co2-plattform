"""Test data of package 0 (06 13.6 Nr. 4): only example.test addresses and invented names."""

from __future__ import annotations

import time
from typing import Final

from django.contrib.auth.hashers import make_password
from django.db.models.functions import Now
from django.test import Client

from co2platform.accounts.middleware import LOGIN_AT_KEY
from co2platform.accounts.models import Organization, User

PASSWORD: Final = "pferd-batterie-heftklammer-korrekt"


def operator_org() -> Organization:
    return Organization.objects.create(kind="operator", name="Betreiber Test")


def supplier_org(name: str = "Lieferant Test") -> Organization:
    return Organization.objects.create(kind="supplier", name=name)


def active_user(org: Organization, *, role: str, email: str) -> User:
    user = User.objects.create(
        org=org, email=email, role=role, status="active", password=make_password(PASSWORD)
    )
    User.objects.filter(pk=user.pk).update(activated_at=Now())
    return user


def log_in(client: Client, user: User) -> None:
    """force_login plus the login time that the session maximum reads (accounts.middleware)."""
    client.force_login(user)
    session = client.session
    session[LOGIN_AT_KEY] = int(time.time())
    session.save()
