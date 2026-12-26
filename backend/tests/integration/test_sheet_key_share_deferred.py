# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A key's share of the sheet caps holds for sheets started after the request (#473).

A Grocy label opens its sheet in a background task, and the sheet's cells carry ``grocy`` as
their source. The share is judged by the key that authenticated the request, not by that name.
"""

from __future__ import annotations

from uuid import UUID

import app.models  # noqa: F401
import pytest
from app.models.api_key import ApiKey
from app.models.sheet import Sheet
from app.printer_backends.mock_backend import MockPrinterBackend
from app.sheets.grocy_sheet import GrocySheetLabels
from sqlalchemy import func, select
from sqlmodel import col

from tests.helpers.kept_rig import (
    Rig,
    _grocy_cells,
    _page_polls_at_once,
    _tape_backend,
    page_ends,
    running,
)
from tests.integration.api.test_kept_label_webhook_routing import (
    INBOX,
    body,
    now_t,
    outcome,
    print_now,
    rig_with_web,
    set_rules,
)
from tests.integration.api.test_sheet_types_api import _factory

__all__ = ["_page_polls_at_once", "_tape_backend"]

pytestmark = pytest.mark.asyncio


async def _caps(rig: Rig, hub: int) -> None:
    async with _factory()() as s:
        await rig.app.state.settings_store.set_many(s, {"sheets.max_active": hub})


async def _sheets() -> int:
    async with _factory()() as s:
        return int((await s.execute(select(func.count()).select_from(Sheet))).scalar_one())


async def _new_sheet(rig: Rig) -> int:
    body = {"type": "acme-t1", "id_placement": "manual"}
    return (await rig.client.post("/api/v1/sheets", json=body, headers=rig.key)).status_code


async def _key_row(rig: Rig) -> ApiKey:
    async with _factory()() as s:
        rows = (await s.execute(select(ApiKey).order_by(col(ApiKey.created_at)))).scalars()
        prefix = rig.token[:16]
        return next(k for k in rows if k.key_prefix == prefix)


async def test_a_grocy_label_cannot_open_a_sheet_beyond_the_keys_share(
    _tape_backend: MockPrinterBackend,
) -> None:
    async with running(_tape_backend) as rig:
        await _caps(rig, hub=5)  # share: 4
        for _ in range(4):
            assert await _new_sheet(rig) == 201
        # Fill the two open sheets out of the way: the label then needs a new one.
        async with _factory()() as s:
            for sheet in (await s.execute(select(Sheet))).scalars():
                sheet.id_placement = "back_side"
                sheet.note = "set aside"
            await s.commit()
        await _fill_all(rig)

        resp = await rig.post()

        assert resp.status_code == 202, resp.text
        row = await page_ends(resp.json()["job_id"], "failed")
        assert (row.error or "").startswith("sheet_key_limit_reached:"), row.error
        assert (row.result or {}).get("error_detail") == {"held": 4, "cap": 4, "scope": "key"}
        assert await _sheets() == 4
        assert await _grocy_cells() == []
        assert rig.print_jobs() == 0


async def _fill_all(rig: Rig) -> None:
    codes: list[str] = []
    async with _factory()() as s:
        codes = list((await s.execute(select(col(Sheet.code)))).scalars())
    for code in codes:
        resp = await rig.client.post(
            f"/api/v1/sheets/{code}/cells/mark",
            json={"cells": [{"cell": n} for n in range(1, 49)]},
            headers=rig.key,
        )
        assert resp.status_code == 200, resp.text


async def test_sheets_a_grocy_label_opens_count_for_its_key(
    _tape_backend: MockPrinterBackend,
) -> None:
    async with running(_tape_backend) as rig:
        await _caps(rig, hub=2)  # share: 1

        first = await rig.post()
        assert first.status_code == 202, first.text
        await page_ends(first.json()["job_id"], "done")

        assert await _new_sheet(rig) == 409
        assert await _sheets() == 1
        # What people see of the label's origin does not change.
        assert [state for *_, state in await _grocy_cells()] in (["used"], ["reserved"])


@pytest.mark.parametrize("change", ["deleted", "admin"])
async def test_the_key_is_judged_when_the_sheet_is_created(
    _tape_backend: MockPrinterBackend, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """A key deleted between the request and the sheet stays held; one made admin is not."""
    async with running(_tape_backend) as rig:
        await _caps(rig, hub=2)  # share: 1
        assert await _new_sheet(rig) == 201
        await _fill_all(rig)
        key_id: UUID = (await _key_row(rig)).id

        async def change_key(self: GrocySheetLabels, code: str | None) -> None:
            async with _factory()() as s:
                key = await s.get(ApiKey, key_id)
                if key is not None and change == "deleted":
                    await s.delete(key)
                elif key is not None:
                    key.scopes = ["admin"]
                await s.commit()

        monkeypatch.setattr(GrocySheetLabels, "_after_choice", change_key)

        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        if change == "admin":
            await page_ends(resp.json()["job_id"], "done")
            assert await _sheets() == 2
        else:
            row = await page_ends(resp.json()["job_id"], "failed")
            assert (row.error or "").startswith("sheet_key_limit_reached:"), row.error
            assert await _sheets() == 1


async def test_a_signed_kept_delivery_counts_for_no_key(
    _tape_backend: MockPrinterBackend,
) -> None:
    """The Kept webhook is authenticated by its signature; only the hub caps hold it."""
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now("page-1", sheet_type="acme-t1")))])
        await _caps(rig.page, hub=1)
        resp = await rig.send(body(), t=now_t(), delivery="d-share")
        assert resp.status_code == 202, resp.text
        for job_id in resp.json()["job_ids"]:
            await page_ends(job_id, "done")
        async with _factory()() as s:
            (sheet,) = (await s.execute(select(Sheet))).scalars()
        assert not (sheet.created_by or "").startswith("key:")
