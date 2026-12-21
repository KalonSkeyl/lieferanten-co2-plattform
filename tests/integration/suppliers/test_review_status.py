"""The review tables (04 K7, K8; GW-37, GW-40) and the item status they drive: the part
list shows it, the form refuses a submitted or approved part and takes a returned one again."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, IntegrityError

from co2platform.platform.access import acting_as
from co2platform.platform.errors import Conflict
from co2platform.suppliers.entry import save_entry, start_page
from co2platform.suppliers.models import Comment, DatasetVersion, ReviewDecision
from tests.builders import StahlRequest, stahl_request, stored_version

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def world() -> StahlRequest:
    return stahl_request()


def status(world: StahlRequest, part_no: str) -> str:
    rows = start_page(world.supplier, world.request_id).rows
    return next(row.status for row in rows if row.part_no == part_no)


def save_draft(world: StahlRequest, part_no: str, lock_version: str = "0") -> None:
    values = {"action": "save_draft", "entry_path": "trade_goods", "lock_version": lock_version}
    save_entry(world.supplier, world.request_id, world.items[part_no].pk, "path", values)


@pytest.mark.parametrize(
    ("stamp", "shown"),
    [
        ("", "eingereicht \u2013 in Prüfung"),
        ("changes_requested_at", "Rückfrage"),
        ("approved_at", "freigegeben"),
        ("retracted_at", "in Bearbeitung"),
    ],
)
def test_the_part_list_shows_the_status_of_the_latest_version(
    world: StahlRequest, stamp: str, shown: str
) -> None:
    assert status(world, "T-WELLE-ST") == "angefragt"
    stored_version(world, "T-WELLE-ST", stamp=stamp)
    assert status(world, "T-WELLE-ST") == shown


@pytest.mark.parametrize("stamp", ["", "approved_at"])
def test_a_submitted_or_approved_part_is_not_editable(world: StahlRequest, stamp: str) -> None:
    stored_version(world, "T-WELLE-ST", stamp=stamp)
    with pytest.raises(Conflict) as refused:
        save_draft(world, "T-WELLE-ST")
    assert refused.value.code == "E_STATUS_CHANGED"


@pytest.mark.parametrize("stamp", ["changes_requested_at", "retracted_at"])
def test_a_returned_or_retracted_part_is_editable_again(world: StahlRequest, stamp: str) -> None:
    stored_version(world, "T-WELLE-ST", stamp=stamp)
    save_draft(world, "T-WELLE-ST")
    assert status(world, "T-WELLE-ST") == "in Bearbeitung"


def test_gw_37_a_decision_needs_the_operator_and_an_open_version(world: StahlRequest) -> None:
    version = stored_version(world, "T-WELLE-ST")
    fields = {
        "supplier_org_id": version.supplier_org_id,
        "dataset_version": version,
        "decision": "approved",
    }
    with pytest.raises(DatabaseError, match="E_REVIEW_CONTEXT"), acting_as(world.supplier):
        ReviewDecision.objects.create(**fields, decided_by_id=world.supplier.user_id)
    with acting_as(world.admin):
        ReviewDecision.objects.create(**fields, decided_by_id=world.admin.user_id)
        DatasetVersion.objects.filter(pk=version.pk).update(approved_at=version.submitted_at)
    second = stored_version(world, "T-ROHLING-ST", stamp="approved_at")
    with pytest.raises(DatabaseError, match="E_REVIEW_CONTEXT"), acting_as(world.admin):
        ReviewDecision.objects.create(
            **{**fields, "dataset_version": second}, decided_by_id=world.admin.user_id
        )


def test_gw_40_and_the_check_a_return_needs_its_comment(world: StahlRequest) -> None:
    version = stored_version(world, "T-WELLE-ST")
    comment = {
        "supplier_org_id": version.supplier_org_id,
        "data_request_item_id": version.data_request_item_id,
        "dataset_version": version,
        "kind": "return",
        "text": "Bitte die Masse prüfen.",
    }
    with pytest.raises(DatabaseError, match="E_COMMENT_CONTEXT"), acting_as(world.supplier):
        Comment.objects.create(**comment, author_id=world.supplier.user_id)
    with pytest.raises(IntegrityError, match="rvd_85020740_check"), acting_as(world.admin):
        ReviewDecision.objects.create(
            supplier_org_id=version.supplier_org_id,
            dataset_version=version,
            decision="changes_requested",
            decided_by_id=world.admin.user_id,
        )
    with acting_as(world.admin):
        made = Comment.objects.create(**comment, author_id=world.admin.user_id)
        ReviewDecision.objects.create(
            supplier_org_id=version.supplier_org_id,
            dataset_version=version,
            decision="changes_requested",
            comment=made,
            decided_by_id=world.admin.user_id,
        )
