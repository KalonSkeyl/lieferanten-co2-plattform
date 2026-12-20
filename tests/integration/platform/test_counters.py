"""Throttle counters of 06 8.6 Nr. 2: one statement counts, concurrent attempts cannot overtake a
limit, and a refused attempt changes nothing."""

from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import pytest
from django.db import connections

from co2platform.accounts.models import Throttle
from co2platform.platform import counters, db_context, limits
from co2platform.platform.db_roles import APP_ALIAS

pytestmark = pytest.mark.django_db(transaction=True)
NOW = dt.datetime(2026, 12, 20, 10, 30, tzinfo=dt.UTC)
WINDOW = NOW.replace(minute=0)
KEY = bytes(range(32))
BASE = dt.timedelta(seconds=2)
CAP = dt.timedelta(minutes=15)


def hit_in_thread(_number: int) -> int:
    try:
        return counters.hit("login_source", KEY, WINDOW, NOW)
    finally:
        connections.close_all()


def test_concurrent_hits_get_distinct_counts() -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        counts = sorted(pool.map(hit_in_thread, range(20)))
    assert counts == list(range(1, 21))
    row = Throttle.objects.using(APP_ALIAS).get(kind="login_source")
    assert (row.count, bytes(row.key_hash), row.window_start) == (20, KEY, WINDOW)


def hit_after_wait_in_thread(_number: int) -> dt.datetime | None:
    try:
        return counters.hit_after_wait(
            "login_account_source", KEY, WINDOW, NOW, free=5, base=BASE, cap=CAP
        )
    finally:
        connections.close_all()


def test_concurrent_attempts_overtake_the_free_attempts_by_none() -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(hit_after_wait_in_thread, range(20)))
    assert outcomes.count(None) == 5
    assert outcomes.count(NOW + BASE) == 15
    row = Throttle.objects.using(APP_ALIAS).get(kind="login_account_source")
    assert (row.count, row.last_at) == (5, NOW)


def test_a_new_window_starts_at_one() -> None:
    counters.hit("login_source", KEY, WINDOW, NOW)
    later = NOW + dt.timedelta(hours=1)
    assert counters.hit("login_source", KEY, WINDOW + dt.timedelta(hours=1), later) == 1


@pytest.mark.parametrize(
    ("count", "expected"),
    [(0, 0), (4, 0), (5, 2), (6, 4), (9, 32), (14, 900), (40, 900)],
)
def test_wait_doubles_after_the_free_attempts_and_stops_at_the_cap(
    count: int, expected: int
) -> None:
    wait = counters.wait_for(count, free=5, base=BASE, cap=CAP)
    assert wait == dt.timedelta(seconds=expected)


def test_hit_after_wait_counts_free_attempts_and_refuses_during_the_wait() -> None:
    for _ in range(5):
        assert (
            counters.hit_after_wait(
                "login_account_source", KEY, WINDOW, NOW, free=5, base=BASE, cap=CAP
            )
            is None
        )
    refused = counters.hit_after_wait(
        "login_account_source",
        KEY,
        WINDOW,
        NOW + dt.timedelta(seconds=1),
        free=5,
        base=BASE,
        cap=CAP,
    )
    assert refused == NOW + BASE
    row = Throttle.objects.get(kind="login_account_source")
    assert (row.count, row.last_at) == (5, NOW)


def test_hit_after_wait_counts_again_once_the_wait_is_over() -> None:
    Throttle.objects.create(
        kind="login_account_source", key_hash=KEY, window_start=WINDOW, count=6, last_at=NOW
    )
    early = counters.hit_after_wait(
        "login_account_source",
        KEY,
        WINDOW,
        NOW + dt.timedelta(seconds=3),
        free=5,
        base=BASE,
        cap=CAP,
    )
    assert early == NOW + dt.timedelta(seconds=4)
    on_time = NOW + dt.timedelta(seconds=4)
    assert (
        counters.hit_after_wait(
            "login_account_source", KEY, WINDOW, on_time, free=5, base=BASE, cap=CAP
        )
        is None
    )
    row = Throttle.objects.get(kind="login_account_source")
    assert (row.count, row.last_at) == (7, on_time)


def test_short_transactions_carry_the_limits_of_06_10_2() -> None:
    with db_context.short_transaction(), connections[APP_ALIAS].cursor() as cursor:
        cursor.execute(
            "SELECT name, setting FROM pg_settings"
            " WHERE name IN ('statement_timeout', 'lock_timeout') ORDER BY name"
        )
        rows = cursor.fetchall()
    assert rows == [
        ("lock_timeout", str(limits.LOCK_TIMEOUT_DEFAULT // dt.timedelta(milliseconds=1))),
        ("statement_timeout", str(limits.STATEMENT_TIMEOUT // dt.timedelta(milliseconds=1))),
    ]


@pytest.mark.parametrize("which", ["hit", "hit_after_wait"])
def test_the_counters_apply_the_transaction_limits(which: str) -> None:
    with mock.patch.object(
        db_context, "apply_transaction_limits", wraps=db_context.apply_transaction_limits
    ) as applied:
        if which == "hit":
            counters.hit("login_source", KEY, WINDOW, NOW)
        else:
            counters.hit_after_wait(
                "login_account_source", KEY, WINDOW, NOW, free=5, base=BASE, cap=CAP
            )
    applied.assert_called_once_with()
