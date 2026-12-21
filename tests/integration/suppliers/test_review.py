"""Retract, approve and return (03 E.13, E.14, G.3, G.4, AK-227; 02 RZ-57, RZ-60, RZ-61, SR-05,
SR-06): one stamp per decision, the decision and the return comment as rows, the content of a
returned or retracted version as the next draft; ML-04-4, -24, -32 and two operators at once."""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from collections.abc import Iterator

import pytest
from django.db import DatabaseError, connections
from django.db.models.functions import Now

from co2platform.audit.models import AuditEvent
from co2platform.platform.access import acting_as
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, Forbidden, ValidationFailed
from co2platform.platform.locks import try_lock_calc_run
from co2platform.suppliers.entry import entry_page, save_entry, save_site_year, start_page
from co2platform.suppliers.models import Comment, DatasetDraft, DatasetVersion, ReviewDecision
from co2platform.suppliers.review import decide_version, retract_version
from co2platform.suppliers.status import Action
from tests.builders import SITE_2025, StahlRequest, stahl_request
from tests.integration.suppliers.test_submit import fill, item_id, status, submit
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
REASON = "Bitte die Einsatzmasse der Zeile 1 prüfen."


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


@pytest.fixture
def sessions() -> Iterator[list[Session]]:
    opened = [Session(), Session()]
    yield opened
    for session in opened:
        session.close()


def submitted(world: StahlRequest) -> uuid.UUID:
    return submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST")).version_id


def version(world: StahlRequest, version_id: uuid.UUID) -> DatasetVersion:
    with acting_as(world.admin):
        return DatasetVersion.objects.get(pk=version_id)


def events(world: StahlRequest, action: str) -> list[AuditEvent]:
    with acting_as(world.admin):
        return list(AuditEvent.objects.filter(action=action))


def retract(world: StahlRequest) -> None:
    retract_version(world.supplier, world.request_id, item_id(world, "T-ROHLING-ST"))


def test_e14_retract_reopens_the_part_with_the_content_of_the_version(
    world: StahlRequest,
) -> None:
    version_id = submitted(world)
    retract(world)
    assert version(world, version_id).retracted_at is not None
    assert status(world, "T-ROHLING-ST") == "in Bearbeitung"
    page = entry_page(world.supplier, world.request_id, item_id(world, "T-ROHLING-ST"), "summary")
    assert (page.lock_version, page.values["part_output"], page.values["units_per_year"]) == (
        0,
        "10",
        "1000",
    )
    assert [(line.material, line.mass) for line in page.lines] == [("steel_unalloyed", "10,25")]
    assert page.submittable
    assert [(e.old, e.new) for e in events(world, "version.retracted")] == [
        (
            {"status": "submitted", "item_status": "submitted"},
            {"status": "retracted", "item_status": "in_progress"},
        )
    ]
    again = submit(world, "T-ROHLING-ST", 0)  # resubmitted unchanged: version 2
    assert again.version == 2
    with pytest.raises(Conflict) as twice:
        decide_version(world.admin, version_id, Action.APPROVE, {})
    assert twice.value.code == "E_STATUS_CHANGED"


def test_g3_approve_stores_the_decision_and_locks_the_part(world: StahlRequest) -> None:
    version_id = submitted(world)
    decide_version(world.admin, version_id, Action.APPROVE, {})
    assert version(world, version_id).approved_at is not None
    with acting_as(world.admin):
        decision = ReviewDecision.objects.get()
    assert (decision.decision, decision.comment_id, decision.decided_by_id) == (
        "approved",
        None,
        world.admin.user_id,
    )
    assert status(world, "T-ROHLING-ST") == "freigegeben"
    assert [e.new for e in events(world, "version.approved")] == [
        {"status": "approved", "item_status": "approved", "replaced_version_id": None}
    ]
    with pytest.raises(Conflict) as late:
        retract(world)
    assert late.value.code == "E_STATUS_CHANGED"


