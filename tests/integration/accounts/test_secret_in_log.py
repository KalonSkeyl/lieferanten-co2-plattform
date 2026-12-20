"""D12 for 5xx answers: Django logs `request.path` of an answer from 500 up (django/utils/log.py
log_response, core/handlers/base.py), and the invitation path and the reset link carry the token;
the filter of co2platform.platform.logging masks it on django.request and django.server."""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Iterator

import pytest
from django.test import Client

from co2platform.platform.errors import Unavailable
from co2platform.platform.logging import JsonFormatter

pytestmark = pytest.mark.django_db(transaction=True)
TOKEN = secrets.token_urlsafe(32)


class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []
        self.lines: list[str] = []
        self.setFormatter(JsonFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)
        self.lines.append(self.format(record))


@pytest.fixture
def captured() -> Iterator[Capture]:
    handler = Capture()
    logger = logging.getLogger("django.request")
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)


def fail_with(error: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(token: str) -> None:
        raise error

    monkeypatch.setattr("co2platform.accounts.views.open_invitation_id", broken)


@pytest.mark.parametrize("error", [RuntimeError("kaputt"), Unavailable()])
def test_a_5xx_on_the_invitation_route_logs_no_token(
    client: Client, captured: Capture, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    fail_with(error, monkeypatch)
    client.raise_request_exception = False
    response = client.get(f"/account/invitations/{TOKEN}/")
    assert response.status_code >= 500
    assert captured.records, "Django logged nothing for the 5xx answer"
    for record in captured.records:
        assert TOKEN not in record.getMessage()
        assert TOKEN not in repr(record.args)
    assert all(TOKEN not in line for line in captured.lines)
    assert any("/account/invitations/[redacted]/" in line for line in captured.lines)
    assert json.loads(captured.lines[0])["level"] == "ERROR"


def test_a_5xx_on_the_reset_link_logs_no_token(
    client: Client, captured: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(uidb64: str, token: str) -> None:
        raise RuntimeError("kaputt")

    monkeypatch.setattr("co2platform.accounts.views.open_reset_link", broken)
    client.raise_request_exception = False
    response = client.get(f"/account/password-reset/MDE5/{TOKEN}/")
    assert response.status_code >= 500
    assert captured.records, "Django logged nothing for the 5xx answer"
    assert all(TOKEN not in line and "MDE5" not in line for line in captured.lines)
    assert any("/account/password-reset/[redacted]/" in line for line in captured.lines)
