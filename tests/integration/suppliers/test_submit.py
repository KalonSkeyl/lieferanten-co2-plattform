"""Submitting a part (03 E.8, AK-144, AK-153; 02 RZ-54, SR-03, SR-16; P07a review rules 2 to 4):
the checked draft becomes an immutable version with its lines, the site year a frozen site year
version; ML-04-17, -22, -30 at the version tables; submit against CSV apply and form save."""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.db import DatabaseError
from django.utils import timezone

from co2platform.audit.models import AuditEvent
from co2platform.calc.allocation import Allocation, AllocationKey
from co2platform.platform.access import acting_as
from co2platform.platform.errors import Conflict, ValidationFailed
from co2platform.suppliers.entry import (
    other_allocations,
    save_entry,
    save_site_year,
    start_page,
)
from co2platform.suppliers.imports import Upload, apply_supplier_csv, check_supplier_csv
from co2platform.suppliers.models import (
    DataRequestItem,
    Dataset,
    DatasetDraft,
    DatasetVersion,
    SiteYearVersion,
    VersionLine,
)
from co2platform.suppliers.review import Submitted, retract_version, submit_part
from tests.builders import SITE_2025, StahlRequest, stahl_request
from tests.integration.suppliers.test_csv_check import csv, rohling
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
CONFIRMED = {"confirmed": "1"}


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


def item_id(world: StahlRequest, part_no: str) -> uuid.UUID:
    return world.items[part_no].pk


def fill(
    world: StahlRequest, part_no: str, *, output: str = "10", mass: str = "", lines: int = 1
) -> int:
    """path, share and materials of a hybrid_site draft with `lines` steel lines; returns the
    change number the summary shows."""
    item = item_id(world, part_no)

    def step(name: str, version: int, **values: str) -> int:
        form = {"action": "next", "lock_version": str(version), **values}
        return save_entry(world.supplier, world.request_id, item, name, form).lock_version

    version = step("path", 0, entry_path="hybrid_site")
    version = step("share", version, part_output=output, units_per_year="1000")
    for line_id in range(2, lines + 1):
        form = {"action": f"line_add:material:{line_id}", "lock_version": str(version)}
        version = save_entry(world.supplier, world.request_id, item, "materials", form).lock_version
    cells = {f"line-{n}-material_key": "steel_unalloyed" for n in range(1, lines + 1)}
    if mass:
        cells |= {f"line-{n}-input_mass_kg": mass for n in range(1, lines + 1)}
    return step("materials", version, **cells)


def submit(world: StahlRequest, part_no: str, version: int, **values: str) -> Submitted:
    form = {"lock_version": str(version), **CONFIRMED, **values}
    return submit_part(world.supplier, world.request_id, item_id(world, part_no), form)


def status(world: StahlRequest, part_no: str) -> str:
    rows = start_page(world.supplier, world.request_id).rows
    return next(row.status for row in rows if row.part_no == part_no)


