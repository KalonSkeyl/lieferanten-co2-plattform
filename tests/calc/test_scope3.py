"""Scope 3 category 1 of 05 9 (R8, R8-L, R8-N, R12-gS, R15-B)."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from co2platform.calc.codes import Code
from co2platform.calc.scope3 import calculate_scope3
from co2platform.calc.types import RunFailure, Scope3RunInput
from tests.calc.builders import params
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
