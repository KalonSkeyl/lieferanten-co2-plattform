"""JSON log line of 06 14; no database. log_event is read by the tests of mail and policy."""

from __future__ import annotations

import json
import logging

from co2platform.platform.logging import (
    FIELDS_ATTRIBUTE,
    JsonFormatter,
    SecretPathFilter,
    correlation_id,
)

LOGGER = logging.getLogger("co2platform.tests.logging")


def test_formatter_writes_one_json_object_with_the_correlation_id() -> None:
    record = LOGGER.makeRecord(
        LOGGER.name,
        logging.WARNING,
        __file__,
        1,
        "authz_denied",
        (),
        None,
        extra={FIELDS_ATTRIBUTE: {"row": "RZ-03", "event": "ignored"}},
    )
    token = correlation_id.set("c0ffee")
    try:
        payload = json.loads(JsonFormatter().format(record))
    finally:
        correlation_id.reset(token)
    assert set(payload) == {"ts", "level", "logger", "event", "correlation_id", "row"}
    assert (payload["event"], payload["level"], payload["row"]) == (
        "authz_denied",
        "WARNING",
        "RZ-03",
    )
    assert payload["correlation_id"] == "c0ffee"


def _record(logger_name: str, message: str, *args: object) -> logging.LogRecord:
    return logging.getLogger(logger_name).makeRecord(
        logger_name, logging.ERROR, __file__, 1, message, args, None
    )


def test_the_filter_masks_the_invitation_token_in_message_and_args() -> None:
    token = "A" * 43
    record = _record(
        "django.server", '"%s" %s %s', f"GET /account/invitations/{token}/?x=1 HTTP/1.1", "503", "9"
    )
    assert SecretPathFilter().filter(record) is True
    assert token not in record.getMessage()
    assert "/account/invitations/[redacted]/?x=1 HTTP/1.1" in record.getMessage()
    plain = _record("django.request", f"Gone: /account/invitations/{token}/")
    SecretPathFilter().filter(plain)
    assert plain.getMessage() == "Gone: /account/invitations/[redacted]/"


def test_the_filter_masks_both_segments_of_a_reset_link() -> None:
    record = _record(
        "django.server",
        '"%s" %s %s',
        "GET /account/password-reset/MDE5/c1z3k4-0a1b/ HTTP/1.1",
        "503",
        "9",
    )
    SecretPathFilter().filter(record)
    assert "MDE5" not in record.getMessage()
    assert "c1z3k4-0a1b" not in record.getMessage()
    assert "/account/password-reset/[redacted]/ HTTP/1.1" in record.getMessage()
    for kept in ("/account/password-reset/set/", "/account/password-reset/"):
        plain = _record("django.request", f"Not Found: {kept}")
        SecretPathFilter().filter(plain)
        assert plain.getMessage() == f"Not Found: {kept}"


def test_the_filter_changes_nothing_else() -> None:
    record = _record("django.request", "%s: %s", "Service Unavailable", "/operator/organizations/")
    SecretPathFilter().filter(record)
    assert record.getMessage() == "Service Unavailable: /operator/organizations/"
    setup = _record("django.request", "Not Found: /account/invitations/setup/")
    SecretPathFilter().filter(setup)
    assert setup.getMessage() == "Not Found: /account/invitations/setup/"
    number = _record("django.request", "%d: %s", 503, "/x/")
    SecretPathFilter().filter(number)
    assert number.getMessage() == "503: /x/"


def test_both_django_loggers_carry_the_filter() -> None:
    for name in ("django.request", "django.server"):
        assert any(isinstance(f, SecretPathFilter) for f in logging.getLogger(name).filters)
