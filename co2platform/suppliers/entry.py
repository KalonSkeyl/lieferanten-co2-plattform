"""Supplier entry by form (03 PR-E): start page, site year, the steps of one part (02 RZ-48,
RZ-49, RZ-51, RZ-65, RZ-67 with ORG and EDIT).

The draft is one document of raw strings (02 IS-04): `entry_path`,
`part_output`, `units_per_year` and `lines` (each with `line_id`, `line_type`, `material`,
`mass_kg_per_unit`) plus `next_line_id`. Every save compares the change number of the page
(`lock_version`, 03 GR-06 Nr. 1); "Weiter" checks the step and stores nothing on an error,
"Zwischenspeichern" stores the raw values (GR-13). Line actions are idempotent (Q-30): a line
id that was added or deleted already answers success without a change. The draft holds no
site year id: the binding is the one site year of the request year (P07a D4).
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Now
from django.utils import timezone

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize
from co2platform.accounts.selectors import operator_data
from co2platform.calc.allocation import Allocation, AllocationKey
from co2platform.factors.catalog import material_choices
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import lock_calc_inputs_shared
from co2platform.suppliers.fields import (
    LINE_FORM,
    LINES_MAX,
    TEXTS,
    FieldErrors,
    Finding,
    SiteValues,
    check_draft,
    check_share,
    clean_path,
    clean_share,
    clean_site,
    failed,
    line_errors,
    line_field,
    plain,
    raw_errors,
)
from co2platform.suppliers.models import (
    Comment,
    DataRequest,
    DataRequestItem,
    Dataset,
    DatasetDraft,
    DatasetVersion,
    SiteYear,
    VersionLine,
)
from co2platform.suppliers.status import (
    ITEM_LABELS,
    ItemStatus,
    VersionStatus,
    editable,
    item_states,
    version_status,
)

MASS_STEP: Final = Decimal("0.000001")
STEPS: Final = ("path", "share", "materials", "summary")
STEP_TITLES: Final[Mapping[str, str]] = {
    "path": "Lieferweg",
    "share": "Anteil dieses Teils",
    "materials": "Einsatzliste",
    "summary": "Zusammenfassung",
}
SITE_FIELDS: Final = (
    "site_ref",
    "country",
    "site_scope1",
    "site_scope2_location",
    "allocation_key",
    "total_output",
    "scrap_allowance_percent",
)
STEP_FIELDS: Final[Mapping[str, tuple[str, ...]]] = {
    "path": ("entry_path",),
    "share": ("part_output", "units_per_year"),
    "materials": (),
    "summary": ("entry_path", "part_output", "units_per_year"),
}
LINE_FIELDS: Final[Mapping[str, str]] = {form: stored for stored, form in LINE_FORM.items()}
ACTION: Final = re.compile(
    r"(next|save_draft)|line_(save|delete):([0-9]{1,4})|line_add:material:([0-9]{1,4})"
)
LOCK_VERSION: Final = re.compile(r"[0-9]{1,9}")
ENTRY_TEXTS: Final[Mapping[str, str]] = {
    "E_CONCURRENT_UPDATE": (
        "Dieser Entwurf wurde inzwischen in einem anderen Fenster oder von einer anderen Person"
        " geändert. Ihre Eingaben sind unten noch sichtbar; übertragen Sie sie in die aktuelle"
        " Fassung."
    ),
    "E_STATUS_CHANGED": (
        "Dieses Teil lässt sich gerade nicht bearbeiten. Laden Sie die Teileliste neu."
    ),
    "E_BAD_ACTION": "Die Aktion ist unbekannt. Laden Sie die Seite neu.",
}


@dataclass(frozen=True, slots=True)
class Line:
    line_id: int
    material: str
    mass: str


@dataclass(frozen=True, slots=True)
class PartRow:
    item_id: uuid.UUID
    part_no: str
    supplier_part_no: str
    name: str
    status: str
    path: str


@dataclass(frozen=True, slots=True)
class StartPage:
    request_id: uuid.UUID
    data_year: int
    due_date: str
    message: str
    site_saved: bool
    rows: tuple[PartRow, ...]


@dataclass(frozen=True, slots=True)
class SiteYearPage:
    request_id: uuid.UUID
    data_year: int
    exists: bool
    lock_version: int
    values: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class EntryPage:
    request_id: uuid.UUID
    item_id: uuid.UUID
    part_no: str
    supplier_part_no: str
    part_name: str
    base_unit: str
    part_mass: str
    units_hint: str
    data_year: int
    step: str
    steps: tuple[str, ...]
    lock_version: int
    values: Mapping[str, str]
    lines: tuple[Line, ...]
    next_line_id: int
    site: SiteValues | None
    materials: tuple[tuple[str, str], ...]
    hints: tuple[str, ...]
    findings: tuple[Finding, ...] = ()
    status: ItemStatus = ItemStatus.REQUESTED
    company: str = ""
    note: str = ""

    @property
    def submittable(self) -> bool:
        """DRAFT of 02 6.2 for the summary: an item that may be edited with a stored draft or
        a returned version (03 E.13: resubmitting it unchanged is allowed)."""
        return editable(self.status) and bool(self.values.get("entry_path") or self.lines)

    @property
    def writable(self) -> bool:
        """Only the page of a part that may be edited carries buttons that save (K84-01)."""
        return editable(self.status)

    @property
    def retractable(self) -> bool:
        return self.status is ItemStatus.SUBMITTED

    @property
    def status_label(self) -> str:
        return ITEM_LABELS[self.status]

    @property
    def hint_count(self) -> int:
        return sum(1 for f in self.findings if f.warning)

    @property
    def number(self) -> int:
        return self.steps.index(self.step) + 1

    @property
    def title(self) -> str:
        return STEP_TITLES[self.step]


@dataclass(frozen=True, slots=True)
class Saved:
    lock_version: int
    next_step: str | None
    changed: bool
    hints: tuple[str, ...] = ()


def steps_of(path: str) -> tuple[str, ...]:
    """Step order of 03 E.3: trade goods have no share step."""
    return ("path", "materials", "summary") if path == "trade_goods" else STEPS


def start_page(actor: Actor, request_id: uuid.UUID) -> StartPage:
    """03 E.1 Nr. 1, 4 and 5 for one request: header, site year state and the parts."""
    authorize(actor, "RZ-40")
    with acting_as(actor):
        request = request_of(request_id)
        items = list(
            DataRequestItem.objects.filter(data_request=request, cancelled_at=None).order_by(
                "part_no"
            )
        )
        drafts = {
            d.data_request_item_id: d
            for d in DatasetDraft.objects.filter(data_request_item__in=items)
        }
        states = item_states(items)
        site = SiteYear.objects.filter(data_year=request.data_year).exists()
    rows = tuple(
        PartRow(
            item.pk,
            item.part_no,
            item.supplier_part_no or "",
            item.name,
            ITEM_LABELS[states[item.pk]],
            str(drafts[item.pk].entry_path or "") if item.pk in drafts else "",
        )
        for item in items
    )
    due = request.due_date.strftime("%d.%m.%Y")
    return StartPage(request.pk, request.data_year, due, request.message, site, rows)


@dataclass(frozen=True, slots=True)
class RequestRow:
    request_id: uuid.UUID
    data_year: int
    due_date: str
    status: str
    items: int


REQUEST_STATUS: Final[Mapping[str, str]] = {
    "open": "offen",
    "closed": "abgeschlossen",
    "cancelled": "zurückgezogen",
}


def request_list(actor: Actor) -> tuple[RequestRow, ...]:
    """RZ-40: the requests of the own organization (RLS), newest data year first."""
    authorize(actor, "RZ-40")
    with acting_as(actor):
        requests = list(DataRequest.objects.order_by("-data_year", "created_at"))
        items = DataRequestItem.objects.filter(cancelled_at=None)
        counts = Counter(items.values_list("data_request_id", flat=True))
    return tuple(
        RequestRow(
            r.pk,
            r.data_year,
            r.due_date.strftime("%d.%m.%Y"),
            REQUEST_STATUS.get(r.status, r.status),
            counts[r.pk],
        )
        for r in requests
    )


def site_year_page(actor: Actor, request_id: uuid.UUID) -> SiteYearPage:
    authorize(actor, "RZ-65")
    with acting_as(actor):
        request = request_of(request_id)
        site = _site_year(request.data_year)
    if site is None:
        defaults = {"site_ref": "Hauptstandort", "allocation_key": AllocationKey.MASS.value}
        return SiteYearPage(request.pk, request.data_year, False, 0, defaults)
    values = {field: str(site.content.get(field, "")) for field in SITE_FIELDS}
    return SiteYearPage(request.pk, request.data_year, True, site.lock_version, values)


def save_site_year(actor: Actor, request_id: uuid.UUID, values: Mapping[str, str]) -> None:
    """RZ-67: the one site year of the request year (P07a D4), checked whole before storing."""
    authorize(actor, "RZ-67")
    seen = seen_of(values)
    with acting_as(actor):
        # D4 wants one site year per organization and year: concurrent first saves queue here
        accounts.lock_supplier_org(actor.org_id)
        request = request_of(request_id)
        site = _site_year(request.data_year)
        if site is not None:
            values = {**values, "site_ref": site.site_id}
        cleaned = clean_site(values)
        content = {field: values.get(field, "").strip() for field in SITE_FIELDS}
        if site is None:
            if seen != 0:
                raise stale()
            SiteYear.objects.create(
                supplier_org_id=actor.org_id,
                site_id=cleaned.site_ref,
                data_year=request.data_year,
                content=content,
                lock_version=1,
                updated_by_id=actor.user_id,
            )
            return
        updated = SiteYear.objects.filter(pk=site.pk, lock_version=seen).update(
            content=content,
            lock_version=F("lock_version") + 1,
            updated_at=Now(),
            updated_by_id=actor.user_id,
        )
        if updated == 0:
            raise stale()


def entry_page(
    actor: Actor, request_id: uuid.UUID, item_id: uuid.UUID, step: str, hints: tuple[str, ...] = ()
) -> EntryPage:
    authorize(actor, "RZ-48")
    with acting_as(actor):
        request, item = item_of(request_id, item_id)
        draft = DatasetDraft.objects.filter(data_request_item=item).first()
        content, lock_version = base_content(item, draft)
        site = site_values(request.data_year)
        materials = material_choices()
        note = return_note(item)
        found = content_findings(request, item, content) if step in ("materials", "summary") else ()
        status = item_states([item])[item.pk]
    path = str(content.get("entry_path", ""))
    steps = steps_of(path)
    if step not in steps:
        raise NotFound()
    values = {field: str(content.get(field, "")) for field in STEP_FIELDS[step]}
    lines = tuple(
        Line(
            int(str(line["line_id"])),
            str(line.get("material", "")),
            str(line.get("mass_kg_per_unit", "")),
        )
        for line in draft_lines(content)
    )
    return EntryPage(
        request_id=request.pk,
        item_id=item.pk,
        part_no=item.part_no,
        supplier_part_no=item.supplier_part_no or "",
        part_name=item.name,
        base_unit=item.base_unit,
        part_mass="" if item.kg_per_base_unit is None else plain(item.kg_per_base_unit),
        units_hint="" if item.item_units_hint is None else plain(item.item_units_hint),
        data_year=request.data_year,
        step=step,
        steps=steps,
        lock_version=lock_version,
        values=values,
        lines=lines,
        next_line_id=int(str(content.get("next_line_id", 1))),
        site=site,
        materials=materials,
        hints=hints,
        findings=found,
        status=status,
        company=operator_data().company_name,
        note=note,
    )


def draft_findings(actor: Actor, request_id: uuid.UUID, item_id: uuid.UUID) -> tuple[Finding, ...]:
    """The whole check of one part draft against the current site year (K82-02): the summary
    shows it and P08 calls it when the part is submitted."""
    authorize(actor, "RZ-48")
    with acting_as(actor):
        request, item = item_of(request_id, item_id)
        draft = DatasetDraft.objects.filter(data_request_item=item).first()
        return content_findings(request, item, base_content(item, draft)[0])


def content_findings(
    request: DataRequest, item: DataRequestItem, content: Mapping[str, object]
) -> tuple[Finding, ...]:
    site = site_values(request.data_year)
    others = () if site is None else _other_allocations(item, site.allocation_key)
    return check_draft(
        {key: str(value) for key, value in content.items() if isinstance(value, str)},
        [
            (int(str(line["line_id"])), {k: str(v) for k, v in line.items()})
            for line in draft_lines(content)
        ],
        site=site,
        year=request.data_year,
        others=others,
        part_mass=item.kg_per_base_unit,
        base_unit=item.base_unit,
        materials={key for key, _ in material_choices()},
    )


def save_entry(
    actor: Actor,
    request_id: uuid.UUID,
    item_id: uuid.UUID,
    step: str,
    values: Mapping[str, str],
) -> Saved:
    """One POST of a step (RZ-49; line actions RZ-51), one transaction."""
    found = ACTION.fullmatch(values.get("action", ""))
    if found is None or step not in STEPS:
        raise ValidationFailed({"action": ENTRY_TEXTS["E_BAD_ACTION"]})
    authorize(actor, "RZ-51" if found[1] is None else "RZ-49")
    fields = [
        field for field in values if field not in ("action", "lock_version", "csrfmiddlewaretoken")
    ]
    errors = raw_errors(values, fields)
    if errors:
        raise FieldErrors(errors)
    seen = seen_of(values)
    with acting_as(actor):
        request, item = item_of(request_id, item_id)
        draft = DatasetDraft.objects.filter(data_request_item=item).first()
        if step == "share" or draft is None:
            # I-20 sums the drafts of all parts of the organization: one share at a time (K82-04).
            # Without a draft the part may be a returned or retracted one that a submit freezes
            # at the same time: wait for it, then read again (K84-03). Order: P08 D4.
            lock_calc_inputs_shared()
            accounts.lock_supplier_org(actor.org_id)
            draft = DatasetDraft.objects.filter(data_request_item=item).first()
        _editable(request, item)
        content, current = base_content(item, draft)
        if _repeated(found, content):
            return Saved(current, None, False)
        if seen != current:
            raise stale()
        content, next_step, hints = _apply(found, step, values, content, request, item)
        version = _store(actor, item, draft, content, seen, next_step or step)
    return Saved(version, next_step, True, hints)


def _apply(
    found: re.Match[str],
    step: str,
    values: Mapping[str, str],
    content: dict[str, object],
    request: DataRequest,
    item: DataRequestItem,
) -> tuple[dict[str, object], str | None, tuple[str, ...]]:
    if "entry_path" in STEP_FIELDS[step] and values.get("entry_path", ""):
        clean_path(values)  # the CHECK of the draft and the column length are no input check
    content = {**content, **{f: values.get(f, "") for f in STEP_FIELDS[step] if f in values}}
    lines = [dict(line) for line in draft_lines(content)]
    if step == "materials":
        for line in lines:
            line_id = line["line_id"]
            for form, stored in LINE_FIELDS.items():
                if line_field(int(str(line_id)), form) in values:
                    line[stored] = values[line_field(int(str(line_id)), form)]
    hints: tuple[str, ...] = ()
    next_step: str | None = None
    action, line_action, line_id, add_id = found[1], found[2], found[3], found[4]
    if add_id is not None:
        if len(lines) >= LINES_MAX:
            raise failed("lines", "E_LINES_TOO_MANY")
        lines.append(
            {
                "line_id": int(add_id),
                "line_type": "material",
                "material": "",
                "mass_kg_per_unit": "",
            }
        )
        content["next_line_id"] = int(add_id) + 1
    elif line_action == "delete":
        lines = [line for line in lines if line["line_id"] != int(line_id)]
    elif line_action == "save":
        matching = [line for line in lines if line["line_id"] == int(line_id)]
        if not matching:  # deleted in another window: the page is stale, not a repetition
            raise stale()
        _check_line(matching[0], int(line_id))
    elif action == "next":
        if step == "materials":
            lines = [line for line in lines if _filled(line)]  # 03 E.7: empty rows are dropped
        hints = _check_step(step, content, lines, request, item)
        steps = steps_of(str(content.get("entry_path", "")))
        position = steps.index(step) if step in steps else 0
        next_step = steps[position + 1] if position + 1 < len(steps) else "list"
        if step == "path" and not lines:
            lines = [_first_line(content, request, item)]
            content["next_line_id"] = 2
    content["lines"] = lines
    return content, next_step, hints


def _filled(line: Mapping[str, object]) -> bool:
    return bool(
        str(line.get("material", "")).strip() or str(line.get("mass_kg_per_unit", "")).strip()
    )


def _check_step(
    step: str,
    content: dict[str, object],
    lines: list[dict[str, object]],
    request: DataRequest,
    item: DataRequestItem,
) -> tuple[str, ...]:
    raw = {key: str(value) for key, value in content.items() if isinstance(value, str)}
    if step == "path":
        path = clean_path(raw)
        if path == "hybrid_site" and site_values(request.data_year) is None:
            text = TEXTS["E_SITE_DATASET_MISSING"].format(year=request.data_year)
            raise failed("entry_path", "E_SITE_DATASET_MISSING", text)
        return ()
    if step == "share":
        site = site_values(request.data_year)
        if site is None:
            text = TEXTS["E_SITE_DATASET_MISSING"].format(year=request.data_year)
            raise failed("part_output", "E_SITE_DATASET_MISSING", text)
        allocation = clean_share(raw, key=site.allocation_key)
        others = _other_allocations(item, site.allocation_key)
        return check_share(
            allocation,
            site=site,
            others=others,
            part_mass=item.kg_per_base_unit,
            unit=item.base_unit,
        )
    if step == "materials":
        if not lines:
            raise failed("lines", "E_LINES_MISSING")
        for line in lines:
            _check_line(line, int(str(line["line_id"])))
    return ()


def _check_line(line: Mapping[str, object], line_id: int) -> None:
    keys = {key for key, _ in material_choices()}
    errors = line_errors(line_id, {k: str(v) for k, v in line.items()}, materials=keys)
    if errors:
        raise FieldErrors(errors)


def _first_line(
    content: Mapping[str, object], request: DataRequest, item: DataRequestItem
) -> dict[str, object]:
    path = str(content.get("entry_path", ""))
    return prefill_line(item, site_values(request.data_year), path=path)


def prefill_line(item: DataRequestItem, site: SiteValues | None, *, path: str) -> dict[str, object]:
    """03 E.7: material and weight from the operator's part master, the input mass with the
    scrap allowance of the site year for hybrid_site; the form and the CSV template use it."""
    mass = item.kg_per_base_unit
    if mass is not None and site is not None and path == "hybrid_site":
        factor = 1 + site.scrap_allowance_percent / 100
        mass = (mass * factor).quantize(MASS_STEP, rounding=ROUND_HALF_UP)
    return {
        "line_id": 1,
        "line_type": "material",
        "material": item.material_id or "",
        "mass_kg_per_unit": "" if mass is None else plain(mass),
    }


def _other_allocations(item: DataRequestItem, key: AllocationKey) -> tuple[Allocation, ...]:
    return other_allocations(item.data_year, key, exclude={item.pk})


def other_allocations(
    year: int,
    key: AllocationKey,
    *,
    exclude: Collection[uuid.UUID],
    org: uuid.UUID | None = None,
) -> tuple[Allocation, ...]:
    """The shares of the other parts of the same site year with a quantity n (05 7.4): per item
    that is not cancelled its draft, else its latest version (P07a rule 4, Plan P08 D6);
    `exclude` names the items whose share is being decided (the form: one, the CSV: its parts).
    The supplier sees its own items only (RLS); the operator names the organization in `org`."""
    items = DataRequestItem.objects.filter(data_year=year, cancelled_at=None).exclude(
        pk__in=exclude
    )
    if org is not None:
        items = items.filter(supplier_org_id=org)
    raws: dict[uuid.UUID, dict[str, str]] = {}
    for version in DatasetVersion.objects.filter(data_request_item__in=items).order_by("version"):
        raws[version.data_request_item_id] = {
            "entry_path": version.entry_path,
            **version_share(version),
        }
    for draft in DatasetDraft.objects.filter(data_request_item__in=items):
        content = dict(draft.content)
        raws[draft.data_request_item_id] = {
            k: str(v) for k, v in content.items() if isinstance(v, str)
        }
    others: list[Allocation] = []
    for raw in raws.values():
        if raw.get("entry_path") != "hybrid_site":
            continue
        try:
            allocation = clean_share(raw, key=key)
        except ValidationFailed:
            continue
        if allocation.units_per_year is not None:
            others.append(allocation)
    return tuple(others)


def version_share(version: DatasetVersion) -> dict[str, str]:
    """The share of a version as the raw strings of a draft (P07a rule 3: read with clean_share)."""
    return {
        "part_output": "" if version.part_output is None else plain(version.part_output),
        "units_per_year": "" if version.units_per_year is None else plain(version.units_per_year),
    }


def _store(
    actor: Actor,
    item: DataRequestItem,
    draft: DatasetDraft | None,
    content: dict[str, object],
    seen: int,
    step: str,
) -> int:
    path = str(content.get("entry_path", "")) or None
    steps = steps_of(path or "")
    position = steps.index(step) + 1 if step in steps else len(steps)
    dataset_id = None if draft is None else draft.dataset_id
    if path is not None and dataset_id is None:
        dataset_id = dataset_of(actor, item)
    if draft is None:
        try:
            with transaction.atomic(using=APP_ALIAS):
                DatasetDraft.objects.create(
                    supplier_org_id=actor.org_id,
                    data_request_item=item,
                    dataset_id=dataset_id,
                    entry_path=path,
                    current_step=position,
                    content=content,
                    lock_version=1,
                    updated_by_id=actor.user_id,
                )
        except IntegrityError as error:
            raise stale() from error
        DataRequestItem.objects.filter(pk=item.pk).update(draft_open=True)
        return 1
    updated = DatasetDraft.objects.filter(pk=draft.pk, lock_version=seen).update(
        dataset_id=dataset_id,
        entry_path=path,
        current_step=position,
        content=content,
        lock_version=F("lock_version") + 1,
        updated_at=Now(),
        updated_by_id=actor.user_id,
    )
    if updated == 0:
        raise stale()
    return seen + 1


def write_draft(
    actor: Actor, item: DataRequestItem, content: dict[str, object], *, seen: int | None
) -> int:
    """The draft of the CSV import (Plan P07b D1): the store of the form after its last step.
    The caller holds the import lock; `seen` is the change number its check read (0: no draft),
    so a draft saved since refuses with E_CONCURRENT_UPDATE; None (force) takes the stored one."""
    draft = DatasetDraft.objects.filter(data_request_item=item).first()
    if seen is None:
        seen = 0 if draft is None else draft.lock_version
    steps = steps_of(str(content.get("entry_path", "")))
    return _store(actor, item, draft, content, seen, steps[-1])


def dataset_of(actor: Actor, item: DataRequestItem) -> uuid.UUID:
    """SR-02, 03 E.3: the first save with a path finds or creates the dataset; a run reads
    datasets, so the writer takes the shared input lock first (06 6.5 Regel 3)."""
    lock_calc_inputs_shared()
    dataset, _ = Dataset.objects.get_or_create(
        supplier_org_id=actor.org_id,
        part_id=item.part_id,
        data_year=item.data_year,
        variant="hybrid",
    )
    return dataset.pk


def _repeated(found: re.Match[str], content: Mapping[str, object]) -> bool:
    """Q-30 and 07 2.3: only `line_add` of a line that exists and `line_delete` of a line that
    is gone answer success without a change; `line_save` of a missing line is a stale page."""
    known = {int(str(line["line_id"])) for line in draft_lines(content)}
    if found[4] is not None:
        return int(found[4]) < int(str(content.get("next_line_id", 1)))
    return found[2] == "delete" and int(found[3]) not in known


def base_content(
    item: DataRequestItem, draft: DatasetDraft | None
) -> tuple[dict[str, object], int]:
    """The document of the part and its change number: the draft, else the latest version with
    change number 0 (03 E.13, E.14; Plan P08 D5; K84-01). A returned or retracted part edits
    from it and the next save writes the draft from it; a submitted or approved part shows it
    (writes stay refused by `_editable`); nothing for a part without a version."""
    if draft is not None:
        return dict(draft.content), draft.lock_version
    latest = DatasetVersion.objects.filter(data_request_item=item).order_by("-version").first()
    return ({}, 0) if latest is None else (version_content(latest), 0)


def version_content(version: DatasetVersion) -> dict[str, object]:
    """A version as a draft document of raw strings (P07a rule 1: `material`,
    `mass_kg_per_unit`)."""
    lines: list[dict[str, object]] = [
        {
            "line_id": line.line_no,
            "line_type": "material",
            "material": line.material_id or "",
            "mass_kg_per_unit": ""
            if line.mass_kg_per_unit is None
            else plain(line.mass_kg_per_unit),
        }
        for line in VersionLine.objects.filter(dataset_version=version).order_by("line_no")
    ]
    content: dict[str, object] = {"entry_path": version.entry_path}
    if version.entry_path == "hybrid_site":
        content |= version_share(version)
    return {**content, "lines": lines, "next_line_id": len(lines) + 1}


def return_note(item: DataRequestItem) -> str:
    """03 E.13: the reason of the latest return while the item is returned or edited after it."""
    latest = DatasetVersion.objects.filter(data_request_item=item).order_by("-version").first()
    if latest is None or version_status(latest) is not VersionStatus.CHANGES_REQUESTED:
        return ""
    comment = Comment.objects.filter(dataset_version=latest, kind="return").first()
    if comment is None:
        return ""
    day = timezone.localtime(comment.created_at).strftime("%d.%m.%Y")
    return f"Rückfrage von {operator_data().company_name} vom {day}: {comment.text}"


def draft_lines(content: Mapping[str, object]) -> list[Mapping[str, object]]:
    """The lines of a draft document; anything that is not a line is left out."""
    lines = content.get("lines", [])
    return [line for line in lines if isinstance(line, dict)] if isinstance(lines, list) else []


def request_of(request_id: uuid.UUID) -> DataRequest:
    """The request if the caller sees it (RLS), else 404; callers are inside acting_as."""
    request = DataRequest.objects.filter(pk=request_id).first()
    if request is None:
        raise NotFound()
    return request


def item_of(request_id: uuid.UUID, item_id: uuid.UUID) -> tuple[DataRequest, DataRequestItem]:
    request = request_of(request_id)
    item = DataRequestItem.objects.filter(pk=item_id, data_request=request).first()
    if item is None:
        raise NotFound()
    return request, item


def _editable(request: DataRequest, item: DataRequestItem) -> None:
    """EDIT of 02 6.2: request open and the item requested, in progress or returned; a submitted
    or approved item is locked (correction after approval, RZ-63, is not built; Plan P08 D5)."""
    if request.status != "open" or not editable(item_states([item])[item.pk]):
        raise status_changed()


def status_changed() -> Conflict:
    return Conflict("E_STATUS_CHANGED", text=ENTRY_TEXTS["E_STATUS_CHANGED"])


def _site_year(year: int) -> SiteYear | None:
    return SiteYear.objects.filter(data_year=year).order_by("site_id").first()


def site_values(year: int) -> SiteValues | None:
    """The checked values of the one site year of the year (P07a D4); None without one."""
    site = _site_year(year)
    if site is None:
        return None
    return clean_site({k: str(v) for k, v in dict(site.content).items()})


def seen_of(values: Mapping[str, str]) -> int:
    text = values.get("lock_version", "")
    if not LOCK_VERSION.fullmatch(text):
        raise stale()
    return int(text)


def stale() -> Conflict:
    return Conflict("E_CONCURRENT_UPDATE", text=ENTRY_TEXTS["E_CONCURRENT_UPDATE"])
