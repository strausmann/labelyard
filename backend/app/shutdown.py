# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How the hub ends when it is told to stop (1.9.0 P4, #151).

``docker stop`` sends SIGTERM and kills after ``DOCKER_STOP_GRACE_S``. Uvicorn then waits for every
open connection before it starts the lifespan shutdown, and an event stream is open until it idles
out (``sse_idle_timeout_s``, 300 s): with no bound the hub never reached its own shutdown and was
killed. Two bounds, the first makes the second a safety net:

* **Open event streams end themselves.** ``ShutdownWatch`` chains onto uvicorn's own SIGTERM/SIGINT
  handler; the stream waits on it and ends at once. The browser client reconnects (its stream
  reader treats an ended stream like any dropped one).
* **Uvicorn's ``--timeout-graceful-shutdown``** (``UVICORN_GRACEFUL_S``, set in the Dockerfile and
  guarded by a test) cuts whatever is still open after that many seconds.

Then the lifespan shutdown runs (``ShutdownSteps``): every step has a cap (``STEP_CAPS_S``), a step
that fails or is cut is logged by name, and the later steps run all the same. The caps and
uvicorn's wait add up to clearly less than ``DOCKER_STOP_GRACE_S`` (a test adds them).

What a print that is running at that moment becomes: the queue lets it finish for ``QUEUE_WAIT_S``
(not for its printer timeout, which can be minutes), then cancels it. A tape job is recorded as
``failed_restart`` (outcome unknown, the state the restart recovery writes for the same job after a
crash), a page job stays ``printing`` and the next start settles it as unknown; the sheet cells it
reserved become ``unconfirmed`` and its ASN numbers stay held. Nothing is reported as done or as
"nothing was printed" when that is not known.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
from collections.abc import Awaitable, Callable
from typing import Any

_log = logging.getLogger(__name__)

#: What ``docker stop`` allows before it kills (the default of Docker and Compose).
DOCKER_STOP_GRACE_S = 10.0
#: ``--timeout-graceful-shutdown`` of the Dockerfile: open connections are cut after this long.
UVICORN_GRACEFUL_S = 2

#: The lifespan shutdown, step by step: the longest each may take before it is cut. All of them in
#: a row and uvicorn's wait must stay clearly below ``DOCKER_STOP_GRACE_S``
#: (``tests/unit/test_shutdown_budget.py`` adds them up). The names are the ones in the log and the
#: ones ``app/main.py`` passes to ``steps.run``; a test keeps both lists equal.
STEP_CAPS_S: dict[str, float] = {
    "sheet reservation sweep": 0.3,
    "pending Grocy sheet labels": 0.3,
    "printer runtime": 3.4,
    "cleanup task": 0.3,
    "Paperless connections": 0.3,
    "database engine": 0.3,
    "integration plugins": 0.3,
}
#: Inside "printer runtime": the body (locks, retries, producers, the queue) ...
RUNTIME_BODY_S = 2.5
#: ... and each of the two closes after it (the confirmation state, the page clients).
RUNTIME_CLOSE_S = 0.4
#: How long ``PrintQueue.stop`` lets a print in flight finish (the printer's own timeout is longer
#: and does not matter at a stop): after it the job is cut off and recorded as outcome unknown.
QUEUE_WAIT_S = 1.5
#: After the cut, ``PrintQueue.stop`` gives the cancelled workers this long to end.
STOP_CANCEL_GRACE_S = 0.5

_FOLLOWED = (signal.SIGTERM, signal.SIGINT)


def _is_uvicorn_handler(handler: object) -> bool:
    """True for ``uvicorn.Server.handle_exit`` of a server: the only handler worth chaining."""
    import uvicorn

    return isinstance(getattr(handler, "__self__", None), uvicorn.Server)


class ShutdownWatch:
    """A flag that is set once, when the process is told to stop; streams wait on it.

    Created inside the running loop (the lifespan). ``trigger`` is safe from a signal handler and
    from any thread.
    """

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._event = asyncio.Event()

    @property
    def is_set(self) -> bool:
        return self._event.is_set()

    async def wait(self) -> None:
        await self._event.wait()

    def trigger(self) -> None:
        try:
            self._loop.call_soon_threadsafe(self._event.set)
        except RuntimeError:  # the loop is closed: nobody is left to tell
            _log.debug("shutdown signal after the event loop was closed")

    def follow_uvicorn_signals(self) -> Callable[[], None]:
        """Set the flag when SIGTERM or SIGINT arrives, and pass the signal on to uvicorn.

        Uvicorn installs its handler with ``signal.signal`` (a bound ``Server.handle_exit``) before
        the lifespan starts. Only such a handler is wrapped: under a test run, another server or a
        plain script nothing changes, and nothing piles up when a lifespan is never stopped. Only
        from the main thread (``signal.signal`` raises elsewhere). Returns the function that puts
        the previous handlers back (a handler somebody installed after this one stays).
        """
        if threading.current_thread() is not threading.main_thread():
            return lambda: None
        chained: dict[signal.Signals, tuple[Any, Any]] = {}
        for sig in _FOLLOWED:
            previous: Any = signal.getsignal(sig)
            if not _is_uvicorn_handler(previous):
                continue
            wrapper = self._wrapper(previous)
            signal.signal(sig, wrapper)
            chained[sig] = (wrapper, previous)

        def restore() -> None:
            for sig, (wrapper, previous) in chained.items():
                if signal.getsignal(sig) is wrapper:
                    signal.signal(sig, previous)

        return restore

    def _wrapper(self, previous: Callable[[int, Any], object]) -> Callable[[int, Any], None]:
        def handle(signum: int, frame: object) -> None:
            self.trigger()
            previous(signum, frame)

        return handle


class ShutdownSteps:
    """Runs the steps of the lifespan shutdown, one after the other, none of them for ever.

    A step that fails or runs out of time is logged by name and never keeps the later ones from
    running (``engine.dispose()`` always does). A cancel of the whole shutdown (a second SIGINT)
    ends the step it hits, lets the remaining steps run, and is passed on by ``finish()``.
    """

    def __init__(self) -> None:
        self._cancelled = False

    async def run(
        self, name: str, step: Callable[[], Awaitable[object]], *, cap_s: float | None = None
    ) -> bool:
        """Run ``step()`` for at most ``cap_s`` (default: its ``STEP_CAPS_S`` entry).

        Returns True when it ended in time without an error.
        """
        cap = STEP_CAPS_S[name] if cap_s is None else cap_s
        try:
            async with asyncio.timeout(cap):
                await step()
        except TimeoutError:
            _log.error("Shutdown step '%s' ran out of time after %.1f s and was cut", name, cap)
            return False
        except asyncio.CancelledError:
            self._cancelled = True
            _log.error("Shutdown step '%s' was cancelled; the later steps still run", name)
            return False
        except Exception:
            _log.exception("Shutdown step '%s' failed; the later steps still run", name)
            return False
        return True

    def finish(self) -> None:
        """Pass on a cancel that hit a step (call it after the last step)."""
        if self._cancelled:
            raise asyncio.CancelledError
