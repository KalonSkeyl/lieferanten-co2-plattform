"""ML-29 (06 13.7): a row lock FOR NO KEY UPDATE on a table with only a column UPDATE right and
WITH CHECK (false). The helper lock_rows comes with P03 (P02 D11), so the test locks directly."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.db import OperationalError, ProgrammingError, transaction

from co2platform.platform.db_context import set_lock_timeout
from tests.probe.helpers import Tenants, add_record
from tests.probe.models import ProbeRecord
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)
SHORT_WAIT = dt.timedelta(milliseconds=200)


def update_in_savepoint(pk: uuid.UUID, **values: Any) -> None:
    with transaction.atomic():
        ProbeRecord.objects.filter(pk=pk).update(**values)


def locked_ids(*ids: uuid.UUID) -> list[uuid.UUID]:
    rows = ProbeRecord.objects.filter(pk__in=ids).select_for_update(no_key=True).order_by("pk")
    return [row.pk for row in rows]


def test_row_lock_without_update_right(tenants: Tenants, sessions: Callable[[], Session]) -> None:
    own = add_record(tenants.actor_a, tenants.org_a, "own")
    foreign = add_record(tenants.actor_b, tenants.org_b, "foreign")
    first, second = sessions(), sessions()

    first.begin(tenants.actor_a)
    assert first.run(lambda: locked_ids(own.pk, foreign.pk)) == [own.pk]
    with pytest.raises(ProgrammingError, match="permission denied"):
        first.run(lambda: update_in_savepoint(own.pk, label="changed"))
    with pytest.raises(ProgrammingError, match="row-level security policy"):
        first.run(lambda: update_in_savepoint(own.pk, lock_anchor=True))

    second.begin(tenants.actor_a)
    second.run(lambda: set_lock_timeout(SHORT_WAIT))
    with pytest.raises(OperationalError) as caught:
        second.run(lambda: locked_ids(own.pk))
    assert getattr(caught.value.__cause__, "sqlstate", None) == "55P03"
    second.rollback()

    first.commit()
    second.begin(tenants.actor_a)
    assert second.run(lambda: locked_ids(own.pk)) == [own.pk]
    second.commit()