def test_e8_submit_freezes_the_draft_and_the_site_year(world: StahlRequest) -> None:
    done = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST"), supplier_comment=" Danke ")
    assert done.version == 1
    with acting_as(world.supplier):
        version = DatasetVersion.objects.get(pk=done.version_id)
        site = SiteYearVersion.objects.get()
        lines = list(VersionLine.objects.filter(dataset_version=version).order_by("line_no"))
        dataset = Dataset.objects.get(pk=version.dataset_id)
        item = DataRequestItem.objects.get(pk=item_id(world, "T-ROHLING-ST"))
        assert not DatasetDraft.objects.filter(data_request_item=item).exists()
    assert (version.entry_path, version.unit, version.reference_period_end) == (
        "hybrid_site",
        "H87",
        dt.date(2025, 12, 31),
    )
    assert (version.gwp_basis, version.scope1_basis, version.energy_upstream_complete) == (
        "unknown",
        "unconfirmed",
        False,
    )
    assert (version.part_output, version.units_per_year) == (Decimal(10), Decimal(1000))
    assert (version.scope1, version.s2_location, version.s2_rest) == (
        Decimal("5.000000"),
        Decimal("3.000000"),
        Decimal("3.000000"),
    )
    assert (version.line_count, version.supplier_comment, version.site_year_version_id) == (
        1,
        "Danke",
        site.pk,
    )
    assert [(ln.line_no, ln.material_id, ln.mass_kg_per_unit) for ln in lines] == [
        (1, "steel_unalloyed", Decimal("10.250000"))
    ]
    assert (site.version, site.input_mode, site.scope1_basis, site.gwp_basis) == (
        1,
        "site_values",
        "unconfirmed",
        "unknown",
    )
    assert (site.reference_period_start, site.reference_period_end) == (
        dt.date(2025, 1, 1),
        dt.date(2025, 12, 31),
    )
    assert (site.site_scope1, site.site_s2_rest, site.engine_spec_version) == (
        Decimal("500000.000000"),
        Decimal("300000.000000"),
        "calc-spec-2.7",
    )
    assert dataset.first_submitted_at is not None
    assert not item.draft_open
    assert status(world, "T-ROHLING-ST") == "eingereicht \u2013 in Prüfung"
    with acting_as(world.admin):
        event = AuditEvent.objects.get(action="version.submitted")
        assert AuditEvent.objects.filter(action="site_year.version_created").count() == 1
    assert event.new == {
        "status": "submitted",
        "item_status": "submitted",
        "version": 1,
        "variant": "hybrid",
        "dataset_id": str(dataset.pk),
        "first_submission": True,
        "site_year_version_id": str(site.pk),
    }


def test_sr_16_a_site_year_version_is_reused_until_the_site_year_changes(
    world: StahlRequest,
) -> None:
    submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST"))
    submit(world, "T-WELLE-ST", fill(world, "T-WELLE-ST", output="4"))
    with acting_as(world.supplier):
        reused = list(SiteYearVersion.objects.order_by("version"))
        shared = {v.site_year_version_id for v in DatasetVersion.objects.all()}
    assert len(reused) == 1  # the second submission found the unchanged site year frozen
    assert shared == {reused[0].pk}
    values = {**SITE_2025, "total_output": "2000000", "lock_version": "1"}
    save_site_year(world.supplier, world.request_id, values)
    retract_version(world.supplier, world.request_id, item_id(world, "T-ROHLING-ST"))
    saved = save_entry(
        world.supplier, world.request_id, item_id(world, "T-ROHLING-ST"), "materials",
        {"action": "next", "lock_version": "0"},
    )  # fmt: skip
    submit(world, "T-ROHLING-ST", saved.lock_version)
    with acting_as(world.supplier):
        frozen = list(SiteYearVersion.objects.order_by("version"))
        versions = {
            (v.data_request_item_id, v.version): v.site_year_version_id
            for v in DatasetVersion.objects.all()
        }
    assert [(s.version, s.total_output) for s in frozen] == [
        (1, Decimal("1000000.000000")),
        (2, Decimal("2000000.000000")),
    ]
    assert versions[(item_id(world, "T-WELLE-ST"), 1)] == frozen[0].pk
    assert versions[(item_id(world, "T-ROHLING-ST"), 1)] == frozen[0].pk
    assert versions[(item_id(world, "T-ROHLING-ST"), 2)] == frozen[1].pk


