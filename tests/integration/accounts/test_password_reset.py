"""Password reset (02 OR-4; 03 D.5, 6.2, 6.5; 06 8.6): one answer for every address, Django's
token, nothing secret in session or address bar, a conditional write, all sessions end."""

from __future__ import annotations

import datetime as dt
import re
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from threading import Barrier
from typing import TYPE_CHECKING
from unittest import mock

import pytest
from django.contrib.auth.hashers import MD5PasswordHasher, make_password
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMessage
from django.db import connections
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from co2platform.accounts.hashers import Argon2idHasher
from co2platform.accounts.models import Organization, Throttle, User
from co2platform.accounts.services import open_reset_link, request_password_reset, reset_password
from co2platform.accounts.throttle import Kind, key_hash, window_start
from co2platform.accounts.validators import CONTEXT_WORD_FOUND
from co2platform.accounts.views import RESET_DONE, RESET_REQUESTED, SESSION_RESET
from co2platform.audit.models import AuditEvent
from co2platform.platform import db_context, limits
from co2platform.platform.access import Actor, OrgKind, Role, acting_as
from tests import builders
from tests.builders import NEW_PASSWORD, PASSWORD, WRONG_PASSWORD

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db(transaction=True)
ADDRESS = "a@lieferant.example.test"
CSRF = re.compile(r'"X-CSRFToken": "[^"]*"')
RESET_LINK = re.compile(r"/account/password-reset/([A-Za-z0-9_-]+)/([0-9a-z]+-[0-9a-f]+)/")


@pytest.fixture
def member() -> User:
    builders.operator_org()
    org = builders.supplier_org()
    return builders.active_user(org, role="supplier_member", email=ADDRESS)


@contextmanager
def counting_hashers() -> Iterator[list[mock.MagicMock]]:
    """06 8.6: asking for a reset hashes nothing, for any address; spies on every hasher."""
    with ExitStack() as stack:
        yield [
            stack.enter_context(mock.patch.object(hasher, method))
            for hasher in (MD5PasswordHasher, Argon2idHasher)
            for method in ("encode", "verify")
        ]


def audit_rows(action: str) -> list[AuditEvent]:
    reader = Actor(
        user_id=uuid.uuid7(),
        org_id=uuid.uuid7(),
        org_kind=OrgKind.OPERATOR,
        role=Role.OPERATOR_ADMIN,
    )
    with acting_as(reader):
        return list(AuditEvent.objects.filter(action=action))


def request_reset(client: Client, email: str = ADDRESS) -> _MonkeyPatchedWSGIResponse:
    return client.post("/account/password-reset/", {"email": email})


def link_of(mail: EmailMessage) -> str:
    found = RESET_LINK.search(str(mail.body))
    assert found is not None, "no reset link in the mail"
    return found.group(0)


def open_link(client: Client, mailoutbox: list[EmailMessage]) -> _MonkeyPatchedWSGIResponse:
    request_reset(client)
    return client.get(link_of(mailoutbox[-1]))


def test_the_login_page_links_to_the_reset(client: Client) -> None:
    page = client.get("/account/login/").content.decode()
    assert 'href="/account/password-reset/">Passwort vergessen?</a>' in page


@pytest.mark.parametrize("case", ["unknown", "locked", "invited", "org_deactivated"])
def test_every_address_gets_the_same_answer_and_only_an_active_user_a_mail(
    client: Client, member: User, mailoutbox: list[EmailMessage], case: str
) -> None:
    with counting_hashers() as hashing:
        known = request_reset(client)
    assert sum(spy.call_count for spy in hashing) == 0
    assert len(mailoutbox) == 1
    if case == "locked":
        User.objects.filter(pk=member.pk).update(
            status="locked", locked_by_kind="supplier", lock_reason="other"
        )
    elif case == "invited":
        User.objects.filter(pk=member.pk).update(status="invited")
    elif case == "org_deactivated":
        Organization.objects.filter(pk=member.org_id).update(
            status="deactivated", deactivated_at=timezone.now(), deactivation_reason="other"
        )
    email = "x@unbekannt.example.test" if case == "unknown" else ADDRESS
    with counting_hashers() as hashing:
        other = request_reset(client, email)
    assert sum(spy.call_count for spy in hashing) == 0
    assert (known.status_code, other.status_code) == (200, 200)
    assert RESET_REQUESTED in known.content.decode()
    assert CSRF.sub("", known.content.decode()) == CSRF.sub("", other.content.decode())
    assert len(mailoutbox) == 1


def test_a_known_and_an_unknown_address_cost_the_same_number_of_queries(
    client: Client, member: User
) -> None:
    def queries(email: str) -> int:
        with ExitStack() as stack:
            captured = [stack.enter_context(CaptureQueriesContext(c)) for c in connections.all()]
            request_reset(client, email)
        return sum(len(context) for context in captured)

    request_reset(client, "warmup@unbekannt.example.test")
    unknown = queries("x@unbekannt.example.test")
    known = queries(ADDRESS)
    assert known == unknown


