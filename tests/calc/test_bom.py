"""BOM resolution of 05 4 with the limits of 05 11.7, checked before the resolution."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

from co2platform.calc.bom import BomAbort, Leaf, invalid_input, resolve
from co2platform.calc.codes import Code
from co2platform.calc.types import Bom, Part, ProductResult, ProductRunInput, RunFailure
from tests.calc.builders import (
    BOMS7U,
    DS0001,
    LS,
    MT,
    PARTS4,
    PARTS7U,
    ROOT4,
    TR7,
    bom,
    boms7p,
    manual,
    master,
    part,
    product,
    with_rows,
)
from tests.calc.cases import r4, r12
from tests.calc.runs import outcome as run_outcome


def outcome(
    boms: tuple[Bom, ...], parts: tuple[Part, ...], root: str
) -> tuple[Leaf, ...] | BomAbort:
    return resolve(root, {b.bom_id: b for b in boms}, {p.part_id: p for p in parts})


def leaves(boms: tuple[Bom, ...], parts: tuple[Part, ...], root: str) -> tuple[Leaf, ...]:
    result = outcome(boms, parts, root)
    assert isinstance(result, tuple), result
    return result


def test_r4_quantities_follow_path_products() -> None:
    found = leaves((ROOT4, MT, LS), PARTS4, "P-200")
    got = [("/".join(map(str, leaf.path)), str(leaf.quantity)) for leaf in found]
    assert got == [
        ("10/10", "1.200000000"),  # 05 14 R4: 1 x 1.2 / (1 x 1)
        ("10/20", "4.000000000"),  # 05 14 R4: 1 x 4 / (1 x 1)
        ("20/10", "3.000000000"),  # 05 14 R4: 2 x 15 / (1 x 10)
        ("20/20", "1.600000000"),  # 05 14 R4: 2 x 8 / (1 x 10)
        ("30", "0.500000000"),  # 05 14 R4
        ("40", "0.400000000"),  # 05 14 R4
        ("50", "6.000000000"),  # 05 14 R4
    ]


def test_r4w_base_quantity_two_halves_every_quantity() -> None:
    found = leaves((replace(ROOT4, base_quantity=Decimal(2)), MT, LS), PARTS4, "P-200")
    # 05 14 R4-W: 1.2 / 2, 4 / 2, 30 / 20
    assert [str(leaf.quantity) for leaf in found][:3] == [
        "0.600000000",
        "2.000000000",
        "1.500000000",
    ]


def test_r4z_cycle_aborts_with_the_path() -> None:
    mt = with_rows(MT, (30, "BG-LS", "1", "H87"))
    ls = with_rows(LS, (30, "BG-MT", "1", "H87"))
    # 05 14 R4-Z: BG-MT -> BG-LS -> BG-MT, path 10/30/30, no PCF
    assert outcome((ROOT4, mt, ls), PARTS4, "P-200") == BomAbort(
        code=Code.BOM_CYCLE, path="10/30/30"
    )


def test_r7_underflow_and_eight_exact_levels() -> None:
    found = leaves(BOMS7U, PARTS7U, "P-710")
    # 05 14 R7-U: q = DIV_9(1, 1000^4) = 0 -> NC_QTY_UNDERFLOW
    assert (found[0].quantity, found[0].code) == (None, Code.NC_QTY_UNDERFLOW)
    # 05 14 R7-D: q = DIV_9(1 x 3, 3 x 1) = 1
    assert leaves(BOMS7U, PARTS7U, "P-720")[0].quantity == Decimal("1.000000000")
    boms, parts = boms7p()
    # 05 14 R7-P: q = DIV_9(product of 8 quantities, product of 8 bases) = 0.000000001
    assert leaves(boms, parts, "P-730")[0].quantity == Decimal("0.000000001")


@pytest.mark.parametrize(("depth", "code"), [(20, None), (21, Code.BOM_TOO_DEEP)])
def test_depth_limit_is_20_levels(depth: int, code: Code | None) -> None:
    names = [f"L{i}" for i in range(depth)]
    rows = [names[i + 1] if i + 1 < depth else "T" for i in range(depth)]
    boms = tuple(bom(n, "1", (10, rows[i], "1", "H87")) for i, n in enumerate(names))
    parts = (*(part(n, bom=n) for n in names[1:]), part("T", w="1", mat="test_r7"))
    found = outcome(boms, parts, "L0")
    assert (found.code if isinstance(found, BomAbort) else None) is code  # 05 4, 11.7


@pytest.mark.parametrize(("count", "code"), [(10000, None), (10001, Code.BOM_TOO_MANY_POSITIONS)])
def test_position_limit_is_10000(count: int, code: Code | None) -> None:
    rows = tuple((n, "T", "1", "H87") for n in range(1, count + 1))
    found = outcome((bom("P", "1", *rows),), (part("T", w="1", mat="test_r7"),), "P")
    assert (found.code if isinstance(found, BomAbort) else None) is code  # 05 4, 11.7


@pytest.mark.parametrize(("limit", "code"), [(4, None), (3, Code.BOM_TOO_MANY_POSITIONS)])
def test_empty_assembly_at_the_end_counts_as_a_leaf(limit: int, code: Code | None) -> None:
    rows = [(n, "T", "1", "H87") for n in (10, 20, 30)] + [(40, "BG-LS", "1", "H87")]
    boms = {"P": bom("P", "1", *rows), "BG-LS": bom("BG-LS", "1")}
    parts = {p.part_id: p for p in (part("T", w="1", mat="test_r7"), part("BG-LS", bom="BG-LS"))}
    found = resolve("P", boms, parts, max_positions=limit)
    # 05 4 item 7: every leaf counts, also one with an NC code (here NC_ASSEMBLY_EMPTY)
    assert (found.code if isinstance(found, BomAbort) else None) is code


def test_position_codes_of_section_4() -> None:
    unit = with_rows(
        replace(MT, positions=()), (10, "T-PROFIL", "1.2", "KGM"), (20, "X", "1", "H87")
    )
    empty = bom("BG-LS", "10")
    found = leaves((ROOT4, unit, empty), PARTS4, "P-200")
    # 05 4: unit differs from the base unit; unknown part; assembly without positions
    assert [(leaf.path, leaf.code) for leaf in found][:3] == [
        ((10, 10), Code.NC_UNIT_MISMATCH),
        ((10, 20), Code.NC_PART_UNKNOWN),
        ((20,), Code.NC_ASSEMBLY_EMPTY),
    ]
    assert outcome((bom("P-200", "1"),), PARTS4, "P-200") == BomAbort(
        code=Code.BOM_EMPTY_ROOT, path=None
    )


@pytest.mark.parametrize(
    ("base", "quantity", "invalid"),
    [("1", "1000000", False), ("1", "1000001", True), ("0", "1", True), ("1000001", "1", True)],
)
def test_quantities_outside_05_11_7_are_invalid_input(
    base: str, quantity: str, invalid: bool
) -> None:
    root = bom("P", base, (10, "T", quantity, "H87"))
    assert invalid_input({"P": root}) is invalid  # 05 11.7: 0 < quantity <= 1 000 000


CYCLE_MT = with_rows(MT, (30, "BG-LS", "2000000", "H87"))
CYCLE_LS = with_rows(LS, (30, "BG-MT", "1", "H87"))


@pytest.mark.parametrize(
    "inputs",
    [
        # 05 2.3 (Z. 94): base_quantity > 0, at the root and in a sub BOM
        r4(root=replace(ROOT4, base_quantity=Decimal(0))),
        r4(ls=replace(LS, base_quantity=Decimal(0))),
        # 05 11.7 (Z. 1025): quantity <= 1 000 000, checked before the cycle (05 2.14 Z. 293)
        r4(mt=CYCLE_MT, ls=CYCLE_LS),
        # 05 2.3 (Z. 96): pos_no is an integer > 0 and unique per BOM
        r4(root=with_rows(ROOT4, (50, "T-PROFIL", "1", "MTR"))),
        r4(mt=with_rows(MT, (0, "T-SCHRAUBE", "1", "H87"))),
    ],
    ids=["root_base_0", "sub_base_0", "quantity_and_cycle", "pos_no_twice", "pos_no_0"],
)
def test_bom_values_are_checked_before_the_resolution(inputs: ProductRunInput) -> None:
    # 05 10.4 (Z. 946): faulty BOMs end the run with RUN_INVALID_INPUT, no product result
    assert run_outcome(inputs) == RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)


@pytest.mark.parametrize(("value", "valid"), [("1000000", True), ("1000000.000001", False)])
def test_additional_component_limit_of_05_11_7(value: str, valid: bool) -> None:
    adds = (manual("Z-OWN", value, 2025),)
    result = run_outcome(r12(DS0001, adds=adds))
    # 05 11.7 (Z. 1029): Zusatzkomponente <= 1 000 000; 05 10.4 (Z. 946): RUN_INVALID_INPUT
    assert isinstance(result, ProductResult) is valid
    if not valid:
        assert result == RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)


@pytest.mark.parametrize(("inner", "valid"), [("1000", True), ("1001", False)])
def test_q_k_limit_is_checked_after_the_resolution(inner: str, valid: bool) -> None:
    parts = (part("BG", bom="BG"), part("T", w="1", mat="test_r7"))
    boms = (bom("P", "1", (10, "BG", "1000000", "H87")), bom("BG", "1", (10, "T", inner, "H87")))
    result = run_outcome(product("P", boms, master(TR7, parts)))
    # 05 11.7 (Z. 1026): q_k <= 10^9; q_k = 1 000 000 x 1000 = 10^9 is allowed, x 1001 is not
    assert isinstance(result, ProductResult) is valid
    if not valid:
        assert result == RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)
