"""Own manufacturing of a product as a single value (05 2.11, 03 H.3; RZ-84, audit AU-46).

Plan P10b D2: the PACT export needs own manufacturing (EXP_NO_OWN_MANUFACTURING), and no other
way to enter it exists yet. This service enters exactly one component `OWN-1` per product and
appends a version per change; the page of 03 H.3, the derivation from an own site year (H.2) and
the other kinds come later. A run reads the value through calc_inputs.additional_inputs.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from django.db.models import Max

from co2platform.accounts.policy import authorize
from co2platform.audit import api as audit
from co2platform.calc.numbers import export_string
from co2platform.calc.types import AdditionalKind, GwpBasis
from co2platform.erp.calc_inputs import product_no
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import NotFound, ValidationFailed
from co2platform.platform.locks import lock_calc_inputs_shared
from co2platform.suppliers.models import AdditionalComponent, AdditionalComponentVersion

ROW: Final = "RZ-84"
OWN_COMPONENT_ID: Final = "OWN-1"
OWN_NAME: Final = "Eigene Fertigung"
MIN_VALUE: Final = Decimal(0)
MAX_VALUE: Final = Decimal(1000000)
MIN_YEAR: Final = 2000
MAX_YEAR: Final = 2100


@dataclass(frozen=True, slots=True, kw_only=True)
class OwnManufacturing:
    """The fields of 03 H.3 for kind own_manufacturing; the database checks the ranges."""

    value: Decimal
    gwp: GwpBasis
    data_year: int
    period_start: dt.date
    period_end: dt.date
    source_name: str
    source_version: str


def _audit_values(version: AdditionalComponentVersion) -> dict[str, str | bool | None]:
    value = version.value_kgco2e_per_piece
    return {
        "kind": version.kind,
        "value": None if value is None else export_string(value),
        "primary": version.is_primary,
    }


def _check(own: OwnManufacturing) -> None:
    """The ranges of the CHECKs of migration 0004 and the period rules, all violations at once."""
    errors: dict[str, str] = {}
    if not own.source_name.strip():
        errors["source_name"] = "Die Quelle darf nicht leer sein."
    if not own.source_version.strip():
        errors["source_version"] = "Die Version der Quelle darf nicht leer sein."
    if not MIN_VALUE <= own.value <= MAX_VALUE:
        errors["value"] = "Der Wert muss zwischen 0 und 1 000 000 kg CO2e je Stück liegen."
    if not MIN_YEAR <= own.data_year <= MAX_YEAR:
        errors["data_year"] = "Das Datenjahr muss zwischen 2000 und 2100 liegen."
    if own.period_start > own.period_end:
        errors["period_start"] = "Der Zeitraum darf nicht nach seinem Ende beginnen."
    if own.period_end.year != own.data_year:
        errors["period_end"] = "Der Zeitraum muss im Datenjahr enden."
    if errors:
        raise ValidationFailed(errors)


def set_own_manufacturing(actor: Actor, product_id: uuid.UUID, own: OwnManufacturing) -> int:
    """RZ-84: a new version of the component OWN-1 of the product; returns its number.

    The period must end in the data year (a fiscal year ending there is valid) and not start after
    its end (05 13.3). Two calls at the same time for the same product can collide on the unique
    keys of 04; the second then fails with an IntegrityError and changes nothing (Plan P10b, U7).
    """
    authorize(actor, ROW)
    _check(own)
    with acting_as(actor):
        lock_calc_inputs_shared()
        if product_no(product_id) is None:
            raise NotFound()
        component, _ = AdditionalComponent.objects.get_or_create(
            product_id=product_id, component_id=OWN_COMPONENT_ID
        )
        versions = AdditionalComponentVersion.objects.filter(additional_component=component)
        previous = versions.order_by("-version").first()
        number = (versions.aggregate(top=Max("version"))["top"] or 0) + 1
        version = AdditionalComponentVersion.objects.create(
            additional_component=component,
            version=number,
            name=OWN_NAME,
            kind=AdditionalKind.OWN_MANUFACTURING.value,
            data_year=own.data_year,
            reference_period_start=own.period_start,
            reference_period_end=own.period_end,
            value_kgco2e_per_piece=own.value,
            gwp_basis=own.gwp.value,
            secondary_source_name=own.source_name,
            secondary_source_version=own.source_version,
            recorded_by_id=actor.user_id,
        )
        audit.record(
            action="additional_component.changed",
            object_type="additional_component",
            object_id=component.pk,
            actor_user_id=actor.user_id,
            actor_org_id=actor.org_id,
            old=None if previous is None else _audit_values(previous),
            new={"component_id": OWN_COMPONENT_ID, **_audit_values(version)},
        )
    return number
