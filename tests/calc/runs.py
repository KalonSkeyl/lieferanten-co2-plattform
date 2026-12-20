"""Engine runs of the reference cases (from T3b); the inputs come from `cases.py`."""

from __future__ import annotations

from co2platform.calc.engine import calculate_product
from co2platform.calc.types import ProductResult, ProductRunInput, RunFailure, RunParameters
from tests.calc.builders import params
from tests.calc.cases import PRODUCT_INPUTS


def never() -> bool:
    return False


def outcome(
    inputs: ProductRunInput, prm: RunParameters | None = None
) -> ProductResult | RunFailure:
    return calculate_product(inputs, prm or params(), budget_exceeded=never)


def run(inputs: ProductRunInput, prm: RunParameters | None = None) -> ProductResult:
    result = outcome(inputs, prm)
    assert isinstance(result, ProductResult), result
    return result


def product_case(name: str) -> ProductResult:
    inputs, prm = PRODUCT_INPUTS[name]()
    return run(inputs, prm)
