"""The loaders of a product run and of a Scope 3 run (04 7.2, 05 2.12, 2.13; 06 6.5): ERP,
supplier and factor inputs at the cutoff, put together as calc types. Callers are inside
acting_as (operator)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from zoneinfo import ZoneInfo

from co2platform.calc.types import (
    MasterData,
    Part,
    PartType,
    ProductRunInput,
    RunParameters,
    Scope3RunInput,
)
from co2platform.erp.calc_inputs import product_inputs, purchase_inputs, supplier_inputs
from co2platform.factors.calc_inputs import factor_inputs
from co2platform.suppliers.calc_inputs import DatasetInputs, additional_inputs, dataset_inputs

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


@dataclass(frozen=True, slots=True, kw_only=True)
class LoadedScope3:
    """Everything calc needs for the purchases of B, and the versions the run copy names."""

    inputs: Scope3RunInput
    params: RunParameters
    dataset_version_ids: tuple[uuid.UUID, ...]
    site_year_version_ids: tuple[uuid.UUID, ...]


def run_parameters(
    cutoff: datetime, settings: Settings, run_year: int | None = None
) -> RunParameters:
    """05 2.13: cutoff_date is the date of the cutoff in Europe/Berlin, B = its year - 1; a run
    passes the B of its head, so that head and copy name the same year (P09b review R9b-05)."""
    cutoff_date = cutoff.astimezone(BERLIN).date()
    return RunParameters(
        run_year=cutoff_date.year - 1 if run_year is None else run_year,
        cutoff=cutoff,
        cutoff_date=cutoff_date,
        default_country=settings.default_country,
        hotspot_n=settings.hotspot_n,
        top_supplier_n=settings.top_supplier_n,
    )


def load_product_input(
    product_no: str,
    cutoff: datetime,
    factor_set_version_id: uuid.UUID,
    settings: Settings,
    run_year: int | None = None,
) -> LoadedInput | None:
    """None if the product has no live version at the cutoff; `run_year` is B of the head. The
    additional components of the product come from suppliers (Plan P10b D2)."""
    erp = product_inputs(product_no, cutoff)
    if erp is None:
        return None
    master, datasets = _master(erp.parts, cutoff, factor_set_version_id)
    product = replace(erp.product, additional=additional_inputs(product_no, cutoff))
    return LoadedInput(
        inputs=ProductRunInput(product=product, boms=erp.boms, master=master),
        params=run_parameters(cutoff, settings, run_year),
        dataset_version_ids=datasets.dataset_version_ids,
        site_year_version_ids=datasets.site_year_version_ids,
    )


def load_scope3_input(
    cutoff: datetime,
    factor_set_version_id: uuid.UUID,
    settings: Settings,
    run_year: int | None = None,
) -> LoadedScope3:
    """05 9.1: the purchases of B (`run_year` of the head) with their parts and all BOMs read
    once (collecting loader, P09a review rule 2), then datasets, factors and suppliers as for a
    product run."""
    params = run_parameters(cutoff, settings, run_year)
    erp = purchase_inputs(params.run_year, cutoff)
    master, datasets = _master(erp.parts, cutoff, factor_set_version_id)
    return LoadedScope3(
        inputs=Scope3RunInput(
            purchases=erp.purchases,
            procurement_total_eur=erp.procurement_total_eur,
            master=master,
        ),
        params=params,
        dataset_version_ids=datasets.dataset_version_ids,
        site_year_version_ids=datasets.site_year_version_ids,
    )


def _master(
    parts: tuple[Part, ...], cutoff: datetime, factor_set_version_id: uuid.UUID
) -> tuple[MasterData, DatasetInputs]:
    """Datasets of the purchased parts, the factor set and the suppliers of the parts. Without
    the factor set version (not published at the cutoff) MasterData.factor_set is None and calc
    answers RUN_FACTOR_SET_MISSING (05 5.3)."""
    purchased = [p.part_id for p in parts if p.part_type is PartType.PURCHASED]
    supplier_ids = {p.supplier_id for p in parts if p.supplier_id is not None}
    datasets = dataset_inputs(purchased, cutoff)
    factors = factor_inputs(cutoff, version_id=factor_set_version_id)
    master = MasterData(
        parts=parts,
        suppliers=tuple(s for s in supplier_inputs(cutoff) if s.supplier_id in supplier_ids),
        datasets=datasets.datasets,
        factor_set=None if factors is None else factors.factor_set,
        factors=() if factors is None else tuple(factors.factors.values()),
    )
    return master, datasets
