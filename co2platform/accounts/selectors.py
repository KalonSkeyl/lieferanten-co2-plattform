"""Read access of the accounts pages; each read runs inside acting_as (06 7.2)."""

from __future__ import annotations

from co2platform.accounts.models import Organization
from co2platform.platform.access import Actor, acting_as


def organization_name(actor: Actor) -> str:
    with acting_as(actor):
        return str(Organization.objects.values_list("name", flat=True).get(pk=actor.org_id))
