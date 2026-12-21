"""Fixtures of the reporting tests (Plan P10a): the demo dataset of P08 with a logged-in
operator_admin, a second database session for a held calculation lock, and the Scope 3 run
started through the page of runs."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from django.test import Client
from django.urls import reverse

from co2platform.accounts.models import User
from co2platform.platform.access import Actor
from co2platform.suppliers.demo import Demo, build_demo
from tests.builders import active_user, actor_of, log_in, operator_org
from tests.integration.suppliers.test_demo import member
from tests.probe.sessions import Session


@pytest.fixture
def demo(client: Client) -> tuple[Actor, Demo]:
    admin = actor_of(active_user(operator_org(), role="operator_admin", email="a@example.test"))
    built = build_demo(admin, member)
    log_in(client, User.objects.get(pk=admin.user_id))
    return admin, built


@pytest.fixture
def session() -> Iterator[Session]:
    opened = Session()
    yield opened
    opened.close()


def start_scope3(client: Client) -> uuid.UUID:
    """POST "Scope 3 berechnen" (RZ-86) as the logged-in client; the id of the completed run."""
    answer = client.post(reverse("runs:runs"))
    assert answer.status_code == 303
    return uuid.UUID(answer["Location"].rstrip("/").rpartition("/")[2])
