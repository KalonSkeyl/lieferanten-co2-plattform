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


def render_error(request: HttpRequest, error: DomainError) -> HttpResponse:
    """Error page of 06 9.6; the template reads no lazy object, so it runs without a query."""
    return render(request, ERROR_TEMPLATE, {"error": error}, status=error.status)


def redirect_after_post(request: HttpRequest, url: str) -> HttpResponse:
    """303 after a form; htmx follows HX-Redirect instead (06 9.3)."""
    if is_htmx(request):
        return HttpResponse(status=200, headers={"HX-Redirect": url})
    return HttpResponseRedirect(url, status=303)


def redirect_to_login(request: HttpRequest) -> HttpResponse:
    """302 to the login with `next`; a partial request gets 401 and HX-Redirect (06 9.3)."""
    url = f"{settings.LOGIN_URL}?{urlencode({'next': request.get_full_path()})}"
    if is_htmx(request):
        return HttpResponse(status=401, headers={"HX-Redirect": url})
    return HttpResponseRedirect(url)
