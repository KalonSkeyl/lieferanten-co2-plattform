"""Submission and review of a part (03 E.8, E.14, G.1 to G.4; 02 RZ-54, RZ-56, RZ-57, RZ-60,
RZ-61; SR-03 to SR-06, SR-16).

Submitting freezes the checked draft as an immutable version and the site year as a site year
version (P07a review rules 2 and 3), deletes the draft and leaves the item `submitted`. Every
writer takes the shared input lock first and then the row lock of the supplier organization
(06 6.5; P07a rule 7, P07b rule 1), so form saves, CSV imports and review actions of one
supplier queue in one order.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Final

from django.db.models.functions import Now
from django.utils import timezone

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize
from co2platform.accounts.setup import default_country
from co2platform.audit import api as audit
from co2platform.calc import formulas
from co2platform.calc.allocation import AllocationKey, SiteTotals, allocate, site_values_rest
from co2platform.calc.codes import Code
from co2platform.calc.engine import ENGINE_SPEC_VERSION
from co2platform.calc.numbers import CALC_CONTEXT
from co2platform.calc.types import Dataset as CalcDataset
from co2platform.calc.types import DatasetVersion as CalcVersion
from co2platform.calc.types import (
    HybridData,
    InputLine,
    LineKind,
    MasterData,
    Part,
    PartType,
    RunParameters,
    Scope1Basis,
    SiteBlock,
    Supplier,
    Unusable,
    Variant,
)
from co2platform.erp.calc_inputs import supplier_inputs
from co2platform.factors.calc_inputs import factor_inputs
from co2platform.factors.catalog import material_choices
from co2platform.platform import csvio
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, NotFound
from co2platform.platform.locks import lock_calc_inputs_shared
from co2platform.suppliers import entry
from co2platform.suppliers.fields import (
    PATHS,
    TEXTS,
    Errors,
    FieldErrors,
    Finding,
    SiteValues,
    check_draft,
    clean_line,
    clean_path,
    clean_share,
    failed,
    plain,
)
from co2platform.suppliers.models import (
    Comment,
    DataRequestItem,
    Dataset,
    DatasetDraft,
    DatasetVersion,
    ReviewDecision,
    SiteYear,
    SiteYearVersion,
    VersionLine,
)
from co2platform.suppliers.status import (
    STAMPS,
    TRANSITIONS,
    VERSION_LABELS,
    Action,
    ItemStatus,
    VersionStatus,
    editable,
    in_review,
    item_states,
    version_status,
)

COMMENT_MAX: Final = 2000
RETURN_MAX: Final = 4000
REVIEW_TEXTS: Final[Mapping[str, str]] = {
    "E_CONFIRMATION_REQUIRED": (
        "Setzen Sie das Kästchen \u201aIch bestätige die Angaben nach bestem Wissen.\u2018"
    ),
    "E_TRADE_NOT_CONFIRMED": (
        "Bestätigen Sie, dass Sie diese Teile nicht fertigen und nicht bearbeiten."
    ),
    "E_COMMENT_REQUIRED": "Begründen Sie die Rückfrage; der Lieferant sieht den Text.",
    "E_STATUS_CHANGED": (
        "Die Version wurde inzwischen entschieden oder zurückgezogen. Laden Sie die Prüfliste neu."
    ),
    "E_DRAFT_INCOMPLETE": (
        "Das Teil hat noch Fehler. Beheben Sie sie in den genannten Schritten und reichen Sie"
        " dann ein."
    ),
}


AUDIT_ACTIONS: Final[Mapping[Action, str]] = {
    Action.RETRACT: "version.retracted",
    Action.APPROVE: "version.approved",
    Action.RETURN: "version.changes_requested",
}


@dataclass(frozen=True, slots=True)
class Submitted:
    version_id: uuid.UUID
    version: int


def submit_part(
    actor: Actor, request_id: uuid.UUID, item_id: uuid.UUID, values: Mapping[str, str]
) -> Submitted:
    """RZ-54 (ORG DRAFT COMPLETE) for one part, one transaction (03 E.8 steps 1 to 4)."""
    authorize(actor, TRANSITIONS[Action.SUBMIT].row)
    seen = entry.seen_of(values)
    comment = _supplier_comment(values)
    with acting_as(actor):
        lock_calc_inputs_shared()
        accounts.lock_supplier_org(actor.org_id)
        request, item = entry.item_of(request_id, item_id)
        status = item_states([item])[item.pk]
        draft = DatasetDraft.objects.filter(data_request_item=item).first()
        content, current = entry.base_content(item, draft)
        if request.status != "open" or not editable(status) or not content:
            raise entry.status_changed()  # DRAFT; a returned version counts (03 E.13)
        if current != seen:
            raise entry.stale()
        if any(not f.warning for f in entry.content_findings(request, item, content)):
            raise failed("action", "E_DRAFT_INCOMPLETE", REVIEW_TEXTS["E_DRAFT_INCOMPLETE"])
        raw = {k: str(v) for k, v in content.items() if isinstance(v, str)}
        path = clean_path(raw)
        _confirmed(values, path)
        version = _freeze(actor, item, raw, content, path, comment)
        if draft is not None:
            deleted, _ = DatasetDraft.objects.filter(pk=draft.pk, lock_version=seen).delete()
            if deleted == 0:
                raise entry.stale()
            DataRequestItem.objects.filter(pk=item.pk).update(draft_open=False)
    return Submitted(version.pk, version.version)


def _supplier_comment(values: Mapping[str, str]) -> str:
    text = values.get("supplier_comment", "").strip()
    errors = Errors()
    if csvio.has_control_character(text, allow="\t\r\n"):
        errors.add("supplier_comment", "VAL_TEXT_CONTROL_CHAR")
    elif len(text) > COMMENT_MAX:
        length = TEXTS["VAL_TEXT_LENGTH"].format(label="Anmerkung", min=0, max=COMMENT_MAX)
        errors.add("supplier_comment", "VAL_TEXT_LENGTH", length)
    if errors:
        raise FieldErrors(errors)
    return text


def _confirmed(values: Mapping[str, str], path: str) -> None:
    """The checkbox of 03 E.8 and, for trade goods, the trader declaration (AK-144, AK-153)."""
    errors = Errors()
    if values.get("confirmed") != "1":
        errors.add("confirmed", "E_CONFIRMATION_REQUIRED", REVIEW_TEXTS["E_CONFIRMATION_REQUIRED"])
    if path == "trade_goods" and values.get("trading_goods_confirmed") != "1":
        text = REVIEW_TEXTS["E_TRADE_NOT_CONFIRMED"]
        errors.add("trading_goods_confirmed", "E_TRADE_NOT_CONFIRMED", text)
    if errors:
        raise FieldErrors(errors)


def _freeze(
    actor: Actor,
    item: DataRequestItem,
    raw: Mapping[str, str],
    content: Mapping[str, object],
    path: str,
    comment: str,
) -> DatasetVersion:
    """03 E.8 steps 2 and 3: the site year version, the version with its lines, the first
    submission of the dataset, then AU-35 (and AU-32 for a new site year version)."""
    year = item.data_year
    hybrid: dict[str, object] = {}
    site_version: SiteYearVersion | None = None
    if path == "hybrid_site":
        site = entry.site_values(year)
        if site is None:  # the check above refuses a hybrid draft without a site year
            raise entry.status_changed()
        site_version = _site_version(actor, year, site)
        hybrid = _hybrid(raw, site, site_version)
    dataset_id = entry.dataset_of(actor, item)
    number = DatasetVersion.objects.filter(dataset_id=dataset_id).count() + 1
    keys = {key for key, _ in material_choices()}
    lines = [
        clean_line({k: str(v) for k, v in line.items()}, materials=keys)
        for line in entry.draft_lines(content)
    ]
    version = DatasetVersion.objects.create(
        supplier_org_id=actor.org_id,
        dataset_id=dataset_id,
        version=number,
        data_request_item=item,
        submitted_by_id=actor.user_id,
        line_count=len(lines),
        evidence_count=0,
        derivation_count=0,
        supplier_comment=comment or None,
        unit=item.base_unit,
        reference_period_end=dt.date(year, 12, 31),
        entry_path=path,
        gwp_basis="unknown",
        trading_goods_confirmed=path == "trade_goods",
        site_year_version=site_version,
        **hybrid,
    )
    for line_no, (material, mass) in enumerate(lines, start=1):
        VersionLine.objects.create(
            supplier_org_id=actor.org_id,
            dataset_version=version,
            line_no=line_no,
            line_type="material",
            material_id=material,
            mass_kg_per_unit=mass,
        )
    first = Dataset.objects.filter(pk=dataset_id, first_submitted_at=None).update(
        first_submitted_at=Now()
    )
    audit.record(
        action="version.submitted",
        object_type="dataset_version",
        object_id=version.pk,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        supplier_org_id=actor.org_id,
        new={
            "status": VersionStatus.SUBMITTED.value,
            "item_status": ItemStatus.SUBMITTED.value,
            "version": number,
            "variant": "hybrid",
            "dataset_id": str(dataset_id),
            "first_submission": first == 1,
            "site_year_version_id": None if site_version is None else str(site_version.pk),
        },
    )
    return version


def _hybrid(raw: Mapping[str, str], site: SiteValues, frozen: SiteYearVersion) -> dict[str, object]:
    """The values per unit of hybrid_site (05 7.3) from the frozen site values (P07a rule 3)."""
    allocation = clean_share(raw, key=site.allocation_key)
    totals = SiteTotals(
        scope1=frozen.site_scope1, s2_location=frozen.site_s2_location, s2_rest=frozen.site_s2_rest
    )
    with localcontext(CALC_CONTEXT):
        per_unit = allocate(
            totals, part_output=allocation.part_output, total_output=site.total_output
        )
    return {
        "part_output": allocation.part_output,
        "units_per_year": allocation.units_per_year,
        "scope1": per_unit.scope1,
        "scope1_other": per_unit.scope1_other,
        "scope1_basis": "unconfirmed",
        "s2_location": per_unit.s2_location,
        "s2_market": per_unit.s2_market,
        "s2_rest": per_unit.s2_rest,
        "energy_upstream_complete": False,
    }


def _site_version(actor: Actor, year: int, site: SiteValues) -> SiteYearVersion:
    """SR-16: the latest site year version if it holds the same values, else a new one with the
    fixed values of P07a rule 2."""
    site_year = SiteYear.objects.get(data_year=year, site_id=site.site_ref)
    latest = SiteYearVersion.objects.filter(site_year=site_year).order_by("-version").first()
    values: dict[str, object] = {
        "country": site.country,
        "site_scope1": site.scope1,
        "site_s2_location": site.s2_location,
        "site_s2_rest": site_values_rest(site.s2_location, Decimal(0)),
        "allocation_key": site.allocation_key.value,
        "total_output": site.total_output,
        "scrap_allowance_percent": site.scrap_allowance_percent,
    }
    if latest is not None and all(getattr(latest, k) == v for k, v in values.items()):
        return latest
    frozen = SiteYearVersion.objects.create(
        supplier_org_id=actor.org_id,
        site_year=site_year,
        site_id=site_year.site_id,
        data_year=year,
        version=1 if latest is None else latest.version + 1,
        reference_period_start=dt.date(year, 1, 1),
        reference_period_end=dt.date(year, 12, 31),
        input_mode="site_values",
        scope1_basis="unconfirmed",
        gwp_basis="unknown",
        energy_upstream_complete=False,
        engine_spec_version=ENGINE_SPEC_VERSION,
        **values,
    )
    audit.record(
        action="site_year.version_created",
        object_type="site_year_version",
        object_id=frozen.pk,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        supplier_org_id=actor.org_id,
        new={"site_id": site_year.site_id, "data_year": year, "version": frozen.version},
    )
    return frozen


def retract_version(actor: Actor, request_id: uuid.UUID, item_id: uuid.UUID) -> None:
    """RZ-57 (ORG INREV), 03 E.14: the submitted version becomes retracted, the item is in
    progress again; its draft is written from the version on the next save (Plan P08 D3)."""
    authorize(actor, TRANSITIONS[Action.RETRACT].row)
    with acting_as(actor):
        lock_calc_inputs_shared()
        accounts.lock_supplier_org(actor.org_id)
        _, item = entry.item_of(request_id, item_id)
        version = DatasetVersion.objects.filter(data_request_item=item).order_by("-version").first()
        if version is None:
            raise entry.status_changed()
        _decide(actor, version, item, Action.RETRACT)


def decide_version(
    actor: Actor, version_id: uuid.UUID, action: Action, values: Mapping[str, str]
) -> None:
    """RZ-60 (INREV) and RZ-61 (INREV, comment 1 to 4000 characters), 03 G.3 and G.4: the
    decision with its comment first (GW-37 and GW-40 want the version still open), then the
    stamp, conditional on INREV; a second operator gets E_STATUS_CHANGED."""
    if action not in (Action.APPROVE, Action.RETURN):
        raise NotFound()
    authorize(actor, TRANSITIONS[action].row)
    text = _return_comment(values) if action is Action.RETURN else ""
    with acting_as(actor):
        found = DatasetVersion.objects.filter(pk=version_id).first()
        if found is None:
            raise NotFound()
        lock_calc_inputs_shared()
        accounts.lock_supplier_org(found.supplier_org_id)
        version = DatasetVersion.objects.get(pk=version_id)
        item = DataRequestItem.objects.get(pk=version.data_request_item_id)
        if not _reviewable(version, item):
            raise _decided()
        comment = None
        if action is Action.RETURN:
            comment = Comment.objects.create(
                supplier_org_id=version.supplier_org_id,
                data_request_item=item,
                dataset_version=version,
                kind="return",
                text=text,
                author_id=actor.user_id,
            )
        ReviewDecision.objects.create(
            supplier_org_id=version.supplier_org_id,
            dataset_version=version,
            decision=TRANSITIONS[action].target.value,
            comment=comment,
            decided_by_id=actor.user_id,
        )
        _decide(actor, version, item, action, comment)


def _return_comment(values: Mapping[str, str]) -> str:
    text = values.get("comment", "").strip()
    errors = Errors()
    if not text:
        errors.add("comment", "E_COMMENT_REQUIRED", REVIEW_TEXTS["E_COMMENT_REQUIRED"])
    elif csvio.has_control_character(text, allow="\t\r\n"):
        errors.add("comment", "VAL_TEXT_CONTROL_CHAR")
    elif len(text) > RETURN_MAX:
        length = TEXTS["VAL_TEXT_LENGTH"].format(label="Kommentar", min=1, max=RETURN_MAX)
        errors.add("comment", "VAL_TEXT_LENGTH", length)
    if errors:
        raise FieldErrors(errors)
    return text


def _decided() -> Conflict:
    """The version was decided or retracted since the operator loaded the review list
    (AK-234); the text names the review page, not the supplier's part list (K84-04)."""
    return Conflict("E_STATUS_CHANGED", text=REVIEW_TEXTS["E_STATUS_CHANGED"])