def test_g4_ak_227_return_needs_a_reason(world: StahlRequest) -> None:
    version_id = submitted(world)
    with pytest.raises(ValidationFailed) as refused:
        decide_version(world.admin, version_id, Action.RETURN, {"comment": "   "})
    assert refused.value.violations == {
        "comment": "Begründen Sie die Rückfrage; der Lieferant sieht den Text."
    }
    assert version(world, version_id).changes_requested_at is None


def test_e13_a_returned_part_is_answered_by_a_new_version(world: StahlRequest) -> None:
    version_id = submitted(world)
    decide_version(world.admin, version_id, Action.RETURN, {"comment": f" {REASON} "})
    with acting_as(world.admin):
        comment = Comment.objects.get()
        decision = ReviewDecision.objects.get()
    assert (comment.kind, comment.text, decision.decision, decision.comment_id) == (
        "return",
        REASON,
        "changes_requested",
        comment.pk,
    )
    assert [e.new for e in events(world, "version.changes_requested")] == [
        {
            "status": "changes_requested",
            "item_status": "changes_requested",
            "comment_id": str(comment.pk),
        }
    ]
    assert status(world, "T-ROHLING-ST") == "Rückfrage"
    item = item_id(world, "T-ROHLING-ST")
    page = entry_page(world.supplier, world.request_id, item, "summary")
    assert page.note.startswith("Rückfrage von Betreiber Test vom ")
    assert page.note.endswith(REASON)
    form = {
        "action": "line_save:1",
        "lock_version": "0",
        "line-1-material_key": "steel_unalloyed",
        "line-1-input_mass_kg": "10,5",
    }
    assert save_entry(world.supplier, world.request_id, item, "materials", form).lock_version == 1
    assert status(world, "T-ROHLING-ST") == "in Bearbeitung"
    second = submit(world, "T-ROHLING-ST", 1, supplier_comment="Masse korrigiert.")
    assert second.version == 2
    decide_version(world.admin, second.version_id, Action.APPROVE, {})
    assert status(world, "T-ROHLING-ST") == "freigegeben"


def test_each_side_has_only_its_own_actions(world: StahlRequest) -> None:
    version_id = submitted(world)
    with pytest.raises(Forbidden):
        decide_version(world.supplier, version_id, Action.APPROVE, {})
    with pytest.raises(Forbidden):
        retract_version(world.admin, world.request_id, item_id(world, "T-ROHLING-ST"))


def test_ml_04_24_the_database_owns_the_review_stamps(world: StahlRequest) -> None:
    version_id = submitted(world)
    rows = DatasetVersion.objects.filter(pk=version_id)
    with pytest.raises(DatabaseError, match="E_VERSION_TRANSITION"), acting_as(world.supplier):
        rows.update(approved_at=Now())
    with acting_as(world.admin):
        rows.update(approved_at=dt.datetime(2020, 1, 1, tzinfo=dt.UTC))
    stamped = version(world, version_id).approved_at
    assert stamped is not None and stamped.year != 2020
    with pytest.raises(DatabaseError, match="E_STAMP_FIXED"), acting_as(world.admin):
        rows.update(approved_at=Now())


