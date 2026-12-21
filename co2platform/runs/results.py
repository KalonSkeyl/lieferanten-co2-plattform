"""Result rows of a run (05 12.1 Nr. 3 and 4; 04 runs_position_result, runs_hotspot): calc
positions and hotspot lists as column values. The values come only from the calc result, so a
replay compares them without the database (I-18); the keys of stored ERP and supplier rows
(part, part version, dataset version) are looked up when the run writes them (Plan P09b D3).
Callers are inside acting_as (operator)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Any, Final

from co2platform.calc.indicators import hotspots
from co2platform.calc.numbers import CALC_CONTEXT, quantize
from co2platform.calc.types import Hotspots, Origin, Part, Position, Purchase
from co2platform.calc.types import Scope3Result as CalcScope3
from co2platform.erp.calc_inputs import part_refs
from co2platform.runs.models import Hotspot, PositionResult, Run
from co2platform.runs.snapshot import dump
from co2platform.suppliers.calc_inputs import version_refs

# The four dimensions of 05 8.7; a Scope 3 run has no BOM path and stores the last three
# (Plan P09b D5).
PRODUCT_DIMENSIONS: Final = ("position", "part", "supplier", "material")
SCOPE3_DIMENSIONS: Final = ("part", "supplier", "material")
# Figures of 05 9 without a column of their own (04 runs_scope3_result `report`, `internal`).
SCOPE3_REPORT: Final = (
    "share_pcf",
    "share_site",
    "share_inputs",
    "secondary_sources",
    "data_years_unknown",
    "ipcc_bases",
    "gwp_unknown_share",
    "warning_counts",
    "input_lines_total",
    "input_lines_prefill_unchanged",
    "customer_supplied_double_kg",
    "undefined",
    "uncaptured_by_code",
)
SCOPE3_INTERNAL: Final = ("uncaptured_parts", "unranked")
THOUSAND: Final = Decimal(1000)
T_SCALE: Final = 9


def position_values(
    position: Position, part: Part | None, purchase: Purchase | None = None
) -> dict[str, Any]:
    """The columns of runs_position_result that calc gives (05 12.1 Nr. 3, 6.5): E_k, F_k, A_k
    and V_k for a calculable position, the codes, the candidates with their REJ_* and DS_* codes
    and, in a Scope 3 run, the purchase of the part (05 9.1)."""
    calculable = position.origin is not Origin.NOT_CALCULABLE
    return {
        "path": "/".join(str(n) for n in position.path),
        "q_k": position.quantity,
        "w_p": None if part is None else part.kg_per_base_unit,
        "m_k": position.mass,
        "supplier_org_id": None
        if position.supplier_id is None
        else uuid.UUID(position.supplier_id),
        "boundary": None if position.boundary is None else position.boundary.value,
        "dataset_id": None if position.dataset is None else uuid.UUID(position.dataset[0]),
        "variant": None if position.variant is None else position.variant.value,
        "data_origin": position.origin.value,
        "main_code": position.main.value,
        "detail_codes": [code.value for code in position.codes],
        "candidates": [
            *({"dataset_id": dataset, "code": code.value} for dataset, code in position.rejected),
            *dump(position.unusable),
        ],
        "components": dump(position.components),
        "e_k": position.emissions,
        "f_k": position.site_emissions if calculable else None,
        "a_k": position.average,
        "v_k": position.compare_value,
        "processing_gap_k": position.processing_gap if calculable else None,
        "supplier_exempted_percent": position.supplier_exempted_percent,
        "purchase_quantity": None if purchase is None else purchase.quantity,
        "purchase_value_eur": None if purchase is None else purchase.value_eur,
    }


def hotspot_values(hotspots: Hotspots, dimensions: Sequence[str]) -> list[dict[str, Any]]:
    """The whole list of every dimension, ranked from 1 (05 8.7 "Gespeichert wird die
    vollständige Liste"); the REST row is display only."""
    return [
        {
            "dimension": dimension,
            "rank": rank,
            "group_key": group.key,
            "boundary": group.boundaries,
            "e": group.emissions,
            "share": group.share,
            "cum": group.cum,
            "pareto80": group.pareto80,
        }
        for dimension in dimensions
        for rank, group in enumerate(getattr(hotspots, dimension), start=1)
    ]


def store_positions(
    run: Run,
    rows: Sequence[tuple[Position, Purchase | None]],
    parts: Mapping[str, Part],
    cutoff: datetime,
) -> None:
    """One row per position in the order of the result (seq from 1), with the ERP part and its
    version at the cutoff and the stored dataset version (two lookups, one insert)."""
    refs = part_refs({position.part_id for position, _ in rows}, cutoff)
    versions = version_refs({p.dataset for p, _ in rows if p.dataset is not None})
    stored: list[PositionResult] = []
    for seq, (position, purchase) in enumerate(rows, start=1):
        part = parts.get(position.part_id)
        ref = refs[position.part_id]
        version = None if position.dataset is None else versions[position.dataset]
        stored.append(
            PositionResult(
                run=run,
                seq=seq,
                part_id=ref.part_id,
                part_version=ref.version,
                unit=ref.unit if part is None else part.base_unit,
                dataset_version_id=None if version is None else version[0],
                site_year_version_id=None if version is None else version[1],
                **position_values(position, part, purchase),
            )
        )
    PositionResult.objects.bulk_create(stored)


def store_hotspots(run: Run, hotspots: Hotspots, dimensions: Sequence[str]) -> None:
    Hotspot.objects.bulk_create(
        Hotspot(run=run, **values) for values in hotspot_values(hotspots, dimensions)
    )


def scope3_values(result: CalcScope3) -> dict[str, Any]:
    """The row of runs_scope3_result (05 12.1 Nr. 5); `report` carries scope3_cat1_t as `t`
    (kg / 1000 exact, 9 places, 05 9.1) and the uncaptured values by code (05 9.3)."""
    dqr = result.dqr or (None, None, None)
    years = result.data_years or (None, None)
    cents = Decimal("0.00")  # the sums of value_eur keep the two places of the column when empty
    with localcontext(CALC_CONTEXT):
        tonnes = quantize(result.emissions_kg / THOUSAND, T_SCALE)
    return {
        "scope3_cat1_kg": result.emissions_kg,
        "subset_coverage_parts": result.subset_coverage_parts,
        "subset_coverage_value": result.subset_coverage_value,
        "procurement_coverage": result.procurement_coverage,
        "subset_complete": result.subset_complete,
        "v_total_eur": result.value_total + cents,
        "sd_share": result.sd_share,
        "est_share": result.est_share,
        "pds_percent": result.pds,
        "pds_sites_percent": result.pds_sites,
        "dqr_technological": dqr[0],
        "dqr_geographical": dqr[1],
        "dqr_temporal": dqr[2],
        "older_data_share": result.older_data_share,
        "data_year_min": years[0],
        "data_year_max": years[1],
        "uncaptured_value_eur": result.uncaptured_eur + cents,
        "top_n_value_share": result.top_n_value_share,
        "top_n_value_share_total": result.top_n_value_share_total,
        "top_n_complete": result.top_n_complete,
        "value_share_supplier_data": result.value_share_supplier_data,
        "value_share_supplier_data_total": result.value_share_supplier_data_total,
        "report": {
            "t": dump(tonnes),
            **{name: dump(getattr(result, name)) for name in SCOPE3_REPORT},
        },
        "internal": {name: dump(getattr(result, name)) for name in SCOPE3_INTERNAL},
    }


def rank_values(result: CalcScope3) -> list[dict[str, Any]]:
    """runs_supplier_rank: the ranking of 05 9.2 from rank 1 (REQ-046)."""
    return [
        {
            "rank": rank,
            "supplier_org_id": uuid.UUID(supplier.supplier_id),
            "value_eur": supplier.value_eur,
            "share_value": supplier.share,
            "value_covered": supplier.value_covered,
            "cum_share_value": supplier.cum,
            "supplier_data_status": supplier.data_status,
            "parts_supplier_data": supplier.parts_supplier_data,
            "parts_total": supplier.parts_total,
        }
        for rank, supplier in enumerate(result.suppliers, start=1)
    ]


def scope3_hotspots(result: CalcScope3, parts: Mapping[str, Part]) -> Hotspots:
    """05 8.7 applied to P_B (Plan P09b D5): the calculable parts of the run as positions,
    shares of the Scope 3 sum; calc.indicators.hotspots needs its decimal context."""
    calc = [position for _, position in result.rows if position.origin is not Origin.NOT_CALCULABLE]
    with localcontext(CALC_CONTEXT):
        return hotspots(calc, (), dict(parts), result.emissions_kg)
