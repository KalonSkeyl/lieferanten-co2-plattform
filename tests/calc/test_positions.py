"""Positions of the reference cases without the engine (T3a): golden rows of 05 14, the reasons of
unusable datasets (D3), check points of 05 2.6.3, the dataset index of the run state."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from co2platform.calc.codes import Code
from co2platform.calc.formulas import context, details, position
from co2platform.calc.selection import Candidates, candidates
from co2platform.calc.types import (
    Dataset,
    DetailCode,
    InputLine,
    LineKind,
    Origin,
    Part,
    Position,
    Unusable,
)
from tests.calc.builders import (
    EVIDENCE,
    T26,
    bom,
    comp_line,
    dataset,
    hybrid_version,
    master,
    mat_line,
    params,
    part,
    pcf_version,
    product,
    site,
    suppliers,
)
from tests.calc.cases import (
    DS0099,
    DS0101,
    LINES0101,
    PARTS3,
    PRODUCT_INPUTS,
    SITE0101,
    positions_of,
    r3,
    r12,
    run_context,
)
from tests.calc.golden_positions import GOLDEN_POSITIONS


def detail_text(detail: DetailCode) -> str:
    where = [detail.dataset_id] if detail.dataset_id else []
    where += [f"Zeile {detail.line_no}"] if detail.line_no else []
    return f"{detail.code}" + (f" ({', '.join(where)})" if where else "")


def describe(pos: Position) -> str:
    """The columns path, part, main code, E_k, F_k, V_k and detail codes of 05 14."""
    path = "/".join(str(n) for n in pos.path)
    figures = "- - -"
    if pos.origin is not Origin.NOT_CALCULABLE:
        assert pos.compare_value is not None
        figures = f"{pos.emissions:.6f} {pos.site_emissions:.6f} {pos.compare_value:.6f}"
    text = ", ".join(detail_text(d) for d in details(pos)) or "-"
    return f"{path} {pos.part_id} {pos.main} | {figures} | {text}"


@pytest.mark.parametrize("name", sorted(GOLDEN_POSITIONS))
def test_positions_match_the_tables_of_05_14(name: str) -> None:
    inputs, prm = PRODUCT_INPUTS[name]()
    assert [describe(p) for p in positions_of(inputs, prm)] == list(GOLDEN_POSITIONS[name])


def test_unit_mismatch_leaf_keeps_the_other_position() -> None:
    wrong = bom("PG-4711", "1", (10, "T-ROHLING-ST", "1", "KGM"), (20, "T-DECKEL-AL", "1", "H87"))
    found = positions_of(r12(boms=(wrong,)), params())
    # 05 14 Code -> test type NC_UNIT_MISMATCH: R1 with position 10 in KGM; position 20 as in R1
    assert [describe(p) for p in found] == [
        "10 T-ROHLING-ST NC_UNIT_MISMATCH | - - - | -",
        "20 T-DECKEL-AL EST_NO_DATASET | 20.000000 0.000000 20.000000 | -",
    ]


def test_material_producer_adds_the_input_equals_output_warning() -> None:
    first = positions_of(*r3(DS0101, producer=True))[0]
    # 05 14 Code -> test type W_HYB_INPUT_EQUALS_OUTPUT: R3 with S-B a material producer;
    # the code sits at position 10, the value stays 19.000000 as in R3
    assert Code.W_HYB_INPUT_EQUALS_OUTPUT in [d.code for d in details(first)]
    assert (first.main, first.emissions) == (Code.OK_SUPPLIER_HYBRID, D("19.000000"))


def test_detail_codes_in_stored_order() -> None:
    rows = positions_of(*PRODUCT_INPUTS["R5"]())
    # 05 10.1: REJ_* first, then the reason unless it is the main code, then the rest
    assert [(d.code, d.dataset_id) for d in details(rows[2])] == [
        (Code.REJ_EXPIRED, "DS-0302"),
        (Code.W_GWP_UNKNOWN, None),
    ]
    assert [d.code for d in details(rows[0])] == [
        Code.REJ_NOT_APPROVED,
        Code.EST_DS_NOT_APPROVED,
    ]  # 05 14 R5: T-HALTER is NC_NO_WEIGHT, the reason stays a detail code
    fallback = positions_of(*PRODUCT_INPUTS["R10"]())
    assert [(d.code, d.line_no) for d in details(fallback[0])][:2] == [
        (Code.EST_LINE_FALLBACK, 2),
        (Code.EST_LINE_FALLBACK, 3),
    ]  # 05 14 R10: lines 2 and 3
    unusable = positions_of(*PRODUCT_INPUTS["R14"]())
    assert [d.code for d in details(unusable[0])][:2] == [
        Code.DS_UNIT_MISMATCH,
        Code.DS_SS_NO_MASS,
    ]  # 05 14 R14: DS-1403 before DS-1401


def test_unconfirmed_check_points_are_named_as_reasons() -> None:
    hybrid = positions_of(*PRODUCT_INPUTS["R15-U"]())[0]
    # 05 2.6.3 and 05 14 R15: line 1 is customer-supplied (I_CUSTOMER_SUPPLIED, line 1), the
    # remaining mass 1.2 kg is below w_p 5.0 kg (W_HYB_MASS_BELOW_PART); no confirmations (D3)
    assert hybrid.unusable == (
        Unusable(
            code=Code.DS_INVALID,
            dataset_id="DS-1501",
            line_no=None,
            reasons=(
                DetailCode(code=Code.I_CUSTOMER_SUPPLIED, dataset_id="DS-1501", line_no=1),
                DetailCode(code=Code.W_HYB_MASS_BELOW_PART, dataset_id="DS-1501", line_no=None),
            ),
        ),
    )
    pcf = positions_of(*PRODUCT_INPUTS["R15-AU"]())[0]
    # 05 14 R15-AU: (I_CUSTOMER_SUPPLIED_IN_PCF, -) is the unconfirmed check point
    assert [u.reasons for u in pcf.unusable] == [
        (DetailCode(code=Code.I_CUSTOMER_SUPPLIED_IN_PCF, dataset_id="DS-1501", line_no=None),)
    ]
    plain = positions_of(*PRODUCT_INPUTS["R14"]())[0]
    assert [u.reasons for u in plain.unusable] == [(), ()]  # no check point: no reason


@pytest.mark.parametrize(
    ("mass", "used"), [("0.6", False), ("1.0", True)], ids=["below_one_kg", "exactly_one_kg"]
)
def test_kgm_part_weighs_one_kilogram_for_the_mass_balance(mass: str, used: bool) -> None:
    block = site(2025, "0.1", rest="0.2")
    ds = dataset(
        "DS-KG",
        "T-KG",
        "S-K",
        2025,
        hybrid_version((mat_line("steel_unalloyed", mass),), block, "KGM"),
    )
    parts = (part("T-KG", unit="KGM", mat="steel_unalloyed", s="S-K"),)
    root = bom("P", "1", (10, "T-KG", "1", "KGM"))
    inputs = product("P", (root,), master(T26, parts, (ds,), suppliers("S-K")))
    found = positions_of(inputs, params())[0]
    # 05 2.4: w_p of a KGM part is fixed 1; 05 6.2: W_HYB_MASS_BELOW_PART at sum of masses < w_p
    assert (found.main is Code.OK_SUPPLIER_HYBRID) is used
    reasons = [r.code for u in found.unusable for r in u.reasons]
    assert reasons == ([] if used else [Code.W_HYB_MASS_BELOW_PART])
    assert (found.main is Code.EST_DS_UNUSABLE) is not used


def test_line_without_factor_makes_the_candidate_unusable() -> None:
    lines = (*LINES0101, mat_line("hydraulic_oil", "0.1"))
    broken = replace(DS0101, versions=(hybrid_version(lines, SITE0101),))
    data = master(T26, PARTS3, (broken, DS0099), suppliers("S-B", "S-C"), evidence=EVIDENCE)
    ctx = context(data, T26, params(), pcf_end=date(2025, 12, 31), pcf_start=None)
    found = position(ctx, PARTS3[0], D(2), (10,), product_country=None, scope_parts=frozenset())
    # 05 14 Code -> test type DS_LINE_NO_FACTOR: R3 with a third material line hydraulic_oil 0.1 kg
    # in DS-0101 (no factor); without s_P (Scope 3 order |B - Y|) DS-0101 comes first and
    # DS-0099 is used
    assert found.unusable == (
        Unusable(code=Code.DS_LINE_NO_FACTOR, dataset_id="DS-0101", line_no=3),
    )
    assert (found.main, found.dataset) == (Code.OK_SUPPLIER_HYBRID, ("DS-0099", 1))


@pytest.mark.parametrize("name", ["R3-E", "R5", "R12-g", "R14"])
def test_dataset_index_selects_like_the_full_scan(name: str) -> None:
    inputs, prm = PRODUCT_INPUTS[name]()
    ctx = run_context(inputs, prm)

    def select(item: Part, datasets: tuple[Dataset, ...]) -> Candidates:
        return candidates(
            item,
            item.supplier_id,
            datasets,
            run_year=prm.run_year,
            cutoff=prm.cutoff,
            cutoff_date=prm.cutoff_date,
            period_start=ctx.pcf_start,
        )

    for item in inputs.master.parts:
        indexed = select(item, ctx.datasets_by_part.get(item.part_id, ()))
        assert indexed == select(item, inputs.master.datasets)


def test_dataset_index_keeps_the_input_order() -> None:
    inputs, prm = PRODUCT_INPUTS["R3-E"]()
    ctx = run_context(inputs, prm)
    # r3(DS0101, DS0099) hands the datasets over in this order; the index must not sort them
    assert [ds.dataset_id for ds in ctx.datasets_by_part["T-WELLE"]] == ["DS-0101", "DS-0099"]
    assert "T-LDECKEL" not in ctx.datasets_by_part


def hybrid_x(*lines: InputLine) -> Dataset:
    """DS-X: trading goods without a site block, so only the input lines decide."""
    return dataset("DS-X", "T-X", "S-X", 2025, hybrid_version(lines))


COMPONENT, MATERIAL = LineKind.COMPONENT, LineKind.MATERIAL
STEEL_X = "steel_unalloyed"


@pytest.mark.parametrize(
    ("ds", "valid"),
    [
        # 05 2.6.2 (Z. 182) pieces_per_unit is required; 6.2 (Z. 494): never silently 0
        (hybrid_x(InputLine(kind=COMPONENT, upstream_pcf=D(5))), False),
        # 05 2.6.2 (Z. 181) material line: material_key and mass_kg_per_unit are required
        (hybrid_x(InputLine(kind=MATERIAL, mass_kg=D(1))), False),
        (hybrid_x(InputLine(kind=MATERIAL, material_key=STEEL_X)), False),
        # 05 2.6.2 (Z. 178): input list with at least one line
        (hybrid_x(), False),
        # 05 11.7 (Z. 1029): supplier values incl. upstream_pcf <= 1 000 000
        (dataset("DS-X", "T-X", "S-X", 2025, pcf_version("1000000", declared="H87")), True),
        (dataset("DS-X", "T-X", "S-X", 2025, pcf_version("1000000.000001", declared="H87")), False),
        (hybrid_x(comp_line("1", upstream="1000000")), True),
        (hybrid_x(comp_line("1", upstream="1000000.000001")), False),
        # 05 11.7 (Z. 1027): material mass, pieces and mass_kg_per_piece per unit <= 100 000
        (hybrid_x(mat_line(STEEL_X, "100000")), True),
        (hybrid_x(mat_line(STEEL_X, "100000.000001")), False),
        (hybrid_x(comp_line("100000", upstream="1")), True),
        (hybrid_x(comp_line("100000.000001", upstream="1")), False),
        (hybrid_x(comp_line("1", key=STEEL_X, kg="100000.000001")), False),
        # 05 11.6 (Z. 1020) and 2.6.2 (Z. 182): pieces_per_unit > 0
        (hybrid_x(comp_line("0", upstream="5")), False),
    ],
    ids=[
        "pieces_missing",
        "material_key_missing",
        "material_mass_missing",
        "no_lines",
        "pcf_at_limit",
        "pcf_over_limit",
        "upstream_at_limit",
        "upstream_over_limit",
        "mass_at_limit",
        "mass_over_limit",
        "pieces_at_limit",
        "pieces_over_limit",
        "mass_per_piece_over_limit",
        "pieces_zero",
    ],
)
def test_required_fields_and_limits_make_the_version_invalid(ds: Dataset, valid: bool) -> None:
    parts = (part("T-X", mat=STEEL_X, s="S-X"),)
    root = bom("P", "1", (10, "T-X", "1", "H87"))
    inputs = product("P", (root,), master(T26, parts, (ds,), suppliers("S-X")))
    found = positions_of(inputs, params())[0]
    # 05 2.14 Nr. 6 (Z. 293): a missing required field or a value over 05 11.7 is DS_INVALID;
    # 05 names no detail code for it, so the reasons stay empty (Plan P04 D3)
    invalid = (Unusable(code=Code.DS_INVALID, dataset_id="DS-X", line_no=None),)
    assert (found.dataset, found.unusable) == ((("DS-X", 1), ()) if valid else (None, invalid))
