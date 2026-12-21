"""Views of the accounts area (06 9.1); database access only through services and selectors."""

from __future__ import annotations

import math
import time
import uuid
from datetime import datetime
from typing import Final

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from co2platform.accounts.administration import change_org_status, change_user_status
from co2platform.accounts.forms import (
    ChangePasswordForm,
    InviteForm,
    LoginForm,
    NewPasswordForm,
    OrganizationForm,
    PasswordResetRequestForm,
    SettingsForm,
    SetupForm,
    StatusChangeForm,
    password_probe,
)
from co2platform.accounts.labels import (
    DEACTIVATION_REASON_LABELS,
    LOCK_REASON_LABELS,
    ORG_STATUS_LABELS,
    USER_STATUS_LABELS,
)
from co2platform.accounts.middleware import actor_for_user, mark_login
from co2platform.accounts.models import User
from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import (
    invitation_for_setup,
    invite_target,
    list_organizations,
    list_users,
    org_status_target,
    organization_name,
    reset_target,
    status_change_target,
)
from co2platform.accounts.services import (
    ResetGrant,
    change_password,
    create_supplier_org,
    invite_supplier_user,
    open_invitation_id,
    open_reset_link,
    redeem_invitation,
    request_password_reset,
    reset_password,
)
from co2platform.accounts.setup import checklist, save_operator_config, settings_page
from co2platform.accounts.throttle import (
    client_source,
    forget_login,
    login_refused_until,
    password_check_refused_until,
    reset_mail_allowed,
    reset_request_refused_until,
)
from co2platform.accounts.user_actions import (
    ACTION_LABELS,
    ORG_ACTION_LABELS,
    OrgAction,
    UserAction,
    is_self,
)
from co2platform.platform import limits
from co2platform.platform.access import Actor, OrgKind, current_actor, require_actor
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.platform.formfields import add_violations
from co2platform.platform.middleware import own_transactions
from co2platform.platform.rendering import (
    redirect_after_post,
    redirect_to_login,
    render_page,
    replace_whole_page,
)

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


def throttled(request: HttpRequest, until: datetime, now: datetime) -> HttpResponse:
    """429 page of 03 D.3 with the end as HH:MM and Retry-After in seconds (06 8.6 Nr. 4)."""
    page = render_page(request, "accounts/throttled.html", {"until": until}, status=429)
    page["Retry-After"] = str(max(1, math.ceil((until - now).total_seconds())))
    return replace_whole_page(request, page)


@own_transactions
@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    """The counters commit in their own transaction before the password is hashed (06 8.6)."""
    actor = current_actor.get()
    if actor is not None:
        return HttpResponseRedirect(home_url(actor))
    form = LoginForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        email = request.POST.get("email", "")
        source = client_source(request)
        now = timezone.now()
        until = login_refused_until(email, source, now)
        if until is not None:
            return throttled(request, until, now)
        user = authenticate(request, username=email, password=request.POST.get("password", ""))
        if isinstance(user, User):
            forget_login(email, source)
            login(request, user)
            mark_login(request)
            request.session.pop(SESSION_RESET, None)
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


REDEEMED: Final = "Ihr Zugang ist eingerichtet. Melden Sie sich jetzt mit Ihrem neuen Passwort an."
SESSION_INVITATION: Final = "co2p_invitation_id"


@require_GET
def organization_list(request: HttpRequest) -> HttpResponse:
    context = {"organizations": list_organizations(require_actor())}
    return render_page(request, "accounts/organization_list.html", context)


@require_http_methods(["GET", "POST"])
def organization_create(request: HttpRequest) -> HttpResponse:
    actor = require_actor()
    authorize(actor, "RZ-03")
    form = OrganizationForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        try:
            org_id = create_supplier_org(actor, name=request.POST.get("name", ""))
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        else:
            return redirect_after_post(request, reverse("accounts:user-invite", args=[org_id]))
    return render_page(
        request,
        "accounts/organization_form.html",
        {"form": form},
        fragment="accounts/_organization_fields.html",
        status=status,
    )


