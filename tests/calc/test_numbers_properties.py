"""Property tests of 05 11 (T10-01, 06 6.3): exact paths at the limits, DIV_s as exact rounding."""

from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction

from hypothesis import given
from hypothesis import strategies as st

from co2platform.calc.numbers import CALC_CONTEXT, QUANTITY_SCALE, div, quantize

PATH_DEPTH = 20  # 05 4, 11.7: deepest allowed path
LIMIT_VALUES = st.decimals(min_value=Decimal("0.000001"), max_value=Decimal(1000000), places=6)


def half_up(value: Fraction, scale: int) -> Decimal:
    """Reference rounding of 05 11.3 with exact rationals."""
    shifted = abs(value) * 10**scale
    q = int(shifted + Fraction(1, 2))
    with localcontext(CALC_CONTEXT):
        return Decimal(-q if value < 0 else q).scaleb(-scale)


@given(
    st.lists(LIMIT_VALUES, min_size=PATH_DEPTH, max_size=PATH_DEPTH),
    st.lists(LIMIT_VALUES, min_size=PATH_DEPTH, max_size=PATH_DEPTH),
)
def test_path_products_at_depth_20_are_exact(xs: list[Decimal], bs: list[Decimal]) -> None:
    with localcontext(CALC_CONTEXT):
        num, den = Decimal(1), Decimal(1)
        for x, b in zip(xs, bs, strict=True):
            num, den = num * x, den * b
        q = div(num, den, QUANTITY_SCALE)
    assert q == half_up(Fraction(num) / Fraction(den), QUANTITY_SCALE)


@given(st.integers(-(10**30), 10**30), st.integers(1, 10**30), st.integers(0, 9), st.booleans())
def test_div_equals_exact_half_up(a: int, b: int, scale: int, negative_b: bool) -> None:
    denominator = -b if negative_b else b
    numerator = Decimal(f"{a}E-6")  # exact: the constructor never rounds, scaleb would (K78-01)
    result = div(numerator, Decimal(denominator), scale)
    assert result == half_up(Fraction(a, 10**6) / denominator, scale)
    assert result.as_tuple().exponent == -scale


@given(st.decimals(min_value=-(10**12), max_value=10**12, places=12), st.integers(0, 9))
def test_quantize_moves_at_most_half_a_unit(value: Decimal, scale: int) -> None:
    result = quantize(value, scale)
    assert abs(result - value) <= Decimal(5).scaleb(-scale - 1)
    assert quantize(result, scale) == result
