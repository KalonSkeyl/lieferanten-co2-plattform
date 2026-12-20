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
