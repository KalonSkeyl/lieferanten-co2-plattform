"""ML-2 (06 13.7): db tests run as co2p_app and roll back despite the mirror."""

from __future__ import annotations

import pytest
from django.db import connections

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE
from tests.probe.helpers import Tenants, add_record, operator_actor, visible_records

pytestmark = pytest.mark.django_db


def session_roles() -> tuple[object, ...]:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_user, session_user")
        row = cursor.fetchone()
    return tuple(row or ())


def test_first_writes_a_record_as_the_app_role(tenants: Tenants) -> None:
    assert session_roles() == (APP_ROLE, APP_ROLE)
    add_record(tenants.actor_a, tenants.org_a, "first")
    assert visible_records(operator_actor()) == 1


def test_second_sees_no_record() -> None:
    assert visible_records(operator_actor()) == 0
