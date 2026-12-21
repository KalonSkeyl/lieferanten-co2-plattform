"""Routes of the reporting area (06 9.1 reporting; Plan P10a); the prefix gate guards /operator/."""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.views.decorators.http import require_GET

from co2platform.platform.access import require_actor
from co2platform.platform.rendering import render_page
from co2platform.reporting.dashboard import dashboard as dashboard_page
from co2platform.reporting.progress import supplier_progress


@require_GET
def dashboard(request: HttpRequest) -> HttpResponse:
    """03 PR-J: the dashboard of the operator (RZ-87)."""
    page = dashboard_page(require_actor())
    return render_page(request, "reporting/dashboard.html", {"page": page})


@require_GET
def progress(request: HttpRequest) -> HttpResponse:
    """03 J.1 "Top-{n}-Lieferanten" (REQ-046): the target tracking (RZ-87)."""
    page = supplier_progress(require_actor())
    return render_page(request, "reporting/progress.html", {"page": page})
