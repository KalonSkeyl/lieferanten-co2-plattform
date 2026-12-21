"""Stage 2 of the supplier CSV (06 10.4; 03 GR-06, GR-12, CT-F IMP_DRAFT_CHANGED; RZ-102 OWNSTG
FROM NEXP): all drafts or none, the change numbers compared, discard and expiry."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping

import pytest
from django.db.models import F
from django.db.models.functions import Now
from django.utils import timezone

from co2platform.accounts.models import Organization
from co2platform.audit.models import AuditEvent
from co2platform.platform.access import acting_as
from co2platform.platform.csvio import CsvTable, write_excel_csv
from co2platform.platform.errors import Conflict, NotFound
from co2platform.platform.models import StagedUpload
from co2platform.suppliers import imports
from co2platform.suppliers.entry import save_entry, save_site_year
from co2platform.suppliers.imports import (
    Checked,
    Upload,
    apply_supplier_csv,
    check_supplier_csv,
    discard_supplier_csv,
)
from co2platform.suppliers.models import DataRequest, DataRequestItem, DatasetDraft, ImportLog
from co2platform.suppliers.template import (
    COLUMNS,
    ITEM_REF,
    MASS,
    OUTPUT,
    UNITS,
    template_csv,
)
from tests.builders import SITE_2025, StahlRequest, active_user, actor_of, stahl_request
from tests.integration.suppliers.test_csv_check import csv, line, rohling

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


def staged(world: StahlRequest, content: bytes) -> uuid.UUID:
    return check_supplier_csv(world.supplier, world.request_id, Upload("werte.csv", content))


def welle(world: StahlRequest) -> dict[str, str]:
    return rohling(world, **{ITEM_REF: world.items["T-WELLE-ST"].item_ref, OUTPUT: "4"}) | {
        MASS: "4,1"
    }


def drafts(world: StahlRequest) -> dict[str, DatasetDraft]:
    with acting_as(world.supplier):
        return {
            d.data_request_item.part_no: d
            for d in DatasetDraft.objects.select_related("data_request_item")
        }


def states(world: StahlRequest, import_id: uuid.UUID) -> list[str]:
    with acting_as(world.supplier):
        rows = ImportLog.objects.filter(import_id=import_id).order_by("version")
        return [row.state for row in rows]


def test_f3_apply_writes_every_part_as_the_form_stores_it(world: StahlRequest) -> None:
    import_id = staged(
        world, csv(rohling(world), line(world, "aluminium_primary", "0,2"), welle(world))
    )
    result = apply_supplier_csv(world.supplier, import_id)
    assert (result.state, result.code) == ("applied", None)
    found = drafts(world)
    assert sorted(found) == ["T-ROHLING-ST", "T-WELLE-ST"]
    draft = found["T-ROHLING-ST"]
    assert (draft.entry_path, draft.current_step, draft.lock_version) == ("hybrid_site", 4, 1)
    assert draft.content == {
        "entry_path": "hybrid_site",
        "part_output": "10",
        "units_per_year": "1000",
        "lines": [
            {
                "line_id": 1,
                "line_type": "material",
                "material": "steel_unalloyed",
                "mass_kg_per_unit": "10,4",
            },
            {
                "line_id": 2,
                "line_type": "material",
                "material": "aluminium_primary",
                "mass_kg_per_unit": "0,2",
            },
        ],
        "next_line_id": 3,
    }
    assert draft.dataset_id is not None
    with acting_as(world.supplier):
        item = DataRequestItem.objects.get(pk=world.items["T-ROHLING-ST"].pk)
        assert item.draft_open
        assert not StagedUpload.objects.exists()
    assert states(world, import_id) == ["validated", "applied"]
    with acting_as(world.admin):
        steps = AuditEvent.objects.filter(action="supplier_import.attempted").order_by(
            "occurred_at", "id"
        )
        assert [event.new for event in steps] == [
            {"step": "Prüfung", "result": "angenommen"},
            {"step": "Übernahme", "result": "angenommen"},
        ]


def test_imp_draft_changed_asks_first(world: StahlRequest) -> None:
    rohling_id = world.items["T-ROHLING-ST"].pk
    form = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, rohling_id, "path", form)
    import_id = staged(world, csv(rohling(world)))
    form = {"action": "save_draft", "lock_version": "1", "entry_path": "trade_goods"}
    save_entry(world.supplier, world.request_id, rohling_id, "path", form)
    result = apply_supplier_csv(world.supplier, import_id)
    assert (result.state, result.code) == ("validated", "IMP_DRAFT_CHANGED")
    assert result.findings[0].text == (
        "Seit der Prüfung wurde der Entwurf von 1 Teil geändert: T-ROHLING-ST. Übernehmen Sie"
        " die Datei trotzdem, ersetzt sie diese Änderung."
    )
    assert drafts(world)["T-ROHLING-ST"].entry_path == "trade_goods"
    assert apply_supplier_csv(world.supplier, import_id, force=True).state == "applied"
    draft = drafts(world)["T-ROHLING-ST"]
    assert (draft.entry_path, draft.lock_version) == ("hybrid_site", 3)


def test_k83_06_a_draft_saved_between_check_and_write_is_not_overwritten(
    world: StahlRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Between the second check and the write only the locks of the import are held: the write
    compares the change number the check saw, so a save in that gap refuses the whole apply. The
    save hits the second part, so the first part is already written when the refusal comes."""
    rohling_id, welle_id = world.items["T-ROHLING-ST"].pk, world.items["T-WELLE-ST"].pk
    form = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, rohling_id, "path", form)
    save_entry(world.supplier, world.request_id, welle_id, "path", form)
    import_id = staged(world, csv(rohling(world), welle(world)))
    before = {part: (d.entry_path, d.lock_version, d.content) for part, d in drafts(world).items()}
    check_rows = imports.check_rows

    def saved_in_the_gap(request: DataRequest, table: CsvTable) -> Checked:
        checked = check_rows(request, table)
        DatasetDraft.objects.filter(data_request_item=welle_id).update(
            lock_version=F("lock_version") + 1, entry_path="trade_goods"
        )
        return checked

    monkeypatch.setattr(imports, "check_rows", saved_in_the_gap)
    with pytest.raises(Conflict) as refused:
        apply_supplier_csv(world.supplier, import_id)
    assert refused.value.code == "E_CONCURRENT_UPDATE"
    assert states(world, import_id) == ["validated"]
    found = drafts(world)  # the refusal rolls the whole apply back, the simulated save too
    assert sorted(found) == ["T-ROHLING-ST", "T-WELLE-ST"]
    assert {part: (d.entry_path, d.lock_version, d.content) for part, d in found.items()} == before


