"""Allocation of a site year to one part (05 7.2 finished site values, 7.3, 7.4; I-20 of 05 15).

Runs at data entry, not in a run (05 7): suppliers checks the inputs with allocation_codes and
s2_codes before it stores them, P09 turns stored site values into values per unit with allocate.
Callers outside calc enter localcontext(CALC_CONTEXT) (06 6.3); sums and products here are exact.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from enum import StrEnum
from typing import Final

from co2platform.calc.numbers import (
    CALC_CONTEXT,
    EMISSION_SCALE,
    HUNDRED,
    PERCENT_SCALE,
    div,
)

# 05 11.7: upper limit of T, o, n and of the site values.
MAX_SITE_VALUE: Final = Decimal(1000000000000)
MASS_TOLERANCE: Final = Decimal("0.05")
BASE_CRITERIA: Final = frozenset({1, 2, 3, 4, 5})


class AllocationKey(StrEnum):
    MASS = "mass"
    UNITS = "units"
    MACHINE_HOURS = "machine_hours"


class InstrumentType(StrEnum):
    ENERGY_ATTRIBUTE_CERTIFICATE = "energy_attribute_certificate"
    DIRECT_CONTRACT = "direct_contract"
    SUPPLIER_SPECIFIC_RATE = "supplier_specific_rate"


class AllocCode(StrEnum):
    """Codes of 05 7.4 in table order; input checks, never detail codes of a run (D3)."""

    ALLOC_T_NOT_POSITIVE = "ALLOC_T_NOT_POSITIVE"
    ALLOC_O_EXCEEDS_T = "ALLOC_O_EXCEEDS_T"
    ALLOC_SUM_EXCEEDS_TOTAL = "ALLOC_SUM_EXCEEDS_TOTAL"
    ALLOC_MASS_MISMATCH = "ALLOC_MASS_MISMATCH"
    S2_CRITERIA_NOT_CONFIRMED = "S2_CRITERIA_NOT_CONFIRMED"
    S2_EVIDENCE_MISSING = "S2_EVIDENCE_MISSING"
    S2_COVERAGE_WITHOUT_ELECTRICITY = "S2_COVERAGE_WITHOUT_ELECTRICITY"

    @property
    def is_warning(self) -> bool:
        """Only ALLOC_MASS_MISMATCH lets the input be stored (05 7.4 column "Art")."""
        return self is AllocCode.ALLOC_MASS_MISMATCH


@dataclass(frozen=True, slots=True, kw_only=True)
class Allocation:
    """One target of a site year (05 2.7): o per unit, n units per year if given."""

    part_output: Decimal
    units_per_year: Decimal | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteTotals:
    """Stored site values of one site year version (05 7.2), each scale 6."""

    scope1: Decimal
    s2_location: Decimal
    s2_rest: Decimal  # no default: the engine reads s2_rest, not s2_location (K82-08)
    scope1_other: Decimal = Decimal("0.000000")
    coverage_percent: Decimal = Decimal(0)
    s2_market: Decimal = Decimal("0.000000")
    energy_upstream: Decimal | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PerUnit:
    """Values per base unit of the part (05 7.3), the fields of the hybrid dataset."""

    scope1: Decimal
    scope1_other: Decimal
    s2_location: Decimal
    s2_market: Decimal
    s2_rest: Decimal
    energy_upstream: Decimal | None


def site_values_rest(s2_location: Decimal, coverage_percent: Decimal) -> Decimal:
    """site_s2_rest = Q_6(site_s2_location * (100 - c) / 100) for finished site values (05 7.2)."""
    with localcontext(CALC_CONTEXT):
        uncovered = s2_location * (HUNDRED - coverage_percent)
    return div(uncovered, HUNDRED, EMISSION_SCALE)


def _per_unit(site_value: Decimal, part_output: Decimal, total_output: Decimal) -> Decimal:
    with localcontext(CALC_CONTEXT):
        product = site_value * part_output
    return div(product, total_output, EMISSION_SCALE)


def allocate(site: SiteTotals, *, part_output: Decimal, total_output: Decimal) -> PerUnit:
    """x_per_unit = DIV_6(site_x * o, T) for every site value (05 7.3); T > 0 is checked before."""
    upstream = site.energy_upstream
    return PerUnit(
        scope1=_per_unit(site.scope1, part_output, total_output),
        scope1_other=_per_unit(site.scope1_other, part_output, total_output),
        s2_location=_per_unit(site.s2_location, part_output, total_output),
        s2_market=_per_unit(site.s2_market, part_output, total_output),
        s2_rest=_per_unit(site.s2_rest, part_output, total_output),
        energy_upstream=None
        if upstream is None
        else _per_unit(upstream, part_output, total_output),
    )


def allocated_sum(allocations: Iterable[Allocation]) -> Decimal:
    """sum of n * o over the allocations with a given n, exact (05 7.4)."""
    with localcontext(CALC_CONTEXT):
        return sum(
            (a.units_per_year * a.part_output for a in allocations if a.units_per_year is not None),
            Decimal(0),
        )


def allocation_share(allocations: Iterable[Allocation], total_output: Decimal) -> Decimal:
    """allocation_share = DIV_4(100 * sum of n * o, T); a missing n makes it a minimum (05 7.4)."""
    with localcontext(CALC_CONTEXT):
        hundredfold = HUNDRED * allocated_sum(allocations)
    return div(hundredfold, total_output, PERCENT_SCALE)


def within_total(allocations: Iterable[Allocation], total_output: Decimal) -> bool:
    """I-20 of 05 15: per site year sum of n * o ≤ T over all stored allocations."""
    with localcontext(CALC_CONTEXT):
        return allocated_sum(allocations) <= total_output


def _not_positive(value: Decimal | None) -> bool:
    return value is not None and value <= 0


def _mass_mismatch(part_output: Decimal, part_mass: Decimal | None) -> bool:
    if part_mass is None:
        return False
    with localcontext(CALC_CONTEXT):
        return abs(part_output - part_mass) > MASS_TOLERANCE * part_mass


def allocation_codes(
    allocation: Allocation,
    *,
    total_output: Decimal,
    others: tuple[Allocation, ...],
    key: AllocationKey,
    part_mass: Decimal | None,
) -> tuple[AllocCode, ...]:
    """Checks of 05 7.4 for one new or changed allocation against the stored others of the site
    year; the first error stops the checks, the mass warning comes only without an error."""
    o, n = allocation.part_output, allocation.units_per_year
    if total_output <= 0 or o <= 0 or _not_positive(n):
        return (AllocCode.ALLOC_T_NOT_POSITIVE,)
    with localcontext(CALC_CONTEXT):
        if o > total_output:
            return (AllocCode.ALLOC_O_EXCEEDS_T,)
    if not within_total((*others, allocation), total_output):
        return (AllocCode.ALLOC_SUM_EXCEEDS_TOTAL,)
    if key is AllocationKey.MASS and _mass_mismatch(o, part_mass):
        return (AllocCode.ALLOC_MASS_MISMATCH,)
    return ()


def required_criteria(instrument: InstrumentType | None) -> frozenset[int]:
    """Criteria 1-5 always, 6 for supplier_specific_rate, 7 for direct_contract (05 7.1)."""
    if instrument is InstrumentType.SUPPLIER_SPECIFIC_RATE:
        return BASE_CRITERIA | {6}
    if instrument is InstrumentType.DIRECT_CONTRACT:
        return BASE_CRITERIA | {7}
    return BASE_CRITERIA


def s2_codes(
    *,
    coverage_percent: Decimal,
    instrument: InstrumentType | None,
    criteria: frozenset[int],
    evidence: bool,
    s2_location: Decimal,
) -> tuple[AllocCode, ...]:
    """Checks of 05 7.4 for the electricity instrument; all apply only with c > 0."""
    if coverage_percent <= 0:
        return ()
    codes: list[AllocCode] = []
    if instrument is None or not required_criteria(instrument) <= criteria:
        codes.append(AllocCode.S2_CRITERIA_NOT_CONFIRMED)
    if not evidence:
        codes.append(AllocCode.S2_EVIDENCE_MISSING)
    if s2_location <= 0:
        codes.append(AllocCode.S2_COVERAGE_WITHOUT_ELECTRICITY)
    return tuple(codes)
