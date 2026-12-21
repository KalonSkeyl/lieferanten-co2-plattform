"""Row and file checks of the ERP files (03 B.1, B.2) and the BOM structure on the merged state;
pure, without the database."""

from __future__ import annotations

import decimal
from decimal import Decimal
from itertools import pairwise

import pytest

from co2platform.calc import bom as calc_bom
from co2platform.calc.bom import MAX_Q
from co2platform.calc.indicators import shown_hotspots
from co2platform.calc.numbers import CALC_CONTEXT
from co2platform.calc.types import ComponentType, HotspotGroup
from co2platform.erp.rows import (
    RESERVED_KEYS,
    BomFile,
    BomState,
    Item,
    PartsFile,
    read_boms,
    read_parts,
    structure_findings,
)
from co2platform.platform.csvio import Finding
from tests.builders import AK_020_BOM, ERP_BOM_HEADER, ERP_PARTS_HEADER, csv_file
from tests.builders import AK_020_PARTS as AK_020


def parts(*lines: str, header: str = ERP_PARTS_HEADER) -> PartsFile:
    return read_parts(csv_file(header, *lines), this_year=2026)


def boms(*lines: str, header: str = ERP_BOM_HEADER) -> BomFile:
    return read_boms(csv_file(header, *lines))


def where(findings: tuple[Finding, ...] | list[Finding]) -> list[tuple[int, str]]:
    return [(finding.line, finding.code) for finding in findings]


def test_ak_020_parts_are_read_with_supplier_and_purchase() -> None:
    read = parts(*AK_020)
    assert read.findings == ()
    product, blank, lid = read.rows
    assert (product.part_no, product.part_type, product.name, product.description) == (
        "PG-4711",
        "product",
        "Pumpengehäuse",
        None,
    )
    assert (blank.kg_per_base_unit, blank.material, blank.supplier_no) == (
        Decimal(10),
        "steel_unalloyed",
        "S-STAHL",
    )
    assert (blank.supplier_name, blank.supplier_country) == ("Stahl S GmbH", "DE")
    assert (blank.purchase_year, blank.annual_quantity, blank.annual_value_eur) == (
        2025,
        Decimal(2400),
        Decimal(86400),
    )
    assert lid.purchase_year is None
    assert "material" in read.present


def test_ak_020_bom_is_read_with_base_quantity_one() -> None:
    read = boms(*AK_020_BOM)
    assert read.findings == ()
    assert [(r.parent_no, r.pos_no, r.component_no, r.quantity) for r in read.rows] == [
        ("PG-4711", 10, "T-ROHLING-ST", Decimal(1)),
        ("PG-4711", 20, "T-DECKEL-AL", Decimal(1)),
    ]
    assert read.base_quantity == {"PG-4711": Decimal(1)}


def test_minimum_header_takes_columns_1_2_3_5_and_names_the_absent_ones() -> None:
    read = parts("TX1;purchased;Teil;H87", header="part_no;part_type;name;base_unit")
    assert read.errors == ()
    assert read.present == frozenset({"part_no", "part_type", "name", "base_unit"})
    absent = [f.column for f in read.findings if f.code == "H_CSV_OPTIONAL_COLUMN_ABSENT"]
    assert absent == [
        "description",
        "kg_per_base_unit",
        "material",
        "supplier_no",
        "supplier_name",
        "supplier_country",
        "supplier_part_no",
        "purchase_year",
        "annual_quantity",
        "annual_value_eur",
    ]


def test_erp_file_type_for_a_bom_file_in_the_parts_field_and_back() -> None:
    wrong_parts = read_parts(csv_file(ERP_BOM_HEADER, AK_020_BOM[0]), this_year=2026)
    assert where(wrong_parts.findings) == [(0, "ERP_FILE_TYPE")]
    assert wrong_parts.findings[0].text == (
        "Falsche Datei im Feld Teilestamm. Teilestamm und Stückliste in das jeweils richtige"
        " Feld legen."
    )
    wrong_bom = read_boms(csv_file(ERP_PARTS_HEADER, AK_020[0]))
    assert where(wrong_bom.findings) == [(0, "ERP_FILE_TYPE")]


