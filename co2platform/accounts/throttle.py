"""Throttling of the public account routes (06 8.6, 03 D.3): keys, windows and the decisions.

Keys are HMACs over the address or the source, never plain text (02 PF-12). The source is
REMOTE_ADDR; the proxy header of production comes with operation (Paket B, NB-01). IPv6
addresses count per prefix of THROTTLE_IPV6_PREFIX bits.
"""

from __future__ import annotations

import ipaddress
from datetime import datetime
from enum import StrEnum

from django.http import HttpRequest
from django.utils.crypto import salted_hmac

from co2platform.accounts.models import Throttle
from co2platform.platform import counters, limits
from co2platform.platform.db_context import short_transaction


class Kind(StrEnum):
    LOGIN_ACCOUNT_SOURCE = "login_account_source"
    LOGIN_SOURCE = "login_source"
    MAIL_ADDRESS = "mail_address"
    REQUEST_SOURCE = "request_source"


def client_source(request: HttpRequest) -> str:
    """REMOTE_ADDR; an IPv4-mapped IPv6 address as its IPv4 address, any other IPv6 address as
    its network of THROTTLE_IPV6_PREFIX bits."""
    raw = str(request.META.get("REMOTE_ADDR", ""))
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        network = ipaddress.ip_network(f"{address}/{limits.THROTTLE_IPV6_PREFIX}", strict=False)
        return str(network)
    return str(address)


def key_hash(kind: Kind, *parts: str) -> bytes:
    value = "\n".join(parts)
    return salted_hmac(f"co2platform.throttle.{kind.value}", value, algorithm="sha256").digest()


def window_start(now: datetime) -> datetime:
    """The running window: the full hour (THROTTLE_WINDOW)."""
    return now.replace(minute=0, second=0, microsecond=0)


def window_end(now: datetime) -> datetime:
    return window_start(now) + limits.THROTTLE_WINDOW


def login_refused_until(email: str, source: str, now: datetime) -> datetime | None:
    """Both login counters of 06 8.6, the source first; None lets the password be checked."""
    window = window_start(now)
    per_source = counters.hit(
        Kind.LOGIN_SOURCE.value, key_hash(Kind.LOGIN_SOURCE, source), window, now
    )
    if per_source > limits.LOGIN_FAILURES_PER_SOURCE:
        return window_end(now)
    return password_check_refused_until(email, source, now)


def password_check_refused_until(email: str, source: str, now: datetime) -> datetime | None:
    """The counter of (address, source) for every check of a password: the login and the current
    password of the change form count together (06 8.6, ASVS 6.3.1); None lets it be checked."""
    return counters.hit_after_wait(
        Kind.LOGIN_ACCOUNT_SOURCE.value,
        key_hash(Kind.LOGIN_ACCOUNT_SOURCE, normalize_email(email), source),
        window_start(now),
        now,
        free=limits.LOGIN_FREE_FAILURES,
        base=limits.LOGIN_DELAY_BASE,
        cap=limits.LOGIN_DELAY_MAX,
    )


def forget_login(email: str, source: str) -> None:
    """A successful login deletes the counter of (address, source) in every window (06 8.6)."""
    digest = key_hash(Kind.LOGIN_ACCOUNT_SOURCE, normalize_email(email), source)
    with short_transaction():
        Throttle.objects.filter(kind=Kind.LOGIN_ACCOUNT_SOURCE.value, key_hash=digest).delete()


def reset_request_refused_until(source: str, now: datetime) -> datetime | None:
    """REQUESTS_PER_SOURCE per window; above it 429 without a user lookup and without a mail."""
    digest = key_hash(Kind.REQUEST_SOURCE, source)
    if counters.hit(Kind.REQUEST_SOURCE.value, digest, window_start(now), now) > (
        limits.REQUESTS_PER_SOURCE
    ):
        return window_end(now)
    return None


def reset_mail_allowed(email: str, now: datetime) -> bool:
    """MAILS_PER_ADDRESS per window; above it the same answer without a mail, never 429."""
    digest = key_hash(Kind.MAIL_ADDRESS, normalize_email(email))
    count = counters.hit(Kind.MAIL_ADDRESS.value, digest, window_start(now), now)
    return count <= limits.MAILS_PER_ADDRESS


def normalize_email(value: str) -> str:
    return value.strip().lower()