def _reviewable(version: DatasetVersion, item: DataRequestItem) -> bool:
    return in_review(version_status(version), item_cancelled=item.cancelled_at is not None)


def _decide(
    actor: Actor,
    version: DatasetVersion,
    item: DataRequestItem,
    action: Action,
    comment: Comment | None = None,
) -> None:
    """The stamp of the transition as a conditional update on INREV (GR-06), then AU-36, AU-37
    or AU-38 with the status of version and item before and after."""
    transition = TRANSITIONS[action]
    refused = entry.status_changed if action is Action.RETRACT else _decided
    if not _reviewable(version, item):
        raise refused()
    before = item_states([item])[item.pk]
    updated = DatasetVersion.objects.filter(
        pk=version.pk, approved_at=None, changes_requested_at=None, retracted_at=None
    ).update(**{STAMPS[transition.target]: Now()})
    if updated == 0:
        raise refused()
    new: dict[str, audit.JsonValue] = {
        "status": transition.target.value,
        "item_status": item_states([item])[item.pk].value,
    }
    if comment is not None:
        new["comment_id"] = str(comment.pk)
    if action is Action.APPROVE:
        replaced = (
            DatasetVersion.objects.filter(
                dataset_id=version.dataset_id, version__lt=version.version
            )
            .exclude(approved_at=None)
            .order_by("-version")
            .values_list("pk", flat=True)
            .first()
        )
        new["replaced_version_id"] = None if replaced is None else str(replaced)
    audit.record(
        action=AUDIT_ACTIONS[action],
        object_type="dataset_version",
        object_id=version.pk,
        actor_user_id=actor.user_id,
        actor_org_id=actor.org_id,
        supplier_org_id=version.supplier_org_id,
        old={"status": VersionStatus.SUBMITTED.value, "item_status": before.value},
        new=new,
    )


