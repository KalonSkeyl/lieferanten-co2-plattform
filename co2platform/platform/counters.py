"""Throttle counters of 06 8.6 Nr. 2: one statement counts and decides, in its own short
transaction before the work, so concurrent attempts cannot overtake a limit.

The table is accounts_throttle (no RLS, 02 IS-14); the module knows only its columns. ON CONFLICT
DO UPDATE "guarantees an atomic INSERT or UPDATE outcome"
(https://www.postgresql.org/docs/18/sql-insert.html).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Final

from django.db import connections

from co2platform.platform.db_context import short_transaction
from co2platform.platform.db_roles import APP_ALIAS

HIT: Final = """
INSERT INTO accounts_throttle AS t (id, kind, key_hash, window_start, count, last_at)
VALUES (%s, %s, %s, %s, 1, %s)
ON CONFLICT (kind, key_hash, window_start)
DO UPDATE SET count = t.count + 1, last_at = EXCLUDED.last_at
RETURNING t.count
"""
# Counts only when the wait after the previous attempt is over; a refused attempt changes
# nothing, so the wait it reports stays true (Plan P05 D3).
HIT_AFTER_WAIT: Final = """
INSERT INTO accounts_throttle AS t (id, kind, key_hash, window_start, count, last_at)
VALUES (%s, %s, %s, %s, 1, %s)
ON CONFLICT (kind, key_hash, window_start)
DO UPDATE SET count = t.count + 1, last_at = EXCLUDED.last_at
WHERE t.count < %s
   OR t.last_at + make_interval(secs => least(%s * power(2, t.count - %s), %s))
      <= EXCLUDED.last_at
RETURNING t.count
"""
PENDING: Final = """
SELECT count, last_at FROM accounts_throttle
WHERE kind = %s AND key_hash = %s AND window_start = %s
"""


def hit(kind: str, key_hash: bytes, window_start: datetime, now: datetime) -> int:
    """Count one attempt; the count of the window including this attempt."""
    with short_transaction(), connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(HIT, [uuid.uuid7(), kind, key_hash, window_start, now])
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError("accounts_throttle: the upsert returned no row")
    return int(row[0])


def wait_for(count: int, *, free: int, base: timedelta, cap: timedelta) -> timedelta:
    """Wait after `count` counted attempts: none for the free ones, then base x 2^(n - free)."""
    if count < free:
        return timedelta(0)
    return min(base * (1 << (count - free)), cap)


def hit_after_wait(
    kind: str,
    key_hash: bytes,
    window_start: datetime,
    now: datetime,
    *,
    free: int,
    base: timedelta,
    cap: timedelta,
) -> datetime | None:
    """Count the attempt unless the wait is running; None if counted, else the end of the wait."""
    with short_transaction(), connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            HIT_AFTER_WAIT,
            [
                uuid.uuid7(),
                kind,
                key_hash,
                window_start,
                now,
                free,
                base.total_seconds(),
                free,
                cap.total_seconds(),
            ],
        )
        if cursor.fetchone() is not None:
            return None
        cursor.execute(PENDING, [kind, key_hash, window_start])
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError("accounts_throttle: the refused row is missing")
    last_at: datetime = row[1]
    return last_at + wait_for(int(row[0]), free=free, base=base, cap=cap)
