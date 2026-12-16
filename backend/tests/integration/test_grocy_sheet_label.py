# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Grocy labels onto the sheets of a page printer (#281, R-281-13 to R-281-17).

The real app and lifespan run against a temp database with one IPP page printer in front of
``FakeIppPrinter`` and one tape printer behind a recording ``MockPrinterBackend``. The battery
type is mapped to the page printer and the sheet type ``acme-t1`` (4 x 12 cells). Every wait
is bounded; cells are polled in the database (C15: the job state alone says nothing about them).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
import pytest
from app.models.job import Job
from app.models.printer import Printer
from app.models.sheet import Sheet, SheetCell
from app.printer_backends.mock_backend import MockPrinterBackend
from app.schemas.grocy_label import GROCY_LABEL_BUDGET_S
from app.services.print_queue import PrintQueue
from app.sheets import print_service as sheet_print_service
from app.sheets import type_service as ts
from app.sheets.geometry import Geometry
from app.sheets.grocy_sheet import GrocySheetLabels
from app.sheets.reservation import ItemMeta, PlacementRequest
from app.sheets.reservation import reserve as reservation_reserve
from sqlalchemy import select
from sqlmodel import col

from tests.helpers.kept_rig import (
    BATTERY,
    MAPPING,
    PRODUCT,
    TYPE,
    URL,
    AnswerClock,
    Rig,
    _cells,
    _code,
    _grocy_cells,
    _job,
    _job_count,
    _page_polls_at_once,
    _seed_base,
    _settled,
    _sheet_codes,
    _sheet_row,
    _tape_backend,
    _used,
    running,
)
from tests.helpers.kept_rig import PAGE_WAIT_S as WAIT_S
from tests.helpers.kept_rig import page_ends as _ends
from tests.helpers.kept_rig import page_until as _until
from tests.integration.api.test_sheet_print_api import _sheet
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio

# The rig moved to tests/helpers/kept_rig.py (#489); other suites import these names from here.
__all__ = [
    "BATTERY",
    "MAPPING",
    "PRODUCT",
    "TYPE",
    "URL",
    "WAIT_S",
    "AnswerClock",
    "Rig",
    "_cells",
    "_code",
    "_ends",
    "_grocy_cells",
    "_job",
    "_job_count",
    "_page_polls_at_once",
    "_seed_base",
    "_settled",
    "_sheet_codes",
    "_sheet_row",
    "_tape_backend",
    "_until",
    "_used",
    "running",
]


