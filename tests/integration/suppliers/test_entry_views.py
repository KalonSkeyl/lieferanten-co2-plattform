"""Supplier entry pages (03 E.1, E.2, E.3, E.6, E.7, E.8; 07 2.2, 2.3, HX-2): page, htmx
fragment with 200, 422 and 409, HX-Redirect for "Weiter", exactly one autofocus."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import dataclass

import pytest
from django.db.models import F
from django.test import Client
from django.utils import timezone

from co2platform.accounts.models import Organization, User
from co2platform.platform.access import acting_as
from co2platform.platform.errors import Conflict
from co2platform.suppliers import entry
from co2platform.suppliers.models import DataRequestItem, DatasetDraft, DatasetVersion
from co2platform.suppliers.requests import create_product_requests
from co2platform.suppliers.review import decide_version
from co2platform.suppliers.status import Action
from tests.builders import active_user, actor_of, ak_020_product, log_in, operator_org

pytestmark = pytest.mark.django_db(transaction=True)
HTMX = {"HX-Request": "true"}
SITE = {
    "site_ref": "Hauptstandort",
    "country": "DE",
    "site_scope1": "500000",
    "site_scope2_location": "300000",
    "allocation_key": "mass",
    "total_output": "1000000",
    "scrap_allowance_percent": "",
    "lock_version": "0",
}


@dataclass(frozen=True)
class World:
    user: User
    request_id: uuid.UUID
    item_id: uuid.UUID

    @property
    def base(self) -> str:
        return f"/supplier/data-requests/{self.request_id}/"

    def step(self, name: str) -> str:
        return f"{self.base}parts/{self.item_id}/steps/{name}/"


@pytest.fixture
def world(client: Client) -> World:
    admin = actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))
    due = (timezone.localdate() + dt.timedelta(days=42)).strftime("%d.%m.%Y")
    created = create_product_requests(
        admin, ak_020_product(admin), {"data_year": "2025", "due_date": due, "message": "Danke."}
    )
    steel = next(c for c in created if c.supplier_name == "Stahl S GmbH")
    stahl = Organization.objects.get(name="Stahl S GmbH")
    user = active_user(stahl, role="supplier_member", email="s@example.test")
    with acting_as(actor_of(user)):
        item = DataRequestItem.objects.get(data_request_id=steel.request_id)
    log_in(client, user)
    return World(user, steel.request_id, item.pk)


def autofocus_ids(html: str) -> list[str]:
    tags = re.findall(r"<[^>]*\bautofocus\b[^>]*>", html)
    return [found[1] for tag in tags if (found := re.search(r'\bid="([^"]+)"', tag))]


def to_materials(client: Client, world: World) -> None:
    client.post(f"{world.base}site-year/", SITE)
    client.post(
        world.step("path"), {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    )
    client.post(world.step("share"), {"action": "next", "lock_version": "1", "part_output": "10"})


def test_from_the_supplier_home_to_the_part_list(client: Client, world: World) -> None:
    home = client.get("/supplier/")
    assert 'href="/supplier/data-requests/"' in home.text
    requests = client.get("/supplier/data-requests/")
    assert f'href="{world.base}"' in requests.text
    start = client.get(world.base)
    assert "Danke." in start.text
    assert "T-ROHLING-ST" in start.text
    assert f'href="{world.step("path")}"' in start.text
    assert f'href="{world.base}site-year/"' in start.text


def test_the_site_year_page_follows_prg(client: Client, world: World) -> None:
    assert client.get(f"{world.base}site-year/").status_code == 200
    refused = client.post(f"{world.base}site-year/", {**SITE, "total_output": "0"})
    assert refused.status_code == 422
    assert "<title>Fehler: " in refused.text
    assert autofocus_ids(refused.text) == ["id_total_output"]
    done = client.post(f"{world.base}site-year/", SITE)
    assert (done.status_code, done["Location"]) == (303, world.base)


def test_the_step_form_follows_07_2_2(client: Client, world: World) -> None:
    page = client.get(world.step("path"))
    assert page.status_code == 200
    html = page.text
    assert '<form id="step-form"' in html
    assert 'hx-target="this" hx-swap="innerHTML" hx-sync="this:drop"' in html
    assert html.index('id="step-default"') < html.index('id="step-next"')
    assert autofocus_ids(html) == ["id_entry_path_hybrid_site"]
    assert "Schritt 1 von 4: Lieferweg" in html


def test_next_answers_hx_redirect(client: Client, world: World) -> None:
    client.post(f"{world.base}site-year/", SITE)
    form = {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    answer = client.post(world.step("path"), form, headers=HTMX)
    assert (answer.status_code, answer["HX-Redirect"]) == (200, world.step("share"))
    plain = client.post(
        world.step("share"), {"action": "next", "lock_version": "1", "part_output": "10"}
    )
    assert (plain.status_code, plain["Location"]) == (303, world.step("materials"))


def test_line_add_answers_the_fragment_with_focus_on_the_new_line(
    client: Client, world: World
) -> None:
    to_materials(client, world)
    page = client.get(world.step("materials"))
    assert 'value="line_add:material:2"' in page.text
    added = client.post(
        world.step("materials"),
        {"action": "line_add:material:2", "lock_version": "2"},
        headers=HTMX,
    )
    assert added.status_code == 200
    assert "<html" not in added.text
    assert autofocus_ids(added.text) == ["id_line-2-material_key"]
    assert '<option value="aluminium_primary">' in added.text
    assert 'name="lock_version" value="3"' in added.text


def test_a_wrong_line_answers_422_with_the_sent_values(client: Client, world: World) -> None:
    to_materials(client, world)
    client.post(world.step("materials"), {"action": "line_add:material:2", "lock_version": "2"})
    form = {
        "action": "line_save:1",
        "lock_version": "3",
        "line-1-material_key": "steel_unalloyed",
        "line-1-input_mass_kg": "1,1234567",
        "line-2-material_key": "aluminium_primary",
        "line-2-input_mass_kg": "0,5",
    }
    refused = client.post(world.step("materials"), form, headers=HTMX)
    assert refused.status_code == 422
    assert "<title>Fehler: Schritt 3 von 4: Einsatzliste" in refused.text
    assert "Höchstens 6 Nachkommastellen." in refused.text
    assert 'value="0,5"' in refused.text
    assert autofocus_ids(refused.text) == ["id_line-1-input_mass_kg"]


def test_a_stale_page_answers_409_with_your_inputs(client: Client, world: World) -> None:
    to_materials(client, world)
    with acting_as(actor_of(world.user)):
        DatasetDraft.objects.update(lock_version=F("lock_version") + 1)
    form = {
        "action": "line_save:1",
        "lock_version": "2",
        "line-1-material_key": "steel_unalloyed",
        "line-1-input_mass_kg": "7,5",
    }
    conflict = client.post(world.step("materials"), form, headers=HTMX)
    assert conflict.status_code == 409
    assert "Ihre Eingaben" in conflict.text
    assert "7,5" in conflict.text
    assert 'name="lock_version" value="3"' in conflict.text
    assert len(autofocus_ids(conflict.text)) == 1


def test_an_operator_gets_404_on_supplier_pages(client: Client, world: World) -> None:
    operator = active_user(
        Organization.objects.get(kind="operator"), role="operator_member", email="m@example.test"
    )
    log_in(client, operator)
    assert client.get(world.base).status_code == 404


@pytest.mark.parametrize(
    ("target", "code"),
    [("_editable", "E_STATUS_CHANGED"), ("lock_calc_inputs_shared", "CALC_RUNNING")],
)
def test_k82_06_every_conflict_of_the_step_form_answers_as_a_409_fragment(
    client: Client, world: World, monkeypatch: pytest.MonkeyPatch, target: str, code: str
) -> None:
    def refuse(*_: object) -> None:
        raise Conflict(code)

    monkeypatch.setattr(entry, target, refuse)
    sent = {"action": "next", "lock_version": "0", "entry_path": "trade_goods"}
    answer = client.post(world.step("path"), sent, headers=HTMX)
    assert answer.status_code == 409
    assert "HX-Retarget" not in answer.headers
    assert "<html" not in answer.text
    assert f'<div class="form-errors" id="refusal" role="alert"><p>{Conflict(code).text}</p>' in (
        answer.text
    )
    assert "<title>Fehler: Schritt 1 von 4: Lieferweg" in answer.text
    assert 'value="trade_goods" checked' in answer.text  # the sent value stays in the fragment
    assert "Ihre Eingaben" not in answer.text
    assert len(autofocus_ids(answer.text)) == 1
    with acting_as(actor_of(world.user)):
        assert not DatasetDraft.objects.exists()


def test_k82_01_the_list_step_and_the_summary_show_the_mass_finding(
    client: Client, world: World
) -> None:
    to_materials(client, world)  # the first line is 10,25 kg; the part weighs 10 kg
    clean = client.get(world.step("materials"))
    assert 'id="findings"' not in clean.text
    form = {
        "action": "line_save:1",
        "lock_version": "2",
        "line-1-material_key": "steel_unalloyed",
        "line-1-input_mass_kg": "4",
    }
    saved = client.post(world.step("materials"), form, headers=HTMX)
    assert saved.status_code == 200
    assert "nicht verrechnet" in saved.text
    assert "<title>Fehler:" not in saved.text  # a finding is a notice, not a failed save
    assert len(autofocus_ids(saved.text)) == 1
    summary = client.get(world.step("summary"))
    assert 'id="findings"' in summary.text
    assert f'href="{world.step("materials")}">Zum Schritt' in summary.text
    nxt = client.post(world.step("materials"), {"action": "next", "lock_version": "3"})
    assert (nxt.status_code, nxt["Location"]) == (303, world.step("summary"))


def test_k82_02_the_summary_shows_the_share_finding_after_the_total_changed(
    client: Client, world: World
) -> None:
    client.post(f"{world.base}site-year/", {**SITE, "total_output": "1000"})
    client.post(
        world.step("path"), {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    )
    share = {"action": "next", "lock_version": "1", "part_output": "10", "units_per_year": "50"}
    client.post(world.step("share"), share)
    assert 'id="findings"' not in client.get(world.step("summary")).text
    client.post(f"{world.base}site-year/", {**SITE, "total_output": "100", "lock_version": "1"})
    summary = client.get(world.step("summary"))
    assert "zusammen 500 %" in summary.text
    assert f'href="{world.step("share")}">Zum Schritt' in summary.text


@pytest.mark.parametrize(
    ("key", "total", "share"),
    [
        ("mass", "Gesamte Produktionsmenge im Jahr in kg", "Masse eines H87 in kg"),
        ("units", "Gesamte Produktionsmenge im Jahr in Stück", ""),
        (
            "machine_hours",
            "Gesamte Produktionsmenge im Jahr in Maschinenstunden",
            "Maschinenstunden je H87 (Stückzeit in Stunden",
        ),
    ],
)
def test_r7a_05_the_labels_of_total_and_share_name_the_unit_of_the_key(
    client: Client, world: World, key: str, total: str, share: str
) -> None:
    client.post(f"{world.base}site-year/", {**SITE, "allocation_key": key})
    site_page = client.get(f"{world.base}site-year/").text
    assert f">{total}</label>" in site_page
    client.post(
        world.step("path"), {"action": "next", "lock_version": "0", "entry_path": "hybrid_site"}
    )
    step_page = client.get(world.step("share")).text
    if share:
        assert f"{share}" in re.search(r"<label for=\"id_part_output\">([^<]*)", step_page)[1]  # type: ignore[index]
    else:
        assert 'id="id_part_output"' not in step_page


def test_e8_the_summary_submits_the_part(client: Client, world: World) -> None:
    to_materials(client, world)
    client.post(world.step("materials"), {"action": "next", "lock_version": "2"})
    summary = client.get(world.step("summary")).text
    assert '<form id="submit-form"' in summary
    assert "Ich bestätige die Angaben nach bestem Wissen." in summary
    submit = f"{world.base}parts/{world.item_id}/submit/"
    refused = client.post(submit, {"lock_version": "3"})
    assert refused.status_code == 422
    assert "Setzen Sie das Kästchen" in refused.text
    assert autofocus_ids(refused.text) == ["id_confirmed"]
    done = client.post(submit, {"lock_version": "3", "confirmed": "1"})
    assert (done.status_code, done["Location"]) == (303, world.base)
    start = client.get(world.base).text
    assert "Eingereicht." in start
    assert "eingereicht \u2013 in Prüfung" in start
    after = client.get(world.step("summary")).text
    assert '<form id="submit-form"' not in after
    assert "Status: eingereicht \u2013 in Prüfung" in after


def test_e14_the_summary_of_a_submitted_part_retracts_it(client: Client, world: World) -> None:
    to_materials(client, world)
    client.post(world.step("materials"), {"action": "next", "lock_version": "2"})
    client.post(
        f"{world.base}parts/{world.item_id}/submit/", {"lock_version": "3", "confirmed": "1"}
    )
    summary = client.get(world.step("summary")).text
    assert '<form id="retract-form"' in summary
    assert "Die zurückgezogene Fassung bleibt gespeichert" in summary
    done = client.post(f"{world.base}parts/{world.item_id}/retract/")
    assert (done.status_code, done["Location"]) == (303, world.base)
    assert "Die Einreichung ist zurückgezogen" in client.get(world.base).text
    again = client.get(world.step("summary")).text
    assert '<form id="submit-form"' in again
    assert '<form id="retract-form"' not in again
    refused = client.post(f"{world.base}parts/{world.item_id}/retract/")
    assert refused.status_code == 409
    assert "Dieses Teil lässt sich gerade nicht bearbeiten." in refused.text


@pytest.mark.parametrize("approved", [False, True])
def test_k84_01_the_summary_of_a_locked_part_shows_its_data_and_no_write_buttons(
    client: Client, world: World, approved: bool
) -> None:
    to_materials(client, world)
    client.post(world.step("materials"), {"action": "next", "lock_version": "2"})
    submit = f"{world.base}parts/{world.item_id}/submit/"
    assert client.post(submit, {"lock_version": "3", "confirmed": "1"}).status_code == 303
    if approved:
        operator = actor_of(User.objects.get(email="a@example.test"))
        with acting_as(operator):
            version_id = DatasetVersion.objects.get(data_request_item_id=world.item_id).pk
        decide_version(operator, version_id, Action.APPROVE, {})
    page = client.get(world.step("summary")).text
    assert "Wir fertigen das Teil selbst" in page
    assert "<dt>Anteil eines" in page
    assert "Wählen Sie, wie Ihnen die Angaben vorliegen" not in page
    assert 'id="findings"' not in page
    assert 'id="step-next"' not in page
    assert 'id="step-save"' not in page
    assert f'href="{world.base}">Zur Teileliste</a>' in page
    assert f"Status: {'freigegeben' if approved else 'eingereicht \u2013 in Prüfung'}" in page


@pytest.mark.parametrize("approved", [False, True])
def test_r8_03_the_materials_step_of_a_locked_part_has_no_line_buttons(
    client: Client, world: World, approved: bool
) -> None:
    to_materials(client, world)
    assert 'id="line-add-material"' in client.get(world.step("materials")).text
    client.post(world.step("materials"), {"action": "next", "lock_version": "2"})
    submit = f"{world.base}parts/{world.item_id}/submit/"
    assert client.post(submit, {"lock_version": "3", "confirmed": "1"}).status_code == 303
    if approved:
        operator = actor_of(User.objects.get(email="a@example.test"))
        with acting_as(operator):
            version_id = DatasetVersion.objects.get(data_request_item_id=world.item_id).pk
        decide_version(operator, version_id, Action.APPROVE, {})
    page = client.get(world.step("materials")).text
    assert 'id="line-1-title"' in page
    for button in ("line-add-material", "-save", "-delete", "step-next"):
        assert f'id="{button}"' not in page
        assert f'id="line-1{button}"' not in page
