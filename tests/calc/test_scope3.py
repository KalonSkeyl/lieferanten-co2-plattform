"""Scope 3 category 1 of 05 9 (R8, R8-L, R8-N, R12-gS, R15-B)."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

from co2platform.calc.codes import Code
from co2platform.calc.scope3 import calculate_scope3
from co2platform.calc.types import GwpBasis, RunFailure, Scope3RunInput
from tests.calc.builders import FACTORS, PROBAS, params
from tests.calc.runs import never
from tests.calc.scope3_cases import BUY8, DATA8, SCOPE3_CASES, scope3

D = Decimal


def test_r8_report_values() -> None:
    r = SCOPE3_CASES["R8"]()
    # 05 14 R8: 1200 x 12 + 3000 x 9.5 + 8000 x 5.8 = 14400 + 28500 + 46400
    assert [(pp.part_id, p.emissions) for pp, p in r.rows] == [
        ("T-ROHLING-ST", D(14400)),
        ("T-WELLE", D(28500)),
        ("T-LDECKEL", D(46400)),
    ]
    assert (r.emissions_kg, r.sd_share, r.est_share) == (D(89300), D("48.0403"), D("51.9597"))
    assert (r.share_pcf, r.share_site, r.share_inputs) == (D("16.1254"), D("3.6954"), D("28.2195"))
    assert (r.pds, r.pds_sites, r.dqr) == (
        D("9.6753"),
        D("13.3707"),
        (D("3.3225"), D("1.6450"), D("4.8522")),
    )
    assert (r.data_years, r.older_data_share, r.subset_complete) == (
        (2020, 2025),
        D("80.1792"),
        True,
    )
    # 05 9.3: warning counts sorted by code
    assert r.warning_counts == (
        (Code.W_BELOW_MATERIAL_AVERAGE, 1),
        (Code.W_GWP_UNKNOWN, 2),
        (Code.W_NO_ENERGY_UPSTREAM, 1),
    )


def test_r8_top_suppliers() -> None:
    r = SCOPE3_CASES["R8"]()
    # 05 14 R8: V_total 110000, S-A 54000 = 49.0909 %, cum S-B 81.8182 %, S-C without data
    assert [(s.supplier_id, s.share, s.cum, s.data_status) for s in r.suppliers] == [
        ("S-A", D("49.0909"), D("49.0909"), "complete"),
        ("S-B", D("32.7273"), D("81.8182"), "complete"),
        ("S-C", D("18.1818"), D("100.0000"), "none"),
    ]
    assert (r.value_total, r.value_share_supplier_data, r.procurement_coverage) == (
        D(110000),
        D("81.8182"),
        D("55.0000"),
    )
    assert (r.top_n_value_share, r.top_n_complete, r.unranked) == (D("100.0000"), 2, ())


def test_r8l_r8n_and_r12gs() -> None:
    empty = SCOPE3_CASES["R8-L"]()
    # 05 14 R8-L: P_B empty -> K_S3_ZERO, subset_complete undefined
    assert (empty.undefined, empty.subset_complete, empty.sd_share) == (
        (Code.K_S3_ZERO,),
        None,
        None,
    )
    lost = SCOPE3_CASES["R8-N"]()
    # 05 14 R8-N: T-NA, T-NB without weight; coverage 3 of 5 parts, 110000 of 115000 EUR
    assert (lost.subset_coverage_parts, lost.subset_coverage_value) == (D("60.0000"), D("95.6522"))
    assert lost.uncaptured_by_code == ((Code.NC_NO_WEIGHT, 2, D(5000)),)
    ranked = SCOPE3_CASES["R12-gS"]()
    # 05 14 R12-gS: Scope 3 keeps |B - Y| order; tie 1, later data year DS-1203 wins
    assert ranked.rows[0][1].dataset == ("DS-1203", 1)
    assert ranked.emissions_kg == D(6)


def test_r15b_double_counted_amount_and_invalid_total() -> None:
    r = SCOPE3_CASES["R15-B"]()
    # 05 14 R15-B: T-BLECH15 100 x 4 kg x 1.65 = 660 counted twice, not subtracted
    assert (r.emissions_kg, r.customer_supplied_double_kg) == (D(1485), D(660))
    assert scope3(DATA8, BUY8).procurement_coverage is None
    inputs = Scope3RunInput(purchases=(), procurement_total_eur=D(1), master=DATA8)
    rows = scope3(DATA8, BUY8, "200000").rows
    low = replace(inputs, purchases=tuple(pp for pp, _ in rows))
    result = calculate_scope3(low, params(), budget_exceeded=never)
    # 05 2.14: procurement_total_eur >= V_total, else RUN_INVALID_INPUT
    assert isinstance(result, RunFailure) and result.code is Code.RUN_INVALID_INPUT


def test_i8_pds_below_pds_sites_in_every_scope3_case() -> None:
    for make in SCOPE3_CASES.values():
        r = make()
        if r.pds is not None and r.pds_sites is not None:
            assert r.pds <= r.pds_sites  # I-8 in the Scope 3 run


def test_unknown_factor_year_is_named_and_counts_as_older() -> None:
    alu = FACTORS["F-ALU-DE"]
    unknown = replace(alu, versions=(replace(alu.versions[0], reference_year=None),))
    data = replace(DATA8, factors=tuple(unknown if f is alu else f for f in FACTORS.values()))
    r = scope3(data, BUY8, "200000")
    # 05 9.3 (Z. 841): T-LDECKEL (AVERAGE aluminium 46400) has no y_i; min / max over the known
    # years stay 2020 / 2025 as in 05 14 R8, the unknown y_i is named
    assert (r.data_years, r.data_years_unknown) == ((2020, 2025), True)
    # 05 9.3 (Z. 842): unknown y_i counts as older, DIV_4(100 x (20790 + 4410 + 46400), 89300)
    # = Fraction(7160000, 89300) = 80.17917... -> 80.1792
    assert r.older_data_share == D("80.1792")


PROBAS_SOURCES = (  # 05 14 R8 and R8-N, row secondary_sources (format of builders.fv)
    (PROBAS, "Metall/Aluminium-DE-2020"),
    (PROBAS, "Metall/Kupfer-DE-primär-2020"),
    (PROBAS, "Metall/Stahl-Blech-DE-2020"),
)
R8_WARNINGS = (
    (Code.W_BELOW_MATERIAL_AVERAGE, 1),
    (Code.W_GWP_UNKNOWN, 2),
    (Code.W_NO_ENERGY_UPSTREAM, 1),
)


def test_r8_remaining_table_values() -> None:
    r = SCOPE3_CASES["R8"]()
    # 05 14 R8 (Z. 2124-2149), rows not covered by test_r8_report_values / test_r8_top_suppliers
    assert (r.subset_coverage_parts, r.subset_coverage_value, r.uncaptured_eur) == (
        D("100.0000"),
        D("100.0000"),
        D(0),
    )
    assert (r.secondary_sources, r.customer_supplied_double_kg, r.uncaptured_by_code) == (
        PROBAS_SOURCES,
        D(0),
        (),
    )
    assert (r.value_share_supplier_data_total, r.top_n_value_share_total) == (
        D("45.0000"),
        D("55.0000"),
    )
    assert [s.value_covered for s in r.suppliers] == [D("100.0000"), D("100.0000"), D("0.0000")]
    assert (r.uncaptured_parts, r.data_years_unknown) == ((), False)  # every y_i known (9.3)


def test_r8n_table() -> None:
    r = SCOPE3_CASES["R8-N"]()
    # 05 14 R8-N (Z. 2151-2177), table Größe, row by row
    assert [(pp.part_id, p.emissions, p.main) for pp, p in r.rows] == [
        ("T-ROHLING-ST", D(14400), Code.OK_SUPPLIER_PCF),
        ("T-WELLE", D(28500), Code.OK_SUPPLIER_HYBRID),
        ("T-LDECKEL", D(46400), Code.EST_NO_DATASET),
        ("T-NA", D(0), Code.NC_NO_WEIGHT),
        ("T-NB", D(0), Code.NC_NO_WEIGHT),
    ]
    assert (r.emissions_kg, r.sd_share, r.est_share) == (D(89300), D("48.0403"), D("51.9597"))
    assert (r.share_pcf, r.share_site, r.share_inputs) == (D("16.1254"), D("3.6954"), D("28.2195"))
    assert (r.subset_coverage_parts, r.subset_coverage_value) == (D("60.0000"), D("95.6522"))
    assert (r.subset_complete, r.uncaptured_eur, r.value_total) == (False, D(5000), D(115000))
    assert (r.procurement_coverage, r.secondary_sources) == (D("57.5000"), PROBAS_SOURCES)
    assert (r.data_years, r.older_data_share) == ((2020, 2025), D("80.1792"))
    assert (r.pds, r.pds_sites, r.dqr) == (
        D("9.6753"),
        D("13.3707"),
        (D("3.3225"), D("1.6450"), D("4.8522")),
    )
    assert (r.warning_counts, r.customer_supplied_double_kg) == (R8_WARNINGS, D(0))
    assert r.uncaptured_by_code == ((Code.NC_NO_WEIGHT, 2, D(5000)),)
    # internal part
    assert (r.value_share_supplier_data_total, r.top_n_value_share_total) == (
        D("45.0000"),
        D("57.5000"),
    )
    ranks = [(s.supplier_id, s.value_eur, s.share, s.cum, s.data_status) for s in r.suppliers]
    assert ranks == [
        ("S-A", D(54000), D("46.9565"), D("46.9565"), "complete"),
        ("S-B", D(36000), D("31.3043"), D("78.2609"), "complete"),
        ("S-C", D(20000), D("17.3913"), D("95.6522"), "none"),
        ("S-Z", D(5000), D("4.3478"), D("100.0000"), "none"),
    ]
    covered = [D("100.0000"), D("100.0000"), D("0.0000"), D("0.0000")]
    assert [s.value_covered for s in r.suppliers] == covered
    assert (r.unranked, r.uncaptured_parts) == (
        (),
        (("T-NA", Code.NC_NO_WEIGHT, D(3000)), ("T-NB", Code.NC_NO_WEIGHT, D(2000))),
    )
    assert (r.value_share_supplier_data, r.top_n_value_share, r.top_n_complete) == (
        D("78.2609"),
        D("100.0000"),
        2,
    )


def test_r8l_table() -> None:
    r = SCOPE3_CASES["R8-L"]()
    # 05 14 R8-L (Z. 2179-2187): P_B empty, K_S3_ZERO
    assert (r.rows, r.emissions_kg, r.value_total, r.undefined) == (
        (),
        D(0),
        D(0),
        (Code.K_S3_ZERO,),
    )
    undefined = (r.sd_share, r.est_share, r.pds, r.dqr, r.subset_coverage_parts)
    assert undefined == (None, None, None, None, None)
    assert (r.subset_coverage_value, r.subset_complete) == (None, None)
    assert (r.uncaptured_eur, r.procurement_coverage) == (D(0), D("0.0000"))
    assert (r.value_share_supplier_data, r.top_n_value_share) == (None, None)
    assert (r.top_n_complete, r.value_share_supplier_data_total, r.top_n_value_share_total) == (
        0,
        D("0.0000"),
        D("0.0000"),
    )


@pytest.mark.parametrize(
    ("name", "bases", "unknown"),
    [("R8", (GwpBasis.AR6,), "80.2"), ("R8-N", (GwpBasis.AR6,), "80.2"), ("R8-L", (), None)],
)
def test_gwp_figures_over_the_subset(
    name: str, bases: tuple[GwpBasis, ...], unknown: str | None
) -> None:
    r = SCOPE3_CASES[name]()
    # 05 9.3 (Z. 836) report: GWP bases with unknown share, 8.8 (Z. 769-771) over the subset.
    # AR6: DS-0801 (05 14 R8, Z. 2105) and the site block of DS-0101 (05 14 R3, Z. 1696);
    # unknown: steel 20790, copper 4410, aluminium 46400 (05 14 R3 item 8, Z. 1709);
    # DIV_1(100 x 71600, 89300) = Fraction(7160000, 89300) = 80.179... -> 80.2.
    # R8-N has the same calculable parts; R8-L: P_B empty, K_S3_ZERO (05 10.5)
    assert (r.ipcc_bases, r.gwp_unknown_share) == (bases, None if unknown is None else D(unknown))


def test_supplier_parts_with_and_without_supplier_data() -> None:
    r = SCOPE3_CASES["R8-N"]()
    # 05 9.2 (Z. 829): parts_total and parts_supplier_data (origin supplier_*) per supplier in P_B;
    # 05 14 R8-N: S-A T-ROHLING-ST OK_SUPPLIER_PCF, S-B T-WELLE OK_SUPPLIER_HYBRID,
    # S-C T-LDECKEL EST_NO_DATASET, S-Z T-NA and T-NB NC_NO_WEIGHT
    assert [(s.supplier_id, s.parts_total, s.parts_supplier_data) for s in r.suppliers] == [
        ("S-A", 1, 1),
        ("S-B", 1, 1),
        ("S-C", 1, 0),
        ("S-Z", 2, 0),
    ]