def csv_without_units(*rows: Mapping[str, str]) -> bytes:
    columns = [c for c in COLUMNS if c != UNITS]
    return write_excel_csv(columns, ([row.get(c, "") for c in columns] for row in rows))


def test_k83_06_a_file_without_the_yearly_quantity_asks_first_or_expires(
    world: StahlRequest,
) -> None:
    """The quantity then comes from the draft: another saved field asks (IMP_DRAFT_CHANGED), a
    changed quantity changes the planned draft and expires the preview (IMP_STALE)."""
    rohling_id = world.items["T-ROHLING-ST"].pk
    path = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, rohling_id, "path", path)
    share = {"action": "next", "lock_version": "1", "part_output": "9", "units_per_year": "1000"}
    save_entry(world.supplier, world.request_id, rohling_id, "share", share)
    file = csv_without_units(rohling(world))
    first = staged(world, file)
    more = {**share, "lock_version": "2", "part_output": "9,5"}
    save_entry(world.supplier, world.request_id, rohling_id, "share", more)
    result = apply_supplier_csv(world.supplier, first)
    assert (result.state, result.code) == ("validated", "IMP_DRAFT_CHANGED")
    second = staged(world, file)
    other = {**more, "lock_version": "3", "units_per_year": "900"}
    save_entry(world.supplier, world.request_id, rohling_id, "share", other)
    result = apply_supplier_csv(world.supplier, second, force=True)
    assert (result.state, result.code) == ("expired", "IMP_STALE")


