"""Write services of the factor database (03 L.1, PR-A Nr. 6, 06 11.10 seed_factors)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.factors.changes import (
    UNCHANGED,
    VERSION,
    Change,
    ChangeSet,
    plan_changes,
    write_changes,
)
from co2platform.factors.models import (
    FactorSet,
    Material,
    MaterialAlias,
    MaterialAliasVersion,
    MaterialVersion,
)
from co2platform.factors.rows import COLUMNS, check_rows
from co2platform.platform import limits
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.csvio import CsvTable, read_table
from co2platform.platform.errors import ValidationFailed
from co2platform.platform.locks import LockNamespace, lock_calc_inputs_shared, lock_exclusive

SEED_DIR: Final = Path(__file__).with_name("seed")
SEED_FACTORS: Final = SEED_DIR / "factors.csv"
SEED_MATERIALS: Final = SEED_DIR / "materials.csv"
SEED_SET_ID: Final = "SEED"
MATERIAL_COLUMNS: Final = (
    "material_key",
    "name",
    "fossil_carbon_kg_per_kg",
    "requires_evidence",
    "aliases",
)
# Material search of 03 E.6: upper case without blanks, dots, hyphens and slashes.
ALIAS_NOISE: Final = re.compile(r"[\s./-]")


@dataclass(frozen=True, slots=True)
class SeedLoad:
    factors: int
    materials: int
    draft_created: bool


@dataclass(frozen=True, slots=True)
class SeedMaterial:
    material_key: str
    name: str
    fossil_carbon_kg_per_kg: Decimal
    requires_evidence: bool
    aliases: tuple[str, ...]


def normalize_alias(text: str) -> str:
    return ALIAS_NOISE.sub("", text).upper()


def _table(path: Path, columns: tuple[str, ...]) -> CsvTable:
    table = read_table(
        path.read_bytes(),
        columns=columns,
        delimiters=";",
        max_bytes=limits.FACTOR_IMPORT_MAX_BYTES,
        max_rows=limits.FACTOR_IMPORT_MAX_ROWS,
    )
    if table.errors:
        raise ValueError(f"{path.name}: {table.errors[0].text}")
    return table


def seed_materials() -> list[SeedMaterial]:
    return [
        SeedMaterial(
            material_key=row.cells["material_key"],
            name=row.cells["name"],
            fossil_carbon_kg_per_kg=Decimal(row.cells["fossil_carbon_kg_per_kg"].replace(",", ".")),
            requires_evidence=row.cells["requires_evidence"] == "true",
            aliases=tuple(alias for alias in row.cells["aliases"].split("|") if alias),
        )
        for row in _table(SEED_MATERIALS, MATERIAL_COLUMNS).rows
    ]


def seed_changes() -> ChangeSet:
    """The shipped factor file through the checks of every factor import (06 11.10)."""
    rows, findings = check_rows(_table(SEED_FACTORS, COLUMNS))
    if findings:
        raise ValueError(f"{SEED_FACTORS.name}: {findings[0].text}")
    return plan_changes(rows)


def _only_missing(changes: ChangeSet) -> ChangeSet:
    """The seed only adds what is missing (06 11.10): a stored factor keeps its newest version,
    also an operator correction by import, and one with another identity stops the load."""
    if changes.findings:
        detail = " ".join(finding.text for finding in changes.findings)
        raise ValidationFailed(
            {
                "seed": "Der mitgelieferte Seed wurde nicht geladen, es wurde nichts geändert."
                f" {SEED_FACTORS.name}: {detail}"
            }
        )
    return ChangeSet(
        tuple(
            Change(change.row, UNCHANGED if change.kind == VERSION else change.kind)
            for change in changes.changes
        ),
        (),
    )


def _add_materials(materials: list[SeedMaterial], user_id: uuid.UUID | None) -> int:
    known = set(
        Material.objects.filter(material_key__in=[m.material_key for m in materials]).values_list(
            "material_key", flat=True
        )
    )
    added = 0
    for item in materials:
        if item.material_key in known:
            continue
        material = Material.objects.create(material_key=item.material_key)
        MaterialVersion.objects.create(
            material=material,
            version=1,
            name=item.name,
            fossil_carbon_kg_per_kg=item.fossil_carbon_kg_per_kg,
            requires_evidence=item.requires_evidence,
            recorded_by_id=user_id,
        )
        for text in item.aliases:
            alias = MaterialAlias.objects.create(
                material=material,
                alias_text=text,
                alias_normalized=normalize_alias(text),
                origin="curated",
                created_by_id=user_id,
            )
            MaterialAliasVersion.objects.create(
                alias=alias, version=1, origin="curated", recorded_by_id=user_id
            )
        added += 1
    return added


def load_seed(actor: Actor, *, system: bool = False) -> SeedLoad:
    """Factors, catalog with aliases and the draft factor set SEED v1 in one transaction; only
    what is missing (06 11.10). system=True is seed_factors (F02-01 (2), AU-02 system.seed): no
    user in the rows and the audit; otherwise RZ-81 with AU-45 factor_seed.loaded."""
    authorize(actor, "RZ-79")
    authorize(actor, "RZ-81")
    user_id = None if system else actor.user_id
    with acting_as(actor):
        lock_exclusive(LockNamespace.FACTOR_IMPORT)
        lock_calc_inputs_shared()
        changes = _only_missing(seed_changes())
        materials = _add_materials(seed_materials(), user_id)
        fresh = not FactorSet.objects.filter(factor_set_id=SEED_SET_ID).exists()
        draft = write_changes(changes, user_id=user_id, draft_id=SEED_SET_ID if fresh else None)
        counts = changes.counts()
        result = SeedLoad(counts["new"] + counts["version"], materials, draft is not None)
        if not (changes.has_changes or materials or draft):
            return result
        seed_set = FactorSet.objects.get(factor_set_id=SEED_SET_ID)
        sources = sorted({change.row.source_name for change in changes.changes})
        audit.record(
            action="system.seed" if system else "factor_seed.loaded",
            object_type="factor_set",
            object_id=seed_set.pk,
            actor_user_id=user_id,
            actor_org_id=None if system else actor.org_id,
            new={
                "factor_set_id": SEED_SET_ID,
                "version": 1,
                "status": "draft",
                "entries": len(changes.changes) if draft else 0,
                "new": counts["new"],
                "versions": counts["version"],
                "materials": materials,
                "sources": ", ".join(sources),
            },
        )
    return result
