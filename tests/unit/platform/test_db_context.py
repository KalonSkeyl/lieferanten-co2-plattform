"""Values of the transaction settings (06 10.2); no database."""

from __future__ import annotations

import datetime as dt

import pytest

from co2platform.platform.db_context import _milliseconds


def test_milliseconds_of_whole_seconds() -> None:
    assert _milliseconds(dt.timedelta(seconds=5)) == "5000"
    assert _milliseconds(dt.timedelta(milliseconds=1)) == "1"


@pytest.mark.parametrize(
    "value", [dt.timedelta(microseconds=500), dt.timedelta(0), dt.timedelta(seconds=-1)]
)
def test_milliseconds_refuse_a_value_that_would_mean_no_limit(value: dt.timedelta) -> None:
    # PostgreSQL reads 0 as "no limit"; rounding down below 1 ms would switch the limit off.
    with pytest.raises(ValueError, match="at least 1 ms"):
        _milliseconds(value)
