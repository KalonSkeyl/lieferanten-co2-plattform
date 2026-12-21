"""Creating a PACT file (Plan P10b T3; 03 K.2 Nr. 4 and 5, 05 13.1-13.7, 06 10.6): blocks with
the audit export.blocked, the stored export with its checksum, the same file for the same run,
the predecessor chain and the golden file of the demo with own manufacturing."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import pathlib
import uuid
from decimal import Decimal
from typing import Any

import pytest

from co2platform.audit.models import AuditEvent
from co2platform.calc.types import GwpBasis
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.db_context import database_clock
from co2platform.platform.errors import Forbidden, NotFound
from co2platform.reporting import pact, pact_exports
from co2platform.reporting.models import PactExport
from co2platform.reporting.pact_exports import (
    ChecksumMismatch,
    ExportFile,
    Refused,
    create_export,
)
from co2platform.runs.services import start_run, start_scope3_run
from co2platform.suppliers.additional import OwnManufacturing, set_own_manufacturing
from co2platform.suppliers.demo import Demo
from tests.builders import company_config, supplier_org
from tests.integration.suppliers.test_demo import demo, member

pytestmark = pytest.mark.django_db(transaction=True)
GOLDEN = pathlib.Path(__file__).with_name("pact_pg4711_demo.json")
TODAY = dt.date(2026, 6, 30)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """B = 2025 for the demo and the runs, as in the report tests of P10a."""
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)


def own(year: int) -> OwnManufacturing:
    return OwnManufacturing(
        value=Decimal("4.5"),
        gwp=GwpBasis.AR6,
        data_year=year,
        period_start=dt.date(year, 1, 1),
        period_end=dt.date(year, 12, 31),
        source_name="Energy bill of the plant",
        source_version=str(year),
    )


def exportable() -> tuple[Actor, Demo]:
    """The demo with company data and own manufacturing of B: no block applies."""
    admin, built = demo()
    company_config(admin)
    set_own_manufacturing(admin, built.product_id, own(built.data_year))
    return admin, built


def file_of(answer: ExportFile | Refused) -> ExportFile:
    assert isinstance(answer, ExportFile), answer
    return answer


def events(admin: Actor, action: str) -> list[Any]:
    with acting_as(admin):
        rows = AuditEvent.objects.filter(action=action).order_by("occurred_at")
        return [row.new for row in rows]


def test_the_demo_without_own_manufacturing_is_refused_with_every_block() -> None:
    admin, built = demo()
    company_config(admin)
    run_id = start_run(admin, built.product_id)
    answer = create_export(admin, run_id)
    assert isinstance(answer, Refused)
    assert [block.code for block in answer.blocks] == [
        "EXP_NO_OWN_MANUFACTURING",
        "EXP_GWP_NONE_KNOWN",
    ]
    with acting_as(admin):
        assert not PactExport.objects.exists()
    assert events(admin, "export.blocked") == [
        {
            "run_id": str(run_id),
            "format": "pact",
            "codes": "EXP_NO_OWN_MANUFACTURING, EXP_GWP_NONE_KNOWN",
        }
    ]


def test_without_company_data_the_configuration_block_is_added() -> None:
    admin, built = demo()
    run_id = start_run(admin, built.product_id)
    answer = create_export(admin, run_id)
    assert isinstance(answer, Refused)
    assert [block.code for block in answer.blocks][-1] == "EXP_CONFIG_INVALID"


def test_an_export_stores_the_row_with_the_checksum_and_audits_it() -> None:
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    found = file_of(create_export(admin, run_id))
    document = json.loads(found.content)
    pf = document["data"][0]
    with acting_as(admin):
        row = PactExport.objects.get()
    assert found.name == f"pact_PG-4711_{built.data_year}_{str(run_id)[:8]}.json"
    assert (str(row.export_id), row.run_id, row.product_id) == (pf["id"], run_id, built.product_id)
    assert row.file_sha256 == hashlib.sha256(found.content).hexdigest()
    assert row.preceding_export_ids == []
    assert pf["created"] == row.created_at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert len(document["data"]) == 1 and pf["status"] == "Active"
    assert pact.schema_errors(document) == []
    assert events(admin, "export.created") == [
        {
            "run_id": str(run_id),
            "export_id": pf["id"],
            "format": "pact",
            "product_ids": "urn:pact:example.test:supplier-id:PG-4711",
        }
    ]


def test_the_same_run_gives_the_same_file_and_keeps_one_row() -> None:
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    first = file_of(create_export(admin, run_id))
    second = file_of(create_export(admin, run_id))
    assert first == second
    with acting_as(admin):
        assert PactExport.objects.count() == 1
    assert len(events(admin, "export.created")) == 2


def test_a_newer_run_names_its_predecessors_and_deprecates_the_last_one() -> None:
    admin, built = exportable()
    files = []
    for _ in range(3):
        files.append(
            json.loads(file_of(create_export(admin, start_run(admin, built.product_id))).content)
        )
    ids = [f["data"][0]["id"] for f in files]
    second, third = files[1]["data"], files[2]["data"]
    assert [pf["id"] for pf in second] == [ids[1], ids[0]]
    assert second[0]["precedingPfIds"] == [ids[0]]
    assert second[1] == {**files[0]["data"][0], "status": "Deprecated"}
    assert [pf["id"] for pf in third] == [ids[2], ids[1]]
    assert third[0]["precedingPfIds"] == [ids[0], ids[1]]
    assert third[1] == {**second[0], "status": "Deprecated"}


def test_a_replaced_export_is_delivered_again_as_deprecated_with_its_stored_checksum() -> None:
    """K88-01: the status follows the chain (04, 06 10.6); id, created and the rest stay."""
    admin, built = exportable()
    first_run = start_run(admin, built.product_id)
    first = file_of(create_export(admin, first_run))
    assert json.loads(first.content)["data"][0]["status"] == "Active"
    second = file_of(create_export(admin, start_run(admin, built.product_id)))
    again = file_of(create_export(admin, first_run))
    before, after = json.loads(first.content)["data"][0], json.loads(again.content)["data"][0]
    assert after == {**before, "status": "Deprecated"}
    assert pact.schema_errors(json.loads(again.content)) == []
    with acting_as(admin):
        stored = PactExport.objects.get(run_id=first_run)
    assert stored.file_sha256 == hashlib.sha256(first.content).hexdigest()
    assert json.loads(second.content)["data"][0]["status"] == "Active"
    assert json.loads(second.content)["data"][1]["status"] == "Deprecated"
    last = file_of(create_export(admin, start_run(admin, built.product_id)))
    assert json.loads(last.content)["data"][0]["status"] == "Active"
    newest = json.loads(file_of(create_export(admin, first_run)).content)
    assert newest["data"][0]["status"] == "Deprecated"
    with acting_as(admin):
        assert PactExport.objects.count() == 3


def test_a_second_passing_before_the_insert_is_tried_again_for_the_stamp_of_the_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D8: the file names the second of the stamp; a clock one second early is read again."""
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    calls: list[dt.datetime] = []

    def early_once() -> dt.datetime:
        moment = database_clock()
        calls.append(moment)
        return moment - dt.timedelta(seconds=2) if len(calls) == 1 else moment

    monkeypatch.setattr(pact_exports, "database_clock", early_once)
    found = file_of(create_export(admin, run_id))
    pf = json.loads(found.content)["data"][0]
    with acting_as(admin):
        row = PactExport.objects.get()
    assert len(calls) == 2
    assert pf["created"] == row.created_at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert str(row.export_id) == pf["id"]
    assert row.file_sha256 == hashlib.sha256(found.content).hexdigest()
    assert file_of(create_export(admin, run_id)) == found