PREVIEW_TEXTS: Final[Mapping[str, str]] = {
    "E_PREVIEW_NOT_CALCULABLE": (
        "Die Vorschau ist nicht rechenbar: {reasons}. Sie können trotzdem freigeben."
    ),
    "NO_FACTOR_SET": "kein aktiver Faktorsatz",
    "DS_LINE_NO_FACTOR": "Zeile {line}: kein Emissionsfaktor für den Werkstoff",
    "OTHER": "{code}",
    "PREVIEW": "Vorschau: {total} kg CO2e je {unit} (aktiver Faktorsatz {factor_set}).",
}


@dataclass(frozen=True, slots=True)
class InboxRow:
    version_id: uuid.UUID
    supplier: str
    part_no: str
    part_name: str
    version: int
    path: str
    data_year: int
    submitted_at: str


@dataclass(frozen=True, slots=True)
class ReviewLine:
    line_no: int
    material: str
    mass: str


@dataclass(frozen=True, slots=True)
class ReviewPage:
    version_id: uuid.UUID
    supplier: str
    part_no: str
    part_name: str
    version: int
    status: str
    path: str
    data_year: int
    unit: str
    submitted_at: str
    supplier_comment: str
    values: tuple[tuple[str, str], ...]
    lines: tuple[ReviewLine, ...]
    findings: tuple[Finding, ...]
    preview: str
    reviewable: bool


