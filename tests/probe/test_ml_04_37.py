"""ML-04-37 (04 1.5) with 2,000 probe rows in operator context: the InitPlan policy form
(probe_parent) against the direct form (probe_record). Loading in one statement (ML-04-5) comes
with P09 (P02 D14); a test of it here would only restate the ORM (K76-04)."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from django.db import connections

from co2platform.platform.access import acting_as
from co2platform.platform.db_roles import APP_ALIAS
from tests.probe.helpers import Tenants, operator_actor
from tests.probe.models import ProbeParent, ProbeRecord

pytestmark = pytest.mark.django_db(transaction=True)
ROWS = 2000
# The target of 06 2.2 is 3 s for a run with 2,000 positions; the protocol judges it from the log.
# The test fails only far above it, because CI hardware varies (K76-12).
HARD_LIMIT_MS = 10_000.0
logger = logging.getLogger(__name__)


@pytest.fixture
def filled(tenants: Tenants) -> None:
    with acting_as(tenants.actor_a):
        ProbeParent.objects.bulk_create(
            ProbeParent(supplier_org=tenants.org_a, label=f"p{n}") for n in range(ROWS)
        )
        ProbeRecord.objects.bulk_create(
            ProbeRecord(supplier_org=tenants.org_a, label=f"r{n}") for n in range(ROWS)
        )


def explain(table: str) -> dict[str, Any]:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT id, label FROM public.{table}"
        )
        row = cursor.fetchone()
    assert row is not None
    plan = row[0][0]
    assert isinstance(plan, dict)
    return plan


@pytest.mark.usefixtures("filled")
def test_initplan_form_evaluates_the_context_once() -> None:
    with acting_as(operator_actor()):
        once = explain("probe_parent")
        direct = explain("probe_record")
    measured = (
        f"ML-04-37 initplan={once['Execution Time']:.1f} ms"
        f" direct={direct['Execution Time']:.1f} ms"
    )
    logger.info("%s", measured)  # print is banned by ruff T20
    assert once["Plan"]["Actual Rows"] == ROWS
    assert direct["Plan"]["Actual Rows"] == ROWS
    assert "InitPlan" in json.dumps(once["Plan"])
    assert "InitPlan" not in json.dumps(direct["Plan"])
    assert once["Execution Time"] + direct["Execution Time"] < HARD_LIMIT_MS, measured
