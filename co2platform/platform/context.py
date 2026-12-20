"""Template context of the page frame; reads the ContextVar only, never the database."""

from __future__ import annotations

from django.http import HttpRequest

from co2platform.platform.access import Actor, current_actor


def request_actor(request: HttpRequest) -> dict[str, Actor | None]:
    return {"actor": current_actor.get()}
