"""ML-4 (06 13.7): the flush after a transactional test empties the probe table as owner."""

from __future__ import annotations

import pytest

from tests.probe.helpers import Tenants, add_record, operator_actor, visible_records

pytestmark = pytest.mark.django_db(transaction=True)


def test_first_commits_a_record(tenants: Tenants) -> None:
    add_record(tenants.actor_a, tenants.org_a, "committed")
    assert visible_records(operator_actor()) == 1


def test_second_sees_no_record() -> None:
    assert visible_records(operator_actor()) == 0
