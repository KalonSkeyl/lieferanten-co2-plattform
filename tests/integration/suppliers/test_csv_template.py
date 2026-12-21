"""CSV template "Rechenhilfe" of 03 F.2 (RZ-47 ORG OPEN; 06 10.6): generated from the request,
prefilled from the drafts or the part master, written for Excel."""

from __future__ import annotations

import pytest

from co2platform.platform.access import acting_as
from co2platform.platform.errors import Conflict, Forbidden
from co2platform.suppliers.entry import save_entry, save_site_year
from co2platform.suppliers.models import DataRequest, DataRequestItem
from co2platform.suppliers.template import COLUMNS, template_csv
from tests.builders import SITE_2025, StahlRequest, stahl_request, stored_version

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def world() -> StahlRequest:
    return stahl_request()


def rows(world: StahlRequest) -> list[list[str]]:
    data = template_csv(world.supplier, world.request_id).content
    assert data.startswith(b"\xef\xbb\xbf")
    lines = data.decode("utf-8-sig").split("\r\n")
    assert lines[0] == ";".join(COLUMNS)
    assert lines[-1] == ""
    return [line.split(";") for line in lines[1:-1]]


def test_f2_template_without_site_year(world: StahlRequest) -> None:
    rohling, welle = world.items["T-ROHLING-ST"], world.items["T-WELLE-ST"]
    found = rows(world)
    assert [row[0] for row in found] == ["BEISPIEL", "BEISPIEL", rohling.item_ref, welle.item_ref]
    assert found[2] == [
        rohling.item_ref,
        "T-ROHLING-ST",
        "",
        "Rohling Stahl",
        "Stück",
        "10",
        "",
        "2025",
        "",
        "",
        "",
        "Werkstoff",
        "steel_unalloyed",
        "10",
        "",
    ]
    assert found[3][2] == "W-77"
    assert template_csv(world.supplier, world.request_id).name == "co2-rechenhilfe_2025.csv"


def test_f2_template_with_site_year_and_draft(world: StahlRequest) -> None:
    save_site_year(world.supplier, world.request_id, {**SITE_2025, "lock_version": "0"})
    welle = world.items["T-WELLE-ST"]
    form = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    save_entry(world.supplier, world.request_id, welle.pk, "path", form)
    share = {"action": "next", "lock_version": "1", "part_output": "4,5", "units_per_year": "900"}
    save_entry(world.supplier, world.request_id, welle.pk, "share", share)
    found = rows(world)
    rohling = found[2]
    assert (rohling[6], rohling[8], rohling[13]) == ("Hauptstandort", "10", "10,25")
    assert (found[3][6], found[3][8], found[3][9], found[3][13]) == (
        "Hauptstandort",
        "4,5",
        "900",
        "4,1",
    )


def test_k83_08_a_kg_part_without_weight_is_prefilled_with_the_share_one(
    world: StahlRequest,
) -> None:
    """R6: a part in KGM weighs exactly 1 (05 2.4), so the key mass prefills 1, not an empty cell."""
    save_site_year(world.supplier, world.request_id, {**SITE_2025, "lock_version": "0"})
    with acting_as(world.admin):
        DataRequestItem.objects.filter(pk=world.items["T-WELLE-ST"].pk).update(
            base_unit="KGM", kg_per_base_unit=None
        )
    found = rows(world)
    assert (found[3][1], found[3][8]) == ("T-WELLE-ST", "1")
    assert (found[2][1], found[2][8]) == ("T-ROHLING-ST", "10")


def test_a_part_on_another_path_is_not_in_the_template(world: StahlRequest) -> None:
    welle = world.items["T-WELLE-ST"]
    form = {"action": "next", "lock_version": "0", "entry_path": "trade_goods"}
    save_entry(world.supplier, world.request_id, welle.pk, "path", form)
    assert [row[1] for row in rows(world)] == ["", "", "T-ROHLING-ST"]


def test_only_for_the_supplier_of_an_open_request(world: StahlRequest) -> None:
    with pytest.raises(Forbidden):
        template_csv(world.admin, world.request_id)
    with acting_as(world.admin):
        DataRequest.objects.filter(pk=world.request_id).update(
            status="cancelled", cancel_reason="Test der Stornierung"
        )
    with pytest.raises(Conflict) as refused:
        template_csv(world.supplier, world.request_id)
    assert refused.value.code == "ANF_CLOSED"


@pytest.mark.parametrize("stamp", ["", "approved_at"], ids=["submitted", "approved"])
def test_r8_01_a_submitted_or_approved_part_is_not_in_the_template(
    world: StahlRequest, stamp: str
) -> None:
    """03 F.2 Nr. 3: the items submitted or approved are left out."""
    refs = {row[0] for row in rows(world)}
    assert world.items["T-WELLE-ST"].item_ref in refs
    stored_version(world, "T-WELLE-ST", stamp=stamp)
    found = {row[0] for row in rows(world)}
    assert world.items["T-WELLE-ST"].item_ref not in found
    assert world.items["T-ROHLING-ST"].item_ref in found
