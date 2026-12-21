"""Review status of versions and items as data (02 F02-37 A-8, F02-42; 03 E.8, E.14, G.3, G.4):
the status of a version from its stamps, the status of an item from its draft and versions, and
the review actions with matrix row, source and target status. One helper per matrix condition
(EDIT, DRAFT, INREV), shared by pages and services (review P03 rule 4, P05 rule 4)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, Protocol

from co2platform.suppliers.models import DataRequestItem, DatasetDraft, DatasetVersion


class VersionStatus(StrEnum):
    SUBMITTED = "submitted"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    RETRACTED = "retracted"


class ItemStatus(StrEnum):
    REQUESTED = "requested"
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    CANCELLED = "cancelled"


VERSION_LABELS: Final[Mapping[VersionStatus, str]] = {
    VersionStatus.SUBMITTED: "eingereicht \u2013 in Prüfung",
    VersionStatus.CHANGES_REQUESTED: "Rückfrage",
    VersionStatus.APPROVED: "freigegeben",
    VersionStatus.RETRACTED: "zurückgezogen",
}
ITEM_LABELS: Final[Mapping[ItemStatus, str]] = {
    ItemStatus.REQUESTED: "angefragt",
    ItemStatus.IN_PROGRESS: "in Bearbeitung",
    ItemStatus.SUBMITTED: "eingereicht \u2013 in Prüfung",
    ItemStatus.CHANGES_REQUESTED: "Rückfrage",
    ItemStatus.APPROVED: "freigegeben",
    ItemStatus.CANCELLED: "storniert",
}
# EDIT of 02 6.2: the item statuses whose draft the supplier may write.
EDITABLE: Final = frozenset(
    {ItemStatus.REQUESTED, ItemStatus.IN_PROGRESS, ItemStatus.CHANGES_REQUESTED}
)


class Action(StrEnum):
    SUBMIT = "submit"
    RETRACT = "retract"
    APPROVE = "approve"
    RETURN = "return"


@dataclass(frozen=True, slots=True)
class Transition:
    """One review action: its matrix row, the version status it starts from (None: a draft is
    submitted) and the version status it leaves."""

    row: str
    source: VersionStatus | None
    target: VersionStatus
    label: str


TRANSITIONS: Final[Mapping[Action, Transition]] = {
    Action.SUBMIT: Transition("RZ-54", None, VersionStatus.SUBMITTED, "Teil einreichen"),
    Action.RETRACT: Transition(
        "RZ-57", VersionStatus.SUBMITTED, VersionStatus.RETRACTED, "Einreichung zurückziehen"
    ),
    Action.APPROVE: Transition(
        "RZ-60", VersionStatus.SUBMITTED, VersionStatus.APPROVED, "Freigeben"
    ),
    Action.RETURN: Transition(
        "RZ-61", VersionStatus.SUBMITTED, VersionStatus.CHANGES_REQUESTED, "Zurückgeben"
    ),
}
# The stamp column each target status sets (GW-30: exactly one per context).
STAMPS: Final[Mapping[VersionStatus, str]] = {
    VersionStatus.RETRACTED: "retracted_at",
    VersionStatus.APPROVED: "approved_at",
    VersionStatus.CHANGES_REQUESTED: "changes_requested_at",
}


class Stamped(Protocol):
    @property
    def retracted_at(self) -> datetime | None: ...
    @property
    def approved_at(self) -> datetime | None: ...
    @property
    def changes_requested_at(self) -> datetime | None: ...


def version_status(version: Stamped) -> VersionStatus:
    """A-8 of 02 F02-37: retracted, else approved, else changes_requested, else submitted."""
    if version.retracted_at is not None:
        return VersionStatus.RETRACTED
    if version.approved_at is not None:
        return VersionStatus.APPROVED
    if version.changes_requested_at is not None:
        return VersionStatus.CHANGES_REQUESTED
    return VersionStatus.SUBMITTED


def item_status(*, cancelled: bool, draft: bool, versions: Sequence[VersionStatus]) -> ItemStatus:
    """F02-42 in its order; `versions` ascending by number. A retracted latest version counts as
    a draft again (E.14, Plan P08 D3): the draft is written on the next save."""
    if cancelled:
        return ItemStatus.CANCELLED
    if VersionStatus.SUBMITTED in versions:
        return ItemStatus.SUBMITTED
    if draft or (versions and versions[-1] is VersionStatus.RETRACTED):
        return ItemStatus.IN_PROGRESS
    decided = [
        s for s in versions if s in (VersionStatus.APPROVED, VersionStatus.CHANGES_REQUESTED)
    ]
    if decided and decided[-1] is VersionStatus.CHANGES_REQUESTED:
        return ItemStatus.CHANGES_REQUESTED
    if VersionStatus.APPROVED in versions:
        return ItemStatus.APPROVED
    return ItemStatus.REQUESTED


def editable(status: ItemStatus) -> bool:
    """EDIT without the request status (the caller checks `open`)."""
    return status in EDITABLE


def in_review(status: VersionStatus, *, item_cancelled: bool) -> bool:
    """INREV: the version is submitted and its item is not cancelled."""
    return status is VersionStatus.SUBMITTED and not item_cancelled


def item_states(items: Iterable[DataRequestItem]) -> dict[uuid.UUID, ItemStatus]:
    """The status of each item in two queries; callers are inside acting_as."""
    chosen = list(items)
    drafts = set(
        DatasetDraft.objects.filter(data_request_item__in=chosen).values_list(
            "data_request_item_id", flat=True
        )
    )
    versions: dict[uuid.UUID, list[VersionStatus]] = {}
    for version in DatasetVersion.objects.filter(data_request_item__in=chosen).order_by("version"):
        versions.setdefault(version.data_request_item_id, []).append(version_status(version))
    return {
        item.pk: item_status(
            cancelled=item.cancelled_at is not None,
            draft=item.pk in drafts,
            versions=versions.get(item.pk, []),
        )
        for item in chosen
    }
