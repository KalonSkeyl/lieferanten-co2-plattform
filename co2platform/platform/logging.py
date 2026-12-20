"""JSON log lines of 06 14 and the correlation id of the running request."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Final

FIELDS_ATTRIBUTE: Final = "co2p_fields"
RESERVED: Final = frozenset({"ts", "level", "logger", "event", "correlation_id"})
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="")
# The segment after /account/invitations/ is the token, except the fixed route `setup`.
SECRET_SEGMENT: Final = re.compile(r"(/account/invitations/)(?!setup(?:[/?#\s]|$))[^/?#\s]+")
# The reset link carries user id and token in two segments; /account/password-reset/set/ does not.
RESET_SEGMENTS: Final = re.compile(
    r"(/account/password-reset/)(?!set(?:[/?#\s]|$))[^/?#\s]+(?:/[^/?#\s]+)?"
)
REDACTED: Final = "[redacted]"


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


def _mask(value: object) -> object:
    if isinstance(value, str):
        masked = SECRET_SEGMENT.sub(rf"\g<1>{REDACTED}", value)
        return RESET_SEGMENTS.sub(rf"\g<1>{REDACTED}", masked)
    return value


class SecretPathFilter(logging.Filter):
    """Masks the token of an invitation path and of a reset link in message and args (06 14, D12).

    Django logs `request.path` for answers from 400 up (django/utils/log.py log_response) and
    the development server logs the request line; the filter hangs on django.request and
    django.server and changes nothing else.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_mask(item) for item in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: _mask(item) for key, item in record.args.items()}
        return True
