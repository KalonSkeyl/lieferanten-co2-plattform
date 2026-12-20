"""Request chain of 06 8.1: headers, correlation id and one transaction per request (06 7.3)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from http import HTTPStatus
from typing import Final

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.urls import Resolver404, resolve

from co2platform.platform.db_context import apply_transaction_limits
from co2platform.platform.db_guard import DatabaseRoleViolation
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import DomainError, Unavailable, from_db_error
from co2platform.platform.logging import correlation_id, log_event
from co2platform.platform.rendering import render_error

logger = logging.getLogger(__name__)
GetResponse = Callable[[HttpRequest], HttpResponse]
PERMISSIONS_POLICY: Final = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
STATIC_PREFIX: Final = "/static/"
_OWN_TRANSACTION_VIEWS: set[Callable[..., HttpResponse]] = set()


def own_transactions[V: Callable[..., HttpResponse]](view: V) -> V:
    """Mark a view that opens its own transactions; no request transaction surrounds it."""
    _OWN_TRANSACTION_VIEWS.add(view)
    return view


def owns_transactions(request: HttpRequest) -> bool:
    try:
        match = resolve(request.path_info)
    except Resolver404:
        return False
    return match.func in _OWN_TRANSACTION_VIEWS


class SecurityHeadersMiddleware:
    """Headers Django does not set (06 9.7, 08 M08-07); outermost, so error pages get them too."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if not request.path.startswith(STATIC_PREFIX):
            response["Cache-Control"] = "no-store"
        return response


class CorrelationIdMiddleware:
    """A new UUID4 per request for logs and audit, returned as X-Request-ID (06 14)."""

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        value = str(uuid.uuid4())
        token = correlation_id.set(value)
        try:
            response = self.get_response(request)
        finally:
            correlation_id.reset(token)
        response["X-Request-ID"] = value
        return response


class RequestTransactionMiddleware:
    """One transaction per request (06 7.3, Plan F); own_transactions views open their own.

    Rollback on an answer >= 500, on a DomainError, a database timeout and a role violation;
    a rendered 4xx answer commits (ML-15 b).
    """

    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if owns_transactions(request):
            return self.get_response(request)
        try:
            with transaction.atomic(using=APP_ALIAS):
                apply_transaction_limits()
                response = self.get_response(request)
                if response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                    transaction.set_rollback(True, using=APP_ALIAS)
        except DatabaseRoleViolation as violation:
            return _unavailable(request, violation)
        return response

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if isinstance(exception, DatabaseRoleViolation):
            _roll_back()
            return _unavailable(request, exception)
        error = exception if isinstance(exception, DomainError) else from_db_error(exception)
        if error is None:
            return None
        _roll_back()
        return render_error(request, error)


def _roll_back() -> None:
    if transaction.get_connection(APP_ALIAS).in_atomic_block:
        transaction.set_rollback(True, using=APP_ALIAS)


def _unavailable(request: HttpRequest, violation: DatabaseRoleViolation) -> HttpResponse:
    log_event(logger, "db_role_violation", level=logging.ERROR, problems=str(violation))
    return render_error(request, Unavailable())
