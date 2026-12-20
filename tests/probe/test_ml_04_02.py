"""ML-04-2 (04 1.5): nulls_distinct=False reaches the SQL and holds for two NULL labels."""

from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.db import IntegrityError

from co2platform.platform.access import acting_as
from tests.probe.helpers import Tenants
from tests.probe.models import ProbeParent

pytestmark = pytest.mark.django_db


def test_migration_sql_contains_nulls_not_distinct() -> None:
    out = io.StringIO()
    call_command("sqlmigrate", "probe", "0001", stdout=out)
    assert "UNIQUE NULLS NOT DISTINCT" in out.getvalue()


def test_two_null_labels_of_one_organization_collide(tenants: Tenants) -> None:
    with pytest.raises(IntegrityError), acting_as(tenants.actor_a):
        ProbeParent.objects.create(supplier_org=tenants.org_a, label=None)
        ProbeParent.objects.create(supplier_org=tenants.org_a, label=None)
