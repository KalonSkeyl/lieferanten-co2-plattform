"""Change set of a factor file against the stored factors (03 L.1, 06 10.4): new factors, new
versions of existing ones, unchanged rows; only append, nothing is overwritten or deleted.

Callers are inside acting_as. The fingerprint is the SHA-256 of the canonical change set and the
requested draft, so a check and an apply of the same file against the same stock agree.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from django.db.models import Max

from co2platform.factors.models import (
    EmissionFactor,
    EmissionFactorVersion,
    FactorSet,
    FactorSetEntry,
    FactorSetVersion,
)
from co2platform.factors.rows import CONTENT, IDENTITY, FactorRow, fac
from co2platform.platform.csvio import Finding

NEW: Final = "new"
VERSION: Final = "version"
UNCHANGED: Final = "unchanged"


@dataclass(frozen=True, slots=True)
class Change:
    row: FactorRow
    kind: str


@dataclass(frozen=True, slots=True)
class ChangeSet:
    changes: tuple[Change, ...]
    findings: tuple[Finding, ...]

    def counts(self) -> dict[str, int]:
        return {
            kind: sum(c.kind == kind for c in self.changes) for kind in (NEW, VERSION, UNCHANGED)
        }

    @property
    def has_changes(self) -> bool:
        return any(change.kind != UNCHANGED for change in self.changes)

    def fingerprint(self, factor_set_id: str) -> bytes:
        canonical: list[object] = [factor_set_id]
        canonical += [
            [
                change.kind,
                *map(str, change.row.attributes(("factor_id", *IDENTITY, *CONTENT)).values()),
            ]
            for change in sorted(self.changes, key=lambda c: c.row.factor_id)
        ]
        return hashlib.sha256(json.dumps(canonical, ensure_ascii=False).encode()).digest()


def _stored_attributes(factor: EmissionFactor, version: EmissionFactorVersion) -> dict[str, object]:
    identity = {name: getattr(factor, name) for name in IDENTITY}
    content = {name: getattr(version, name) for name in CONTENT if name != "value"}
    return {**identity, **content, "value": version.value}


def plan_changes(rows: Sequence[FactorRow]) -> ChangeSet:
    factors = {
        factor.factor_id: factor
        for factor in EmissionFactor.objects.filter(factor_id__in=[row.factor_id for row in rows])
    }
    latest: dict[uuid.UUID, EmissionFactorVersion] = {}
    for version in EmissionFactorVersion.objects.filter(
        emission_factor__in=factors.values()
    ).order_by("emission_factor_id", "version"):
        latest[version.emission_factor_id] = version
    changes: list[Change] = []
    findings: list[Finding] = []
    for row in rows:
        factor = factors.get(row.factor_id)
        if factor is None:
            changes.append(Change(row, NEW))
            continue
        stored = _stored_attributes(factor, latest[factor.pk])
        moved = [name for name in IDENTITY if stored[name] != getattr(row, name)]
        if moved:
            findings.append(
                fac(
                    "FAC_IMMUTABLE_CHANGED",
                    line=row.line,
                    column=moved[0],
                    value=str(getattr(row, moved[0])),
                    n=row.line,
                    attribute=moved[0],
                    factor_id=row.factor_id,
                )
            )
            continue
        same = all(stored[name] == getattr(row, name) for name in CONTENT)
        changes.append(Change(row, UNCHANGED if same else VERSION))
    return ChangeSet(tuple(changes), tuple(findings))


def _version(
    factor: EmissionFactor, row: FactorRow, number: int, user_id: uuid.UUID | None
) -> EmissionFactorVersion:
    return EmissionFactorVersion(
        emission_factor=factor,
        version=number,
        recorded_by_id=user_id,
        **row.attributes(CONTENT),
    )


def write_changes(
    changes: ChangeSet, *, user_id: uuid.UUID | None, draft_id: str | None
) -> FactorSetVersion | None:
    """Append factors and versions; with draft_id also a draft factor set with one entry per
    triple of the file (03 L.1 checkbox, AK-338). Inside acting_as of an operator_admin."""
    by_id: dict[str, EmissionFactor] = {
        factor.factor_id: factor
        for factor in EmissionFactor.objects.filter(
            factor_id__in=[change.row.factor_id for change in changes.changes]
        )
    }
    new = [change.row for change in changes.changes if change.kind == NEW]
    created = EmissionFactor.objects.bulk_create(
        EmissionFactor(factor_id=row.factor_id, **row.attributes(IDENTITY)) for row in new
    )
    by_id.update({factor.factor_id: factor for factor in created})
    numbers = dict(
        EmissionFactorVersion.objects.filter(emission_factor__in=by_id.values())
        .values("emission_factor_id")
        .annotate(top=Max("version"))
        .values_list("emission_factor_id", "top")
    )
    EmissionFactorVersion.objects.bulk_create(
        _version(
            by_id[c.row.factor_id], c.row, numbers.get(by_id[c.row.factor_id].pk, 0) + 1, user_id
        )
        for c in changes.changes
        if c.kind != UNCHANGED
    )
    if draft_id is None:
        return None
    factor_set = FactorSet.objects.create(factor_set_id=draft_id)
    draft = FactorSetVersion.objects.create(
        factor_set_ref=factor_set, version=1, created_by_id=user_id
    )
    FactorSetEntry.objects.bulk_create(
        FactorSetEntry(
            factor_set_version=draft,
            activity_key=change.row.activity_key,
            region=change.row.region,
            includes_processing=change.row.includes_processing,
            emission_factor=by_id[change.row.factor_id],
        )
        for change in changes.changes
    )
    return draft
