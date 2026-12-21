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
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Final

from django.db.models.functions import Now

from co2platform.accounts import services as accounts
from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.calc.allocation import SiteTotals, allocate, site_values_rest
from co2platform.calc.engine import ENGINE_SPEC_VERSION
from co2platform.calc.numbers import CALC_CONTEXT
from co2platform.factors.catalog import material_choices
from co2platform.platform import csvio
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, NotFound
from co2platform.platform.locks import lock_calc_inputs_shared
from co2platform.suppliers import entry
from co2platform.suppliers.fields import (
    TEXTS,
    Errors,
    FieldErrors,
    SiteValues,
    clean_line,
    clean_path,
    clean_share,
    failed,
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
