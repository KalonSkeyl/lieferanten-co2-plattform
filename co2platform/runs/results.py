"""Result rows of a run (05 12.1 Nr. 3 and 4; 04 runs_position_result, runs_hotspot): calc
positions and hotspot lists as column values. The values come only from the calc result, so a
replay compares them without the database (I-18); the keys of stored ERP and supplier rows
(part, part version, dataset version) are looked up when the run writes them (Plan P09b D3).
Callers are inside acting_as (operator)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from co2platform.calc.types import Hotspots, Origin, Part, Position, Purchase
from co2platform.erp.calc_inputs import part_refs
from co2platform.runs.models import Hotspot, PositionResult, Run
from co2platform.runs.snapshot import dump
from co2platform.suppliers.calc_inputs import version_refs

# The four dimensions of 05 8.7; a Scope 3 run has no BOM path and stores the last three
# (Plan P09b D5).
PRODUCT_DIMENSIONS: Final = ("position", "part", "supplier", "material")
SCOPE3_DIMENSIONS: Final = ("part", "supplier", "material")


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