def test_ak_153_and_ak_144_the_confirmations_are_required(world: StahlRequest) -> None:
    version = fill(world, "T-ROHLING-ST")
    with pytest.raises(ValidationFailed) as refused:
        submit(world, "T-ROHLING-ST", version, confirmed="")
    assert refused.value.violations == {
        "confirmed": "Setzen Sie das Kästchen \u201aIch bestätige die Angaben nach bestem"
        " Wissen.\u2018"
    }
    trade = item_id(world, "T-WELLE-ST")
    form = {"action": "next", "lock_version": "0", "entry_path": "trade_goods"}
    saved = save_entry(world.supplier, world.request_id, trade, "path", form)
    form = {"action": "next", "lock_version": str(saved.lock_version)}
    saved = save_entry(world.supplier, world.request_id, trade, "materials", form)
    with pytest.raises(ValidationFailed) as refused:
        submit(world, "T-WELLE-ST", saved.lock_version)
    assert list(refused.value.violations) == ["trading_goods_confirmed"]
    with acting_as(world.supplier):
        assert not DatasetVersion.objects.exists()
    done = submit(world, "T-WELLE-ST", saved.lock_version, trading_goods_confirmed="1")
    with acting_as(world.supplier):
        version_row = DatasetVersion.objects.get(pk=done.version_id)
    assert (version_row.entry_path, version_row.trading_goods_confirmed) == ("trade_goods", True)
    assert version_row.site_year_version_id is None


def test_errors_block_the_submission_and_warnings_do_not(world: StahlRequest) -> None:
    version = fill(world, "T-ROHLING-ST", mass="5")  # E_MASS_BELOW_PART: 5 kg, the part 10 kg
    with pytest.raises(ValidationFailed) as refused:
        submit(world, "T-ROHLING-ST", version)
    assert refused.value.violations["action"].startswith("Das Teil hat noch Fehler.")
    version = fill(world, "T-WELLE-ST", output="4,5")  # ALLOC_MASS_MISMATCH: 4.5 kg, part 4 kg
    assert submit(world, "T-WELLE-ST", version).version == 1


def test_a_stale_page_and_a_second_submission_are_refused(world: StahlRequest) -> None:
    version = fill(world, "T-ROHLING-ST")
    with pytest.raises(Conflict) as stale:
        submit(world, "T-ROHLING-ST", version - 1)
    assert stale.value.code == "E_CONCURRENT_UPDATE"
    submit(world, "T-ROHLING-ST", version)
    with pytest.raises(Conflict) as twice:
        submit(world, "T-ROHLING-ST", version)
    assert twice.value.code == "E_STATUS_CHANGED"


def test_p07a_rule_4_other_shares_count_versions_but_not_cancelled_items(
    world: StahlRequest,
) -> None:
    submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST"))
    welle = {item_id(world, "T-WELLE-ST")}
    with acting_as(world.supplier):
        found = other_allocations(2025, AllocationKey.MASS, exclude=welle)
    assert found == (Allocation(part_output=Decimal(10), units_per_year=Decimal(1000)),)
    with acting_as(world.admin):
        DataRequestItem.objects.filter(pk=item_id(world, "T-ROHLING-ST")).update(
            cancelled_at=timezone.now(), cancelled_reason="part_discontinued"
        )
    with acting_as(world.supplier):
        assert other_allocations(2025, AllocationKey.MASS, exclude=welle) == ()


def line_into(world: StahlRequest, version_id: uuid.UUID, line_no: int) -> None:
    VersionLine.objects.create(
        supplier_org_id=world.supplier.org_id,
        dataset_version_id=version_id,
        line_no=line_no,
        line_type="material",
        material_id="steel_unalloyed",
        mass_kg_per_unit=Decimal(1),
    )


def test_ml_04_17_and_22_no_line_joins_a_submitted_or_approved_version(
    world: StahlRequest,
) -> None:
    done = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST", lines=2, mass="6"))
    with acting_as(world.supplier):
        assert DatasetVersion.objects.get(pk=done.version_id).line_count == 2
    with pytest.raises(DatabaseError, match="E_VERSION_NOT_IN_BUILD"), acting_as(world.supplier):
        line_into(world, done.version_id, 3)  # a third line of a version with two
    with acting_as(world.admin):
        DatasetVersion.objects.filter(pk=done.version_id).update(approved_at=timezone.now())
    with pytest.raises(DatabaseError, match="E_VERSION_NOT_IN_BUILD"), acting_as(world.supplier):
        line_into(world, done.version_id, 2)  # appending to an approved version


