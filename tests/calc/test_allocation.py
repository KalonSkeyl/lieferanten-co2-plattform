"""Allocation of a site year to one part (05 7.2 site values, 7.3, 7.4, I-20 of 05 15): reference
cases R13 and R6 of 05 14 and the input checks ALLOC_* and S2_*."""

from __future__ import annotations

from decimal import Decimal

import pytest

from co2platform.calc.allocation import (
    MAX_SITE_VALUE,
    Allocation,
    AllocationKey,
    AllocCode,
    InstrumentType,
    SiteTotals,
    allocate,
    allocated_sum,
    allocation_codes,
    allocation_share,
    s2_codes,
    site_values_rest,
    within_total,
)

T = Decimal(400000)
R13_SITE = SiteTotals(
    scope1=Decimal("20908.540000"),
    scope1_other=Decimal("500.000000"),
    s2_location=Decimal("111480.000000"),
    s2_rest=Decimal("111480.000000"),
)
R13_FIRST = (
    Allocation(part_output=Decimal("2.5"), units_per_year=Decimal(80000)),
    Allocation(part_output=Decimal(5), units_per_year=Decimal(40000)),
    Allocation(part_output=Decimal(1), units_per_year=Decimal(200000)),
)
R13_SECOND = (
    Allocation(part_output=Decimal("2.5"), units_per_year=Decimal(40000)),
    Allocation(part_output=Decimal(5), units_per_year=Decimal(20000)),
    Allocation(part_output=Decimal(1), units_per_year=Decimal(100000)),
)


@pytest.mark.parametrize(
    ("o", "expected"),
    [
        ("2.5", ("0.130678", "0.003125", "0.696750", "0.000000", "0.696750")),
        ("5", ("0.261357", "0.006250", "1.393500", "0.000000", "1.393500")),
        ("1", ("0.052271", "0.001250", "0.278700", "0.000000", "0.278700")),
    ],
)
def test_r13_values_per_unit(o: str, expected: tuple[str, ...]) -> None:
    unit = allocate(R13_SITE, part_output=Decimal(o), total_output=T)
    found = (unit.scope1, unit.scope1_other, unit.s2_location, unit.s2_market, unit.s2_rest)
    assert tuple(str(value) for value in found) == expected
    assert unit.energy_upstream is None


def test_r13_first_operation_exceeds_the_total() -> None:
    *others, new = R13_FIRST
    assert allocated_sum(R13_FIRST) == Decimal(600000)
    assert allocation_share(R13_FIRST, T) == Decimal("150.0000")
    assert not within_total(R13_FIRST, T)
    codes = allocation_codes(
        new, total_output=T, others=tuple(others), key=AllocationKey.MASS, part_mass=None
    )
    assert codes == (AllocCode.ALLOC_SUM_EXCEEDS_TOTAL,)


def test_r13_second_operation_fits_and_a_missing_n_gives_a_minimum() -> None:
    assert allocated_sum(R13_SECOND) == Decimal(300000)
    assert allocation_share(R13_SECOND, T) == Decimal("75.0000")
    assert within_total(R13_SECOND, T)
    without_n = (*R13_SECOND[:2], Allocation(part_output=Decimal(1), units_per_year=None))
    assert allocation_share(without_n, T) == Decimal("50.0000")
    for allocation in R13_SECOND:
        others = tuple(a for a in R13_SECOND if a is not allocation)
        assert (
            allocation_codes(
                allocation, total_output=T, others=others, key=AllocationKey.MASS, part_mass=None
            )
            == ()
        )


def test_site_totals_need_the_rest_of_scope_2() -> None:
    """K82-08: the engine reads only s2_market and s2_rest, so a missing s2_rest must not
    silently turn into zero (05 7.2: c = 0 means s2_rest = s2_location)."""
    with pytest.raises(TypeError):
        SiteTotals(scope1=Decimal(1), s2_location=Decimal(2))  # type: ignore[call-arg]
    rest = site_values_rest(Decimal(2), Decimal(0))
    assert rest == Decimal(2)
    assert SiteTotals(scope1=Decimal(1), s2_location=Decimal(2), s2_rest=rest).s2_rest == rest


def test_r6_values_per_unit_and_share() -> None:
    site = SiteTotals(
        scope1=Decimal("41817.080000"),
        s2_location=Decimal("185800.000000"),
        coverage_percent=Decimal(100),
        s2_market=Decimal("60000.000000"),
        s2_rest=Decimal("0.000000"),
        energy_upstream=Decimal("37200.000000"),
    )
    unit = allocate(site, part_output=Decimal("2.5"), total_output=T)
    assert (unit.scope1, unit.scope1_other, unit.s2_location) == (
        Decimal("0.261357"),
        Decimal("0.000000"),
        Decimal("1.161250"),
    )
    assert (unit.s2_market, unit.s2_rest, unit.energy_upstream) == (
        Decimal("0.375000"),
        Decimal("0.000000"),
        Decimal("0.232500"),
    )
    ring = (Allocation(part_output=Decimal("2.5"), units_per_year=Decimal(10000)),)
    assert allocation_share(ring, T) == Decimal("6.2500")


