"""Stage 1 of the supplier CSV (03 F.3, CT-F, GR-10 to GR-12; 06 10.4; RZ-50): every row and every
part checked, the report with codes, the file staged only without errors."""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from django.utils import timezone

from co2platform.audit.models import AuditEvent
from co2platform.platform.access import acting_as
from co2platform.platform.csvio import write_excel_csv
from co2platform.platform.errors import Conflict, Forbidden
from co2platform.platform.models import StagedUpload
from co2platform.suppliers.entry import save_entry, save_site_year
from co2platform.suppliers.imports import Upload, apply_supplier_csv, check_supplier_csv
from co2platform.suppliers.models import DataRequest, DataRequestItem, DatasetVersion, ImportLog
from co2platform.suppliers.template import (
    CHECKED,
    COLUMNS,
    ITEM_REF,
    LINE_TYPE,
    MASS,
    MATERIAL,
    OUTPUT,
    SITE,
    UNITS,
    YEAR,
    template_csv,
)
from tests.builders import SITE_2025, StahlRequest, stahl_request, stored_version

pytestmark = pytest.mark.django_db(transaction=True)

type Row = Mapping[str, str]


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


def csv(*rows: Row) -> bytes:
    return write_excel_csv(COLUMNS, ([row.get(c, "") for c in COLUMNS] for row in rows))


def rohling(world: StahlRequest, **cells: str) -> dict[str, str]:
    """A filled row of T-ROHLING-ST: 10 kg per piece, 1000 pieces a year, one steel line."""
    return {
        ITEM_REF: world.items["T-ROHLING-ST"].item_ref,
        YEAR: "2025",
        OUTPUT: "10",
        UNITS: "1000",
        LINE_TYPE: "Werkstoff",
        MATERIAL: "steel_unalloyed",
        MASS: "10,4",
        **cells,
    }


def line(world: StahlRequest, material: str, mass: str) -> dict[str, str]:
    ref = world.items["T-ROHLING-ST"].item_ref
    return {ITEM_REF: ref, LINE_TYPE: "Werkstoff", MATERIAL: material, MASS: mass}


def check(world: StahlRequest, content: bytes) -> ImportLog:
    import_id = check_supplier_csv(world.supplier, world.request_id, Upload("werte.csv", content))
    with acting_as(world.supplier):
        return ImportLog.objects.get(import_id=import_id)


def codes(log: ImportLog) -> list[str]:
    return [str(entry["code"]) for entry in log.report]


def test_f3_a_filled_file_is_staged_with_the_planned_drafts(world: StahlRequest) -> None:
    log = check(world, csv(rohling(world), line(world, "aluminium, PRIMÄR", "0,2")))
    assert (log.state, codes(log), log.row_count) == ("validated", [], 2)
    assert log.counts["unchanged"] == 0
    assert log.counts["parts"] == [
        {
            "item_id": str(world.items["T-ROHLING-ST"].pk),
            "part_no": "T-ROHLING-ST",
            "replaces": False,
            "lines": 2,
            "lock_version": 0,
        }
    ]
    assert log.staged_upload_id is not None
    with acting_as(world.supplier):
        assert StagedUpload.objects.filter(pk=log.staged_upload_id).exists()
    with acting_as(world.admin):
        event = AuditEvent.objects.get(action="supplier_import.attempted")
    assert event.new == {"step": "Prüfung", "result": "angenommen"}
    assert event.supplier_org_id == world.supplier.org_id


def test_f1_the_unchanged_template_enters_nothing(world: StahlRequest) -> None:
    log = check(world, template_csv(world.supplier, world.request_id).content)
    assert log.state == "invalid"
    assert [(e["line"], e["code"]) for e in log.report] == [
        (0, "CSV_NOTHING_TO_APPLY"),
        (2, "H_EXAMPLE_ROW_IGNORED"),
        (3, "H_EXAMPLE_ROW_IGNORED"),
        (4, "H_ROW_EMPTY_SKIPPED"),
        (5, "H_ROW_EMPTY_SKIPPED"),
    ]
    assert log.staged_upload_id is None
    with acting_as(world.admin):
        event = AuditEvent.objects.get(action="supplier_import.attempted")
    assert event.new == {"step": "Prüfung", "result": "abgelehnt"}


