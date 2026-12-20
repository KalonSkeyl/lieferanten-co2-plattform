"""ML-22 (06 13.7): a deferred violation fails inside the savepoint, the valid row commits;
a parent of another organization fails at the INSERT (same_org_fk is not deferrable)."""

from __future__ import annotations

import dataclasses
import uuid

import pytest
from django.db import IntegrityError

from co2platform.platform.access import acting_as
from co2platform.platform.db_context import check_deferred_constraints
from tests.probe.helpers import Tenants, operator_actor
from tests.probe.models import ProbeParent, ProbeRecord

pytestmark = pytest.mark.django_db(transaction=True)


def test_deferred_violation_stays_in_the_savepoint(tenants: Tenants) -> None:
    unknown_org = uuid.uuid7()
    ghost = dataclasses.replace(tenants.actor_a, org_id=unknown_org)
    with acting_as(tenants.actor_a):
        with pytest.raises(IntegrityError), acting_as(ghost):
            ProbeRecord.objects.create(supplier_org_id=unknown_org, label="orphan")
            check_deferred_constraints()
        ProbeRecord.objects.create(supplier_org=tenants.org_a, label="valid")
    with acting_as(operator_actor()):
        assert list(ProbeRecord.objects.values_list("label", flat=True)) == ["valid"]


def test_parent_of_another_organization_fails_at_insert(tenants: Tenants) -> None:
    with acting_as(tenants.actor_b):
        parent_b = ProbeParent.objects.create(supplier_org=tenants.org_b, label="b")
    with pytest.raises(IntegrityError), acting_as(tenants.actor_a):
        ProbeRecord.objects.create(supplier_org=tenants.org_a, parent=parent_b, label="x")
