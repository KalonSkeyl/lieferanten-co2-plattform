"""ML-04-35 (04 1.5): platform_db forward, back, forward. The way back removes every trigger and
function (probe.0002 depends on platform_db.0001 and goes with it), the way forward restores the
same triggers in the same state: identity as in test_db_objects.trigger_key, plus enabled,
deferrable and initially deferred."""

from __future__ import annotations

import pytest
from django.core.management import call_command

from co2platform.platform.db_roles import OWNER_ALIAS
from tests.integration.platform.test_db_objects import TRIGGER_QUERY, rows, trigger_key

pytestmark = pytest.mark.django_db(transaction=True)
FUNCTIONS = (
    "SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace"
    " AND (starts_with(proname, 'co2p_') OR starts_with(proname, 'probe_'))"
)
INTACT = ("O", False, False)  # tgenabled, tgdeferrable, tginitdeferred


def triggers() -> dict[object, tuple[object, ...]]:
    """trigger_key -> (tgenabled, tgdeferrable, tginitdeferred) of every trigger in public."""
    return {trigger_key(row): tuple(row[4:7]) for row in rows(TRIGGER_QUERY)}


def test_platform_db_migrates_back_and_forth() -> None:
    before = triggers()
    assert before
    assert set(before.values()) == {INTACT}
    try:
        call_command("migrate", "platform_db", "zero", database=OWNER_ALIAS, verbosity=0)
        assert triggers() == {}
        assert rows(FUNCTIONS) == [(0,)]
    finally:
        call_command("migrate", database=OWNER_ALIAS, verbosity=0)
    assert triggers() == before