def test_ml_04_32_a_retract_behind_an_uncommitted_approval_fails(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version_id = submitted(world)
    operator, supplier = sessions
    operator.begin(world.admin)
    operator.run(lambda: DatasetVersion.objects.filter(pk=version_id).update(approved_at=Now()))
    outcome: list[BaseException] = []

    def raw_retract() -> None:
        with acting_as(world.supplier):
            DatasetVersion.objects.filter(pk=version_id).update(retracted_at=Now())

    def race() -> None:
        try:
            supplier.run(raw_retract)
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    waiter = threading.Thread(target=race)
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive()  # waits at the row of the version
    operator.commit()
    waiter.join(timeout=30)
    assert len(outcome) == 1 and "E_VERSION_TRANSITION" in str(outcome[0])


def test_a_retract_waits_for_an_approval_and_then_finds_the_decision(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version_id = submitted(world)
    operator, supplier = sessions
    operator.begin(world.admin)
    operator.run(lambda: decide_version(world.admin, version_id, Action.APPROVE, {}))
    outcome: list[BaseException] = []

    def race() -> None:
        try:
            supplier.run(lambda: retract(world))
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    waiter = threading.Thread(target=race)
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive()  # waits at the row lock of the organization
    operator.commit()
    waiter.join(timeout=30)
    assert [getattr(error, "code", error) for error in outcome] == ["E_STATUS_CHANGED"]
    assert status(world, "T-ROHLING-ST") == "freigegeben"


def test_two_operators_deciding_at_once_end_in_one_decision(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version_id = submitted(world)
    first, second = sessions
    first.begin(world.admin)
    first.run(lambda: decide_version(world.admin, version_id, Action.APPROVE, {}))
    outcome: list[BaseException] = []

    def race() -> None:
        try:
            second.run(
                lambda: decide_version(world.admin, version_id, Action.RETURN, {"comment": REASON})
            )
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    waiter = threading.Thread(target=race)
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive()
    first.commit()
    waiter.join(timeout=30)
    assert [getattr(error, "code", error) for error in outcome] == ["E_STATUS_CHANGED"]
    with acting_as(world.admin):
        assert list(ReviewDecision.objects.values_list("decision", flat=True)) == ["approved"]
        assert not Comment.objects.exists()


def clock() -> dt.datetime:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        row = cursor.fetchone()
    assert row is not None and isinstance(row[0], dt.datetime)
    return row[0]


def test_ml_04_4_an_approval_waits_for_a_running_calculation(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version_id = submitted(world)
    run, approver = sessions
    run.begin(world.admin)
    assert run.run(try_lock_calc_run)  # a calculation reads the inputs
    done: list[bool] = []

    def approve() -> bool:
        decide_version(world.admin, version_id, Action.APPROVE, {})
        return True

    waiter = threading.Thread(target=lambda: done.append(approver.run(approve)))
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive() and done == []  # waits at the shared input lock
    released = run.run(clock)
    run.commit()
    waiter.join(timeout=30)
    assert done == [True]
    stamped = version(world, version_id).approved_at
    assert stamped is not None and stamped > released
    assert start_page(world.supplier, world.request_id).rows[0].status == "freigegeben"


SAVES = {
    "share": {"action": "save_draft", "units_per_year": "900"},
    "materials": {
        "action": "line_save:1",
        "line-1-material_key": "steel_unalloyed",
        "line-1-input_mass_kg": "10,5",
    },
}


@pytest.mark.parametrize("step", sorted(SAVES))
def test_k84_03_a_save_without_a_draft_waits_for_a_submit_and_finds_the_part_locked(
    world: StahlRequest, sessions: list[Session], step: str
) -> None:
    decide_version(world.admin, submitted(world), Action.RETURN, {"comment": REASON})
    item = item_id(world, "T-ROHLING-ST")
    holder, saver = sessions
    holder.begin(world.supplier)
    holder.run(lambda: submit(world, "T-ROHLING-ST", 0))  # the returned version, unchanged
    outcome: list[BaseException] = []
    form = {"lock_version": "0", **SAVES[step]}

    def race() -> None:
        try:
            saver.run(lambda: save_entry(world.supplier, world.request_id, item, step, form))
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    waiter = threading.Thread(target=race)
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive()  # waits at the row lock of the organization
    holder.commit()
    waiter.join(timeout=30)
    assert [getattr(error, "code", error) for error in outcome] == ["E_STATUS_CHANGED"]
    with acting_as(world.supplier):
        assert not DatasetDraft.objects.exists()
    assert status(world, "T-ROHLING-ST") == "eingereicht \u2013 in Prüfung"


def test_k84_04_a_second_decision_names_the_review_list(world: StahlRequest) -> None:
    version_id = submitted(world)
    decide_version(world.admin, version_id, Action.APPROVE, {})
    with pytest.raises(Conflict) as late:
        decide_version(world.admin, version_id, Action.RETURN, {"comment": REASON})
    assert (late.value.code, late.value.text) == (
        "E_STATUS_CHANGED",
        "Die Version wurde inzwischen entschieden oder zurückgezogen. Laden Sie die Prüfliste neu.",
    )
