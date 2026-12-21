"""Routes of the runs area of P09a (06 6.5, 9.1): start a product run and show its result."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from co2platform.platform.access import require_actor
from co2platform.platform.middleware import own_transactions
from co2platform.platform.rendering import redirect_after_post, render_page
from co2platform.runs.selectors import run_page
from co2platform.runs.services import start_run


@own_transactions
@require_POST
def start(request: HttpRequest, product_id: uuid.UUID) -> HttpResponse:
    """RZ-85: synchronous in the request (06 6.4); 303 to the run page, 409 CALC_RUNNING or
    E_SETUP_INCOMPLETE as error page (06 9.6). start_run opens its own transactions."""
    run_id = start_run(require_actor(), product_id)
    return redirect_after_post(request, reverse("runs:run", args=[run_id]))


@require_GET
def run(request: HttpRequest, run_id: uuid.UUID) -> HttpResponse:
    page = run_page(require_actor(), run_id)
    return render_page(request, "runs/run.html", {"page": page})
