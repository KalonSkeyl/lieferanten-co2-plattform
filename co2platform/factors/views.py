"""Views of the factor area (06 9.1); database access only through services and selectors."""

from __future__ import annotations

import uuid
from typing import Final

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from co2platform.factors.forms import ImportForm
from co2platform.factors.imports import TEXTS, apply_import, check_import, discard_import
from co2platform.factors.selectors import import_page
from co2platform.factors.services import load_seed
from co2platform.factors.sets import (
    TEXTS as SET_TEXTS,
)
from co2platform.factors.sets import (
    activate_factor_set,
    activation_page,
    factor_list,
    factor_sets,
    publish_factor_set,
    seed_offer,
)
from co2platform.platform import limits
from co2platform.platform.access import require_actor
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.platform.formfields import add_violations
from co2platform.platform.rendering import redirect_after_post, render_page

APPLIED: Final = "Der Import ist übernommen."
SEEDED: Final = "Der mitgelieferte Seed ist geladen; der Faktorsatz-Entwurf SEED ist angelegt."
PUBLISHED: Final = "Der Faktorsatz ist veröffentlicht und lässt sich nicht mehr ändern."
ACTIVATED: Final = "Der Faktorsatz ist aktiv."
DISCARDED: Final = "Der Import ist verworfen; die Datei ist gelöscht."
REFUSALS: Final = {
    "IMP_STALE": (409, TEXTS["IMP_STALE"]),
    "IMP_DB_CONSTRAINT": (422, "Es wurde nichts übernommen."),
    "E_INVALID": (422, "Die Datei hat sich bei der erneuten Prüfung als fehlerhaft erwiesen."),
}


@require_http_methods(["GET", "POST"])
def import_upload(request: HttpRequest) -> HttpResponse:
    actor = require_actor()
    form = ImportForm(request.POST or None, request.FILES or None)
    status = 200
    if request.method == "POST":
        upload = request.FILES.get("file")
        content = b"" if upload is None else upload.read(limits.FACTOR_IMPORT_MAX_BYTES + 1)
        try:
            import_id = check_import(
                actor,
                file_name="" if upload is None else str(upload.name),
                content=content,
                factor_set_id=request.POST.get("factor_set_id", ""),
            )
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        except Conflict as error:
            form.add_error("factor_set_id" if error.code == "FS_ID_TAKEN" else None, error.text)
            status = error.status
        else:
            return redirect_after_post(request, reverse("factors:import", args=[import_id]))
    return render_page(request, "factors/import_upload.html", {"form": form}, status=status)


@require_GET
def import_detail(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    page = import_page(require_actor(), import_id)
    return render_page(request, "factors/import_detail.html", {"page": page})


@require_POST
def import_apply(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    actor = require_actor()
    outcome = apply_import(actor, import_id)
    if outcome.code is None:
        messages.success(request, APPLIED)
        return redirect_after_post(request, reverse("factors:import", args=[import_id]))
    status, text = REFUSALS[outcome.code]
    context = {"page": import_page(actor, import_id), "refusal": text, "findings": outcome.findings}
    return render_page(request, "factors/import_detail.html", context, status=status)


@require_POST
def import_discard(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    discard_import(require_actor(), import_id)
    messages.success(request, DISCARDED)
    return redirect_after_post(request, reverse("factors:import-upload"))


@require_GET
def factor_overview(request: HttpRequest) -> HttpResponse:
    return render_page(
        request, "factors/factor_list.html", {"factors": factor_list(require_actor())}
    )


@require_GET
def set_overview(request: HttpRequest) -> HttpResponse:
    return render_page(request, "factors/set_list.html", {"sets": factor_sets(require_actor())})


@require_http_methods(["GET", "POST"])
def seed(request: HttpRequest) -> HttpResponse:
    """PR-A Nr. 6 (RZ-81): counts first, loading after the confirmation."""
    actor = require_actor()
    offer = seed_offer(actor)
    error, status = "", 200
    if request.method == "POST" and offer.installed:
        try:
            load_seed(actor)
        except ValidationFailed as failure:
            error, status = failure.text, failure.status
        else:
            messages.success(request, SEEDED)
            return redirect_after_post(request, reverse("factors:sets"))
    context = {"offer": offer, "no_seed": SET_TEXTS["NO_SEED"], "error": error}
    return render_page(request, "factors/seed.html", context, status=status)


@require_POST
def set_publish(request: HttpRequest, version_id: uuid.UUID) -> HttpResponse:
    publish_factor_set(require_actor(), version_id)
    messages.success(request, PUBLISHED)
    return redirect_after_post(request, reverse("factors:sets"))


@require_http_methods(["GET", "POST"])
def set_activate(request: HttpRequest, version_id: uuid.UUID) -> HttpResponse:
    """L.2 Nr. 4 with the confirmation dialog and the hint checkbox (AK-009, AK-011)."""
    actor = require_actor()
    page = activation_page(actor, version_id)
    error, status = "", 200
    if request.method == "POST":
        try:
            activate_factor_set(
                actor, version_id, hints_checked=request.POST.get("hints_checked") == "on"
            )
        except ValidationFailed as failure:
            error, status = failure.violations["hints_checked"], failure.status
        else:
            messages.success(request, ACTIVATED)
            return redirect_after_post(request, reverse("factors:sets"))
    context = {"page": page, "error": error}
    return render_page(request, "factors/set_activate.html", context, status=status)
