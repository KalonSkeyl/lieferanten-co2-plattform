"""Views of the supplier area (06 9.1); database access only through services and selectors."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Final

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from co2platform.platform.access import require_actor
from co2platform.platform.errors import ValidationFailed
from co2platform.platform.formfields import add_violations
from co2platform.platform.rendering import redirect_after_post, render_page
from co2platform.suppliers.forms import ProductRequestForm
from co2platform.suppliers.requests import (
    YEAR,
    create_product_requests,
    product_request_page,
    product_rows,
    quantities_page,
    save_quantities,
)

SAVED: Final = "Die Liefermengen sind gespeichert ({count} geändert)."


@require_GET
def products(request: HttpRequest) -> HttpResponse:
    rows = product_rows(require_actor())
    return render_page(request, "suppliers/products.html", {"rows": rows})


@require_http_methods(["GET", "POST"])
def product_requests(request: HttpRequest, product_id: uuid.UUID) -> HttpResponse:
    """03 C.4: form with preview; POST creates and shows the result page."""
    actor = require_actor()
    if request.method == "GET":
        page = product_request_page(actor, product_id)
        initial = {"data_year": page.data_year, "due_date": page.due_date}
        form = ProductRequestForm(initial=initial)
        return render_page(request, "suppliers/product_requests.html", {"page": page, "form": form})
    form = ProductRequestForm(request.POST)
    try:
        created = create_product_requests(actor, product_id, request.POST.dict())
    except ValidationFailed as error:
        year_text = request.POST.get("data_year", "").strip()
        year = int(year_text) if YEAR.fullmatch(year_text) else None
        page = product_request_page(actor, product_id, data_year=year)
        add_violations(form, error)
        context = {"page": page, "form": form}
        return render_page(request, "suppliers/product_requests.html", context, status=422)
    return render_page(request, "suppliers/requests_created.html", {"created": created})


@require_http_methods(["GET", "POST"])
def quantities(request: HttpRequest, data_request_id: uuid.UUID) -> HttpResponse:
    """03 C.3 Nr. 4: delivery quantity per position, all or nothing."""
    actor = require_actor()
    errors: dict[str, str] = {}
    if request.method == "POST":
        try:
            count = save_quantities(actor, data_request_id, request.POST.dict())
        except ValidationFailed as error:
            errors = error.violations
        else:
            messages.success(request, SAVED.format(count=count))
            url = reverse("suppliers:quantities", args=[data_request_id])
            return redirect_after_post(request, url)
    page = quantities_page(actor, data_request_id)
    if errors:
        posted = request.POST
        rows = (replace(r, value=posted.get(f"qty-{r.item_id}", r.value)) for r in page.rows)
        page = replace(page, rows=tuple(rows))
    context = {"page": page, "errors": errors}
    return render_page(request, "suppliers/quantities.html", context, status=422 if errors else 200)
