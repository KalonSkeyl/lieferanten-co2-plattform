"""Emissions of one calculation position (05 6.1 to 6.5, 8.1 rows, 8.2 processing gap)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from co2platform.calc.bom import Leaf
from co2platform.calc.codes import Code
from co2platform.calc.numbers import (
    EMISSION_SCALE,
    HUNDRED,
    QUANTITY_SCALE,
    ZERO_E,
    exact_sum,
    quantize,
)
from co2platform.calc.selection import (
    FactorQuery,
    base_unit_at,
    candidates,
    est_reason,
    evidence_accepted,
    period_end,
    pick_factor,
    temporal,
    validity,
)
from co2platform.calc.types import (
    KGM,
    SITE_TYPES,
    AdditionalKind,
    Boundary,
    Component,
    ComponentType,
    Dataset,
    DatasetVersion,
    DetailCode,
    Dqr,
    Factor,
    FactorChoice,
    FactorSet,
    GwpBasis,
    InputLine,
    LineKind,
    MasterData,
    Origin,
    Part,
    Position,
    Product,
    RunParameters,
    Scope1Basis,
    SiteBlock,
    Supplier,
    Unusable,
    Variant,
)

ZERO = Decimal(0)
GRID_GEO_SITE_VALUES = 5
UNKNOWN_GRADE = 5
MAX_PER_UNIT = Decimal(100000)
MAX_SUPPLIER_VALUE = Decimal(1000000)


@dataclass(frozen=True, slots=True, kw_only=True)
class Context:
    """Run state of one product or Scope 3 run, built once by the engine (05 12)."""

    params: RunParameters
    master: MasterData
    parts: dict[str, Part]
    suppliers: dict[str, Supplier]
    factors: dict[str, Factor]
    datasets_by_part: dict[str, tuple[Dataset, ...]]
    factor_set: FactorSet
    pcf_end: date
    pcf_start: date | None

    def pick(
        self, key: str, country: str, *, prefer: bool | None = None, proc_only: bool | None = None
    ) -> FactorChoice | None:
        query = FactorQuery(
            key=key, country=country, unit=KGM, prefer_processing=prefer, processing_only=proc_only
        )
        p = self.params
        return pick_factor(
            self.factor_set, self.factors, query, cutoff=p.cutoff, run_year=p.run_year
        )

    def factor_dqr(self, choice: FactorChoice) -> Dqr:
        """05 8.1 row of a factor; factor_year missing = unknown, temporal 5 (05 2.9)."""
        year = choice.version.reference_year
        grade = UNKNOWN_GRADE if year is None else temporal(date(year, 12, 31), self.pcf_end)
        return grades(choice.technological, choice.geographical, grade)

    def supplier_of(self, part: Part) -> Supplier | None:
        return self.suppliers.get(part.supplier_id or "")


def context(
    master: MasterData,
    factor_set: FactorSet,
    params: RunParameters,
    *,
    pcf_end: date,
    pcf_start: date | None,
) -> Context:
    """Run state with the lookup tables; datasets per part keep the order of the input (K78-09)."""
    by_part: dict[str, list[Dataset]] = {}
    for ds in master.datasets:
        by_part.setdefault(ds.part_id, []).append(ds)
    return Context(
        params=params,
        master=master,
        parts={p.part_id: p for p in master.parts},
        suppliers={s.supplier_id: s for s in master.suppliers},
        factors={f.factor_id: f for f in master.factors},
        datasets_by_part={part_id: tuple(found) for part_id, found in by_part.items()},
        factor_set=factor_set,
        pcf_end=pcf_end,
        pcf_start=pcf_start,
    )


def own_periods(product: Product, params: RunParameters) -> tuple[date, date]:
    """e_P and s_P of 05 8.4 and 5.1 S4 from usable own manufacturing with data year B."""
    ends: list[date] = []
    starts: list[date] = []
    b = params.run_year
    for z in product.additional:
        end = period_end(z.reference_period_end, z.data_year)
        if (
            z.kind is AdditionalKind.OWN_MANUFACTURING
            and z.data_year == b
            and validity(z.data_year, end, b, params.cutoff_date) is None
        ):
            ends.append(end)
            starts.append(z.reference_period_start or date(b, 1, 1))
    return (max(ends, default=date(b, 12, 31)), min(starts, default=date(b, 1, 1)))


def grades(technological: int, geographical: int, temporal_grade: int) -> Dqr:
    return Dqr(technological=technological, geographical=geographical, temporal=temporal_grade)


def component(
    kind: ComponentType,
    e: Decimal,
    key: str,
    dqr: Dqr,
    gwp: GwpBasis,
    pds: Decimal = ZERO,
    sites: Decimal | None = None,
) -> Component:
    """One calculation component; pds_sites defaults to pds (05 8.3)."""
    sites = pds if sites is None else sites
    return Component(kind=kind, emissions=e, pds=pds, pds_sites=sites, dqr=dqr, gwp=gwp, key=key)


def factor_component(
    ctx: Context, kind: ComponentType, mass: Decimal, choice: FactorChoice, key: str
) -> Component:
    """E = Q6(mass x EF) with PDS 0 and the DQR row of 05 8.1."""
    e = emissions(mass, choice.version.value)
    comp = component(kind, e, key, ctx.factor_dqr(choice), choice.version.gwp)
    return replace(comp, factor=choice, mass=mass)


def _rank(code: Code) -> int:
    return code.rank


def ordered(codes: list[Code]) -> tuple[Code, ...]:
    """Detail codes without parameters: unique, in the order of the catalogue (05 10.1)."""
    return tuple(sorted(set(codes), key=_rank))


def details(pos: Position) -> tuple[DetailCode, ...]:
    """Stored order of 05 10.1: REJ_* by dataset_id, reason, DS_*, EST_LINE_FALLBACK, rest."""
    out = [DetailCode(code=c, dataset_id=d, line_no=None) for d, c in sorted(pos.rejected)]
    reason = [c for c in pos.codes if c.name.startswith("EST_")]
    out += [DetailCode(code=c, dataset_id=None, line_no=None) for c in reason]
    out += [
        DetailCode(code=u.code, dataset_id=u.dataset_id, line_no=u.line_no) for u in pos.unusable
    ]
    ds_id = pos.dataset[0] if pos.dataset is not None else None
    fallback = [c.line_no for c in pos.components if c.fallback]
    out += [DetailCode(code=Code.EST_LINE_FALLBACK, dataset_id=ds_id, line_no=n) for n in fallback]
    rest = [c for c in pos.codes if c not in reason]
    return (*out, *(DetailCode(code=c, dataset_id=None, line_no=None) for c in rest))


def mass_of(part: Part, q: Decimal) -> Decimal | None:
    """m_k of 05 6.3: q itself for KGM, else Q9(q x kg_per_base_unit)."""
    if part.base_unit == KGM:
        return quantize(q, QUANTITY_SCALE)
    if part.kg_per_base_unit is None:
        return None
    return quantize(q * part.kg_per_base_unit, QUANTITY_SCALE)


def emissions(amount: Decimal, factor: Decimal) -> Decimal:
    return quantize(amount * factor, EMISSION_SCALE)


def reported_dqr(reported: Dqr | None, grade: int) -> Dqr:
    """05 8.1: reported DQR or 5 each; temporal max(reported, T(e))."""
    if reported is None:
        return grades(5, 5, 5)
    return replace(reported, temporal=max(reported.temporal, grade))


def average(
    ctx: Context, part: Part, m: Decimal | None, country: str, prefer: bool
) -> Component | tuple[Code, ...]:
    """05 6.3: E = Q6(m x EF), or the NC codes in the order of 05 5.1 S5."""
    codes = [Code.NC_NO_WEIGHT] if m is None else []
    choice = ctx.pick(part.material, country, prefer=prefer) if part.material else None
    if not part.material:
        codes.append(Code.NC_NO_MATERIAL)
    elif choice is None:
        codes.append(Code.NC_NO_FACTOR)
    if choice is None or m is None or part.material is None:
        return tuple(codes)
    return factor_component(ctx, ComponentType.AVERAGE, m, choice, part.material)


def _within(value: Decimal | None, limit: Decimal, *, positive: bool) -> bool:
    """A present value in (0, limit] or [0, limit]: signs of 05 11.6, limits of 05 11.7."""
    if value is None:
        return False
    return (value > ZERO if positive else value >= ZERO) and value <= limit


def _line_violation(line: InputLine) -> bool:
    """05 2.6.2: required fields per line kind, optional values within 05 11.6 and 11.7."""
    if line.kind is LineKind.MATERIAL:
        return not line.material_key or not _within(line.mass_kg, MAX_PER_UNIT, positive=True)
    upstream_ok = line.upstream_pcf is None or _within(
        line.upstream_pcf, MAX_SUPPLIER_VALUE, positive=False
    )
    per_piece_ok = line.mass_kg_per_piece is None or _within(
        line.mass_kg_per_piece, MAX_PER_UNIT, positive=True
    )
    return not (_within(line.pieces, MAX_PER_UNIT, positive=True) and upstream_ok and per_piece_ok)


def required_violation(v: DatasetVersion) -> bool:
    """05 2.14 number 6: a required field of 05 2.6.1 or 2.6.2 is missing (input list with at
    least one line) or a value violates 05 11.7."""
    if v.pcf is not None and not _within(v.pcf.pcf, MAX_SUPPLIER_VALUE, positive=False):
        return True
    if v.hybrid is not None:
        return not v.hybrid.lines or any(_line_violation(line) for line in v.hybrid.lines)
    return False


def storage_violation(ds: Dataset, v: DatasetVersion, part: Part) -> bool:
    """Check list DS_INVALID of 05 2.14 numbers 1 to 3 and 6."""
    if v.unit != base_unit_at(part, v.recorded_at):
        return True
    if v.pcf is not None and v.pcf.declared_unit not in {v.unit, KGM}:
        return True
    if period_end(ds.reference_period_end, ds.data_year).year != ds.data_year:
        return True
    return required_violation(v)


@dataclass(frozen=True, slots=True, kw_only=True)
class Used:
    components: tuple[Component, ...]
    codes: tuple[Code, ...]


def mass_below_part(masses: Iterable[Decimal], weight: Decimal) -> bool:
    """05 2.6.3: the exact sum of the input masses is below the weight of the part; the one rule
    of the check point W_HYB_MASS_BELOW_PART, shared with the supplier form (K82-01)."""
    return exact_sum(list(masses)) < weight


def confirmation_points(ds: Dataset, v: DatasetVersion, part: Part) -> tuple[DetailCode, ...]:
    """Check points of 05 2.6.3 that need a confirmation; without confirmations (NB-16) each one
    makes the version DS_INVALID. Order of 2.6.3; the weight of a KGM part is fixed 1 (05 2.4)."""
    points: list[DetailCode] = []
    lines = v.hybrid.lines if v.hybrid is not None else ()
    for no, line in enumerate(lines, 1):
        if line.customer_supplied:
            points.append(
                DetailCode(code=Code.I_CUSTOMER_SUPPLIED, dataset_id=ds.dataset_id, line_no=no)
            )
    weight = Decimal(1) if part.base_unit == KGM else part.kg_per_base_unit
    if v.hybrid is not None and weight is not None:
        free = [ln for ln in lines if not ln.customer_supplied]
        masses = [ln.mass_kg for ln in free if ln.mass_kg is not None]
        if all(ln.kind is not LineKind.COMPONENT for ln in free) and mass_below_part(
            masses, weight
        ):
            points.append(
                DetailCode(code=Code.W_HYB_MASS_BELOW_PART, dataset_id=ds.dataset_id, line_no=None)
            )
    if v.pcf is not None and v.pcf.customer_supplied_included:
        points.append(
            DetailCode(code=Code.I_CUSTOMER_SUPPLIED_IN_PCF, dataset_id=ds.dataset_id, line_no=None)
        )
    return tuple(points)


def invalid(ds: Dataset, reasons: tuple[DetailCode, ...] = ()) -> Unusable:
    """The dataset fails the check list of 05 2.14; `reasons` name the missing confirmations."""
    return Unusable(code=Code.DS_INVALID, dataset_id=ds.dataset_id, line_no=None, reasons=reasons)


def supplier_pcf(
    ctx: Context, ds: Dataset, v: DatasetVersion, part: Part, q: Decimal, m: Decimal | None
) -> Used | Unusable:
    """05 6.1 with its unit rules; a version with an unconfirmed check point is DS_INVALID (D3)."""
    pcf = v.pcf
    if pcf is None or storage_violation(ds, v, part):
        return invalid(ds)
    if points := confirmation_points(ds, v, part):
        return invalid(ds, points)
    if pcf.declared_unit == KGM and m is not None:
        amount = m
    elif pcf.declared_unit == KGM and v.unit == part.base_unit:
        return Unusable(code=Code.DS_SS_NO_MASS, dataset_id=ds.dataset_id, line_no=None)
    elif v.unit != part.base_unit:
        return Unusable(code=Code.DS_UNIT_MISMATCH, dataset_id=ds.dataset_id, line_no=None)
    else:
        amount = q
    grade = temporal(period_end(ds.reference_period_end, ds.data_year), ctx.pcf_end)
    pds = pcf.pds if pcf.pds is not None else ZERO
    dqr = reported_dqr(pcf.dqr, grade)
    comp = component(
        ComponentType.SUPPLIER_PCF, emissions(amount, pcf.pcf), "SUPPLIER_PCF", dqr, pcf.gwp, pds
    )
    return Used(components=(replace(comp, unrated=pcf.dqr is None),), codes=())


def site_components(ctx: Context, site: SiteBlock, q: Decimal, end: date) -> list[Component]:
    """05 6.2 site block with finished site values; PDS and DQR rows of 05 8.1."""
    s1_dqr = grades(3, 1, temporal(end, ctx.pcf_end))
    confirmed = site.scope1_basis is Scope1Basis.OWN_DATA_CONFIRMED and evidence_accepted(
        ctx.master.evidence, site.scope1_evidence_id, ctx.params.cutoff
    )
    primary = site.scope1_basis is Scope1Basis.FUEL_CONSUMPTION or confirmed
    sites = HUNDRED if primary else ZERO
    key, gwp = "SUPPLIER_SITE", site.gwp
    out = [component(ComponentType.S1, emissions(q, site.scope1), key, s1_dqr, gwp, ZERO, sites)]
    if site.scope1_other is not None and site.scope1_other > 0:
        e = emissions(q, site.scope1_other)
        out.append(component(ComponentType.S1_OTHER, e, key, s1_dqr, gwp))
    if site.coverage_percent > 0:
        e = emissions(q, site.s2_market)
        out.append(component(ComponentType.S2_MARKET, e, key, s1_dqr, gwp, ZERO, sites))
    if site.coverage_percent < HUNDRED and site.s2_rest > 0:
        rest_dqr = replace(s1_dqr, geographical=GRID_GEO_SITE_VALUES)
        out.append(
            component(ComponentType.S2_LOCATION, emissions(q, site.s2_rest), key, rest_dqr, gwp)
        )
    return out


def _line(ctx: Context, line: InputLine, q: Decimal, country: str, end: date) -> Component | Code:
    """One input line of 05 6.2: material, component with upstream_pcf, or line fallback."""
    if line.kind is LineKind.MATERIAL and line.material_key and line.mass_kg is not None:
        choice = ctx.pick(line.material_key, country, prefer=False)
        if choice is None:
            return Code.DS_LINE_NO_FACTOR
        mass = quantize(q * line.mass_kg, QUANTITY_SCALE)
        return factor_component(ctx, ComponentType.MATERIAL, mass, choice, line.material_key)
    pieces = line.pieces
    if pieces is None:
        raise ValueError("pieces_per_unit is required; storage_violation checks it (05 2.14 Nr. 6)")
    if line.upstream_pcf is not None:
        e = emissions(quantize(q * pieces, QUANTITY_SCALE), line.upstream_pcf)
        dqr = reported_dqr(line.upstream_dqr, temporal(end, ctx.pcf_end))
        pds = line.upstream_pds if line.upstream_pds is not None else ZERO
        comp = component(ComponentType.COMPONENT, e, "UPSTREAM_PCF", dqr, line.gwp, pds)
        return replace(comp, unrated=line.upstream_dqr is None)
    if not line.material_key or line.mass_kg_per_piece is None:
        return Code.DS_LINE_NO_VALUE
    choice = ctx.pick(line.material_key, country, prefer=True)
    if choice is None:
        return Code.DS_LINE_NO_VALUE
    mass = quantize(q * pieces * line.mass_kg_per_piece, QUANTITY_SCALE)
    comp = factor_component(ctx, ComponentType.COMPONENT, mass, choice, line.material_key)
    return replace(comp, fallback=True)


def hybrid(
    ctx: Context, ds: Dataset, v: DatasetVersion, part: Part, q: Decimal, country: str
) -> Used | list[Unusable]:
    """05 6.2: site block plus input lines; one unusable line makes the version unusable."""
    data, end = v.hybrid, period_end(ds.reference_period_end, ds.data_year)
    if data is None or storage_violation(ds, v, part):
        return [invalid(ds)]
    if points := confirmation_points(ds, v, part):
        return [invalid(ds, points)]
    site = None if data.trading_goods_confirmed else data.site
    if not data.trading_goods_confirmed and (
        site is None or site.data_year != ds.data_year or site.reference_period_end != end
    ):
        return [invalid(ds)]
    if v.unit != part.base_unit:
        return [Unusable(code=Code.DS_UNIT_MISMATCH, dataset_id=ds.dataset_id, line_no=None)]
    comps: list[Component] = []
    codes: list[Code] = []
    if site is not None:
        comps += site_components(ctx, site, q, end)
        codes.append(Code.W_NO_ENERGY_UPSTREAM)
        if site.coverage_percent < HUNDRED and site.s2_rest > 0:
            codes.append(Code.W_S2_NO_RESIDUAL_MIX)
    producer = ctx.suppliers[ds.supplier_id].is_material_producer
    unusable: list[Unusable] = []
    for no, line in enumerate(data.lines, 1):
        if producer and line.kind is LineKind.MATERIAL and line.material_key == part.material:
            codes.append(Code.W_HYB_INPUT_EQUALS_OUTPUT)
        here = line.origin_country or (site.country if site is not None else country)
        result = _line(ctx, line, q, here, end)
        if isinstance(result, Code):
            unusable.append(Unusable(code=result, dataset_id=ds.dataset_id, line_no=no))
            continue
        comps.append(replace(result, line_no=no, country=here))
        codes += result.factor.codes if result.factor is not None else ()
    if unusable:
        return unusable
    return Used(components=tuple(comps), codes=tuple(codes))


@dataclass(frozen=True, slots=True, kw_only=True)
class Choice:
    """Outcome of the candidate loop of 05 5.1 for one position."""

    used: tuple[Dataset, DatasetVersion, Used] | None
    rejected: tuple[tuple[str, Code], ...]
    unusable: tuple[Unusable, ...]
    reason: Code | None


def choose(ctx: Context, part: Part, q: Decimal, m: Decimal | None, country: str) -> Choice:
    """05 5.1 S1 to S5: first usable candidate in S4 order; the rest REJ_LOWER_RANK."""
    supplier = ctx.supplier_of(part)
    if supplier is None:
        return Choice(used=None, rejected=(), unusable=(), reason=Code.EST_NO_SUPPLIER)
    p = ctx.params
    found = candidates(
        part,
        supplier.supplier_id,
        ctx.datasets_by_part.get(part.part_id, ()),
        run_year=p.run_year,
        cutoff=p.cutoff,
        cutoff_date=p.cutoff_date,
        period_start=ctx.pcf_start,
    )
    rejected = list(found.rejected)
    unusable: list[Unusable] = []
    chosen: tuple[Dataset, DatasetVersion, Used] | None = None
    for ds, v in found.ranked:
        if chosen is not None:
            rejected.append((ds.dataset_id, Code.REJ_LOWER_RANK))
            continue
        got: Used | Unusable | list[Unusable]
        if ds.variant is Variant.SUPPLIER_SPECIFIC:
            got = supplier_pcf(ctx, ds, v, part, q, m)
        else:
            got = hybrid(ctx, ds, v, part, q, country)
        if isinstance(got, Unusable):
            unusable.append(got)
        elif isinstance(got, list):
            unusable += got
        else:
            chosen = (ds, v, got)
    reason = None if chosen else est_reason(tuple(rejected), bool(unusable))
    return Choice(used=chosen, rejected=tuple(rejected), unusable=tuple(unusable), reason=reason)


def _processing(
    ctx: Context, part: Part, comps: tuple[Component, ...], m: Decimal | None, country: str
) -> tuple[Decimal, Decimal]:
    """05 8.2: missing processing (gap) and components without a processing factor (m')."""
    gap: list[Decimal] = []
    uncovered: list[Decimal] = []
    for c in comps:
        if c.factor is None or c.factor.includes_processing or c.mass is None:
            continue
        if c.kind is ComponentType.AVERAGE:
            key, where = part.material or c.key, country
        elif c.fallback:
            key, where = c.key, c.country or country
        else:
            continue
        proc = ctx.pick(key, where, proc_only=True)
        if proc is None:
            uncovered.append(c.emissions)
        else:
            gap.append(max(ZERO, emissions(c.mass, proc.version.value) - c.emissions))
    return exact_sum(gap), exact_sum(uncovered)


def position(
    ctx: Context,
    part: Part,
    q: Decimal,
    path: tuple[int, ...],
    *,
    product_country: str | None,
    scope_parts: frozenset[str],
) -> Position:
    """One calculation position of 05 5 and 6 with the comparison values of 05 6.5."""
    m = mass_of(part, q)
    supplier = ctx.supplier_of(part)
    country = supplier.country if supplier else product_country or ctx.params.default_country
    codes = [Code.W_PURCHASED_WITH_BOM] if part.has_bom else []
    choice = choose(ctx, part, q, m, country)
    avg = average(ctx, part, m, country, prefer=True)
    base = Position(
        path=path,
        part_id=part.part_id,
        quantity=q,
        mass=m,
        origin=Origin.NOT_CALCULABLE,
        boundary=None,
        main=Code.NC_NO_FACTOR,
        codes=(),
        rejected=choice.rejected,
        unusable=choice.unusable,
        emissions=ZERO_E,
        site_emissions=ZERO_E,
        supplier_id=supplier.supplier_id if supplier else None,
        processing_gap=ZERO_E,
        processing_uncovered=ZERO_E,
    )
    if choice.used is not None:
        ds, v, used = choice.used
        is_pcf = ds.variant is Variant.SUPPLIER_SPECIFIC
        cmp = avg if is_pcf else average(ctx, part, m, country, prefer=False)
        codes += used.codes
        comps = used.components
        lines = v.hybrid.lines if v.hybrid is not None else ()
        base = replace(
            base,
            origin=Origin.SUPPLIER_PCF if is_pcf else Origin.SUPPLIER_HYBRID,
            boundary=Boundary.CRADLE_TO_GATE if is_pcf else Boundary.MATERIAL_PLUS_SUPPLIER_SITE,
            main=Code.OK_SUPPLIER_PCF if is_pcf else Code.OK_SUPPLIER_HYBRID,
            dataset=(ds.dataset_id, v.version),
            dataset_year=ds.data_year,
            variant=ds.variant,
            site=v.hybrid.site if v.hybrid and not v.hybrid.trading_goods_confirmed else None,
            input_lines=(len(lines), sum(1 for ln in lines if ln.prefill_unchanged)),
            supplier_exempted_percent=v.pcf.supplier_exempted_percent if v.pcf else None,
        )
    elif isinstance(avg, Component):
        cmp, comps = avg, (avg,)
        codes += avg.factor.codes if avg.factor is not None else ()
        double = tuple(sorted(p for p in part.customer_supplied_parts if p in scope_parts))
        codes += [Code.W_CUSTOMER_SUPPLIED_DOUBLE] if double else []
        base = replace(
            base,
            origin=Origin.SECONDARY_AVERAGE,
            boundary=Boundary.MATERIAL_ONLY,
            main=choice.reason or Code.EST_NO_DATASET,
            double_parts=double,
        )
    else:
        rest = [*avg[1:], *([choice.reason] if choice.reason else [])]
        return replace(base, main=avg[0], codes=ordered([*codes, *rest]))
    total = exact_sum([c.emissions for c in comps])
    site = exact_sum([c.emissions for c in comps if c.kind in SITE_TYPES])
    if any(c.gwp is GwpBasis.UNKNOWN and c.emissions > 0 for c in comps):
        codes.append(Code.W_GWP_UNKNOWN)
    a = cmp.emissions if isinstance(cmp, Component) else None
    codes += [Code.COMPARE_NO_AVERAGE] if a is None else []
    material_avg = None
    plain = ctx.pick(part.material, country, proc_only=False) if part.material else None
    if base.origin is not Origin.SECONDARY_AVERAGE and m is not None and plain is not None:
        material_avg = emissions(m, plain.version.value)
        codes += [Code.W_BELOW_MATERIAL_AVERAGE] if total < material_avg else []
    gap, uncovered = _processing(ctx, part, comps, m, country)
    return replace(
        base,
        codes=ordered(codes),
        components=comps,
        emissions=total,
        site_emissions=site,
        compare_value=total - site if a is None else a,
        average=a,
        material_average=material_avg,
        processing_gap=gap,
        processing_uncovered=uncovered,
    )


def not_calculable(ctx: Context, leaf: Leaf, code: Code) -> Position:
    """A leaf without a calculation: NC code of the resolution, no quantity, no emissions."""
    part = ctx.parts.get(leaf.part_id)
    supplier = ctx.supplier_of(part) if part is not None else None
    return Position(
        path=leaf.path,
        part_id=leaf.part_id,
        quantity=None,
        mass=None,
        origin=Origin.NOT_CALCULABLE,
        boundary=None,
        main=code,
        codes=(),
        emissions=ZERO_E,
        site_emissions=ZERO_E,
        supplier_id=supplier.supplier_id if supplier is not None else None,
        processing_gap=ZERO_E,
        processing_uncovered=ZERO_E,
    )


def leaf_position(
    ctx: Context, leaf: Leaf, *, product_country: str | None, scope_parts: frozenset[str]
) -> Position:
    """Position of one leaf of the resolved BOM: not calculable or `position` (05 4, 5, 6)."""
    part = ctx.parts.get(leaf.part_id)
    if leaf.code is not None or part is None or leaf.quantity is None:
        return not_calculable(ctx, leaf, leaf.code or Code.NC_PART_UNKNOWN)
    return position(
        ctx,
        part,
        leaf.quantity,
        leaf.path,
        product_country=product_country,
        scope_parts=scope_parts,
    )
