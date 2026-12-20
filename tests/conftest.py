"""Test setup of 06 13.6: every database test knows both aliases and runs as co2p_app."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from django.db import connections
from pytest_django import DjangoDbBlocker

from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE, OWNER_ALIAS

DATABASE_ALIASES = (APP_ALIAS, OWNER_ALIAS)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Give every django_db test both aliases (06 13.6 Nr. 2)."""
    for item in items:
        marker = item.get_closest_marker("django_db")
        if marker is None:
            continue
        kwargs = {**marker.kwargs, "databases": list(DATABASE_ALIASES)}
        item.add_marker(pytest.mark.django_db(*marker.args, **kwargs), append=False)


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup: None, django_db_blocker: DjangoDbBlocker) -> Iterator[None]:
    """Close the mirror connection of `default` before the owner drops the test database."""
    yield
    with django_db_blocker.unblock():
        connections.close_all()


@pytest.fixture(autouse=True)
def role_guard(request: pytest.FixtureRequest) -> None:
    """Fail every database test that is not logged in as the application role."""
    if request.node.get_closest_marker("django_db") is None:
        return
    request.getfixturevalue("django_db_setup")
    blocker: DjangoDbBlocker = request.getfixturevalue("django_db_blocker")
    with blocker.unblock(), connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_user, session_user")
        row = cursor.fetchone()
    assert row == (APP_ROLE, APP_ROLE), f"database tests must run as {APP_ROLE}, got {row}"
