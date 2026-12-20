"""Calc core after calc-spec-2.7 as a pure library (06 6)."""

from co2platform.calc.engine import ENGINE_SPEC_VERSION, calculate_product
from co2platform.calc.numbers import div, export_string, quantize
from co2platform.calc.scope3 import calculate_scope3

__all__ = [
    "ENGINE_SPEC_VERSION",
    "calculate_product",
    "calculate_scope3",
    "div",
    "export_string",
    "quantize",
]
