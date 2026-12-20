"""Views of the accounts area (06 9.1); database access only through services and selectors."""

from __future__ import annotations

from typing import Final

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from co2platform.accounts.forms import LoginForm
from co2platform.accounts.middleware import actor_for_user, mark_login
from co2platform.accounts.models import User
from co2platform.accounts.selectors import organization_name
from co2platform.platform.access import Actor, OrgKind, current_actor, require_actor
from co2platform.platform.rendering import redirect_after_post, render_page

LOGIN_FAILED: Final = "E-Mail-Adresse oder Passwort ist nicht richtig."
OPERATOR_HOME: Final = "/operator/organizations/"
SUPPLIER_HOME: Final = "/supplier/"


def home_url(actor: Actor) -> str:
    return OPERATOR_HOME if actor.org_kind is OrgKind.OPERATOR else SUPPLIER_HOME


def safe_next(request: HttpRequest) -> str | None:
    """`next` only on this host, starting with one slash and outside /account/ (06 8.6)."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    allowed = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    local = target.startswith("/") and not target.startswith("//")
    if allowed and local and not target.startswith("/account/"):
        return target
    return None


@require_GET
def home(request: HttpRequest) -> HttpResponse:
    actor = current_actor.get()
    return HttpResponseRedirect(settings.LOGIN_URL if actor is None else home_url(actor))


@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    actor = current_actor.get()
    if actor is not None:
        return HttpResponseRedirect(home_url(actor))
    form = LoginForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        user = authenticate(
            request,
            username=request.POST.get("email", ""),
            password=request.POST.get("password", ""),
        )
        if isinstance(user, User):
            login(request, user)
            mark_login(request)
            return redirect_after_post(
                request, safe_next(request) or home_url(actor_for_user(user))
            )
        form.add_error(None, LOGIN_FAILED)
        status = 422
    context = {"form": form, "next": request.POST.get("next") or request.GET.get("next", "")}
    return render_page(
        request,
        "accounts/login.html",
        context,
        fragment="accounts/_login_fields.html",
        status=status,
    )


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    logout(request)
    return redirect_after_post(request, settings.LOGIN_URL)


@require_GET
def operator_home(request: HttpRequest) -> HttpResponse:
    return HttpResponseRedirect(OPERATOR_HOME)


@require_GET
def supplier_home(request: HttpRequest) -> HttpResponse:
    name = organization_name(require_actor())
    return render_page(request, "accounts/supplier_home.html", {"org_name": name})
