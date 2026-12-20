"""Product runs of 05 14 (I-17): status, PCF and main codes per case, golden indicators."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from co2platform.calc.codes import Code
from co2platform.calc.engine import calculate_product
from co2platform.calc.indicators import shown_hotspots
from co2platform.calc.types import AdditionalKind, Indicators, ProductResult, RunFailure, Status
from tests.calc.builders import (
    DS0001,
    FACTORS,
    LS,
    MT,
    PARTS4,
    REF,
    ROOT4,
    bom,
    manual,
    master,
    params,
    product,
    with_rows,
)
from tests.calc.cases import DATA4, Z_OWN, r4, r12
from tests.calc.golden_indicators import GOLDEN_INDICATORS
from tests.calc.runs import outcome, product_case, run

SHORT = {"PCF": Code.OK_SUPPLIER_PCF, "HYB": Code.OK_SUPPLIER_HYBRID, "AVG": Code.EST_NO_DATASET}
STATUS = {"C": Status.COMPLETE, "I": Status.INCOMPLETE}
D = Decimal


def figures(name: str) -> tuple[ProductResult, Indicators]:
    result = product_case(name)
    assert result.indicators is not None
    return result, result.indicators


@pytest.mark.parametrize(
    ("name", "status", "pcf", "mains"),
    [
        ("R1", "C", "40.000000", "AVG AVG"),  # 05 14 R1: 10 x 2.0 + 2 x 10
        ("R1-F", "I", "20.000000", "NC_NO_FACTOR AVG"),  # 05 14 R1-F
        ("R1-U", "I", "40.000000", "AVG AVG NC_PART_UNKNOWN"),  # 05 14 R1-U
        ("R2", "C", "32.000000", "PCF AVG"),  # 05 14 R2: 10 x 1.2 + 20
        ("R2-R 08-31", "C", "32.500000", "PCF AVG"),  # 05 14 R2-R cutoff 1: v2 10 x 1.25
        ("R2-R 09-15", "C", "40.000000", "EST_DS_REVOKED AVG"),  # 05 14 R2-R cutoff 2
        ("R2-R 12-11", "C", "32.000000", "PCF AVG"),  # 05 14 R2-R cutoff 3: v3
        ("R2-W1", "C", "40.000000", "EST_DS_REVOKED AVG"),  # 05 14 R2-W
        ("R2-W2", "C", "32.000000", "PCF AVG"),  # 05 14 R2-W
        ("R2-W3", "C", "40.000000", "EST_DS_REVOKED AVG"),  # 05 14 R2-W
        ("R2-Q", "C", "40.000000", "EST_DS_REVOKED AVG"),  # 05 14 R2-Q
        ("R2-Q +1us", "C", "40.000000", "EST_DS_REVOKED AVG"),  # 05 14 R2-Q
        ("R2-Q -1us", "C", "32.000000", "PCF AVG"),  # 05 14 R2-Q
        ("R2-S", "C", "40.000000", "EST_DS_OTHER_SUPPLIER AVG"),  # 05 14 R2-S
        ("R2-C", "C", "32.000000", "PCF AVG"),  # 05 14 R2-C
        ("R2-A", "C", "32.000000", "PCF EST_DS_NOT_APPROVED"),  # 05 14 R2-A
        ("R2-E", "C", "35.000000", "PCF AVG"),  # 05 14 R2-E: 32 + 3.0
        ("R2-H", "C", "37.000000", "PCF HYB"),  # 05 I-7: 12 + 2.5 x 10
        ("R3", "C", "28.000000", "HYB AVG"),  # 05 14 R3: 19 + 5.8 + 3.2
        ("R3-L", "C", "30.400000", "HYB AVG"),  # 05 14 R3-L: 21.4 + 5.8 + 3.2
        ("R3-Y", "C", "28.000000", "HYB AVG"),  # 05 14 R3-Y
        ("R3-N", "C", "28.000000", "HYB AVG"),  # 05 14 R3-N
        ("R3-N 10-31", "C", "28.000000", "HYB AVG"),  # 05 14 R3-N
        ("R3-E", "C", "27.860000", "HYB AVG"),  # 05 14 R3-E: DS-0099 18.86
        ("R3-M", "C", "28.000000", "HYB AVG"),  # 05 Code table: R3-M
        ("R4", "C", "16.906250", "AVG PCF AVG AVG AVG AVG PCF"),  # 05 14 R4
        ("R4-W", "C", "8.453125", "AVG PCF AVG AVG AVG AVG PCF"),  # 05 14 R4-W
        ("R4-L", "I", "14.936250", "AVG PCF NC_ASSEMBLY_EMPTY AVG AVG PCF"),  # 05 14 R4-L
        ("R5", "I", "7.800000", "NC_NO_WEIGHT NC_NO_FACTOR EST_DS_EXPIRED HYB"),  # 05 14 R5
        ("R5-M", "I", "7.800000", "NC_NO_WEIGHT NC_NO_FACTOR EST_DS_EXPIRED HYB"),  # 05 14 R5-M
        ("R7", "C", "3.000003", "EST_NO_SUPPLIER EST_NO_SUPPLIER PCF"),  # 05 14 R7
        ("R7-U", "I", "0.000000", "NC_QTY_UNDERFLOW"),  # 05 14 R7-U
        ("R7-D", "C", "1000.000000", "EST_NO_SUPPLIER"),  # 05 14 R7-D
        ("R7-P", "C", "0.000001", "EST_NO_SUPPLIER"),  # 05 14 R7-P
        ("R10", "C", "2.188000", "HYB"),  # 05 14 R10: 1.35 + 0.103 + 0.735
        ("R10-G", "C", "1.960000", "EST_DS_UNUSABLE"),  # 05 14 R10-G: 0.4 x 4.9
        ("R10-F", "C", "1.960000", "EST_DS_UNUSABLE"),  # 05 14 R10-F
        ("R10-S", "C", "2.258000", "HYB"),  # 05 14 R10-S: 2.188 + 0.05 + 0.02
        ("R12", "C", "6.000000", "PCF"),  # 05 14 R12
        ("R12 2029", "C", "6.000000", "PCF"),  # 05 14 R12
        ("R12-b", "C", "4.950000", "EST_DS_EXPIRED"),  # 05 14 R12-b: 3 x 1.65
        ("R12-c", "C", "6.000000", "PCF"),  # 05 14 R12-c
        ("R12-c open", "C", "4.950000", "EST_DS_PERIOD_OPEN"),  # 05 14 R12-c
        ("R12-d", "C", "4.950000", "EST_DS_YEAR_AFTER_B"),  # 05 14 R12-d
        ("R12-e1", "C", "4.950000", "EST_DS_PERIOD_OPEN"),  # 05 14 R12-e
        ("R12-e2", "C", "6.000000", "PCF"),  # 05 14 R12-e
        ("R12-g", "C", "5.000000", "PCF"),  # 05 14 R12-g: DS-1204 first
        ("R14", "C", "4.790000", "HYB"),  # 05 14 R14: 0.3 + 0.2 + 2.6 x 1.65
        ("R14-K", "C", "3.300000", "PCF"),  # 05 14 R14-K: 3 kg x 1.1
        ("R14-I", "C", "4.950000", "EST_DS_UNUSABLE"),  # 05 14 R14-I
        ("R15-U", "C", "14.850000", "EST_DS_UNUSABLE AVG"),  # 05 14 R15-U: 8.25 + 6.6
        ("R15-AU", "C", "14.850000", "EST_DS_UNUSABLE AVG"),  # 05 14 R15-AU
        ("R15-S", "C", "14.850000", "EST_DS_OTHER_SUPPLIER AVG"),  # 05 14 R15-S
        ("R16", "C", "2.150000", "HYB"),  # 05 14 R16: 0.2 + 0.3 + 1.0 x 1.65
        ("R16-D", "C", "2.400000", "AVG"),  # 05 14 R16-D: factor with processing 2.40
    ],
)
def test_reference_case(name: str, status: str, pcf: str, mains: str) -> None:
    result, ind = figures(name)
    assert result.status is STATUS[status]
    assert str(ind.pcf) == pcf
    assert [p.main for p in result.positions] == [SHORT.get(m) or Code(m) for m in mains.split()]


@pytest.mark.parametrize("name", sorted(GOLDEN_INDICATORS))
def test_indicators_match_the_tables_of_05_14(name: str) -> None:
    _, ind = figures(name)
    got = [ind.compare_value, ind.site_value, ind.delta, ind.delta_rel]
    got += [ind.sd_share, ind.pds, ind.pds_sites]
    # V, F, delta, delta_rel, SD_share, PDS, PDS_sites; "-" is `undefiniert` in 05 14
    assert got == [None if w == "-" else D(w) for w in GOLDEN_INDICATORS[name]]


def test_r1_indicators() -> None:
    _, ind = figures("R1")
    # 05 14 R1: EST 100, DQR (10 kg x (3,4,1) + 2 kg x (3,4,1)), mass 12, V 40, Delta 0
    assert (ind.est_share, ind.dqr, ind.coverage_positions) == (
        D("100.0000"),
        (D("3.0000"), D("4.0000"), D("1.0000")),
        D("100.0000"),
    )
    assert (ind.product_mass, ind.compare_value, ind.delta) == (D("12.000000000"), D(40), D(0))
    # 05 14 R1: tie 50/50, key order puts T-DECKEL-AL first
    assert [(g.key, g.share) for g in ind.hotspots.part] == [
        ("T-DECKEL-AL", D("50.0000")),
        ("T-ROHLING-ST", D("50.0000")),
    ]


def test_r2_indicators() -> None:
    result, ind = figures("R2")
    # 05 14 R2: SD = 12/32, PDS = 12 x 60 / 32, DQR = (12 x (2,2,1) + 20 x (3,4,1)) / 32
    assert (ind.sd_share, ind.est_share, ind.pds, ind.pds_sites) == (
        D("37.5000"),
        D("62.5000"),
        D("22.5000"),
        D("22.5000"),
    )
    assert ind.dqr == (D("2.6250"), D("3.2500"), D("1.0000"))
    # 05 14 R2: V 40, Delta = 32 - 0 - 40, Delta_rel = DIV_4(-800, 40)
    assert (ind.compare_value, ind.delta, ind.delta_rel, ind.delta_pcf) == (
        D(40),
        D(-8),
        D("-20.0000"),
        D(-8),
    )
    assert result.positions[0].material_average == D(20)  # 05 14 R2: AM = 10 x 2.0
    assert Code.W_BELOW_MATERIAL_AVERAGE in result.positions[0].codes
    assert [(g.key, g.share, g.boundaries) for g in ind.hotspots.position] == [
        ("20", D("62.5000"), "M"),
        ("10", D("37.5000"), "C"),
    ]


def test_r2e_own_manufacturing() -> None:
    _, ind = figures("R2-E")
    # 05 14 R2-E: PCF 35, SD 12/35, PDS 720/35, EST 20/35, V 40 + 3, Delta_rel -800/43
    assert (ind.sd_share, ind.pds, ind.est_share, ind.add_share) == (
        D("34.2857"),
        D("20.5714"),
        D("57.1429"),
        D("8.5714"),
    )
    assert (ind.compare_value, ind.delta, ind.delta_rel) == (D(43), D(-8), D("-18.6047"))
    assert ind.label == "PCF (Kaufteile teilweise nur Materialherstellung)"


def test_r3_indicators() -> None:
    result, ind = figures("R3")
    # 05 14 R3: S1 1.6, S2_MARKET 0.6, steel 8.4 kg x 1.65 = 13.86, copper 0.6 x 4.9 = 2.94
    assert [(c.kind.value, c.emissions) for c in result.positions[0].components] == [
        ("S1", D("1.6")),
        ("S2_MARKET", D("0.6")),
        ("MATERIAL", D("13.86")),
        ("MATERIAL", D("2.94")),
    ]
    assert (ind.pds, ind.pds_sites, ind.sd_share) == (D("0.0000"), D("7.8571"), D("67.8571"))
    assert (ind.share_pcf, ind.share_site, ind.share_inputs) == (
        D("0.0000"),
        D("7.8571"),
        D("60.0000"),
    )
    assert (ind.est_share, ind.add_share, ind.gwp_unknown_share) == (
        D("20.7143"),
        D("11.4286"),
        D("80.7"),
    )
    assert ind.dqr == (D("3.2286"), D("1.4571"), D("4.6857"))
    # 05 14 R3: V = A 2 x 4 x 1.65 + 5.8 + 3.2 = 22.2, F 2.2, Delta 3.6, Delta_rel 360/22.2
    assert (ind.compare_value, ind.site_value, ind.delta, ind.delta_rel) == (
        D("22.2"),
        D("2.2"),
        D("3.6"),
        D("16.2162"),
    )
    assert ind.product_mass == D("8.500000000")
    assert [g.key for g in ind.hotspots.material] == [
        "steel_unalloyed",
        "aluminium_primary",
        "ADD:Z-FERT",
        "copper_primary",
        "SUPPLIER_SITE",
    ]


def test_r3l_and_r3n_site_values() -> None:
    _, low = figures("R3-L")
    # 05 14 R3-L: S2_LOCATION 2 x 1.5 = 3.0 with grid grade 5, F = 1.6 + 3.0
    assert (low.sd_share, low.share_site, low.est_share, low.pds_sites) == (
        D("70.3947"),
        D("15.1316"),
        D("19.0789"),
        D("5.2632"),
    )
    assert (low.dqr, low.site_value) == ((D("3.2105"), D("1.8158"), D("4.3947")), D("4.6"))
    # 05 14 R3-N: evidence rejected on 2026-11-01 -> PDS_sites 0, before that 7.8571
    assert figures("R3-N")[1].pds_sites == D("0.0000")
    assert figures("R3-N 10-31")[1].pds_sites == D("7.8571")


def test_r4_rest_row_and_r7u_undefined() -> None:
    _, ind = figures("R4")
    rows = shown_hotspots(ind.hotspots.position, ind.pcf, 5)
    # 05 14 R4 item 6: REST = 16.90625 - 16.50025, share DIV_4(40.6, 16.90625)
    assert (rows[-1].key, rows[-1].emissions, rows[-1].share, rows[-1].cum) == (
        "REST",
        D("0.406000"),
        D("2.4015"),
        D("100.0000"),
    )
    _, empty = figures("R7-U")
    # 05 10.5, 05 14 R7-U: PCF 0, V 0, no known mass
    assert empty.undefined == (Code.K_PCF_ZERO, Code.K_COMPARE_ZERO, Code.K_COVERAGE_NO_MASS)
    assert (empty.sd_share, empty.dqr, empty.delta_rel, empty.coverage_mass) == (
        None,
        None,
        None,
        None,
    )


def test_additional_components_follow_the_validity_rule() -> None:
    adds = (
        manual("Z-A", "1", 2020),
        manual("Z-P", "1", 2026),
        manual("Z-Y", "1", 2026, kind=AdditionalKind.PACKAGING, end=date(2026, 9, 30)),
    )
    result = run(r12(DS0001, adds=adds))
    # 05 10.3 analogous to R9-A, R9-P, R9-Y with manual components
    assert result.failed_additional == (
        ("Z-A", Code.NC_ADD_EXPIRED),
        ("Z-P", Code.NC_ADD_PERIOD_OPEN),
        ("Z-Y", Code.NC_ADD_YEAR_AFTER_B),
    )
    assert result.status is Status.INCOMPLETE


@pytest.mark.parametrize(
    ("reads", "checkpoint"),
    [((False, True), "nach Position 10"), ((False, False, False, False), None)],
)
def test_budget_checkpoints(reads: tuple[bool, ...], checkpoint: str | None) -> None:
    answers = iter(reads)

    def budget() -> bool:
        return next(answers)

    result = calculate_product(r12(DS0001), params(), budget_exceeded=budget)
    # 05 14 R2-T: 400 s > 300 s after position 10; R2-T0: exactly 300 s is no abort
    if checkpoint is None:
        assert isinstance(result, ProductResult) and result.status is Status.COMPLETE
    else:
        assert isinstance(result, RunFailure)
        assert (result.code, result.checkpoint) == (Code.RUN_TIMEOUT, checkpoint)


def test_bom_results_reach_the_product_result() -> None:
    mt, ls = with_rows(MT, (30, "BG-LS", "1", "H87")), with_rows(LS, (30, "BG-MT", "1", "H87"))
    cycle = run(r4(mt=mt, ls=ls))
    # 05 14 R4-Z: status not calculable, no indicators
    assert (cycle.status, cycle.abort_code, cycle.abort_path, cycle.indicators) == (
        Status.NOT_CALCULABLE,
        Code.BOM_CYCLE,
        "10/30/30",
        None,
    )
    big = bom("PG-4711", "1", (10, "T-ROHLING-ST", "1000001", "H87"))
    invalid = outcome(r12(boms=(big,)))  # 05 11.7: quantity <= 1 000 000
    assert isinstance(invalid, RunFailure) and invalid.code is Code.RUN_INVALID_INPUT
    # R4-06: a purchased part that owns a BOM is marked by its bom_id alone
    granulate = replace(PARTS4[-1], bom_id="BG-GRANULAT")
    data = replace(DATA4, parts=(*PARTS4[:-1], granulate))
    result = run(product("P-200", (ROOT4, MT, LS), data))
    assert Code.W_PURCHASED_WITH_BOM in result.positions[5].codes  # 05 10.1
    plain = run(product("P-200", (ROOT4, MT, LS), DATA4))
    assert Code.W_PURCHASED_WITH_BOM not in plain.positions[5].codes  # 05 10.1: no BOM, no code


def test_run_failures() -> None:
    missing = outcome(replace(r12(), master=master(None, ())))
    assert isinstance(missing, RunFailure) and missing.code is Code.RUN_FACTOR_SET_MISSING
    draft = outcome(replace(r12(), master=master(replace(REF, published=False), ())))
    assert isinstance(draft, RunFailure) and draft.code is Code.RUN_FACTOR_SET_MISSING
    invalid = outcome(r12(), params(hotspot_n=0))  # 05 Code table: R1 with hotspot_n = 0
    assert isinstance(invalid, RunFailure) and invalid.code is Code.RUN_INVALID_INPUT


def test_secondary_sources_and_label() -> None:
    _, ind = figures("R2-E")
    # 05 8.2: factor source of position 20 and the manual secondary source of Z-OWN
    assert ind.secondary_sources == (Z_OWN.source, ("Referenz-Faktorsatz Exposé", "1"))
    _, r4_ind = figures("R4")
    assert r4_ind.dqr_unrated_share == D("2.9575")  # 05 14 R4: 0.5 / 16.90625 (DS-0201)


def test_factor_without_factor_year_is_temporal_5() -> None:
    steel = FACTORS["F-REF-STEEL"]
    unknown = replace(steel, versions=(replace(steel.versions[0], reference_year=None),))
    result = run(r12(factors=tuple(unknown if f is steel else f for f in FACTORS.values())))
    dqr = result.positions[0].components[0].dqr
    # 05 14 R1 (Z. 1272): AVERAGE steel_unalloyed (3, 4, 1); 05 2.9 (Z. 241): factor_year
    # missing = unknown, temporal 5
    assert (dqr.technological, dqr.geographical, dqr.temporal) == (3, 4, 5)


def test_r10s_fixed_source_of_site_values() -> None:
    _, ind = figures("R10-S")
    # 05 14 R10-S item 2 (Z. 2682), 05 8.2 (d): site values without grid_factor_source and an
    # S2_LOCATION component with E_i > 0 give the fixed entry with the data year as version
    fixed = ("Supplier-reported site values (grid factor source not reported)", "2025")
    assert fixed in ind.secondary_sources
