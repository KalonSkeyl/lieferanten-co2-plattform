"""Error handlers of config.urls (06 9.6); each renders without a database query (ML-15 h)."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse

from co2platform.platform.errors import DomainError, Forbidden, NotFound, ServerError
from co2platform.platform.rendering import render_error


def bad_request(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render_error(request, DomainError())


def permission_denied(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render_error(request, Forbidden())


def page_not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render_error(request, NotFound())


def server_error(request: HttpRequest) -> HttpResponse:
    return render_error(request, ServerError())
