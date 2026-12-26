# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``aiosqlite.Connection.stop()`` made idempotent (aiosqlite 0.22 + SQLAlchemy 2.1).

Upstream: https://github.com/omnilib/aiosqlite/issues/403 (open pull requests: #404, #399).
Remove this module when one of them is released and the installed aiosqlite has it: the guard test
``tests/db/test_aiosqlite_stop_once.py::test_the_library_still_needs_the_workaround`` fails on the
first version that does not need it, and says so.

What goes wrong
---------------
A task that is cancelled while it runs a statement makes SQLAlchemy invalidate the connection and
terminate it: ``AsyncAdapt_terminate.terminate`` awaits a shielded ``_terminate_graceful_close()``
and, when it is cancelled again while it waits, calls ``_terminate_force_close()``, which is
``aiosqlite.Connection.stop()``. ``stop()`` queues "close and end the thread" for the connection's
worker thread. The shielded task is still alive and calls ``aiosqlite.Connection.close()``. That
method ends with ``stop()`` once more and awaits the future this second request returns. The worker
thread ends at the first stop request, so the second one is never answered, and the task waits for
ever (a first request alone cannot hang: only the second is lost).

Where it bites: a loop that is closed while such a task is alive waits for it for ever
(``asyncio.run`` and pytest-asyncio's loop teardown both cancel the remaining tasks and wait for
them without a bound). A process that must stop on SIGTERM does not stop.

The workaround
--------------
Every pooled aiosqlite connection gets a ``stop()`` that asks the worker thread once: the second
call returns the future of the first. It is installed through the public ``connect`` event of
SQLAlchemy's ``Pool`` class (so every engine of the process gets it, the app's, Alembic's and the
tests' own) and touches only the public ``stop`` of the driver connection. SQLAlchemy's graceful
close stays graceful: ``terminate()`` returns after the rollback and the close, so the write lock
is free when it returns (an earlier version replaced a private SQLAlchemy method and opened a
short lock window).

A library update must not stop the hub from starting: a driver connection without ``stop`` is left
as it is, with one log line, and an ``install()`` that fails returns ``False`` with one log line.

Not covered: a worker thread that finishes after its event loop is closed ends with "Event loop is
closed" on ``threading.excepthook`` (the SQLite connection is closed and the transaction rolled
back before that; it is a traceback, not a loss). It is the library's behaviour, and a stop that is
asked once does not change it. If ``-W error`` is ever switched on for the tests, filter
``PytestUnhandledThreadExceptionWarning`` for that message.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.pool import Pool

_log = logging.getLogger(__name__)

#: Set on the replacement, so a connection that already has it is not wrapped twice.
MARKER = "_labelyard_stop_once"

_degraded_logged = False


def _log_degraded_once(reason: str) -> None:
    global _degraded_logged
    if _degraded_logged:
        return
    _degraded_logged = True
    _log.warning("aiosqlite connections keep the library's stop(): %s", reason)


def _stop_once(dbapi_connection: Any, _connection_record: object) -> None:
    """``connect`` event of the pool: replace ``stop`` of an aiosqlite connection, once.

    Never raises: an exception in a ``connect`` listener would fail every connection.
    """
    try:
        driver = getattr(dbapi_connection, "driver_connection", None)
        if driver is None or type(driver).__module__.split(".")[0] != "aiosqlite":
            return  # another driver, or a sync engine: not ours
        stop = getattr(driver, "stop", None)
        if not callable(stop):
            _log_degraded_once("the driver connection has no stop(); the workaround is off")
            return
        if getattr(stop, MARKER, False):
            return
        asked: list[Any] = []

        def stop_once() -> Any:
            if not asked:
                asked.append(stop())
            return asked[0]

        setattr(stop_once, MARKER, True)
        driver.stop = stop_once
    except Exception as exc:
        _log_degraded_once(f"{type(exc).__name__} while wrapping stop(); the workaround is off")


def _announce() -> None:
    import aiosqlite

    _log.info(
        "aiosqlite %s: Connection.stop() is asked once per connection "
        "(workaround for https://github.com/omnilib/aiosqlite/issues/403)",
        getattr(aiosqlite, "__version__", "?"),
    )


def install() -> bool:
    """Make ``stop()`` idempotent on every connection a pool opens from now on, once.

    Returns whether the workaround is in place; ``False`` (with one warning) when SQLAlchemy's
    event API is not what this code expects. The hub starts either way.
    """
    try:
        if event.contains(Pool, "connect", _stop_once):
            return True
        event.listen(Pool, "connect", _stop_once)
        _announce()
        return True
    except Exception as exc:
        _log.warning(
            "aiosqlite stop() workaround not installed (%s); connections keep the library's stop()",
            type(exc).__name__,
        )
        return False
