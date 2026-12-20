"""Product run of 05 4 to 10: validation, resolution, positions, additional components."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal, localcontext

from co2platform.calc.bom import BomAbort, invalid_input, quantity_too_large, resolve
from co2platform.calc.codes import Code
from co2platform.calc.formulas import (
    MAX_PER_UNIT,
    MAX_SUPPLIER_VALUE,
    context,
    leaf_position,
    own_periods,
)
from co2platform.calc.indicators import indicators
from co2platform.calc.numbers import CALC_CONTEXT, EMISSION_SCALE, HUNDRED, quantize
from co2platform.calc.selection import period_end, validity
from co2platform.calc.types import (
    AdditionalComponent,
    AdditionalKind,
    AdditionalResult,
    Dqr,
    MasterData,
    Origin,
    Position,
    Product,
    ProductResult,
    ProductRunInput,
    RunFailure,
    RunParameters,
    Status,
)

ENGINE_SPEC_VERSION = "calc-spec-2.7"


def parameters_invalid(params: RunParameters) -> bool:
    """05 2.13: hotspot_n 1..50, top_supplier_n 1..150."""
    return not (1 <= params.hotspot_n <= 50 and 1 <= params.top_supplier_n <= 150)


def master_failure(master: MasterData, params: RunParameters) -> RunFailure | None:
    """RUN_FACTOR_SET_MISSING and RUN_INVALID_INPUT for parameters and parts (05 10.4, 11.7)."""
    if master.factor_set is None or not master.factor_set.published:
        return RunFailure(code=Code.RUN_FACTOR_SET_MISSING, checkpoint=None)
    weights = [p.kg_per_base_unit for p in master.parts if p.kg_per_base_unit is not None]
    if parameters_invalid(params) or any(not 0 < w <= MAX_PER_UNIT for w in weights):
        return RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)
    return None


def additional_invalid(product: Product) -> bool:
    """05 11.7: an additional component is at most 1 000 000 (RUN_INVALID_INPUT, 05 10.4)."""
    return any(not 0 <= z.value <= MAX_SUPPLIER_VALUE for z in product.additional)


def additional(z: AdditionalComponent, params: RunParameters) -> AdditionalResult | Code:
    """05 2.11 manual additional component with the validity rule (NC_ADD_*) and 8.1 row."""
    end = period_end(z.reference_period_end, z.data_year)
    why = validity(z.data_year, end, params.run_year, params.cutoff_date)
    if why is not None:
        return Code("NC_ADD_" + why)
    five = Dqr(technological=5, geographical=5, temporal=5)
    if z.kind is AdditionalKind.OWN_MANUFACTURING:
        pds, dqr = Decimal(0), five
    else:
        pds, dqr = (HUNDRED if z.primary else Decimal(0)), (z.dqr or five)
    return AdditionalResult(
        component=z, emissions=quantize(z.value, EMISSION_SCALE), pds=pds, dqr=dqr
    )


def _component_id(z: AdditionalComponent) -> str:
    return z.component_id


def calculate_product(
    inputs: ProductRunInput, params: RunParameters, *, budget_exceeded: Callable[[], bool]
) -> ProductResult | RunFailure:
    """Entry of 06 6.2: one product run, checkpoints of 05 10.4."""
    with localcontext(CALC_CONTEXT):
        return _product(inputs, params, budget_exceeded)


def _product(
    inputs: ProductRunInput, params: RunParameters, budget_exceeded: Callable[[], bool]
) -> ProductResult | RunFailure:
    master, product = inputs.master, inputs.product
    failure = master_failure(master, params)
    if failure is not None or master.factor_set is None:
        return failure or RunFailure(code=Code.RUN_FACTOR_SET_MISSING, checkpoint=None)
    boms = {b.bom_id: b for b in inputs.boms}
    if invalid_input(boms) or additional_invalid(product):
        return RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)
    pcf_end, pcf_start = own_periods(product, params)
    ctx = context(master, master.factor_set, params, pcf_end=pcf_end, pcf_start=pcf_start)
    leaves = resolve(product.root_bom_id, boms, ctx.parts)
    if isinstance(leaves, BomAbort):
        return ProductResult(
            status=Status.NOT_CALCULABLE, abort_code=leaves.code, abort_path=leaves.path
        )
    if quantity_too_large(leaves):
        return RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)
    if budget_exceeded():
        return RunFailure(code=Code.RUN_TIMEOUT, checkpoint="nach der Auflösung")
    in_bom = frozenset(leaf.part_id for leaf in leaves)
    positions: list[Position] = []
    for leaf in leaves:
        positions.append(
            leaf_position(ctx, leaf, product_country=product.country, scope_parts=in_bom)
        )
        if budget_exceeded():
            where = "nach Position " + "/".join(str(n) for n in leaf.path)
            return RunFailure(code=Code.RUN_TIMEOUT, checkpoint=where)
    done: list[AdditionalResult] = []
    failed: list[tuple[str, Code]] = []
    for z in sorted(product.additional, key=_component_id):
        result = additional(z, params)
        if isinstance(result, Code):
            failed.append((z.component_id, result))
        else:
            done.append(result)
    figures = indicators(tuple(positions), tuple(done), ctx.parts)
    if budget_exceeded():
        return RunFailure(code=Code.RUN_TIMEOUT, checkpoint="vor dem Schreiben")
    complete = all(p.origin is not Origin.NOT_CALCULABLE for p in positions) and not failed
    return ProductResult(
        status=Status.COMPLETE if complete else Status.INCOMPLETE,
        positions=tuple(positions),
        additional=tuple(done),
        failed_additional=tuple(failed),
        indicators=figures,
    )
