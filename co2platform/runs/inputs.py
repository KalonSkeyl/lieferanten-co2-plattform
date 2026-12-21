"""The loader of a product run (04 7.2, 05 2.13; 06 6.5): ERP, supplier and factor inputs at
the cutoff, put together as calc types. Callers are inside acting_as (operator)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from co2platform.calc.types import MasterData, PartType, ProductRunInput, RunParameters
from co2platform.erp.calc_inputs import product_inputs, supplier_inputs
from co2platform.factors.calc_inputs import factor_inputs
from co2platform.suppliers.calc_inputs import dataset_inputs

BERLIN = ZoneInfo("Europe/Berlin")


@dataclass(frozen=True, slots=True, kw_only=True)
class Settings:
    """The operator settings a run uses (03 PR-A), as the run head stores them."""

    default_country: str
    hotspot_n: int
    top_supplier_n: int


@dataclass(frozen=True, slots=True, kw_only=True)
class LoadedInput:
    """Everything calc needs for one product, and the versions the run copy names."""

    inputs: ProductRunInput
    params: RunParameters
    dataset_version_ids: tuple[uuid.UUID, ...]
    site_year_version_ids: tuple[uuid.UUID, ...]


def run_parameters(cutoff: datetime, settings: Settings) -> RunParameters:
    """05 2.13: cutoff_date is the date of the cutoff in Europe/Berlin, B = its year - 1."""
    cutoff_date = cutoff.astimezone(BERLIN).date()
    return RunParameters(
        run_year=cutoff_date.year - 1,
        cutoff=cutoff,
        cutoff_date=cutoff_date,
        default_country=settings.default_country,
        hotspot_n=settings.hotspot_n,
        top_supplier_n=settings.top_supplier_n,
    )


def load_product_input(
    product_no: str, cutoff: datetime, factor_set_version_id: uuid.UUID, settings: Settings
) -> LoadedInput | None:
    """None if the product has no live version at the cutoff. Without the factor set version
    (not published at the cutoff) MasterData.factor_set is None and calc answers
    RUN_FACTOR_SET_MISSING (05 5.3)."""
    erp = product_inputs(product_no, cutoff)
    if erp is None:
        return None
    params = run_parameters(cutoff, settings)
    purchased = [p.part_id for p in erp.parts if p.part_type is PartType.PURCHASED]
    supplier_ids = {p.supplier_id for p in erp.parts if p.supplier_id is not None}
    datasets = dataset_inputs(purchased, cutoff)
    factors = factor_inputs(cutoff, version_id=factor_set_version_id)
    master = MasterData(
        parts=erp.parts,
        suppliers=tuple(s for s in supplier_inputs(cutoff) if s.supplier_id in supplier_ids),
        datasets=datasets.datasets,
        factor_set=None if factors is None else factors.factor_set,
        factors=() if factors is None else tuple(factors.factors.values()),
    )
    return LoadedInput(
        inputs=ProductRunInput(product=erp.product, boms=erp.boms, master=master),
        params=params,
        dataset_version_ids=datasets.dataset_version_ids,
        site_year_version_ids=datasets.site_year_version_ids,
    )
