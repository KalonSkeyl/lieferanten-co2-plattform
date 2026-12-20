"""ML-5 (06 13.6 Nr. 4): the live server of the browser tests talks to PostgreSQL as co2p_app."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page
from pytest_django.live_server_helper import LiveServer

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.urls("tests.probe.urls")
def test_live_server_runs_as_the_app_role(live_server: LiveServer, page: Page) -> None:
    page.goto(f"{live_server.url}/probe/current-user/")
    assert page.inner_text("body").strip() == "co2p_app"
