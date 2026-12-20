"""Probe routes of 06 13.6 Nr. 8 for ML-5 and ML-15; mounted only by @pytest.mark.urls."""

from __future__ import annotations

import uuid

from django.contrib.auth import login
from django.db import connections
from django.http import HttpRequest, HttpResponse

from co2platform.accounts.models import Organization, User
from co2platform.platform.access import Actor, acting_as, current_actor
from co2platform.platform.db_roles import APP_ALIAS
from co2platform.platform.errors import Conflict, NotFound
from co2platform.platform.middleware import own_transactions
from tests.probe.helpers import supplier_actor
from tests.probe.models import ProbeRecord


def _actor_for(org_id: uuid.UUID) -> Actor:
    return supplier_actor(Organization.objects.get(pk=org_id))


def current_user(request: HttpRequest) -> HttpResponse:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_user")
        row = cursor.fetchone()
    return HttpResponse(str(row[0]) if row else "", content_type="text/plain")


def conflict(request: HttpRequest, org_id: uuid.UUID) -> HttpResponse:
    with acting_as(_actor_for(org_id)):
        ProbeRecord.objects.create(supplier_org_id=org_id, label="conflict")
    raise Conflict("E_PROBE")


def invalid(request: HttpRequest, org_id: uuid.UUID) -> HttpResponse:
    with acting_as(_actor_for(org_id)):
        ProbeRecord.objects.create(supplier_org_id=org_id, label="invalid")
    return HttpResponse("invalid", status=422)


def nested(request: HttpRequest, org_a: uuid.UUID, org_b: uuid.UUID) -> HttpResponse:
    with acting_as(_actor_for(org_a)):
        ProbeRecord.objects.create(supplier_org_id=org_a, label="outer")
        outer = ProbeRecord.objects.count()
        with acting_as(_actor_for(org_b)):
            inner = ProbeRecord.objects.count()
        after = ProbeRecord.objects.count()
    return HttpResponse(f"outer={outer} inner={inner} after={after}")


def login_then_fail(request: HttpRequest, user_id: uuid.UUID) -> HttpResponse:
    user = User.objects.get(pk=user_id)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    raise RuntimeError("probe: failure after login")


def record(request: HttpRequest, org_id: uuid.UUID, record_id: uuid.UUID) -> HttpResponse:
    with acting_as(_actor_for(org_id)):
        found = ProbeRecord.objects.filter(pk=record_id).exists()
    if not found:
        raise NotFound()
    return HttpResponse("found")


@own_transactions
def own(request: HttpRequest, org_id: uuid.UUID) -> HttpResponse:
    actor = _actor_for(org_id)
    with acting_as(actor):
        ProbeRecord.objects.create(supplier_org_id=org_id, label="t1")
    try:
        with acting_as(actor):
            ProbeRecord.objects.create(supplier_org_id=org_id, label="t2")
            raise Conflict("E_PROBE")
    except Conflict:
        pass
    with acting_as(actor):
        ProbeRecord.objects.create(supplier_org_id=org_id, label="t3")
    return HttpResponse("own")


def context(request: HttpRequest) -> HttpResponse:
    """Actor of the ContextVar and app.org_id of the database outside acting_as (ML-15 c)."""
    actor = current_actor.get()
    if request.GET.get("inside") and actor is not None:
        with acting_as(actor):  # R3-07: the context is set on this connection, then ends
            return _context_answer(actor)
    return _context_answer(actor)


def _context_answer(actor: Actor | None) -> HttpResponse:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_setting('app.org_id', true)")
        row = cursor.fetchone()
    shown = str(actor.org_id) if actor is not None else "-"
    value = (row[0] if row else None) or ""
    return HttpResponse(f"actor={shown} db={value}")
