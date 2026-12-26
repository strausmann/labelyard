# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One key cannot use up the caps on active sheets (#473).

A key below admin scope holds at most 40 % of ``sheets.max_active`` and of
``sheets.max_active_per_type`` (at least 1) as active sheets it created, so two such keys
still leave room. Admin keys and people signed in without a key are held by the hub caps only.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from app.models.sheet import Sheet, SheetCell
from app.sheets import sheet_service as ss
from app.sheets.errors import SheetLimitReachedError

from tests.integration.api.test_sheet_cap import _caps, _limit
from tests.integration.api.test_sheet_print_api import Rig, _count, _item, _type, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio


async def _key(scope: str = "print") -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key([scope])}


async def _create(rig: Rig, headers: dict[str, str], type_key: str = "acme-t1") -> httpx.Response:
    body = {"type": type_key, "id_placement": "manual"}
    return await rig.client.post("/api/v1/sheets", json=body, headers=headers)


async def test_a_key_holds_at_most_its_share_and_others_keep_theirs() -> None:
    async with running() as rig:
        await _caps(rig, hub=10)
        second, admin = await _key(), await _key("admin")
        for _ in range(4):
            assert (await _create(rig, rig.key)).status_code == 201
        _limit(await _create(rig, rig.key), 4, "key")

        for _ in range(4):  # the second key is not affected by the first
            assert (await _create(rig, second)).status_code == 201
        _limit(await _create(rig, second), 4, "key")

        for _ in range(2):  # two keys within their share leave room
            assert (await _create(rig, admin)).status_code == 201
        _limit(await _create(rig, admin), 10, "hub")
        assert await _count(Sheet) == 10


async def test_the_share_applies_per_sheet_type() -> None:
    async with running() as rig:
        await _type("acme-t2", "AT2")
        await _caps(rig, per_type=5)
        for _ in range(2):
            assert (await _create(rig, rig.key)).status_code == 201
        _limit(await _create(rig, rig.key), 2, "key_type")
        assert (await _create(rig, rig.key, "acme-t2")).status_code == 201


async def test_a_cap_of_one_still_lets_a_key_create_a_sheet() -> None:
    async with running() as rig:
        await _caps(rig, hub=1)
        assert (await _create(rig, rig.key)).status_code == 201


async def test_discarding_an_own_sheet_frees_the_share() -> None:
    async with running() as rig:
        await _caps(rig, hub=5)
        admin = await _key("admin")
        codes = [(await _create(rig, rig.key)).json()["code"] for _ in range(2)]
        _limit(await _create(rig, rig.key), 2, "key")
        done = await rig.client.post(f"/api/v1/sheets/{codes[0]}/discard", headers=admin)
        assert done.status_code == 200, done.text
        assert (await _create(rig, rig.key)).status_code == 201


async def test_admin_keys_are_held_by_the_hub_caps_only() -> None:
    async with running() as rig:
        await _caps(rig, hub=5)
        admin = await _key("admin")
        for _ in range(5):
            assert (await _create(rig, admin)).status_code == 201
        _limit(await _create(rig, admin), 5, "hub")


async def test_a_signed_in_person_is_not_held_by_a_keys_share() -> None:
    async with running() as rig:
        await _caps(rig, hub=5)
        for _ in range(2):
            assert (await _create(rig, rig.key)).status_code == 201
        async with _factory()() as session:
            for _ in range(3):
                await ss.create_sheet(
                    session,
                    type_key="acme-t1",
                    version=None,
                    id_placement="manual",
                    used_cells=[],
                    note=None,
                    actor="person@example.invalid",
                )
            with pytest.raises(SheetLimitReachedError) as caught:
                await ss.create_sheet(
                    session,
                    type_key="acme-t1",
                    version=None,
                    id_placement="manual",
                    used_cells=[],
                    note=None,
                    actor="person@example.invalid",
                )
        assert caught.value.detail == {"cap": 5, "scope": "hub"}


async def test_two_keys_racing_each_get_exactly_their_share(production_engine) -> None:
    async with running() as rig:
        await _caps(rig, hub=10)
        second = await _key()
        requests = [_create(rig, headers) for headers in (rig.key, second) for _ in range(6)]
        results = await asyncio.gather(*requests)

        first_ok = sum(r.status_code == 201 for r in results[:6])
        second_ok = sum(r.status_code == 201 for r in results[6:])
        # A writer that waits too long loses with another 409; nobody ever exceeds a share.
        assert first_ok <= 4
        assert second_ok <= 4
        assert await _count(Sheet) == first_ok + second_ok
        for headers, have in ((rig.key, first_ok), (second, second_ok)):
            for _ in range(4 - have):
                assert (await _create(rig, headers)).status_code == 201
            _limit(await _create(rig, headers), 4, "key")


async def test_a_print_cannot_open_sheets_beyond_the_share() -> None:
    async with running() as rig:
        await _caps(rig, per_type=3)  # share: 1
        assert (await _create(rig, rig.key)).status_code == 201
        body = {
            "items": [_item(i) for i in range(3)],
            "placements": [{"new_sheet": {"type": "acme-t1"}}],
        }

        resp = await rig.print(body)

        _limit(resp, 1, "key_type")
        assert await _count(Sheet) == 1
        assert await _count(SheetCell) == 0
        assert [r for r in rig.fake.received if r.operation == "Print-Job"] == []
