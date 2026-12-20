"""Scope 3 reference cases of 05 14 (R8, R8-L, R8-N, R12-gS, R15-B) as `calculate_scope3` runs."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal as D

from co2platform.calc.scope3 import calculate_scope3
from co2platform.calc.types import MasterData, Purchase, Scope3Result, Scope3RunInput
from tests.calc.builders import STEEL, T26, dataset, master, params, part, pcf_version, suppliers
from tests.calc.cases import (
    DS0099,
    DS0101,
    DS1501U,
    MARCH31,
    PARTS3,
    PARTS12V,
    PARTS15,
    SUP15,
    achse,
)
from tests.calc.runs import never


def scope3(
    data: MasterData, rows: tuple[tuple[str, str, str], ...], total: str | None = None
) -> Scope3Result:
    purchases = tuple(Purchase(part_id=p, quantity=D(q), value_eur=D(v)) for p, q, v in rows)
    inputs = Scope3RunInput(
        purchases=purchases, master=data, procurement_total_eur=D(total) if total else None
    )
    result = calculate_scope3(inputs, params(), budget_exceeded=never)
    assert isinstance(result, Scope3Result), result
    return result


# fmt: off
# Data module: one line per case and per row (Plan P04 D9).
# R8 (05 14): Scope 3 over T-ROHLING-ST, T-WELLE, T-LDECKEL and T-Z (quantity 0)
PARTS8 = (*PARTS3, part("T-ROHLING-ST", w="10", mat=STEEL, s="S-A"),
          part("T-Z", w="1", mat=STEEL, s="S-Z"))
DS0801 = dataset("DS-0801", "T-ROHLING-ST", "S-A", 2025, pcf_version("1.2", pds="60"))
SUP8 = suppliers("S-A", "S-B", "S-C", "S-Z")
DATA8 = master(T26, PARTS8, (DS0101, DS0099, DS0801), SUP8)
BUY8 = (("T-ROHLING-ST", "1200", "54000"), ("T-WELLE", "3000", "36000"),
        ("T-LDECKEL", "8000", "20000"), ("T-Z", "0", "0"))
PARTS8N = (*PARTS8, part("T-NA", mat=STEEL, s="S-Z"), part("T-NB", mat=STEEL, s="S-Z"))
DATA12GS = master(T26, PARTS12V, (achse("DS-1204", 2024, pcf="5.0"),
                                   achse("DS-1203", 2026, end=MARCH31)), suppliers("S-H"))
SCOPE3_CASES: dict[str, Callable[[], Scope3Result]] = {
    "R8": lambda: scope3(DATA8, BUY8, "200000"),
    "R8-L": lambda: scope3(DATA8, (("T-Z", "0", "0"),), "200000"),
    "R8-N": lambda: scope3(master(T26, PARTS8N, (DS0101, DS0099, DS0801), SUP8),
                           (*BUY8, ("T-NA", "100", "3000"), ("T-NB", "50", "2000")), "200000"),
    "R12-gS": lambda: scope3(DATA12GS, (("T-ACHSE", "1", "100"),)),
    "R15-B": lambda: scope3(master(T26, PARTS15, (DS1501U,), SUP15),
                            (("T-GEH", "100", "9000"), ("T-BLECH15", "100", "3000")), "20000"),
}
# fmt: on
