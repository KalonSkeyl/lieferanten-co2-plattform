"""JSON log line of 06 14; no database. log_event is read by the tests of mail and policy."""

from __future__ import annotations

import json
import logging

from co2platform.platform.logging import FIELDS_ATTRIBUTE, JsonFormatter, correlation_id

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
