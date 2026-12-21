"""normalize_factor (05 3.4): stored unit per source denominator, exact division by 1000."""

from __future__ import annotations

from decimal import Decimal

import pytest

from co2platform.factors.normalize import Normalized, NotNormalizable, normalize_factor


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        ("2575", "kg CO2e/t", Normalized(Decimal("2.575"), "KGM")),
        ("1.65", "kg CO2e/kg", Normalized(Decimal("1.65"), "KGM")),
        ("371.6", "kg CO2e/MWh", Normalized(Decimal("0.3716"), "KWH")),
        ("0.18325", "kg CO2e/kWh Hs", Normalized(Decimal("0.18325"), "KWH")),
        ("2.62089", "kg CO2e/l", Normalized(Decimal("2.62089"), "LTR")),
        ("2620.89", "kg CO2e/m³", Normalized(Decimal("2.62089"), "LTR")),
        ("2575.0000000000", "kg CO2e/t", Normalized(Decimal("2.575"), "KGM")),
        ("1.0000000000", "kg CO2e/kg", Normalized(Decimal("1"), "KGM")),
        ("0.0000000010", "kg CO2e/kg", Normalized(Decimal("1E-9"), "KGM")),
    ],
)
def test_units_of_05_3_4(value: str, unit: str, expected: Normalized) -> None:
    assert normalize_factor(Decimal(value), unit) == expected


@pytest.mark.parametrize(
    ("value", "unit"),
    [
        ("0.000000001", "kg CO2e/t"),
        ("0.0000000011", "kg CO2e/kg"),
        ("1.2345678901", "kg CO2e/kg"),
        ("1", "kg CO2e/Stück"),
        ("1", "kg CO2e"),
        ("1", "kg CO2e/kWh Hi"),
        ("2.08", "t CO2e/t"),
        ("353", "g CO2e/kWh"),
        ("353", "t CO2e/MWh"),
        ("1", "CO2e/kg"),
        ("1", "/kg"),
        ("1", "kg/kWh"),
        ("1", "kg CO2/kg"),
    ],
)
def test_refused_by_denominator_numerator_or_scale(value: str, unit: str) -> None:
    with pytest.raises(NotNormalizable):
        normalize_factor(Decimal(value), unit)


def test_the_numerator_is_read_case_insensitive_with_blanks() -> None:
    assert normalize_factor(Decimal("1"), " kg co2e / kg ") == Normalized(Decimal("1"), "KGM")
