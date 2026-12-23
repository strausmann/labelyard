# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""From the stop signal on, a print is answered 503 ``hub_stopping`` and leaves no row (#151).

The real app and lifespan of the known-errors guardrail (one mock tape printer, a real queue).
``PrintQueue.begin_drain`` is what the stop signal calls. Three things are shown for the routes that
write a ``queued`` row before the queue is asked (the print, the deferred Grocy label, the batch,
a retry):

* the answer is 503 with the registered code ``hub_stopping`` and a ``Retry-After``;
* **no row is left behind**: a ``queued`` row would print after the restart although the caller
  was told to try again (and print twice when it did);
* a refusal that comes between writing the row and the queue is withdrawn (the row is cancelled).

A deferred job that was whole when the stop came is not failed: it stays ``queued`` and prints
after the restart.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

import pytest
from app.models.job import Job
from app.services.errors import HubStoppingError
from app.services.print_queue import PrintQueue
from sqlalchemy import select
from sqlmodel import col

from tests.integration.api.test_known_print_errors_guardrail import (
    _LABEL,
    PRINT_KEY,
    Hub,
    hub,  # noqa: F401 - the fixture
)

pytestmark = pytest.mark.asyncio
_log = logging.getLogger(__name__)

GROCY_LABEL = {"product": "Oat milk", "grocycode": "grcy:p:12"}


async def _states() -> dict[UUID, str]:
    import app.db.engine as eng

    async with eng.async_session() as s:
        rows = (await s.execute(select(col(Job.id), col(Job.state)))).all()
    return {row.id: row.state for row in rows}


def _drain(hub: Hub) -> None:  # noqa: F811
    hub.app.state.print_queue.begin_drain()


def _assert_hub_stopping(resp: Any, *, shape: str) -> None:
    assert resp.status_code == 503, resp.text
    assert resp.headers["Retry-After"].isdigit(), resp.headers
    body = resp.json()
    code = {
        "envelope": lambda: body["error_code"],
        "wrapped": lambda: body["detail"]["error_code"],
        "problem": lambda: body["type"],
    }[shape]()
    assert code == ("hub-stopping" if shape == "problem" else "hub_stopping"), resp.text
    assert "try again" in resp.text.lower()


async def test_a_print_is_refused_with_503_and_leaves_no_row(hub: Hub) -> None:  # noqa: F811
    before = await _states()
    _drain(hub)

    resp = await hub.client.post("/api/v1/print", json=_LABEL)

    _assert_hub_stopping(resp, shape="envelope")
    assert await _states() == before


async def test_a_batch_is_refused_with_503_and_leaves_no_row(hub: Hub) -> None:  # noqa: F811
    before = await _states()
    _drain(hub)

    resp = await hub.client.post("/api/v1/print/tape-a/batch", json={"items": [_LABEL]})

    _assert_hub_stopping(resp, shape="wrapped")
    assert await _states() == before


async def test_a_deferred_grocy_label_is_refused_with_503_and_leaves_no_row(
    hub: Hub,  # noqa: F811
) -> None:
    """The label webhook answers 202 before it prints: the stop must be answered at the door, or
    the row it stores would print after the restart for a sender that was told to retry."""
    before = await _states()
    _drain(hub)

    resp = await hub.client.post(
        "/api/v1/webhook/grocy/label", json=GROCY_LABEL, headers={"X-Label-Hub-Key": PRINT_KEY}
    )

    _assert_hub_stopping(resp, shape="problem")
    assert await _states() == before


async def test_a_retry_is_refused_with_503_before_it_writes_its_row(hub: Hub) -> None:  # noqa: F811
    before = await _states()
    _drain(hub)

    resp = await hub.client.post(f"/api/v1/jobs/{hub.job_id}/retry")

    _assert_hub_stopping(resp, shape="problem")
    assert await _states() == before


async def test_a_refusal_after_the_row_was_stored_withdraws_the_row(
    hub: Hub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stop came between the row and the queue (a race of milliseconds): the row is cancelled,
    not left ``queued`` for the restart to print."""
    before = await _states()

    async def _refuse(self: PrintQueue, *_a: Any, **_k: Any) -> None:
        raise HubStoppingError

    monkeypatch.setattr(PrintQueue, "submit_with_id", _refuse)

    resp = await hub.client.post("/api/v1/print", json=_LABEL)

    _assert_hub_stopping(resp, shape="envelope")
    added = {k: v for k, v in (await _states()).items() if k not in before}
    assert set(added.values()) == {"cancelled"}, added


async def test_a_print_in_flight_is_waited_for_until_five_seconds_after_the_signal(
    hub: Hub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real queue and runtime, a printer that never finishes. The clock is the real one (the
    deadline is a duration, there is no way to see it without waiting): the stop may not end
    before the deadline, and must end inside what ``docker stop`` allows; the job it cut off is
    the unknown one (the printer call was entered), and a second job that waited is untouched."""
    from app.printer_backends.mock_backend import MockPrinterBackend

    entered = asyncio.Event()

    async def _never(self: Any, *_a: Any, **_k: Any) -> None:
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(MockPrinterBackend, "print_image", _never)
    first = await hub.client.post("/api/v1/print", json=_LABEL)
    second = await hub.client.post("/api/v1/print", json=_LABEL)
    assert (first.status_code, second.status_code) == (202, 202), (first.text, second.text)
    await asyncio.wait_for(entered.wait(), 30.0)

    watch = hub.app.state.shutdown_watch
    watch.trigger()  # what the signal does (the lifespan wired it to the drain)
    await asyncio.wait_for(watch.wait(), 30.0)
    await hub.app.state.printer_runtime.stop()
    from app import shutdown

    elapsed = shutdown.monotonic() - watch.signalled_at
    _log.info("print in flight: the stop ended %.2f s after the signal", elapsed)

    assert elapsed >= shutdown.PRINT_WAIT_AFTER_SIGNAL_S - 0.1, f"cut off after {elapsed:.2f} s"
    assert elapsed <= shutdown.DOCKER_STOP_GRACE_S - 1.5, f"{elapsed:.2f} s after the signal"
    states = {j: s for j, s in (await _states()).items() if j != hub.job_id}
    assert sorted(states.values()) == ["failed_restart", "queued"], states


async def test_a_whole_deferred_job_stays_queued_when_the_stop_comes_before_the_hand_off(
    hub: Hub,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Accepted (202), completed, then the queue refuses: never sent, so not a failure either: the
    row is ``queued`` and the queue's recovery prints it after the restart."""
    before = await _states()

    async def _refuse(self: PrintQueue, *_a: Any, **_k: Any) -> None:
        raise HubStoppingError

    monkeypatch.setattr(PrintQueue, "submit_with_id", _refuse)

    resp = await hub.client.post(
        "/api/v1/webhook/grocy/label", json=GROCY_LABEL, headers={"X-Label-Hub-Key": PRINT_KEY}
    )
    assert resp.status_code == 202, resp.text
    service = hub.app.state.printer_runtime.print_service_for(hub.printer_id)
    async with asyncio.timeout(30.0):
        await asyncio.gather(*list(service._deferred), return_exceptions=True)

    added = {k: v for k, v in (await _states()).items() if k not in before}
    assert set(added.values()) == {"queued"}, added
