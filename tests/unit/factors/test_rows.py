"""Row checks of the factor CSV (03 L.1): AK-332, AK-343, AK-778 and the cell rules."""

from __future__ import annotations

import pytest

from co2platform.factors.rows import COLUMNS, check_rows
from co2platform.platform import limits
from co2platform.platform.csvio import Finding, read_table
from tests.builders import factor_file, factor_line


def check(*lines: str) -> tuple[int, list[Finding]]:
    table = read_table(
        factor_file(*lines),
        columns=COLUMNS,
        delimiters=";,",
        max_bytes=limits.FACTOR_IMPORT_MAX_BYTES,
        max_rows=limits.FACTOR_IMPORT_MAX_ROWS,
    )
    rows, findings = check_rows(table)
    return len(rows), findings


def where(findings: list[Finding]) -> list[tuple[int, str]]:
    return [(finding.line, finding.code) for finding in findings]


def test_the_steel_row_passes() -> None:
    assert check(factor_line()) == (1, [])


def test_ak_332_energy_factor_without_upstream() -> None:
    line = factor_line(
        factor_id="F-EL",
        activity_key="electricity_grid",
        unit_denominator="KWH",
        value="0,4",
        original_value="0,4",
        original_unit="kg CO2e/kWh",
        includes_grid_losses="true",
    )
    count, findings = check(line)
    assert (count, where(findings)) == (0, [(2, "FAC_ENERGY_WITH_UPSTREAM")])


def test_ak_343_licence_missing_in_file_line_4() -> None:
    count, findings = check(
        factor_line(), factor_line(factor_id="F-2"), factor_line(factor_id="F-3", licence="")
    )
    assert (count, where(findings)) == (2, [(4, "FAC_LICENCE_MISSING")])


def test_ak_778_grid_losses_missing_in_file_line_3() -> None:
    line = factor_line(
        factor_id="F-EL",
        activity_key="electricity_grid",
        unit_denominator="KWH",
        value="0,4",
        original_value="0,4",
        original_unit="kg CO2e/kWh",
        includes_upstream="false",
    )
    _count, findings = check(factor_line(), line)
    assert where(findings) == [(3, "FAC_GRID_LOSSES_MISSING")]
    assert findings[0].text == (
        "Zeile 3: Geben Sie bei Stromfaktoren in includes_grid_losses \u201atrue' oder"
        " \u201afalse' an."
    )


def test_grid_losses_only_for_electricity() -> None:
    _count, findings = check(factor_line(includes_grid_losses="false"))
    assert where(findings) == [(2, "FAC_GRID_LOSSES_NOT_ALLOWED")]


def test_value_must_follow_from_the_original() -> None:
    _count, findings = check(
        factor_line(original_value="1650", original_unit="kg CO2e/t", value="1,6")
    )
    assert where(findings) == [(2, "FAC_NOT_NORMALIZED")]
    assert check(factor_line(original_value="1650", original_unit="kg CO2e/t"))[1] == []


def test_duplicate_factor_id() -> None:
    _count, findings = check(factor_line(), factor_line())
    assert where(findings) == [(3, "FAC_DUPLICATE_ID")]


def test_cell_errors_one_per_cell() -> None:
    line = factor_line(
        factor_id="",
        region="Deutschland",
        valid_from="2020-01-01",
        factor_year="1900",
        value="410.000",
        gwp_basis="AR3",
    )
    _count, findings = check(line)
    assert sorted((f.column, f.code) for f in findings) == [
        ("factor_id", "VAL_REQUIRED"),
        ("factor_year", "VAL_YEAR"),
        ("gwp_basis", "VAL_ENUM"),
        ("region", "VAL_ENUM"),
        ("valid_from", "VAL_DATE"),
        ("value", "VAL_NUMBER_AMBIGUOUS"),
    ]


def test_valid_to_after_valid_from() -> None:
    _count, findings = check(factor_line(valid_to="01.01.2019"))
    assert where(findings) == [(2, "VAL_DATE")]


@pytest.mark.parametrize(
    ("original_value", "original_unit", "value"),
    [("2,08", "t CO2e/t", "0,00208"), ("353", "g CO2e/kWh", "353"), ("353", "CO2e/kWh", "353")],
)
def test_k80_01_the_numerator_must_be_kg_co2e(
    original_value: str, original_unit: str, value: str
) -> None:
    kilowatt_hours = original_unit.endswith("kWh")
    count, findings = check(
        factor_line(
            activity_key="natural_gas_hs" if kilowatt_hours else "steel_unalloyed",
            unit_denominator="KWH" if kilowatt_hours else "KGM",
            value=value,
            original_value=original_value,
            original_unit=original_unit,
            includes_upstream="false" if kilowatt_hours else "true",
        )
    )
    assert (count, where(findings)) == (0, [(2, "FAC_NOT_NORMALIZED")])
    assert "Der Zähler der Einheit muss kg CO2e sein" in findings[0].text