def parse_action(text: str) -> Action:
    """The decision of a route segment: `approve` or `return`, else 404."""
    if text not in (Action.APPROVE.value, Action.RETURN.value):
        raise NotFound()
    return Action(text)


def review_inbox(actor: Actor) -> tuple[InboxRow, ...]:
    """03 G.1 without filters, counters and paging (Plan P08 "Nicht in P08"): every submitted
    version of an item that is not cancelled, oldest first (RZ-56 SUB)."""
    authorize(actor, "RZ-56")
    with acting_as(actor):
        versions = (
            DatasetVersion.objects.filter(
                approved_at=None,
                changes_requested_at=None,
                retracted_at=None,
                data_request_item__cancelled_at=None,
            )
            .select_related("data_request_item", "supplier_org")
            .order_by("submitted_at", "id")
        )
        return tuple(
            InboxRow(
                v.pk,
                v.supplier_org.name,
                v.data_request_item.part_no,
                v.data_request_item.name,
                v.version,
                PATHS.get(v.entry_path, v.entry_path),
                v.data_request_item.data_year,
                timezone.localtime(v.submitted_at).strftime("%d.%m.%Y %H:%M"),
            )
            for v in versions
        )


def review_page(actor: Actor, version_id: uuid.UUID) -> ReviewPage:
    """03 G.2 in the scope of P08: head, values, lines, the findings of the supplier check on
    the frozen site values and the preview of the calculation (AK-606)."""
    authorize(actor, "RZ-56")
    with acting_as(actor):
        version = (
            DatasetVersion.objects.filter(pk=version_id)
            .select_related("data_request_item", "supplier_org", "site_year_version")
            .first()
        )
        if version is None:
            raise NotFound()
        item = version.data_request_item
        frozen = version.site_year_version
        site = None if frozen is None else frozen_site(frozen)
        stored = list(VersionLine.objects.filter(dataset_version=version).order_by("line_no"))
        names = dict(material_choices())
        content = entry.version_content(version)
        others = (
            ()
            if site is None
            else entry.other_allocations(
                item.data_year, site.allocation_key, exclude={item.pk}, org=version.supplier_org_id
            )
        )
        found = check_draft(
            {k: str(v) for k, v in content.items() if isinstance(v, str)},
            [(int(str(line["line_id"])), line) for line in _string_lines(content)],
            site=site,
            year=item.data_year,
            others=others,
            part_mass=item.kg_per_base_unit,
            base_unit=item.base_unit,
            materials=set(names),
        )
        preview = _preview(version, item, stored)
    status = version_status(version)
    values: list[tuple[str, str]] = []
    if version.part_output is not None:
        values.append((f"Anteil eines {version.unit}", plain(version.part_output)))
        units = version.units_per_year
        values.append(("Jahresmenge", "nicht angegeben" if units is None else plain(units)))
    if frozen is not None and site is not None:
        values += [
            ("Standort-Jahr", f"{frozen.site_id} {frozen.data_year}, Version {frozen.version}"),
            ("Gesamte Produktionsmenge", plain(site.total_output)),
        ]
    for label, number in (
        ("Scope 1 je Einheit", version.scope1),
        ("Scope 2 je Einheit", version.s2_rest),
    ):
        if number is not None:
            values.append((label, plain(number)))
    return ReviewPage(
        version_id=version.pk,
        supplier=version.supplier_org.name,
        part_no=item.part_no,
        part_name=item.name,
        version=version.version,
        status=VERSION_LABELS[status],
        path=PATHS.get(version.entry_path, version.entry_path),
        data_year=item.data_year,
        unit=version.unit,
        submitted_at=timezone.localtime(version.submitted_at).strftime("%d.%m.%Y %H:%M"),
        supplier_comment=version.supplier_comment or "",
        values=tuple(values),
        lines=tuple(
            ReviewLine(
                line.line_no,
                names.get(line.material_id or "", line.material_id or ""),
                "" if line.mass_kg_per_unit is None else plain(line.mass_kg_per_unit),
            )
            for line in stored
        ),
        findings=found,
        preview=preview,
        reviewable=in_review(status, item_cancelled=item.cancelled_at is not None),
    )