@pytest.mark.parametrize(
    ("line", "column", "code"),
    [
        ("TX1;purchased;;;H87;;;;;;;;;", "name", "VAL_REQUIRED"),
        ("#A1;purchased;Teil;;H87;;;;;;;;;", "part_no", "VAL_PATTERN"),
        ("TX1;rohteil;Teil;;H87;;;;;;;;;", "part_type", "VAL_ENUM"),
        ("TX1;purchased;Teil;;STK;;;;;;;;;", "base_unit", "VAL_ENUM"),
        ("TX1;purchased;Teil;;H87;1.000;;;;;;;;", "kg_per_base_unit", "VAL_NUMBER_AMBIGUOUS"),
        ("TX1;purchased;Teil;;H87;1e3;;;;;;;;", "kg_per_base_unit", "VAL_NUMBER_FORMAT"),
        ("TX1;purchased;Teil;;H87;1,1234567;;;;;;;;", "kg_per_base_unit", "VAL_SCALE"),
        ("TX1;purchased;Teil;;H87;0;;;;;;;;", "kg_per_base_unit", "VAL_RANGE"),
        ("TX1;purchased;Teil;;H87;;;S-1;A;de;;;;", "supplier_country", "VAL_COUNTRY"),
        ("TX1;purchased;Teil;;H87;;;;;;;1999;1;", "purchase_year", "VAL_YEAR"),
        ("TX1;purchased;Teil;;H87;;;;;;;2027;1;", "purchase_year", "VAL_YEAR"),
        ("TX1;purchased;Teil;;H87;;;;;;;2025;;1,234", "annual_value_eur", "VAL_SCALE"),
        ("TX1;purchased;Teil;;H87;;;S 1;;;;;;", "supplier_no", "VAL_PATTERN"),
    ],
)
def test_cell_errors_of_ct_b(line: str, column: str, code: str) -> None:
    read = parts(line)
    assert [(f.line, f.column, f.code) for f in read.findings] == [(2, column, code)]
    assert read.rows == ()


def test_val_year_names_the_running_year() -> None:
    (found,) = parts("TX1;purchased;Teil;;H87;;;;;;;1999;1;").findings
    assert found.text == "purchase_year: Geben Sie ein Jahr zwischen 2000 und 2026 ein."


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ("PG-1;product;Produkt;;KGM;;;;;;;;;", "ERP_PRODUCT_UNIT"),
        ("BG-1;assembly;Baugruppe;;H87;;;S-STAHL;;;;;;", "ERP_SUPPLIER_ON_NON_PURCHASED"),
        ("TX1;purchased;Teil;;H87;1;steel_unalloyed;;;;;2025;;", "ERP_PURCHASE_INCOMPLETE"),
        ("TX1;purchased;Teil;;H87;1;steel_unalloyed;;;;;;5;", "ERP_PURCHASE_INCOMPLETE"),
        # K81-02: only purchased parts have purchases; a product or assembly row would plan a
        # purchase that the foreign key of erp_part_purchase refuses at the write
        ("PG-1;product;Pumpe;;H87;;;;;;;2025;100;5000", "ERP_PURCHASE_ON_NON_PURCHASED"),
        ("BG-1;assembly;Baugruppe;;H87;;;;;;;2025;100;5000", "ERP_PURCHASE_ON_NON_PURCHASED"),
    ],
)
def test_row_rules_of_ct_b(line: str, code: str) -> None:
    assert where(parts(line).errors) == [(2, code)]


