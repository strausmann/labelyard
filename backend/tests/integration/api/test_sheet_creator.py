# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An admin finds the sheets that fill a key's share (#473): who created a sheet.

The list, the sheet and the writes that answer with a sheet name the creator for admin callers
only; a key is named by its name, never by the key. ``created_by`` narrows the list, and
``GET /api/v1/sheets/creators`` lists who holds active sheets.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.models.api_key import ApiKey
from app.sheets import sheet_service as ss
from sqlalchemy import delete, select
from sqlmodel import col

from tests.integration.api.test_sheet_print_api import Rig, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio


async def _admin() -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key(["admin"])}


async def _key_rows() -> list[ApiKey]:
    async with _factory()() as s:
        return list((await s.execute(select(ApiKey).order_by(col(ApiKey.created_at)))).scalars())


async def _name_of(headers: dict[str, str]) -> ApiKey:
    prefix = headers["X-Label-Hub-Key"][:16]
    return next(k for k in await _key_rows() if k.key_prefix == prefix)


async def _create(rig: Rig, headers: dict[str, str]) -> dict[str, Any]:
    body = {"type": "acme-t1", "id_placement": "manual"}
    resp = await rig.client.post("/api/v1/sheets", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _person_sheet() -> str:
    async with _factory()() as session:
        sheet = await ss.create_sheet(
            session,
            type_key="acme-t1",
            version=None,
            id_placement="manual",
            used_cells=[],
            note=None,
            actor="person@example.invalid",
        )
        return sheet.code


async def _list(rig: Rig, headers: dict[str, str], **params: str) -> list[dict[str, Any]]:
    resp = await rig.client.get("/api/v1/sheets", params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return list(resp.json())


async def test_an_admin_sees_which_key_or_person_created_each_sheet() -> None:
    async with running() as rig:
        admin = await _admin()
        by_key = (await _create(rig, rig.key))["code"]
        by_person = await _person_sheet()
        key = await _name_of(rig.key)

        rows = {r["code"]: r["created_by"] for r in await _list(rig, admin)}

        assert rows[by_key] == {"id": f"key:{key.id}", "kind": "key", "name": key.name}
        assert rows[by_person] == {
            "id": "person@example.invalid",
            "kind": "other",
            "name": "person@example.invalid",
        }
        one = await rig.client.get(f"/api/v1/sheets/{by_key}", headers=admin)
        assert one.json()["created_by"] == rows[by_key]
        # A write an admin makes answers with the creator too: the page keeps showing it.
        marked = await rig.client.post(
            f"/api/v1/sheets/{by_key}/cells/mark", json={"cells": [{"cell": 1}]}, headers=admin
        )
        assert marked.json()["created_by"] == rows[by_key]
        # Neither the key nor anything of it is in any answer.
        assert rig.key["X-Label-Hub-Key"] not in one.text
        assert key.key_prefix not in one.text


async def test_nobody_below_admin_learns_who_created_a_sheet() -> None:
    async with running() as rig:
        created = await _create(rig, rig.key)
        assert created["created_by"] is None
        code = created["code"]

        assert [r["created_by"] for r in await _list(rig, rig.key)] == [None]
        one = await rig.client.get(f"/api/v1/sheets/{code}", headers=rig.key)
        assert one.json()["created_by"] is None
        marked = await rig.client.post(
            f"/api/v1/sheets/{code}/cells/mark", json={"cells": [{"cell": 1}]}, headers=rig.key
        )
        assert marked.json()["created_by"] is None


@pytest.mark.parametrize("path", ["/api/v1/sheets?created_by=grocy", "/api/v1/sheets/creators"])
async def test_the_creator_filter_and_list_need_admin(path: str) -> None:
    async with running() as rig:
        resp = await rig.client.get(path, headers=rig.key)
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"]["error_code"] == "insufficient_scope"


async def test_the_list_filtered_by_creator_and_the_creators() -> None:
    async with running() as rig:
        admin = await _admin()
        mine = sorted([(await _create(rig, rig.key))["code"] for _ in range(2)])
        theirs = await _person_sheet()
        key = await _name_of(rig.key)

        got = await _list(rig, admin, created_by=f"key:{key.id}")
        assert sorted(r["code"] for r in got) == mine
        got = await _list(rig, admin, created_by="person@example.invalid")
        assert [r["code"] for r in got] == [theirs]

        resp = await rig.client.get("/api/v1/sheets/creators", headers=admin)
        assert resp.status_code == 200, resp.text
        assert resp.json() == [
            {"id": f"key:{key.id}", "kind": "key", "name": key.name, "active": 2},
            {
                "id": "person@example.invalid",
                "kind": "other",
                "name": "person@example.invalid",
                "active": 1,
            },
        ]


async def test_a_deleted_key_still_holds_its_sheets_without_a_name() -> None:
    async with running() as rig:
        admin = await _admin()
        code = (await _create(rig, rig.key))["code"]
        key = await _name_of(rig.key)
        async with _factory()() as s:
            await s.execute(delete(ApiKey).where(col(ApiKey.id) == key.id))
            await s.commit()

        (row,) = await _list(rig, admin)

        assert row["code"] == code
        assert row["created_by"] == {"id": f"key:{key.id}", "kind": "key", "name": None}
