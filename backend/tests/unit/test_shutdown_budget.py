# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The hub must end within ``docker stop``'s grace period: the budget as arithmetic (#151).

Docker sends SIGTERM and kills after 10 s. What the hub spends after SIGTERM: uvicorn waits at most
``UVICORN_GRACEFUL_S`` for open connections (the Dockerfile's flag), then the lifespan shutdown runs
its steps, each with its own cap. These tests add the numbers up; the real server is stopped with
an open stream in ``tests/integration/test_sigterm_with_open_stream.py``. No clock decides here, so
a slow CI machine cannot turn them red.
"""

from __future__ import annotations

import re

from app import shutdown

from tests.helpers.hub_process import dockerfile_command

#: What must remain of the 10 s for the process to exit, for the interpreter and for Docker itself.
MARGIN_S = 2.0


def test_the_dockerfile_bounds_the_wait_for_open_connections_to_the_budgeted_seconds() -> None:
    match = re.search(
        r"--timeout-graceful-shutdown\s+(\d+(?:\.\d+)?)(?=\s|$)", dockerfile_command()
    )

    assert match is not None, "the CMD has no --timeout-graceful-shutdown: open streams hold it"
    assert float(match.group(1)) == shutdown.UVICORN_GRACEFUL_S


def test_uvicorns_bound_alone_leaves_room_for_the_lifespan_shutdown() -> None:
    assert shutdown.UVICORN_GRACEFUL_S < shutdown.DOCKER_STOP_GRACE_S - MARGIN_S


def test_the_worst_case_of_all_bounds_together_is_clearly_below_the_docker_grace_period() -> None:
    """Every bound hit in a row: uvicorn's wait, then each step of the lifespan shutdown."""
    worst = shutdown.UVICORN_GRACEFUL_S + sum(shutdown.STEP_CAPS_S.values())

    assert worst <= shutdown.DOCKER_STOP_GRACE_S - MARGIN_S, (
        f"{worst} s of bounds do not leave {MARGIN_S} s of the "
        f"{shutdown.DOCKER_STOP_GRACE_S} s that docker stop allows"
    )


def test_the_awaits_inside_the_runtime_stop_fit_into_its_step() -> None:
    inside = shutdown.RUNTIME_BODY_S + 2 * shutdown.RUNTIME_CLOSE_S

    assert inside <= shutdown.STEP_CAPS_S["printer runtime"]


def test_the_queue_wait_leaves_time_to_record_what_it_cut_off() -> None:
    """The print in flight gets ``QUEUE_WAIT_S``, then the cancel is given ``STOP_CANCEL_GRACE_S``;
    what remains of the runtime's body writes the job's outcome (a SQLite write: milliseconds)."""
    spent = shutdown.QUEUE_WAIT_S + shutdown.STOP_CANCEL_GRACE_S

    assert spent + 0.3 <= shutdown.RUNTIME_BODY_S
