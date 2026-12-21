"""Status of versions (02 F02-37 A-8) and items (F02-42) as data; Plan P08 D3 for retracted."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import pytest

from co2platform.suppliers.status import (
    TRANSITIONS,
    Action,
    ItemStatus,
    VersionStatus,
    editable,
    in_review,
    item_status,
    version_status,
)

NOW = dt.datetime(2026, 3, 1, tzinfo=dt.UTC)
S, R, A, X = (
    VersionStatus.SUBMITTED,
    VersionStatus.CHANGES_REQUESTED,
    VersionStatus.APPROVED,
    VersionStatus.RETRACTED,
)


@dataclass(frozen=True)
class Stamps:
    retracted_at: dt.datetime | None = None
    approved_at: dt.datetime | None = None
    changes_requested_at: dt.datetime | None = None


@pytest.mark.parametrize(
    ("stamps", "expected"),
    [
        (Stamps(), S),
        (Stamps(changes_requested_at=NOW), R),
        (Stamps(approved_at=NOW), A),
        (Stamps(retracted_at=NOW), X),
    ],
)
def test_a_8_the_stamp_names_the_version_status(stamps: Stamps, expected: VersionStatus) -> None:
    assert version_status(stamps) is expected


@pytest.mark.parametrize(
    ("cancelled", "draft", "versions", "expected"),
    [
        (False, False, [], ItemStatus.REQUESTED),
        (False, True, [], ItemStatus.IN_PROGRESS),
        (False, False, [S], ItemStatus.SUBMITTED),
        (False, False, [X], ItemStatus.IN_PROGRESS),
        (False, False, [X, S], ItemStatus.SUBMITTED),
        (False, False, [R], ItemStatus.CHANGES_REQUESTED),
        (False, True, [R], ItemStatus.IN_PROGRESS),
        (False, False, [R, A], ItemStatus.APPROVED),
        (False, False, [A, R], ItemStatus.CHANGES_REQUESTED),
        (True, True, [S], ItemStatus.CANCELLED),
    ],
)
def test_f02_42_the_item_status_in_its_order(
    cancelled: bool, draft: bool, versions: list[VersionStatus], expected: ItemStatus
) -> None:
    assert item_status(cancelled=cancelled, draft=draft, versions=versions) is expected


def test_edit_and_inrev_conditions() -> None:
    assert [s for s in ItemStatus if editable(s)] == [
        ItemStatus.REQUESTED,
        ItemStatus.IN_PROGRESS,
        ItemStatus.CHANGES_REQUESTED,
    ]
    assert in_review(S, item_cancelled=False)
    assert not in_review(S, item_cancelled=True)
    assert not in_review(R, item_cancelled=False)


def test_the_review_actions_start_from_a_submitted_version() -> None:
    assert {a: (t.row, t.source, t.target) for a, t in TRANSITIONS.items()} == {
        Action.SUBMIT: ("RZ-54", None, S),
        Action.RETRACT: ("RZ-57", S, X),
        Action.APPROVE: ("RZ-60", S, A),
        Action.RETURN: ("RZ-61", S, R),
    }