class _Gate:
    """Holds ``PrintQueue.submit_stored_page_job`` until released (the hand-off)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.before: Callable[[UUID], Awaitable[None]] | None = None
        self.passed = 0  # hand-offs that went on after the release
        original = PrintQueue.submit_stored_page_job
        gate = self

        async def held(queue: PrintQueue, printer_id: UUID, payload: Any, **kw: Any) -> UUID:
            gate.entered.set()
            if gate.before is not None:
                await gate.before(kw["job_id"])
            await gate.release.wait()
            gate.passed += 1
            return await original(queue, printer_id, payload, **kw)

        monkeypatch.setattr(PrintQueue, "submit_stored_page_job", held)

    async def wait_entered(self) -> None:
        async with asyncio.timeout(WAIT_S):
            await self.entered.wait()


# ---------------------------------------------------------------------------- printing


async def test_battery_label_goes_to_the_started_sheet(_tape_backend: MockPrinterBackend) -> None:
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        await _until(lambda: _used(code, 6))
        row = await _ends(job_id, "done")
    (cell,) = [c for code_, c in await _cells() if c.source == "grocy"]
    assert (cell.cell_no, cell.state, cell.ref, cell.job_id) == (6, "used", "grcy:b:4", row.id)
    (item,) = row.payload["detail"]["cells"]
    assert item["cell"] == 6
    assert item["label_data"]["source_app"] == "grocy"
    assert item["label_data"]["qr_payload"] == "grcy:b:4"
    assert row.printer_id == rig.page_id
    assert rig.print_jobs() == 1
    assert rig.tape.printed_images == []


async def test_full_sheet_opens_a_new_sheet(_tape_backend: MockPrinterBackend) -> None:
    seeded = await _seed_base()
    full = await _sheet(used=48)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(1))
    codes = await _sheet_codes()
    (new,) = [c for c in codes if c != full]
    assert await _grocy_cells() == [(new, 1, "used")]
    assert (await _sheet_row(new)).id_placement == "margin"


async def test_grocy_new_sheet_follows_type_placement(_tape_backend: MockPrinterBackend) -> None:
    """#350, R-350-9: a sheet a Grocy label starts follows its type (3490 resolves to the back
    side), so its front carries no sheet ID."""
    seeded = await _seed_base()
    settings = {"integrations.grocy.label.battery.sheet_type": "avery-zweckform-3490"}
    async with running(_tape_backend, settings, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        row = await _ends(resp.json()["job_id"], "done")
    (code,) = await _sheet_codes()
    assert (await _sheet_row(code)).id_placement == "back_side"
    assert row.payload["detail"]["margin_id"] is None


async def test_response_does_not_wait_for_the_reservation(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = await _seed_base()
    code = await _sheet(used=5)
    original = reservation_reserve
    delay_s = 3.0

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(delay_s)
        return await original(*args, **kwargs)

    monkeypatch.setattr(sheet_print_service, "reserve", slow)
    async with running(_tape_backend, seeded=seeded) as rig:
        started = time.monotonic()
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        # The answer is complete when the app sends its last byte (see AnswerClock). A route that
        # waited for the 3 s reservation sends it after the delay and fails here.
        (answered_at,) = rig.clock.answered_at
        assert answered_at - started < GROCY_LABEL_BUDGET_S, answered_at - started
        # The proof: when the answer is there, the delayed reservation has not happened yet.
        assert [c for c in await _grocy_cells() if c[:2] == (code, 6)] == []

        async def taken() -> bool:
            # A fast mock printer can move the cell from reserved to used between two polls; either
            # state shows the reservation ran after the answer.
            cells = await _grocy_cells()
            return (code, 6, "reserved") in cells or (code, 6, "used") in cells

        await _until(taken, timeout=WAIT_S + delay_s)
        await _until(lambda: _used(code, 6))


async def test_response_does_not_wait_for_the_call_log_write(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The middleware records the call after the answer (P3 spec 9.3): a slow write (insert plus
    prune under the write lock) must not delay what Grocy waits for. ``client.post`` itself does
    wait for it (``ASGITransport`` returns after the whole call), so the answer's own time is
    compared with the end of the call."""
    from app.api import webhook_call_log

    seeded = await _seed_base()
    original = webhook_call_log.write_call_row
    delay_s = 3.0

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(delay_s)
        return await original(*args, **kwargs)

    monkeypatch.setattr(webhook_call_log, "write_call_row", slow)
    async with running(_tape_backend, seeded=seeded) as rig:
        started = time.monotonic()
        resp = await rig.post()
        finished = time.monotonic()
        assert resp.status_code == 202, resp.text
        (answered_at,) = rig.clock.answered_at
        assert answered_at - started < GROCY_LABEL_BUDGET_S, answered_at - started
        # The delayed write ran inside the call, after the answer: the proof the delay was hit.
        assert finished - answered_at >= delay_s * 0.9, finished - answered_at


async def test_two_labels_at_once_take_different_cells(
    _tape_backend: MockPrinterBackend, production_engine
) -> None:
    seeded = await _seed_base()
    old = await _sheet(used=47)
    async with running(_tape_backend, seeded=seeded) as rig:
        first, second = await asyncio.gather(rig.post(), rig.post())
        assert (first.status_code, second.status_code) == (202, 202)
        for resp in (first, second):
            await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(2))
    (new,) = [c for c in await _sheet_codes() if c != old]
    assert sorted(await _grocy_cells()) == sorted([(old, 48, "used"), (new, 1, "used")])


async def test_two_labels_without_a_sheet_open_one_sheet(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch, production_engine
) -> None:
    """Without the per-type lock both tasks meet at the barrier, both choose a new sheet and two
    sheets open. With it, the first times out, reserves and leaves; the second then chooses the
    first one's sheet."""
    barrier = asyncio.Barrier(2)

    async def meet(_self: GrocySheetLabels, _code: str | None) -> None:
        with suppress(TimeoutError, asyncio.BrokenBarrierError):
            await asyncio.wait_for(barrier.wait(), 0.5)

    monkeypatch.setattr(GrocySheetLabels, "_after_choice", meet)
    async with running(_tape_backend) as rig:
        first, second = await asyncio.gather(rig.post(), rig.post())
        for resp in (first, second):
            assert resp.status_code == 202, resp.text
            await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(2))
    (only,) = await _sheet_codes()
    assert sorted(await _grocy_cells()) == [(only, 1, "used"), (only, 2, "used")]


