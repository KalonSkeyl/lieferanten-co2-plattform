"""Organizations, actors and counts for the probe experiments (06 7.4)."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from django.db import connections

from co2platform.accounts.models import Organization
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from co2platform.platform.db_roles import APP_ALIAS
from tests.probe.models import ProbeRecord


def supplier_actor(org: Organization) -> Actor:
    return Actor(
        user_id=uuid.uuid7(), org_id=org.pk, org_kind=OrgKind.SUPPLIER, role=Role.SUPPLIER_ADMIN
    )


def operator_actor() -> Actor:
    return Actor(
        user_id=uuid.uuid7(),
        org_id=uuid.uuid7(),
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_ADMIN,
    )


@dataclass(frozen=True)
class Tenants:
    org_a: Organization
    org_b: Organization
    actor_a: Actor
    actor_b: Actor


def make_tenants() -> Tenants:
    org_a = Organization.objects.create(kind="supplier", name="Supplier A")
    org_b = Organization.objects.create(kind="supplier", name="Supplier B")
    return Tenants(org_a, org_b, supplier_actor(org_a), supplier_actor(org_b))


def add_record(actor: Actor, org: Organization, label: str) -> ProbeRecord:
    with acting_as(actor):
        return ProbeRecord.objects.create(supplier_org=org, label=label)


def visible_records(actor: Actor) -> int:
    with acting_as(actor):
        return ProbeRecord.objects.count()


def transaction_time() -> dt.datetime:
    """transaction_timestamp() of the running transaction (Q-02, 09 5.4)."""
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT transaction_timestamp()")
        row = cursor.fetchone()
    assert row is not None
    moment = row[0]
    assert isinstance(moment, dt.datetime)
    return moment
