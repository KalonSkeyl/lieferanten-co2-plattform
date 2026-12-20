"""ML-04-1 (04 1.5): a foreign and an unknown parent give the same code and constraint."""

from __future__ import annotations

import uuid

import pytest
from django.db import IntegrityError

from co2platform.platform.access import acting_as
from tests.probe.helpers import Tenants
from tests.probe.models import ProbeParent, ProbeRecord

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("parent_kind", ["foreign", "unknown"])
def test_foreign_and_unknown_parent_give_the_same_error(tenants: Tenants, parent_kind: str) -> None:
    with acting_as(tenants.actor_b):
        parent_b = ProbeParent.objects.create(supplier_org=tenants.org_b, label="b")
    parent_id = parent_b.pk if parent_kind == "foreign" else uuid.uuid7()
    with pytest.raises(IntegrityError) as caught, acting_as(tenants.actor_a):
        ProbeRecord.objects.create(supplier_org=tenants.org_a, parent_id=parent_id, label="x")
    cause = caught.value.__cause__
    assert getattr(cause, "sqlstate", None) == "23503"
    diag = getattr(cause, "diag", None)
    assert getattr(diag, "constraint_name", None) == "probe_record_parent_same_org_fk"
