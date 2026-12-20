"""Login backend of 06 8.1: email and password; only active users of active organizations.

User has no manager with get_by_natural_key, so authenticate is written out here.
"""

from __future__ import annotations

from typing import Any

from django.contrib.auth.backends import ModelBackend as DjangoModelBackend
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest

from co2platform.accounts.models import User


class ModelBackend(DjangoModelBackend):
    def authenticate(
        self,
        request: HttpRequest | None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> User | None:
        if username is None or password is None:
            return None
        user = (
            User.objects.select_related("org")
            .filter(email=username.strip().lower())
            .exclude(status="removed")
            .first()
        )
        if user is None or not user.password or not user.has_usable_password():
            # The same hashing work for an unknown address and for a user without a password (an
            # invited user has the empty string, which has_usable_password() still accepts) as
            # for a known one (02 OR-1, K77-08).
            User().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None

    def user_can_authenticate(self, user: AbstractBaseUser | AnonymousUser | None) -> bool:
        return isinstance(user, User) and user.status == "active" and user.org.status == "active"

    def get_user(self, user_id: Any) -> User | None:
        """User and organization in one query; ActorMiddleware checks both statuses."""
        return User.objects.select_related("org").filter(pk=user_id).first()
