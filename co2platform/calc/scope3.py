"""Scope 3 category 1 of 05 9: production purchased parts P_B, shares, top suppliers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal, localcontext

from co2platform.calc.codes import Code
from co2platform.calc.engine import master_failure
from co2platform.calc.formulas import Context, context, position
from co2platform.calc.indicators import (
    dqr_mean,
    gwp_figures,
    mean,
    secondary_sources,
    share,
    weighted,
)
from co2platform.calc.indicators import input_lines as count_lines
from co2platform.calc.numbers import (
    CALC_CONTEXT,
    HUNDRED,
    PERCENT_SCALE,
    QUANTITY_SCALE,
    div,
    exact_sum,
    quantize,
)
from co2platform.calc.types import (
    SITE_TYPES,
    Component,
    ComponentType,
    Origin,
    PartType,
    Position,
    Purchase,
    RunFailure,
    RunParameters,
    Scope3Result,
    Scope3RunInput,
    SupplierRank,
)

SUPPLIER_ORIGINS = frozenset({Origin.SUPPLIER_PCF, Origin.SUPPLIER_HYBRID})


def calculate_scope3(
    inputs: Scope3RunInput, params: RunParameters, *, budget_exceeded: Callable[[], bool]
) -> Scope3Result | RunFailure:
    """Entry of 06 6.2 for a Scope 3 run; checkpoints after each part and before writing."""
    with localcontext(CALC_CONTEXT):
        return _scope3(inputs, params, budget_exceeded)


def percent(part: Decimal, whole: Decimal) -> Decimal:
    return div(HUNDRED * part, whole, PERCENT_SCALE)


def _component_year(p: Position, c: Component) -> int | None:
    """05 9.3: factor year for factor-based components, else the data year of the dataset."""
    return c.factor.version.reference_year if c.factor is not None else p.dataset_year


def _scope3(
    inputs: Scope3RunInput, params: RunParameters, budget_exceeded: Callable[[], bool]
) -> Scope3Result | RunFailure:
    master = inputs.master
    failure = master_failure(master, params)
    if failure is not None or master.factor_set is None:
        return failure or RunFailure(code=Code.RUN_FACTOR_SET_MISSING, checkpoint=None)
    b = params.run_year
    ctx: Context = context(
        master, master.factor_set, params, pcf_end=date(b, 12, 31), pcf_start=None
    )
    chosen = [
        pp
        for pp in inputs.purchases
        if (part := ctx.parts.get(pp.part_id)) is not None
        and part.part_type is PartType.PURCHASED
        and pp.quantity > 0
    ]
    in_scope = frozenset(pp.part_id for pp in chosen)
    value_total = sum((pp.value_eur for pp in chosen), Decimal(0))
    total = inputs.procurement_total_eur
    if total is not None and total < value_total:
        return RunFailure(code=Code.RUN_INVALID_INPUT, checkpoint=None)
    rows: list[tuple[Purchase, Position]] = []
    for pp in chosen:
        part = ctx.parts[pp.part_id]
        q = quantize(pp.quantity, QUANTITY_SCALE)
        rows.append((pp, position(ctx, part, q, (), product_country=None, scope_parts=in_scope)))
        if budget_exceeded():
            return RunFailure(code=Code.RUN_TIMEOUT, checkpoint="Scope 3 nach Teil " + pp.part_id)
    if budget_exceeded():
        return RunFailure(code=Code.RUN_TIMEOUT, checkpoint="vor dem Schreiben")
    return _result(rows, value_total, total, params)


def _result(
    rows: list[tuple[Purchase, Position]],
    value_total: Decimal,
    total: Decimal | None,
    params: RunParameters,
) -> Scope3Result:
    calc = [(pp, p) for pp, p in rows if p.origin is not Origin.NOT_CALCULABLE]
    positions = [p for _, p in calc]
    comps = [(p, c) for p in positions for c in p.components]
    emissions = exact_sum([p.emissions for p in positions])

    def part_sum(keep: Callable[[Position, Component], bool]) -> Decimal:
        return exact_sum([c.emissions for p, c in comps if keep(p, c)])

    sp = part_sum(lambda p, c: p.origin is Origin.SUPPLIER_PCF)
    site = part_sum(lambda p, c: p.origin is Origin.SUPPLIER_HYBRID and c.kind in SITE_TYPES)
    inputs = part_sum(
        lambda p, c: (
            p.origin is Origin.SUPPLIER_HYBRID
            and not c.fallback
            and c.kind in {ComponentType.MATERIAL, ComponentType.COMPONENT}
        )
    )
    est = part_sum(lambda p, c: p.origin is Origin.SECONDARY_AVERAGE or c.fallback)
    positive = emissions > 0
    years = [_component_year(p, c) for p, c in comps if c.emissions > 0]
    known = [y for y in years if y is not None]
    older = part_sum(lambda p, c: (y := _component_year(p, c)) is None or y < params.run_year)
    items = [weighted(c) for _, c in comps]
    bases, _, unknown_share = gwp_figures(items, emissions)
    warnings: dict[Code, int] = {}
    for _, p in rows:
        for code in p.codes:
            if code.name.startswith("W_"):
                warnings[code] = warnings.get(code, 0) + 1
    double = {x for p in positions for x in p.double_parts}
    lost = sorted(
        (pp.part_id, p.main, pp.value_eur) for pp, p in rows if p.origin is Origin.NOT_CALCULABLE
    )
    by_code: dict[Code, tuple[int, Decimal]] = {}
    for _, code, value in lost:
        n0, v0 = by_code.get(code, (0, Decimal(0)))
        by_code[code] = (n0 + 1, v0 + value)
    ranks, unranked = _suppliers(rows, value_total)
    top = ranks[: params.top_supplier_n]
    top_value = sum((r.value_eur for r in top), Decimal(0))
    with_data = sum((pp.value_eur for pp, p in rows if p.origin in SUPPLIER_ORIGINS), Decimal(0))
    calc_value = sum((pp.value_eur for pp, _ in calc), Decimal(0))
    lines_total, lines_prefill = count_lines(positions)
    undefined = (Code.K_S3_ZERO,) if not rows or value_total == 0 or not positive else ()
    return Scope3Result(
        rows=tuple(rows),
        emissions_kg=emissions,
        sd_share=share(sp + site + inputs, emissions) if positive else None,
        share_pcf=share(sp, emissions) if positive else None,
        share_site=share(site, emissions) if positive else None,
        share_inputs=share(inputs, emissions) if positive else None,
        est_share=share(est, emissions) if positive else None,
        subset_coverage_parts=share(Decimal(len(calc)), Decimal(len(rows))) if rows else None,
        subset_coverage_value=share(calc_value, value_total) if value_total > 0 else None,
        subset_complete=len(calc) == len(rows) if rows else None,
        secondary_sources=secondary_sources(positions, ()),
        data_years=(min(known), max(known)) if known else None,
        data_years_unknown=any(y is None for y in years),
        older_data_share=share(older, emissions) if positive else None,
        pds=mean(items, lambda w: w.pds) if positive else None,
        pds_sites=mean(items, lambda w: w.pds_sites) if positive else None,
        dqr=dqr_mean(items) if positive else None,
        ipcc_bases=bases,
        gwp_unknown_share=unknown_share,
        warning_counts=tuple(sorted(warnings.items())),
        input_lines_total=lines_total,
        input_lines_prefill_unchanged=lines_prefill,
        customer_supplied_double_kg=exact_sum(
            [p.emissions for pp, p in calc if pp.part_id in double]
        ),
        uncaptured_eur=sum((v for _, _, v in lost), Decimal(0)),
        uncaptured_by_code=tuple((c, n, v) for c, (n, v) in sorted(by_code.items())),
        uncaptured_parts=tuple(lost),
        value_total=value_total,
        suppliers=ranks,
        unranked=unranked,
        value_share_supplier_data=share(with_data, value_total) if value_total > 0 else None,
        top_n_value_share=share(top_value, value_total) if value_total > 0 else None,
        top_n_complete=sum(1 for r in top if r.data_status == "complete"),
        procurement_coverage=share(value_total, total) if total else None,
        value_share_supplier_data_total=share(with_data, total) if total else None,
        top_n_value_share_total=share(top_value, total) if total else None,
        undefined=undefined,
    )


def _by_value(item: tuple[str, Decimal]) -> tuple[Decimal, str]:
    return (-item[1], item[0])


def rank_by_value(
    values: Mapping[str, Decimal],
) -> tuple[tuple[tuple[str, Decimal], ...], tuple[str, ...]]:
    """05 9.2: ranked by value descending, ties by key ascending; a value of 0 is not ranked.
    The run ranks by supplier_id, the live supplier list of 03 C.2 by supplier number (AK-061)."""
    ranked = tuple(sorted(((k, v) for k, v in values.items() if v > 0), key=_by_value))
    return ranked, tuple(sorted(k for k, v in values.items() if v == 0))


def _suppliers(
    rows: list[tuple[Purchase, Position]], value_total: Decimal
) -> tuple[tuple[SupplierRank, ...], tuple[str, ...]]:
    """05 9.2: ranking by purchase value, ties by supplier_id; V_s = 0 is 'not ranked'."""
    value: dict[str, Decimal] = {}
    for pp, p in rows:
        if p.supplier_id is not None:
            value[p.supplier_id] = value.get(p.supplier_id, Decimal(0)) + pp.value_eur
    ranked, unranked = rank_by_value(value)
    out: list[SupplierRank] = []
    cum = Decimal(0)
    for supplier_id, v in ranked:
        cum += v
        own = [(pp, p) for pp, p in rows if p.supplier_id == supplier_id]
        with_data = [(pp, p) for pp, p in own if p.origin in SUPPLIER_ORIGINS]
        status = "complete" if len(with_data) == len(own) else "partial" if with_data else "none"
        covered = sum((pp.value_eur for pp, _ in with_data), Decimal(0))
        out.append(
            SupplierRank(
                supplier_id=supplier_id,
                value_eur=v,
                share=percent(v, value_total),
                cum=percent(cum, value_total),
                data_status=status,
                parts_total=len(own),
                parts_supplier_data=len(with_data),
                value_covered=percent(covered, v),
            )
        )
    return tuple(out), unranked