@require_http_methods(["GET", "POST"])
def user_invite(request: HttpRequest, org_id: uuid.UUID) -> HttpResponse:
    actor = require_actor()
    target = invite_target(actor, org_id)
    posted = request.POST if request.method == "POST" else None
    form = InviteForm(posted, admin_required=target.admin_required)
    status = 200
    if request.method == "POST":
        try:
            result = invite_supplier_user(
                actor,
                org_id=org_id,
                email=request.POST.get("email", ""),
                role=request.POST.get("role", ""),
            )
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        except Conflict as error:
            form.add_error(None, error.text)
            status = error.status
        else:
            # The answer names the address; the token goes out only in the mail (Plan P03 D9).
            return render_page(
                request,
                "accounts/invite_result.html",
                {"result": result},
                fragment="accounts/_invite_result.html",
            )
    return render_page(
        request,
        "accounts/invite_form.html",
        {"form": form, "target": target, "validity_days": limits.INVITATION_VALIDITY.days},
        fragment="accounts/_invite_fields.html",
        status=status,
    )


def _no_referrer(response: HttpResponse) -> HttpResponse:
    response["Referrer-Policy"] = "no-referrer"
    return response


def _invalid_link(request: HttpRequest) -> HttpResponse:
    page = render_page(request, "accounts/invitation_invalid.html", {}, status=404)
    return _no_referrer(replace_whole_page(request, page))


def _log_out_first(request: HttpRequest) -> HttpResponse:
    page = render_page(request, "accounts/invitation_logout_first.html", {}, status=409)
    return _no_referrer(replace_whole_page(request, page))


@require_GET
def invitation_open(request: HttpRequest, token: str) -> HttpResponse:
    if current_actor.get() is not None:
        return _log_out_first(request)
    invitation_id = open_invitation_id(token)
    if invitation_id is None:
        return _invalid_link(request)
    request.session[SESSION_INVITATION] = str(invitation_id)
    return _no_referrer(HttpResponseRedirect(reverse("accounts:invitation-setup")))


@require_http_methods(["GET", "POST"])
def invitation_setup(request: HttpRequest) -> HttpResponse:
    if current_actor.get() is not None:
        return _log_out_first(request)
    info = invitation_for_setup(request.session.get(SESSION_INVITATION))
    if info is None:
        return _invalid_link(request)
    posted = request.POST if request.method == "POST" else None
    form = SetupForm(posted, email=info.email, org_name=info.org_name)
    status = 200
    if request.method == "POST":
        if not form.is_valid():
            status = 422
        elif redeem_invitation(
            info.invitation_id,
            display_name=form.cleaned_data["display_name"],
            password=form.cleaned_data["password"],
        ):
            del request.session[SESSION_INVITATION]
            messages.success(request, REDEEMED)
            return _no_referrer(redirect_after_post(request, settings.LOGIN_URL))
        else:
            return _invalid_link(request)
    page = render_page(
        request,
        "accounts/invitation_setup.html",
        {"form": form, "info": info, "password_min": limits.PASSWORD_MIN_LENGTH},
        fragment="accounts/_setup_fields.html",
        status=status,
    )
    return _no_referrer(page)


RESET_REQUESTED: Final = (
    "Wenn es zu dieser Adresse einen aktiven Zugang gibt, ist ein Link zum Zurücksetzen"
    " unterwegs. Er ist 60 Minuten gültig. Kommt die E-Mail nicht innerhalb einiger Minuten an,"
    " prüfen Sie den Spam-Ordner und fordern Sie den Link erneut an."
)
RESET_DONE: Final = "Ihr Passwort wurde geändert. Melden Sie sich mit dem neuen Passwort an."
SESSION_RESET: Final = "co2p_password_reset"


def _invalid_reset_link(request: HttpRequest) -> HttpResponse:
    page = render_page(request, "accounts/password_reset_invalid.html", {}, status=404)
    return _no_referrer(replace_whole_page(request, page))


@own_transactions
@require_http_methods(["GET", "POST"])
def password_reset_request(request: HttpRequest) -> HttpResponse:
    """03 D.5 Nr. 1-4: one answer for every address; the counters run before the lookup."""
    if current_actor.get() is not None:
        return _log_out_first(request)
    form = PasswordResetRequestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        now = timezone.now()
        until = reset_request_refused_until(client_source(request), now)
        if until is not None:
            return throttled(request, until, now)
        email = request.POST.get("email", "")
        request_password_reset(email, send_mail=reset_mail_allowed(email, now))
        return render_page(
            request,
            "accounts/password_reset_sent.html",
            {"text": RESET_REQUESTED},
            fragment="accounts/_password_reset_sent.html",
        )
    return render_page(
        request,
        "accounts/password_reset_request.html",
        {"form": form},
        fragment="accounts/_password_reset_request_fields.html",
    )


