"""Field groups of the supplier entry on plain strings (03 E.2-E.7, GR-02; ML-04-16): the
limits are those of calc, so a value that passes here never fails a run for a limit."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, localcontext

import pytest

from co2platform.calc.allocation import (
    MAX_SITE_VALUE,
    Allocation,
    AllocationKey,
    AllocCode,
    SiteTotals,
    allocate,
    allocation_codes,
    site_values_rest,
)
from co2platform.calc.codes import Code
from co2platform.calc.formulas import MAX_PER_UNIT, confirmation_points, required_violation
from co2platform.calc.numbers import CALC_CONTEXT
from co2platform.calc.types import (
    Dataset,
    DatasetVersion,
    HybridData,
    InputLine,
    LineKind,
    Part,
    PartType,
    Variant,
)
from co2platform.platform.errors import ValidationFailed
from co2platform.suppliers import fields
from co2platform.suppliers.fields import (
    Finding,
    SiteValues,
    check_draft,
    check_share,
    clean_line,
    clean_path,
    clean_share,
    clean_site,
    mass_below_part,
    plain,
)

SITE = {
    "site_ref": "Hauptstandort",
    "country": "DE",
    "site_scope1": "500000",
    "site_scope2_location": "300000",
    "allocation_key": "mass",
    "total_output": "1000000",
    "scrap_allowance_percent": "",
}
MATERIALS = {"steel_unalloyed", "aluminium_primary"}


def refused(call: object, *args: object, **kwargs: object) -> dict[str, str]:
    with pytest.raises(ValidationFailed) as error:
        call(*args, **kwargs)  # type: ignore[operator]
    return error.value.violations


def test_a_site_year_with_finished_values() -> None:
    site = clean_site(SITE)
    assert site == SiteValues(
        "Hauptstandort",
        "DE",
        Decimal(500000),
        Decimal(300000),
        AllocationKey.MASS,
        Decimal(1000000),
        Decimal(0),
    )


@pytest.mark.parametrize(
    ("field", "value", "text"),
    [
        ("site_ref", "", "Standort: Geben Sie zwischen 1 und 60 Zeichen ein."),
        ("country", "de", "Ländercode"),
        ("site_scope1", "1.000", "nicht eindeutig"),
        ("site_scope1", "1000000000001", "zwischen 0 und 1000000000000"),
        ("total_output", "0", "größer als 0"),
        ("allocation_key", "revenue", "Erlaubt sind: nach Gewicht"),
        ("scrap_allowance_percent", "2,55", "Höchstens 1 Nachkommastelle."),
        ("site_ref", "Werk\x00", "Steuerzeichen"),
    ],
)
def test_wrong_site_values(field: str, value: str, text: str) -> None:
    violations = refused(clean_site, {**SITE, field: value})
    assert list(violations) == [field]
    assert text in violations[field]


@pytest.mark.parametrize("value", ["0,000001", "1", plain(MAX_PER_UNIT)])
def test_k82_11_a_line_value_the_form_accepts_passes_the_core_check(value: str) -> None:
    material, mass = clean_line(
        {"material": "steel_unalloyed", "mass_kg_per_unit": value}, materials=MATERIALS
    )
    line = InputLine(kind=LineKind.MATERIAL, material_key=material, mass_kg=mass)
    assert required_violation(version_of([line])) is False


def test_k82_11_one_step_above_the_line_limit_is_refused_by_both() -> None:
    above = MAX_PER_UNIT + Decimal("0.000001")
    line = {"material": "steel_unalloyed", "mass_kg_per_unit": plain(above)}
    assert list(refused(clean_line, line, materials=MATERIALS)) == ["mass_kg_per_unit"]
    core = InputLine(kind=LineKind.MATERIAL, material_key="steel_unalloyed", mass_kg=above)
    assert required_violation(version_of([core])) is True


@pytest.mark.parametrize("top", [Decimal(1), MAX_SITE_VALUE])
def test_k82_11_site_values_at_the_limits_allocate_without_a_code_or_an_error(
    top: Decimal,
) -> None:
    values = {**SITE, "site_scope1": plain(MAX_SITE_VALUE), "site_scope2_location": plain(top)}
    site = clean_site({**values, "total_output": plain(MAX_SITE_VALUE)})
    totals = SiteTotals(
        scope1=site.scope1,
        s2_location=site.s2_location,
        s2_rest=site_values_rest(site.s2_location, Decimal(0)),
    )
    whole = Allocation(part_output=site.total_output, units_per_year=Decimal(1))
    with localcontext(CALC_CONTEXT):
        codes = allocation_codes(
            whole,
            total_output=site.total_output,
            others=(),
            key=site.allocation_key,
            part_mass=None,
        )
    unit = allocate(totals, part_output=whole.part_output, total_output=site.total_output)
    assert codes == ()
    assert (unit.scope1, unit.s2_location, unit.s2_rest) == (site.scope1, top, top)


def version_of(lines: list[InputLine]) -> DatasetVersion:
    return DatasetVersion(
        version=1,
        recorded_at=datetime(2026, 1, 1, tzinfo=UTC),
        unit="H87",
        hybrid=HybridData(trading_goods_confirmed=True, lines=tuple(lines)),
    )


def engine_flags_the_mass(masses: list[str], weight: str | None, base_unit: str) -> bool:
    lines = [
        InputLine(kind=LineKind.MATERIAL, material_key="steel_unalloyed", mass_kg=Decimal(m))
        for m in masses
    ]
    part = Part(
        part_id="P-1",
        part_type=PartType.PURCHASED,
        base_unit=base_unit,
        kg_per_base_unit=None if weight is None else Decimal(weight),
    )
    dataset = Dataset(
        dataset_id="DS-1",
        part_id="P-1",
        supplier_id="S-1",
        data_year=2025,
        variant=Variant.HYBRID,
        versions=(),
    )
    points = confirmation_points(dataset, version_of(lines), part)
    return any(point.code is Code.W_HYB_MASS_BELOW_PART for point in points)


@pytest.mark.parametrize(
    ("masses", "weight", "base_unit", "below"),
    [
        (["10"], "10", "H87", False),
        (["9.999999"], "10", "H87", True),
        (["4", "5.999999"], "10", "H87", True),
        (["4", "6"], "10", "H87", False),
        (["0.999999"], None, "KGM", True),
        (["1"], None, "KGM", False),
        (["0.5"], None, "H87", False),
    ],
)
def test_k82_01_the_mass_balance_is_the_rule_of_the_engine(
    masses: list[str], weight: str | None, base_unit: str, below: bool
) -> None:
    part_mass = None if weight is None else Decimal(weight)
    assert mass_below_part([Decimal(m) for m in masses], part_mass, base_unit) is below
    assert engine_flags_the_mass(masses, weight, base_unit) is below


def draft_of(**raw: str) -> dict[str, str]:
    return {"entry_path": "hybrid_site", "part_output": "10", "units_per_year": "50", **raw}


def findings_of(
    raw: dict[str, str],
    lines: list[tuple[int, dict[str, str]]],
    *,
    site: SiteValues | None = None,
    others: tuple[Allocation, ...] = (),
    part_mass: Decimal | None = Decimal(10),
) -> tuple[Finding, ...]:
    return check_draft(
        raw,
        lines,
        site=clean_site({**SITE, "total_output": "1000"}) if site is None else site,
        year=2025,
        others=others,
        part_mass=part_mass,
        base_unit="H87",
        materials=MATERIALS,
    )


def line_of(mass: str, material: str = "steel_unalloyed") -> dict[str, str]:
    return {"material": material, "mass_kg_per_unit": mass}


def test_k82_02_a_whole_draft_without_findings() -> None:
    assert findings_of(draft_of(), [(1, line_of("10"))]) == ()


def test_k82_02_the_check_reports_every_group_with_its_step() -> None:
    other = Allocation(part_output=Decimal(10), units_per_year=Decimal(60))
    found = findings_of(
        draft_of(), [(1, line_of("4")), (2, line_of("x", "unobtainium"))], others=(other,)
    )
    assert [(f.step, f.field) for f in found] == [
        ("share", "units_per_year"),
        ("materials", "line-2-material_key"),
        ("materials", "line-2-input_mass_kg"),
    ]
    assert not any(f.warning for f in found)


def test_k82_01_the_mass_balance_is_a_finding_of_the_list_step() -> None:
    found = findings_of(draft_of(), [(1, line_of("4")), (2, line_of("5,999999"))])
    assert [(f.step, f.field) for f in found] == [("materials", "lines")]
    assert "zusammen 9,999999 kg" in found[0].text
    assert "nicht verrechnet" in found[0].text
    assert findings_of(draft_of(), [(1, line_of("4")), (2, line_of("6"))]) == ()


def test_k82_02_trade_goods_have_no_share_but_a_list() -> None:
    raw = {"entry_path": "trade_goods"}
    assert findings_of(raw, [(1, line_of("10"))]) == ()
    assert [f.step for f in findings_of(raw, [])] == ["materials"]
    assert [f.step for f in findings_of({}, [(1, line_of("10"))])] == ["path"]


def test_k82_02_a_hybrid_draft_without_a_site_year_names_the_year() -> None:
    check = check_draft(
        draft_of(),
        [(1, line_of("10"))],
        site=None,
        year=2025,
        others=(),
        part_mass=Decimal(10),
        base_unit="H87",
        materials=MATERIALS,
    )
    assert [(f.step, f.field) for f in check] == [("path", "entry_path")]
    assert "Für 2025 fehlen Ihre Standortangaben" in check[0].text


def test_k82_02_the_mass_warning_is_a_warning_finding() -> None:
    found = findings_of(draft_of(part_output="12"), [(1, line_of("10"))])
    assert [(f.step, f.warning) for f in found] == [("share", True)]


def test_only_the_two_offered_paths() -> None:
    assert clean_path({"entry_path": "trade_goods"}) == "trade_goods"
    assert refused(clean_path, {"entry_path": "pcf"}) == {
        "entry_path": "Wählen Sie, wie Ihnen die Angaben vorliegen."
    }


def test_share_with_units_is_one_per_unit() -> None:
    assert clean_share({"part_output": "", "units_per_year": "12"}, key=AllocationKey.UNITS) == (
        Allocation(part_output=Decimal(1), units_per_year=Decimal(12))
    )
    assert refused(clean_share, {"part_output": ""}, key=AllocationKey.MASS) == {
        "part_output": "Pflichtwert fehlt."
    }


def test_check_share_codes_of_05_7_4() -> None:
    site = clean_site({**SITE, "total_output": "1000"})
    one = Allocation(part_output=Decimal("2.1"), units_per_year=Decimal(400))
    assert check_share(one, site=site, others=(), part_mass=Decimal(10), unit="H87") == (
        "Ihre Masse weicht um mehr als 5 % vom Teilgewicht laut Ihrem Kunden ab.",
    )
    big = Allocation(part_output=Decimal(1001))
    assert (
        "größer als die gesamte Produktionsmenge (1000)"
        in refused(check_share, big, site=site, others=(), part_mass=None, unit="H87")[
            "part_output"
        ]
    )
    other = Allocation(part_output=Decimal(2), units_per_year=Decimal(300))
    assert refused(check_share, one, site=site, others=(other,), part_mass=None, unit="H87") == {
        "units_per_year": "Ihre Teile beanspruchen zusammen 144 % Ihrer gesamten Produktionsmenge."
        " Mehr als 100 % ist nicht möglich. Prüfen Sie die gesamte Produktionsmenge und die"
        " Angaben je Teil."
    }


def test_a_material_line() -> None:
    line = {"material": "steel_unalloyed", "mass_kg_per_unit": "2,5"}
    assert clean_line(line, materials=MATERIALS) == ("steel_unalloyed", Decimal("2.5"))


@pytest.mark.parametrize(
    ("field", "value", "text"),
    [
        ("material", "", "Pflichtwert fehlt."),
        ("material", "unobtainium", "Wählen Sie einen Werkstoff aus der Liste."),
        ("mass_kg_per_unit", "1,1234567", "Höchstens 6 Nachkommastellen."),
        ("mass_kg_per_unit", plain(MAX_PER_UNIT + 1), "höchstens 100000 sein"),
        ("mass_kg_per_unit", "2,5 kg", "ohne Einheit"),
        ("mass_kg_per_unit", "2\x005", "Steuerzeichen"),
    ],
)
def test_ml_04_16_wrong_line_values_are_refused(field: str, value: str, text: str) -> None:
    line = {"material": "steel_unalloyed", "mass_kg_per_unit": "2,5", field: value}
    violations = refused(clean_line, line, materials=MATERIALS)
    assert list(violations) == [field]
    assert text in violations[field]


def test_r7a_03_a_kgm_part_weighs_one_in_the_mass_check() -> None:
    site = clean_site({**SITE, "total_output": "1000"})
    heavy = Allocation(part_output=Decimal("2.1"))
    assert check_share(heavy, site=site, others=(), part_mass=None, unit="KGM") == (
        "Ihre Masse weicht um mehr als 5 % vom Teilgewicht laut Ihrem Kunden ab.",
    )
    fine = Allocation(part_output=Decimal("1.04"))
    assert check_share(fine, site=site, others=(), part_mass=None, unit="KGM") == ()


def test_r7a_04_every_alloc_error_code_maps_to_a_field(monkeypatch: pytest.MonkeyPatch) -> None:
    site = clean_site({**SITE, "total_output": "1000"})
    nothing = Allocation(part_output=Decimal(0))
    errors = refused(check_share, nothing, site=site, others=(), part_mass=None, unit="H87")
    assert list(errors) == ["part_output"]
    assert "größer als 0" in errors["part_output"]
    monkeypatch.setattr(
        fields, "allocation_codes", lambda *args, **kwargs: (AllocCode.S2_EVIDENCE_MISSING,)
    )
    one = Allocation(part_output=Decimal(1))
    unknown = refused(check_share, one, site=site, others=(), part_mass=None, unit="H87")
    assert list(unknown) == ["part_output"]
    assert "S2_EVIDENCE_MISSING" in unknown["part_output"]
