# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub must end within ``docker stop``'s grace period: the budget as arithmetic (#151).

Docker sends SIGTERM and kills after 10 s. A print in flight is given until ``SIGTERM +
PRINT_WAIT_AFTER_SIGNAL_S``; everything else (uvicorn's wait for open connections, the steps that
run before the printer runtime) happens inside that window, and only what follows the deadline
adds up: the cancel grace, the outcome writes, the two closes and the steps after the runtime.
These tests add the numbers up and exercise the three pure functions that turn the deadline into
the waits and caps; no clock decides here (the functions take ``now``), so a slow CI machine
cannot turn them red. The real server is stopped with an open stream in
``tests/integration/test_sigterm_with_open_stream.py``.
"""

from __future__ import annotations

import re

import pytest
from app import shutdown

from tests.helpers.hub_process import dockerfile_command

#: What must remain of the 10 s for the interpreter's exit and for Docker itself.
MARGIN_S = 1.5
#: The worst case in a row the operator may be told about.
MAX_WORST_CASE_S = 8.5


def _caps(names: tuple[str, ...]) -> float:
    return sum(shutdown.STEP_CAPS_S[name] for name in names)


def test_the_dockerfile_bounds_the_wait_for_open_connections_to_the_budgeted_seconds() -> None:
    match = re.search(
        r"--timeout-graceful-shutdown\s+(\d+(?:\.\d+)?)(?=\s|$)", dockerfile_command()
    )

    assert match is not None, "the CMD has no --timeout-graceful-shutdown: open streams hold it"
    assert float(match.group(1)) == shutdown.UVICORN_GRACEFUL_S


def test_the_numbers_the_docs_and_the_operator_rely_on() -> None:
    """A print in flight gets 5 s from the signal, the fallback without one is 1.5 s, and the flag
    of uvicorn is the net for other connections only (the streams end themselves, within 1 s)."""
    assert shutdown.PRINT_WAIT_AFTER_SIGNAL_S == 5.0
    assert shutdown.NO_SIGNAL_WAIT_S == 1.5
    assert shutdown.UVICORN_GRACEFUL_S == 1


def test_every_step_is_counted_once_before_or_after_the_runtime() -> None:
    steps = {*shutdown.STEPS_BEFORE_RUNTIME, shutdown.RUNTIME_STEP, *shutdown.STEPS_AFTER_RUNTIME}

    assert steps == set(shutdown.STEP_CAPS_S)
    assert len(shutdown.STEPS_BEFORE_RUNTIME) + 1 + len(shutdown.STEPS_AFTER_RUNTIME) == len(steps)


def test_uvicorn_and_the_steps_before_the_runtime_end_before_the_print_deadline() -> None:
    """They run inside the window the print is given, not on top of it: the runtime step starts
    while at least the queue's floor is left, so the deadline stays what it says."""
    before = shutdown.UVICORN_GRACEFUL_S + _caps(shutdown.STEPS_BEFORE_RUNTIME)

    assert before + shutdown.QUEUE_WAIT_FLOOR_S <= shutdown.PRINT_WAIT_AFTER_SIGNAL_S


def test_the_worst_case_in_a_row_is_at_most_eight_and_a_half_seconds() -> None:
    """The deadline, then the cancel grace, the outcome writes, the two closes, the later steps."""
    worst = (
        shutdown.PRINT_WAIT_AFTER_SIGNAL_S
        + shutdown.STOP_CANCEL_GRACE_S
        + shutdown.OUTCOME_WRITES_S
        + 2 * shutdown.RUNTIME_CLOSE_S
        + _caps(shutdown.STEPS_AFTER_RUNTIME)
    )

    assert worst <= MAX_WORST_CASE_S, f"{worst} s in a row is more than {MAX_WORST_CASE_S} s"
    assert worst <= shutdown.DOCKER_STOP_GRACE_S - MARGIN_S, (
        f"{worst} s do not leave {MARGIN_S} s of the {shutdown.DOCKER_STOP_GRACE_S} s docker allows"
    )
    assert shutdown.worst_case_s() == pytest.approx(worst)


def test_the_runtime_step_cap_of_the_table_holds_its_own_parts() -> None:
    inside = (
        shutdown.PRINT_WAIT_AFTER_SIGNAL_S
        + shutdown.STOP_CANCEL_GRACE_S
        + shutdown.OUTCOME_WRITES_S
        + 2 * shutdown.RUNTIME_CLOSE_S
    )

    assert shutdown.STEP_CAPS_S[shutdown.RUNTIME_STEP] == pytest.approx(inside)