@pytest.mark.parametrize(
    ("location", "coverage", "expected"),
    [
        ("111480.000000", "0", "111480.000000"),
        ("185800.000000", "100", "0.000000"),
        ("1000.000001", "33.3333", "666.667001"),
    ],
)
def test_site_values_rest_is_the_uncovered_location_part(
    location: str, coverage: str, expected: str
) -> None:
    assert str(site_values_rest(Decimal(location), Decimal(coverage))) == expected


@pytest.mark.parametrize(
    ("total", "o", "n", "expected"),
    [
        ("0", "1", "1", (AllocCode.ALLOC_T_NOT_POSITIVE,)),
        ("100", "0", "1", (AllocCode.ALLOC_T_NOT_POSITIVE,)),
        ("100", "1", "0", (AllocCode.ALLOC_T_NOT_POSITIVE,)),
        ("100", "101", None, (AllocCode.ALLOC_O_EXCEEDS_T,)),
        ("100", "100", None, ()),
        ("100", "50", "3", (AllocCode.ALLOC_SUM_EXCEEDS_TOTAL,)),
    ],
)
def test_allocation_errors(total: str, o: str, n: str | None, expected: tuple[AllocCode]) -> None:
    allocation = Allocation(
        part_output=Decimal(o), units_per_year=None if n is None else Decimal(n)
    )
    codes = allocation_codes(
        allocation,
        total_output=Decimal(total),
        others=(),
        key=AllocationKey.UNITS,
        part_mass=None,
    )
    assert codes == expected


@pytest.mark.parametrize(
    ("o", "mass", "key", "warned"),
    [
        ("2.5", "2.5", AllocationKey.MASS, False),
        ("2.625", "2.5", AllocationKey.MASS, False),
        ("2.626", "2.5", AllocationKey.MASS, True),
        ("2.374", "2.5", AllocationKey.MASS, True),
        ("9", "2.5", AllocationKey.MACHINE_HOURS, False),
        ("9", None, AllocationKey.MASS, False),
    ],
)
def test_mass_mismatch_is_a_warning_for_the_mass_key(
    o: str, mass: str | None, key: AllocationKey, warned: bool
) -> None:
    allocation = Allocation(part_output=Decimal(o), units_per_year=None)
    codes = allocation_codes(
        allocation,
        total_output=Decimal(1000),
        others=(),
        key=key,
        part_mass=None if mass is None else Decimal(mass),
    )
    assert codes == ((AllocCode.ALLOC_MASS_MISMATCH,) if warned else ())
    assert AllocCode.ALLOC_MASS_MISMATCH.is_warning
    assert not AllocCode.ALLOC_SUM_EXCEEDS_TOTAL.is_warning


@pytest.mark.parametrize(
    ("coverage", "instrument", "criteria", "evidence", "location", "expected"),
    [
        ("0", None, (), False, "0", ()),
        ("50", InstrumentType.ENERGY_ATTRIBUTE_CERTIFICATE, (1, 2, 3, 4, 5), True, "10", ()),
        (
            "50",
            InstrumentType.ENERGY_ATTRIBUTE_CERTIFICATE,
            (1, 2, 3, 4),
            True,
            "10",
            (AllocCode.S2_CRITERIA_NOT_CONFIRMED,),
        ),
        (
            "50",
            InstrumentType.SUPPLIER_SPECIFIC_RATE,
            (1, 2, 3, 4, 5),
            True,
            "10",
            (AllocCode.S2_CRITERIA_NOT_CONFIRMED,),
        ),
        ("50", InstrumentType.SUPPLIER_SPECIFIC_RATE, (1, 2, 3, 4, 5, 6), True, "10", ()),
        (
            "50",
            InstrumentType.DIRECT_CONTRACT,
            (1, 2, 3, 4, 5, 6),
            True,
            "10",
            (AllocCode.S2_CRITERIA_NOT_CONFIRMED,),
        ),
        ("50", InstrumentType.DIRECT_CONTRACT, (1, 2, 3, 4, 5, 7), True, "10", ()),
        (
            "100",
            None,
            (),
            False,
            "0",
            (
                AllocCode.S2_CRITERIA_NOT_CONFIRMED,
                AllocCode.S2_EVIDENCE_MISSING,
                AllocCode.S2_COVERAGE_WITHOUT_ELECTRICITY,
            ),
        ),
    ],
)
def test_s2_checks(
    coverage: str,
    instrument: InstrumentType | None,
    criteria: tuple[int, ...],
    evidence: bool,
    location: str,
    expected: tuple[AllocCode, ...],
) -> None:
    codes = s2_codes(
        coverage_percent=Decimal(coverage),
        instrument=instrument,
        criteria=frozenset(criteria),
        evidence=evidence,
        s2_location=Decimal(location),
    )
    assert codes == expected


def test_limit_of_05_11_7() -> None:
    assert Decimal(10) ** 12 == MAX_SITE_VALUE
