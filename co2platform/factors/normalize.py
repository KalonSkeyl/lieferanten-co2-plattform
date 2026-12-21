"""normalize_factor of 05 3.4: the source unit decides the stored unit and the division by 1000.

The original unit is written as `<numerator>/<denominator>` (e.g. `kg CO2e/t`). The numerator
must be `kg CO2e` (05 3.4 and 2.9 know no other); `t CO2e/t` or `g CO2e/kWh` would be off by a
factor of 1000 and are refused, not converted: no seed row needs them. The denominator decides
the stored unit and the division. Pure function: no database, no rounding.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

STORED_SCALE: Final = 9
NUMERATOR: Final = re.compile(r"kg CO2e", re.IGNORECASE)
THOUSAND: Final = Decimal(1000)
# Denominator of the source unit -> (stored unit, divisor); natural gas only per kWh Hs (05 3.4).
DENOMINATORS: Final = {
    "t": ("KGM", THOUSAND),
    "kg": ("KGM", Decimal(1)),
    "mwh": ("KWH", THOUSAND),
    "kwh": ("KWH", Decimal(1)),
    "kwh hs": ("KWH", Decimal(1)),
    "l": ("LTR", Decimal(1)),
    "m³": ("LTR", THOUSAND),
    "m3": ("LTR", THOUSAND),
}


@dataclass(frozen=True, slots=True)
class Normalized:
    value: Decimal
    unit: str


class NotNormalizable(ValueError):
    """Numerator other than kg CO2e, unknown denominator, or more than nine decimal places
    after the division."""


def normalize_factor(original_value: Decimal, original_unit: str) -> Normalized:
    numerator, slash, denominator = original_unit.rpartition("/")
    found = DENOMINATORS.get(denominator.strip().lower()) if slash else None
    if found is None or not NUMERATOR.fullmatch(numerator.strip()):
        raise NotNormalizable(original_unit)
    unit, divisor = found
    value = original_value / divisor
    # Zeros at the end do not count (05 3.4: the result has more than nine decimal places).
    if -int(value.normalize().as_tuple().exponent) > STORED_SCALE:
        raise NotNormalizable(original_unit)
    return Normalized(value=value, unit=unit)
