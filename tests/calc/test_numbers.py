"""Numbers of 05 11: Q_s, DIV_s, export normal form, context traps (06 6.3)."""

from __future__ import annotations

from decimal import Decimal, FloatOperation, Inexact, localcontext

import pytest

from co2platform.calc.numbers import CALC_CONTEXT, div, export_string, quantize


@pytest.mark.parametrize(
    ("value", "scale", "expected"),
    [
        ("2.5", 0, "3"),  # 05 11.2: HALF_UP, away from zero
        ("-2.5", 0, "-3"),  # 05 11.2
        ("1.2345", 3, "1.235"),  # 05 11.2
        ("0.0000005", 6, "0.000001"),  # 05 14 R7: E below 0.0000005 rounds up from 5
        ("12", 6, "12.000000"),  # 05 11.4: stored scale 6
    ],
)
def test_quantize_rounds_half_up(value: str, scale: int, expected: str) -> None:
    result = quantize(Decimal(value), scale)
    assert result == Decimal(expected)
    assert result.as_tuple().exponent == -scale


@pytest.mark.parametrize(
    ("numerator", "denominator", "scale", "expected"),
    [
        ("1200", "32", 4, "37.5000"),  # 05 14 R2: SD_share = DIV_4(100 x 12, 32)
        ("-800", "40", 4, "-20.0000"),  # 05 14 R2: Delta_rel = DIV_4(100 x -8, 40)
        ("200", "3", 4, "66.6667"),  # 05 14 R1-U: coverage_positions = DIV_4(100 x 2, 3)
        ("40.6", "16.90625", 4, "2.4015"),  # 05 14 R4 item 6: REST share
        ("2260", "28", 1, "80.7"),  # 05 14 R3: gwp_unknown_share = DIV_1(100 x 22.6, 28)
        ("1", "3", 9, "0.333333333"),  # 05 11.3: scale 9 of q
        ("-1", "2", 0, "-1"),  # 05 11.3 step 3: 2r >= |B| rounds away from zero
        ("-0.00001", "1", 4, "0.0000"),  # 05 11.3 step 4: no negative zero
    ],
)
def test_div_follows_05_11_3(numerator: str, denominator: str, scale: int, expected: str) -> None:
    result = div(Decimal(numerator), Decimal(denominator), scale)
    assert str(result) == str(Decimal(expected))


def test_div_by_zero_is_a_programming_error() -> None:
    with pytest.raises(ZeroDivisionError):
        div(Decimal(1), Decimal(0), 4)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("12.500000", "12.5"),  # 05 11.5: trailing zeros removed
        ("40.000000", "40"),  # 05 11.5
        ("0.000000", "0"),  # 05 11.5
        ("-0.000000", "0"),  # 05 11.5: no "-0"
        ("1E+1", "10"),  # 05 11.5: no exponent
        ("1E-9", "0.000000001"),  # 05 14 R7-P: q at scale 9
    ],
)
def test_export_string_normal_form(value: str, expected: str) -> None:
    assert export_string(Decimal(value)) == expected


def test_calc_context_traps_inexact_and_float() -> None:
    with localcontext(CALC_CONTEXT):
        with pytest.raises(Inexact):
            Decimal(1) / Decimal(3)
        with pytest.raises(FloatOperation):
            Decimal(0.5)  # noqa: RUF032
