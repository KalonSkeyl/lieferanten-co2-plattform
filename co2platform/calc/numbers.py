"""Numbers of 05 11: exact decimals, HALF_UP, one rounding per stored value (06 6.3).

The only place for scales in the code (06 10.2). Rounding happens only in quantize and div.
"""

from __future__ import annotations

from decimal import (
    ROUND_HALF_UP,
    Context,
    Decimal,
    DivisionByZero,
    FloatOperation,
    Inexact,
    InvalidOperation,
    Overflow,
    localcontext,
)
from typing import Final

CALC_CONTEXT: Final = Context(
    prec=300,
    rounding=ROUND_HALF_UP,
    Emin=-999999,
    Emax=999999,
    traps=[InvalidOperation, DivisionByZero, Overflow, FloatOperation, Inexact],
)
QUANTITY_SCALE: Final = 9
EMISSION_SCALE: Final = 6
PERCENT_SCALE: Final = 4
GWP_SHARE_SCALE: Final = 1
HUNDRED: Final = Decimal(100)
ZERO_E: Final = Decimal("0.000000")


def quantize(value: Decimal, scale: int) -> Decimal:
    """Q_s of 05 3.1: `value` rounded once to `scale` places, HALF_UP (05 11.2)."""
    with localcontext(CALC_CONTEXT) as ctx:
        ctx.traps[Inexact] = False
        return value.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)


def _places(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def div(numerator: Decimal, denominator: Decimal, scale: int) -> Decimal:
    """DIV_s of 05 11.3 word for word: integer quotient, rounded once, HALF_UP away from zero."""
    if denominator == 0:
        raise ZeroDivisionError("div by zero is a programming error (05 11.3)")
    with localcontext(CALC_CONTEXT):
        shift = max(_places(numerator), _places(denominator))
        n = int(numerator.scaleb(shift + scale))
        b = int(denominator.scaleb(shift))
        q0, rest = divmod(abs(n), abs(b))
        q = q0 + 1 if 2 * rest >= abs(b) else q0
        negative = (n < 0) != (b < 0) and q != 0
        return Decimal(-q if negative else q).scaleb(-scale)


def exact_sum(values: list[Decimal]) -> Decimal:
    """Exact sum of stored scale-6 values; the empty sum is 0.000000 (05 11.4)."""
    with localcontext(CALC_CONTEXT):
        return sum(values, ZERO_E)


def export_string(value: Decimal) -> str:
    """Export normal form of 05 11.5: no exponent, no trailing zeros, no "-0"."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text
