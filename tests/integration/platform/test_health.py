"""Health routes of 06 9.5 and ML-21: /healthz/ without the database, /readyz/ with it."""

from __future__ import annotations

import json
import logging

import pytest
from django.test import Client
from pytest_django import DjangoAssertNumQueries

from co2platform.platform import health
from co2platform.platform.logging import FIELDS_ATTRIBUTE

pytestmark = pytest.mark.django_db(transaction=True)


def test_healthz_answers_without_a_query(
    client: Client, django_assert_num_queries: DjangoAssertNumQueries
) -> None:
    with django_assert_num_queries(0):
        response = client.get("/healthz/")
    assert (response.status_code, response.content) == (200, b"ok")


def test_readyz_is_ready_with_the_migrated_test_database(client: Client) -> None:
    response = client.get("/readyz/")
    assert (response.status_code, response.content) == (200, b"ready")


def test_readyz_names_the_violated_role_condition(
    client: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(health, "role_problems", lambda cursor: ["member_of_owner"])
    with caplog.at_level(logging.WARNING, logger="co2platform.platform.health"):
        response = client.get("/readyz/")
    assert (response.status_code, response.content) == (503, b"not ready")
    fields = [getattr(r, FIELDS_ATTRIBUTE, {}) for r in caplog.records]
    assert {"problems": "member_of_owner"} in fields
    logging.getLogger(__name__).info("ML-21 log fields: %s", json.dumps(fields))


def test_readyz_reports_a_table_without_rls(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "RLS_TABLES", frozenset({"audit_event", "accounts_user"}))
    response = client.get("/readyz/")
    assert response.status_code == 503