def _string_lines(content: Mapping[str, object]) -> list[dict[str, str]]:
    return [{k: str(v) for k, v in line.items()} for line in entry.draft_lines(content)]


def frozen_site(frozen: SiteYearVersion) -> SiteValues:
    """The site values a version was submitted with (SR-16)."""
    return SiteValues(
        site_ref=frozen.site_id,
        country=frozen.country,
        scope1=frozen.site_scope1,
        s2_location=frozen.site_s2_location,
        allocation_key=AllocationKey(frozen.allocation_key),
        total_output=frozen.total_output,
        scrap_allowance_percent=frozen.scrap_allowance_percent,
    )


def _preview(version: DatasetVersion, item: DataRequestItem, stored: list[VersionLine]) -> str:
    """The version alone through calc.formulas.hybrid with the active factor set at q = 1, in
    CALC_CONTEXT (AK-606; 06 6.3). Not calculable: the text of E_PREVIEW_NOT_CALCULABLE."""
    now = timezone.now()
    inputs = factor_inputs(now)
    if inputs is None:
        return preview_text([PREVIEW_TEXTS["NO_FACTOR_SET"]])
    year, end = item.data_year, dt.date(item.data_year, 12, 31)
    frozen = version.site_year_version
    supplier_id = str(version.supplier_org_id)
    # As the run does (05 2.5): the supplier's country and flags from the ERP as of now; without
    # an entry the own country, or the country of the frozen site.
    known = {s.supplier_id: s for s in supplier_inputs(now)}.get(supplier_id)
    own = default_country() if frozen is None else frozen.country
    supplier = known or Supplier(supplier_id=supplier_id, country=own)
    country = supplier.country
    site = None
    if frozen is not None and version.scope1 is not None and version.s2_rest is not None:
        site = SiteBlock(
            data_year=year,
            reference_period_end=end,
            country=frozen.country,
            scope1=version.scope1,
            scope1_other=version.scope1_other,
            scope1_basis=Scope1Basis.UNCONFIRMED,
            s2_rest=version.s2_rest,
        )
    lines = tuple(
        InputLine(
            kind=LineKind.MATERIAL, material_key=line.material_id, mass_kg=line.mass_kg_per_unit
        )
        for line in stored
    )
    hybrid = HybridData(
        trading_goods_confirmed=version.trading_goods_confirmed, site=site, lines=lines
    )
    calc_version = CalcVersion(
        version=version.version, recorded_at=version.recorded_at, unit=version.unit, hybrid=hybrid
    )
    dataset = CalcDataset(
        dataset_id=str(version.dataset_id),
        part_id=str(item.part_id),
        supplier_id=supplier_id,
        data_year=year,
        variant=Variant.HYBRID,
        reference_period_end=end,
        versions=(calc_version,),
    )
    part = Part(
        part_id=str(item.part_id),
        part_type=PartType.PURCHASED,
        base_unit=item.base_unit,
        kg_per_base_unit=item.kg_per_base_unit,
        material=item.material_id,
        supplier_id=supplier_id,
    )
    master = MasterData(
        parts=(part,),
        suppliers=(supplier,),
        datasets=(dataset,),
        factor_set=inputs.factor_set,
        factors=tuple(inputs.factors.values()),
    )
    params = RunParameters(
        run_year=year, cutoff=now, cutoff_date=now.date(), default_country=default_country()
    )
    ctx = formulas.context(master, inputs.factor_set, params, pcf_end=end, pcf_start=None)
    with localcontext(CALC_CONTEXT):
        result = formulas.hybrid(ctx, dataset, calc_version, part, Decimal(1), country)
        if isinstance(result, list):
            return preview_text([unusable_reason(u) for u in result])
        total = sum((c.emissions for c in result.components), Decimal(0))
    name = f"{inputs.factor_set.factor_set_id} v{inputs.factor_set.version}"
    return PREVIEW_TEXTS["PREVIEW"].format(total=plain(total), unit=version.unit, factor_set=name)


