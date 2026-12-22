"""Template context of the page frame; reads ContextVars only, never the database."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from django.http import HttpRequest

from co2platform.platform.access import Actor, current_actor
from co2platform.platform.errors import TEXTS
from co2platform.platform.navigation import Navigation, main_nav

# Set by the actor middleware from the organization it loads anyway (06 5.3: no extra query).
setup_open: ContextVar[bool] = ContextVar("setup_open", default=False)


@contextmanager
def bind_setup_banner(show: bool) -> Iterator[None]:
    token = setup_open.set(show)
    try:
        yield
    finally:
        setup_open.reset(token)


def request_actor(request: HttpRequest) -> dict[str, Actor | Navigation | str | None]:
    """Actor, setup banner and main navigation (07 5.1) of the page frame."""
    banner = TEXTS["E_SETUP_INCOMPLETE"] if setup_open.get() else ""
    actor = current_actor.get()
    return {"actor": actor, "setup_banner": banner, "nav": main_nav(actor, request.path)}
