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
# parts.csv and bom.csv are staged together in one upload of at most 10 MB (CHECK of
# platform_staged_upload), so both files share one byte limit (Plan P06b D5).
ERP_IMPORT_MAX_BYTES: Final = 9_999_000
ERP_PARTS_MAX_ROWS: Final = 50_000
ERP_BOM_MAX_ROWS: Final = 50_000
INVITATION_IMPORT_MAX_BYTES: Final = 1_000_000
INVITATION_IMPORT_MAX_ROWS: Final = 1_000
SUPPLIER_CSV_MAX_BYTES: Final = 2_000_000
SUPPLIER_CSV_MAX_ROWS: Final = 5_000
IMPORT_PREVIEW_TTL: Final = timedelta(minutes=60)
LOCK_TIMEOUT_IMPORT: Final = timedelta(seconds=30)
# Product run (06 6.4, 6.5): calculation budget of T2 and the age after which a run without an
# end event counts as interrupted.
RUN_TIME_BUDGET: Final = timedelta(seconds=40)
RUN_STALE_AFTER: Final = timedelta(seconds=120)
FACTOR_LIST_MAX: Final = 500
