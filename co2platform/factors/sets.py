"""Factor sets of 03 L.2 Nr. 4 and PR-A Nr. 6: list, seed, publish, activate (E2)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Final

from django.db.models import Count, F
from django.db.models.functions import Now

from co2platform.accounts.policy import authorize, can
from co2platform.accounts.setup import default_country, record_setup_step
from co2platform.audit import api as audit
from co2platform.factors.models import (
    EmissionFactorVersion,
    FactorSetActivation,
    FactorSetEntry,
    FactorSetVersion,
)
from co2platform.factors.services import SEED_FACTORS, SEED_MATERIALS, seed_changes, seed_materials
from co2platform.platform import limits
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict, NotFound, ValidationFailed
from co2platform.platform.locks import lock_calc_inputs_shared

STATUS_LABELS: Final = {"draft": "Entwurf", "published": "veröffentlicht"}
ELECTRICITY: Final = "electricity_grid"
TEXTS: Final = {
    "E_STATUS_CHANGED": (
        "Diese Aktion ist im Status \u201a{status}' nicht möglich. Laden Sie die Seite neu."
    ),
    "H_FS_NO_ELECTRICITY_DEFAULT_COUNTRY": (
        "Für {country} fehlt ein Stromfaktor. Die Rechenhilfe kann dann für Standorte in"
        " {country} keine Werte berechnen."
    ),
    "VAL_HINTS": "Setzen Sie das Kästchen \u201aHinweise geprüft'.",
    "ACTIVATE": (
        "Neue Berechnungen verwenden ab jetzt {id} v{n}. Gespeicherte Läufe und Exporte bleiben"
        " unverändert. Bereits eingereichte Werte aus der Rechenhilfe bleiben mit dem"
        " Faktorsatz gerechnet, der beim Einreichen aktiv war ({k} Positionen); sonst änderte"
        " sich ein freigegebener Lieferantenwert ohne Zutun des Lieferanten. Neue Werte"
        " entstehen erst mit einer neuen Einreichung."
    ),
    "NO_SEED": (
        "Kein Seed-Faktorsatz installiert. Laden Sie Faktoren als CSV hoch"
        " (Faktor-Datenbank \u203a Import)."
    ),
}


@dataclass(frozen=True, slots=True)
class SetRow:
    id: uuid.UUID
    factor_set_id: str
    version: int
    status: str
    status_label: str
    entries: int
    active: bool
    may_publish: bool
    may_activate: bool


@dataclass(frozen=True, slots=True)
class SetList:
    rows: list[SetRow]
    may_load_seed: bool


@dataclass(frozen=True, slots=True)
class SeedOffer:
    installed: bool
    factors: int
    materials: int
    aliases: int


@dataclass(frozen=True, slots=True)
class ActivationPage:
    id: uuid.UUID
    dialog: str
    hints: list[str]


def is_draft(version: FactorSetVersion) -> bool:
    """FSDRAFT (02): only a draft can be published."""
    return version.status == "draft"


def is_published(version: FactorSetVersion) -> bool:
    """FSPUB (02): only a published version can be activated."""
    return version.status == "published"


def _status_conflict(version: FactorSetVersion) -> Conflict:
    text = TEXTS["E_STATUS_CHANGED"].format(status=STATUS_LABELS[version.status])
    return Conflict("E_STATUS_CHANGED", text=text)


def active_version_id() -> uuid.UUID | None:
    return (
        FactorSetActivation.objects.order_by("-activated_at", "-id")
        .values_list("factor_set_version_id", flat=True)
        .first()
    )


def factor_sets(actor: Actor) -> SetList:
    """RZ-80: every version with status, entry count and the active one (03 L.2)."""
    authorize(actor, "RZ-80")
    with acting_as(actor):
        active = active_version_id()
        versions = list(
            FactorSetVersion.objects.select_related("factor_set_ref")
            .annotate(entry_count=Count("entries"))
            .order_by("factor_set_ref__factor_set_id", "version")
        )
    publish, activate = can(actor, "RZ-96"), can(actor, "RZ-82")
    rows = [
        SetRow(
            id=v.pk,
            factor_set_id=v.factor_set_ref.factor_set_id,
            version=v.version,
            status=v.status,
            status_label=STATUS_LABELS[v.status],
            entries=v.entry_count,
            active=v.pk == active,
            may_publish=publish and is_draft(v),
            may_activate=activate and is_published(v) and v.pk != active,
        )
        for v in versions
    ]
    return SetList(rows, can(actor, "RZ-81"))


def seed_offer(actor: Actor) -> SeedOffer:
    """PR-A Nr. 6: counts of the shipped seed before loading; PR-A.F4 without the files."""
    authorize(actor, "RZ-81")
    if not (SEED_FACTORS.exists() and SEED_MATERIALS.exists()):
        return SeedOffer(False, 0, 0, 0)
    materials = seed_materials()
    with acting_as(actor):
        factors = len(seed_changes().changes)
    return SeedOffer(True, factors, len(materials), sum(len(m.aliases) for m in materials))


def _version(version_id: uuid.UUID) -> FactorSetVersion:
    version = (
        FactorSetVersion.objects.select_related("factor_set_ref").filter(pk=version_id).first()
    )
    if version is None:
        raise NotFound
    return version


def publish_factor_set(actor: Actor, version_id: uuid.UUID) -> None:
    """RZ-96 FSDRAFT: draft -> published as a conditional update; the version is then fixed."""
    authorize(actor, "RZ-96")
    with acting_as(actor):
        version = _version(version_id)
        if not is_draft(version):
            raise _status_conflict(version)
        changed = FactorSetVersion.objects.filter(
            pk=version.pk, status="draft", lock_version=version.lock_version
        ).update(status="published", published_at=Now(), lock_version=F("lock_version") + 1)
        if changed != 1:
            raise _status_conflict(_version(version_id))
        audit.record(
            action="factor_set.published",
            object_type="factor_set",
            object_id=version.factor_set_ref_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            new={
                "factor_set_id": version.factor_set_ref.factor_set_id,
                "version": version.version,
                "status": "published",
                "entries": FactorSetEntry.objects.filter(factor_set_version=version).count(),
            },
        )


def _hints(version: FactorSetVersion) -> list[str]:
    """H_FS_NO_ELECTRICITY_DEFAULT_COUNTRY (PR-A.F6): no grid electricity for the own country."""
    country = default_country()
    covered = FactorSetEntry.objects.filter(
        factor_set_version=version, activity_key=ELECTRICITY, region=country
    ).exists()
    return [] if covered else [TEXTS["H_FS_NO_ELECTRICITY_DEFAULT_COUNTRY"].format(country=country)]


def activation_page(actor: Actor, version_id: uuid.UUID) -> ActivationPage:
    """Confirmation of L.2 Nr. 4 with the hints of the factor set (AK-009)."""
    authorize(actor, "RZ-82")
    with acting_as(actor):
        version = _version(version_id)
        if not is_published(version):
            raise _status_conflict(version)
        hints = _hints(version)
    name = version.factor_set_ref.factor_set_id
    return ActivationPage(
        version.pk, TEXTS["ACTIVATE"].format(id=name, n=version.version, k=0), hints
    )


def activate_factor_set(actor: Actor, version_id: uuid.UUID, *, hints_checked: bool) -> None:
    """RZ-82 FSPUB: append an activation (05 2.10), audit, then setup step E2 (06 5.3)."""
    authorize(actor, "RZ-82")
    with acting_as(actor):
        version = _version(version_id)
        if not is_published(version):
            raise _status_conflict(version)
        if _hints(version) and not hints_checked:
            raise ValidationFailed({"hints_checked": TEXTS["VAL_HINTS"]})
        lock_calc_inputs_shared()
        previous = active_version_id()
        FactorSetActivation.objects.create(
            factor_set_version=version, activated_by_id=actor.user_id
        )
        audit.record(
            action="factor_set.activated",
            object_type="factor_set",
            object_id=version.factor_set_ref_id,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            old={"active": None if previous is None else str(previous)},
            new={
                "active": str(version.pk),
                "factor_set_id": version.factor_set_ref.factor_set_id,
                "version": version.version,
            },
        )
        record_setup_step(actor, "E2")


@dataclass(frozen=True, slots=True)
class FactorRow:
    factor_id: str
    activity_key: str
    region: str
    value: str
    unit: str
    factor_year: int | None
    source: str
    licence: str
    source_url: str


@dataclass(frozen=True, slots=True)
class FactorList:
    rows: list[FactorRow]
    truncated: bool


def factor_list(actor: Actor) -> FactorList:
    """RZ-78 (AK-019): the latest version of each factor with source, version and licence."""
    authorize(actor, "RZ-78")
    with acting_as(actor):
        versions = list(
            EmissionFactorVersion.objects.select_related("emission_factor")
            .order_by("emission_factor__factor_id", "-version")
            .distinct("emission_factor__factor_id")[: limits.FACTOR_LIST_MAX + 1]
        )
    rows = [
        FactorRow(
            factor_id=v.emission_factor.factor_id,
            activity_key=v.emission_factor.activity_key,
            region=v.emission_factor.region,
            value=f"{v.value.normalize():f}",
            unit=v.emission_factor.unit_denominator,
            factor_year=v.factor_year,
            source=f"{v.source_name}, {v.source_version} (v{v.version})",
            licence=v.licence,
            source_url=v.source_url,
        )
        for v in versions[: limits.FACTOR_LIST_MAX]
    ]
    return FactorList(rows, len(versions) > limits.FACTOR_LIST_MAX)