def test_the_predecessor_is_read_once_however_often_the_stamp_is_tried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R10b-01: the heavy read of the predecessor stays out of the retry loop."""
    admin, built = exportable()
    first_run = start_run(admin, built.product_id)
    file_of(create_export(admin, first_run))
    second_run = start_run(admin, built.product_id)
    reads: list[uuid.UUID] = []
    real_basis_of = pact_exports.basis_of

    def counting(run_id: uuid.UUID) -> pact.Basis:
        reads.append(run_id)
        return real_basis_of(run_id)

    calls: list[dt.datetime] = []

    def early_twice() -> dt.datetime:
        moment = database_clock()
        calls.append(moment)
        return moment - dt.timedelta(seconds=2) if len(calls) <= 2 else moment

    monkeypatch.setattr(pact_exports, "basis_of", counting)
    monkeypatch.setattr(pact_exports, "database_clock", early_twice)
    found = file_of(create_export(admin, second_run))
    assert len(calls) == 3
    assert reads.count(first_run) == 1
    assert json.loads(found.content)["data"][1]["status"] == "Deprecated"


def test_a_clock_that_is_never_right_leaves_no_row(monkeypatch: pytest.MonkeyPatch) -> None:
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    monkeypatch.setattr(
        pact_exports, "database_clock", lambda: database_clock() - dt.timedelta(seconds=5)
    )
    with pytest.raises(RuntimeError, match="passed a second"):
        create_export(admin, run_id)
    with acting_as(admin):
        assert not PactExport.objects.exists()


def test_a_file_that_comes_out_different_is_not_delivered(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    file_of(create_export(admin, run_id))
    monkeypatch.setattr(pact, "C12", "changed")
    with (
        caplog.at_level(logging.ERROR, logger="co2platform.reporting.pact_exports"),
        pytest.raises(ChecksumMismatch),
    ):
        create_export(admin, run_id)
    assert caplog.records[-1].getMessage() == "export_checksum_mismatch"


def test_a_file_failing_the_schema_is_refused_without_a_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    monkeypatch.setattr(pact, "SPEC_VERSION", "3.0")
    answer = create_export(admin, run_id)
    assert isinstance(answer, Refused)
    assert answer.blocks == (
        pact.Block(
            "EXP_SCHEMA_INVALID",
            "Die erzeugte Datei entspricht nicht dem PACT-Schema ($.data[0].specVersion: "
            f"specVersion). Nennen Sie dem Plattformbetrieb die Laufkennung {run_id}.",
        ),
    )
    with acting_as(admin):
        assert not PactExport.objects.exists()


def test_a_scope3_run_is_refused() -> None:
    admin, _built = exportable()
    answer = create_export(admin, start_scope3_run(admin))
    assert isinstance(answer, Refused)
    assert [block.code for block in answer.blocks] == ["EXP_RUN_NOT_COMPLETED"]


def test_an_unknown_run_is_not_found_and_a_supplier_is_refused() -> None:
    admin, built = exportable()
    run_id = start_run(admin, built.product_id)
    with pytest.raises(NotFound):
        create_export(admin, uuid.uuid7())
    with pytest.raises(Forbidden):
        create_export(member(supplier_org("Andere GmbH").pk), run_id)


@pytest.mark.usefixtures("clock")
def test_the_file_of_the_demo_with_own_manufacturing_equals_the_golden_file() -> None:
    admin, built = exportable()
    found = file_of(create_export(admin, start_run(admin, built.product_id)))
    actual = json.loads(found.content)
    pf = actual["data"][0]
    expected_text = (
        GOLDEN.read_text(encoding="utf-8")
        .replace("{{id}}", pf["id"])
        .replace("{{created}}", pf["created"])
    )
    assert actual == json.loads(expected_text)
    assert found.content == pact.encode(actual)