@require_GET
def password_reset_open(request: HttpRequest, uidb64: str, token: str) -> HttpResponse:
    """The token leaves the address bar at once; the session keeps user, fingerprint, end."""
    if current_actor.get() is not None:
        return _log_out_first(request)
    grant = open_reset_link(uidb64, token)
    if grant is None:
        return _invalid_reset_link(request)
    request.session[SESSION_RESET] = {
        "user_id": str(grant.user_id),
        "fingerprint": grant.fingerprint,
        "until": grant.until,
    }
    return _no_referrer(HttpResponseRedirect(reverse("accounts:password-reset-set")))


def _reset_grant(request: HttpRequest) -> ResetGrant | None:
    raw = request.session.get(SESSION_RESET)
    if not isinstance(raw, dict):
        return None
    until, user_id, fingerprint = raw.get("until"), raw.get("user_id"), raw.get("fingerprint")
    if not isinstance(until, int) or until < time.time() or not isinstance(fingerprint, str):
        return None
    try:
        return ResetGrant(user_id=uuid.UUID(str(user_id)), fingerprint=fingerprint, until=until)
    except ValueError:
        return None


@require_http_methods(["GET", "POST"])
def password_reset_set(request: HttpRequest) -> HttpResponse:
    if current_actor.get() is not None:
        return _log_out_first(request)
    grant = _reset_grant(request)
    target = None if grant is None else reset_target(grant.user_id, grant.fingerprint)
    if grant is None or target is None:
        return _invalid_reset_link(request)
    probe = password_probe(
        email=target.email, display_name=target.display_name, org_name=target.org_name
    )
    posted = request.POST if request.method == "POST" else None
    form = NewPasswordForm(posted, probe=probe)
    status = 200
    if request.method == "POST":
        if not form.is_valid():
            status = 422
        elif reset_password(grant, form.cleaned_data["password"]):
            del request.session[SESSION_RESET]
            messages.success(request, RESET_DONE)
            return _no_referrer(redirect_after_post(request, settings.LOGIN_URL))
        else:
            return _invalid_reset_link(request)
    page = render_page(
        request,
        "accounts/password_reset_set.html",
        {"form": form, "password_min": limits.PASSWORD_MIN_LENGTH},
        fragment="accounts/_password_reset_set_fields.html",
        status=status,
    )
    return _no_referrer(page)


@own_transactions
@require_http_methods(["GET", "POST"])
def password_change(request: HttpRequest) -> HttpResponse:
    """RZ-24 (03 D.5 Nr. 5): afterwards every session of the user ends, this one too, and the
    login follows; the session changes come after the last DomainError (Review P03 Nr. 1). The
    check of the current password counts like a login attempt, in its own transaction first."""
    actor = current_actor.get()
    user = request.user
    if actor is None or not isinstance(user, User):
        return redirect_to_login(request)
    form = ChangePasswordForm(request.POST if request.method == "POST" else None, probe=user)
    status = 200
    if request.method == "POST":
        source, now = client_source(request), timezone.now()
        if not form.is_valid():
            status = 422
        elif (until := password_check_refused_until(user.email, source, now)) is not None:
            return throttled(request, until, now)
        else:
            try:
                change_password(
                    actor,
                    current=form.cleaned_data["current_password"],
                    new=form.cleaned_data["password"],
                )
            except ValidationFailed as error:
                add_violations(form, error)
                status = error.status
            else:
                forget_login(user.email, source)
                logout(request)
                messages.success(request, RESET_DONE)
                return redirect_after_post(request, settings.LOGIN_URL)
    return render_page(
        request,
        "accounts/password_change.html",
        {"form": form, "password_min": limits.PASSWORD_MIN_LENGTH},
        fragment="accounts/_password_change_fields.html",
        status=status,
    )


def _user_list(request: HttpRequest, actor: Actor, org_id: uuid.UUID) -> HttpResponse:
    return render_page(request, "accounts/user_list.html", {"users": list_users(actor, org_id)})


@require_GET
def operator_users(request: HttpRequest) -> HttpResponse:
    actor = require_actor()
    return _user_list(request, actor, actor.org_id)


@require_GET
def organization_users(request: HttpRequest, org_id: uuid.UUID) -> HttpResponse:
    return _user_list(request, require_actor(), org_id)


@require_GET
def supplier_users(request: HttpRequest) -> HttpResponse:
    actor = require_actor()
    return _user_list(request, actor, actor.org_id)


def users_url(actor: Actor, org_kind: OrgKind, org_id: uuid.UUID) -> str:
    if actor.org_kind is OrgKind.SUPPLIER:
        return reverse("accounts:supplier-users")
    if org_kind is OrgKind.OPERATOR:
        return reverse("accounts:operator-users")
    return reverse("accounts:organization-users", args=[org_id])


