"""The run from the products page to the result (06 6.4, 6.5; 03 I.5 head; RZ-85, RZ-87):
ERP product with BOM, an approved supplier version and the active seed factor set give the PCF
computed here by hand; a start during another run answers 409 CALC_RUNNING."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from co2platform.accounts.models import User
from co2platform.platform.access import acting_as
from co2platform.platform.locks import try_lock_calc_run
from co2platform.runs.models import ProductResult, Run
from co2platform.runs.selectors import reasons
from co2platform.suppliers.entry import save_site_year
from tests.builders import SITE_2025, StahlRequest, log_in, stahl_request
from tests.integration.runs.test_inputs import activate_seed, approved_rohling
from tests.integration.runs.test_run_events import product_id
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)

# Seed factor set (factors/seed): F-STEEL-DE and F-ALU-DE in kg CO2e per kg.
STEEL = Decimal("1.65")
ALUMINIUM = Decimal("11.6")


@pytest.fixture
def world(client: Client) -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    log_in(client, User.objects.get(pk=found.admin.user_id))
    return found


@pytest.fixture
def session() -> Iterator[Session]:
    opened = Session()
    yield opened
    opened.close()


def expected_pcf() -> Decimal:
    """PG-4711 (05 6.2 to 6.4): T-ROHLING-ST hybrid with 10 of 1 000 000 kg site output (scope 1
    500 000 kg, scope 2 location 300 000 kg) and 10 kg steel; T-DECKEL-AL 2 kg aluminium and
    T-WELLE-ST 4 kg steel as averages, one piece each."""
    share = Decimal(10) / Decimal(1_000_000)
    rohling = Decimal(500_000) * share + Decimal(300_000) * share + Decimal(10) * STEEL
    deckel = Decimal(2) * ALUMINIUM
    welle = Decimal(4) * STEEL
    return rohling + deckel + welle


def start(client: Client, world: StahlRequest) -> uuid.UUID:
    answer = client.post(reverse("runs:start", args=[product_id(world)]))
    assert answer.status_code == 303
    return uuid.UUID(answer["Location"].rstrip("/").rpartition("/")[2])


def test_a_product_run_from_the_products_page_gives_the_hand_computed_pcf(
    client: Client, world: StahlRequest
) -> None:
    activate_seed(world)
    approved_rohling(world)
    products = client.get(reverse("suppliers:products")).content.decode()
    assert reverse("runs:start", args=[product_id(world)]) in products
    run_id = start(client, world)
    with acting_as(world.admin):
        result = ProductResult.objects.get(run_id=run_id)
    assert expected_pcf() == Decimal("54.3")
    assert (result.status, result.pcf) == ("complete", expected_pcf())
    assert (result.pcf_supplier_site, result.pcf_supplier_inputs) == (Decimal(8), Decimal("16.5"))
    page = client.get(reverse("runs:run", args=[run_id])).content.decode()
    assert "abgeschlossen" in page and "vollständig" in page
    assert "PCF Kaufteile (teilweise nur Materialherstellung)" in page
    assert "54,30 kg CO2e je Stück" in page


def test_a_start_during_another_run_answers_409_and_lists_the_run_as_failed(
    client: Client, world: StahlRequest, session: Session
) -> None:
    activate_seed(world)
    session.begin(world.admin)
    assert session.run(try_lock_calc_run)
    answer = client.post(reverse("runs:start", args=[product_id(world)]))
    assert answer.status_code == 409
    assert "Gerade läuft eine Berechnung oder ein Speichervorgang" in answer.content.decode()
    session.rollback()
    with acting_as(world.admin):
        (failed,) = Run.objects.all()
        assert not ProductResult.objects.exists()
    page = client.get(reverse("runs:run", args=[failed.pk])).content.decode()
    assert "fehlgeschlagen: CALC_RUNNING" in page
    assert "Gerade läuft eine Berechnung" in page


def test_the_start_is_refused_before_the_setup_is_complete(
    client: Client, world: StahlRequest
) -> None:
    answer = client.post(reverse("runs:start", args=[product_id(world)]))
    assert answer.status_code == 409
    assert "Einrichtung unvollständig" in answer.content.decode()


def test_a_supplier_does_not_reach_the_run_area(client: Client, world: StahlRequest) -> None:
    """The operator area answers 404 to a supplier (accounts.middleware AREAS), as everywhere."""
    activate_seed(world)
    approved_rohling(world)
    run_id = start(client, world)
    supplier = Client()
    log_in(supplier, User.objects.get(pk=world.supplier.user_id))
    assert supplier.post(reverse("runs:start", args=[product_id(world)])).status_code == 404
    assert supplier.get(reverse("runs:run", args=[run_id])).status_code == 404
    with acting_as(world.admin):
        assert Run.objects.count() == 1


def test_an_unknown_run_is_not_found(client: Client, world: StahlRequest) -> None:
    assert client.get(reverse("runs:run", args=[uuid.uuid4()])).status_code == 404


def test_the_page_names_product_codes_positions_and_unusable_datasets() -> None:
    result = ProductResult(
        main_codes=["NC_ADD_PERIOD"],
        metrics={
            "positions": [
                {
                    "path": [10],
                    "part_id": "T-ROHLING-ST",
                    "main": "EST_DS_UNUSABLE",
                    "unusable": [
                        {
                            "code": "DS_UNUSABLE",
                            "dataset_id": "d1",
                            "line_no": None,
                            "reasons": [
                                {"code": "DS_LINE_NO_FACTOR", "dataset_id": "d1", "line_no": 2}
                            ],
                        }
                    ],
                },
                {"path": [20, 10], "part_id": "T-X", "main": "NC_QTY_UNDERFLOW", "unusable": []},
            ]
        },
    )
    assert reasons(result) == (
        "NC_ADD_PERIOD",
        "Position 10 (T-ROHLING-ST), Datensatz d1 nicht nutzbar: DS_LINE_NO_FACTOR",
        "Position 20.10 (T-X): NC_QTY_UNDERFLOW",
    )