# ----------------------------------------------------------------------------- the deadline


def test_the_deadline_is_the_signal_plus_five_seconds_or_the_fallback_from_now() -> None:
    assert shutdown.print_deadline(signalled_at=100.0, now=102.0) == 105.0
    assert shutdown.print_deadline(signalled_at=None, now=50.0) == 51.5


def test_the_queue_waits_until_the_deadline_but_never_less_than_the_floor() -> None:
    assert shutdown.queue_wait_s(deadline=105.0, now=102.0) == 3.0
    assert shutdown.queue_wait_s(deadline=105.0, now=104.9) == shutdown.QUEUE_WAIT_FLOOR_S
    assert shutdown.queue_wait_s(deadline=105.0, now=200.0) == shutdown.QUEUE_WAIT_FLOOR_S


def test_the_body_of_the_runtime_stop_derives_from_the_same_deadline() -> None:
    """Remaining wait, the cancel grace and the outcome writes; the closes come on top as steps."""
    body = shutdown.runtime_body_cap_s(deadline=105.0, now=102.0)

    assert body == pytest.approx(3.0 + shutdown.STOP_CANCEL_GRACE_S + shutdown.OUTCOME_WRITES_S)
    step = shutdown.runtime_step_cap_s(deadline=105.0, now=102.0)
    assert step == pytest.approx(body + 2 * shutdown.RUNTIME_CLOSE_S)


def test_the_substeps_of_the_body_are_bounded_by_the_wirings_and_by_one_second() -> None:
    """Ending the deferred jobs is 0.5 s per printer, so six printers could use 3 s of a body that
    has a few: the sub-steps before the queue stop share one bound (review of the join, M-4)."""
    far = shutdown.print_deadline(signalled_at=0.0, now=0.0)  # all of the wait is left

    assert shutdown.runtime_substeps_cap_s(1, far, 0.0) == shutdown.DEFERRED_CANCEL_S
    assert shutdown.runtime_substeps_cap_s(2, far, 0.0) == shutdown.SUBSTEPS_MAX_S
    assert shutdown.runtime_substeps_cap_s(9, far, 0.0) == shutdown.SUBSTEPS_MAX_S
    assert shutdown.runtime_substeps_cap_s(0, far, 0.0) == shutdown.DEFERRED_CANCEL_S  # no wiring


@pytest.mark.parametrize("left", [0.0, 0.3, 0.5, 0.9, 1.4, 2.0, 5.0])
def test_the_substeps_never_take_what_the_queue_stop_needs_from_the_body(left: float) -> None:
    """Whatever is left of the print's wait when the runtime stop starts, the sub-steps leave the
    body the floor of the queue's wait, the cancel grace and the outcome writes: the queue stop is
    not cut inside itself (workers cancelled, outcomes written) by a body that was spent."""
    now = 0.0
    deadline = now + left
    body = shutdown.runtime_body_cap_s(deadline, now)

    substeps = shutdown.runtime_substeps_cap_s(9, deadline, now)

    needed = shutdown.QUEUE_WAIT_FLOOR_S + shutdown.STOP_CANCEL_GRACE_S + shutdown.OUTCOME_WRITES_S
    assert substeps >= 0.0
    assert substeps + needed <= body + 1e-9


def test_the_substeps_fit_the_window_the_print_is_given() -> None:
    """They run inside it, on top of uvicorn's wait and the steps before the runtime."""
    before = shutdown.UVICORN_GRACEFUL_S + _caps(shutdown.STEPS_BEFORE_RUNTIME)

    assert (
        before + shutdown.SUBSTEPS_MAX_S + shutdown.QUEUE_WAIT_FLOOR_S
        <= shutdown.PRINT_WAIT_AFTER_SIGNAL_S
    )


def test_a_late_start_of_the_runtime_step_does_not_exceed_the_table() -> None:
    step = shutdown.runtime_step_cap_s(deadline=105.0, now=0.0)  # absurdly early: 105 s left

    assert step == shutdown.STEP_CAPS_S[shutdown.RUNTIME_STEP]


def test_without_a_signal_the_whole_stop_is_shorter_than_with_one() -> None:
    now = 10.0
    quiet = shutdown.runtime_step_cap_s(shutdown.print_deadline(None, now), now)
    signalled = shutdown.runtime_step_cap_s(shutdown.print_deadline(now, now), now)

    assert quiet < signalled
