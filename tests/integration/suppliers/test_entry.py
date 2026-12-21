"""Supplier entry service (03 E.2, E.3, E.6, E.7, GR-06, GR-13; 02 SR-02, RZ-48/49/51/65/67;
Q-30): site year, draft with change number, dataset on the first save, idempotent lines."""

from __future__ import annotations

import datetime as dt
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from django.utils import timezone

from co2platform.accounts import services as accounts
from co2platform.accounts.models import Organization
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.suppliers.entry import (
    Saved,
    draft_findings,
    entry_page,
    save_entry,
    save_site_year,
    site_year_page,
    start_page,
)
from co2platform.suppliers.models import (
    DataRequestItem,
    Dataset,
    DatasetDraft,
    SiteYear,
)
from co2platform.suppliers.requests import create_product_requests
from tests.builders import active_user, actor_of, ak_020_product, operator_org, supplier_org
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)

SITE = {
    "site_ref": "Hauptstandort",
    "country": "DE",
    "site_scope1": "500000",
    "site_scope2_location": "300000",
    "allocation_key": "mass",
    "total_output": "1000000",
    "scrap_allowance_percent": "2,5",
}


@dataclass(frozen=True)
class World:
    supplier: Actor
    request_id: uuid.UUID
    item_id: uuid.UUID


@pytest.fixture
def world() -> World:
    org = operator_org()
    admin = actor_of(active_user(org, role="operator_admin", email="admin@example.test"))
    product_id = ak_020_product(admin)
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    values = {"data_year": "2025", "due_date": due, "message": ""}
    created = create_product_requests(admin, product_id, values)
    steel = next(c for c in created if c.supplier_name == "Stahl S GmbH")
    stahl = Organization.objects.get(name="Stahl S GmbH")
    user = active_user(stahl, role="supplier_member", email="s@example.test")
    supplier = actor_of(user)
    with acting_as(supplier):
        item = DataRequestItem.objects.get(data_request_id=steel.request_id)
    return World(supplier, steel.request_id, item.pk)


@pytest.fixture
def sessions() -> Iterator[list[Session]]:
    opened = [Session(), Session()]
    yield opened
    for session in opened:
        session.close()


def step(world: World, name: str, version: int, **values: str) -> Saved:
    form = {"action": "next", "lock_version": str(version), **values}
    return save_entry(world.supplier, world.request_id, world.item_id, name, form)


def draft(world: World) -> DatasetDraft:
    with acting_as(world.supplier):
        return DatasetDraft.objects.get(data_request_item_id=world.item_id)


def test_the_start_page_lists_the_parts(world: World) -> None:
    page = start_page(world.supplier, world.request_id)
    assert (page.data_year, page.site_saved) == (2025, False)
    assert [(r.part_no, r.status) for r in page.rows] == [("T-ROHLING-ST", "angefragt")]


def test_site_year_save_and_stale_page(world: World) -> None:
    assert site_year_page(world.supplier, world.request_id).lock_version == 0
    save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
    page = site_year_page(world.supplier, world.request_id)
    assert (page.exists, page.lock_version, page.values["site_scope1"]) == (True, 1, "500000")
    with pytest.raises(Conflict) as stale:
        save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
    assert stale.value.code == "E_CONCURRENT_UPDATE"
    with pytest.raises(ValidationFailed):
        save_site_year(
            world.supplier, world.request_id, {**SITE, "total_output": "0", "lock_version": "1"}
        )
    with acting_as(world.supplier):
        assert SiteYear.objects.get().lock_version == 1


def test_hybrid_needs_the_site_year_first(world: World) -> None:
    with pytest.raises(ValidationFailed) as missing:
        step(world, "path", 0, entry_path="hybrid_site")
    assert missing.value.violations == {
        "entry_path": "Für 2025 fehlen Ihre Standortangaben. Erfassen Sie sie zuerst."
    }


def test_sr_02_the_first_save_creates_draft_and_dataset(world: World) -> None:
    save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
    saved = step(world, "path", 0, entry_path="hybrid_site")
    assert (saved.lock_version, saved.next_step) == (1, "share")
    stored = draft(world)
    assert (stored.entry_path, stored.current_step, stored.lock_version) == ("hybrid_site", 2, 1)
    assert stored.content["lines"] == [
        {
            "line_id": 1,
            "line_type": "material",
            "material": "steel_unalloyed",
            "mass_kg_per_unit": "10,25",
        }
    ]
    with acting_as(world.supplier):
        dataset = Dataset.objects.get()
        assert DataRequestItem.objects.get(pk=world.item_id).draft_open is True
    assert (stored.dataset_id, dataset.variant, dataset.data_year) == (dataset.pk, "hybrid", 2025)
    assert start_page(world.supplier, world.request_id).rows[0].status == "in Bearbeitung"


