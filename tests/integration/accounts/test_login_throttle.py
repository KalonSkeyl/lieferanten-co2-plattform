"""Throttled login (06 8.6, 03 D.3, 08 M08-02): growing wait per (address, source), a limit per
source, 429 without hashing, no lock-out of the holder from another source."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING
from unittest import mock

import pytest
from django.test import Client
from django.utils import timezone

from co2platform.accounts import throttle
from co2platform.accounts.models import Throttle, User
from co2platform.accounts.throttle import Kind, key_hash
from co2platform.platform import db_context, limits
from tests import builders
from tests.builders import PASSWORD, WRONG_PASSWORD

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db(transaction=True)
ADDRESS = "betreiber@example.test"


@pytest.fixture
def operator_admin() -> User:
    org = builders.operator_org()
    return builders.active_user(org, role="operator_admin", email=ADDRESS)


def post_login(
    client: Client, password: str, *, email: str = ADDRESS, source: str = "127.0.0.1"
) -> _MonkeyPatchedWSGIResponse:
    return client.post(
        "/account/login/", {"email": email, "password": password}, REMOTE_ADDR=source
    )


def account_row(source: str = "127.0.0.1") -> Throttle:
    digest = key_hash(Kind.LOGIN_ACCOUNT_SOURCE, ADDRESS, source)
    return Throttle.objects.get(kind="login_account_source", key_hash=digest)


def test_five_failures_are_free_and_the_sixth_attempt_waits(
    client: Client, operator_admin: User
) -> None:
    for _ in range(limits.LOGIN_FREE_FAILURES):
        assert post_login(client, WRONG_PASSWORD).status_code == 422
    with mock.patch("co2platform.accounts.views.authenticate") as hashing:
        response = post_login(client, PASSWORD)
    hashing.assert_not_called()
    assert response.status_code == 429
    assert int(response["Retry-After"]) in {1, 2}
    page = response.content.decode()
    assert "Zu viele Versuche. Versuchen Sie es nach " in page
    assert 'href="/account/login/">Zur Anmeldung</a>' in page
    assert "_auth_user_id" not in client.session
    assert account_row().count == limits.LOGIN_FREE_FAILURES


def test_after_the_wait_the_password_is_checked_and_success_deletes_the_counter(
    client: Client, operator_admin: User
) -> None:
    for _ in range(limits.LOGIN_FREE_FAILURES):
        post_login(client, WRONG_PASSWORD)
    Throttle.objects.filter(kind="login_account_source").update(
        last_at=timezone.now() - dt.timedelta(seconds=3)
    )
    response = post_login(client, PASSWORD)
    assert response.status_code == 303
    assert client.session["_auth_user_id"] == str(operator_admin.pk)
    assert not Throttle.objects.filter(kind="login_account_source").exists()


def test_the_wait_doubles_and_the_page_names_the_end(client: Client, operator_admin: User) -> None:
    Throttle.objects.create(
        kind="login_account_source",
        key_hash=key_hash(Kind.LOGIN_ACCOUNT_SOURCE, ADDRESS, "127.0.0.1"),
        window_start=throttle.window_start(timezone.now()),
        count=8,
        last_at=timezone.now(),
    )
    response = post_login(client, PASSWORD)
    assert response.status_code == 429
    assert int(response["Retry-After"]) in {15, 16}
    end = timezone.localtime(account_row().last_at + dt.timedelta(seconds=16))
    assert f"nach {end:%H:%M} Uhr" in response.content.decode()


def test_another_source_still_logs_in(client: Client, operator_admin: User) -> None:
    for _ in range(limits.LOGIN_FREE_FAILURES + 1):
        post_login(client, WRONG_PASSWORD)
    assert post_login(client, PASSWORD).status_code == 429
    response = post_login(client, PASSWORD, source="10.0.0.2")
    assert response.status_code == 303


def test_the_source_limit_refuses_every_address_until_the_full_hour(
    client: Client, operator_admin: User
) -> None:
    now = timezone.now()
    Throttle.objects.create(
        kind="login_source",
        key_hash=key_hash(Kind.LOGIN_SOURCE, "127.0.0.1"),
        window_start=throttle.window_start(now),
        count=limits.LOGIN_FAILURES_PER_SOURCE,
        last_at=now,
    )
    with mock.patch("co2platform.accounts.views.authenticate") as hashing:
        response = post_login(client, PASSWORD, email="niemand@example.test")
    hashing.assert_not_called()
    assert response.status_code == 429
    remaining = (throttle.window_end(now) - now).total_seconds()
    assert abs(int(response["Retry-After"]) - remaining) <= 2
    assert not Throttle.objects.filter(kind="login_account_source").exists()


def test_counters_keep_no_plain_address_or_source(client: Client, operator_admin: User) -> None:
    post_login(client, WRONG_PASSWORD)
    stored = {bytes(row.key_hash) for row in Throttle.objects.all()}
    assert stored == {
        key_hash(Kind.LOGIN_ACCOUNT_SOURCE, ADDRESS, "127.0.0.1"),
        key_hash(Kind.LOGIN_SOURCE, "127.0.0.1"),
    }
    assert all(len(value) == 32 and value != ADDRESS.encode() for value in stored)


def test_forgetting_a_login_applies_the_transaction_limits() -> None:
    with mock.patch.object(
        db_context, "apply_transaction_limits", wraps=db_context.apply_transaction_limits
    ) as applied:
        throttle.forget_login(ADDRESS, "127.0.0.1")
    applied.assert_called_once_with()


def test_htmx_gets_the_throttle_page_in_place_of_the_page(
    client: Client, operator_admin: User
) -> None:
    for _ in range(limits.LOGIN_FREE_FAILURES):
        post_login(client, WRONG_PASSWORD)
    response = client.post(
        "/account/login/",
        {"email": ADDRESS, "password": WRONG_PASSWORD},
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 429
    assert (response["HX-Retarget"], response["HX-Reswap"]) == ("body", "innerHTML")


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("192.0.2.7", "192.0.2.7"),
        ("::ffff:192.0.2.7", "192.0.2.7"),
        ("2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"),
        ("", ""),
    ],
)
def test_the_source_is_remote_addr_and_ipv6_counts_per_prefix(address: str, expected: str) -> None:
    request = mock.Mock(META={"REMOTE_ADDR": address})
    assert throttle.client_source(request) == expected
