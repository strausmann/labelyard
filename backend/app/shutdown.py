# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How the hub ends when it is told to stop (1.9.0 P4, #151).

``docker stop`` sends SIGTERM and kills after ``DOCKER_STOP_GRACE_S``. Uvicorn then waits for every
open connection before it starts the lifespan shutdown, and an event stream is open until it idles
out (``sse_idle_timeout_s``, 300 s): with no bound the hub never reached its own shutdown and was
killed. Three things happen from the moment of the signal:

* **No new print starts.** ``ShutdownWatch`` chains onto uvicorn's own SIGTERM/SIGINT handler and,
  on the loop, calls what was registered with ``on_signal``: the lifespan registers
  ``PrintQueue.begin_drain``. From then on every way into the queue refuses (HTTP 503
  ``hub_stopping``) and a worker takes nothing more from its queue; what waits stays ``queued``
  and prints after the restart.
* **Open event streams end themselves** (the browser reconnects, its stream reader treats an ended
  stream like any dropped one).
* **Uvicorn's ``--timeout-graceful-shutdown``** (``UVICORN_GRACEFUL_S``, set in the Dockerfile and
  guarded by a test) cuts whatever is still open after that many seconds: a net for connections
  other than the streams.

A print that is running is given until ``PRINT_WAIT_AFTER_SIGNAL_S`` after the signal (without a
signal, e.g. in a test, ``NO_SIGNAL_WAIT_S`` from the start of the stop), then it is cut off: a tape
job whose data may have reached the printer is recorded as ``failed_restart`` (outcome unknown, the
state the restart recovery writes for the same job after a crash), one that surely never reached it
ends ``failed``/``not_started``; a page job stays ``printing`` and the next start settles it. Sheet
cells and ASN numbers follow the job: freed when it surely never left, held (``unconfirmed``) when
it may have printed.

**A page job gets that wait only while its document is being uploaded** (``PrintQueue.stop``,
``PageJobRunner.upload_in_flight``): it is cut when the document is out, or at the deadline. The
other phases are cut at once: a page that is being drawn left nothing at the printer (freed at the
next start), and one the printer holds is tracked again by its id at the next start.

Everything else happens inside that window or after it. The lifespan shutdown (``ShutdownSteps``)
runs every step with a cap (``STEP_CAPS_S``); a step that fails or is cut is logged by name and the
later steps run all the same. The deadline, the caps and uvicorn's wait are one table: the numbers
below, added up by ``worst_case_s`` and by ``tests/unit/test_shutdown_budget.py``, stay clearly
below ``DOCKER_STOP_GRACE_S``.

A second SIGTERM or SIGINT makes uvicorn exit without the lifespan shutdown (``force_exit``): no
step runs, a print in flight stays ``printing`` and is settled as unknown at the next start.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any

_log = logging.getLogger(__name__)


def monotonic() -> float:
    """The clock of the deadline (a function, so a test sets the time without sleeping)."""
    return time.monotonic()


#: What ``docker stop`` allows before it kills (the default of Docker and Compose).
DOCKER_STOP_GRACE_S = 10.0
#: ``--timeout-graceful-shutdown`` of the Dockerfile: open connections other than the event
#: streams (which end themselves in well under a second) are cut after this long.
UVICORN_GRACEFUL_S = 1
#: A print in flight is given this long from the moment of the signal; then it is cut off.
PRINT_WAIT_AFTER_SIGNAL_S = 5.0
#: Without a signal (a test, a stop that was not started by one) the wait is this long from the
#: start of the stop.
NO_SIGNAL_WAIT_S = 1.5
#: The queue never waits less than this, however late its stop starts.
QUEUE_WAIT_FLOOR_S = 0.5
#: After the cut, ``PrintQueue.stop`` gives the cancelled workers this long to end.
STOP_CANCEL_GRACE_S = 0.5
#: What remains of the runtime's body for the writes of the cut-off jobs' outcomes (SQLite).
OUTCOME_WRITES_S = 0.3
#: Each of the two closes after the body (the confirmation state, the page clients).
RUNTIME_CLOSE_S = 0.4
#: The end of the deferred completions (one statement) inside the runtime's body.
DEFERRED_CANCEL_S = 0.5
#: Everything the runtime's body does before the queue stop together (waiting for a running
#: attach, cancelling retries, ending each printer's deferred jobs, stopping the producers): one
#: bound, so that six printers whose deferred end runs out (0.5 s each) cannot use up the body.
SUBSTEPS_MAX_S = 1.0

