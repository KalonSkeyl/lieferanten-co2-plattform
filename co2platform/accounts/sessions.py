"""Ending the sessions of a user (08 M08-03 (a)) without a session store with a user column
(Q-40, NB-08): the live sessions of django_session are read and the matching ones deleted, in
the transaction of the action. Live sessions are bounded by SESSION_IDLE_TIMEOUT."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.utils import timezone


def end_sessions(user_ids: Collection[uuid.UUID]) -> int:
    """Delete every live session of these users; the number of ended sessions."""
    wanted = {str(user_id) for user_id in user_ids}
    if not wanted:
        return 0
    ended = [
        session.pk
        for session in Session.objects.filter(expire_date__gt=timezone.now())
        if session.get_decoded().get(SESSION_KEY) in wanted
    ]
    Session.objects.filter(pk__in=ended).delete()
    return len(ended)
