"""Routes of the reporting area (06 9.1 reporting; Plan P10a); the prefix gate guards /operator/."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from co2platform.platform.access import require_actor
from co2platform.platform.rendering import (
    redirect_after_post,
    render_page,
    replace_whole_page,
)
from co2platform.reporting.dashboard import dashboard as dashboard_page
from co2platform.reporting.pact_exports import Refused, create_export, preview
from co2platform.reporting.progress import supplier_progress
from co2platform.reporting.report import create_report, report_file, report_page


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


@require_GET
def report(request: HttpRequest) -> HttpResponse:
    """03 K.3: the report page with the rows of the CSV (AK-777) and "Bericht erzeugen"."""
    page = report_page(require_actor())
    return render_page(request, "reporting/report.html", {"page": page})


@require_POST
def report_create(request: HttpRequest) -> HttpResponse:
    """POST "Bericht erzeugen" (RZ-89): protocol and audit, then 303 to the file of the export;
    409 RPT_NO_SCOPE3_RUN or RPT_RUN_CHANGED as error page (06 9.6); the form names the run."""
    try:
        run_id: uuid.UUID | None = uuid.UUID(request.POST.get("run_id", ""))
    except ValueError:
        run_id = None
    export_id = create_report(require_actor(), run_id)
    return redirect_after_post(request, reverse("reporting:report-file", args=[export_id]))


@require_GET
def report_download(request: HttpRequest, export_id: uuid.UUID) -> HttpResponse:
    """The CSV of a protocolled export (03 K.3 Nr. 3), generated again from its run."""
    found = report_file(require_actor(), export_id)
    response = HttpResponse(found.content, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{found.name}"'
    return response


@require_GET
def pact_preview(request: HttpRequest, run_id: uuid.UUID) -> HttpResponse:
    """03 K.2 Nr. 2 and 3: the export preview with every block (RZ-87)."""
    page = preview(require_actor(), run_id)
    return render_page(request, "reporting/pact_preview.html", {"preview": page})


@require_POST
def pact_create(request: HttpRequest, run_id: uuid.UUID) -> HttpResponse:
    """03 K.2 Nr. 4: POST "Datei erzeugen" (RZ-88): the file as download; with a block 409 and
    the preview with the same block list, an answer and no error (06 7.3)."""
    actor = require_actor()
    answer = create_export(actor, run_id)
    if isinstance(answer, Refused):
        page = preview(actor, run_id, answer)
        context = {"preview": page}
        found = render_page(request, "reporting/pact_preview.html", context, status=409)
        return replace_whole_page(request, found)
    response = HttpResponse(answer.content, content_type="application/json")
    response["Content-Disposition"] = f'attachment; filename="{answer.name}"'
    return response