def test_duplicate_part_names_the_first_line() -> None:
    read = parts("TX1;purchased;Teil;;H87;;;;;;;;;", "TX1;purchased;Teil;;H87;;;;;;;;;")
    assert where(read.errors) == [(3, "ERP_DUPLICATE_PART")]
    assert read.errors[0].text == (
        "Teilenummer doppelt (auch in Zeile 2). Jede Teilenummer nur einmal aufführen."
    )


def test_part_numbers_keep_case_and_leading_zeros() -> None:
    read = parts("0045123;purchased;A;;H87;;;;;;;;;", "45123;purchased;B;;H87;;;;;;;;;")
    assert read.errors == ()


def test_supplier_inconsistent_within_the_file() -> None:
    read = parts(
        "TX1;purchased;Teil;;H87;;;S-NEU;A GmbH;DE;;;;",
        "TX2;purchased;Teil;;H87;;;S-NEU;B GmbH;DE;;;;",
    )
    assert where(read.errors) == [(3, "ERP_SUPPLIER_INCONSISTENT")]
    assert read.errors[0].text == (
        "Lieferant S-NEU hat in Zeile 2 andere Angaben. Name und Land je Lieferant einheitlich"
        " schreiben."
    )


def test_hints_for_weight_material_and_kgm() -> None:
    read = parts(
        "TX1;purchased;Teil;;H87;;steel_unalloyed;;;;;;;",
        "TX2;purchased;Teil;;H87;1;;;;;;;;",
        "TX3;purchased;Blech;;KGM;2;steel_unalloyed;;;;;;;",
    )
    assert read.errors == ()
    assert where(read.findings) == [
        (2, "H_ERP_NO_WEIGHT"),
        (3, "H_ERP_NO_MATERIAL"),
        (4, "H_ERP_KGM_WEIGHT_IGNORED"),
    ]
    assert read.rows[2].kg_per_base_unit is None


def test_columns_15_and_16_are_unknown_and_ignored() -> None:
    read = parts(
        "PG-1;product;Produkt;;H87;DE;",
        header="part_no;part_type;name;description;base_unit;country;supplied_part_no",
    )
    assert read.errors == ()
    unknown = [f.column for f in read.findings if f.code == "H_CSV_UNKNOWN_COLUMN"]
    assert unknown == ["country", "supplied_part_no"]


@pytest.mark.parametrize(
    ("line", "column", "code"),
    [
        ("PG-1;0;T-1;1;H87;", "pos_no", "VAL_RANGE"),
        ("PG-1;10;T-1;0;H87;", "quantity", "VAL_RANGE"),
        ("PG-1;10;T-1;1;STK;", "unit", "VAL_ENUM"),
        ("PG-1;10;T 1;1;H87;", "component_no", "VAL_PATTERN"),
        ("PG-1;10;T-1;1;H87;0", "base_quantity", "VAL_RANGE"),
        ("BG-A;10;BG-A;1;H87;", "component_no", "ERP_SELF_REFERENCE"),
    ],
)
def test_bom_cell_and_row_errors(line: str, column: str, code: str) -> None:
    assert [(f.line, f.column, f.code) for f in boms(line).errors] == [(2, column, code)]


def test_bom_duplicate_position_and_inconsistent_base_quantity() -> None:
    read = boms("PG-1;10;T-1;1;H87;1", "PG-1;10;T-2;1;H87;1", "PG-1;20;T-3;1;H87;2")
    assert where(read.errors) == [(3, "ERP_DUPLICATE_POSITION"), (4, "ERP_BASE_QTY_INCONSISTENT")]


def test_base_quantity_column_may_be_absent() -> None:
    read = boms("PG-1;10;T-1;1;H87", header="parent_no;pos_no;component_no;quantity;unit")
    assert read.errors == ()
    assert read.base_quantity == {"PG-1": Decimal(1)}


ITEMS = {
    "PG-4711": Item("product", "H87", active=True),
    "PG-9000": Item("product", "H87", active=True),
    "BG-A": Item("assembly", "H87", active=True),
    "BG-B": Item("assembly", "H87", active=True),
    "T-ROHLING-ST": Item("purchased", "H87", active=True),
    "T-ALT": Item("purchased", "H87", active=False),
}


