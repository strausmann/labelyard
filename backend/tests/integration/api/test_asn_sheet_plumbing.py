# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``allow_asn`` flag reaches every layer above the reservation (1.9.0 P4, #151, ADR 0084).

The unit tests call ``reserve``, ``reserve_exact`` and ``_placements`` with the flag; none of them
would notice a line of ``print_sheets``, ``preview`` or ``retry_sheet_page`` that forgot to pass it
on (the job would only be refused, and nobody would see it before the ASN job exists). These tests
send the real HTTP request through the real queue and printer rig, with one difference: the entry
point under test is wrapped so that it runs as the ASN job runs it, with ``allow_asn=True``. No
request can carry the flag (``test_asn_sheet_entry_points_guard``); the wrapper stands where
``asn/job.py`` will stand.

One test per entry point and per line that forwards the flag, each of them red with its line
removed (the table is in the task report). Every key, name and address is invented.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.sheets import print_service

from tests.integration.api.test_asn_sheets import _asn_sheet, _preview
from tests.integration.api.test_page_job_retry import _fail_cleanly, _retry
from tests.integration.api.test_sheet_print_api import _body, _cells, _err, _sheet, running

pytestmark = pytest.mark.asyncio

NEW_SHEET = {"new_sheet": {"type": "acme-t1"}}


def _as_the_asn_job(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Run the named entry points of the print service with the permission only the ASN job has."""
    for name in names:
        real = getattr(print_service, name)

        async def wrapped(*args: Any, _real: Any = real, **kwargs: Any) -> Any:
            return await _real(*args, allow_asn=True, **kwargs)

        monkeypatch.setattr(print_service, name, wrapped)


def _new_sheet_body(n: int = 2) -> dict[str, Any]:
    return {**_body("unused", n), "placements": [NEW_SHEET]}


# ---------------------------------------------------------------------------- print_sheets


async def test_print_fills_an_existing_asn_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_the_asn_job(monkeypatch, "print_sheets")
    async with running() as rig:
        code = await _asn_sheet(used=5)

        resp = await rig.print(_body(code, 2))

        assert resp.status_code == 202, resp.text
        (page,) = resp.json()["pages"]
        assert page["sheet_code"] == code and page["cells"] == [6, 7]


async def test_print_never_fills_an_untagged_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_the_asn_job(monkeypatch, "print_sheets")
    async with running() as rig:
        code = await _sheet(used=5)
        before = len(await _cells())

        resp = await rig.print(_body(code, 2))

        assert resp.status_code == 409, resp.text
        assert _err(resp)["error_code"] == "sheet_not_asn"
        assert len(await _cells()) == before


async def test_print_onto_a_new_sheet_creates_a_tagged_sheet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _as_the_asn_job(monkeypatch, "print_sheets")
    async with running() as rig:
        resp = await rig.print(_new_sheet_body(3))

        assert resp.status_code == 202, resp.text
        (page,) = resp.json()["pages"]
        assert (await rig.sheet(page["sheet_code"]))["asn"] is True


# ---------------------------------------------------------------------------- preview


async def test_preview_fills_an_existing_asn_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_the_asn_job(monkeypatch, "preview")
    async with running() as rig:
        code = await _asn_sheet(used=5)

        resp = await _preview(rig, _body(code, 2))

        assert resp.status_code == 200, resp.text
        (page,) = resp.json()["pages"]
        assert page["sheet_code"] == code


async def test_preview_never_fills_an_untagged_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    _as_the_asn_job(monkeypatch, "preview")
    async with running() as rig:
        code = await _sheet(used=5)

        resp = await _preview(rig, _body(code, 2))

        assert resp.status_code == 409, resp.text
        assert _err(resp)["error_code"] == "sheet_not_asn"


async def test_preview_onto_a_new_sheet_plans_a_tagged_sheet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _as_the_asn_job(monkeypatch, "preview")
    async with running() as rig:
        resp = await _preview(rig, _new_sheet_body(3))

        assert resp.status_code == 200, resp.text
        (page,) = resp.json()["pages"]
        assert page["sheet_code"] is None and page["new_code_hint"] is not None
        assert resp.json()["placed"] == 3


# ---------------------------------------------------------------------------- retry_sheet_page


async def test_retry_of_a_failed_page_onto_an_asn_sheet_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _as_the_asn_job(monkeypatch, "print_sheets", "retry_sheet_page")
    async with running() as rig:
        code = await _asn_sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        before = len(await _cells())

        resp = await _retry(rig, job_id)

        assert resp.status_code == 201, resp.text
        assert len(await _cells()) == before + 3  # the same three cells, reserved again
        detail = (await rig.job_payload(resp.json()["id"]))["detail"]
        assert detail["sheet_code"] == code
        assert [c["cell"] for c in detail["cells"]] == [5, 6, 7]


async def test_retry_with_the_flag_never_fills_an_untagged_sheet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The flag is no key to every sheet: a page of an ordinary sheet is refused for the job."""
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))  # printed as any client prints
        _as_the_asn_job(monkeypatch, "retry_sheet_page")
        before = len(await _cells())

        resp = await _retry(rig, job_id)

        assert resp.status_code == 409, resp.text
        assert _err(resp)["error_code"] == "sheet_not_asn"
        assert len(await _cells()) == before