_SMALL_STEP_S = 0.3
RUNTIME_STEP = "printer runtime"
#: The steps that run before the printer runtime: inside the window the print is given.
STEPS_BEFORE_RUNTIME = ("sheet reservation sweep", "pending Grocy sheet labels")
#: The steps after it: on top of the deadline.
STEPS_AFTER_RUNTIME = (
    "cleanup task",
    "Paperless connections",
    "database engine",
    "integration plugins",
)
_RUNTIME_WORST_S = (
    PRINT_WAIT_AFTER_SIGNAL_S + STOP_CANCEL_GRACE_S + OUTCOME_WRITES_S + 2 * RUNTIME_CLOSE_S
)

#: The lifespan shutdown, step by step: the longest each may take before it is cut. The names are
#: the ones in the log and the ones ``app/main.py`` passes to ``steps.run`` (a test keeps both
#: lists equal and in order). The printer runtime's cap here is its worst case; the lifespan passes
#: the one that follows the deadline (``runtime_step_cap_s``).
STEP_CAPS_S: dict[str, float] = {
    **dict.fromkeys(STEPS_BEFORE_RUNTIME, _SMALL_STEP_S),
    RUNTIME_STEP: _RUNTIME_WORST_S,
    **dict.fromkeys(STEPS_AFTER_RUNTIME, _SMALL_STEP_S),
}


def print_deadline(signalled_at: float | None, now: float) -> float:
    """The moment a print in flight is cut off: from the signal, or from now without one."""
    if signalled_at is None:
        return now + NO_SIGNAL_WAIT_S
    return signalled_at + PRINT_WAIT_AFTER_SIGNAL_S


def queue_wait_s(deadline: float, now: float) -> float:
    """How long ``PrintQueue.stop`` waits for a print in flight (never less than the floor)."""
    return max(QUEUE_WAIT_FLOOR_S, deadline - now)


def runtime_body_cap_s(deadline: float, now: float) -> float:
    """The whole body of ``PrinterRuntime.stop``: the wait, the cancel grace, the outcome writes."""
    return queue_wait_s(deadline, now) + STOP_CANCEL_GRACE_S + OUTCOME_WRITES_S


def runtime_substeps_cap_s(wirings: int, deadline: float, now: float) -> float:
    """The one bound of what the runtime's body does before the queue stop.

    At most what the wirings need (a deferred end of ``DEFERRED_CANCEL_S`` each) and at most
    ``SUBSTEPS_MAX_S``, and never more than the body has left once the queue stop's floor, the
    cancel grace and the outcome writes are kept (``queue_wait_s`` is recomputed when the queue
    stop starts, the body's cap is fixed at its start: without this the sub-steps could spend the
    queue's wait and the body would be cut inside the queue stop)."""
    spare = (
        runtime_body_cap_s(deadline, now)
        - QUEUE_WAIT_FLOOR_S
        - STOP_CANCEL_GRACE_S
        - OUTCOME_WRITES_S
    )
    return max(0.0, min(DEFERRED_CANCEL_S * max(wirings, 1), SUBSTEPS_MAX_S, spare))


def runtime_step_cap_s(deadline: float, now: float) -> float:
    """The cap of the "printer runtime" step: the body and its two closes, at most the table's."""
    return min(STEP_CAPS_S[RUNTIME_STEP], runtime_body_cap_s(deadline, now) + 2 * RUNTIME_CLOSE_S)


def worst_case_s() -> float:
    """Every bound hit in a row, counted from the signal.

    Uvicorn's wait and the steps before the runtime end inside the window the print is given (a
    test checks that); the deadline is the one number that adds, then what follows it.
    """
    return _RUNTIME_WORST_S + sum(STEP_CAPS_S[name] for name in STEPS_AFTER_RUNTIME)


_FOLLOWED = (signal.SIGTERM, signal.SIGINT)


def _is_uvicorn_handler(handler: object) -> bool:
    """True for ``uvicorn.Server.handle_exit`` of a server: the only handler worth chaining."""
    import uvicorn

    return isinstance(getattr(handler, "__self__", None), uvicorn.Server)