async def test_sheet_filled_meanwhile_retries_once(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.sheets.planner import MarginContext
    from app.sheets.reservation import reserve

    seeded = await _seed_base()
    old = await _sheet(used=40)
    seen: list[str | None] = []

    async def fill(_self: GrocySheetLabels, code: str | None) -> None:
        seen.append(code)
        if code is None:
            return
        # A direct reservation of the rest (never a second Grocy label: it would wait on the
        # per-type lock).
        from app.page_render.transform import Deviation

        async with _factory()() as s:
            await reserve(
                s,
                placements=[PlacementRequest(sheet_code=code, new_sheet=None)],
                items=[ItemMeta("api", f"other {i}", None) for i in range(8)],
                expected=None,
                hw_margins_hmm=None,
                margin=MarginContext(Deviation(), lambda c: c, 600, None),
                required_type_key=None,
                actor="t",
            )

    monkeypatch.setattr(GrocySheetLabels, "_after_choice", fill)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(1))
    assert seen == [old, None]
    (new,) = [c for c in await _sheet_codes() if c != old]
    assert await _grocy_cells() == [(new, 1, "used")]


# ---------------------------------------------------------------------------- refusals


@pytest.mark.parametrize("sheet_type", ["", "no-such-type", "archived"])
async def test_unusable_sheet_type_503(_tape_backend: MockPrinterBackend, sheet_type: str) -> None:
    """``test_empty_sheet_type_503``, ``test_unknown_sheet_type_503``,
    ``test_archived_sheet_type_503`` of the plan, one parametrised test."""
    seeded = await _seed_base()
    key = sheet_type
    if sheet_type == "archived":
        key = TYPE
        async with _factory()() as s:
            await ts.archive_type(s, TYPE, actor="t")
    async with running(
        _tape_backend, {"integrations.grocy.label.battery.sheet_type": key}, seeded=seeded
    ) as rig:
        before = await _job_count()
        resp = await rig.post()
        assert resp.status_code == 503, resp.text
        assert _code(resp) == "grocy_label_sheet_type_unavailable"
        assert TYPE not in resp.text and "page-1" not in resp.text
        assert await _job_count() == before


async def test_disabled_page_printer_503_printer_unavailable(
    _tape_backend: MockPrinterBackend,
) -> None:
    seeded = await _seed_base()
    async with _factory()() as s:
        printer = await s.get(Printer, seeded[0])
        assert printer is not None
        printer.enabled = False
        await s.commit()
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 503, resp.text
        assert _code(resp) == "grocy_label_printer_unavailable"


async def test_page_target_403_before_sheet_type_check(_tape_backend: MockPrinterBackend) -> None:
    async with running(
        _tape_backend, {"integrations.grocy.label.battery.sheet_type": "no-such-type"}
    ) as rig:
        resp = await rig.post(token=rig.restricted)
        assert resp.status_code == 403, resp.text
        assert _code(resp) == "printer_not_allowed"


async def test_unparseable_json_on_page_target_is_202_with_failed_job(
    _tape_backend: MockPrinterBackend,
) -> None:
    settings = {
        "integrations.grocy.label.printer": "page-1",
        "integrations.grocy.label.sheet_type": TYPE,
    }
    async with running(_tape_backend, settings) as rig:
        resp = await rig.post(content=b"{not json", headers={"content-type": "application/json"})
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        row = await _job(job_id)
        assert ("queued", "failed") in rig.job_events(job_id)
    assert row.state == "failed" and row.printer_id == rig.page_id
    assert (row.error or "").startswith("grocy_label_invalid")
    assert await _cells() == []


