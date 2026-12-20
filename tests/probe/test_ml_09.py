"""ML-9 and ML-04-10 (06 13.7, 04 1.5): run lock, writer lock and cutoff with three sessions.
Step C is also the mechanics of ML-04-34 (P02 D14); step D is ML-04-31 (04 4.5): the run sees
both parts of a writer and nothing later."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable

import pytest

from co2platform.platform.access import Actor, acting_as
from co2platform.platform.errors import Conflict
from co2platform.platform.locks import lock_calc_inputs_shared, try_lock_calc_run
from tests.probe.helpers import Tenants, add_record, operator_actor
from tests.probe.models import ProbeParent, ProbeRecord
from tests.probe.sessions import Session

pytestmark = pytest.mark.django_db(transaction=True)


def stored_parent_stamp(pk: uuid.UUID, actor: Actor) -> dt.datetime:
    with acting_as(actor):
        return ProbeParent.objects.get(pk=pk).recorded_at


def stored_record_stamp(pk: uuid.UUID, actor: Actor) -> dt.datetime:
    with acting_as(actor):
        return ProbeRecord.objects.get(pk=pk).recorded_at


@pytest.mark.usefixtures("short_calc_timeout")
def test_run_lock_blocks_writers_and_the_cutoff_follows(
    tenants: Tenants, sessions: Callable[[], Session]
) -> None:
    run, writer, checker = sessions(), sessions(), sessions()
    actor, org = tenants.actor_a, tenants.org_a

    # A: run lock and head in T1; T1 stays open.
    run.begin(actor)
    assert run.run(try_lock_calc_run) is True
    head = run.run(lambda: ProbeParent.objects.create(supplier_org=org, label="head"))

    # B: the writer lock ends with CALC_RUNNING after LOCK_TIMEOUT_CALC_INPUTS.
    writer.begin(actor)
    with pytest.raises(Conflict) as caught:
        writer.run(lock_calc_inputs_shared)
    assert caught.value.code == "CALC_RUNNING"
    writer.rollback()

    # After A commits, B succeeds and its stamp lies after the cutoff.
    run.commit()
    writer.begin(actor)
    writer.run(lock_calc_inputs_shared)
    record = writer.run(lambda: ProbeRecord.objects.create(supplier_org=org, label="after"))
    writer.commit()
    assert stored_record_stamp(record.pk, actor) > stored_parent_stamp(head.pk, actor)

    # C: an insert without the explicit call holds the shared lock through co2p_10.
    writer.begin(actor)
    writer.run(lambda: ProbeRecord.objects.create(supplier_org=org, label="open"))
    checker.begin(actor)
    assert checker.run(try_lock_calc_run) is False
    checker.rollback()
    writer.commit()
    checker.begin(actor)
    assert checker.run(try_lock_calc_run) is True
    checker.commit()

    # D (ML-04-31): the run cannot start while a writer with two parts is open, then it sees both
    # parts and every earlier row, and a row written after the cutoff stays outside.
    writer.begin(actor)
    writer.run(lambda: ProbeRecord.objects.create(supplier_org=org, label="part-1"))
    checker.begin(actor)
    assert checker.run(try_lock_calc_run) is False  # CALC_RUNNING, no head
    checker.rollback()
    writer.run(lambda: ProbeRecord.objects.create(supplier_org=org, label="part-2"))
    writer.commit()

    def take_cutoff_and_read() -> set[str]:
        head_two = ProbeParent.objects.create(supplier_org=org, label="head-2")
        head_two.refresh_from_db(fields=["recorded_at"])
        cutoff = ProbeRecord.objects.filter(recorded_at__lte=head_two.recorded_at)
        return set(cutoff.values_list("label", flat=True))

    run.begin(actor)
    assert run.run(try_lock_calc_run) is True
    assert run.run(take_cutoff_and_read) == {"after", "open", "part-1", "part-2"}
    run.commit()

    late = add_record(actor, org, "late")
    with acting_as(operator_actor()):
        cutoff_at = ProbeParent.objects.get(label="head-2").recorded_at
        late_at = ProbeRecord.objects.get(pk=late.pk).recorded_at
    assert late_at > cutoff_at
