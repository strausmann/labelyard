# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A connection that is terminated must never be waited for (SQLAlchemy 2.1 + aiosqlite 0.22).

What goes wrong
---------------
A task that is cancelled while it runs a statement makes SQLAlchemy invalidate the connection and
terminate it: ``AsyncAdapt_terminate.terminate`` awaits a shielded ``_terminate_graceful_close()``
and, when it is cancelled again while it waits, calls ``_terminate_force_close()``, which is
``aiosqlite.Connection.stop()``. ``stop()`` queues "close and end the thread" for the connection's
worker thread. The shielded task is still alive and calls ``aiosqlite.Connection.close()``. That
method ends with ``stop()`` once more and awaits the future this second request returns. When the
worker thread has already taken the first request and ended, nobody ever resolves the second one,
and the task waits forever (the first request alone cannot hang: only the second is lost).

Where it bites: a loop that is closed while such a task is alive waits for it for ever
(``asyncio.run`` and pytest-asyncio's loop teardown both cancel the remaining tasks and wait for
them without a bound). A process that must stop on SIGTERM does not stop.

The fix
-------
"Gracefully" is replaced by "queued": ``_terminate_graceful_close`` hands the close to the worker
thread (``stop()``: it closes the SQLite connection after the work that is already queued, then ends
the thread) and returns at once. Nothing is awaited, so nothing can wait for a thread that is gone.
Only the termination path changes; a pooled connection that is returned or disposed is closed by
``close()`` as before.
"""

from __future__ import annotations

import logging
from typing import Any

_log = logging.getLogger(__name__)

_MARKER = "_labelyard_terminate_without_waiting"


async def terminate_without_waiting(self: Any) -> None:
    """Replacement for ``AsyncAdapt_aiosqlite_connection._terminate_graceful_close``."""
    connection = self._connection  # the aiosqlite.Connection
    if getattr(connection, "_running", True):  # already stopped: the thread is closing it
        self._terminate_force_close()


def install() -> bool:
    """Replace the graceful close of an aiosqlite connection that is terminated, once.

    Returns whether the replacement is in place. A driver without ``Connection.stop`` (aiosqlite
    before 0.22.1) never had the second request, so it is left as it is.
    """
    from sqlalchemy.dialects.sqlite import aiosqlite as dialect

    adapted = dialect.AsyncAdapt_aiosqlite_connection
    if getattr(adapted._terminate_graceful_close, _MARKER, False):
        return True
    import aiosqlite

    if not hasattr(aiosqlite.Connection, "stop"):
        return False
    setattr(terminate_without_waiting, _MARKER, True)
    adapted._terminate_graceful_close = terminate_without_waiting  # type: ignore[method-assign]
    _log.debug("aiosqlite connections are terminated without waiting")
    return True
