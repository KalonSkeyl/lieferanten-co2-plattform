"""Invariants of 05 15 (T10-37): E over every case, M and T as metamorphic and property tests."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from co2platform.calc.indicators import shown_hotspots
from co2platform.calc.selection import validity
from co2platform.calc.types import (
    SITE_TYPES,
    AdditionalKind,
    Component,
    ComponentType,
    Origin,
    Position,
    ProductResult,
    Status,
)
from tests.calc.builders import DS0001, FACTORS, ROOT4, dataset, params, pcf_version, utc
from tests.calc.cases import PARTS12, PRODUCT_INPUTS, r4, r12
from tests.calc.runs import product_case, run

HUNDRED, ZERO, TOLERANCE = Decimal(100), Decimal(0), Decimal("0.0001")
FACTOR_KINDS = {ComponentType.MATERIAL, ComponentType.AVERAGE, ComponentType.COMPONENT}
SECONDARY_KINDS = {ComponentType.AVERAGE, ComponentType.MATERIAL, ComponentType.S2_LOCATION}


def is_secondary(comp: Component) -> bool:
    """Column "sekundär" of 05 8.1 for the component types that P04 builds."""
    return comp.kind in SECONDARY_KINDS or (comp.kind is ComponentType.COMPONENT and comp.fallback)


def calculable(result: ProductResult) -> list[Position]:
    return [p for p in result.positions if p.origin is not Origin.NOT_CALCULABLE]


@pytest.mark.parametrize("name", sorted(PRODUCT_INPUTS))
def test_e_invariants(name: str) -> None:
    result = product_case(name)
    ind = result.indicators
    assert ind is not None
    calc = calculable(result)
    comps = [c for p in calc for c in p.components]
    adds = sum((a.emissions for a in result.additional), ZERO)
    # I-1: sum of E_k plus additional components equals the PCF exactly
    assert sum((p.emissions for p in calc), ZERO) + adds == ind.pcf
    for p in calc:  # I-2: components sum to E_k, site components to F_k
        assert sum((c.emissions for c in p.components), ZERO) == p.emissions
        assert sum((c.emissions for c in p.components if c.kind in SITE_TYPES), ZERO) == (
            p.site_emissions
        )
    hot = ind.hotspots
    for dim in (hot.position, hot.part, hot.supplier, hot.material):
        assert sum((g.emissions for g in dim), ZERO) == ind.pcf  # I-3
        assert sum((g.emissions for g in shown_hotspots(dim, ind.pcf, 2)), ZERO) == ind.pcf
    shares = [
        ind.sd_share,
        ind.est_share,
        ind.add_share,
        ind.pds,
        ind.pds_sites,
        ind.coverage_positions,
        ind.coverage_mass,
        ind.gwp_unknown_share,
    ]
    assert all(ZERO <= s <= HUNDRED for s in shares if s is not None)  # I-4
    assert all(Decimal(1) <= g <= Decimal(5) for g in ind.dqr or ())
    if ind.sd_share is not None and ind.est_share is not None and ind.add_share is not None:
        assert abs(ind.sd_share + ind.est_share + ind.add_share - HUNDRED) <= TOLERANCE
        parts = (ind.share_pcf or ZERO) + (ind.share_site or ZERO) + (ind.share_inputs or ZERO)
        assert abs(parts - ind.sd_share) <= TOLERANCE
    assert min([ind.pcf, ind.compare_value, ind.site_value, *(c.emissions for c in comps)]) >= 0
    if ind.pds is not None and ind.pds_sites is not None:  # I-8
        assert ind.pds <= ind.pds_sites
    if not any(p.origin is not Origin.SECONDARY_AVERAGE for p in calc) and ind.pcf > 0:
        assert (ind.sd_share, ind.site_value, ind.delta) == (ZERO, ZERO, ZERO)  # I-9
    complete = len(calc) == len(result.positions) and not result.failed_additional
    assert (result.status is Status.COMPLETE) == complete  # I-11
    assert (ind.coverage_positions == HUNDRED) == (len(calc) == len(result.positions))


@pytest.mark.parametrize("name", sorted(PRODUCT_INPUTS))
def test_e_invariants_of_sources_and_codes(name: str) -> None:
    result = product_case(name)
    ind = result.indicators
    assert ind is not None
    p_run = params()
    for p in calculable(result):
        for c in p.components:  # I-13 and I-16
            assert c.factor is not None or p.dataset is not None
            if c.kind in FACTOR_KINDS and c.factor is not None:
                assert (c.factor.step == 4) == (c.dqr.geographical == 5)
        if p.dataset is not None and p.dataset_year is not None:  # I-14: no expired data
            assert p.dataset_year + 3 >= p_run.run_year
        if p.site is not None and p.dataset_year is not None:  # I-14: site year of the dataset
            assert p.site.data_year == p.dataset_year
        if p.origin is not Origin.SECONDARY_AVERAGE:  # I-28
            below = p.material_average is not None and p.emissions < p.material_average
            assert below == any(c.value == "W_BELOW_MATERIAL_AVERAGE" for c in p.codes)
    for a in result.additional:
        end = a.component.reference_period_end or utc(a.component.data_year, 12, 31).date()
        assert validity(a.component.data_year, end, p_run.run_year, p_run.cutoff_date) is None
    assert ind.delta_pcf + ind.delta_hybrid == ind.delta  # I-21
    assert (ind.pcf_estimated > 0) == ("teilweise nur Materialherstellung" in ind.label)  # I-24
    # I-25 (05 8.2): uses_secondary_factors <=> a component marked "sekundär = ja" (05 8.1) has
    # E_i > 0; manual additional components count if primary = false or own manufacturing
    by_component = any(
        is_secondary(c) and c.emissions > 0 for p in calculable(result) for c in p.components
    )
    by_additional = any(
        a.emissions > 0
        and (a.component.kind is AdditionalKind.OWN_MANUFACTURING or not a.component.primary)
        for a in result.additional
    )
    assert ind.uses_secondary_factors == (by_component or by_additional)
    est = ind.est_share or ZERO
    assert ZERO <= (ind.processing_gap_share or ZERO) <= est  # I-28
    assert ZERO <= (ind.processing_uncovered_share or ZERO) <= est


@given(st.integers(1, 1000), st.integers(0, 6))
def test_i6_more_quantity_never_lowers_the_pcf(extra: int, index: int) -> None:
    rows = list(ROOT4.positions)
    rows[index % 5] = replace(rows[index % 5], quantity=rows[index % 5].quantity + extra)
    before = run(r4()).indicators
    after = run(r4(root=replace(ROOT4, positions=tuple(rows)))).indicators
    assert before is not None and after is not None and after.pcf >= before.pcf


def test_i10_changing_one_purchased_part_changes_only_its_positions() -> None:
    heavier = (PARTS12[0], replace(PARTS12[1], kg_per_base_unit=Decimal(3)))
    base, changed = run(r12(DS0001)), run(r12(DS0001, parts=heavier))
    assert base.positions[0] == changed.positions[0]
    assert base.positions[1] != changed.positions[1]


@given(st.permutations(range(3)))
def test_i12_permutation_and_repetition_give_equal_results(order: list[int]) -> None:
    # 05 5.1 S4: (part, supplier, Y, variant) is unique, so the second dataset has Y 2024
    older = replace(
        DS0001, dataset_id="DS-0009", data_year=2024, versions=(pcf_version("1.3", pds="60"),)
    )
    datasets = (DS0001, older, replace(DS0001, dataset_id="DS-0010", part_id="T-DECKEL-AL"))
    shuffled = tuple(datasets[i] for i in order)
    first, again = run(r12(*datasets)), run(r12(*shuffled))
    assert first == again == run(r12(*datasets))


PRICES = st.decimals(min_value=Decimal("0.01"), max_value=Decimal(100), places=2)


@given(PRICES, PRICES)
def test_i7_supplier_pcf_never_lowers_the_supplier_share(steel: Decimal, lid: Decimal) -> None:
    first = replace(DS0001, versions=(pcf_version(str(steel), pds="60"),))
    second = dataset("DS-0002", "T-DECKEL-AL", "S-ALU", 2025, pcf_version(str(lid), pds="60"))
    before, after = run(r12(first)).indicators, run(r12(first, second)).indicators
    assert before is not None and after is not None
    assert before.sd_share is not None and after.sd_share is not None
    assert after.sd_share >= before.sd_share  # 05 I-7 (T)


def test_i7_examples_and_the_hybrid_counterexample() -> None:
    pairs = [("R1", "R2"), ("R12-e1", "R12-e2"), ("R2", "R2-H")]
    shares = [(product_case(a).indicators, product_case(b).indicators) for a, b in pairs]
    got = [(x.sd_share, y.sd_share) for x, y in shares if x is not None and y is not None]
    # 05 I-7: R2 vs R1 and R12-e2 vs R12-e1 rise; R2-H (hybrid with line fallback) 32.4324
    assert got == [
        (Decimal("0.0000"), Decimal("37.5000")),
        (Decimal("0.0000"), Decimal("100.0000")),
        (Decimal("37.5000"), Decimal("32.4324")),
    ]


def test_i15_and_i22_later_records_do_not_matter() -> None:
    late = pcf_version("9.9", pds="60", v=2, rec=utc(2027, 1, 1), rel=utc(2027, 1, 1))
    with_late = replace(DS0001, versions=(*DS0001.versions, late), revocations=(utc(2027, 2, 1),))
    steel = FACTORS["F-REF-STEEL"]
    newer = replace(steel.versions[0], version=2, value=Decimal(99), recorded_at=utc(2027, 1, 1))
    factors = tuple(
        replace(f, versions=(*f.versions, newer)) if f is steel else f for f in FACTORS.values()
    )
    # 05 I-15: no dataset or factor version recorded after the cutoff 2026-12-11 changes a result;
    # 05 I-22: a revocation after the cutoff changes nothing
    assert run(r12(with_late, factors=factors)) == run(r12(DS0001))
