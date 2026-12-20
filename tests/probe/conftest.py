"""Fixtures of the probe experiments."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator

import pytest

from co2platform.platform import limits
from tests.probe.helpers import Tenants, make_tenants
from tests.probe.sessions import Session


@pytest.fixture
def tenants() -> Tenants:
    return make_tenants()


@pytest.fixture
def sessions() -> Iterator[Callable[[], Session]]:
    opened: list[Session] = []

    def open_session() -> Session:
        session = Session()
        opened.append(session)
        return session

    yield open_session
    for session in opened:
        session.close()


@pytest.fixture
def short_calc_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "LOCK_TIMEOUT_CALC_INPUTS", dt.timedelta(milliseconds=200))
