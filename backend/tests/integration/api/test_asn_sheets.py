# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ASN-tagged sheets over HTTP (1.9.0 P4, #151, spec 10.1, ADR 0084).

A sheet the ASN job printed is tagged ``asn``. Every route that names a sheet to print onto
refuses it with one registered code and one fixed text; a hand mark on it stays allowed; the sheet
list shows it with its flag and ``GET /api/v1/asn/sheets`` lists the ones with room. The real app
and lifespan, the real print queue and the fake IPP printer (the sheet print tests' rig); the
inbox rows are the inbox sheet tests'. Every key, name and address is invented.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import app.models  # noqa: F401
import httpx
import pytest
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell
from app.repositories.write_lock import write_transaction
from app.sheets import sheet_service as ss
from app.sheets.errors import (
    SHEET_RESERVED_FOR_ASN_CODE,
    SHEET_RESERVED_FOR_ASN_MESSAGE,
    SheetReservedForAsnError,
)
from sqlalchemy import func, select
from sqlmodel import col

from tests.integration.api import test_inbox_print_sheet as inbox
from tests.integration.api.test_page_job_retry import _fail_cleanly, _retry
from tests.integration.api.test_sheet_back_side_api import _back
from tests.integration.api.test_sheet_code_panel_api import _margin, _printed
from tests.integration.api.test_sheet_print_api import (
    Rig,
    _body,
    _cells,
    _err,
    _sheet,
    _type,
    running,
)
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio

KEY = "acme-t1"
FIXED_TEXT = "This sheet is reserved for ASN labels and takes no other label."


async def _asn_sheet(used: int = 0, key: str = KEY) -> str:
    """A sheet the way the ASN job makes one: tagged, with ``used`` cells marked."""
    marks = dict.fromkeys(range(1, used + 1), "hand")
    async with _factory()() as s:
        async with write_transaction(s):
            sheet, _t, _v = await ss.create_sheet_locked(
                s,
                type_key=key,
                version=None,
                id_placement="manual",
                marks=marks,
                note=None,
                actor="t",
                asn=True,
            )
            await s.commit()
        return sheet.code


async def _tag(code: str) -> None:
    async with _factory()() as s:
        sheet = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
        sheet.asn = True
        await s.commit()


async def _count(model: Any) -> int:
    async with _factory()() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


async def _preview(rig: Rig, body: dict[str, Any]) -> httpx.Response:
    return await rig.client.post(f"{rig.url()}/preview", json=body, headers=rig.reader)


def _assert_refused(resp: httpx.Response) -> None:
    assert resp.status_code == 409, resp.text
    err = _err(resp)
    assert err["error_code"] == SHEET_RESERVED_FOR_ASN_CODE
    assert err["error_message"] == FIXED_TEXT
    assert err["error_detail"] is None  # nothing the caller does not know is added


# ---------------------------------------------------------------------------- the refusal


async def test_explicit_target_asn_sheet_refused_on_the_sheet_print_route() -> None:
    async with running() as rig:
        code = await _asn_sheet(used=5)
        cells_before, jobs_before = len(await _cells()), await _count(Job)

        printed = await rig.print(_body(code, 2))
        previewed = await _preview(rig, _body(code, 2))
        chosen = await rig.print(
            {**_body(code, 2), "placements": [{"sheet": code, "cells": [10, 11]}]}
        )

        for resp in (printed, previewed, chosen):
            _assert_refused(resp)
        assert (len(await _cells()), await _count(Job)) == (cells_before, jobs_before)


async def test_explicit_target_asn_sheet_refused_on_the_inbox_sheet_route() -> None:
    async with inbox.running() as rig:
        code = await _asn_sheet(used=3)
        item_id, version = await inbox._park()
        before = await inbox._sheet_counts()

        printed = await rig.print([(item_id, version)], code)
        previewed = await rig.preview([(item_id, version)], code)

        for resp in (printed, previewed):
            assert resp.status_code == 409, resp.text
            detail = resp.json()["detail"]
            assert detail["error_code"] == SHEET_RESERVED_FOR_ASN_CODE
            assert detail["error_message"] == FIXED_TEXT
        assert await inbox._sheet_counts() == before
        await inbox._assert_kept_and_free(item_id)  # the line stays in the inbox, unclaimed


async def test_a_retry_of_an_old_page_onto_a_sheet_tagged_since_is_refused() -> None:
    async with running() as rig:
        code = await _sheet(used=4)
        job_id, _ = await _fail_cleanly(rig, _body(code, 3))
        await _tag(code)
        cells_before = len(await _cells())

        resp = await _retry(rig, job_id)

        _assert_refused(resp)
        assert len(await _cells()) == cells_before


async def test_an_ordinary_sheet_still_prints_after_the_change() -> None:
    async with running() as rig:
        code = await _sheet(used=4)

        resp = await rig.print(_body(code, 2))

        assert resp.status_code == 202, resp.text


async def test_refusal_is_one_registered_code_with_fixed_text() -> None:
    err = SheetReservedForAsnError()

    assert (err.status, err.error_code, err.message) == (409, "sheet_reserved_for_asn", FIXED_TEXT)
    assert SHEET_RESERVED_FOR_ASN_MESSAGE == FIXED_TEXT
    assert err.detail is None
    detail: Any = err.to_http().detail
    assert detail == {
        "error_code": "sheet_reserved_for_asn",
        "error_message": FIXED_TEXT,
        "error_detail": None,
    }


async def test_the_refusal_is_documented_on_the_routes_that_print_onto_a_sheet() -> None:
    async with running() as rig:
        doc = (await rig.client.get("/openapi.json")).json()
    for path in (
        "/api/v1/print/{printer_key}/sheet",
        "/api/v1/print/{printer_key}/sheet/preview",
        "/api/v1/inbox/sheet/print/{printer_key}",
        "/api/v1/inbox/sheet/preview/{printer_key}",
    ):
        responses = doc["paths"][path]["post"]["responses"]
        assert f"`{SHEET_RESERVED_FOR_ASN_CODE}`" in responses["409"]["description"], path
    retry = doc["paths"]["/api/v1/jobs/{job_id}/retry"]["post"]["description"]
    assert SHEET_RESERVED_FOR_ASN_CODE in retry.replace("``", "")


# ---------------------------------------------------------------------------- hand marks


async def test_hand_mark_on_an_asn_sheet_is_allowed() -> None:
    async with running() as rig:
        code = await _asn_sheet(used=2)

        marked = await rig.client.post(
            f"/api/v1/sheets/{code}/cells/mark",
            json={"cells": [{"cell": 7, "purpose": "by hand"}]},
            headers=rig.key,
        )
        unmarked = await rig.client.post(
            f"/api/v1/sheets/{code}/cells/unmark", json={"cells": [7]}, headers=rig.key
        )

        assert marked.status_code == 200, marked.text
        assert marked.json()["asn"] is True
        assert unmarked.status_code == 200, unmarked.text


async def test_back_side_and_margin_code_print_on_an_asn_sheet() -> None:
    """ADR 0084 decision 5: the sheet's own code is no label of another source, so a later check
    in ``print_sheet_back`` or ``print_margin_id`` would break this silently."""
    async with running() as rig:
        code = await _printed("margin")
        await _tag(code)

        back = await _back(rig, code)
        margin = await _margin(rig, code)

        for resp in (back, margin):
            assert resp.status_code == 202, resp.text
        assert (await rig.sheet(code))["asn"] is True


# ---------------------------------------------------------------------------- the list


async def test_sheet_rows_carry_the_asn_flag() -> None:
    async with running() as rig:
        plain = await _sheet(used=1)
        tagged = await _asn_sheet(used=1)

        listed = await rig.client.get("/api/v1/sheets", headers=rig.reader)
        only = await rig.client.get("/api/v1/sheets?asn=true", headers=rig.reader)
        others = await rig.client.get("/api/v1/sheets?asn=false", headers=rig.reader)
        one = await rig.client.get(f"/api/v1/sheets/{tagged}", headers=rig.reader)

        assert {r["code"]: r["asn"] for r in listed.json()} == {plain: False, tagged: True}
        assert [r["code"] for r in only.json()] == [tagged]
        assert [r["code"] for r in others.json()] == [plain]
        assert one.json()["asn"] is True


async def test_a_sheet_from_before_the_flag_reads_false() -> None:
    async with running() as rig:
        code = await _sheet()
        async with _factory()() as s:
            row = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
            assert row.asn is False  # the column default of an older row

        assert (await rig.sheet(code))["asn"] is False


# ---------------------------------------------------------------------------- GET /asn/sheets


async def test_asn_sheet_listing_shows_only_asn_sheets_of_the_type_with_free_cells() -> None:
    async def seeds() -> None:
        await _type("acme-other", "AO1")

    async with running(seeds=seeds) as rig:
        await _sheet(used=3)  # not tagged
        started = await _asn_sheet(used=30)  # 18 free
        roomy = await _asn_sheet(used=5)  # 43 free
        await _asn_sheet(used=48)  # full
        await _asn_sheet(used=1, key="acme-other")  # another type

        resp = await rig.client.get(f"/api/v1/asn/sheets?type={KEY}", headers=rig.key)

        assert resp.status_code == 200, resp.text
        rows = resp.json()
        assert [r["code"] for r in rows] == [started, roomy]  # the fullest first
        assert [(r["free_cells"], r["total_cells"]) for r in rows] == [(18, 48), (43, 48)]
        assert all(r["last_printed_at"] is None for r in rows)


async def test_the_listing_leaves_out_a_discarded_asn_sheet() -> None:
    async with running() as rig:
        live = await _asn_sheet(used=5)
        retired = await _asn_sheet(used=5)
        async with _factory()() as s:
            await ss.discard_sheet(s, retired, actor="t")

        rows = (await rig.client.get(f"/api/v1/asn/sheets?type={KEY}", headers=rig.key)).json()

        assert [r["code"] for r in rows] == [live]


async def test_sheets_with_equal_room_are_ordered_by_the_length_of_the_code_then_the_code() -> None:
    """The code of a sheet grows a digit after 9999: the shorter one is the older one."""
    async with running() as rig:
        first = await _asn_sheet(used=10)
        second = await _asn_sheet(used=10)
        third = await _asn_sheet(used=10)
        async with _factory()() as s:
            for code, renamed in ((first, "AT1-10000"), (second, "AT1-9999"), (third, "AT1-9998")):
                sheet = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
                sheet.code = renamed
            await s.commit()

        rows = (await rig.client.get(f"/api/v1/asn/sheets?type={KEY}", headers=rig.key)).json()

        assert [r["code"] for r in rows] == ["AT1-9998", "AT1-9999", "AT1-10000"]


async def test_the_listing_carries_when_a_label_last_printed() -> None:
    async with running() as rig:
        code = await _asn_sheet(used=2)
        at = datetime(2026, 12, 20, 9, 30, tzinfo=UTC)
        async with _factory()() as s:
            sheet = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
            cell = SheetCell(
                sheet_id=sheet.id,
                cell_no=3,
                state="used",
                source="paperless-asn",
                purpose="ASN",
                ref="7",
                marked_by_hand=False,
                updated_at=at,
                updated_by="t",
                printed_at=at,
            )
            s.add(cell)
            await s.commit()

        (row,) = (await rig.client.get(f"/api/v1/asn/sheets?type={KEY}", headers=rig.key)).json()

        assert row["code"] == code
        assert datetime.fromisoformat(row["last_printed_at"].replace("Z", "+00:00")) == at


async def test_the_listing_of_an_unknown_type_is_a_404() -> None:
    async with running() as rig:
        resp = await rig.client.get("/api/v1/asn/sheets?type=nope", headers=rig.key)

        assert resp.status_code == 404, resp.text
        assert _err(resp)["error_code"] == "sheet_type_not_found"


async def test_listing_requires_print_scope() -> None:
    async with running() as rig:
        read_only = await rig.client.get(f"/api/v1/asn/sheets?type={KEY}", headers=rig.reader)
        anonymous = await rig.client.get(f"/api/v1/asn/sheets?type={KEY}")
        inbox_key = {"X-Label-Hub-Key": await _insert_key(["inbox"])}
        inbox_only = await rig.client.get(f"/api/v1/asn/sheets?type={KEY}", headers=inbox_key)

        assert read_only.status_code == 403, read_only.text
        assert anonymous.status_code in (401, 403), anonymous.text
        assert inbox_only.status_code == 403, inbox_only.text
