"""ML-10 (06 13.7): (a) create() keeps no Python stamp; (b) an owner copy is stamped unless the
trigger is framed by DISABLE/ENABLE, and it is enabled afterwards (06 11.8)."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from django.db import connections, transaction

from co2platform.platform.access import acting_as
from co2platform.platform.db_roles import APP_ALIAS, OWNER_ALIAS
from tests.probe.helpers import Tenants, add_record, operator_actor, transaction_time
from tests.probe.models import ProbeRecord

pytestmark = pytest.mark.django_db(transaction=True)
OLD = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)
COPY = (
    "INSERT INTO public.probe_record (id, supplier_org_id, parent_id, label, recorded_at, lock_anchor)"
    " SELECT %s::uuid, supplier_org_id, parent_id, 'copy', %s::timestamptz, false"
    " FROM public.probe_record WHERE id = %s::uuid"
)
TRIGGER_STATE = (
    "SELECT tgenabled FROM pg_trigger WHERE tgrelid = 'public.probe_record'::regclass"
    " AND tgname = 'co2p_20_stamp_recorded_at'"
)


def owner_copy(source: uuid.UUID, *, framed: bool) -> uuid.UUID:
    copy_id = uuid.uuid7()
    with transaction.atomic(using=OWNER_ALIAS), connections[OWNER_ALIAS].cursor() as cursor:
        if framed:
            # First in the frame: ENABLE TRIGGER refuses while deferred trigger events are
            # pending, so the deferred keys fire at each statement from here to the commit.
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(
                "ALTER TABLE public.probe_record DISABLE TRIGGER co2p_20_stamp_recorded_at"
            )
        cursor.execute(COPY, [str(copy_id), OLD.isoformat(), str(source)])
        if framed:
            cursor.execute(
                "ALTER TABLE public.probe_record ENABLE TRIGGER co2p_20_stamp_recorded_at"
            )
    return copy_id


def test_create_keeps_no_python_stamp(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        start = transaction_time()
        record = ProbeRecord.objects.create(supplier_org=tenants.org_a, label="a", recorded_at=OLD)
        record.refresh_from_db(fields=["recorded_at"])
    assert record.recorded_at >= start


def test_owner_copy_keeps_the_value_only_inside_the_frame(tenants: Tenants) -> None:
    source = add_record(tenants.actor_a, tenants.org_a, "source")
    stamped = owner_copy(source.pk, framed=False)
    kept = owner_copy(source.pk, framed=True)
    with acting_as(operator_actor()):
        values = dict(
            ProbeRecord.objects.filter(pk__in=[stamped, kept]).values_list("pk", "recorded_at")
        )
    assert values[stamped] > OLD
    assert values[kept] == OLD
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(TRIGGER_STATE)
        assert cursor.fetchone() == ("O",)
