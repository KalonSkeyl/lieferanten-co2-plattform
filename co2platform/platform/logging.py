"""JSON log lines of 06 14 and the correlation id of the running request."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Final

FIELDS_ATTRIBUTE: Final = "co2p_fields"
RESERVED: Final = frozenset({"ts", "level", "logger", "event", "correlation_id"})
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="")


class JsonFormatter(logging.Formatter):
    """One JSON object per line; extra fields come only from log_event (no address, no token)."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "correlation_id": correlation_id.get(),
        }
        fields = getattr(record, FIELDS_ATTRIBUTE, None)
        if isinstance(fields, dict):
            payload.update({key: value for key, value in fields.items() if key not in RESERVED})
        if record.exc_info is not None and record.exc_info[0] is not None:
            payload["exc_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False, default=str)


def log_event(
    logger: logging.Logger, event: str, *, level: int = logging.INFO, **fields: object
) -> None:
    """Log one event with fields; callers pass no address, token or IP (06 14)."""
    logger.log(level, event, extra={FIELDS_ATTRIBUTE: fields})
