"""ML-3 (06 13.7): without acting_as the insert fails WITH CHECK and a select sees 0 rows."""

from __future__ import annotations

import pytest
from django.db import ProgrammingError, transaction

from co2platform.platform.access import acting_as
from tests.probe.helpers import Tenants
from tests.probe.models import ProbeRecord

pytestmark = pytest.mark.django_db


def test_insert_without_context_fails_and_select_sees_nothing(tenants: Tenants) -> None:
    with pytest.raises(ProgrammingError, match="row-level security policy"), transaction.atomic():
        ProbeRecord.objects.create(supplier_org=tenants.org_a, label="no context")
    assert ProbeRecord.objects.count() == 0


def test_rows_are_visible_only_to_their_supplier(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        ProbeRecord.objects.create(supplier_org=tenants.org_a, label="a")
        assert ProbeRecord.objects.count() == 1
    with acting_as(tenants.actor_b):
        assert ProbeRecord.objects.count() == 0