def test_ml_04_30_a_line_cannot_join_the_uncommitted_version_of_another_session(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version = fill(world, "T-ROHLING-ST")
    builder, intruder = sessions
    builder.begin(world.supplier)
    done = builder.run(lambda: submit(world, "T-ROHLING-ST", version))

    def intrude() -> None:
        with acting_as(world.supplier):
            line_into(world, done.version_id, 1)

    with pytest.raises(DatabaseError, match="E_VERSION_NOT_IN_BUILD"):
        intruder.run(intrude)  # invisible: the helper finds no open version
    builder.commit()
    with pytest.raises(DatabaseError, match="E_VERSION_NOT_IN_BUILD"):
        intruder.run(intrude)  # committed and full: one line of one
    with acting_as(world.supplier):
        assert VersionLine.objects.filter(dataset_version_id=done.version_id).count() == 1


def test_a_submit_waits_for_a_csv_apply_and_then_sees_the_new_draft(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version = fill(world, "T-ROHLING-ST")
    content = csv(rohling(world))
    import_id = check_supplier_csv(world.supplier, world.request_id, Upload("w.csv", content))
    holder, submitter = sessions
    holder.begin(world.supplier)
    assert (
        holder.run(lambda: apply_supplier_csv(world.supplier, import_id, force=True)).code is None
    )
    outcome: list[BaseException] = []

    def race() -> None:
        try:
            submitter.run(lambda: submit(world, "T-ROHLING-ST", version))
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    waiter = threading.Thread(target=race)
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive()  # waits at the row lock of the organization
    holder.commit()
    waiter.join(timeout=30)
    assert [getattr(error, "code", error) for error in outcome] == ["E_CONCURRENT_UPDATE"]
    with acting_as(world.supplier):
        assert not DatasetVersion.objects.exists()


def test_a_csv_apply_waits_for_a_submit_and_then_finds_the_part_locked(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version = fill(world, "T-ROHLING-ST")
    content = csv(rohling(world))
    import_id = check_supplier_csv(world.supplier, world.request_id, Upload("w.csv", content))
    holder, importer = sessions
    holder.begin(world.supplier)
    holder.run(lambda: submit(world, "T-ROHLING-ST", version))
    done: list[str | None] = []
    waiter = threading.Thread(
        target=lambda: done.append(
            importer.run(lambda: apply_supplier_csv(world.supplier, import_id, force=True)).code
        )
    )
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive() and done == []
    holder.commit()
    waiter.join(timeout=30)
    assert done == ["E_INVALID"]
    assert status(world, "T-ROHLING-ST") == "eingereicht \u2013 in Prüfung"


def test_a_form_save_during_a_submit_makes_the_submit_fail_whole(
    world: StahlRequest, sessions: list[Session]
) -> None:
    version = fill(world, "T-ROHLING-ST")
    holder, submitter = sessions
    holder.begin(world.supplier)
    form = {"action": "save_draft", "lock_version": str(version), "units_per_year": "900"}
    item = item_id(world, "T-ROHLING-ST")
    holder.run(lambda: save_entry(world.supplier, world.request_id, item, "share", form))
    outcome: list[BaseException] = []

    def race() -> None:
        try:
            submitter.run(lambda: submit(world, "T-ROHLING-ST", version))
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    waiter = threading.Thread(target=race)
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive()  # the share step holds the organization
    holder.commit()
    waiter.join(timeout=30)
    assert [getattr(error, "code", error) for error in outcome] == ["E_CONCURRENT_UPDATE"]
    with acting_as(world.supplier):
        assert not DatasetVersion.objects.exists()
        assert DatasetDraft.objects.get(data_request_item_id=item).lock_version == version + 1
