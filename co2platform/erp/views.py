"""Views of the ERP area (06 9.1); database access only through services and selectors."""

from __future__ import annotations

import uuid
from typing import Final

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from co2platform.accounts.selectors import list_organizations
from co2platform.erp.forms import ErpImportForm, InvitationImportForm
from co2platform.erp.imports import (
    TEXTS,
    Upload,
    apply_erp_import,
    check_erp_import,
    discard_erp_import,
    report,
)
from co2platform.erp.invitations import (
    apply_invitation_import,
    check_invitation_import,
    discard_invitation_import,
)
from co2platform.erp.selectors import (
    import_page,
    invitation_import_page,
    invitation_upload_page,
)
from co2platform.erp.suppliers import assign_supplier_number
from co2platform.platform import limits
from co2platform.platform.access import require_actor
from co2platform.platform.errors import ValidationFailed
from co2platform.platform.formfields import add_violations
from co2platform.platform.rendering import redirect_after_post, render_page

ASSIGNED: Final = "Die ERP-Nummer {number} ist {name} zugeordnet."
APPLIED: Final = "Der ERP-Import ist übernommen."
INVITATIONS_DISCARDED: Final = "Die Sammeleinladung ist verworfen; die Datei ist gelöscht."
NO_FILE: Final = "Wählen Sie eine CSV-Datei aus."
DISCARDED: Final = "Der ERP-Import ist verworfen; die Dateien sind gelöscht."
REFUSALS: Final = {
    "IMP_STALE": (409, TEXTS["IMP_STALE"]),
    "IMP_DB_CONSTRAINT": (422, "Es wurde nichts übernommen."),
    "E_INVALID": (422, "Die Dateien haben sich bei der erneuten Prüfung als fehlerhaft erwiesen."),
}


def _upload(request: HttpRequest, field: str) -> Upload | None:
    file = request.FILES.get(field)
    if file is None:
        return None
    return Upload(str(file.name), file.read(limits.ERP_IMPORT_MAX_BYTES + 1))


@require_POST
def supplier_number(request: HttpRequest, org_id: uuid.UUID) -> HttpResponse:
    """The field of the supplier list (RZ-05): a refused value comes back on the list itself."""
    actor = require_actor()
    number = request.POST.get("supplier_no", "").strip()
    try:
        name = assign_supplier_number(
            actor, org_id=org_id, supplier_no=number, country=request.POST.get("country", "")
        )
    except ValidationFailed as error:
        context = {
            "organizations": list_organizations(actor),
            "refusal": " ".join(error.violations.values()),
        }
        return render_page(request, "accounts/organization_list.html", context, status=error.status)
    messages.success(request, ASSIGNED.format(number=number, name=name))
    return redirect_after_post(request, reverse("accounts:organization-list"))


@require_http_methods(["GET", "POST"])
def import_upload(request: HttpRequest) -> HttpResponse:
    actor = require_actor()
    posted = request.method == "POST"
    form = ErpImportForm(request.POST, request.FILES) if posted else ErpImportForm()
    status = 200
    if posted:
        try:
            import_id = check_erp_import(
                actor,
                parts=_upload(request, "parts"),
                bom=_upload(request, "bom"),
            )
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        else:
            return redirect_after_post(request, reverse("erp:import", args=[import_id]))
    return render_page(request, "erp/import_upload.html", {"form": form}, status=status)


@require_GET
def import_detail(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    page = import_page(require_actor(), import_id)
    return render_page(request, "erp/import_detail.html", {"page": page})


@require_POST
def import_apply(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    actor = require_actor()
    outcome = apply_erp_import(actor, import_id)
    if outcome.code is None:
        messages.success(request, APPLIED)
        return redirect_after_post(request, reverse("erp:import", args=[import_id]))
    status, text = REFUSALS[outcome.code]
    context = {"page": import_page(actor, import_id), "refusal": text, "findings": outcome.findings}
    return render_page(request, "erp/import_detail.html", context, status=status)


@require_POST
def import_discard(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    discard_erp_import(require_actor(), import_id)
    messages.success(request, DISCARDED)
    return redirect_after_post(request, reverse("erp:import-upload"))


def _created(count: int) -> str:
    """Result of 03 D.7 with singular and plural (GR-01)."""
    noun = "Einladung" if count == 1 else "Einladungen"
    return f"{count} {noun} angelegt. Die E-Mails sind unterwegs."


@require_http_methods(["GET", "POST"])
def invitations_upload(request: HttpRequest) -> HttpResponse:
    actor = require_actor()
    invitation_upload_page(actor)
    posted = request.method == "POST"
    form = InvitationImportForm(request.POST, request.FILES) if posted else InvitationImportForm()
    status = 422 if posted and not form.is_valid() else 200
    if posted and form.is_valid():
        file = request.FILES.get("file")
        if file is None:
            form.add_error("file", NO_FILE)
            status = 422
        else:
            import_id = check_invitation_import(
                actor,
                file_name=str(file.name),
                content=file.read(limits.INVITATION_IMPORT_MAX_BYTES + 1),
            )
            return redirect_after_post(request, reverse("erp:invitations", args=[import_id]))
    context = {"form": form}
    return render_page(request, "erp/invitations_upload.html", context, status=status)


@require_GET
def invitations_detail(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    page = invitation_import_page(require_actor(), import_id)
    return render_page(request, "erp/invitations_detail.html", {"page": page})


@require_POST
def invitations_apply(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    actor = require_actor()
    outcome = apply_invitation_import(actor, import_id)
    if outcome.code is None:
        page = invitation_import_page(actor, import_id)
        messages.success(request, _created(page.invitations))
        return redirect_after_post(request, reverse("erp:invitations", args=[import_id]))
    status, text = REFUSALS[outcome.code]
    context = {
        "page": invitation_import_page(actor, import_id),
        "refusal": text,
        "findings": report(outcome.findings),
    }
    return render_page(request, "erp/invitations_detail.html", context, status=status)


@require_POST
def invitations_discard(request: HttpRequest, import_id: uuid.UUID) -> HttpResponse:
    discard_invitation_import(require_actor(), import_id)
    messages.success(request, INVITATIONS_DISCARDED)
    return redirect_after_post(request, reverse("erp:invitations-upload"))
