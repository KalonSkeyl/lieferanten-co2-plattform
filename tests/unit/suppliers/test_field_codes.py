"""Codes of the field checks (03 CT-E7, GR-02; AK-603, AK-614): the form shows the text, the CSV
report of P07b names the code; both come from the same function."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal

import pytest

from co2platform.calc.allocation import Allocation, AllocationKey
from co2platform.suppliers.fields import (
    FieldErrors,
    check_draft,
    check_share,
    clean_line,
    clean_path,
    clean_share,
    clean_site,
    failed,
    line_errors,
    raw_errors,
)

SITE = {
    "site_ref": "Hauptstandort",
    "country": "DE",
    "site_scope1": "500000",
    "site_scope2_location": "300000",
    "allocation_key": "mass",
    "total_output": "1000",
    "scrap_allowance_percent": "",
}
MATERIALS = {"steel_unalloyed"}


def share(values: Mapping[str, str]) -> object:
    return clean_share(values, key=AllocationKey.MASS)


def line(values: Mapping[str, str]) -> object:
    return clean_line(values, materials=MATERIALS)


def codes(call: Callable[[Mapping[str, str]], object], values: Mapping[str, str]) -> dict[str, str]:
    with pytest.raises(FieldErrors) as error:
        call(values)
    assert set(error.value.codes) == set(error.value.violations)
    return error.value.codes


@pytest.mark.parametrize(
    ("call", "values", "expected"),
    [
        (clean_path, {"entry_path": ""}, {"entry_path": "E_PATH_REQUIRED"}),
        (share, {"part_output": ""}, {"part_output": "VAL_REQUIRED"}),
        (share, {"part_output": "1.000"}, {"part_output": "VAL_NUMBER_AMBIGUOUS"}),
        (share, {"part_output": "1e3"}, {"part_output": "VAL_NUMBER_FORMAT"}),
        (share, {"part_output": "1,1234567"}, {"part_output": "VAL_SCALE"}),
        (share, {"part_output": "0"}, {"part_output": "VAL_RANGE"}),
        (share, {"part_output": "1", "units_per_year": "0"}, {"units_per_year": "VAL_RANGE"}),
        (line, {"material": "", "mass_kg_per_unit": "1"}, {"material": "VAL_REQUIRED"}),
        (line, {"material": "gold", "mass_kg_per_unit": "1"}, {"material": "E_MATERIAL_UNKNOWN"}),
        (
            line,
            {"material": "steel_unalloyed", "mass_kg_per_unit": "x"},
            {"mass_kg_per_unit": "VAL_NUMBER_FORMAT"},
        ),
        (
            line,
            {"material": "a\x07", "mass_kg_per_unit": "1"},
            {"material": "VAL_TEXT_CONTROL_CHAR"},
        ),
        (clean_site, {**SITE, "allocation_key": "price"}, {"allocation_key": "VAL_ENUM"}),
        (clean_site, {**SITE, "site_ref": ""}, {"site_ref": "VAL_TEXT_LENGTH"}),
    ],
)
def test_ak_614_each_refusal_names_its_code(
    call: Callable[[Mapping[str, str]], object],
    values: Mapping[str, str],
    expected: dict[str, str],
) -> None:
    assert codes(call, values) == expected


def test_the_alloc_codes_of_check_share() -> None:
    site = clean_site(SITE)
    with pytest.raises(FieldErrors) as above:
        check_share(
            Allocation(part_output=Decimal(2000)), site=site, others=(), part_mass=None, unit="H87"
        )
    assert above.value.codes == {"part_output": "ALLOC_O_EXCEEDS_T"}
    other = Allocation(part_output=Decimal(10), units_per_year=Decimal(60))
    mine = Allocation(part_output=Decimal(10), units_per_year=Decimal(60))
    with pytest.raises(FieldErrors) as total:
        check_share(mine, site=site, others=(other,), part_mass=None, unit="H87")
    assert total.value.codes == {"units_per_year": "ALLOC_SUM_EXCEEDS_TOTAL"}


def test_line_errors_carry_the_codes_under_the_form_names() -> None:
    errors = line_errors(3, {"material": "gold", "mass_kg_per_unit": ""}, materials=MATERIALS)
    assert errors.codes == {
        "line-3-material_key": "E_MATERIAL_UNKNOWN",
        "line-3-input_mass_kg": "VAL_REQUIRED",
    }


def test_raw_errors_and_failed() -> None:
    assert raw_errors({"a": "x" * 201}, ("a",)).codes == {"a": "VAL_TEXT_LENGTH"}
    refused = failed("lines", "E_LINES_MISSING")
    assert (refused.codes, refused.violations) == (
        {"lines": "E_LINES_MISSING"},
        {"lines": "Erfassen Sie mindestens eine Werkstoff- oder Zukaufzeile."},
    )


def test_ak_615_every_finding_of_check_draft_has_a_code() -> None:
    site = clean_site(SITE)

    def found(
        raw: dict[str, str], lines: list[tuple[int, dict[str, str]]]
    ) -> list[tuple[str, bool]]:
        result = check_draft(
            raw,
            lines,
            site=site,
            year=2025,
            others=(),
            part_mass=Decimal(10),
            base_unit="H87",
            materials=MATERIALS,
        )
        return [(f.code, f.warning) for f in result]

    hybrid = {"entry_path": "hybrid_site", "part_output": "12"}
    steel = {"material": "steel_unalloyed", "mass_kg_per_unit": "4"}
    assert found(hybrid, [(1, steel)]) == [
        ("ALLOC_MASS_MISMATCH", True),
        ("E_MASS_BELOW_PART", False),
    ]
    assert found({"entry_path": "trade_goods"}, []) == [("E_LINES_MISSING", False)]
    assert found({}, []) == [("E_PATH_REQUIRED", False)]
    no_site = check_draft(
        hybrid,
        [(1, steel)],
        site=None,
        year=2025,
        others=(),
        part_mass=None,
        base_unit="H87",
        materials=MATERIALS,
    )
    assert [f.code for f in no_site] == ["E_SITE_DATASET_MISSING"]
