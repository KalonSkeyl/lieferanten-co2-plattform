"""Answers of 06 9.3: page or fragment, error page without a query, redirects for htmx."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final
from urllib.parse import urlencode

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render

from co2platform.platform.errors import DomainError

ERROR_TEMPLATE: Final = "platform/error.html"
ACCOUNT_PREFIX: Final = "/account/"


def is_htmx(request: HttpRequest) -> bool:
    return request.headers.get("HX-Request") == "true"


def render_page(
    request: HttpRequest,
    template: str,
    context: Mapping[str, object],
    *,
    fragment: str | None = None,
    status: int = 200,
) -> HttpResponse:
    """The whole page, or for an htmx request the fragment the form swaps in (07 2.6)."""
    if fragment is not None and is_htmx(request):
        return render(request, fragment, {**context, "fragment": True}, status=status)
    return render(request, template, {**context, "fragment": False}, status=status)


def replace_whole_page(request: HttpRequest, response: HttpResponse) -> HttpResponse:
    """An htmx request gets a whole page only in place of the page: htmx 2 reads HX-Retarget and
    HX-Reswap of the answer (static/vendor/htmx-2.0.11.min.js) and would else swap the page into
    the form it targets (R3-05)."""
    if is_htmx(request):
        response["HX-Retarget"] = "body"
        response["HX-Reswap"] = "innerHTML"
    return response


def render_error(request: HttpRequest, error: DomainError) -> HttpResponse:
    """Error page of 06 9.6; the template reads no lazy object, so it runs without a query."""
    page = render(request, ERROR_TEMPLATE, {"error": error}, status=error.status)
    return replace_whole_page(request, page)


def redirect_after_post(request: HttpRequest, url: str) -> HttpResponse:
    """303 after a form; htmx follows HX-Redirect instead (06 9.3)."""
    if is_htmx(request):
        return HttpResponse(status=200, headers={"HX-Redirect": url})
    return HttpResponseRedirect(url, status=303)


def redirect_to_login(request: HttpRequest) -> HttpResponse:
    """302 to the login with `next`; a partial request gets 401 and HX-Redirect (06 9.3).

    A path under /account/ may carry a secret (the invitation token) and `safe_next` refuses it
    anyway, so it is not put into `next` at all (R3-02).
    """
    url = settings.LOGIN_URL
    if not request.path.startswith(ACCOUNT_PREFIX):
        url = f"{url}?{urlencode({'next': request.get_full_path()})}"
    if is_htmx(request):
        return HttpResponse(status=401, headers={"HX-Redirect": url})
    return HttpResponseRedirect(url)
