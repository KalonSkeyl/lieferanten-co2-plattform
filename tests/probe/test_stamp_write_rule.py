"""P02 D1 (04 4.2 Regel 5): a full save() after create() sends the Python stamps back and fails;
save(update_fields=...) keeps the stamps. That refresh_from_db reads the database value of a
stamp is ML-10 (a)."""

from __future__ import annotations

import pytest
from django.db import ProgrammingError

from co2platform.platform.access import acting_as
from tests.probe.helpers import Tenants
from tests.probe.models import ProbeParent

pytestmark = pytest.mark.django_db


def test_full_save_after_create_is_refused(tenants: Tenants) -> None:
    with pytest.raises(ProgrammingError, match="E_STAMP_FIXED"), acting_as(tenants.actor_a):
        parent = ProbeParent.objects.create(supplier_org=tenants.org_a, label="first")
        parent.label = "changed"
        parent.save()


def test_save_with_update_fields_keeps_the_stamps(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        parent = ProbeParent.objects.create(supplier_org=tenants.org_a, label="first")
        parent.refresh_from_db(fields=["recorded_at", "created_at"])
        stamps = (parent.recorded_at, parent.created_at)
        parent.label = "changed"
        parent.save(update_fields=["label"])
        stored = ProbeParent.objects.get(pk=parent.pk)
    assert (stored.label, stored.recorded_at, stored.created_at) == ("changed", *stamps)