def test_mail_6_2_carries_the_link_and_its_validity(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    request_reset(client)
    mail = mailoutbox[-1]
    assert mail.to == [ADDRESS]
    assert mail.subject == "[Betreiber Test] Passwort zurücksetzen"
    assert "Neues Passwort festlegen: http://testserver/account/password-reset/" in str(mail.body)
    assert "Der Link gilt 60 Minuten und nur einmal." in str(mail.body)
    assert limits.PASSWORD_RESET_TIMEOUT.total_seconds() == 3600


def test_a_fourth_request_per_address_gets_the_answer_but_no_mail(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    for _ in range(limits.MAILS_PER_ADDRESS):
        request_reset(client)
    response = request_reset(client)
    assert response.status_code == 200
    assert RESET_REQUESTED in response.content.decode()
    assert len(mailoutbox) == limits.MAILS_PER_ADDRESS


def test_the_source_limit_answers_429_without_a_lookup(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    now = timezone.now()
    Throttle.objects.create(
        kind="request_source",
        key_hash=key_hash(Kind.REQUEST_SOURCE, "127.0.0.1"),
        window_start=window_start(now),
        count=limits.REQUESTS_PER_SOURCE,
        last_at=now,
    )
    with mock.patch("co2platform.accounts.views.request_password_reset") as lookup:
        response = request_reset(client)
    lookup.assert_not_called()
    assert response.status_code == 429
    assert "Zu viele Versuche." in response.content.decode()
    assert mailoutbox == []


def test_a_logged_in_user_must_log_out_first(client: Client, member: User) -> None:
    builders.log_in(client, member)
    response = request_reset(client)
    assert response.status_code == 409
    assert "Melden Sie sich zuerst ab." in response.content.decode()


def test_the_link_leaves_no_token_in_session_or_address_bar(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    response = open_link(client, mailoutbox)
    token = RESET_LINK.search(str(mailoutbox[-1].body))
    assert token is not None
    assert (response.status_code, response["Location"]) == (302, "/account/password-reset/set/")
    assert response["Referrer-Policy"] == "no-referrer"
    stored = client.session[SESSION_RESET]
    assert set(stored) == {"user_id", "fingerprint", "until"}
    assert token.group(2) not in str(dict(client.session))
    page = client.get("/account/password-reset/set/")
    assert page.status_code == 200
    assert page["Referrer-Policy"] == "no-referrer"
    assert 'autocomplete="new-password"' in page.content.decode()


def test_a_new_password_ends_every_session_and_the_link(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    other_device = Client()
    builders.log_in(other_device, member)
    open_link(client, mailoutbox)
    link = link_of(mailoutbox[-1])
    response = client.post("/account/password-reset/set/", {"password": NEW_PASSWORD})
    assert (response.status_code, response["Location"]) == (303, "/account/login/")
    member.refresh_from_db()
    assert member.check_password(NEW_PASSWORD)
    assert SESSION_RESET not in client.session
    assert RESET_DONE in client.get("/account/login/").content.decode()
    assert other_device.get("/supplier/").status_code == 302
    assert client.get(link).status_code == 404
    changed = mailoutbox[-1]
    assert changed.subject == "[Betreiber Test] Ihr Passwort wurde geändert"
    assert "Alle Anmeldungen auf anderen Geräten wurden beendet." in str(changed.body)
    [event] = audit_rows("user.password_changed")
    assert (event.object_id, event.actor_user_id, event.new) == (
        member.pk,
        member.pk,
        {"reason": "reset"},
    )


def test_a_password_changed_since_the_check_uses_the_link_up(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    open_link(client, mailoutbox)
    User.objects.filter(pk=member.pk).update(password=make_password("ganz-anderes-passwort-x"))
    response = client.post("/account/password-reset/set/", {"password": NEW_PASSWORD})
    assert response.status_code == 404
    assert "Fordern Sie unter" in response.content.decode()
    member.refresh_from_db()
    assert not member.check_password(NEW_PASSWORD)


def test_the_set_page_refuses_the_name_of_the_own_organization(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    Organization.objects.filter(pk=member.org_id).update(name="Stahlwerk Nord")
    open_link(client, mailoutbox)
    response = client.post(
        "/account/password-reset/set/", {"password": "stahlwerk nord ist mein betrieb"}
    )
    assert response.status_code == 422
    assert CONTEXT_WORD_FOUND in response.content.decode()
    member.refresh_from_db()
    assert member.check_password(PASSWORD)


def test_the_set_page_follows_the_password_rules(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    open_link(client, mailoutbox)
    response = client.post("/account/password-reset/set/", {"password": "zu-kurz"})
    assert response.status_code == 422
    assert "Das Passwort hat 7 Zeichen; nötig sind mindestens 15." in response.content.decode()
    member.refresh_from_db()
    assert member.check_password(PASSWORD)


@pytest.mark.parametrize(
    "path",
    [
        "/account/password-reset/MTIz/abc-def/",
        "/account/password-reset/bm9wZQ/c1z3k4-0123456789abcdef/",
        "/account/password-reset/set/",
    ],
)
def test_bad_links_and_a_missing_grant_show_the_invalid_page(client: Client, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 404
    assert response["Referrer-Policy"] == "no-referrer"
    assert "Dieser Link ist nicht oder nicht mehr gültig." in response.content.decode()


def test_an_expired_grant_is_refused(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    open_link(client, mailoutbox)
    session = client.session
    session[SESSION_RESET] = {**session[SESSION_RESET], "until": 0}
    session.save()
    assert client.get("/account/password-reset/set/").status_code == 404


def test_the_grant_ends_with_the_token_not_an_hour_after_opening_the_link(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    request_reset(client)
    link = link_of(mailoutbox[-1])
    later = dt.datetime.now() + dt.timedelta(minutes=50)  # noqa: DTZ005
    with mock.patch.object(default_token_generator, "_now", return_value=later):
        assert client.get(link).status_code == 302
    remaining = client.session[SESSION_RESET]["until"] - time.time()
    assert 9 * 60 <= remaining <= 10 * 60 + 5


def test_a_token_older_than_the_timeout_shows_the_invalid_page(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    request_reset(client)
    link = link_of(mailoutbox[-1])
    limit = dt.timedelta(seconds=limits.PASSWORD_RESET_TIMEOUT.total_seconds() + 60)
    with mock.patch.object(
        default_token_generator,
        "_now",
        return_value=dt.datetime.now() + limit,  # noqa: DTZ005
    ):
        response = client.get(link)
    assert response.status_code == 404
    assert SESSION_RESET not in client.session


def test_a_login_after_opening_the_link_ends_the_grant(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    open_link(client, mailoutbox)
    other_device = Client()
    assert (
        other_device.post("/account/login/", {"email": ADDRESS, "password": PASSWORD}).status_code
        == 303
    )
    response = client.post("/account/password-reset/set/", {"password": NEW_PASSWORD})
    assert response.status_code == 404
    member.refresh_from_db()
    assert member.check_password(PASSWORD)


def test_a_login_in_the_same_browser_drops_the_grant_from_the_session(
    client: Client, member: User, mailoutbox: list[EmailMessage]
) -> None:
    open_link(client, mailoutbox)
    assert (
        client.post("/account/login/", {"email": ADDRESS, "password": PASSWORD}).status_code == 303
    )
    assert SESSION_RESET not in client.session


def test_a_write_against_a_hash_changed_since_the_read_is_refused_by_the_update_itself(
    member: User, mailoutbox: list[EmailMessage], client: Client
) -> None:
    request_reset(client)
    uidb64, token = RESET_LINK.search(link_of(mailoutbox[-1])).groups()  # type: ignore[union-attr]
    grant = open_reset_link(uidb64, token)
    assert grant is not None
    stale = User.objects.select_related("org").get(pk=member.pk)
    User.objects.filter(pk=member.pk).update(password=make_password("ganz-anderes-passwort-x"))
    with mock.patch("co2platform.accounts.services.active_user", return_value=stale):
        assert reset_password(grant, NEW_PASSWORD) is False
    member.refresh_from_db()
    assert not member.check_password(NEW_PASSWORD)
    assert member.check_password("ganz-anderes-passwort-x")


def reset_in_thread(args: tuple[Barrier, object, str]) -> bool:
    barrier, grant, password = args
    barrier.wait()
    try:
        return reset_password(grant, password)  # type: ignore[arg-type]
    finally:
        connections.close_all()


def test_two_parallel_resets_with_one_link_write_exactly_one_password(
    member: User, mailoutbox: list[EmailMessage], client: Client
) -> None:
    request_reset(client)
    uidb64, token = RESET_LINK.search(link_of(mailoutbox[-1])).groups()  # type: ignore[union-attr]
    grant = open_reset_link(uidb64, token)
    assert grant is not None
    barrier = Barrier(2)
    passwords = [NEW_PASSWORD, WRONG_PASSWORD]
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reset_in_thread, [(barrier, grant, word) for word in passwords]))
    assert sorted(outcomes) == [False, True]
    member.refresh_from_db()
    winner = passwords[outcomes.index(True)]
    assert member.check_password(winner)
    assert len(audit_rows("user.password_changed")) == 1


def test_requesting_a_reset_applies_the_transaction_limits() -> None:
    with mock.patch.object(
        db_context, "apply_transaction_limits", wraps=db_context.apply_transaction_limits
    ) as applied:
        request_password_reset("niemand@example.test", send_mail=True)
    applied.assert_called_once_with()