async def test_held_printer_fails_the_job(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(_tape_backend) as rig:
        monkeypatch.setattr(rig.app.state.print_queue, "is_identity_held", lambda _pid: True)
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        row = await _ends(job_id, "failed")
        assert ("queued", "failed") in rig.job_events(job_id)
    assert (row.error or "").startswith("printer-identity-mismatch")
    assert await _cells() == []
    assert rig.print_jobs() == 0


async def test_qr_too_large_for_cell_fails_the_job(_tape_backend: MockPrinterBackend) -> None:
    seeded = await _seed_base()
    # Cells of 4 mm without a corner radius: a content box of 2 mm holds a line of text, not
    # the QR of the longest Grocycode (about 2.8 mm at 600 dpi).
    tiny = Geometry("A4", 21000, 29700, 400, 400, 10, 10, 500, 500, 2000, 2000, 0, "rectangle")
    async with _factory()() as s:
        await ts.create_type(
            s, ts.TypeFields("acme-tiny", "ATN", "Acme", ["T-0"], None, True), tiny, actor="t"
        )
    long_code = {"battery": "Smoke detector", "grocycode": "grcy:b:4" + (":" + "x" * 64) * 3}
    async with running(
        _tape_backend, {"integrations.grocy.label.battery.sheet_type": "acme-tiny"}, seeded=seeded
    ) as rig:
        resp = await rig.post(long_code)
        assert resp.status_code == 202, resp.text
        row = await _ends(resp.json()["job_id"], "failed")
    assert (row.error or "").startswith("content_type_data_mismatch")
    assert await _cells() == []
    assert rig.print_jobs() == 0


async def test_three_lines_without_due_date_prints_two_lines_on_a_sheet(
    _tape_backend: MockPrinterBackend,
) -> None:
    async with running(
        _tape_backend, {"integrations.grocy.label.battery.content_type": "qr_three_lines"}
    ) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        row = await _ends(resp.json()["job_id"], "done")
    (item,) = row.payload["detail"]["cells"]
    assert item["content_type"] == "qr_two_lines"


async def test_tape_target_unchanged(_tape_backend: MockPrinterBackend) -> None:
    settings = {
        "integrations.grocy.label.product.printer": "tape-1",
        "integrations.grocy.label.product.sheet_type": TYPE,
        "integrations.grocy.label.sheet_type": TYPE,
    }
    async with running(_tape_backend, settings) as rig:
        resp = await rig.post(PRODUCT)
        assert resp.status_code == 202, resp.text
        row = await _ends(resp.json()["job_id"], "done")
    assert row.printer_id != rig.page_id
    assert len(rig.tape.printed_images) == 1
    assert await _cells() == []
    assert rig.print_jobs() == 0


# ---------------------------------------------------------------------------- before the hand-off


async def test_cancelled_before_hand_off_frees_the_cell(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(monkeypatch)
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        await gate.wait_entered()
        assert await _grocy_cells() == [(code, 6, "reserved")]
        cancel = await rig.client.post(f"/api/v1/jobs/{job_id}/cancel", headers=rig.key)
        assert 200 <= cancel.status_code < 300, cancel.text
        gate.release.set()

        async def freed() -> bool:
            return await _grocy_cells() == []

        await _until(freed, 1.0)  # at once: the sweep runs every 300 s
        await asyncio.sleep(0.2)
        row = await _job(job_id)
        events = rig.job_events(job_id)
    assert row.state == "cancelled"
    assert ("queued", "failed") not in events
    assert rig.print_jobs() == 0


async def test_restart_before_hand_off_frees_the_cell(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(monkeypatch)
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        await gate.wait_entered()
        assert await _grocy_cells() == [(code, 6, "reserved")]
    # The stop ended it at once; the next start has nothing to bring back.
    assert await _grocy_cells() == []
    row = await _job(job_id)
    assert (row.state, (row.error or "").split(":")[0]) == ("failed", "deferred_interrupted")
    gate.release.set()
    async with running(_tape_backend, seeded=seeded) as rig2:
        await asyncio.sleep(0.5)
        assert (await _job(job_id)).state == "failed"
    assert await _grocy_cells() == []
    assert rig.print_jobs() == 0 and rig2.print_jobs() == 0


async def test_crash_before_hand_off_frees_the_cell(_tape_backend: MockPrinterBackend) -> None:
    """No stop ran: the stored row is ``queued`` and ``deferred`` and its cell ``reserved``.
    The recovery ends it ``deferred_interrupted`` and frees the cell: never ``unconfirmed``
    (``failed_restart`` would read as "maybe printed"), never printed."""
    seeded = await _seed_base()
    code = await _sheet(used=5)
    sheet = await _sheet_row(code)
    job_id = uuid4()
    async with _factory()() as s:
        s.add(
            Job(
                id=job_id,
                printer_id=seeded[0],
                template_key=None,
                payload={
                    "deferred": True,
                    "deferred_kind": "sheet_page",
                    "label_data": {"source_app": "grocy", "qr_payload": "grcy:b:4"},
                    "content_type": "qr_two_lines",
                    "sheet_type": TYPE,
                },
            )
        )
        s.add(
            SheetCell(
                sheet_id=sheet.id,
                cell_no=6,
                state="reserved",
                job_id=job_id,
                source="grocy",
                ref="grcy:b:4",
            )
        )
        await s.commit()
    async with running(_tape_backend, seeded=seeded) as rig:

        async def ended() -> bool:
            return (await _job(job_id)).state != "queued"

        await _until(ended)  # the recovery and the start-up sweep both ran before the yield
        cells = await _grocy_cells()
        row = await _job(job_id)
        await asyncio.sleep(0.3)
    assert cells == []  # freed, not unconfirmed: the cell first, then the job
    assert row.state == "failed"
    assert (row.error or "").startswith("deferred_interrupted")
    assert rig.print_jobs() == 0


async def test_rewire_before_hand_off_frees_the_cell(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(monkeypatch)
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        await gate.wait_entered()
        assert await _grocy_cells() == [(code, 6, "reserved")]
        async with _factory()() as s:
            printer = await s.get(Printer, rig.page_id)
        assert printer is not None
        await rig.app.state.printer_runtime.attach(printer)  # an attached id is re-wired
        row = await _job(job_id)
        cells = await _grocy_cells()
        gate.release.set()
        await asyncio.sleep(0.3)
        later = await _job(job_id)
        events = rig.job_events(job_id)
    assert cells == []
    assert (row.state, (row.error or "").split(":")[0]) == ("failed", "deferred_interrupted")
    assert later.state == "failed"
    assert gate.passed == 0  # the task was cancelled before the re-wire's recovery ran
    assert ("queued", "failed") in events
    assert rig.print_jobs() == 0


async def test_margin_id_not_printed_twice_during_hand_off(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = _Gate(monkeypatch)
    async with running(_tape_backend) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        await gate.wait_entered()
        (code,) = await _sheet_codes()  # the new sheet of the Grocy label, margin placement
        body = {
            "items": [
                {
                    "content_type": "qr_two_lines",
                    "data": {"title": "UI", "primary_id": "U-1", "qr_payload": "u"},
                }
            ],
            "placements": [{"sheet": code}],
        }
        ui = await rig.client.post("/api/v1/print/page-1/sheet", json=body, headers=rig.key)
        assert ui.status_code == 202, ui.text
        (page,) = ui.json()["pages"]
        assert page["margin_id"] is False
        gate.release.set()
        grocy = await _ends(job_id, "done")
    assert grocy.payload["detail"]["margin_id"]  # the Grocy page carries it, once


async def test_cancel_racing_the_hand_off_is_not_lost(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review I-1: the cancel route sees the job untracked, then the task hands it off before
    the route's write. The cancel must still reach the queue: row ``cancelled``, cell free, no
    print. Driven by events: the task waits until the route has checked, the route's write waits
    until the hand-off is done."""
    import app.repositories.jobs as jobs_repo

    checked = asyncio.Event()
    handed = asyncio.Event()

    async def after_check(_self: GrocySheetLabels, _code: str | None) -> None:
        await checked.wait()

    original_submit = PrintQueue.submit_stored_page_job

    async def submit(queue: PrintQueue, *args: Any, **kwargs: Any) -> UUID:
        done = await original_submit(queue, *args, **kwargs)
        handed.set()
        return done

    original_cancel = jobs_repo.cancel_queued_unhanded

    async def late(session: Any, job_id: UUID) -> Any:
        checked.set()  # the route has looked at the queue: untracked
        async with asyncio.timeout(WAIT_S):
            await handed.wait()
        return await original_cancel(session, job_id)

    monkeypatch.setattr(GrocySheetLabels, "_after_choice", after_check)
    monkeypatch.setattr(PrintQueue, "submit_stored_page_job", submit)
    monkeypatch.setattr(jobs_repo, "cancel_queued_unhanded", late)
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        queue = rig.app.state.print_queue
        await queue.pause_printer(rig.page_id, reason="user", source="user")
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_id"]
        cancel = await rig.client.post(f"/api/v1/jobs/{job_id}/cancel", headers=rig.key)
        assert 200 <= cancel.status_code < 300, cancel.text
        assert handed.is_set()  # the interleaving really happened

        async def freed() -> bool:
            return await _grocy_cells() == []

        await _until(freed, 1.0)
        await queue.resume_printer(rig.page_id)
        await asyncio.sleep(0.5)  # the worker would take a job that was left queued
        row = await _job(job_id)
    assert (code, row.state) == (code, "cancelled")
    assert rig.print_jobs() == 0


# ---------------------------------------------------------------------------- review fix round 1


async def test_refused_sheet_is_skipped_on_the_re_choice(_tape_backend: MockPrinterBackend) -> None:
    """Review I-2: a sheet the planner refuses (its ID goes in a cell that is still due, and only
    one cell is free) does not stop the type: the re-choice skips it, for this label and the
    next."""
    seeded = await _seed_base()
    refused = await _sheet(used=47)
    async with _factory()() as s:  # an ID placed in a cell, not printed yet (the API offers it
        sheet = await _sheet_row_in(s, refused)  # for new sheets of a print only)
        sheet.id_placement = "cell"
        await s.commit()
    async with running(_tape_backend, seeded=seeded) as rig:
        for _ in range(2):
            resp = await rig.post()
            assert resp.status_code == 202, resp.text
            await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(2))
    (new,) = [c for c in await _sheet_codes() if c != refused]
    assert sorted(await _grocy_cells()) == [(new, 1, "used"), (new, 2, "used")]


async def _sheet_row_in(session: Any, code: str) -> Sheet:
    return (await session.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()


async def test_two_refused_sheets_are_skipped(_tape_backend: MockPrinterBackend) -> None:
    """Review N-3: the refused sheets add up; the label goes to the next sheet that takes it or
    a new one, however many started sheets refuse it."""
    seeded = await _seed_base()
    refused = [await _sheet(used=47), await _sheet(used=47)]
    async with _factory()() as s:
        for code in refused:
            (await _sheet_row_in(s, code)).id_placement = "cell"
        await s.commit()
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(1))
    (new,) = [c for c in await _sheet_codes() if c not in refused]
    assert await _grocy_cells() == [(new, 1, "used")]


# ---------------------------------------------------------------------------- retry


async def _failed_held_label(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> Job:
    """A battery label that failed on an identity-held page printer, before any reservation."""
    monkeypatch.setattr(rig.app.state.print_queue, "is_identity_held", lambda _pid: True)
    resp = await rig.post()
    assert resp.status_code == 202, resp.text
    row = await _ends(resp.json()["job_id"], "failed")
    monkeypatch.setattr(rig.app.state.print_queue, "is_identity_held", lambda _pid: False)
    return row


async def test_retry_of_a_failed_sheet_label_prints_it_onto_a_cell(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whole-branch review I-1: the retry goes through the Grocy sheet path (the same choice
    and locks as a new label), not to the tape queue, which answered 409 printer-unavailable."""
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        original = await _failed_held_label(rig, monkeypatch)
        resp = await rig.client.post(f"/api/v1/jobs/{original.id}/retry", headers=rig.key)
        assert resp.status_code == 201, resp.text
        new_id = resp.json()["id"]
        assert new_id != str(original.id)
        await _until(lambda: _used(code, 6))
        row = await _ends(new_id, "done")
    (cell,) = [c for code_, c in await _cells() if c.source == "grocy"]
    assert (cell.cell_no, cell.ref, cell.job_id) == (6, "grcy:b:4", row.id)
    assert row.printer_id == rig.page_id
    assert row.payload["kind"] == "sheet_page"
    assert row.payload["retry_of"] == str(original.id)
    assert rig.print_jobs() == 1
    assert (await _job(original.id)).state == "failed"  # the original stays as history


async def test_retry_of_a_sheet_label_whose_type_was_archived_is_refused(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(_tape_backend) as rig:
        original = await _failed_held_label(rig, monkeypatch)
        async with _factory()() as s:
            # The migrated rule set names the type, so archiving it is refused (Task 14 guard);
            # the retry reads the stored job, not the rules, so the rules can go first.
            from app.models.rules import IntegrationPrintDefault, PrintRule
            from sqlalchemy import delete

            await s.execute(delete(PrintRule))
            await s.execute(delete(IntegrationPrintDefault))
            await s.commit()
            await ts.archive_type(s, TYPE, actor="t")
        before = await _job_count()
        resp = await rig.client.post(f"/api/v1/jobs/{original.id}/retry", headers=rig.key)
        assert resp.status_code == 409, resp.text
        assert _code(resp) == "sheet_type_archived"
        assert await _job_count() == before
    assert await _cells() == []


async def test_retry_of_a_sheet_label_on_a_disabled_printer_is_refused(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(_tape_backend) as rig:
        original = await _failed_held_label(rig, monkeypatch)
        async with _factory()() as s:
            printer = await s.get(Printer, rig.page_id)
            assert printer is not None
            printer.enabled = False
            await s.commit()
        before = await _job_count()
        resp = await rig.client.post(f"/api/v1/jobs/{original.id}/retry", headers=rig.key)
        assert resp.status_code == 409, resp.text
        assert _code(resp) == "printer_disabled"
        assert await _job_count() == before
    assert await _cells() == []


async def test_retry_of_a_sheet_label_on_a_held_printer_is_refused(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(_tape_backend) as rig:
        original = await _failed_held_label(rig, monkeypatch)
        monkeypatch.setattr(rig.app.state.print_queue, "is_identity_held", lambda _pid: True)
        before = await _job_count()
        resp = await rig.client.post(f"/api/v1/jobs/{original.id}/retry", headers=rig.key)
        assert resp.status_code == 409, resp.text
        assert "identity" in resp.text
        assert await _job_count() == before


async def test_new_sheet_over_the_cap_fails_the_job(_tape_backend: MockPrinterBackend) -> None:
    """Whole-branch review 1.8.0, M6: a Grocy label that would open a sheet over
    ``sheets.max_active`` is refused like any other new sheet (#204): no sheet is created, no cell
    is reserved, nothing prints, and the stored job ends ``failed`` with the cap's error."""
    seeded = await _seed_base()
    full = await _sheet(used=48)  # the one active sheet the cap allows, and it is full
    async with running(_tape_backend, seeded=seeded, settings={"sheets.max_active": 1}) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        row = await _ends(resp.json()["job_id"], "failed")
        assert rig.print_jobs() == 0
    assert (row.error or "").startswith("sheet_limit_reached"), row.error
    assert await _sheet_codes() == [full]
    assert await _grocy_cells() == []


async def test_page_printer_rule_prints_onto_a_sheet_and_inbox_rule_parks(
    _tape_backend: MockPrinterBackend,
) -> None:
    """A rule sends batteries to a sheet of the page printer; everything else parks (P3 Task 15)."""
    from app.models.inbox import InboxItem
    from app.models.rules import IntegrationPrintDefault, PrintRule
    from sqlalchemy import delete

    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        async with _factory()() as s:
            await s.execute(delete(PrintRule))
            await s.execute(delete(IntegrationPrintDefault))
            s.add(
                IntegrationPrintDefault(
                    integration="grocy", decision={"target": "inbox"}, version=1
                )
            )
            s.add(
                PrintRule(
                    integration="grocy",
                    position=0,
                    conditions=[{"property": "label_type", "op": "is", "value": "battery"}],
                    outcome={
                        "kind": "print",
                        "decisions": [
                            {"target": "print_now", "printer": "page-1", "sheet_type": TYPE}
                        ],
                    },
                )
            )
            await s.commit()
        printed = await rig.post(BATTERY)
        parked = await rig.post(PRODUCT)
        assert (printed.status_code, parked.status_code) == (202, 202)
        assert printed.json()["outcome"] == "printed"
        assert parked.json()["outcome"] == "parked"
        assert parked.json()["job_id"] is None
        await _until(lambda: _used(code, 6))
        await _ends(printed.json()["job_id"], "done")
        async with _factory()() as s:
            lines = list((await s.execute(select(InboxItem))).scalars())
    assert [(line.item_ref, line.source_app) for line in lines] == [("grcy:p:12", "grocy")]
    assert rig.print_jobs() == 1
    assert len(await _grocy_cells()) == 1
