"""ML-15 (i): a role finding on a new connection answers 503 on both kinds of route."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from django.db import connections
from django.db.backends.signals import connection_created
from django.test import Client

from co2platform.platform import db_guard
from co2platform.platform.db_roles import APP_ALIAS

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.urls("tests.probe.urls")]


@pytest.fixture
def broken_role(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(db_guard, "role_problems", lambda cursor: ["member_of_owner"])
    connection_created.connect(db_guard.check_new_connection)
    connections[APP_ALIAS].close()
    yield
    connection_created.disconnect(db_guard.check_new_connection)
    monkeypatch.undo()
    connections[APP_ALIAS].close()


def test_i_role_finding_answers_503_on_a_request_route(client: Client, broken_role: None) -> None:
    response = client.get(f"/probe/records/{uuid.uuid7()}/{uuid.uuid7()}/")
    assert response.status_code == 503
    assert "Nicht erreichbar" in response.content.decode()


def test_i_role_finding_answers_503_on_an_own_transactions_route(
    client: Client, broken_role: None
) -> None:
    response = client.post(f"/probe/own/{uuid.uuid7()}/")
    assert response.status_code == 503
