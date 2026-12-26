# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``on_reserved`` reaches the reservation through ``print_sheets`` and ``retry_sheet_page``
(1.9.0 P4, #151, Task 28a; Task 26 re-review R2).

The ASN job can reach ``reserve`` only through ``print_sheets`` and ``reserve_exact`` only through
``retry_sheet_page`` (they resolve the items, check the calibration, queue the page and undo a
partial print). The unit tests call ``reserve`` and ``reserve_exact`` with the callback; none of
them would notice a line of the two layers above that forgot to hand it on, and the job would
simply write no reservation. These tests send the real request through the real queue and printer
rig, with the entry point wrapped so that it runs as the ASN job runs it (``allow_asn=True`` and a
callback). One test per entry point and forwarding line, each red with its line removed (the table
is in the task report). The wrapper stands where ``asn/job.py`` will stand.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import pytest
from app.sheets import print_service
from app.sheets.reservation import ReservedPage
from app.sheets.sheet_page import AsnPageRef
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api.test_asn_sheets import _asn_sheet
from tests.integration.api.test_page_job_retry import _fail_cleanly, _retry
from tests.integration.api.test_sheet_print_api import _body, _cells, _sheet, running

pytestmark = pytest.mark.asyncio


class Recorder:
    """What the callback saw, and when: inside the transaction, with the cells in the session."""

    def __init__(self) -> None:
        self.pages: list[ReservedPage] = []
        self.reserved_cells_seen: list[int] = []

    async def __call__(self, session: AsyncSession, pages: Sequence[ReservedPage]) -> None:
        from app.models.sheet import SheetCell
        from sqlalchemy import select

        self.pages.extend(pages)
        rows = (await session.execute(select(SheetCell))).scalars().all()
        self.reserved_cells_seen = sorted(c.cell_no for c in rows if c.state == "reserved")


def _as_the_asn_job(monkeypatch: pytest.MonkeyPatch, recorder: Recorder, *names: str) -> None:
    """Run the named entry points as the ASN job runs them: its flag and its callback."""
    for name in names:
        real = getattr(print_service, name)

        async def wrapped(*args: Any, _real: Any = real, **kwargs: Any) -> Any:
            return await _real(*args, allow_asn=True, on_reserved=recorder, **kwargs)

        monkeypatch.setattr(print_service, name, wrapped)


async def test_print_sheets_hands_on_reserved_to_the_reservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    _as_the_asn_job(monkeypatch, recorder, "print_sheets")
    async with running() as rig:
        code = await _asn_sheet(used=5)

        resp = await rig.print(_body(code, 2))

        assert resp.status_code == 202, resp.text
        (page,) = recorder.pages
        assert page.sheet_code == code
        assert [a.cell for a in page.assignments] == [6, 7]
        assert recorder.reserved_cells_seen == [6, 7]  # the cells were in the session already


async def test_retry_sheet_page_hands_on_reserved_to_the_reservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    _as_the_asn_job(monkeypatch, Recorder(), "print_sheets")  # the first print: not recorded
    async with running() as rig:
        code = await _asn_sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        _as_the_asn_job(monkeypatch, recorder, "retry_sheet_page")
        before = len(await _cells())

        resp = await _retry(rig, job_id)

        assert resp.status_code == 201, resp.text
        assert len(await _cells()) == before + 3
        (page,) = recorder.pages
        assert page.sheet_code == code
        assert [a.cell for a in page.assignments] == [5, 6, 7]
        assert recorder.reserved_cells_seen == [5, 6, 7]


# ------------------------------------------------------- the page reference (review 28a, G5)
def _with_page_reference(monkeypatch: pytest.MonkeyPatch, ref: AsnPageRef) -> None:
    """Run ``print_sheets`` as the ASN job runs it, naming the connection and series of the page."""
    real = print_service.print_sheets

    async def wrapped(*args: Any, **kwargs: Any) -> Any:
        return await real(*args, allow_asn=True, asn_page=ref, **kwargs)

    monkeypatch.setattr(print_service, "print_sheets", wrapped)


REF = AsnPageRef(connection="archive", series=UUID("00000000-0000-4000-8000-000000000151"))
STORED = {"connection": "archive", "series": "00000000-0000-4000-8000-000000000151"}


async def test_print_sheets_stores_the_asn_page_reference_in_the_page_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reservations of a clean failure are gone and the cells carry the number in ``ref``
    only, so the retry needs the connection and series from the payload (Task 28, R3)."""
    _with_page_reference(monkeypatch, REF)
    async with running() as rig:
        code = await _asn_sheet(used=5)

        resp = await rig.print(_body(code, 2))

        assert resp.status_code == 202, resp.text
        (page,) = resp.json()["pages"]
        assert (await rig.job_payload(page["job_id"]))["detail"]["asn"] == STORED


async def test_a_page_printed_without_the_reference_stores_none() -> None:
    async with running() as rig:
        code = await _sheet(used=5)

        resp = await rig.print(_body(code, 2))

        (page,) = resp.json()["pages"]
        assert (await rig.job_payload(page["job_id"]))["detail"].get("asn") is None


async def test_a_retry_keeps_the_asn_page_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """``SheetPageDetail`` ignores unknown keys and ``retry_sheet_page`` rebuilds the detail:
    only a field of the model survives the retry, so the second retry still knows its series."""
    _with_page_reference(monkeypatch, REF)
    async with running() as rig:
        code = await _asn_sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        _as_the_asn_job(monkeypatch, Recorder(), "retry_sheet_page")

        resp = await _retry(rig, job_id)

        assert resp.status_code == 201, resp.text
        assert (await rig.job_payload(resp.json()["id"]))["detail"]["asn"] == STORED