def kept(*positions: tuple[int, str], quantity: str = "1", base: str = "1") -> BomState:
    """A BOM of the stock: the positions in H87, all with one quantity."""
    return BomState(
        Decimal(base), tuple((pos, child, Decimal(quantity), "H87") for pos, child in positions)
    )


def structure(
    file_rows: str | tuple[str, ...], stock: dict[str, BomState] | None = None
) -> list[tuple[int, str]]:
    read = boms(*((file_rows,) if isinstance(file_rows, str) else file_rows))
    assert read.errors == ()
    return where(structure_findings(ITEMS, read, stock or {}))


def test_ak_020_structure_has_no_findings_but_names_boms_missing() -> None:
    found = structure("PG-4711;10;T-ROHLING-ST;1;H87;1")
    assert found == [
        (0, "H_ERP_ASSEMBLY_NO_BOM"),
        (0, "H_ERP_ASSEMBLY_NO_BOM"),
        (0, "H_ERP_PRODUCT_NO_BOM"),
    ]


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ("T-ROHLING-ST;10;BG-A;1;H87;1", "ERP_UNKNOWN_PARENT"),
        ("PG-4711;10;TX9;1;H87;1", "ERP_UNKNOWN_COMPONENT"),
        ("PG-4711;10;T-ALT;1;H87;1", "ERP_UNKNOWN_COMPONENT"),
        ("PG-4711;10;PG-9000;1;H87;1", "ERP_COMPONENT_IS_PRODUCT"),
        ("PG-4711;10;T-ROHLING-ST;1;KGM;1", "ERP_UNIT_MISMATCH"),
    ],
)
def test_stock_rules_on_the_merged_state(line: str, code: str) -> None:
    errors = [found for found in structure(line) if not found[1].startswith("H_")]
    assert errors == [(2, code)]


def test_unit_mismatch_text_names_both_units() -> None:
    read = boms("PG-4711;10;T-ROHLING-ST;1;KGM;1")
    (found,) = [f for f in structure_findings(ITEMS, read, {}) if not f.is_hint]
    assert found.text == (
        "Einheit KGM passt nicht zur Basiseinheit H87 des Teils. Menge in H87 umrechnen."
    )


def test_bom_cycle_over_file_and_stock_shows_the_path() -> None:
    read = boms("BG-A;10;BG-B;1;H87;1")
    found = structure_findings(ITEMS, read, {"BG-B": kept((10, "BG-A"))})
    (cycle,) = [f for f in found if f.code == "ERP_BOM_CYCLE"]
    assert cycle.text == "Zyklus: BG-A \u203a BG-B \u203a BG-A. Stückliste korrigieren."


def test_bom_too_deep_counts_more_than_twenty_levels() -> None:
    items = {
        "PG-1": Item("product", "H87", active=True),
        **{f"BG-{n}": Item("assembly", "H87", active=True) for n in range(21)},
        "T-1": Item("purchased", "H87", active=True),
    }
    chain = ["PG-1", *(f"BG-{n}" for n in range(21)), "T-1"]
    lines = tuple(f"{parent};10;{child};1;H87;1" for parent, child in pairwise(chain))
    found = structure_findings(items, boms(*lines), {})
    assert [f.code for f in found] == ["ERP_BOM_TOO_DEEP"]
    assert found[0].text == "Mehr als 20 Ebenen ab PG-1."
    ok = structure_findings(items, boms(*lines[1:]), {"PG-1": kept((10, "T-1"))})
    assert [f.code for f in ok] == []


