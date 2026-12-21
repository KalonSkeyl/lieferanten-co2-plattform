"""Mail after commit (06 7.5): a bounded queue and daemon threads in the web process.

send_after_commit hangs the batch on transaction.on_commit, so a rollback drops it. Outside the
web process (commands, tests) no pool exists and dispatch delivers at once. The pool never
touches the database.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial

from django.core.mail import EmailMessage
from django.db import transaction

from co2platform.platform import limits
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.logging import correlation_id, log_event

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OutgoingMail:
    to: str
    subject: str
    body: str
    reply_to: str = ""


@dataclass(frozen=True, slots=True)
class OutgoingBatch:
    mails: tuple[OutgoingMail, ...]
    correlation_id: str


_queue: queue.Queue[OutgoingBatch] | None = None


def send_after_commit(mails: Sequence[OutgoingMail]) -> None:
    batch = OutgoingBatch(tuple(mails), correlation_id.get())
    transaction.on_commit(partial(dispatch, batch), using=APP_ALIAS, robust=True)


def dispatch(batch: OutgoingBatch) -> None:
    if _queue is None:
        deliver(batch)
        return
    try:
        _queue.put_nowait(batch)
    except queue.Full:
        log_event(logger, "mail_queue_full", level=logging.ERROR, mails=len(batch.mails))


def deliver(batch: OutgoingBatch) -> None:
    """Send each mail; any failure is logged by type only (06 14) and the next one goes."""
    token = correlation_id.set(batch.correlation_id)
    try:
        for mail in batch.mails:
            try:
                reply_to = [mail.reply_to] if mail.reply_to else None
                EmailMessage(
                    subject=mail.subject, body=mail.body, to=[mail.to], reply_to=reply_to
                ).send()
            except Exception as error:  # noqa: BLE001 - one bad mail must not end the worker (R3-04)
                log_event(
                    logger, "mail_send_failed", level=logging.ERROR, error=type(error).__name__
                )
    finally:
        correlation_id.reset(token)


def _work(work_queue: queue.Queue[OutgoingBatch]) -> None:
    while True:
        batch = work_queue.get()
        try:
            deliver(batch)
        finally:
            work_queue.task_done()


def use_pool(
    *, workers: int = limits.MAIL_WORKERS, size: int = limits.MAIL_QUEUE_MAX_INTERNAL
) -> None:
    """Start the delivery threads once per web process (wsgi.py)."""
    global _queue  # one pool per web process
    if _queue is not None:
        return
    work_queue: queue.Queue[OutgoingBatch] = queue.Queue(maxsize=size)
    for number in range(workers):
        threading.Thread(
            target=_work, args=(work_queue,), name=f"mail-{number}", daemon=True
        ).start()
    _queue = work_queue