def unusable_reason(unusable: Unusable) -> str:
    if unusable.code is Code.DS_LINE_NO_FACTOR:
        return PREVIEW_TEXTS["DS_LINE_NO_FACTOR"].format(line=unusable.line_no)
    return PREVIEW_TEXTS["OTHER"].format(code=unusable.code.value)


def preview_text(reasons: list[str]) -> str:
    return PREVIEW_TEXTS["E_PREVIEW_NOT_CALCULABLE"].format(reasons="; ".join(reasons))


@dataclass(frozen=True, slots=True)
class ApprovedVersion:
    version_id: uuid.UUID
    dataset_id: uuid.UUID
    supplier_org_id: uuid.UUID
    part_id: uuid.UUID
    data_year: int
    version: int
    approved_at: dt.datetime


def approved_versions(part_ids: Collection[uuid.UUID], year: int) -> tuple[ApprovedVersion, ...]:
    """For the loader of P09 (05 5.1 S1, S2: only approved versions count): every approved
    version of the datasets of the parts and data year, ordered by part and dataset, the latest
    version first. P09 picks per dataset the version whose `approved_at` is on or before the
    cutoff (K84-02), so a version approved after it must not hide an earlier one. Revocations
    (G.7) are not written yet; P09 reads them with the loader. Callers are inside acting_as."""
    rows = (
        DatasetVersion.objects.filter(
            dataset__part_id__in=part_ids, dataset__data_year=year, approved_at__isnull=False
        )
        .select_related("dataset")
        .order_by("dataset__part_id", "dataset_id", "-version")
    )
    return tuple(
        ApprovedVersion(
            v.pk,
            v.dataset_id,
            v.supplier_org_id,
            v.dataset.part_id,
            v.dataset.data_year,
            v.version,
            v.approved_at,
        )
        for v in rows
        if v.approved_at is not None
    )