@pytest.mark.parametrize(
    ("activity_key", "unit", "original_unit", "expected"),
    [
        ("diesel", "KWH", "kg CO2e/kWh", "LTR"),
        ("natural_gas_hs", "LTR", "kg CO2e/m³", "KWH"),
        ("electricity_upstream", "KGM", "kg CO2e/kg", "KWH"),
        ("steel_unalloyed", "LTR", "kg CO2e/l", "KGM"),
    ],
)
def test_k80_04_the_denominator_follows_the_activity_key(
    activity_key: str, unit: str, original_unit: str, expected: str
) -> None:
    count, findings = check(
        factor_line(
            activity_key=activity_key,
            unit_denominator=unit,
            value="2",
            original_value="2" if "m³" not in original_unit else "2000",
            original_unit=original_unit,
            includes_upstream="false",
            includes_grid_losses="false" if activity_key.startswith("electricity") else "",
        )
    )
    assert (count, where(findings)) == (0, [(2, "FAC_UNIT_MISMATCH")])
    assert findings[0].text == (
        f"Zeile 2: Für {activity_key} gilt der Nenner {expected}, die Datei nennt {unit}."
    )


@pytest.mark.parametrize(
    ("activity_key", "unit", "original_unit"),
    [
        ("electricity_grid", "KWH", "kg CO2e/kWh"),
        ("natural_gas_hs", "KWH", "kg CO2e/kWh Hs"),
        ("heating_oil", "LTR", "kg CO2e/l"),
        ("lpg", "LTR", "kg CO2e/l"),
        ("aluminium_primary", "KGM", "kg CO2e/kg"),
    ],
)
def test_k80_04_the_matching_denominator_passes(
    activity_key: str, unit: str, original_unit: str
) -> None:
    count, findings = check(
        factor_line(
            activity_key=activity_key,
            unit_denominator=unit,
            value="2",
            original_value="2",
            original_unit=original_unit,
            includes_upstream="false",
            includes_grid_losses="true" if activity_key.startswith("electricity") else "",
        )
    )
    assert (count, where(findings)) == (1, [])


@pytest.mark.parametrize("year", ["\u00b2\u2070\u00b2\u2070", "20\u00b2\u2070", "\u00b2", "20 20"])
def test_k80_06_superscript_digits_are_a_year_error_not_a_500(year: str) -> None:
    _count, findings = check(factor_line(factor_year=year))
    assert [(f.line, f.column, f.code) for f in findings] == [(2, "factor_year", "VAL_YEAR")]


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://probas.example.test/80a183e1",
        "data:text/html,x",
        "HTTPS://probas.example.test/x",
        " ftp://probas.example.test/x",
    ],
)
def test_k80_07_source_url_must_start_with_https(url: str) -> None:
    count, findings = check(factor_line(source_url=url))
    assert (count, [(f.line, f.column, f.code) for f in findings]) == (
        0,
        [(2, "source_url", "FAC_URL_NOT_HTTPS")],
    )
    assert findings[0].text == "Zeile 2: source_url muss mit https:// beginnen."


UPSTREAM_UNITS = [
    ("electricity_upstream", "KWH", "kg CO2e/kWh"),
    ("natural_gas_hs_upstream", "KWH", "kg CO2e/kWh Hs"),
    ("heating_oil_upstream", "LTR", "kg CO2e/l"),
    ("diesel_upstream", "LTR", "kg CO2e/l"),
    ("lpg_upstream", "LTR", "kg CO2e/l"),
]


def upstream_line(activity_key: str, unit: str, original_unit: str) -> str:
    return factor_line(
        activity_key=activity_key,
        unit_denominator=unit,
        value="0,6",
        original_value="0,6",
        original_unit=original_unit,
        includes_upstream="true",
        includes_grid_losses="false" if activity_key == "electricity_upstream" else "",
    )


@pytest.mark.parametrize(("activity_key", "unit", "original_unit"), UPSTREAM_UNITS)
def test_r6a_01_an_upstream_key_takes_the_denominator_of_its_energy_carrier(
    activity_key: str, unit: str, original_unit: str
) -> None:
    """05 2.9 and 14.0: the upstream keys carry KWH (electricity, natural gas) or LTR."""
    assert check(upstream_line(activity_key, unit, original_unit)) == (1, [])


@pytest.mark.parametrize(("activity_key", "unit", "original_unit"), UPSTREAM_UNITS)
def test_r6a_01_an_upstream_key_refuses_kgm(
    activity_key: str, unit: str, original_unit: str
) -> None:
    count, findings = check(upstream_line(activity_key, "KGM", "kg CO2e/kg"))
    assert (count, where(findings)) == (0, [(2, "FAC_UNIT_MISMATCH")])
    assert f"Für {activity_key} gilt der Nenner {unit}" in findings[0].text
