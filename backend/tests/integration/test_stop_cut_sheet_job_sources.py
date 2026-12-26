# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A stop that cuts a sheet page job, for every source that fills cells (1.9.0 P4, #151).

The settlement reads a cut-off page job through the state of its row (``failed_restart``) or its
``started`` flag, never by the words ``not_started`` and ``outcome_unknown``. These tests put the
two ends of the new distinction through the real lifespan, queue, runner and outcome handler for the
sources that print on sheets: Grocy, Kept, Snipe-IT and a plain API print.

* cut while the page is drawn: nothing reached the printer, the next start ends the job ``failed``
  with ``not_started``, its cells are free;
* cut while the page is sent: the next start ends it ``failed_restart``, its cells are
  ``unconfirmed`` and nothing is sent a second time.

Every wait is bounded.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from app.models.sheet import SheetCell
from app.services import page_jobs
from app.sheets import type_service as ts
from app.sheets.reservation import ItemMeta, reserve
from httpx import ASGITransport
from sqlalchemy import select
from sqlmodel import col

from tests.helpers.fake_ipp_printer import FakeIppPrinter, HangingTransport
from tests.helpers.page_jobs import PDF, payload
from tests.integration.test_sheet_job_lifecycle import (
    _app,
    _printer,
    _row,
    _until,
)
from tests.unit.sheets.test_reservation import G48, MARGIN, _fields, existing, make_sheet

BOUND_S = 30.0
SOURCES = ["api", "grocy", "kept", "snipeit"]


@pytest.fixture(autouse=True)
def _stub_renderer(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(page_jobs._RENDERERS, "sheet_page", lambda _p: PDF)
    monkeypatch.setitem(page_jobs._HANDLERS, "sheet_page", page_jobs._NOOP)
    yield


def _factory() -> Any:
    import app.db.engine as eng

    return eng.async_session


async def _reserve(source: str, count: int = 4) -> tuple[UUID, str]:
    async with _factory()() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        code = await make_sheet(s, used=17)
        (page,) = await reserve(
            s,
            placements=[existing(code)],
            items=[ItemMeta(source, f"item {i}", f"ref-{i}") for i in range(count)],
            expected=None,
            hw_margins_hmm=None,
            margin=MARGIN,
            required_type_key=None,
            actor="tester",
        )
        return page.job_id, code


async def _cell_states() -> list[str]:
    async with _factory()() as s:
        rows = (
            (await s.execute(select(SheetCell).where(col(SheetCell.cell_no) > 17))).scalars().all()
        )
    return sorted(r.state for r in rows)


def _state_is(job_id: UUID, state: str) -> Any:
    async def _check() -> bool:
        return (await _row(job_id)).state == state

    return _check


@pytest.mark.asyncio
@pytest.mark.parametrize("source", SOURCES)
async def test_a_stop_while_the_page_is_drawn_frees_the_cells_of_every_source(
    source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = await _printer()
    job_id, code = await _reserve(source)
    assert set(await _cell_states()) == {"reserved"}
    drawing, release = threading.Event(), threading.Event()

    def _draw(_payload: object) -> bytes:
        drawing.set()
        release.wait(BOUND_S)
        return PDF

    monkeypatch.setitem(page_jobs._RENDERERS, "sheet_page", _draw)
    fake = FakeIppPrinter(job_script=[9])
    first = _app(fake)
    cm = first.router.lifespan_context(first)
    await cm.__aenter__()
    try:
        await first.state.print_queue.submit_page_job(
            pid,
            payload("sheet_page", sheet_code=code),
            api_key_id=None,
            source_ip=None,
            job_id=job_id,
        )
        assert await asyncio.to_thread(drawing.wait, BOUND_S), "the page was never drawn"
        first.state.shutdown_watch.trigger()
    finally:
        async with asyncio.timeout(BOUND_S):
            await cm.__aexit__(None, None, None)
        release.set()

    row = await _row(job_id)
    assert (row.state, (row.result or {}).get("phase")) == ("printing", "rendering")

    restarted = FakeIppPrinter(job_script=[9])
    second = _app(restarted)
    async with second.router.lifespan_context(second):
        await _until(_state_is(job_id, "failed"))

    row = await _row(job_id)
    assert (row.error or "").startswith("not_started"), row.error
    assert await _cell_states() == [], f"cells of source {source!r} must be free"
    assert "Print-Job" not in [r.operation for r in restarted.received]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", SOURCES)
async def test_a_stop_while_the_page_is_sent_holds_the_cells_of_every_source(source: str) -> None:
    pid = await _printer()
    job_id, code = await _reserve(source)
    fake = FakeIppPrinter(job_script=[9])
    first = _app(fake)
    hanging = HangingTransport(ASGITransport(app=fake), hang_on="Print-Job")
    first.state.ipp_transport_factory = lambda _uri: hanging
    cm = first.router.lifespan_context(first)
    await cm.__aenter__()
    try:
        await first.state.print_queue.submit_page_job(
            pid,
            payload("sheet_page", sheet_code=code),
            api_key_id=None,
            source_ip=None,
            job_id=job_id,
        )
        async with asyncio.timeout(BOUND_S):
            await hanging.reached.wait()
        first.state.shutdown_watch.trigger()
    finally:
        async with asyncio.timeout(BOUND_S):
            await cm.__aexit__(None, None, None)

    row = await _row(job_id)
    assert (row.state, (row.result or {}).get("phase")) == ("printing", "uploading")

    restarted = FakeIppPrinter(job_script=[9])
    second = _app(restarted)
    async with second.router.lifespan_context(second):
        await _until(_state_is(job_id, "failed_restart"))

    assert set(await _cell_states()) == {"unconfirmed"}, (
        f"cells of source {source!r} may be on paper"
    )
    assert "Print-Job" not in [r.operation for r in restarted.received]
