"""Property tests of the allocation (05 7.3, 7.4, I-20 of 05 15) against exact rationals."""

from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction

from hypothesis import given
from hypothesis import strategies as st

from co2platform.calc.allocation import (
    MAX_SITE_VALUE,
    Allocation,
    AllocationKey,
    AllocCode,
    SiteTotals,
    allocate,
    allocation_codes,
    allocation_share,
    within_total,
)
from co2platform.calc.numbers import CALC_CONTEXT, EMISSION_SCALE, PERCENT_SCALE
from tests.calc.test_numbers_properties import half_up

SITE_VALUES = st.decimals(min_value=Decimal(0), max_value=MAX_SITE_VALUE, places=6)
OUTPUTS = st.decimals(min_value=Decimal("0.000001"), max_value=MAX_SITE_VALUE, places=6)
ALLOCATIONS = st.lists(
    st.builds(
        Allocation,
        part_output=st.decimals(min_value=Decimal("0.000001"), max_value=Decimal(1000), places=6),
        units_per_year=st.one_of(
            st.none(),
            st.decimals(min_value=Decimal("0.000001"), max_value=Decimal(100000), places=6),
        ),
    ),
    max_size=8,
)


@given(SITE_VALUES, OUTPUTS, OUTPUTS)
def test_value_per_unit_is_the_exact_share_rounded_once(
    site: Decimal, o: Decimal, total: Decimal
) -> None:
    totals = SiteTotals(scope1=site, s2_location=site, s2_rest=site)
    unit = allocate(totals, part_output=o, total_output=total)
    expected = half_up(Fraction(site) * Fraction(o) / Fraction(total), EMISSION_SCALE)
    assert unit.scope1 == unit.s2_location == unit.s2_rest == expected


@given(ALLOCATIONS, OUTPUTS)
def test_share_and_sum_check_agree(allocations: list[Allocation], total: Decimal) -> None:
    exact = sum(
        (Fraction(a.part_output) * Fraction(a.units_per_year))
        for a in allocations
        if a.units_per_year is not None
    )
    share = allocation_share(tuple(allocations), total)
    assert share == half_up(100 * Fraction(exact) / Fraction(total), PERCENT_SCALE)
    assert within_total(tuple(allocations), total) == (exact <= Fraction(total))


@given(ALLOCATIONS, OUTPUTS)
def test_a_new_allocation_is_refused_exactly_when_the_sum_would_exceed_t(
    allocations: list[Allocation], total: Decimal
) -> None:
    if not allocations:
        return
    *others, new = allocations
    codes = allocation_codes(
        new, total_output=total, others=tuple(others), key=AllocationKey.UNITS, part_mass=None
    )
    with localcontext(CALC_CONTEXT):
        too_large = new.part_output > total
    if too_large:
        assert codes == (AllocCode.ALLOC_O_EXCEEDS_T,)
    else:
        exceeded = AllocCode.ALLOC_SUM_EXCEEDS_TOTAL in codes
        assert exceeded == (not within_total(tuple(allocations), total))
