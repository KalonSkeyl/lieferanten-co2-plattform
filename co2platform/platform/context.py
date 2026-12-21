"""Template context of the page frame; reads ContextVars only, never the database."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from django.http import HttpRequest

from co2platform.platform.access import Actor, current_actor
from co2platform.platform.errors import TEXTS

# Set by the actor middleware from the organization it loads anyway (06 5.3: no extra query).
setup_open: ContextVar[bool] = ContextVar("setup_open", default=False)


@contextmanager
def bind_setup_banner(show: bool) -> Iterator[None]:
    token = setup_open.set(show)
    try:
        yield
    finally:
        setup_open.reset(token)


def request_actor(request: HttpRequest) -> dict[str, Actor | str | None]:
    banner = TEXTS["E_SETUP_INCOMPLETE"] if setup_open.get() else ""
    return {"actor": current_actor.get(), "setup_banner": banner}
