"""ActorMiddleware of 06 8.1 (innermost): status of user and organization, session maximum,
actor, prefix gate (an answer, not an exception) and the ContextVar binding of Q-57."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

from django.contrib.auth import logout
from django.http import HttpRequest, HttpResponse

from co2platform.accounts.models import User
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, Role, bind_request_actor
from co2platform.platform.context import bind_setup_banner
from co2platform.platform.errors import NotFound
from co2platform.platform.rendering import redirect_to_login, render_error

GetResponse = Callable[[HttpRequest], HttpResponse]
LOGIN_AT_KEY: Final = "co2p_login_at"
UNCHECKED_PREFIXES: Final = ("/healthz/", "/readyz/", "/static/")
AREAS: Final = (("/operator/", OrgKind.OPERATOR), ("/supplier/", OrgKind.SUPPLIER))


def actor_for_user(user: User) -> Actor:
    return Actor(
        user_id=user.pk, org_id=user.org_id, org_kind=OrgKind(user.org.kind), role=Role(user.role)
    )


def mark_login(request: HttpRequest) -> None:
    """Start of the absolute session maximum (06 8.6); the login view calls it after login()."""
    request.session[LOGIN_AT_KEY] = int(time.time())


def _may_stay(request: HttpRequest, user: User) -> bool:
    started = request.session.get(LOGIN_AT_KEY)
    if not isinstance(started, int):
        return False
    fresh = time.time() - started <= limits.SESSION_ABSOLUTE_MAX.total_seconds()
    return fresh and user.status == "active" and user.org.status == "active"


class ActorMiddleware:
    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path.startswith(UNCHECKED_PREFIXES):
            return self.get_response(request)
        actor: Actor | None = None
        setup_open = False
        user = request.user
        if user.is_authenticated:
            if not isinstance(user, User) or not _may_stay(request, user):
                logout(request)
                return redirect_to_login(request)
            actor = actor_for_user(user)
            setup_open = actor.org_kind is OrgKind.OPERATOR and user.org.setup_completed_at is None
        for prefix, kind in AREAS:
            if request.path.startswith(prefix):
                if actor is None:
                    return redirect_to_login(request)
                if actor.org_kind is not kind:
                    return render_error(request, NotFound())
        with bind_request_actor(actor), bind_setup_banner(setup_open):
            return self.get_response(request)
