"""Browser tests only: sync Playwright keeps an event loop in the test thread, so Django's
async guard would refuse the ORM in fixtures and teardown (06 13.6 Nr. 4, Plan P03 K77-03)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

ASYNC_UNSAFE = "DJANGO_ALLOW_ASYNC_UNSAFE"


@pytest.fixture(scope="session", autouse=True)
def allow_orm_next_to_playwright() -> Iterator[None]:
    """Set the variable for this run of browser tests and restore the old state afterwards."""
    previous = os.environ.get(ASYNC_UNSAFE)
    os.environ[ASYNC_UNSAFE] = "true"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(ASYNC_UNSAFE, None)
        else:
            os.environ[ASYNC_UNSAFE] = previous