def test_f1_checked_prefill_is_an_entry(world: StahlRequest) -> None:
    template = template_csv(world.supplier, world.request_id).content.decode("utf-8-sig")
    lines = template.split("\r\n")
    ref = world.items["T-ROHLING-ST"].item_ref
    lines = [f"{text}ja" if text.startswith(ref) else text for text in lines]
    log = check(world, "\r\n".join(lines).encode())
    assert (log.state, codes(log)[-1]) == ("validated", "H_ROW_EMPTY_SKIPPED")
    assert [part["part_no"] for part in log.counts["parts"]] == ["T-ROHLING-ST"]


@pytest.mark.parametrize(
    ("cells", "column", "code"),
    [
        ({ITEM_REF: "X-12"}, ITEM_REF, "VAL_PATTERN"),
        ({ITEM_REF: "P-ZZZZZZ"}, ITEM_REF, "REF_ITEM_UNKNOWN"),
        ({YEAR: "2024"}, YEAR, "VAL_YEAR"),
        ({YEAR: ""}, YEAR, "VAL_REQUIRED"),
        ({SITE: "Werk 2"}, SITE, "REF_SITE_DATASET_MISSING"),
        ({LINE_TYPE: "Zukauf"}, LINE_TYPE, "VAL_ENUM"),
        ({LINE_TYPE: ""}, LINE_TYPE, "VAL_REQUIRED"),
        ({MATERIAL: "Gold"}, MATERIAL, "E_MATERIAL_UNKNOWN"),
        ({MATERIAL: ""}, MATERIAL, "VAL_REQUIRED"),
        ({MASS: "1.000"}, MASS, "VAL_NUMBER_AMBIGUOUS"),
        ({MASS: "10 kg"}, MASS, "VAL_NUMBER_FORMAT"),
        ({MASS: "0,1234567"}, MASS, "VAL_SCALE"),
        ({OUTPUT: "0"}, OUTPUT, "VAL_RANGE"),
        ({OUTPUT: ""}, OUTPUT, "VAL_REQUIRED"),
        ({OUTPUT: "2000000"}, OUTPUT, "ALLOC_O_EXCEEDS_T"),
        ({UNITS: "200000"}, UNITS, "ALLOC_SUM_EXCEEDS_TOTAL"),
    ],
)
def test_ak_616_a_bad_cell_names_its_code_and_stages_nothing(
    world: StahlRequest, cells: dict[str, str], column: str, code: str
) -> None:
    log = check(world, csv(rohling(world, **cells)))
    assert log.state == "invalid"
    assert [(e["line"], e["column"], e["code"]) for e in log.report] == [(2, column, code)]
    assert log.staged_upload_id is None


@pytest.mark.parametrize(
    ("cells", "code"),
    [({MASS: "9"}, "H_MASS_BELOW_PART"), ({OUTPUT: "12"}, "H_ALLOC_MASS_MISMATCH")],
)
def test_ak_617_a_warning_of_the_form_is_a_hint(
    world: StahlRequest, cells: dict[str, str], code: str
) -> None:
    log = check(world, csv(rohling(world, **cells)))
    assert (log.state, codes(log)) == ("validated", [code])
    assert apply_supplier_csv(world.supplier, log.import_id).state == "applied"


def test_ak_616_consistency_of_the_rows_of_a_part(world: StahlRequest) -> None:
    first = rohling(world)
    log = check(world, csv(first, first, {**line(world, "steel_unalloyed", "1"), OUTPUT: "11"}))
    assert [(e["line"], e["code"]) for e in log.report] == [
        (3, "CONS_DUPLICATE_ROW"),
        (4, "CONS_PART_FIELDS_DIFFER"),
    ]
    assert log.report[1]["text"] == "Anteil je Einheit weicht von Dateizeile 2 ab."
    many = [line(world, "steel_unalloyed", "0,1") for _ in range(50)]
    lines = [{**row, MASS: f"0,{index + 10}"} for index, row in enumerate(many)]
    assert codes(check(world, csv(rohling(world), *lines))) == ["CONS_LINES_TOO_MANY"]


