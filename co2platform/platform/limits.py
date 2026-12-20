"""Limits and timeouts of 06 10.2 that settings.py reads (P01 D10); each value lives only here."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

MAIL_TIMEOUT: Final = timedelta(seconds=5)
SESSION_IDLE_TIMEOUT: Final = timedelta(minutes=60)
PASSWORD_RESET_TIMEOUT: Final = timedelta(seconds=3600)