def test_gr_12_a_file_no_longer_valid_writes_nothing(world: StahlRequest) -> None:
    import_id = staged(world, csv(rohling(world), welle(world)))
    with acting_as(world.admin):
        DataRequestItem.objects.filter(pk=world.items["T-WELLE-ST"].pk).update(
            cancelled_at=timezone.now(), cancelled_reason="part_discontinued"
        )
    result = apply_supplier_csv(world.supplier, import_id)
    assert (result.state, result.code) == ("validated", "E_INVALID")
    assert [f.code for f in result.findings] == ["REF_ITEM_CANCELLED"]
    assert drafts(world) == {}
    assert states(world, import_id) == ["validated"]


def test_gr_12_a_stale_preview_expires(world: StahlRequest) -> None:
    import_id = staged(world, csv(rohling(world)))
    with acting_as(world.supplier):
        StagedUpload.objects.update(expires_at=Now() - dt.timedelta(seconds=1))
    result = apply_supplier_csv(world.supplier, import_id)
    assert (result.state, result.code) == ("expired", "IMP_STALE")
    assert states(world, import_id) == ["validated", "expired"]
    import_id = staged(world, csv(rohling(world, **{OUTPUT: "1"})))
    values = {**SITE_2025, "allocation_key": "units", "total_output": "50000"}
    save_site_year(world.supplier, world.request_id, {**values, "lock_version": "1"})
    assert apply_supplier_csv(world.supplier, import_id).code == "IMP_STALE"
    assert drafts(world) == {}


def test_discard_and_the_rules_of_rz_102(world: StahlRequest) -> None:
    import_id = staged(world, csv(rohling(world)))
    stahl = Organization.objects.get(pk=world.supplier.org_id)
    other = actor_of(active_user(stahl, role="supplier_admin", email="s2@example.test"))
    with pytest.raises(NotFound):
        apply_supplier_csv(other, import_id)
    discard_supplier_csv(world.supplier, import_id)
    assert states(world, import_id) == ["validated", "discarded"]
    with pytest.raises(Conflict) as refused:
        apply_supplier_csv(world.supplier, import_id)
    assert refused.value.code == "E_STATUS_CHANGED"
    assert drafts(world) == {}
    invalid = staged(world, csv(rohling(world, **{OUTPUT: "0"})))
    with pytest.raises(Conflict):
        discard_supplier_csv(world.supplier, invalid)


def test_r7b_06_a_template_reloaded_unchanged_applies_nothing(world: StahlRequest) -> None:
    """A draft the form saved, the template of it uploaded as it is: the part is unchanged, the
    apply ends as applied_no_changes and leaves the change number alone."""
    rohling_id = world.items["T-ROHLING-ST"].pk
    path = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, rohling_id, "path", path)
    share = {"action": "next", "lock_version": "1", "part_output": "10", "units_per_year": "1000"}
    save_entry(world.supplier, world.request_id, rohling_id, "share", share)
    before = drafts(world)["T-ROHLING-ST"]
    import_id = staged(world, template_csv(world.supplier, world.request_id).content)
    with acting_as(world.supplier):
        assert ImportLog.objects.get(import_id=import_id).counts["unchanged"] == 1
    result = apply_supplier_csv(world.supplier, import_id)
    assert (result.state, result.code) == ("applied_no_changes", None)
    assert states(world, import_id) == ["validated", "applied_no_changes"]
    after = drafts(world)["T-ROHLING-ST"]
    assert (after.lock_version, after.content) == (before.lock_version, before.content)
