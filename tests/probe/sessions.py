"""Extra database sessions for the experiments of V3 (06 13.6, P02 D7).

Each Session owns one thread, so its Django connection and the ContextVar tokens of acting_as
stay in that thread. Waiting happens only through lock_timeout, never through sleep (PR-05).
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from concurrent.futures import Future
from contextlib import ExitStack
from typing import Any

from django.db import connections

from co2platform.platform.access import Actor, acting_as
from co2platform.platform.db_roles import APP_ALIAS, APP_ROLE

TIMEOUT = 30.0
type Job = tuple[Callable[[], Any], Future[Any]]


def login_roles() -> tuple[object, ...]:
    with connections[APP_ALIAS].cursor() as cursor:
        cursor.execute("SELECT current_user, session_user")
        row = cursor.fetchone()
    return tuple(row or ())


class Session:
    def __init__(self) -> None:
        self._jobs: queue.SimpleQueue[Job | None] = queue.SimpleQueue()
        self._stack = ExitStack()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        assert self.run(login_roles) == (APP_ROLE, APP_ROLE)

    def _loop(self) -> None:
        while (job := self._jobs.get()) is not None:
            function, future = job
            try:
                future.set_result(function())
            except BaseException as error:  # noqa: BLE001
                future.set_exception(error)
        connections.close_all()

    def run[T](self, function: Callable[[], T]) -> T:
        future: Future[T] = Future()
        self._jobs.put((function, future))
        return future.result(timeout=TIMEOUT)

    def begin(self, actor: Actor) -> None:
        self.run(lambda: self._stack.enter_context(acting_as(actor)))

    def commit(self) -> None:
        self.run(self._stack.close)

    def rollback(self) -> None:
        def abort() -> None:
            error = RuntimeError("rollback requested by the test")
            self._stack.__exit__(RuntimeError, error, None)

        self.run(abort)

    def close(self) -> None:
        self._jobs.put(None)
        self._thread.join(timeout=TIMEOUT)