def test_discontinued_part_in_a_kept_bom_is_a_hint() -> None:
    read = boms("PG-9000;10;T-ROHLING-ST;1;H87;1")
    found = structure_findings(
        ITEMS,
        read,
        {
            "PG-4711": kept((10, "T-ALT")),
            "BG-A": kept((10, "T-ROHLING-ST")),
            "BG-B": kept((10, "T-ROHLING-ST")),
        },
    )
    assert [(f.code, f.text) for f in found] == [
        (
            "H_ERP_DISCONTINUED_IN_USE",
            "Teil T-ALT entfällt, steht aber noch in PG-4711/10; die Position wird nicht"
            " berechenbar.",
        )
    ]


def test_k81_02_purchase_on_a_product_names_the_column_and_says_what_to_do() -> None:
    (found,) = parts("PG-1;product;Pumpe;;H87;;;;;;;2025;100;5000").errors
    assert (found.line, found.column, found.value) == (2, "purchase_year", "2025")
    assert found.text == (
        "Nur Kaufteile haben Einkaufsdaten. purchase_year, annual_quantity und annual_value_eur"
        " leeren oder part_type prüfen."
    )


def test_k81_02_a_purchase_on_a_purchased_part_stays_valid() -> None:
    assert parts("TX1;purchased;Teil;;H87;1;steel_unalloyed;;;;;2025;100;5000").errors == ()


@pytest.mark.parametrize("key", sorted(RESERVED_KEYS))
def test_k81_05_a_reserved_key_is_no_part_number(key: str) -> None:
    (found,) = parts(f"{key};purchased;Teil;;H87;;;;;;;;;").errors
    assert (found.line, found.column, found.code) == (2, "part_no", "ERP_RESERVED_KEY")
    assert found.text == (
        f"{key} ist ein reservierter Schlüssel des Rechenkerns und als Nummer nicht zulässig."
        " Andere Nummer vergeben."
    )
    assert where(boms(f"{key};10;T-1;1;H87;1").errors) == [(2, "ERP_RESERVED_KEY")]
    assert where(boms(f"PG-1;10;{key};1;H87;1").errors) == [(2, "ERP_RESERVED_KEY")]


def test_k81_05_only_the_exact_key_is_reserved_and_add_prefix_fails_the_pattern() -> None:
    assert (
        parts("rest;purchased;Teil;;H87;;;;;;;;;", "REST-2;purchased;Teil;;H87;;;;;;;;;").errors
        == ()
    )
    assert where(parts("ADD:1;purchased;Teil;;H87;;;;;;;;;").errors) == [(2, "VAL_PATTERN")]


def test_k81_05_the_reserved_keys_match_the_keys_the_core_writes() -> None:
    """05 2.8: the core exports no list; the group keys it writes must be in ours."""
    group = HotspotGroup(
        key="A", emissions=Decimal(1), share=None, cum=None, pareto80=None, boundaries=""
    )
    rest = shown_hotspots((group, group), Decimal(2), 1)[-1]
    assert rest.key in RESERVED_KEYS
    assert ComponentType.SUPPLIER_PCF.value in RESERVED_KEYS


QUANTITY_ITEMS = {
    **ITEMS,
    "BG-C": Item("assembly", "H87", active=True),
}


def too_large(found: list[Finding]) -> list[str]:
    return [f.text for f in found if f.code == "ERP_BOM_QUANTITY_TOO_LARGE"]


def test_k81_01_a_quantity_over_the_limit_of_the_core_is_an_error_with_the_path() -> None:
    """K81 example: every quantity is at most 10^6, the resolved one is 10^15 (05 11.7)."""
    read = boms(
        "PG-4711;10;BG-A;1000000;H87;1",
        "BG-A;10;BG-B;1000000;H87;1",
        "BG-B;10;T-ROHLING-ST;1000;H87;1",
    )
    found = structure_findings(ITEMS, read, {})
    assert [f.code for f in found if not f.is_hint] == ["ERP_BOM_QUANTITY_TOO_LARGE"]
    assert too_large(found) == [
        "Menge von T-ROHLING-ST ab PG-4711 (Position 10/10/10) übersteigt 1.000.000.000."
        " Mengen oder Basismengen in den Stücklisten korrigieren."
    ]


