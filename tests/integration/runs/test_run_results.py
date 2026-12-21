"""Positions and hotspots of a product run (05 12.1 Nr. 3 and 4, 6.5, 8.7; Plan P09b D2): one row
per position with method, value, comparison values and codes, the whole hotspot list per
dimension; the values computed here by hand, the replay gives the same rows (I-18)."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from django.db.models import Sum
from django.template.loader import render_to_string
from django.test import Client
from django.urls import reverse

from co2platform.accounts.models import User
from co2platform.calc.types import ProductResult as CalcResult
from co2platform.erp.models import Part
from co2platform.platform.access import acting_as
from co2platform.runs.models import Hotspot, PositionResult, ProductResult, Scope3Result
from co2platform.runs.results import PRODUCT_DIMENSIONS, position_values
from co2platform.runs.selectors import (
    Comparison,
    comparison_rows,
    hotspot_groups,
    hotspot_tables,
    reasons,
    result_page,
    scope3_page,
)
from co2platform.runs.services import replay, start_run
from co2platform.suppliers.entry import save_site_year
from co2platform.suppliers.models import DatasetVersion
from tests.builders import SITE_2025, StahlRequest, log_in, stahl_request
from tests.integration.runs.test_inputs import activate_seed, approved_rohling
from tests.integration.runs.test_run_events import exact, product_id
from tests.integration.runs.test_run_pages import blank_page

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def world() -> StahlRequest:
    found = stahl_request()
    save_site_year(found.supplier, found.request_id, {**SITE_2025, "lock_version": "0"})
    return found


def stored_positions(world: StahlRequest, run_id: uuid.UUID) -> list[PositionResult]:
    with acting_as(world.admin):
        return list(
            PositionResult.objects.filter(run_id=run_id).select_related("part").order_by("seq")
        )


def hotspots(world: StahlRequest, run_id: uuid.UUID, dimension: str) -> list[tuple[Any, ...]]:
    with acting_as(world.admin):
        return list(
            Hotspot.objects.filter(run_id=run_id, dimension=dimension)
            .order_by("rank")
            .values_list("group_key", "e", "share", "cum", "pareto80", "boundary")
        )


def test_a_product_run_stores_its_positions_with_method_value_and_comparison(
    world: StahlRequest,
) -> None:
    """PG-4711 per piece (seed factors steel 1.65, aluminium 11.6): T-ROHLING-ST hybrid with site
    values 5 + 3 (10 of 1 000 000 kg output) and 10 kg steel, 16.5; its average 10 kg x 1.65.
    T-DECKEL-AL 2 kg x 11.6 and T-WELLE-ST 4 kg x 1.65 as averages."""
    activate_seed(world)
    version_id = approved_rohling(world)
    run_id = start_run(world.admin, product_id(world))
    rows = stored_positions(world, run_id)
    assert [(r.seq, r.path, r.part.part_no) for r in rows] == [
        (1, "10", "T-ROHLING-ST"),
        (2, "20", "T-DECKEL-AL"),
        (3, "30", "T-WELLE-ST"),
    ]
    assert [(r.data_origin, r.e_k, r.f_k, r.a_k, r.v_k) for r in rows] == [
        ("supplier_hybrid", Decimal("24.5"), Decimal(8), Decimal("16.5"), Decimal("16.5")),
        ("secondary_average", Decimal("23.2"), Decimal(0), Decimal("23.2"), Decimal("23.2")),
        ("secondary_average", Decimal("6.6"), Decimal(0), Decimal("6.6"), Decimal("6.6")),
    ]
    rohling, deckel, _ = rows
    with acting_as(world.admin):
        version = DatasetVersion.objects.get(pk=version_id)
        result = ProductResult.objects.get(run_id=run_id)
        total = PositionResult.objects.filter(run_id=run_id).aggregate(e=Sum("e_k"))["e"]
    assert (rohling.dataset_version_id, rohling.site_year_version_id) == (
        version_id,
        version.site_year_version_id,
    )
    assert (rohling.boundary, rohling.main_code, rohling.part_version, rohling.unit) == (
        "material_plus_supplier_site",
        "OK_SUPPLIER_HYBRID",
        1,
        "H87",
    )
    assert (deckel.main_code, deckel.dataset_version_id, deckel.w_p) == (
        "EST_NO_DATASET",
        None,
        Decimal(2),
    )
    assert total == result.pcf == Decimal("54.3")
    assert "positions" not in result.metrics
    # 05 6.5: P - F - V = 54.3 - 8 - (16.5 + 23.2 + 6.6) = 0, the hybrid uses the steel factor.
    assert (result.metrics["compare_value"], result.metrics["delta"]) == ("46.300000", "0.000000")


def test_a_product_run_stores_the_whole_hotspot_list_of_every_dimension(
    world: StahlRequest,
) -> None:
    """05 8.7 by hand: shares DIV_4(100 x E_g, 54.3); pareto80 up to the first cum >= 80."""
    activate_seed(world)
    approved_rohling(world)
    run_id = start_run(world.admin, product_id(world))
    assert hotspots(world, run_id, "position") == [
        ("10", Decimal("24.5"), Decimal("45.1197"), Decimal("45.1197"), True, "S"),
        ("20", Decimal("23.2"), Decimal("42.7256"), Decimal("87.8453"), True, "M"),
        ("30", Decimal("6.6"), Decimal("12.1547"), Decimal(100), False, "M"),
    ]
    assert [row[0] for row in hotspots(world, run_id, "part")] == [
        "T-ROHLING-ST",
        "T-DECKEL-AL",
        "T-WELLE-ST",
    ]
    assert hotspots(world, run_id, "material") == [
        ("aluminium_primary", Decimal("23.2"), Decimal("42.7256"), Decimal("42.7256"), True, "M"),
        ("steel_unalloyed", Decimal("23.1"), Decimal("42.5414"), Decimal("85.2670"), True, "S+M"),
        ("SUPPLIER_SITE", Decimal(8), Decimal("14.7330"), Decimal(100), False, "S"),
    ]
    supplier = [(key, e) for key, e, *_ in hotspots(world, run_id, "supplier")]
    assert [e for _, e in supplier] == [Decimal("31.1"), Decimal("23.2")]
    assert supplier[0][0] == str(world.supplier.org_id)


def test_the_replay_gives_the_stored_positions_again(world: StahlRequest) -> None:
    activate_seed(world)
    approved_rohling(world)
    run_id = start_run(world.admin, product_id(world))
    again = replay(world.admin, run_id)
    assert isinstance(again, CalcResult)
    fields = [*position_values(again.positions[0], None)]
    fields.remove("w_p")
    with acting_as(world.admin):
        stored = list(PositionResult.objects.filter(run_id=run_id).order_by("seq").values(*fields))
    replayed = [{k: position_values(p, None)[k] for k in fields} for p in again.positions]
    assert [exact(row) for row in stored] == [exact(row) for row in replayed]


def test_the_run_page_shows_shares_comparison_hotspots_and_positions(
    client: Client, world: StahlRequest
) -> None:
    """03 I.5 Nr. 2 to 6 with the values above: no primary data (site values and averages count
    0, 05 8.1), supplier data 100 x (8 + 16.5) / 54.3 = 45.1 %, V 46.30, F 8.00, delta 0.00."""
    activate_seed(world)
    approved_rohling(world)
    log_in(client, User.objects.get(pk=world.admin.user_id))
    run_id = start_run(world.admin, product_id(world))
    page = client.get(reverse("runs:run", args=[run_id])).content.decode()
    assert '<dd id="run-pds">0,0 %</dd>' in page
    assert "<dd>45,1 %</dd>" in page
    assert '<th scope="row">nur Durchschnittswerte (Materialgrenze)</th><td>46,30</td>' in page
    assert '<th scope="row">Differenz zum Durchschnittswert</th><td>0,00</td>' in page
    assert '<th scope="row">PCF</th><td>54,30</td>' in page
    assert "zwei Schätzungen desselben Produkts aus" in page
    assert "<caption>Hotspots nach Material</caption>" in page
    assert (
        '<th scope="row">aluminium_primary</th><td>23,20</td><td>42,7 %</td><td>42,7 %</td>'
        "<td>ja</td><td>M</td>"
    ) in page
    assert '<th scope="row">T-ROHLING-ST</th><td>1,000 H87</td>' in page
    assert "<td>Lieferantenangaben</td><td>S</td><td>24,50</td><td>16,50</td>" in page


def test_the_reasons_of_a_new_run_come_from_its_position_rows() -> None:
    result = ProductResult(main_codes=[], metrics={})
    rows = [
        PositionResult(
            path="10",
            part=Part(part_no="T-ROHLING-ST"),
            data_origin="secondary_average",
            main_code="EST_DS_UNUSABLE",
            candidates=[
                {"dataset_id": "d0", "code": "REJ_EXPIRED"},
                {
                    "code": "DS_UNUSABLE",
                    "dataset_id": "d1",
                    "line_no": None,
                    "reasons": [{"code": "DS_LINE_NO_FACTOR", "dataset_id": "d1", "line_no": 2}],
                },
            ],
        ),
        PositionResult(
            path="20/10",
            part=Part(part_no="T-X"),
            data_origin="not_calculable",
            main_code="NC_QTY_UNDERFLOW",
        ),
    ]
    assert reasons(result, rows) == (
        "Position 10 (T-ROHLING-ST), Datensatz d1 nicht nutzbar: DS_LINE_NO_FACTOR",
        "Position 20/10 (T-X): NC_QTY_UNDERFLOW",
    )


def test_the_run_page_breaks_the_supplier_data_share_down_by_source(
    client: Client, world: StahlRequest
) -> None:
    """05 8.2 and 03 I.5 Nr. 3: SD_share 45.1 % = Lieferanten-PCF 0 + Lieferant Standort
    8 / 54.3 = 14.7 % + Einsatzstoffe 16.5 / 54.3 = 30.4 % (the steel of the hybrid position)."""
    activate_seed(world)
    approved_rohling(world)
    log_in(client, User.objects.get(pk=world.admin.user_id))
    run_id = start_run(world.admin, product_id(world))
    page = client.get(reverse("runs:run", args=[run_id])).content.decode()
    assert "<dt>Anteil Lieferantendaten (ohne Zeilen-Rückfälle)</dt><dd>45,1 %</dd>" in page
    assert "<dt>davon Lieferanten-PCF</dt><dd>0,0 %</dd>" in page
    assert (
        "<dt>davon Lieferant Standort (Scope 1, Scope 2, Energie-Vorkette)</dt><dd>14,7 %</dd>"
    ) in page
    assert "<dt>davon Einsatzstoffe aus Lieferanten-Mengen</dt><dd>30,4 %</dd>" in page


def test_the_whole_hotspot_list_of_a_dimension_is_readable_as_raw_values(
    world: StahlRequest,
) -> None:
    """P10 reads the stored list in rank order without display text (05 8.7)."""
    activate_seed(world)
    approved_rohling(world)
    run_id = start_run(world.admin, product_id(world))
    with acting_as(world.admin):
        groups = hotspot_groups(run_id, "material")
        nothing = hotspot_groups(run_id, "no-such-dimension")
    assert [(g.key, g.emissions, g.share, g.cum, g.pareto80, g.boundaries) for g in groups] == [
        ("aluminium_primary", Decimal("23.2"), Decimal("42.7256"), Decimal("42.7256"), True, "M"),
        ("steel_unalloyed", Decimal("23.1"), Decimal("42.5414"), Decimal("85.2670"), True, "S+M"),
        ("SUPPLIER_SITE", Decimal(8), Decimal("14.7330"), Decimal(100), False, "S"),
    ]
    assert nothing == ()


def test_a_run_of_p09a_has_no_hotspot_rows_and_the_page_shows_no_empty_tables() -> None:
    """Without stored rows the page says nothing about hotspots (not "no contributions")."""
    old = ProductResult(
        status="complete",
        pcf=Decimal("54.3"),
        est_share=None,
        main_codes=[],
        metrics={"positions": []},
    )
    page = result_page(blank_page(), old, (), ())
    assert (page.hotspots, page.positions) == ((), ())
    assert hotspot_tables((), Decimal("54.3"), 5, PRODUCT_DIMENSIONS, {}) == ()


def test_kg_values_have_a_decimal_comma_and_a_point_between_thousands() -> None:
    """05 11.5 and 03 GR-02: 123 097.00 is shown as 123.097,00, 1 234 567.891 as 1.234.567,89."""
    rows = dict(
        comparison_rows(
            Comparison(
                v=Decimal("103105"),
                f=Decimal(19200),
                p=Decimal("123097"),
                delta=Decimal(792),
                delta_pcf=Decimal(0),
                delta_hybrid=Decimal(792),
                delta_rel=Decimal("0.7681"),
            )
        )
    )
    assert rows["PCF"] == "123.097,00"
    assert rows["nur Durchschnittswerte (Materialgrenze)"] == "103.105,00"
    assert rows["Differenz zum Durchschnittswert"] == "792,00"
    page = result_page(
        blank_page(),
        ProductResult(
            status="complete",
            pcf=Decimal("1234567.891"),
            est_share=None,
            main_codes=[],
            metrics={},
        ),
    )
    assert page.pcf == "1.234.567,89"


def test_the_rest_row_of_a_hotspot_table_sums_up_the_groups_beyond_n() -> None:
    """05 8.7 display with n = 2: the two largest groups and "Übrige (2)" with the remaining
    15 + 5 = 20 of 100; the shown values add up to the total."""
    rows = [
        Hotspot(
            dimension="material",
            rank=rank,
            group_key=key,
            boundary="M",
            e=Decimal(e),
            share=Decimal(e),
            cum=Decimal(cum),
            pareto80=cum <= 80,
        )
        for rank, key, e, cum in (
            (1, "steel_unalloyed", 50, 50),
            (2, "aluminium_primary", 30, 80),
            (3, "copper_primary", 15, 95),
            (4, "zinc", 5, 100),
        )
    ]
    (table,) = hotspot_tables(rows, Decimal(100), 2, ("material",), {})
    assert [(r.key, r.value, r.share, r.cum, r.pareto80) for r in table.rows] == [
        ("steel_unalloyed", "50,00", "50,0 %", "50,0 %", "ja"),
        ("aluminium_primary", "30,00", "30,0 %", "80,0 %", "ja"),
        ("Übrige (2)", "20,00", "20,0 %", "100,0 %", "nein"),
    ]


def test_a_run_page_names_the_unchanged_confirmed_prefills_only_above_zero() -> None:
    """03 I.5 Nr. 3, 05 8.9: "{k} von {n} Einsatzzeilen ..." under the supplier data share of a
    product run and of a Scope 3 run; nothing at k = 0 (nor for a run without the counts)."""
    note = "2 von 5 Einsatzzeilen der Lieferantenangaben sind unverändert bestätigte Vorbelegungen"
    counts = {"input_lines_total": 5, "input_lines_prefill_unchanged": 2}
    product = ProductResult(status="complete", pcf=Decimal(10), main_codes=[], metrics={**counts})
    scope3 = Scope3Result(
        scope3_cat1_kg=Decimal(10),
        v_total_eur=Decimal(0),
        uncaptured_value_eur=Decimal(0),
        top_n_complete=0,
        report={**counts},
        internal={},
    )
    on_product = result_page(blank_page(), product)
    on_scope3 = scope3_page(blank_page(), scope3, (), (), (), hotspot_n=5, names={})
    assert note in render_to_string("runs/run.html", {"page": on_product})
    assert note in render_to_string("runs/run.html", {"page": on_scope3})
    zero = {"input_lines_total": 5, "input_lines_prefill_unchanged": 0}
    quiet_product = result_page(
        blank_page(),
        ProductResult(status="complete", pcf=Decimal(10), main_codes=[], metrics=zero),
    )
    quiet_scope3 = scope3_page(
        blank_page(),
        Scope3Result(
            scope3_cat1_kg=Decimal(10),
            v_total_eur=Decimal(0),
            uncaptured_value_eur=Decimal(0),
            top_n_complete=0,
            report=zero,
            internal={},
        ),
        (),
        (),
        (),
        hotspot_n=5,
        names={},
    )
    for page in (
        quiet_product,
        quiet_scope3,
        result_page(
            blank_page(),
            ProductResult(status="complete", pcf=Decimal(10), main_codes=[], metrics={}),
        ),
    ):
        assert "unverändert bestätigte Vorbelegungen" not in render_to_string(
            "runs/run.html", {"page": page}
        )
