"""ML-18 (06 13.7, P02 D8): db, live_server, transactional_db each start empty as co2p_app.
pytest-django runs db tests before transactional ones, so db, live_server, db never occurs; the
sequence db, db is ML-2."""

from __future__ import annotations

import pytest
from django.db import connections

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE
from tests.probe.helpers import Tenants, add_record, operator_actor, visible_records


def start_empty_and_write(tenants: Tenants) -> None:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_user")
        row = cursor.fetchone()
    assert row == (APP_ROLE,)
    assert visible_records(operator_actor()) == 0
    add_record(tenants.actor_a, tenants.org_a, "ml-18")


@pytest.mark.django_db
def test_1_db(tenants: Tenants) -> None:
    start_empty_and_write(tenants)


@pytest.mark.django_db(transaction=True)
def test_2_live_server(live_server: object, tenants: Tenants) -> None:
    start_empty_and_write(tenants)


@pytest.mark.django_db(transaction=True)
def test_3_transactional(tenants: Tenants) -> None:
    start_empty_and_write(tenants)