def test_gr_06_a_stale_page_stores_nothing(world: World) -> None:
    step(world, "path", 0, entry_path="trade_goods")
    with pytest.raises(Conflict) as stale:
        step(world, "path", 0, entry_path="trade_goods")
    assert stale.value.code == "E_CONCURRENT_UPDATE"
    assert draft(world).lock_version == 1


def test_gr_13_save_draft_keeps_incomplete_values(world: World) -> None:
    save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
    step(world, "path", 0, entry_path="hybrid_site")
    form = {"action": "save_draft", "lock_version": "1", "part_output": "zehn"}
    saved = save_entry(world.supplier, world.request_id, world.item_id, "share", form)
    assert saved.next_step is None
    assert draft(world).content["part_output"] == "zehn"
    with pytest.raises(ValidationFailed) as refused:
        step(world, "share", 2, part_output="zehn")
    assert list(refused.value.violations) == ["part_output"]


def test_share_checks_alloc_against_the_site_year(world: World) -> None:
    save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
    step(world, "path", 0, entry_path="hybrid_site")
    with pytest.raises(ValidationFailed) as refused:
        step(world, "share", 1, part_output="1000001")
    assert "größer als die gesamte Produktionsmenge" in refused.value.violations["part_output"]
    saved = step(world, "share", 1, part_output="12", units_per_year="2400")
    assert saved.next_step == "materials"
    assert saved.hints == (
        "Ihre Masse weicht um mehr als 5 % vom Teilgewicht laut Ihrem Kunden ab.",
    )


def test_q_30_line_actions_repeat_without_change(world: World) -> None:
    step(world, "path", 0, entry_path="trade_goods")
    add = {"action": "line_add:material:2", "lock_version": "1"}
    first = save_entry(world.supplier, world.request_id, world.item_id, "materials", add)
    again = save_entry(world.supplier, world.request_id, world.item_id, "materials", add)
    assert (first.changed, again.changed, again.lock_version) == (True, False, 2)
    delete = {"action": "line_delete:1", "lock_version": "2"}
    save_entry(world.supplier, world.request_id, world.item_id, "materials", delete)
    repeated = save_entry(world.supplier, world.request_id, world.item_id, "materials", delete)
    assert repeated.changed is False
    assert [line["line_id"] for line in draft(world).content["lines"]] == [2]
    page = entry_page(world.supplier, world.request_id, world.item_id, "materials")
    assert (page.next_line_id, page.number, page.steps) == (3, 2, ("path", "materials", "summary"))
    assert ("steel_unalloyed", "Stahl, unlegiert") in page.materials


def test_lines_are_checked_on_save_and_next(world: World) -> None:
    step(world, "path", 0, entry_path="trade_goods")
    line = {"action": "line_save:1", "lock_version": "1", "line-1-material_key": "steel_unalloyed"}
    with pytest.raises(ValidationFailed) as refused:
        save_entry(
            world.supplier,
            world.request_id,
            world.item_id,
            "materials",
            {**line, "line-1-input_mass_kg": "1,1234567"},
        )
    assert refused.value.violations == {"line-1-input_mass_kg": "Höchstens 6 Nachkommastellen."}
    ok = save_entry(
        world.supplier,
        world.request_id,
        world.item_id,
        "materials",
        {**line, "line-1-input_mass_kg": "2"},
    )
    assert draft(world).content["lines"][0]["mass_kg_per_unit"] == "2"
    delete = {"action": "line_delete:1", "lock_version": str(ok.lock_version)}
    save_entry(world.supplier, world.request_id, world.item_id, "materials", delete)
    with pytest.raises(ValidationFailed) as empty:
        step(world, "materials", ok.lock_version + 1)
    assert empty.value.violations == {
        "lines": "Erfassen Sie mindestens eine Werkstoff- oder Zukaufzeile."
    }


def test_nul_is_refused_before_anything_is_stored(world: World) -> None:
    with pytest.raises(ValidationFailed) as refused:
        step(world, "path", 0, entry_path="trade\x00goods")
    assert list(refused.value.violations) == ["entry_path"]
    with acting_as(world.supplier):
        assert not DatasetDraft.objects.exists()