def test_k81_01_the_limit_itself_still_passes_and_one_step_more_fails() -> None:
    assert Decimal(10) ** 9 == MAX_Q
    exact = boms("PG-4711;10;BG-A;1000000;H87;1", "BG-A;10;T-ROHLING-ST;1000;H87;1")
    assert too_large(structure_findings(ITEMS, exact, {})) == []
    over = boms("PG-4711;10;BG-A;1000000;H87;1", "BG-A;10;T-ROHLING-ST;1001;H87;1")
    assert len(too_large(structure_findings(ITEMS, over, {}))) == 1


def test_k81_01_the_base_quantity_divides_the_resolved_quantity() -> None:
    read = boms("PG-4711;10;BG-A;1000000;H87;1", "BG-A;10;T-ROHLING-ST;1000000;H87;1000")
    assert too_large(structure_findings(ITEMS, read, {})) == []


def test_r6b_05_the_resolution_of_the_check_runs_in_the_calculation_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[int, str]] = []
    resolve = calc_bom.resolve

    def recording(*args: object, **kwargs: object) -> object:
        context = decimal.getcontext()
        seen.append((context.prec, context.rounding))
        return resolve(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("co2platform.erp.rows.resolve", recording)
    read = boms("PG-4711;10;BG-A;2;H87;3", "BG-A;10;T-ROHLING-ST;5;H87;7")
    structure_findings(ITEMS, read, {})
    assert seen == [(CALC_CONTEXT.prec, CALC_CONTEXT.rounding)]


def test_k81_01_the_kept_stock_quantities_count_with_the_file_rows() -> None:
    read = boms("PG-4711;10;BG-A;1000000;H87;1")
    stock = {"BG-A": kept((10, "T-ROHLING-ST"), quantity="1001")}
    assert len(too_large(structure_findings(ITEMS, read, stock))) == 1


def test_k81_01_a_part_over_the_limit_is_reported_once_per_product() -> None:
    read = boms(
        "PG-4711;10;BG-A;1000000;H87;1",
        "PG-4711;20;BG-B;1000000;H87;1",
        "BG-A;10;T-ROHLING-ST;1001;H87;1",
        "BG-B;10;T-ROHLING-ST;1001;H87;1",
    )
    assert len(too_large(structure_findings(ITEMS, read, {}))) == 1


def chain(length: int) -> tuple[dict[str, Item], tuple[str, ...]]:
    """PG-1 over `length` assemblies BG-0 to BG-n and the part T-1, one position each."""
    items = {
        "PG-1": Item("product", "H87", active=True),
        **{f"BG-{n}": Item("assembly", "H87", active=True) for n in range(length)},
        "T-1": Item("purchased", "H87", active=True),
    }
    names = ["PG-1", *(f"BG-{n}" for n in range(length)), "T-1"]
    return items, tuple(f"{parent};10;{child};1;H87;1" for parent, child in pairwise(names))


def test_k81_04_a_chain_of_1200_assemblies_is_too_deep_and_no_exception() -> None:
    items, lines = chain(1200)
    found = structure_findings(items, boms(*lines), {})
    assert [f.code for f in found] == ["ERP_BOM_TOO_DEEP"]
    assert found[0].text == "Mehr als 20 Ebenen ab PG-1."


def test_k81_04_a_cycle_through_1200_assemblies_is_found_without_recursion() -> None:
    items, lines = chain(1200)
    closing = (*lines[:-1], "BG-1199;10;BG-0;1;H87;1")
    found = structure_findings(items, boms(*closing), {})
    (cycle,) = [f for f in found if f.code == "ERP_BOM_CYCLE"]
    assert cycle.text.startswith("Zyklus: BG-0 \u203a BG-1 \u203a BG-2")
    assert cycle.text.endswith("BG-1199 \u203a BG-0. Stückliste korrigieren.")
