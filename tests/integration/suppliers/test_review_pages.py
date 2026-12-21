"""The review pages of the operator (03 G.1 to G.4, AK-227, AK-606; 02 RZ-56, RZ-60, RZ-61) and
the selector of approved versions that P09 loads."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from co2platform.accounts.models import User
from co2platform.calc import formulas
from co2platform.calc.codes import Code
from co2platform.calc.types import Unusable
from co2platform.erp.models import SupplierVersion
from co2platform.factors.models import FactorSetVersion
from co2platform.factors.sets import activate_factor_set, publish_factor_set
from co2platform.platform.access import acting_as
from co2platform.suppliers.entry import save_entry, save_site_year
from co2platform.suppliers.review import (
    approved_versions,
    preview_text,
    review_page,
    unusable_reason,
)
from tests.builders import SITE_2025, StahlRequest, log_in, stahl_request, stored_version
from tests.integration.suppliers.test_review_status import status
from tests.integration.suppliers.test_submit import fill, submit

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def world(client: Client) -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    log_in(client, User.objects.get(pk=found.admin.user_id))
    return found


def activate_seed(world: StahlRequest) -> None:
    with acting_as(world.admin):
        seed = FactorSetVersion.objects.get(factor_set_ref__factor_set_id="SEED")
    publish_factor_set(world.admin, seed.pk)
    activate_factor_set(world.admin, seed.pk, hints_checked=True)


def test_g1_g2_the_list_and_the_review_page_with_the_preview(
    client: Client, world: StahlRequest
) -> None:
    activate_seed(world)
    done = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST"), supplier_comment="Danke")
    inbox = client.get("/operator/reviews/").text
    assert "1 in Prüfung" in inbox
    assert f'href="/operator/reviews/{done.version_id}/">T-ROHLING-ST</a>' in inbox
    page = client.get(f"/operator/reviews/{done.version_id}/").text
    assert "Stahl S GmbH" in page
    assert "Stahl, unlegiert, 10,25 kg je H87" in page
    assert "Vorschau: 24,9125 kg CO2e je H87 (aktiver Faktorsatz SEED v1)." in page
    assert '<form id="approve-form"' in page


def test_ak_606_a_preview_that_is_not_calculable_still_lets_approve(
    client: Client, world: StahlRequest
) -> None:
    done = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST"))
    page = client.get(f"/operator/reviews/{done.version_id}/").text
    assert "Die Vorschau ist nicht rechenbar: kein aktiver Faktorsatz." in page
    approved = client.post(f"/operator/reviews/{done.version_id}/approve/")
    assert (approved.status_code, approved["Location"]) == (303, "/operator/reviews/")
    assert "Keine Version in Prüfung." in client.get("/operator/reviews/").text
    assert status(world, "T-ROHLING-ST") == "freigegeben"
    again = client.post(f"/operator/reviews/{done.version_id}/approve/")
    assert again.status_code == 409
    assert "Laden Sie die Prüfliste neu." in again.text  # K84-04: the review page's own text


def test_ak_227_return_without_a_reason_shows_the_error_at_the_field(
    client: Client, world: StahlRequest
) -> None:
    done = submit(world, "T-ROHLING-ST", fill(world, "T-ROHLING-ST"))
    url = f"/operator/reviews/{done.version_id}/return/"
    refused = client.post(url, {"comment": "   "})
    assert refused.status_code == 422
    assert "Begründen Sie die Rückfrage; der Lieferant sieht den Text." in refused.text
    assert 'aria-invalid="true" autofocus' in refused.text
    returned = client.post(url, {"comment": "Bitte die Masse prüfen."})
    assert (returned.status_code, returned["Location"]) == (303, "/operator/reviews/")
    assert status(world, "T-ROHLING-ST") == "Rückfrage"
    assert client.post(f"/operator/reviews/{done.version_id}/publish/").status_code == 404


def test_the_preview_names_a_line_without_a_factor() -> None:
    missing = Unusable(code=Code.DS_LINE_NO_FACTOR, dataset_id="ds", line_no=2)
    assert preview_text([unusable_reason(missing)]) == (
        "Die Vorschau ist nicht rechenbar: Zeile 2: kein Emissionsfaktor für den Werkstoff."
        " Sie können trotzdem freigeben."
    )


def test_k84_02_the_selector_for_p09_gives_every_approved_version_latest_first(
    world: StahlRequest,
) -> None:
    first = stored_version(world, "T-ROHLING-ST", stamp="approved_at")
    latest = stored_version(world, "T-ROHLING-ST", stamp="approved_at")
    stored_version(world, "T-ROHLING-ST")  # submitted: not effective
    stored_version(world, "T-WELLE-ST", stamp="changes_requested_at")
    parts = [world.items["T-ROHLING-ST"].part_id, world.items["T-WELLE-ST"].part_id]
    with acting_as(world.admin):
        found = approved_versions(parts, 2025)
        assert approved_versions(parts, 2024) == ()
    assert [(v.version_id, v.version, v.data_year) for v in found] == [
        (latest.pk, 2, 2025),
        (first.pk, 1, 2025),
    ]


def test_r8_02_a_trade_goods_preview_uses_the_country_of_the_supplier_from_the_erp(
    world: StahlRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """05 2.5: without a site the lines are priced in the supplier's country of the ERP, as the
    run does: the country handed to the formula follows the ERP entry."""
    activate_seed(world)
    item = world.items["T-WELLE-ST"].pk
    step = {"action": "next", "lock_version": "0", "entry_path": "trade_goods"}
    saved = save_entry(world.supplier, world.request_id, item, "path", step)
    cells = {"line-1-material_key": "steel_unalloyed", "line-1-input_mass_kg": "4,1"}
    form = {"action": "next", "lock_version": str(saved.lock_version), **cells}
    saved = save_entry(world.supplier, world.request_id, item, "materials", form)
    done = submit(world, "T-WELLE-ST", saved.lock_version, trading_goods_confirmed="1")
    seen: list[str] = []
    real = formulas.hybrid

    def spy(*args: Any) -> Any:
        seen.append(args[-1])
        return real(*args)

    monkeypatch.setattr(formulas, "hybrid", spy)
    with acting_as(world.admin):
        review_page(world.admin, done.version_id)
        SupplierVersion.objects.create(
            supplier_org_id=world.supplier.org_id, version=2, name="Stahl S GmbH", country="FR"
        )
        review_page(world.admin, done.version_id)
    assert seen == ["DE", "FR"]
