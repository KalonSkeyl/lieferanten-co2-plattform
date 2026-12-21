"""Factor inputs of a run (05 5.3, 2.9, 2.10): the active factor set at the cutoff, or a chosen
published version, and its factors with every version recorded until then, as calc types; calc
itself stays pure."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from co2platform.calc.types import Factor, FactorEntry, FactorSet, FactorVersion, GwpBasis
from co2platform.factors.models import (
    EmissionFactorVersion,
    FactorSetActivation,
    FactorSetEntry,
    FactorSetVersion,
    MaterialVersion,
)


@dataclass(frozen=True, slots=True)
class FactorInputs:
    factor_set: FactorSet
    factors: dict[str, Factor]


def _version(row: EmissionFactorVersion) -> FactorVersion:
    factor = row.emission_factor
    return FactorVersion(
        version=row.version,
        recorded_at=row.recorded_at,
        value=row.value,
        unit=factor.unit_denominator,
        region=factor.region,
        reference_year=row.factor_year,
        technological=row.technology_representativeness,
        gwp=GwpBasis(row.gwp_basis),
        valid_from=factor.valid_from,
        valid_to=factor.valid_to,
        deleted=row.deleted,
        source_name=row.source_name,
        source_version=row.source_version,
    )


def factor_inputs(cutoff: datetime, *, version_id: uuid.UUID | None = None) -> FactorInputs | None:
    """The latest activation with activated_at <= cutoff (05 2.10); None without one.

    With version_id the activations are skipped and exactly that factor set version is loaded
    (the run parameter factor_set_id of 05 5.3, the set a helper run is submitted with); a draft
    at the cutoff (published_at > cutoff) or an unknown version counts as not there, like a
    missing set (RUN_FACTOR_SET_MISSING).

    Entries carry the region of their factor (P04 review), versions keep factor_year None as
    unknown; tuples are sorted by key. Callers are inside acting_as.
    """
    if version_id is None:
        version_id = (
            FactorSetActivation.objects.filter(activated_at__lte=cutoff)
            .order_by("-activated_at", "-id")
            .values_list("factor_set_version_id", flat=True)
            .first()
        )
    version = (
        None
        if version_id is None
        else FactorSetVersion.objects.select_related("factor_set_ref")
        .filter(pk=version_id, status="published", published_at__lte=cutoff)
        .first()
    )
    if version is None:
        return None
    entries = list(
        FactorSetEntry.objects.filter(factor_set_version=version).select_related("emission_factor")
    )
    rows = EmissionFactorVersion.objects.filter(
        emission_factor__in=[entry.emission_factor for entry in entries], recorded_at__lte=cutoff
    ).select_related("emission_factor")
    versions: dict[str, list[FactorVersion]] = defaultdict(list)
    processing: dict[str, bool] = {}
    for row in rows:
        key = row.emission_factor.factor_id
        versions[key].append(_version(row))
        processing[key] = row.emission_factor.includes_processing
    factor_set = FactorSet(
        factor_set_id=version.factor_set_ref.factor_set_id,
        version=version.version,
        published=version.status == "published",
        entries=tuple(
            sorted(
                (
                    FactorEntry(
                        factor_id=entry.emission_factor.factor_id,
                        activity_key=entry.activity_key,
                        region=entry.emission_factor.region,
                    )
                    for entry in entries
                ),
                key=lambda e: (e.activity_key, e.region, e.factor_id),
            )
        ),
        rer_members=tuple(sorted(version.region_members_rer)),
    )
    factors = {
        key: Factor(
            factor_id=key,
            includes_processing=processing[key],
            versions=tuple(sorted(found, key=lambda v: v.version)),
        )
        for key, found in sorted(versions.items())
    }
    return FactorInputs(factor_set, factors)


def fossil_carbon(material_keys: Collection[str], cutoff: datetime) -> dict[str, Decimal | None]:
    """Per material key the fossil carbon content in kg C per kg of the highest version recorded
    until the cutoff (05 13.3); an unknown material, a deleted version or an empty content gives
    None (EXP_FOSSIL_CARBON_UNKNOWN). Inside acting_as."""
    rows = (
        MaterialVersion.objects.filter(
            material__material_key__in=material_keys, recorded_at__lte=cutoff
        )
        .order_by("material_id", "-version")
        .distinct("material_id")
        .values_list("material__material_key", "deleted", "fossil_carbon_kg_per_kg")
    )
    found = {key: None if deleted else value for key, deleted, value in rows}
    return {key: found.get(key) for key in material_keys}
