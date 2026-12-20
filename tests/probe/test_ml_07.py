"""ML-7 (06 13.7) and D2: the context lives in one transaction, nested contexts come back."""

from __future__ import annotations

import pytest
from django.db import connections, transaction
from django.db.transaction import TransactionManagementError

from co2platform.platform.access import acting_as, current_actor
from co2platform.platform.db_context import set_db_context
from co2platform.platform.db_roles import APP_ALIAS
from tests.probe.helpers import Tenants, add_record
from tests.probe.models import ProbeRecord

pytestmark = pytest.mark.django_db(transaction=True)


def test_context_ends_with_its_transaction(tenants: Tenants) -> None:
    add_record(tenants.actor_a, tenants.org_a, "a")
    with acting_as(tenants.actor_a):
        assert ProbeRecord.objects.count() == 1
    assert ProbeRecord.objects.count() == 0
    with transaction.atomic():
        set_db_context(None)
        assert ProbeRecord.objects.count() == 0


def test_acting_as_inside_an_open_transaction_leaves_no_context(tenants: Tenants) -> None:
    add_record(tenants.actor_a, tenants.org_a, "a")
    with transaction.atomic():
        with acting_as(tenants.actor_a):
            assert ProbeRecord.objects.count() == 1
        assert current_actor.get() is None
        with connections[APP_ALIAS].cursor() as cursor:
            cursor.execute("SELECT current_setting('app.org_id', true)")
            assert cursor.fetchone() == ("",)
        assert ProbeRecord.objects.count() == 0


def test_set_db_context_needs_a_transaction(tenants: Tenants) -> None:
    with pytest.raises(TransactionManagementError):
        set_db_context(tenants.actor_a)


def test_nested_acting_as_restores_the_outer_context(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        ProbeRecord.objects.create(supplier_org=tenants.org_a, label="a")
        with acting_as(tenants.actor_b):
            assert current_actor.get() == tenants.actor_b
            assert ProbeRecord.objects.count() == 0
        assert current_actor.get() == tenants.actor_a
        assert ProbeRecord.objects.count() == 1
    assert current_actor.get() is None


def test_failed_inner_acting_as_rolls_back_to_the_outer_context(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        with pytest.raises(RuntimeError), acting_as(tenants.actor_b):
            raise RuntimeError("inner fails")
        assert current_actor.get() == tenants.actor_a
        ProbeRecord.objects.create(supplier_org=tenants.org_a, label="after")
        assert ProbeRecord.objects.count() == 1