class ShutdownWatch:
    """A flag that is set once, when the process is told to stop; streams wait on it.

    Created inside the running loop (the lifespan). ``trigger`` is safe from a signal handler and
    from any thread. ``signalled_at`` is the moment of the first signal (the anchor of the print's
    deadline); ``on_signal`` registers what the loop calls at that moment (the drain gate).
    """

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._event = asyncio.Event()
        self._signalled_at: float | None = None
        self._callbacks: list[tuple[Callable[[], object], str | None]] = []
        self._fired = False

    @property
    def is_set(self) -> bool:
        return self._event.is_set()

    @property
    def signalled_at(self) -> float | None:
        """``monotonic()`` at the first signal, ``None`` before it."""
        return self._signalled_at

    async def wait(self) -> None:
        await self._event.wait()

    def on_signal(self, callback: Callable[[], object], *, if_it_fails: str | None = None) -> None:
        """Call ``callback`` on the loop when the signal arrives (at once if it already has).

        ``if_it_fails`` says what a failure of this callback means; it is part of the error line
        (the drain gate: "no print is refused from now on"), so that the one line that is left
        names the consequence and not only the function."""
        if self._fired:
            self._call(callback, if_it_fails)
        else:
            self._callbacks.append((callback, if_it_fails))

    def trigger(self) -> None:
        if self._signalled_at is None:
            # Taken here, in the handler: a busy loop must not give the print more time.
            self._signalled_at = monotonic()
        try:
            self._loop.call_soon_threadsafe(self._fire)
        except RuntimeError:  # the loop is closed: nobody is left to tell
            _log.debug("shutdown signal after the event loop was closed")

    def _fire(self) -> None:
        if self._fired:
            return
        self._fired = True
        for callback, if_it_fails in self._callbacks:  # the gate first, then the streams end
            self._call(callback, if_it_fails)
        self._event.set()

    @staticmethod
    def _call(callback: Callable[[], object], if_it_fails: str | None = None) -> None:
        try:
            callback()
        except Exception:
            _log.exception(
                "A shutdown callback (%s) failed; the stop goes on%s",
                getattr(callback, "__qualname__", repr(callback)),
                "" if if_it_fails is None else f": {if_it_fails}",
            )

    def follow_uvicorn_signals(self) -> Callable[[], None]:
        """Set the flag when SIGTERM or SIGINT arrives, and pass the signal on to uvicorn.

        Uvicorn installs its handler with ``signal.signal`` (a bound ``Server.handle_exit``) before
        the lifespan starts. Only such a handler is wrapped: under a test run, another server or a
        plain script nothing changes, and nothing piles up when a lifespan is never stopped. Only
        from the main thread (``signal.signal`` raises elsewhere). Never raises: a handler that
        cannot be wrapped is logged, and when none was found one line says what that means. Returns
        the function that puts the previous handlers back (a handler somebody installed after this
        one stays).
        """
        if threading.current_thread() is not threading.main_thread():
            return lambda: None
        chained: dict[signal.Signals, tuple[Any, Any]] = {}
        found = 0
        for sig in _FOLLOWED:
            previous: Any = signal.getsignal(sig)
            if not _is_uvicorn_handler(previous):
                continue
            found += 1
            wrapper = self._wrapper(previous)
            try:
                signal.signal(sig, wrapper)
            except (OSError, ValueError) as exc:
                _log.warning(
                    "Could not follow %s (%s): no print is stopped and no stream ends by it",
                    sig.name,
                    type(exc).__name__,
                )
                continue
            chained[sig] = (wrapper, previous)
        if found == 0:
            _log.warning(
                "No uvicorn signal handler found: a stop does not end the event streams or refuse "
                "new prints on its own; open connections end only by uvicorn's "
                "--timeout-graceful-shutdown"
            )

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
        scope = asyncio.timeout(cap)
        try:
            async with scope:
                await step()
        except TimeoutError:
            if scope.expired():
                _log.error("Shutdown step '%s' ran out of time after %.1f s and was cut", name, cap)
            else:  # the step's own timeout (a pool, a socket): a failure, with its traceback
                _log.exception("Shutdown step '%s' failed; the later steps still run", name)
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
