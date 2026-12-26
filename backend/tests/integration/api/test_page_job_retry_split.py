# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``retry_sheet_page`` is a check part and an execute part (1.9.0 P4, #151, Task 28, review 28a,
G4).

The ASN retry (``asn/job.py``, Task 28b) must refuse a retry for its own reasons **before** it asks
Paperless, so that a page that cannot be retried never answers "Paperless did not answer"
instead of the real reason. The cheap refusals live in :func:`check_retry_page` (an unusable
payload, a page with nothing to print, a margin-only page, cells still waiting for confirmation, a
purged or discarded sheet); :func:`execute_retry_page` runs them again on its own, because the
world moves while Paperless answers, and then reserves, decides the printer's part again and
queues. ``retry_sheet_page`` is both in a row, so its callers are unchanged.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from app.calibration import service as calibration_service
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell
from app.sheets import print_service
from app.sheets.errors import (
    CellsUnconfirmedError,
    PageJobNotRetryableError,
    SheetDiscardedError,
    SheetPurgedError,
)
from sqlalchemy import delete, select, update
from sqlmodel import col

from tests.integration.api.test_page_job_retry import _fail_cleanly, _retry
from tests.integration.api.test_sheet_print_api import _body, _sheet, running
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio


async def _job(job_id: str) -> Job:
    async with _factory()() as s:
        row = await s.get(Job, UUID(job_id))
    assert row is not None
    return row


async def _leave_a_cell_unconfirmed(code: str, job_id: str) -> None:
    """What a page that failed after it started leaves: a cell of the job that nobody confirmed."""
    async with _factory()() as s:
        sheet = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
        s.add(
            SheetCell(
                sheet_id=sheet.id,
                cell_no=5,
                state="unconfirmed",
                job_id=UUID(job_id),
                source="api",
                purpose="Item",
                marked_by_hand=False,
                updated_at=datetime.now(UTC),
                updated_by="tester",
            )
        )
        await s.commit()


async def _check(rig: Any, job: Job) -> Any:
    return await print_service.check_retry_page(
        _factory(), job, settings_store=rig.app.state.settings_store
    )


async def test_the_check_part_passes_a_retryable_page_and_touches_no_printer_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the check part asks nothing of the printer")

    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        job = await _job(job_id)
        monkeypatch.setattr(calibration_service, "snapshot_with_history", forbidden)
        monkeypatch.setattr(print_service, "load_printer_facts", forbidden)

        checked = await _check(rig, job)

    assert checked.detail.sheet_code == code and [c.cell for c in checked.detail.cells] == [5, 6, 7]


async def test_the_check_part_refuses_cells_that_still_wait_for_confirmation() -> None:
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        await _leave_a_cell_unconfirmed(code, job_id)

        with pytest.raises(CellsUnconfirmedError):
            await _check(rig, await _job(job_id))


async def test_the_check_part_refuses_a_discarded_and_a_purged_sheet() -> None:
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        job = await _job(job_id)
        async with _factory()() as s:
            await s.execute(update(Sheet).where(col(Sheet.code) == code).values(state="discarded"))
            await s.commit()

        with pytest.raises(SheetDiscardedError):
            await _check(rig, job)

        async with _factory()() as s:
            await s.execute(delete(SheetCell))
            await s.execute(delete(Sheet).where(col(Sheet.code) == code))
            await s.commit()

        with pytest.raises(SheetPurgedError):
            await _check(rig, job)


async def test_the_check_part_refuses_a_page_with_nothing_to_print_and_an_unusable_payload() -> (
    None
):
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        job = await _job(job_id)
        empty = copy.deepcopy(dict(job.payload))
        empty["detail"]["cells"] = []
        empty["detail"]["id_cell"] = None
        empty["detail"]["margin_id"] = None
        job.payload = empty
        with pytest.raises(PageJobNotRetryableError):
            await _check(rig, job)

        job.payload = {"kind": "sheet_page"}
        with pytest.raises(ValueError):  # not a usable stored payload: the route's 500 guard
            await _check(rig, job)


