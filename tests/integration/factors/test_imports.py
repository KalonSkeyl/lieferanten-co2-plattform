"""Two-stage factor import of 06 10.4 (03 L.1, GR-12; AK-037, AK-053, AK-700 for factors)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.db.models.functions import Now

from co2platform.audit.models import AuditEvent
from co2platform.factors import changes, imports
from co2platform.factors.changes import ChangeSet
from co2platform.factors.imports import apply_import, check_import, discard_import
from co2platform.factors.models import (
    EmissionFactorVersion,
    FactorSetEntry,
    FactorSetVersion,
    ImportLog,
)
from co2platform.platform import limits, staging
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import LockNamespace, lock_exclusive
from co2platform.platform.models import StagedUpload
from tests.builders import active_user, factor_file, factor_line, operator_org
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
STEEL = factor_file(factor_line())


@pytest.fixture
def admins() -> tuple[Actor, Actor]:
    org = operator_org()
    first = active_user(org, role="operator_admin", email="admin@example.test")
    second = active_user(org, role="operator_admin", email="admin2@example.test")
    return tuple(  # type: ignore[return-value]
        Actor(user_id=u.pk, org_id=org.pk, org_kind=OrgKind.OPERATOR, role=Role.OPERATOR_ADMIN)
        for u in (first, second)
    )


@pytest.fixture
def admin(admins: tuple[Actor, Actor]) -> Actor:
    return admins[0]


@pytest.fixture
def session() -> Iterator[Session]:
    opened = Session()
    yield opened
    opened.close()


def check(actor: Actor, content: bytes = STEEL, draft: str = "") -> uuid.UUID:
    return check_import(actor, file_name="faktoren.csv", content=content, factor_set_id=draft)


def states(actor: Actor, import_id: uuid.UUID) -> list[str]:
    with acting_as(actor):
        return list(
            ImportLog.objects.filter(import_id=import_id)
            .order_by("version")
            .values_list("state", flat=True)
        )


def uploads(actor: Actor) -> int:
    with acting_as(actor):
        return StagedUpload.objects.count()


def test_valid_file_is_staged_with_preview(admin: Actor) -> None:
    import_id = check(admin)
    with acting_as(admin):
        log = ImportLog.objects.get(import_id=import_id)
        upload = staging.load(log.staged_upload_id, "factors")
    assert (log.state, log.row_count, log.counts) == (
        "validated",
        1,
        {"new": 1, "version": 0, "unchanged": 0, "factor_set_id": ""},
    )
    assert upload is not None
    assert (upload.expired, upload.sha256) == (False, staging.sha256(STEEL))
    assert log.fingerprint is not None
    assert log.previous_applied_import_id is None


def test_invalid_file_keeps_only_the_report(admin: Actor) -> None:
    import_id = check(admin, factor_file(factor_line(), factor_line(factor_id="F-2", licence="")))
    with acting_as(admin):
        log = ImportLog.objects.get(import_id=import_id)
    assert log.state == "invalid"
    assert [(row["line"], row["code"]) for row in log.report] == [(3, "FAC_LICENCE_MISSING")]
    assert uploads(admin) == 0


def test_apply_writes_everything_and_deletes_the_file(admin: Actor) -> None:
    import_id = check(admin)
    assert apply_import(admin, import_id).state == "applied"
    assert states(admin, import_id) == ["validated", "applied"]
    assert uploads(admin) == 0
    with acting_as(admin):
        assert EmissionFactorVersion.objects.count() == 1
        event = AuditEvent.objects.values_list("action", "new").get()
    assert event == (
        "factor_import.applied",
        {"state": "applied", "rows": 1, "new": 1, "versions": 0, "factor_set_id": None},
    )


def test_same_file_twice_gives_applied_no_changes(admin: Actor) -> None:
    apply_import(admin, check(admin))
    second = check(admin)
    assert apply_import(admin, second).state == "applied_no_changes"
    with acting_as(admin):
        assert EmissionFactorVersion.objects.count() == 1


def test_pr_a_6_draft_from_the_file(admin: Actor) -> None:
    import_id = check(admin, draft="TEST-2026")
    apply_import(admin, import_id)
    with acting_as(admin):
        draft = FactorSetVersion.objects.get(factor_set_ref__factor_set_id="TEST-2026")
        entries = FactorSetEntry.objects.filter(factor_set_version=draft).count()
    assert (draft.status, entries) == ("draft", 1)


def test_k80_08_a_draft_from_the_file_is_audited_as_factor_set_created(admin: Actor) -> None:
    import_id = check(admin, draft="TEST-2026")
    apply_import(admin, import_id)
    with acting_as(admin):
        draft = FactorSetVersion.objects.get(factor_set_ref__factor_set_id="TEST-2026")
        events = list(
            AuditEvent.objects.order_by("occurred_at").values_list(
                "action", "object_type", "object_id", "actor_user_id", "new"
            )
        )
    assert [event[0] for event in events] == ["factor_set.created", "factor_import.applied"]
    assert events[0][1:] == (
        "factor_set",
        draft.factor_set_ref_id,
        admin.user_id,
        {"factor_set_id": "TEST-2026", "version": 1, "status": "draft", "entries": 1},
    )


def test_k80_08_an_import_without_a_draft_writes_no_factor_set_event(admin: Actor) -> None:
    apply_import(admin, check(admin))
    with acting_as(admin):
        assert list(AuditEvent.objects.values_list("action", flat=True)) == [
            "factor_import.applied"
        ]


def test_draft_needs_one_factor_per_triple(admin: Actor) -> None:
    content = factor_file(factor_line(), factor_line(factor_id="F-STEEL-2"))
    import_id = check(admin, content, draft="TEST-2026")
    with acting_as(admin):
        log = ImportLog.objects.get(import_id=import_id)
    assert [(row["line"], row["code"], row["text"]) for row in log.report] == [
        (3, "FS_DUPLICATE_ENTRY", "Für steel_unalloyed, DE gibt es zwei Einträge.")
    ]


def test_k80_12_one_bad_row_among_good_ones_writes_nothing_and_names_the_file_line(
    admin: Actor,
) -> None:
    content = factor_file(
        factor_line(factor_id="F-1"),
        factor_line(factor_id="F-2"),
        factor_line(factor_id="F-3", region="Deutschland"),
        factor_line(factor_id="F-4"),
        factor_line(factor_id="F-5"),
    )
    import_id = check(admin, content)
    with acting_as(admin):
        log = ImportLog.objects.get(import_id=import_id)
        assert (log.state, log.row_count, log.counts) == ("invalid", 5, {})
        assert [(row["line"], row["column"], row["code"]) for row in log.report] == [
            (4, "region", "VAL_ENUM")
        ]
        assert not EmissionFactorVersion.objects.exists()
    assert uploads(admin) == 0
    with pytest.raises(Conflict) as caught:
        apply_import(admin, import_id)
    assert caught.value.code == "E_STATUS_CHANGED"
    with acting_as(admin):
        assert not EmissionFactorVersion.objects.exists()


def test_k80_12_a_control_character_is_reported_once_with_its_file_line(admin: Actor) -> None:
    import_id = check(
        admin, factor_file(factor_line(), factor_line(factor_id="F-2", licence="Frei\x07"))
    )
    with acting_as(admin):
        log = ImportLog.objects.get(import_id=import_id)
    assert log.state == "invalid"
    assert [(row["line"], row["column"], row["code"]) for row in log.report] == [
        (3, "licence", "VAL_TEXT_CONTROL_CHAR")
    ]


def test_k80_12_a_stored_factor_that_changed_since_the_check_ends_in_e_invalid(
    admin: Actor,
) -> None:
    stale = check(admin)
    apply_import(admin, check(admin, factor_file(factor_line(region="AT"))))
    outcome = apply_import(admin, stale)
    assert (outcome.state, outcome.code) == ("validated", "E_INVALID")
    assert [(f.line, f.column, f.code) for f in outcome.findings] == [
        (2, "region", "FAC_IMMUTABLE_CHANGED")
    ]
    assert states(admin, stale) == ["validated"]
    assert uploads(admin) == 1
    with acting_as(admin):
        assert list(
            EmissionFactorVersion.objects.values_list("emission_factor__region", flat=True)
        ) == ["AT"]


def test_ak_853_draft_id_pattern_and_taken(admin: Actor) -> None:
    with pytest.raises(ValidationFailed):
        check(admin, draft="test 2026")
    apply_import(admin, check(admin, draft="TEST-2026"))
    with pytest.raises(Conflict) as caught:
        check(admin, factor_file(factor_line(factor_id="F-2")), draft="TEST-2026")
    assert caught.value.text == "Die Kennung TEST-2026 gibt es bereits."


def test_ak_037_other_applied_import_makes_the_preview_stale(admin: Actor) -> None:
    first = check(admin)
    second = check(admin, factor_file(factor_line(factor_id="F-2")))
    apply_import(admin, first)
    outcome = apply_import(admin, second)
    assert (outcome.state, outcome.code) == ("expired", "IMP_STALE")
    assert states(admin, second) == ["validated", "expired"]
    with acting_as(admin):
        assert list(
            EmissionFactorVersion.objects.values_list("emission_factor__factor_id", flat=True)
        ) == ["F-STEEL-DE"]
    assert uploads(admin) == 0


def test_ak_053_expired_preview_once(admin: Actor) -> None:
    import_id = check(admin)
    with acting_as(admin):
        StagedUpload.objects.update(expires_at=Now() - timedelta(seconds=1))
    assert apply_import(admin, import_id).code == "IMP_STALE"
    with pytest.raises(Conflict) as caught:
        apply_import(admin, import_id)
    assert caught.value.code == "E_STATUS_CHANGED"
    assert states(admin, import_id) == ["validated", "expired"]


def test_ownstg_other_admin_sees_nothing(admins: tuple[Actor, Actor]) -> None:
    owner, other = admins
    import_id = check(owner)
    with pytest.raises(NotFound):
        apply_import(other, import_id)
    with pytest.raises(NotFound):
        discard_import(other, import_id)
    assert uploads(other) == 0
    assert uploads(owner) == 1


def test_discard_deletes_the_file(admin: Actor) -> None:
    import_id = check(admin)
    discard_import(admin, import_id)
    assert states(admin, import_id) == ["validated", "discarded"]
    assert uploads(admin) == 0
    with pytest.raises(Conflict):
        apply_import(admin, import_id)


def test_ak_700_database_error_changes_nothing(
    admin: Actor, monkeypatch: pytest.MonkeyPatch
) -> None:
    import_id = check(admin)

    written = changes.write_changes

    def broken(planned: ChangeSet, *, user_id: uuid.UUID | None, draft_id: str | None) -> None:
        written(planned, user_id=user_id, draft_id=draft_id)
        raise IntegrityError("foreign key violation the check does not see")

    monkeypatch.setattr(imports, "write_changes", broken)
    outcome = apply_import(admin, import_id)
    assert (outcome.state, outcome.code) == ("validated", "IMP_DB_CONSTRAINT")
    assert str(import_id) in outcome.findings[0].text
    assert states(admin, import_id) == ["validated"]
    assert uploads(admin) == 1
    with acting_as(admin):
        assert not EmissionFactorVersion.objects.exists()


def test_import_lock_ends_with_e_import_running(
    admin: Actor, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "LOCK_TIMEOUT_IMPORT", timedelta(milliseconds=200))
    session.begin(admin)
    session.run(lambda: lock_exclusive(LockNamespace.FACTOR_IMPORT))
    with pytest.raises(Conflict) as caught:
        check(admin)
    assert caught.value.code == "E_IMPORT_RUNNING"
    session.rollback()
    check(admin)