def test_another_supplier_sees_nothing(world: World) -> None:
    other = actor_of(
        active_user(supplier_org("Other O GmbH"), role="supplier_admin", email="o@example.test")
    )
    with pytest.raises(NotFound):
        entry_page(other, world.request_id, world.item_id, "path")
    with pytest.raises(NotFound):
        save_entry(
            other,
            world.request_id,
            world.item_id,
            "path",
            {"action": "next", "lock_version": "0", "entry_path": "trade_goods"},
        )


def line_form(action: str, version: int, **values: str) -> dict[str, str]:
    return {"action": action, "lock_version": str(version), **values}


def test_k82_01_mass_below_the_part_weight_is_a_finding_and_does_not_stop_next(
    world: World,
) -> None:
    step(world, "path", 0, entry_path="trade_goods")  # line 1 from the master: 10 kg, weight 10
    page = entry_page(world.supplier, world.request_id, world.item_id, "materials")
    assert page.findings == ()
    below = line_form(
        "line_save:1",
        1,
        **{"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "9,999999"},
    )
    save_entry(world.supplier, world.request_id, world.item_id, "materials", below)
    found = entry_page(world.supplier, world.request_id, world.item_id, "materials").findings
    assert [(f.step, f.field) for f in found] == [("materials", "lines")]
    assert "zusammen 9,999999 kg" in found[0].text
    assert step(world, "materials", 2).next_step == "summary"
    summary = entry_page(world.supplier, world.request_id, world.item_id, "summary")
    assert summary.findings == found
    equal = line_form(
        "line_save:1", 3, **{"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "10"}
    )
    save_entry(world.supplier, world.request_id, world.item_id, "materials", equal)
    assert draft_findings(world.supplier, world.request_id, world.item_id) == ()


def test_k82_02_a_changed_total_shows_in_the_whole_check_and_is_not_refused(
    world: World,
) -> None:
    site = {**SITE, "total_output": "1000"}
    save_site_year(world.supplier, world.request_id, {**site, "lock_version": "0"})
    step(world, "path", 0, entry_path="hybrid_site")
    assert step(world, "share", 1, part_output="10", units_per_year="50").hints == ()
    assert draft_findings(world.supplier, world.request_id, world.item_id) == ()
    save_site_year(
        world.supplier, world.request_id, {**site, "total_output": "100", "lock_version": "1"}
    )
    found = draft_findings(world.supplier, world.request_id, world.item_id)
    assert [(f.step, f.field) for f in found] == [("share", "units_per_year")]
    assert "zusammen 500 %" in found[0].text
    summary = entry_page(world.supplier, world.request_id, world.item_id, "summary")
    assert summary.findings == found


def test_k82_02_a_changed_key_shows_in_the_whole_check(world: World) -> None:
    site = {**SITE, "total_output": "1000", "allocation_key": "units"}
    save_site_year(world.supplier, world.request_id, {**site, "lock_version": "0"})
    step(world, "path", 0, entry_path="hybrid_site")
    step(world, "share", 1, units_per_year="500")  # o is fixed 1 per unit
    assert draft_findings(world.supplier, world.request_id, world.item_id) == ()
    changed = {**site, "allocation_key": "mass", "lock_version": "1"}
    save_site_year(world.supplier, world.request_id, changed)
    found = draft_findings(world.supplier, world.request_id, world.item_id)
    assert [(f.step, f.field, f.text) for f in found] == [
        ("share", "part_output", "Pflichtwert fehlt.")
    ]


def test_k82_03_line_save_on_a_line_deleted_elsewhere_is_a_conflict(world: World) -> None:
    step(world, "path", 0, entry_path="trade_goods")
    add = line_form("line_add:material:2", 1)
    save_entry(world.supplier, world.request_id, world.item_id, "materials", add)
    other_tab = line_form("line_delete:2", 2)
    save_entry(world.supplier, world.request_id, world.item_id, "materials", other_tab)
    typed = {"line-2-material_key": "steel_unalloyed", "line-2-input_mass_kg": "0,7"}
    for seen in (2, 3):  # the old page and a page that is current but shows a missing line
        with pytest.raises(Conflict) as stale:
            save_entry(
                world.supplier,
                world.request_id,
                world.item_id,
                "materials",
                line_form("line_save:2", seen, **typed),
            )
        assert stale.value.code == "E_CONCURRENT_UPDATE"
    assert draft(world).lock_version == 3
    repeated = save_entry(world.supplier, world.request_id, world.item_id, "materials", other_tab)
    assert repeated.changed is False


@pytest.mark.parametrize("path", ["x", "pcf", "hybrid_per_unit", "h" * 17])
def test_k82_05_an_unknown_path_is_a_field_error_not_a_conflict_or_a_500(
    world: World, path: str
) -> None:
    form = line_form("save_draft", 0, entry_path=path)
    with pytest.raises(ValidationFailed) as first:
        save_entry(world.supplier, world.request_id, world.item_id, "path", form)
    assert list(first.value.violations) == ["entry_path"]
    step(world, "path", 0, entry_path="trade_goods")
    with pytest.raises(ValidationFailed) as later:
        save_entry(
            world.supplier,
            world.request_id,
            world.item_id,
            "path",
            line_form("save_draft", 1, entry_path=path),
        )
    assert list(later.value.violations) == ["entry_path"]
    assert draft(world).lock_version == 1


def test_k82_07_next_drops_lines_that_are_completely_empty(world: World) -> None:
    step(world, "path", 0, entry_path="trade_goods")
    add = line_form("line_add:material:2", 1)
    save_entry(world.supplier, world.request_id, world.item_id, "materials", add)
    half = {"line-2-material_key": "aluminium_primary", "line-2-input_mass_kg": ""}
    with pytest.raises(ValidationFailed) as refused:
        step(world, "materials", 2, **half)
    assert list(refused.value.violations) == ["line-2-input_mass_kg"]
    saved = step(world, "materials", 2, **{"line-2-material_key": "", "line-2-input_mass_kg": ""})
    assert saved.next_step == "summary"
    assert [line["line_id"] for line in draft(world).content["lines"]] == [1]


def test_k82_04_the_share_step_waits_for_the_lock_of_the_organization(
    world: World, sessions: list[Session]
) -> None:
    save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
    step(world, "path", 0, entry_path="hybrid_site")
    holder, saver = sessions
    holder.begin(world.supplier)  # another part of the organization is saving its share
    holder.run(lambda: accounts.lock_supplier_org(world.supplier.org_id))
    done: list[Saved] = []
    waiter = threading.Thread(
        target=lambda: done.append(
            saver.run(lambda: step(world, "share", 1, part_output="10", units_per_year="50"))
        )
    )
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive() and done == []  # waits at the row lock, reads nobody's draft yet
    holder.commit()
    waiter.join(timeout=30)
    assert [saved.lock_version for saved in done] == [2]


def test_r7a_02_the_first_site_year_save_waits_for_the_lock_of_the_organization(
    world: World, sessions: list[Session]
) -> None:
    holder, saver = sessions
    holder.begin(world.supplier)  # another first save of the site year holds the organization
    holder.run(lambda: accounts.lock_supplier_org(world.supplier.org_id))
    done: list[bool] = []

    def save() -> bool:
        save_site_year(world.supplier, world.request_id, {**SITE, "lock_version": "0"})
        return True

    waiter = threading.Thread(target=lambda: done.append(saver.run(save)))
    waiter.start()
    waiter.join(timeout=1)
    assert waiter.is_alive() and done == []  # waits before it reads or creates the site year
    holder.commit()
    waiter.join(timeout=30)
    assert done == [True]
    with acting_as(world.supplier):
        assert SiteYear.objects.count() == 1


def test_k82_12_two_first_saves_at_once_end_in_one_conflict(
    world: World, sessions: list[Session]
) -> None:
    winner, loser = sessions
    winner.begin(world.supplier)
    winner.run(lambda: step(world, "path", 0, entry_path="trade_goods"))  # uncommitted
    outcome: list[BaseException] = []

    def lose() -> None:
        try:
            loser.run(lambda: step(world, "path", 0, entry_path="trade_goods"))
        except BaseException as error:  # noqa: BLE001
            outcome.append(error)

    racing = threading.Thread(target=lose)
    racing.start()
    racing.join(timeout=1)
    assert racing.is_alive()  # it saw no draft and waits at the unique index of the draft
    winner.commit()
    racing.join(timeout=30)
    assert [type(error) for error in outcome] == [Conflict]
    assert outcome[0].code == "E_CONCURRENT_UPDATE"  # type: ignore[attr-defined]
    assert draft(world).lock_version == 1
