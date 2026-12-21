"""Limits and timeouts of 06 10.2; each value lives only here and has a reader (P01 D10)."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

MAIL_TIMEOUT: Final = timedelta(seconds=5)
SESSION_IDLE_TIMEOUT: Final = timedelta(minutes=60)
PASSWORD_RESET_TIMEOUT: Final = timedelta(seconds=3600)
STATEMENT_TIMEOUT: Final = timedelta(seconds=40)
LOCK_TIMEOUT_DEFAULT: Final = timedelta(seconds=5)
IDLE_IN_TRANSACTION_TIMEOUT: Final = timedelta(seconds=60)
LOCK_TIMEOUT_CALC_INPUTS: Final = timedelta(seconds=10)
SESSION_ABSOLUTE_MAX: Final = timedelta(hours=12)
PASSWORD_MIN_LENGTH: Final = 15
PASSWORD_MAX_LENGTH: Final = 128
DISPLAY_NAME_MAX: Final = 100
TOKEN_BYTES: Final = 32
INVITATION_VALIDITY: Final = timedelta(days=14)
MAIL_WORKERS: Final = 2
MAIL_QUEUE_MAX_INTERNAL: Final = 50
ORGANIZATION_LIST_MAX: Final = 500
LOGIN_FREE_FAILURES: Final = 5
LOGIN_DELAY_BASE: Final = timedelta(seconds=2)
LOGIN_DELAY_MAX: Final = timedelta(minutes=15)
LOGIN_FAILURES_PER_SOURCE: Final = 30
THROTTLE_WINDOW: Final = timedelta(hours=1)
THROTTLE_IPV6_PREFIX: Final = 64
MAILS_PER_ADDRESS: Final = 3
REQUESTS_PER_SOURCE: Final = 20
CSV_FIELD_MAX_CHARS: Final = 65_536
IMPORT_MAX_VIOLATIONS: Final = 1_000
FACTOR_IMPORT_MAX_BYTES: Final = 2_000_000
FACTOR_IMPORT_MAX_ROWS: Final = 5_000
IMPORT_PREVIEW_TTL: Final = timedelta(minutes=60)
LOCK_TIMEOUT_IMPORT: Final = timedelta(seconds=30)
FACTOR_LIST_MAX: Final = 500