def test_ak_616_cancelled_and_locked_parts(world: StahlRequest) -> None:
    with acting_as(world.admin):
        DataRequestItem.objects.filter(pk=world.items["T-ROHLING-ST"].pk).update(
            cancelled_at=timezone.now(), cancelled_reason="part_discontinued"
        )
    assert codes(check(world, csv(rohling(world)))) == ["REF_ITEM_CANCELLED"]
    welle = {**rohling(world), ITEM_REF: world.items["T-WELLE-ST"].item_ref, OUTPUT: "4"}
    version = stored_version(world, "T-WELLE-ST")
    assert codes(check(world, csv({**welle, MASS: "4,1"}))) == ["CONS_PART_LOCKED"]
    with acting_as(world.admin):
        DatasetVersion.objects.filter(pk=version.pk).update(approved_at=timezone.now())
    assert codes(check(world, csv({**welle, MASS: "4,1"}))) == ["CONS_PART_APPROVED"]


def test_ak_616_units_key_has_the_share_one(world: StahlRequest) -> None:
    values = {**SITE_2025, "allocation_key": "units", "total_output": "50000"}
    save_site_year(world.supplier, world.request_id, {**values, "lock_version": "1"})
    assert codes(check(world, csv(rohling(world, **{OUTPUT: "2"})))) == ["CONS_UNITS_OUTPUT"]
    log = check(world, csv(rohling(world, **{OUTPUT: "1"})))
    assert log.state == "validated"


def test_k83_07_a_site_that_starts_like_a_formula_reads_back() -> None:
    """The writer protects `-Werk 1` as `'-Werk 1`; the reader takes both as the same site."""
    world = stahl_request()
    values = {**SITE_2025, "site_ref": "-Werk 1", "lock_version": "0"}
    save_site_year(world.supplier, world.request_id, values)
    log = check(world, template_csv(world.supplier, world.request_id).content)
    assert [(e["line"], e["code"]) for e in log.report] == [
        (0, "CSV_NOTHING_TO_APPLY"),
        (2, "H_EXAMPLE_ROW_IGNORED"),
        (3, "H_EXAMPLE_ROW_IGNORED"),
        (4, "H_ROW_EMPTY_SKIPPED"),
        (5, "H_ROW_EMPTY_SKIPPED"),
    ]
    log = check(world, csv(rohling(world, **{SITE: "-Werk 1"})))
    assert (log.state, log.report) == ("validated", [])


def test_file_errors_and_refusals(world: StahlRequest) -> None:
    assert codes(check(world, b"")) == ["CSV_EMPTY"]
    header_only = ";".join(c for c in COLUMNS if c != CHECKED).encode()
    assert codes(check(world, header_only)) == ["CSV_NO_DATA_ROWS"]
    with pytest.raises(Forbidden):
        check_supplier_csv(world.admin, world.request_id, Upload("a.csv", csv(rohling(world))))
    with acting_as(world.admin):
        DataRequest.objects.filter(pk=world.request_id).update(
            status="cancelled", cancel_reason="Test der Stornierung"
        )
    with pytest.raises(Conflict) as refused:
        check(world, csv(rohling(world)))
    assert refused.value.code == "ANF_CLOSED"


def template_rows(world: StahlRequest) -> list[dict[str, str]]:
    """The template as the supplier gets it, one dict per data row (header names as keys)."""
    text = template_csv(world.supplier, world.request_id).content.decode("utf-8-sig")
    lines = text.split("\r\n")[:-1]
    return [dict(zip(COLUMNS, line.split(";"), strict=True)) for line in lines[1:]]


def reloaded(rows: list[dict[str, str]], columns: list[str] | None = None) -> bytes:
    """The rows written again, as a spreadsheet program would save them."""
    names = columns or list(COLUMNS)
    return write_excel_csv(names, ([row.get(c, "") for c in names] for row in rows))


def save_draft(world: StahlRequest, share: Mapping[str, str], part: str = "T-ROHLING-ST") -> None:
    item_id = world.items[part].pk
    form = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, item_id, "path", form)
    values = {"action": "save_draft", "lock_version": "1", **share}
    save_entry(world.supplier, world.request_id, item_id, "share", values)


@pytest.mark.parametrize("drop_column", [True, False], ids=["column absent", "cells empty"])
def test_r7b_01_untouched_parts_are_no_entry_without_the_site_column(
    world: StahlRequest, drop_column: bool
) -> None:
    """F.1: the part cells are empty or the prefill; the optional site column may be left out."""
    rows = template_rows(world)
    columns = [c for c in COLUMNS if c != SITE] if drop_column else list(COLUMNS)
    for row in rows:
        row[SITE] = ""
    log = check(world, reloaded(rows, columns))
    assert log.state == "invalid"
    assert "CSV_NOTHING_TO_APPLY" in codes(log)
    assert "VAL_REQUIRED" not in codes(log)
    assert log.staged_upload_id is None


