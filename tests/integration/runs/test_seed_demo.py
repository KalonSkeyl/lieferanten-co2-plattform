"""seed_demo (02 F02-01 (8), 11 2.2 Nr. 11; Plan P11 T1): on an empty platform the demo of
suppliers.demo with an invited operator_admin and an invited supplier_admin of S-STAHL, the
company data, own manufacturing of PG-4711 and both runs. A platform that is not empty, the
environment production and a mail server that cannot be reached stop it before it writes
anything; a stop after the operator is a half demo and says how to start again (K89-01,
K89-02). It prints no password and no link."""

from __future__ import annotations

import socket
import uuid
from decimal import Decimal
from io import StringIO

import pytest
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.management import CommandError, call_command

from co2platform.accounts.models import Organization, User
from co2platform.accounts.selectors import setup_complete, system_operator_actor
from co2platform.audit.models import AuditEvent
from co2platform.erp.calc_inputs import product_id
from co2platform.platform.access import Actor, acting_as
from co2platform.platform.env import AppEnv
from co2platform.runs import demo
from co2platform.runs.models import Run
from co2platform.runs.selectors import product_result, scope3_result
from co2platform.runs.services import latest_completed, reference_year

pytestmark = pytest.mark.django_db(transaction=True)
ARGS = ("--email", "admin@example.test", "--supplier-email", "stahl@example.test")


def seed() -> str:
    out = StringIO()
    call_command("seed_demo", *ARGS, stdout=out)
    return out.getvalue()


def operator() -> Actor:
    admin = system_operator_actor()
    assert admin is not None
    return admin


def counts(admin: Actor) -> tuple[int, int, int, int]:
    with acting_as(admin):
        return (
            Organization.objects.count(),
            User.objects.count(),
            AuditEvent.objects.count(),
            Run.objects.count(),
        )


def test_seed_demo_builds_the_demo_with_both_runs_and_invites_two_users(
    mailoutbox: list[EmailMessage],
) -> None:
    """P10b rule 1 and 2: company data, own manufacturing of B (4.5 kg, AR6), then the runs;
    PCF 59.13 with own manufacturing, Scope 3 unchanged at 123 097 kg and 48.4 %."""
    out = seed()
    admin = operator()
    users = {
        user.email: (user.role, user.status, user.org.name)
        for user in User.objects.select_related("org").order_by("email")
    }
    assert users == {
        "admin@example.test": ("operator_admin", "invited", "Beispiel Maschinenbau GmbH"),
        "stahl@example.test": ("supplier_admin", "invited", "Stahl S GmbH"),
    }
    invited = [message.to for message in mailoutbox if "/account/invitations/" in message.body]
    assert invited == [["admin@example.test"], ["stahl@example.test"]]
    assert "/account/invitations/" not in out
    year = reference_year()
    with acting_as(admin):
        assert setup_complete()
        pg4711 = product_id("PG-4711")
        assert pg4711 is not None
        product_run = latest_completed("product", pg4711)
        scope3_run = latest_completed("scope3")
        assert product_run is not None and scope3_run is not None
        product = product_result(product_run)
        scope3 = scope3_result(scope3_run)
    assert product is not None and scope3 is not None
    assert (product.run_year, product.pcf, product.pcf_additional) == (
        year,
        Decimal("59.13"),
        Decimal("4.5"),
    )
    assert scope3.run_year == year
    assert scope3.scope3_cat1_kg == Decimal(123097)
    assert scope3.sd_share is not None and round(scope3.sd_share, 1) == Decimal("48.4")
    assert out == (
        f"Demo angelegt: Produkt PG-4711, Bezugsjahr {year}, Produktlauf {product_run},"
        f" Scope-3-Lauf {scope3_run}.\n"
        "Einladungen an admin@example.test (operator_admin) und stahl@example.test"
        " (supplier_admin von Stahl S GmbH) sind unterwegs; den Link enthält nur die E-Mail.\n"
    )


def test_a_second_call_stops_with_an_error_and_writes_nothing(
    mailoutbox: list[EmailMessage],
) -> None:
    seed()
    admin = operator()
    before = counts(admin)
    mails = len(mailoutbox)
    with pytest.raises(CommandError, match="Die Plattform ist nicht leer"):
        seed()
    assert counts(admin) == before
    assert len(mailoutbox) == mails


def test_production_stops_seed_demo_before_any_write(
    monkeypatch: pytest.MonkeyPatch, mailoutbox: list[EmailMessage]
) -> None:
    """02 F02-01 (8): only with APP_ENV other than production, otherwise no change."""
    monkeypatch.setattr(settings, "APP_ENV", AppEnv.PRODUCTION)
    with pytest.raises(CommandError, match="production"):
        seed()
    assert not Organization.objects.exists()
    assert mailoutbox == []


def test_equal_addresses_stop_seed_demo_before_any_write(mailoutbox: list[EmailMessage]) -> None:
    """The supplier address is checked before the first write, so a typo leaves no half demo."""
    with pytest.raises(CommandError, match="verschieden"):
        call_command("seed_demo", "--email", "a@example.test", "--supplier-email", "a@example.test")
    assert not Organization.objects.exists()
    assert mailoutbox == []


def test_an_unreachable_mail_server_stops_seed_demo_before_any_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """K89-01: the invitations are the only way in; without a mail server the command stops
    first and names the container, so the platform stays empty and the next call works."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    mailers = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "OPTIONS": {"host": "127.0.0.1", "port": closed_port, "timeout": 2},
        }
    }
    monkeypatch.setattr(settings, "MAILERS", mailers)
    with pytest.raises(CommandError, match=r"Mailserver nicht erreichbar.*make mail-up"):
        seed()
    assert not Organization.objects.exists()
    assert not User.objects.exists()


def test_a_stop_after_the_operator_says_half_demo_and_how_to_start_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """K89-02: after the first write the platform is no longer empty; the command ends with a
    CommandError that names the way back, not with a raw traceback."""

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("demo data failed")

    monkeypatch.setattr(demo, "build_demo", broken)
    with pytest.raises(
        CommandError, match=r"unvollständig.*make db-reset.*make setup.*Ursache: RuntimeError"
    ):
        seed()
    assert Organization.objects.exists()


def test_a_run_that_does_not_complete_is_a_half_demo_not_a_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R11-04: the start returns an id but no completed run exists; the command must not report
    success, it ends as a half demo and names the code of the cause."""
    monkeypatch.setattr(demo, "start_run", lambda *args, **kwargs: uuid.uuid4())
    monkeypatch.setattr(demo, "start_scope3_run", lambda *args, **kwargs: uuid.uuid4())
    out = StringIO()
    with pytest.raises(CommandError, match=r"unvollständig.*Ursache: SEED_RUN_MISSING"):
        call_command("seed_demo", *ARGS, stdout=out)
    assert "Demo angelegt" not in out.getvalue()
