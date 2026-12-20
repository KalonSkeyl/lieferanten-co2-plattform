"""Headers of every answer (06 9.7, 08 M08-07) and the error page of an unknown path."""

from __future__ import annotations

import uuid

import pytest
from django.test import Client

from co2platform.platform.middleware import PERMISSIONS_POLICY

pytestmark = pytest.mark.django_db(transaction=True)


def test_an_unknown_path_gets_the_error_page_with_the_platform_headers(client: Client) -> None:
    response = client.get("/gibt-es-nicht/")
    assert response.status_code == 404
    assert "Nicht gefunden" in response.content.decode()
    assert response["Permissions-Policy"] == PERMISSIONS_POLICY
    assert response["Cross-Origin-Resource-Policy"] == "same-origin"
    assert response["Cache-Control"] == "no-store"
    assert "Content-Security-Policy" in response
    assert uuid.UUID(response["X-Request-ID"]).version == 4


def test_an_htmx_error_page_replaces_the_whole_page(client: Client) -> None:
    # R3-05: htmx swaps a 409/422 into the form; a full error page must retarget to the body.
    response = client.get("/gibt-es-nicht/", headers={"HX-Request": "true"})
    assert response.status_code == 404
    assert (response["HX-Retarget"], response["HX-Reswap"]) == ("body", "innerHTML")


def test_a_plain_error_page_has_no_htmx_headers(client: Client) -> None:
    response = client.get("/gibt-es-nicht/")
    assert "HX-Retarget" not in response
    assert "HX-Reswap" not in response
