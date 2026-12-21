"""Views of the supplier area (06 9.1); database access only through services and selectors."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Final

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from co2platform.accounts.selectors import operator_data
from co2platform.platform import limits
from co2platform.platform.access import require_actor
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.platform.formfields import add_violations
from co2platform.platform.rendering import redirect_after_post, render_page
from co2platform.suppliers.entry import (
    EntryPage,
    entry_page,
    request_list,
    save_entry,
    save_site_year,
    site_year_page,
    start_page,
)
from co2platform.suppliers.fields import PATHS, Finding, line_field
from co2platform.suppliers.forms import ProductRequestForm, SiteYearForm, SupplierImportForm
from co2platform.suppliers.imports import (
    TEXTS as IMPORT_TEXTS,
)
from co2platform.suppliers.imports import (
    Upload,
    apply_supplier_csv,
    check_supplier_csv,
    discard_supplier_csv,
    import_page,
    report,
    upload_page,
)
from co2platform.suppliers.ranking import supplier_ranking
from co2platform.suppliers.requests import (
    YEAR,
    create_product_requests,
    product_request_page,
    product_rows,
    quantities_page,
    save_quantities,
)
from co2platform.suppliers.review import (
    decide_version,
    parse_action,
    retract_version,
    review_inbox,
    review_page,
    submit_part,
)
from co2platform.suppliers.status import Action
from co2platform.suppliers.template import template_csv

SAVED: Final = "Die Liefermengen sind gespeichert ({count} geändert)."
NO_FILE: Final = "Wählen Sie eine CSV-Datei aus."
IMPORT_APPLIED: Final = "Die Datei ist übernommen; die Entwürfe sind gespeichert."
IMPORT_DISCARDED: Final = "Die Datei ist verworfen und gelöscht."
IMPORT_REFUSALS: Final[Mapping[str, tuple[int, str]]] = {
    "IMP_STALE": (409, IMPORT_TEXTS["IMP_STALE"]),
    "E_INVALID": (422, "Die Datei hat sich bei der erneuten Prüfung als fehlerhaft erwiesen."),
    "IMP_DRAFT_CHANGED": (409, ""),
}
YEAR_PARAMETER: Final = re.compile(r"[0-9]{4}")


@require_GET
def ranking(request: HttpRequest) -> HttpResponse:
    """03 C.2: the supplier list ranked by purchase value; `year` picks the purchase year."""
    text = request.GET.get("year", "")
    year = int(text) if YEAR_PARAMETER.fullmatch(text) else None
    page = supplier_ranking(require_actor(), year=year)
    return render_page(request, "suppliers/ranking.html", {"page": page})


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


STEP_TEMPLATE: Final = "suppliers/entry_step.html"
STEP_FRAGMENT: Final = "suppliers/_entry_form.html"
SITE_SAVED: Final = "Standortangaben gespeichert."
DRAFT_SAVED: Final = "Zwischengespeichert."
DECIDED: Final = {
    Action.APPROVE: "Freigegeben. Die Version zählt ab jetzt in Berechnungen.",
    Action.RETURN: "Zurückgegeben. Der Lieferant sieht Ihre Rückfrage am Teil.",
}
RETRACTED: Final = "Die Einreichung ist zurückgezogen; das Teil ist wieder in Bearbeitung."
SUBMITTED: Final = (
    "Eingereicht. {company} prüft Ihre Angaben; Sie müssen nichts weiter tun, solange keine"
    " Rückfrage kommt."
)
LABELS: Final = {
    "entry_path": "Lieferweg",
    "part_output": "Anteil eines Teils",
    "units_per_year": "Jahresmenge",
    "material_key": "Werkstoff",
    "input_mass_kg": "Einsatzmasse",
}
LINE_ACTION: Final = re.compile(r"line_(?:save|delete):([0-9]+)|line_add:material:([0-9]+)")


@dataclass(frozen=True, slots=True)
class LineView:
    line_id: int
    n: int
    material: str
    material_name: str
    mass: str
    material_error: str
    mass_error: str

    @property
    def material_id(self) -> str:
        return f"id_line-{self.line_id}-material_key"

    @property
    def mass_id(self) -> str:
        return f"id_line-{self.line_id}-input_mass_kg"


@dataclass(frozen=True, slots=True)
class StepView:
    """What the step template shows: stored values, sent values over them on 422, errors, the
    one focused id and the conflict box (07 2.3)."""

    page: EntryPage
    values: Mapping[str, str]
    lines: tuple[LineView, ...]
    errors: Mapping[str, str]
    focus: str
    conflict: tuple[str, ...]
    path_choices: tuple[tuple[str, str], ...]
    refusal: str = ""
    comment: str = ""

    @property
    def path_label(self) -> str:
        return dict(self.path_choices).get(self.values.get("entry_path", ""), "")

    @property
    def failed(self) -> bool:
        return bool(self.errors or self.conflict or self.refusal)

    @property
    def findings(self) -> tuple[Finding, ...]:
        """K82-01, K82-02: the summary shows every finding; the list step only the one of the
        whole list (the lines show their own errors on save)."""
        found = self.page.findings
        if self.page.step == "summary":
            return found
        return tuple(f for f in found if f.step == self.page.step and f.field == "lines")

    @property
    def title(self) -> str:
        page = self.page
        text = f"Schritt {page.number} von {len(page.steps)}: {page.title}"
        return f"Fehler: {text}" if self.failed else text


def _step_url(request_id: uuid.UUID, item_id: uuid.UUID, step: str) -> str:
    return reverse("suppliers:entry-step", args=[request_id, item_id, step])


def _step_view(
    page: EntryPage,
    *,
    posted: Mapping[str, str] | None = None,
    errors: Mapping[str, str] | None = None,
    focus: str = "",
    conflict: tuple[str, ...] = (),
    refusal: str = "",
    comment: str = "",
) -> StepView:
    sent = posted or {}
    errors = errors or {}
    names = dict(page.materials)
    lines = []
    for n, line in enumerate(page.lines, start=1):
        material = sent.get(line_field(line.line_id, "material_key"), line.material)
        lines.append(
            LineView(
                line.line_id,
                n,
                material,
                names.get(material, material),
                sent.get(line_field(line.line_id, "input_mass_kg"), line.mass),
                errors.get(line_field(line.line_id, "material_key"), ""),
                errors.get(line_field(line.line_id, "input_mass_kg"), ""),
            )
        )
    values = {field: sent.get(field, value) for field, value in page.values.items()}
    first = next(iter(errors), "")
    chosen = focus or _field_id(first) or _first_control(page, tuple(lines))
    choices = tuple(PATHS.items())
    return StepView(page, values, tuple(lines), errors, chosen, conflict, choices, refusal, comment)


def _field_id(field: str) -> str:
    if not field:
        return ""
    if field == "entry_path":
        return "id_entry_path_hybrid_site"
    if field == "lines":
        return "line-add-material"
    if field == "action":
        return "step-next"
    if field in ("confirmed", "trading_goods_confirmed", "supplier_comment"):
        return f"id_{field}"
    return f"id_{field}"


def _first_control(page: EntryPage, lines: tuple[LineView, ...]) -> str:
    if page.step == "path":
        return "id_entry_path_hybrid_site"
    if page.step == "share":
        units = page.site is not None and page.site.allocation_key.value == "units"
        return "id_units_per_year" if units else "id_part_output"
    if page.step == "materials":
        return f"id_line-{lines[0].line_id}-material_key" if lines else "line-add-material"
    return "step-next"


def _line_focus(action: str, page: EntryPage) -> str:
    """Focus after a line action (07 2.3 table): the line, the new line, or the one before."""
    found = LINE_ACTION.fullmatch(action)
    if found is None:
        return ""
    line_id = int(found[1] or found[2])
    ids = [line.line_id for line in page.lines]
    if line_id in ids:
        return f"id_line-{line_id}-material_key"
    before = [known for known in ids if known < line_id]
    return f"id_line-{before[-1]}-material_key" if before else "line-add-material"


def _yours(page: EntryPage, sent: Mapping[str, str]) -> tuple[str, ...]:
    """The conflict box "Ihre Eingaben" (07 2.3): every sent value that differs from the state
    loaded now, with its line."""
    shown: list[str] = []
    for field, value in page.values.items():
        if field in sent and sent[field] != value:
            shown.append(f"{LABELS[field]}: {sent[field]}")
    stored = {line.line_id: line for line in page.lines}
    for name, value in sent.items():
        found = re.fullmatch(r"line-([0-9]+)-(material_key|input_mass_kg)", name)
        if found is None:
            continue
        line = stored.get(int(found[1]))
        now = "" if line is None else (line.material if found[2] == "material_key" else line.mass)
        if value != now:
            shown.append(f"Zeile {found[1]} · {LABELS[found[2]]}: {value}")
    return tuple(shown) or ("Keine abweichenden Eingaben.",)


def _render_step(request: HttpRequest, view: StepView, status: int = 200) -> HttpResponse:
    context = {"view": view, "page": view.page}
    return render_page(request, STEP_TEMPLATE, context, fragment=STEP_FRAGMENT, status=status)


@require_GET
def supplier_requests(request: HttpRequest) -> HttpResponse:
    rows = request_list(require_actor())
    return render_page(request, "suppliers/request_list.html", {"rows": rows})


@require_GET
def request_start(request: HttpRequest, data_request_id: uuid.UUID) -> HttpResponse:
    page = start_page(require_actor(), data_request_id)
    return render_page(request, "suppliers/request_start.html", {"page": page})


@require_http_methods(["GET", "POST"])
def site_year(request: HttpRequest, data_request_id: uuid.UUID) -> HttpResponse:
    """03 E.2 as one page (SE-2 with PRG; P07a D4)."""
    actor = require_actor()
    page = site_year_page(actor, data_request_id)
    status = 200
    refusal = ""
    if request.method == "GET":
        form = SiteYearForm(initial={**page.values, "lock_version": page.lock_version})
    else:
        form = SiteYearForm(request.POST)
        try:
            save_site_year(actor, data_request_id, request.POST.dict())
        except ValidationFailed as error:
            add_violations(form, error)
            status = error.status
        except Conflict as error:
            refusal, status = error.text, error.status
            form = SiteYearForm(initial={**page.values, "lock_version": page.lock_version})
        else:
            messages.success(request, SITE_SAVED)
            url = reverse("suppliers:request-start", args=[data_request_id])
            return redirect_after_post(request, url)
    form.focus()
    context = {"page": page, "form": form, "refusal": refusal}
    return render_page(request, "suppliers/site_year.html", context, status=status)


@require_http_methods(["GET", "POST"])
def entry_step(
    request: HttpRequest, data_request_id: uuid.UUID, item_id: uuid.UUID, step: str
) -> HttpResponse:
    """One step of a part (03 E.3, E.6, E.7, E.8) with the htmx answers of 07 2.3."""
    actor = require_actor()
    if request.method == "GET":
        page = entry_page(actor, data_request_id, item_id, step)
        return _render_step(request, _step_view(page))
    sent = request.POST.dict()
    try:
        saved = save_entry(actor, data_request_id, item_id, step, sent)
    except ValidationFailed as error:
        page = entry_page(actor, data_request_id, item_id, step)
        view = _step_view(page, posted=sent, errors=error.violations)
        return _render_step(request, view, status=error.status)
    except Conflict as error:
        # P03 rule 3: every Conflict of an htmx form is a fragment; the sent values stay
        page = entry_page(actor, data_request_id, item_id, step)
        if error.code == "E_CONCURRENT_UPDATE":
            view = _step_view(page, conflict=_yours(page, sent))
        else:
            view = _step_view(page, posted=sent, refusal=error.text)
        return _render_step(request, view, status=error.status)
    if saved.next_step == "list":
        url = reverse("suppliers:request-start", args=[data_request_id])
        return redirect_after_post(request, url)
    if saved.next_step is not None:
        for hint in saved.hints:
            messages.warning(request, hint)
        return redirect_after_post(request, _step_url(data_request_id, item_id, saved.next_step))
    if sent.get("action") == "save_draft":
        messages.success(request, DRAFT_SAVED)
        return redirect_after_post(request, _step_url(data_request_id, item_id, step))
    page = entry_page(actor, data_request_id, item_id, step)
    return _render_step(request, _step_view(page, focus=_line_focus(sent["action"], page)))


@require_POST
def entry_submit(
    request: HttpRequest, data_request_id: uuid.UUID, item_id: uuid.UUID
) -> HttpResponse:
    """03 E.8 "Teil einreichen": 303 to the part list, else the summary with the refusal."""
    actor = require_actor()
    sent = request.POST.dict()
    try:
        submit_part(actor, data_request_id, item_id, sent)
    except ValidationFailed as error:
        page = entry_page(actor, data_request_id, item_id, "summary")
        view = _step_view(page, errors=error.violations, comment=sent.get("supplier_comment", ""))
        return _render_step(request, view, status=error.status)
    except Conflict as error:
        page = entry_page(actor, data_request_id, item_id, "summary")
        view = _step_view(page, refusal=error.text, comment=sent.get("supplier_comment", ""))
        return _render_step(request, view, status=error.status)
    messages.success(request, SUBMITTED.format(company=operator_data().company_name))
    return redirect_after_post(request, reverse("suppliers:request-start", args=[data_request_id]))


@require_POST
def entry_retract(
    request: HttpRequest, data_request_id: uuid.UUID, item_id: uuid.UUID
) -> HttpResponse:
    """03 E.14: 303 to the part list, else the summary with E_STATUS_CHANGED (409)."""
    actor = require_actor()
    try:
        retract_version(actor, data_request_id, item_id)
    except Conflict as error:
        page = entry_page(actor, data_request_id, item_id, "summary")
        return _render_step(request, _step_view(page, refusal=error.text), status=error.status)
    messages.success(request, RETRACTED)
    return redirect_after_post(request, reverse("suppliers:request-start", args=[data_request_id]))


@require_GET
def request_template(request: HttpRequest, data_request_id: uuid.UUID) -> HttpResponse:
    """03 F.2: the template "Rechenhilfe" of the request as a download (RZ-47)."""
    found = template_csv(require_actor(), data_request_id)
    response = HttpResponse(found.content, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{found.name}"'
    return response


@require_http_methods(["GET", "POST"])
def request_import(request: HttpRequest, data_request_id: uuid.UUID) -> HttpResponse:
    """03 F.3 stage 1: upload, check, then the report or the preview."""
    actor = require_actor()
    page = upload_page(actor, data_request_id)
    posted = request.method == "POST"
    form = SupplierImportForm(request.POST, request.FILES) if posted else SupplierImportForm()
    status = 422 if posted and not form.is_valid() else 200
    if posted and form.is_valid():
        file = request.FILES.get("file")
        if file is None:
            form.add_error("file", NO_FILE)
            status = 422
        else:
            upload = Upload(str(file.name), file.read(limits.SUPPLIER_CSV_MAX_BYTES + 1))
            import_id = check_supplier_csv(actor, data_request_id, upload)
            target = reverse("suppliers:import", args=[data_request_id, import_id])
            return redirect_after_post(request, target)
    context = {"form": form, "page": page}
    return render_page(request, "suppliers/import_upload.html", context, status=status)


@require_GET
def request_import_detail(
    request: HttpRequest, data_request_id: uuid.UUID, import_id: uuid.UUID
) -> HttpResponse:
    page = import_page(require_actor(), data_request_id, import_id)
    return render_page(request, "suppliers/import_detail.html", {"page": page})


@require_POST
def request_import_apply(
    request: HttpRequest, data_request_id: uuid.UUID, import_id: uuid.UUID
) -> HttpResponse:
    """Stage 2; "Trotzdem übernehmen" posts force=1 after IMP_DRAFT_CHANGED (03 CT-F)."""
    actor = require_actor()
    page = import_page(actor, data_request_id, import_id)
    outcome = apply_supplier_csv(actor, import_id, force=request.POST.get("force") == "1")
    if outcome.code is None:
        messages.success(request, IMPORT_APPLIED)
        return redirect_after_post(
            request, reverse("suppliers:request-start", args=[page.request_id])
        )
    status, text = IMPORT_REFUSALS[outcome.code]
    context = {
        "page": import_page(actor, data_request_id, import_id),
        "refusal": text or outcome.findings[0].text,
        "force": outcome.code == "IMP_DRAFT_CHANGED",
        "findings": report(outcome.findings) if outcome.code == "E_INVALID" else [],
    }
    return render_page(request, "suppliers/import_detail.html", context, status=status)


@require_POST
def request_import_discard(
    request: HttpRequest, data_request_id: uuid.UUID, import_id: uuid.UUID
) -> HttpResponse:
    actor = require_actor()
    page = import_page(actor, data_request_id, import_id)
    discard_supplier_csv(actor, import_id)
    messages.success(request, IMPORT_DISCARDED)
    return redirect_after_post(request, reverse("suppliers:request-start", args=[page.request_id]))


@require_GET
def reviews(request: HttpRequest) -> HttpResponse:
    """03 G.1: the submitted versions, oldest first."""
    rows = review_inbox(require_actor())
    return render_page(request, "suppliers/review_inbox.html", {"rows": rows})


@require_GET
def review(request: HttpRequest, version_id: uuid.UUID) -> HttpResponse:
    page = review_page(require_actor(), version_id)
    return render_page(request, "suppliers/review.html", {"page": page})


@require_POST
def review_decide(request: HttpRequest, version_id: uuid.UUID, action: str) -> HttpResponse:
    """03 G.3 and G.4: 303 to the list, else the review page with the refusal (422, 409)."""
    actor = require_actor()
    chosen = parse_action(action)
    sent = request.POST.dict()
    try:
        decide_version(actor, version_id, chosen, sent)
    except ValidationFailed as error:
        context = {"page": review_page(actor, version_id), "errors": error.violations}
        context["comment"] = sent.get("comment", "")
        return render_page(request, "suppliers/review.html", context, status=error.status)
    except Conflict as error:
        context = {"page": review_page(actor, version_id), "refusal": error.text}
        return render_page(request, "suppliers/review.html", context, status=error.status)
    messages.success(request, DECIDED[chosen])
    return redirect_after_post(request, reverse("suppliers:reviews"))
