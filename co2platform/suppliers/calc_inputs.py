"""Supplier inputs of a product run (05 2.6, 2.6.2; 06 `calc_*_inputs`): every dataset of the
parts with every version recorded up to the cutoff, its review stamps and the revocations, as
calc types; the choice among them stays in calc (selection.effectiveness, candidates).

Only frozen data is read (P08 review rule 2): the version with its lines and its site year
version; never SiteYear, DatasetDraft or the request item. Keys as in erp.calc_inputs:
part_id = part_no, supplier_id = str(supplier_org_id), dataset_id = str(dataset id). Callers are
inside acting_as (operator, RLS K1 of the supplier tables).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from co2platform.calc.types import (
    AdditionalComponent,
    AdditionalKind,
    Dqr,
    GwpBasis,
    HybridData,
    InputLine,
    LineKind,
    Scope1Basis,
    SiteBlock,
    Variant,
)
from co2platform.calc.types import (
    Dataset as CalcDataset,
)
from co2platform.calc.types import (
    DatasetVersion as CalcVersion,
)
from co2platform.suppliers.models import (
    AdditionalComponentVersion,
    Dataset,
    DatasetRevocation,
    DatasetVersion,
    SiteYearVersion,
    VersionLine,
)


@dataclass(frozen=True, slots=True)
class DatasetInputs:
    """The datasets and the ids of the stored versions whose content they hold (run copy)."""

    datasets: tuple[CalcDataset, ...]
    dataset_version_ids: tuple[uuid.UUID, ...]
    site_year_version_ids: tuple[uuid.UUID, ...]


def _site(version: DatasetVersion) -> SiteBlock | None:
    frozen = version.site_year_version
    if frozen is None or version.scope1 is None:
        return None
    return SiteBlock(
        data_year=frozen.data_year,
        reference_period_end=frozen.reference_period_end,
        country=frozen.country,
        scope1=version.scope1,
        scope1_other=version.scope1_other,
        scope1_basis=Scope1Basis(version.scope1_basis or Scope1Basis.UNCONFIRMED),
        coverage_percent=version.market_coverage_percent,
        s2_market=version.s2_market or Decimal(0),
        s2_rest=version.s2_rest or Decimal(0),
        gwp=GwpBasis(version.gwp_basis or GwpBasis.UNKNOWN),
    )


def _upstream_dqr(line: VersionLine) -> Dqr | None:
    """The reported DQR of a component line; only if all three grades are set. The core
    grades are whole numbers 1 to 5 (calc.types.Dqr), the column keeps four decimals."""
    technological = line.upstream_dqr_technological
    geographical = line.upstream_dqr_geographical
    temporal = line.upstream_dqr_temporal
    if technological is None or geographical is None or temporal is None:
        return None
    return Dqr(
        technological=int(technological), geographical=int(geographical), temporal=int(temporal)
    )


def input_line(line: VersionLine) -> InputLine:
    return InputLine(
        kind=LineKind(line.line_type),
        material_key=line.material_id,
        mass_kg=line.mass_kg_per_unit,
        pieces=line.pieces_per_unit,
        mass_kg_per_piece=line.mass_kg_per_piece,
        upstream_pcf=line.upstream_pcf,
        upstream_pds=line.upstream_pds,
        upstream_dqr=_upstream_dqr(line),
        gwp=GwpBasis(line.upstream_gwp_basis or GwpBasis.UNKNOWN),
        origin_country=line.origin_country,
        prefill_unchanged=line.prefill_unchanged,
        customer_supplied=line.customer_supplied,
    )


def _version(version: DatasetVersion, lines: list[VersionLine]) -> CalcVersion:
    hybrid = HybridData(
        trading_goods_confirmed=version.trading_goods_confirmed,
        site=_site(version),
        lines=tuple(input_line(line) for line in lines),
    )
    return CalcVersion(
        version=version.version,
        recorded_at=version.recorded_at,
        approved_at=version.approved_at,
        retracted_at=version.retracted_at,
        unit=version.unit,
        hybrid=hybrid,
    )


def dataset_inputs(part_nos: Collection[str], cutoff: datetime) -> DatasetInputs:
    """Datasets of the parts, of every data year, with at least one version recorded up to the
    cutoff; versions, lines and revocations as they were at the cutoff, sorted by key. The data
    year is not filtered: calc.selection.validity rejects the ones that expired or lie after B
    (REJ_EXPIRED, REJ_YEAR_AFTER_B), and the run then reports why (Plan P09a D5)."""
    datasets = list(Dataset.objects.filter(part__part_no__in=part_nos).select_related("part"))
    versions = list(
        DatasetVersion.objects.filter(dataset__in=datasets, recorded_at__lte=cutoff)
        .select_related("site_year_version")
        .order_by("dataset_id", "version")
    )
    lines: dict[uuid.UUID, list[VersionLine]] = defaultdict(list)
    for line in VersionLine.objects.filter(dataset_version__in=versions).order_by(
        "dataset_version_id", "line_no"
    ):
        lines[line.dataset_version_id].append(line)
    revocations: dict[uuid.UUID, list[datetime]] = defaultdict(list)
    for revocation in DatasetRevocation.objects.filter(
        dataset__in=datasets, revoked_at__lte=cutoff
    ).order_by("revoked_at"):
        revocations[revocation.dataset_id].append(revocation.revoked_at)
    by_dataset: dict[uuid.UUID, list[DatasetVersion]] = defaultdict(list)
    for version in versions:
        by_dataset[version.dataset_id].append(version)
    built = [
        CalcDataset(
            dataset_id=str(dataset.pk),
            part_id=dataset.part.part_no,
            supplier_id=str(dataset.supplier_org_id),
            data_year=dataset.data_year,
            variant=Variant(dataset.variant),
            reference_period_end=by_dataset[dataset.pk][-1].reference_period_end,
            versions=tuple(_version(v, lines[v.pk]) for v in by_dataset[dataset.pk]),
            revocations=tuple(revocations[dataset.pk]),
        )
        for dataset in datasets
        if by_dataset[dataset.pk]
    ]
    return DatasetInputs(
        datasets=tuple(sorted(built, key=lambda d: d.dataset_id)),
        dataset_version_ids=tuple(sorted(v.pk for v in versions)),
        site_year_version_ids=tuple(
            sorted({v.site_year_version_id for v in versions if v.site_year_version_id})
        ),
    )


def version_refs(
    keys: Collection[tuple[str, int]],
) -> dict[tuple[str, int], tuple[uuid.UUID, uuid.UUID | None]]:
    """The stored version and its frozen site year version per (dataset_id, version) of a calc
    position, one query; the run writes them into its position rows (Plan P09b D3)."""
    wanted = set(keys)
    rows = DatasetVersion.objects.filter(
        dataset_id__in={uuid.UUID(dataset_id) for dataset_id, _ in wanted}
    ).values_list("dataset_id", "version", "pk", "site_year_version_id")
    return {
        (str(dataset_id), version): (pk, site_year)
        for dataset_id, version, pk, site_year in rows
        if (str(dataset_id), version) in wanted
    }


def additional_inputs(product_no: str, cutoff: datetime) -> tuple[AdditionalComponent, ...]:
    """The additional components of a product at the cutoff (05 2.11): per component the highest
    version recorded until then, a deleted one counts as absent; sorted by component_id. Only
    entered values exist so far (Plan P10b D2), so own_site_year_version is always empty."""
    rows = AdditionalComponentVersion.objects.filter(
        additional_component__product__product_no=product_no, recorded_at__lte=cutoff
    )
    latest = rows.order_by("additional_component_id", "-version").distinct(
        "additional_component_id"
    )
    found = AdditionalComponentVersion.objects.filter(
        pk__in=latest.values("pk"), deleted=False
    ).select_related("additional_component")
    return tuple(
        sorted(
            (
                AdditionalComponent(
                    component_id=row.additional_component.component_id,
                    kind=AdditionalKind(row.kind),
                    value=row.value_kgco2e_per_piece or Decimal(0),
                    gwp=GwpBasis(row.gwp_basis or GwpBasis.UNKNOWN),
                    data_year=row.data_year,
                    reference_period_start=row.reference_period_start,
                    reference_period_end=row.reference_period_end,
                    primary=bool(row.is_primary),
                    source=(row.secondary_source_name or "", row.secondary_source_version or ""),
                )
                for row in found
            ),
            key=lambda component: component.component_id,
        )
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class SiteFacts:
    """What a PACT comment names of a frozen site year (05 13.4 blocks 4 and 13)."""

    allocation_key: str
    input_mode: str


def site_facts(ids: Collection[uuid.UUID]) -> dict[uuid.UUID, SiteFacts]:
    """The allocation key and the input mode of the site year versions a run names (one
    query). Inside acting_as."""
    rows = SiteYearVersion.objects.filter(pk__in=ids).values_list(
        "pk", "allocation_key", "input_mode"
    )
    return {pk: SiteFacts(allocation_key=key, input_mode=mode) for pk, key, mode in rows}
