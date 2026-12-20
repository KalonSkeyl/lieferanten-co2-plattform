"""Q-02 (00 Gesamtzerlegung, 09 5.4 Z09-28): created_at stamped with transaction_timestamp()
equals transaction_time() of the same transaction and stays fixed."""

from __future__ import annotations

import datetime as dt

import pytest
from django.db import ProgrammingError

from co2platform.platform.access import acting_as
from tests.probe.helpers import Tenants, transaction_time
from tests.probe.models import ProbeParent

pytestmark = pytest.mark.django_db(transaction=True)
OLD = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)


def test_created_at_equals_the_transaction_time(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        moment = transaction_time()
        parent = ProbeParent.objects.create(supplier_org=tenants.org_a, label="q02", created_at=OLD)
        parent.refresh_from_db(fields=["created_at"])
        assert parent.created_at == moment
    with acting_as(tenants.actor_a):
        assert transaction_time() > moment
        assert ProbeParent.objects.get(pk=parent.pk).created_at == moment


def test_created_at_cannot_be_changed(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        parent = ProbeParent.objects.create(supplier_org=tenants.org_a, label="q02")
    with (
        pytest.raises(ProgrammingError, match="E_STAMP_FIXED created_at"),
        acting_as(tenants.actor_a),
    ):
        ProbeParent.objects.filter(pk=parent.pk).update(created_at=OLD)
