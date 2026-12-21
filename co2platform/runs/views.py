"""Routes of the runs area (06 6.5, 9.1): start a product run (P09a), the run list with the
start of a Scope 3 run (P09b) and the result page of a run."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from co2platform.platform.access import require_actor
from co2platform.platform.middleware import own_transactions
from co2platform.platform.rendering import redirect_after_post, render_page
from co2platform.runs.selectors import RUN_LIST_MAX, run_list, run_page
from co2platform.runs.services import start_run, start_scope3_run


@own_transactions
@require_POST
def start(request: HttpRequest, product_id: uuid.UUID) -> HttpResponse:
    """RZ-85: synchronous in the request (06 6.4); 303 to the run page, 409 CALC_RUNNING or
    E_SETUP_INCOMPLETE as error page (06 9.6). start_run opens its own transactions."""
    run_id = start_run(require_actor(), product_id)
    return redirect_after_post(request, reverse("runs:run", args=[run_id]))


@own_transactions
@require_http_methods(["GET", "POST"])
def runs(request: HttpRequest) -> HttpResponse:
    """GET: the run list (RZ-87). POST: "Scope 3 berechnen" (RZ-86, 06 6.5 POST /operator/runs/
    with the fixed fields of I.2: B the last year, the active factor set); 303 to the run page,
    409 CALC_RUNNING or E_SETUP_INCOMPLETE as error page. Both open their own transactions."""
    if request.method == "POST":
        run_id = start_scope3_run(require_actor())
        return redirect_after_post(request, reverse("runs:run", args=[run_id]))
    page = run_list(require_actor())
    return render_page(request, "runs/runs.html", {"page": page, "max": RUN_LIST_MAX})


@require_GET
def run(request: HttpRequest, run_id: uuid.UUID) -> HttpResponse:
    page = run_page(require_actor(), run_id)
    return render_page(request, "runs/run.html", {"page": page})
