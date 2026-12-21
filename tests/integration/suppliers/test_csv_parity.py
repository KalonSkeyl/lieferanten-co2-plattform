"""Parity of form and CSV (Q-64, Plan P07b D1): the same inputs give the same stored draft and the
same findings, because both run through suppliers.fields and entry's store."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from co2platform.platform.access import acting_as
from co2platform.suppliers.entry import draft_findings, save_entry, save_site_year
from co2platform.suppliers.fields import FieldErrors
from co2platform.suppliers.imports import Upload, apply_supplier_csv, check_supplier_csv, csv_code
from co2platform.suppliers.models import DataRequestItem, DatasetDraft, ImportLog
from co2platform.suppliers.template import ITEM_REF, MASS, MATERIAL, OUTPUT, UNITS
from tests.builders import SITE_2025, StahlRequest, stahl_request
from tests.integration.suppliers.test_csv_check import csv, line, rohling

pytestmark = pytest.mark.django_db(transaction=True)

ROHLING = "T-ROHLING-ST"
WELLE = "T-WELLE-ST"
SHARE = {"part_output": "10", "units_per_year": "1000"}
# 60 % of the total output of 1 000 000 kg: 10 kg * 60 000 pieces and 4 kg * 150 000 pieces
SIXTY_ROHLING = {"part_output": "10", "units_per_year": "60000"}
SIXTY_WELLE = {"part_output": "4", "units_per_year": "150000"}
LINE_WELLE = {"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "4,1"}
LINE_1 = {"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "10,4"}
LINE_2 = {"line-2-material_key": "aluminium_primary", "line-2-input_mass_kg": "0,2"}


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


def post(
    world: StahlRequest, step: str, version: int, action: str, part: str = ROHLING, **values: str
) -> int:
    item_id = world.items[part].pk
    form = {"action": action, "lock_version": str(version), **values}
    return save_entry(world.supplier, world.request_id, item_id, step, form).lock_version


def form_flow(
    world: StahlRequest,
    share: Mapping[str, str],
    lines: Mapping[str, str],
    part: str = ROHLING,
) -> int:
    """03 E.3 to E.7 by form: path, share, the first line, a second line, "Weiter"."""
    version = post(world, "path", 0, "next", part, entry_path="hybrid_site")
    version = post(world, "share", version, "next", part, **share)
    version = post(world, "materials", version, "line_add:material:2", part, **LINE_1)
    return post(world, "materials", version, "next", part, **lines)


def stored(world: StahlRequest, part: str = ROHLING) -> tuple[str | None, int, dict[str, object]]:
    with acting_as(world.supplier):
        draft = DatasetDraft.objects.get(data_request_item=world.items[part])
        return draft.entry_path, draft.current_step, dict(draft.content)


def import_report(world: StahlRequest, content: bytes) -> ImportLog:
    upload = Upload("werte.csv", content)
    import_id = check_supplier_csv(world.supplier, world.request_id, upload)
    with acting_as(world.supplier):
        return ImportLog.objects.get(import_id=import_id)


def test_q64_the_csv_stores_the_draft_the_form_stores(world: StahlRequest) -> None:
    form_flow(world, SHARE, {**LINE_1, **LINE_2})
    by_form = stored(world)
    findings = draft_findings(world.supplier, world.request_id, world.items["T-ROHLING-ST"].pk)
    file = csv(rohling(world), line(world, "Aluminium, primär", "0,2"))
    log = import_report(world, file)
    assert apply_supplier_csv(world.supplier, log.import_id).state == "applied"
    assert stored(world) == by_form
    after = draft_findings(world.supplier, world.request_id, world.items["T-ROHLING-ST"].pk)
    assert after == findings


@pytest.mark.parametrize(
    ("step", "values", "cells"),
    [
        ("share", {**SHARE, "part_output": "0"}, {OUTPUT: "0"}),
        ("share", {**SHARE, "part_output": "1.000"}, {OUTPUT: "1.000"}),
        ("share", {**SHARE, "part_output": "2000000"}, {OUTPUT: "2000000"}),
        ("share", {**SHARE, "units_per_year": "200000"}, {UNITS: "200000"}),
        ("materials", {**LINE_1, "line-1-input_mass_kg": "abc"}, {MASS: "abc"}),
        ("materials", {**LINE_1, "line-1-material_key": "gold"}, {MATERIAL: "gold"}),
        ("materials", {**LINE_1, "line-1-input_mass_kg": "0"}, {MASS: "0"}),
    ],
)
def test_q64_a_refusal_has_the_same_code_and_text(
    world: StahlRequest, step: str, values: dict[str, str], cells: dict[str, str]
) -> None:
    version = post(world, "path", 0, "next", entry_path="hybrid_site")
    if step == "materials":
        version = post(world, "share", version, "next", **SHARE)
    with pytest.raises(FieldErrors) as refused:
        post(world, step, version, "next", **values)
    by_form = [(csv_code(refused.value.codes[f]), t) for f, t in refused.value.violations.items()]
    log = import_report(world, csv(rohling(world, **cells)))
    assert [(e["code"], e["text"]) for e in log.report] == by_form


def test_q64_a_warning_of_the_form_is_the_same_hint(world: StahlRequest) -> None:
    version = post(world, "path", 0, "next", entry_path="hybrid_site")
    item_id = world.items["T-ROHLING-ST"].pk
    form = {"action": "next", "lock_version": str(version), **SHARE, "part_output": "12"}
    hints = save_entry(world.supplier, world.request_id, item_id, "share", form).hints
    log = import_report(world, csv(rohling(world, **{OUTPUT: "12"})))
    assert [(e["code"], e["text"]) for e in log.report] == [
        ("H_ALLOC_MASS_MISMATCH", text) for text in hints
    ]


def forget_draft(world: StahlRequest, part: str = ROHLING) -> None:
    """The draft the form stored is deleted, so the file is an entry and not "as stored" (R7b-01):
    what the form stored was read before, the CSV then has to store the same."""
    with acting_as(world.supplier):
        DatasetDraft.objects.filter(data_request_item=world.items[part]).delete()


def welle_row(world: StahlRequest, **cells: str) -> dict[str, str]:
    """A filled row of T-WELLE-ST: 4 kg per piece, 150 000 pieces a year (60 % of the total)."""
    own = {ITEM_REF: world.items[WELLE].item_ref, OUTPUT: "4", UNITS: "150000", MASS: "4,1"}
    return rohling(world, **own) | cells


def welle_refusal(world: StahlRequest) -> list[tuple[str, str]]:
    """What the share step "Weiter" of T-WELLE-ST refuses, named as the report names it."""
    version = post(world, "path", 0, "next", WELLE, entry_path="hybrid_site")
    with pytest.raises(FieldErrors) as refused:
        post(world, "share", version, "next", WELLE, **SIXTY_WELLE)
    return [(csv_code(refused.value.codes[f]), t) for f, t in refused.value.violations.items()]


def test_k83_02_two_parts_of_one_file_share_the_total_like_two_form_saves(
    world: StahlRequest,
) -> None:
    """The place where the CSV counts differently from the form: the planned shares of the other
    parts of the file (03 CT-F "über alle Teile der Datei und des Bestands", 05 7.4 I-20)."""
    form_flow(world, SIXTY_ROHLING, LINE_1)
    by_form = welle_refusal(world)
    assert [code for code, _ in by_form] == ["ALLOC_SUM_EXCEEDS_TOTAL"]
    # a changed mass: a row equal to the stored draft is no entry (R7b-01), so it must differ
    changed = rohling(world, **{UNITS: "60000", MASS: "10,5"})
    log = import_report(world, csv(changed, welle_row(world)))
    assert (log.state, [(e["line"], e["code"]) for e in log.report]) == (
        "invalid",
        [(2, "ALLOC_SUM_EXCEEDS_TOTAL"), (3, "ALLOC_SUM_EXCEEDS_TOTAL")],
    )
    assert [(e["code"], e["text"]) for e in log.report[1:]] == by_form
    assert log.staged_upload_id is None


def test_k83_02_a_part_saved_by_form_counts_for_a_part_of_the_file(world: StahlRequest) -> None:
    form_flow(world, SIXTY_ROHLING, LINE_1)
    by_form = welle_refusal(world)
    log = import_report(world, csv(welle_row(world)))
    assert (log.state, [(e["line"], e["code"]) for e in log.report]) == (
        "invalid",
        [(2, "ALLOC_SUM_EXCEEDS_TOTAL")],
    )
    assert [(e["code"], e["text"]) for e in log.report] == by_form


def test_k83_02_the_same_two_parts_below_the_total_are_accepted(world: StahlRequest) -> None:
    file = csv(rohling(world, **{UNITS: "40000"}), welle_row(world, **{UNITS: "100000"}))
    log = import_report(world, file)
    assert (log.state, log.report) == ("validated", [])


@pytest.mark.parametrize("cell", ["", "1"])
def test_k83_02_key_units_the_csv_stores_the_form_draft_without_part_output(
    world: StahlRequest, cell: str
) -> None:
    values = {**SITE_2025, "allocation_key": "units", "total_output": "50000"}
    save_site_year(world.supplier, world.request_id, {**values, "lock_version": "1"})
    form_flow(world, {"units_per_year": "1000"}, {**LINE_1, **LINE_2})
    by_form = stored(world)
    assert "part_output" not in by_form[2]
    forget_draft(world)
    file = csv(rohling(world, **{OUTPUT: cell}), line(world, "aluminium_primary", "0,2"))
    log = import_report(world, file)
    assert (log.state, log.report) == ("validated", [])
    assert apply_supplier_csv(world.supplier, log.import_id, force=True).state == "applied"
    assert stored(world) == by_form


@pytest.mark.parametrize(("mass", "hints"), [("0,9", 1), ("1", 0)])
def test_k83_02_a_kg_part_weighs_one_in_form_and_csv(
    world: StahlRequest, mass: str, hints: int
) -> None:
    """05 2.4: a part in KGM weighs exactly 1; the line mass below 1 is the same hint."""
    with acting_as(world.admin):
        DataRequestItem.objects.filter(pk=world.items[ROHLING].pk).update(
            base_unit="KGM", kg_per_base_unit=None
        )
    share = {"part_output": "1", "units_per_year": "1000"}
    form_flow(world, share, {"line-1-input_mass_kg": mass})
    findings = draft_findings(world.supplier, world.request_id, world.items[ROHLING].pk)
    by_form = sorted((csv_code(f.code), f.text) for f in findings)
    assert len(by_form) == hints
    forget_draft(world)
    row = rohling(world, **{OUTPUT: "1", MASS: mass})
    log = import_report(world, csv(row))
    assert log.state == "validated"
    assert sorted((str(e["code"]), str(e["text"])) for e in log.report) == by_form
