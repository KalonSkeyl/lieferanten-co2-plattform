"""Fixtures of the probe experiments."""

from __future__ import annotations

import pytest

from tests.probe.helpers import Tenants, make_tenants


@pytest.fixture
def tenants() -> Tenants:
    return make_tenants()