@require_http_methods(["GET", "POST"])
def user_status_change(request: HttpRequest, user_id: uuid.UUID, action: str) -> HttpResponse:
    """03 M.1: confirmation page, then the action; 409 and 422 stay on the form (P03 Nr. 3)."""
    actor = require_actor()
    kind = UserAction.parse(action)
    target = status_change_target(actor, user_id, kind)
    reasons = LOCK_REASON_LABELS if kind is UserAction.LOCK else None
    posted = request.POST if request.method == "POST" else None
    form = StatusChangeForm(posted, reasons=reasons, initial={"seen_status": target.status})
    status = 200
    if request.method == "POST":
        try:
            result = change_user_status(
                actor,
                user_id,
                kind,
                seen_status=request.POST.get("seen_status", ""),
                reason=request.POST.get("reason", ""),
            )
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        except Conflict as error:
            form.add_error(None, error.text)
            status = error.status
        else:
            done = f"{result.email}: {USER_STATUS_LABELS[result.status]}."
            if result.revoked_invitations:
                done += f" {result.revoked_invitations} offene Einladungen widerrufen."
            if is_self(actor, user_id):
                # The action ended this session with the others; logout ends the object in
                # memory too, so the response does not save a row that is gone (K79-01).
                logout(request)
                messages.success(request, done)
                return redirect_after_post(request, settings.LOGIN_URL)
            messages.success(request, done)
            return redirect_after_post(request, users_url(actor, target.org_kind, target.org_id))
    context = {
        "form": form,
        "target": target,
        "action": kind.value,
        "label": ACTION_LABELS[kind],
        "back": users_url(actor, target.org_kind, target.org_id),
    }
    return render_page(
        request,
        "accounts/user_status.html",
        context,
        fragment="accounts/_user_status_fields.html",
        status=status,
    )


@require_http_methods(["GET", "POST"])
def org_status_change(request: HttpRequest, org_id: uuid.UUID, action: str) -> HttpResponse:
    """03 M.2: confirmation with the reason list, then deactivate or reactivate (RZ-06)."""
    actor = require_actor()
    kind = OrgAction.parse(action)
    target = org_status_target(actor, org_id, kind)
    reasons = DEACTIVATION_REASON_LABELS if kind is OrgAction.DEACTIVATE else None
    posted = request.POST if request.method == "POST" else None
    form = StatusChangeForm(posted, reasons=reasons, initial={"seen_status": target.status})
    status = 200
    if request.method == "POST":
        try:
            result = change_org_status(
                actor,
                org_id,
                kind,
                seen_status=request.POST.get("seen_status", ""),
                reason=request.POST.get("reason", ""),
            )
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        except Conflict as error:
            form.add_error(None, error.text)
            status = error.status
        else:
            done = f"{result.name}: {ORG_STATUS_LABELS[result.status]}."
            if result.revoked_invitations:
                done += f" {result.revoked_invitations} offene Einladungen widerrufen."
            messages.success(request, done)
            return redirect_after_post(request, reverse("accounts:organization-list"))
    context = {
        "form": form,
        "target": target,
        "action": kind.value,
        "label": ORG_ACTION_LABELS[kind],
    }
    return render_page(
        request,
        "accounts/org_status.html",
        context,
        fragment="accounts/_org_status_fields.html",
        status=status,
    )


SAVED: Final = "Die Unternehmensdaten sind gespeichert."


@require_http_methods(["GET", "POST"])
def operator_settings(request: HttpRequest) -> HttpResponse:
    """RZ-92 and RZ-93 (06 5.3): company data E1; field errors 422, an outdated page 409."""
    actor = require_actor()
    page = settings_page(actor)
    status = 200
    if request.method == "POST":
        form = SettingsForm(request.POST)
        raw = request.POST.get("version", "")
        try:
            save_operator_config(
                actor, request.POST, seen_version=int(raw) if raw.isdecimal() else -1
            )
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        except Conflict as error:
            form.add_error(None, error.text)
            status = error.status
        else:
            messages.success(request, SAVED)
            return redirect_after_post(request, reverse("accounts:settings"))
    else:
        form = SettingsForm(initial={**page.values, "version": page.version})
    context = {"form": form, "may_change": page.may_change}
    return render_page(request, "accounts/settings.html", context, status=status)


@require_GET
def setup_checklist(request: HttpRequest) -> HttpResponse:
    return render_page(request, "accounts/setup.html", {"checklist": checklist(require_actor())})
