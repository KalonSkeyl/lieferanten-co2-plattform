"""Mail after commit (06 7.5): delivery on commit, nothing on rollback, logs without address."""

from __future__ import annotations

import logging

import pytest
from django.core import mail as django_mail
from django.core.mail import EmailMessage
from django.db import transaction

from co2platform.platform import mail
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.logging import FIELDS_ATTRIBUTE

pytestmark = pytest.mark.django_db(transaction=True)
MAIL = mail.OutgoingMail(to="ziel@example.test", subject="Betreff", body="Text")


def test_mail_goes_out_after_the_commit(mailoutbox: list[EmailMessage]) -> None:
    with transaction.atomic(using=APP_ALIAS):
        mail.send_after_commit([MAIL])
        assert mailoutbox == []
    assert [(m.to, m.subject) for m in mailoutbox] == [(["ziel@example.test"], "Betreff")]


def test_a_rollback_drops_the_mail(mailoutbox: list[EmailMessage]) -> None:
    with pytest.raises(RuntimeError), transaction.atomic(using=APP_ALIAS):
        mail.send_after_commit([MAIL])
        raise RuntimeError("rollback")
    assert mailoutbox == []


def test_a_failed_send_is_logged_without_the_address(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(self: EmailMessage, fail_silently: bool = False) -> int:
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(EmailMessage, "send", refuse)
    with caplog.at_level(logging.ERROR, logger="co2platform.platform.mail"):
        mail.deliver(mail.OutgoingBatch((MAIL,), "c0ffee"))
    record = caplog.records[-1]
    assert record.getMessage() == "mail_send_failed"
    assert getattr(record, FIELDS_ATTRIBUTE) == {"error": "ConnectionRefusedError"}
    assert "ziel@example.test" not in caplog.text


def test_a_full_queue_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(mail, "_queue", None)
    mail.use_pool(workers=0, size=1)
    batch = mail.OutgoingBatch((MAIL,), "")
    with caplog.at_level(logging.ERROR, logger="co2platform.platform.mail"):
        mail.dispatch(batch)
        mail.dispatch(batch)
    assert [r.getMessage() for r in caplog.records] == ["mail_queue_full"]


def test_the_pool_delivers_in_a_worker_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mail, "_queue", None)
    mail.use_pool(workers=1, size=5)
    mail.dispatch(mail.OutgoingBatch((MAIL,), ""))
    queue = mail._queue
    assert queue is not None
    queue.join()
    assert [m.to for m in django_mail.outbox] == [["ziel@example.test"]]