def test_r7b_02_a_draft_with_empty_lines_reads_back_unchanged(world: StahlRequest) -> None:
    """The template writes the filled lines only: empty draft lines would be equal file rows."""
    item_id = world.items["T-ROHLING-ST"].pk
    save_draft(world, {"part_output": "10", "units_per_year": "1000"})
    mass = {"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "10,4"}
    for step_version, action in ((2, "line_add:material:2"), (3, "line_add:material:3")):
        values = {"action": action, "lock_version": str(step_version), **mass}
        save_entry(world.supplier, world.request_id, item_id, "materials", values)
    log = check(world, template_csv(world.supplier, world.request_id).content)
    assert "CONS_DUPLICATE_ROW" not in codes(log)
    assert (log.state, log.counts["unchanged"], log.counts["parts"]) == ("validated", 1, [])


def test_r7b_03_the_units_key_always_prefills_the_share_one(world: StahlRequest) -> None:
    """A stored share of an earlier key is not written back: it would fail CONS_UNITS_OUTPUT."""
    units = {**SITE_2025, "allocation_key": "units", "total_output": "50000"}
    save_site_year(world.supplier, world.request_id, {**units, "lock_version": "1"})
    save_draft(world, {"part_output": "2", "units_per_year": "1000"})
    rows = template_rows(world)
    ref = world.items["T-ROHLING-ST"].item_ref
    mine = next(row for row in rows if row[ITEM_REF] == ref)
    assert mine[OUTPUT] == "1"
    mine[MASS] = "10,5"
    log = check(world, reloaded(rows))
    assert (log.state, "CONS_UNITS_OUTPUT" in codes(log)) == ("validated", False)
    assert [part["part_no"] for part in log.counts["parts"]] == ["T-ROHLING-ST"]


def test_r7b_04_a_number_a_spreadsheet_rewrote_is_still_the_prefill(world: StahlRequest) -> None:
    """The draft holds "2,80"; Excel keeps "2,8": the part counts as unchanged, not as edited."""
    save_draft(world, {"part_output": "2,80", "units_per_year": "1000"})
    item_id = world.items["T-ROHLING-ST"].pk
    mass = {"action": "next", "lock_version": "2", "line-1-material_key": "steel_unalloyed"}
    save_entry(
        world.supplier,
        world.request_id,
        item_id,
        "materials",
        {**mass, "line-1-input_mass_kg": "10,40"},
    )
    rows = template_rows(world)
    ref = world.items["T-ROHLING-ST"].item_ref
    mine = next(row for row in rows if row[ITEM_REF] == ref)
    mine |= {OUTPUT: "2,8", MASS: "10,4"}
    log = check(world, reloaded(rows))
    assert (log.state, log.counts["unchanged"], log.counts["parts"]) == ("validated", 1, [])


@pytest.mark.parametrize("stamp", ["", "approved_at"], ids=["submitted", "approved"])
def test_r8_01_a_locked_part_left_as_the_template_gave_it_is_no_error(
    world: StahlRequest, stamp: str
) -> None:
    """03 F.2 Nr. 3, F.3: an older file with T-WELLE-ST unchanged and T-ROHLING-ST filled is
    accepted after T-WELLE-ST was submitted; a changed T-WELLE-ST stays an error."""
    old = template_rows(world)
    ref = world.items["T-ROHLING-ST"].item_ref
    mine = next(row for row in old if row[ITEM_REF] == ref)
    mine |= {OUTPUT: "10", UNITS: "1000", LINE_TYPE: "Werkstoff", MATERIAL: "steel_unalloyed"}
    mine[MASS] = "10,4"
    stored_version(world, "T-WELLE-ST", stamp=stamp)
    log = check(world, reloaded(old))
    assert (log.state, "CONS_PART_LOCKED" in codes(log)) == ("validated", False)
    assert "CONS_PART_APPROVED" not in codes(log)
    assert [part["part_no"] for part in log.counts["parts"]] == ["T-ROHLING-ST"]
    welle = next(row for row in old if row[ITEM_REF] == world.items["T-WELLE-ST"].item_ref)
    welle[MASS] = "4,2"
    expected = "CONS_PART_APPROVED" if stamp else "CONS_PART_LOCKED"
    found = [code for code in codes(check(world, reloaded(old))) if code != "H_EXAMPLE_ROW_IGNORED"]
    assert found == [expected]
