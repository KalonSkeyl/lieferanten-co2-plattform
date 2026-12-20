"""BOM resolution of 05 4: depth-first, exact path products, one division per leaf."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from co2platform.calc.codes import Code
from co2platform.calc.numbers import QUANTITY_SCALE, div
from co2platform.calc.types import Bom, BomPosition, Part, PartType

MAX_DEPTH = 20
MAX_POSITIONS = 10000
MAX_QUANTITY = Decimal(1000000)
MAX_Q = Decimal(1000000000)


@dataclass(frozen=True, slots=True, kw_only=True)
class Leaf:
    path: tuple[int, ...]
    part_id: str
    unit: str
    quantity: Decimal | None
    code: Code | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BomAbort:
    code: Code
    path: str | None


def _pos_no(pos: BomPosition) -> int:
    return pos.pos_no


def _path_text(path: tuple[int, ...]) -> str:
    return "/".join(str(n) for n in path)


@dataclass(slots=True)
class _Walk:
    boms: dict[str, Bom]
    parts: dict[str, Part]
    max_positions: int
    leaves: list[tuple[tuple[int, ...], str, str, Decimal, Decimal, Code | None]]
    abort: BomAbort | None = None

    def leaf(
        self,
        path: tuple[int, ...],
        pos: BomPosition,
        num: Decimal,
        den: Decimal,
        code: Code | None,
    ) -> None:
        """Every leaf counts, also one with an NC code (05 4 item 7)."""
        self.leaves.append((path, pos.part_id, pos.unit, num, den, code))
        if len(self.leaves) > self.max_positions:
            self.abort = BomAbort(code=Code.BOM_TOO_MANY_POSITIONS, path=None)

    def walk(
        self,
        bom: Bom,
        path: tuple[int, ...],
        num: Decimal,
        den: Decimal,
        stack: tuple[str, ...],
        depth: int,
    ) -> None:
        for pos in sorted(bom.positions, key=_pos_no):
            if self.abort is not None:
                return
            here = (*path, pos.pos_no)
            qn, qd = num * pos.quantity, den * bom.base_quantity
            part = self.parts.get(pos.part_id)
            sub = self.boms.get(part.bom_id or "") if part is not None else None
            if part is None:
                self.leaf(here, pos, qn, qd, Code.NC_PART_UNKNOWN)
            elif pos.unit != part.base_unit:
                self.leaf(here, pos, qn, qd, Code.NC_UNIT_MISMATCH)
            elif part.part_type is PartType.ASSEMBLY:
                if part.part_id in stack:
                    self.abort = BomAbort(code=Code.BOM_CYCLE, path=_path_text(here))
                elif sub is None or not sub.positions:
                    self.leaf(here, pos, qn, qd, Code.NC_ASSEMBLY_EMPTY)
                elif depth + 1 > MAX_DEPTH:
                    self.abort = BomAbort(code=Code.BOM_TOO_DEEP, path=_path_text(here))
                else:
                    self.walk(sub, here, qn, qd, (*stack, part.part_id), depth + 1)
            else:
                self.leaf(here, pos, qn, qd, None)


def resolve(
    root_bom_id: str,
    boms: dict[str, Bom],
    parts: dict[str, Part],
    *,
    max_positions: int = MAX_POSITIONS,
) -> tuple[Leaf, ...] | BomAbort:
    """Leaves in path order with q_k = DIV_9(product of x, product of b) (05 4).

    `max_positions` is the limit of 05 11.7; only tests pass a smaller one.
    """
    root = boms.get(root_bom_id)
    if root is None or not root.positions:
        return BomAbort(code=Code.BOM_EMPTY_ROOT, path=None)
    state = _Walk(boms=boms, parts=parts, max_positions=max_positions, leaves=[])
    state.walk(root, (), Decimal(1), Decimal(1), (), 1)
    if state.abort is not None:
        return state.abort
    out: list[Leaf] = []
    for path, part_id, unit, num, den, code in state.leaves:
        q = None if code is not None else div(num, den, QUANTITY_SCALE)
        if q is not None and q == 0:
            code, q = Code.NC_QTY_UNDERFLOW, None
        out.append(Leaf(path=path, part_id=part_id, unit=unit, quantity=q, code=code))
    return tuple(out)


def _bom_invalid(bom: Bom) -> bool:
    """05 2.3 and 11.7 for one BOM: base_quantity and quantity in (0, 1 000 000], pos_no > 0 and
    unique per BOM."""
    if not Decimal(0) < bom.base_quantity <= MAX_QUANTITY:
        return True
    numbers = [p.pos_no for p in bom.positions]
    if any(n <= 0 for n in numbers) or len(set(numbers)) != len(numbers):
        return True
    return any(not Decimal(0) < p.quantity <= MAX_QUANTITY for p in bom.positions)


def invalid_input(boms: dict[str, Bom]) -> bool:
    """RUN_INVALID_INPUT for BOM values of 05 2.3 and 11.7, checked for all BOMs before `resolve`
    (05 2.14, 10.4); only the q_k limit needs the resolution (`quantity_too_large`)."""
    return any(_bom_invalid(bom) for bom in boms.values())


def quantity_too_large(leaves: tuple[Leaf, ...]) -> bool:
    """RUN_INVALID_INPUT for q_k > 10^9 (05 11.7)."""
    return any(leaf.quantity is not None and leaf.quantity > MAX_Q for leaf in leaves)
