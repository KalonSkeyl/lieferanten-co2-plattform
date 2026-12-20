"""Product indicators of 05 6.4, 6.5 and 8.2 to 8.8, hotspots of 05 8.7."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from co2platform.calc.codes import Code
from co2platform.calc.numbers import (
    EMISSION_SCALE,
    GWP_SHARE_SCALE,
    HUNDRED,
    PERCENT_SCALE,
    QUANTITY_SCALE,
    div,
    exact_sum,
    quantize,
)
from co2platform.calc.types import (
    SITE_TYPES,
    AdditionalKind,
    AdditionalResult,
    Boundary,
    Component,
    ComponentType,
    GwpBasis,
    HotspotGroup,
    Hotspots,
    Indicators,
    Origin,
    Part,
    Position,
)

LETTER = {
    Boundary.CRADLE_TO_GATE: "C",
    Boundary.MATERIAL_PLUS_SUPPLIER_SITE: "S",
    Boundary.MATERIAL_ONLY: "M",
}
SITE_VALUES_SOURCE = "Supplier-reported site values (grid factor source not reported)"


@dataclass(frozen=True, slots=True, kw_only=True)
class Weighted:
    """One calculation component with its weight for PDS and DQR (05 8.3, 8.4)."""

    emissions: Decimal
    pds: Decimal
    pds_sites: Decimal
    dqr: tuple[int, int, int]
    unrated: bool
    gwp: GwpBasis


def weighted(c: Component) -> Weighted:
    return Weighted(
        emissions=c.emissions,
        pds=c.pds,
        pds_sites=c.pds_sites,
        dqr=(c.dqr.technological, c.dqr.geographical, c.dqr.temporal),
        unrated=c.unrated,
        gwp=c.gwp,
    )


def weighted_add(a: AdditionalResult) -> Weighted:
    return Weighted(
        emissions=a.emissions,
        pds=a.pds,
        pds_sites=a.pds,
        dqr=(a.dqr.technological, a.dqr.geographical, a.dqr.temporal),
        unrated=False,
        gwp=a.component.gwp,
    )


def share(part: Decimal, whole: Decimal) -> Decimal | None:
    return div(HUNDRED * part, whole, PERCENT_SCALE) if whole != 0 else None


def mean(items: list[Weighted], value: Callable[[Weighted], Decimal]) -> Decimal | None:
    """Weighted by |E_i| (05 8.3, 8.4); None without weight."""
    total = sum((abs(w.emissions) for w in items), Decimal(0))
    if total == 0:
        return None
    return div(sum((abs(w.emissions) * value(w) for w in items), Decimal(0)), total, PERCENT_SCALE)


def dqr_mean(items: list[Weighted]) -> tuple[Decimal, Decimal, Decimal] | None:
    t = mean(items, lambda w: Decimal(w.dqr[0]))
    g = mean(items, lambda w: Decimal(w.dqr[1]))
    r = mean(items, lambda w: Decimal(w.dqr[2]))
    return None if t is None or g is None or r is None else (t, g, r)


def _ar_number(basis: GwpBasis) -> int:
    return int(basis.value[2:])


def gwp_figures(
    items: list[Weighted], total: Decimal
) -> tuple[tuple[GwpBasis, ...], Decimal, Decimal | None]:
    """05 8.8: ipcc_bases of components with E_i > 0, gwp_unknown_E, DIV_1 share of `total`."""
    unknown = exact_sum([w.emissions for w in items if w.gwp is GwpBasis.UNKNOWN])
    bases = sorted(
        {w.gwp for w in items if w.emissions > 0 and w.gwp is not GwpBasis.UNKNOWN}, key=_ar_number
    )
    part = div(HUNDRED * unknown, total, GWP_SHARE_SCALE) if total > 0 else None
    return tuple(bases), unknown, part


def secondary_sources(
    calc: list[Position], adds: Iterable[AdditionalResult]
) -> tuple[tuple[str, str], ...]:
    """05 8.2: factor sources of components with E > 0, site values with grid, manual ADD."""
    found: set[tuple[str, str]] = set()
    for p in calc:
        for c in p.components:
            if c.factor is not None and c.emissions > 0:
                found.add((c.factor.version.source_name, c.factor.version.source_version))
        located = any(c.kind is ComponentType.S2_LOCATION and c.emissions > 0 for c in p.components)
        if p.site is not None and located:
            found.add(p.site.grid_factor_source or (SITE_VALUES_SOURCE, str(p.site.data_year)))
    for a in adds:
        if a.component.source is not None and not a.component.primary:
            found.add(a.component.source)
    return tuple(sorted(found))


def input_lines(calc: list[Position]) -> tuple[int, int]:
    """05 8.2: input lines of the used hybrid versions, each version once."""
    seen = {
        p.dataset: p.input_lines
        for p in calc
        if p.origin is Origin.SUPPLIER_HYBRID and p.dataset is not None
    }
    return (sum(a for a, _ in seen.values()), sum(b for _, b in seen.values()))


def _sum_components(
    calc: list[Position], origin: Origin, keep: Callable[[Component], bool]
) -> Decimal:
    return exact_sum(
        [c.emissions for p in calc if p.origin is origin for c in p.components if keep(c)]
    )


@dataclass(slots=True)
class _Group:
    emissions: Decimal
    order: tuple[int, tuple[int, ...], str]
    letters: set[str]


def _group_order(item: tuple[str, _Group]) -> tuple[Decimal, tuple[int, tuple[int, ...], str]]:
    return (-item[1].emissions, item[1].order)


def hotspots(
    calc: list[Position], adds: tuple[AdditionalResult, ...], parts: dict[str, Part], pcf: Decimal
) -> Hotspots:
    """05 8.7: four dimensions, ADD:<id> groups, share, cum, pareto80, boundary letters."""
    dims: dict[str, dict[str, _Group]] = {
        d: {} for d in ("position", "part", "supplier", "material")
    }

    def add(
        dim: str, key: str, value: Decimal, order: tuple[int, tuple[int, ...], str], letter: str
    ) -> None:
        group = dims[dim].setdefault(key, _Group(emissions=Decimal(0), order=order, letters=set()))
        group.emissions += value
        group.letters.add(letter)

    for p in calc:
        letter = LETTER[p.boundary] if p.boundary is not None else "M"
        path_key = "/".join(str(n) for n in p.path)
        add("position", path_key, p.emissions, (0, p.path, ""), letter)
        add("part", p.part_id, p.emissions, (0, (), p.part_id), letter)
        supplier = p.supplier_id or "NO_SUPPLIER"
        add("supplier", supplier, p.emissions, (0, (), supplier), letter)
        for c in p.components:
            key = c.key
            if c.kind is ComponentType.SUPPLIER_PCF:
                key = parts[p.part_id].material or "SUPPLIER_PCF"
            add("material", key, c.emissions, (0, (), key), letter)
    for a in adds:
        key = "ADD:" + a.component.component_id
        add("position", key, a.emissions, (1, (), key), "Z")
        for dim in ("part", "supplier", "material"):
            add(dim, key, a.emissions, (0, (), key), "Z")

    def rows(groups: dict[str, _Group]) -> tuple[HotspotGroup, ...]:
        out: list[HotspotGroup] = []
        cum = Decimal(0)
        reached = False
        for key, g in sorted(groups.items(), key=_group_order):
            cum += g.emissions
            cum_share = share(cum, pcf) if pcf > 0 else None
            out.append(
                HotspotGroup(
                    key=key,
                    emissions=g.emissions,
                    share=share(g.emissions, pcf) if pcf > 0 else None,
                    cum=cum_share,
                    pareto80=(not reached) if pcf > 0 else None,
                    boundaries="+".join(x for x in "CSMZ" if x in g.letters),
                )
            )
            reached = reached or (cum_share is not None and cum_share >= Decimal(80))
        return tuple(out)

    return Hotspots(
        position=rows(dims["position"]),
        part=rows(dims["part"]),
        supplier=rows(dims["supplier"]),
        material=rows(dims["material"]),
    )


def shown_hotspots(
    groups: tuple[HotspotGroup, ...], pcf: Decimal, n: int
) -> tuple[HotspotGroup, ...]:
    """05 8.7 display: the first n groups and a REST row, read by the result view (P09)."""
    if len(groups) <= n:
        return groups
    top = groups[:n]
    rest = pcf - exact_sum([g.emissions for g in top])
    return (
        *top,
        HotspotGroup(
            key="REST",
            emissions=rest,
            share=share(rest, pcf) if pcf > 0 else None,
            cum=Decimal("100.0000") if pcf > 0 else None,
            pareto80=False if pcf > 0 else None,
            boundaries="",
        ),
    )


def indicators(
    positions: tuple[Position, ...], adds: tuple[AdditionalResult, ...], parts: dict[str, Part]
) -> Indicators:
    """05 6.4, 6.5 and 8.2 to 8.8 over the calculable positions and additional components."""
    calc = [p for p in positions if p.origin is not Origin.NOT_CALCULABLE]
    items = [weighted(c) for p in calc for c in p.components] + [weighted_add(a) for a in adds]
    pcf_add = exact_sum([a.emissions for a in adds])
    pcf = exact_sum([p.emissions for p in calc]) + pcf_add
    own = any(a.component.kind is AdditionalKind.OWN_MANUFACTURING for a in adds)
    fallback = _sum_components(calc, Origin.SUPPLIER_HYBRID, lambda c: c.fallback)
    est = exact_sum([p.emissions for p in calc if p.origin is Origin.SECONDARY_AVERAGE]) + fallback
    if est > 0:
        label = (
            "PCF (Kaufteile teilweise nur Materialherstellung)"
            if own
            else "PCF Kaufteile (teilweise nur Materialherstellung)"
        )
    else:
        label = "PCF" if own else "PCF Kaufteile"
    sp = exact_sum([p.emissions for p in calc if p.origin is Origin.SUPPLIER_PCF])
    site = _sum_components(calc, Origin.SUPPLIER_HYBRID, lambda c: c.kind in SITE_TYPES)
    inputs = _sum_components(
        calc,
        Origin.SUPPLIER_HYBRID,
        lambda c: c.kind in {ComponentType.MATERIAL, ComponentType.COMPONENT} and not c.fallback,
    )
    positive = pcf > 0
    bases, unknown, unknown_share = gwp_figures(items, pcf)
    exempted = [
        quantize(p.emissions * p.supplier_exempted_percent / HUNDRED, EMISSION_SCALE)
        for p in calc
        if p.supplier_exempted_percent is not None
    ]
    exempted_e = exact_sum(exempted) if exempted else None
    gap = exact_sum([p.processing_gap for p in calc])
    uncovered = exact_sum([p.processing_uncovered for p in calc])
    lines_total, lines_prefill = input_lines(calc)
    known = [p for p in positions if p.mass is not None]
    mass_den = exact_sum([p.mass for p in known if p.mass is not None])
    mass_num = exact_sum(
        [p.mass for p in known if p.mass is not None and p.origin is not Origin.NOT_CALCULABLE]
    )
    v_total = exact_sum([p.compare_value for p in calc if p.compare_value is not None]) + pcf_add
    f_total = exact_sum([p.site_emissions for p in calc])
    delta = pcf - f_total - v_total

    def delta_of(origin: Origin) -> Decimal:
        return exact_sum(
            [
                p.emissions - p.site_emissions - (p.compare_value or Decimal(0))
                for p in calc
                if p.origin is origin
            ]
        )

    undefined: list[Code] = []
    if not positive:
        undefined.append(Code.K_PCF_ZERO)
    if v_total == 0:
        undefined.append(Code.K_COMPARE_ZERO)
    if mass_den == 0:
        undefined.append(Code.K_COVERAGE_NO_MASS)
    return Indicators(
        pcf=pcf,
        label=label,
        uses_average_positions=any(
            p.origin is Origin.SECONDARY_AVERAGE or any(c.fallback for c in p.components)
            for p in calc
        ),
        secondary_sources=secondary_sources(calc, adds),
        pcf_supplier_pcf=sp,
        pcf_supplier_site=site,
        pcf_supplier_inputs=inputs,
        pcf_estimated=est,
        pcf_line_fallback=fallback,
        pcf_additional=pcf_add,
        sd_share=share(sp + site + inputs, pcf) if positive else None,
        share_pcf=share(sp, pcf) if positive else None,
        share_site=share(site, pcf) if positive else None,
        share_inputs=share(inputs, pcf) if positive else None,
        est_share=share(est, pcf) if positive else None,
        add_share=share(pcf_add, pcf) if positive else None,
        pds=mean(items, lambda w: w.pds) if positive else None,
        pds_sites=mean(items, lambda w: w.pds_sites) if positive else None,
        dqr=dqr_mean(items) if positive else None,
        dqr_unrated_share=share(exact_sum([w.emissions for w in items if w.unrated]), pcf)
        if positive
        else None,
        gwp_unknown_emissions=unknown,
        gwp_unknown_share=unknown_share,
        ipcc_bases=bases,
        supplier_exempted_emissions=exempted_e,
        supplier_exempted_share=share(exempted_e, pcf)
        if exempted_e is not None and positive
        else None,
        processing_gap_emissions=gap,
        processing_gap_share=share(gap, pcf) if positive else None,
        processing_uncovered_emissions=uncovered,
        processing_uncovered_share=share(uncovered, pcf) if positive else None,
        input_lines_total=lines_total,
        input_lines_prefill_unchanged=lines_prefill,
        coverage_positions=div(HUNDRED * len(calc), Decimal(len(positions)), PERCENT_SCALE),
        coverage_mass=share(mass_num, mass_den) if mass_den > 0 else None,
        product_mass=quantize(
            exact_sum([p.mass for p in positions if p.mass is not None]), QUANTITY_SCALE
        )
        if all(p.mass is not None for p in positions)
        else None,
        compare_value=v_total,
        site_value=f_total,
        delta=delta,
        delta_pcf=delta_of(Origin.SUPPLIER_PCF),
        delta_hybrid=delta_of(Origin.SUPPLIER_HYBRID),
        delta_rel=share(delta, v_total) if v_total != 0 else None,
        undefined=tuple(undefined),
        hotspots=hotspots(calc, adds, parts, pcf),
    )