async def test_the_order_of_the_refusals_is_the_cheap_honest_reason_first() -> None:
    """Ruling of 2026-12-23 (re-review of 28a, M2): the split moved the sheet checks in front of
    the printer's part, and that order stays: payload, a page with nothing left, cells that still
    wait for confirmation, a purged sheet, a discarded sheet, and only then the printer (a removed
    tray, the fit at the render dpi). A discarded sheet is not helped by a tray choice, so the
    person hears ``sheet_discarded`` first; before the split they heard ``tray_unknown``."""
    from app.models.printer_tray import PrinterTray

    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        job = await _job(job_id)
        async with _factory()() as s:
            tray = await s.get(PrinterTray, (rig.printer_id, "auto"))
            assert tray is not None
            tray.enabled = False  # the printer's part would answer tray_unknown
            await s.execute(update(Sheet).where(col(Sheet.code) == code).values(state="discarded"))
            await s.commit()

        with pytest.raises(SheetDiscardedError):  # not tray_unknown
            await print_service.execute_retry_page(
                _factory(),
                rig.app.state.print_queue,
                job,
                actor="tester",
                settings_store=rig.app.state.settings_store,
            )

        # An empty page on a purged sheet is `job_not_retryable`: the page is looked at before the
        # sheet (before the split a purged sheet was named first).
        empty = copy.deepcopy(dict(job.payload))
        empty["detail"]["cells"] = []
        empty["detail"]["id_cell"] = None
        empty["detail"]["margin_id"] = None
        job.payload = empty
        async with _factory()() as s:
            await s.execute(delete(SheetCell))
            await s.execute(delete(Sheet).where(col(Sheet.code) == code))
            await s.commit()
        with pytest.raises(PageJobNotRetryableError):  # not sheet_purged
            await _check(rig, job)

        # The same page with its cells back is a purged sheet.
        job.payload = (await _job(job_id)).payload
        with pytest.raises(SheetPurgedError):
            await _check(rig, job)


async def test_the_retry_of_a_cell_stored_with_the_asn_name_in_its_label_only_prints_it() -> None:
    """A page stored before the inbox rewrote both places: source ``api``, label ``paperless-asn``.
    The check part rewrites the label's name, so the retry is an ordinary label's retry."""
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 2))
        job = await _job(job_id)
        old = copy.deepcopy(dict(job.payload))
        for cell in old["detail"]["cells"]:
            cell["label_data"]["source_app"] = "paperless-asn"
        job.payload = old

        checked = await _check(rig, job)
        assert {c.label_data["source_app"] for c in checked.detail.cells} == {"manual"}
        retried = await print_service.execute_retry_page(
            _factory(),
            rig.app.state.print_queue,
            job,
            actor="tester",
            settings_store=rig.app.state.settings_store,
        )

        assert retried is not None


async def test_the_execute_part_checks_again_on_its_own() -> None:
    """The check passed before Paperless was asked; a cell that waits for confirmation by the time
    the execute part runs is refused by the execute part itself, not by a caller that remembered."""
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        job = await _job(job_id)
        await _check(rig, job)  # the early check of the ASN retry passes
        await _leave_a_cell_unconfirmed(code, job_id)  # ... and the world moves meanwhile

        with pytest.raises(CellsUnconfirmedError):
            await print_service.execute_retry_page(
                _factory(),
                rig.app.state.print_queue,
                job,
                actor="tester",
                settings_store=rig.app.state.settings_store,
            )


async def test_retry_sheet_page_is_the_check_and_the_execute_part_in_a_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    real_check = print_service.check_retry_page

    async def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append("check")
        return await real_check(*args, **kwargs)

    monkeypatch.setattr(print_service, "check_retry_page", counting)
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))

        resp = await _retry(rig, job_id)

    assert resp.status_code == 201, resp.text
    assert calls == ["check"]  # one pass for the one caller: the existing route is unchanged
