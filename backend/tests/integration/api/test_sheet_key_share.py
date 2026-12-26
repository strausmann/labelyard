# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One key cannot use up the caps on active sheets (#473).

A key below admin scope holds at most 80 % of ``sheets.max_active`` and of
``sheets.max_active_per_type`` (at least 1) as active sheets it created, so one key always
leaves a fifth for people and other keys. Admin keys and people signed in without a key are
held by the hub caps only. Its own refusal is ``sheet_key_limit_reached``.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx
import pytest
from app.auth.ownership import key_actor
from app.models.sheet import Sheet, SheetCell
from app.sheets import limits
from app.sheets import sheet_service as ss
from app.sheets.errors import SheetKeyLimitReachedError, SheetLimitReachedError

from tests.integration.api.test_sheet_cap import _caps, _limit
from tests.integration.api.test_sheet_print_api import Rig, _count, _err, _item, _type, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio


async def _key(scope: str = "print") -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key([scope])}


async def _create(rig: Rig, headers: dict[str, str], type_key: str = "acme-t1") -> httpx.Response:
    body = {"type": type_key, "id_placement": "manual"}
    return await rig.client.post("/api/v1/sheets", json=body, headers=headers)


def _key_limit(resp: httpx.Response, held: int, cap: int, scope: str) -> None:
    assert resp.status_code == 409, resp.text
    err = _err(resp)
    assert err["error_code"] == "sheet_key_limit_reached"
    assert err["error_detail"] == {"held": held, "cap": cap, "scope": scope}
    assert f"holds {held} " in err["error_message"]
    assert f"at most {cap}" in err["error_message"]


async def test_one_key_cannot_use_up_the_cap_and_others_keep_room() -> None:
    async with running() as rig:
        await _caps(rig, hub=10)
        second, admin = await _key(), await _key("admin")
        for _ in range(8):
            assert (await _create(rig, rig.key)).status_code == 201
        _key_limit(await _create(rig, rig.key), 8, 8, "key")

        # The fifth the first key cannot take is there for another key and for people.
        assert (await _create(rig, second)).status_code == 201
        assert (await _create(rig, admin)).status_code == 201
        _limit(await _create(rig, admin), 10, "hub")
        assert await _count(Sheet) == 10


async def test_the_share_applies_per_sheet_type() -> None:
    async with running() as rig:
        await _type("acme-t2", "AT2")
        await _caps(rig, per_type=5)
        for _ in range(4):
            assert (await _create(rig, rig.key)).status_code == 201
        _key_limit(await _create(rig, rig.key), 4, 4, "key_type")
        assert (await _create(rig, rig.key, "acme-t2")).status_code == 201


async def test_the_defaults_give_a_key_800_and_160() -> None:
    assert (limits.key_share(1000), limits.key_share(200)) == (800, 160)


async def test_a_key_over_a_lowered_share_is_told_what_it_really_holds() -> None:
    async with running() as rig:
        for _ in range(3):
            assert (await _create(rig, rig.key)).status_code == 201
        await _caps(rig, hub=2)  # share: 1
        _key_limit(await _create(rig, rig.key), 3, 1, "key")


async def test_a_refused_batch_reports_what_the_key_held_before_it() -> None:
    """The sheets a refused print would have opened are rolled back, so they are not counted."""
    async with running() as rig:
        await _caps(rig, per_type=3)  # share: 2
        new: dict[str, object] = {
            "type_key": "acme-t1",
            "version": None,
            "id_placement": "manual",
            "marks": {},
            "note": None,
            "actor": key_actor(uuid4()),  # an unknown key is held to the share
        }
        async with _factory()() as session:
            await ss.create_sheet_locked(session, **new)  # type: ignore[arg-type]
            await session.commit()
        async with _factory()() as session:
            batch = ss.NewSheetBatch(session)
            await batch.add(**new)  # type: ignore[arg-type]
            with pytest.raises(SheetKeyLimitReachedError) as caught:
                await batch.add(**new)  # type: ignore[arg-type]
        assert caught.value.detail == {"held": 1, "cap": 2, "scope": "key_type"}


async def test_a_print_never_opens_more_than_one_new_sheet() -> None:
    """Why a limit refusal needs no "this job needs N sheets": one new sheet per request, so a
    refused key holds at least its share. Lifting this limit means saying how many are needed."""
    async with running() as rig:
        body = {
            "items": [_item(i) for i in range(2)],
            "placements": [{"new_sheet": {"type": "acme-t1"}, "count": 1} for _ in range(2)],
        }

        resp = await rig.print(body)

        assert resp.status_code == 422, resp.text
        assert _err(resp)["error_code"] == "preview_too_large"
        assert await _count(Sheet) == 0


@pytest.mark.parametrize(
    ("held", "words"),
    [(0, "holds 0 active sheets and"), (1, "holds 1 active sheet and"), (2, "2 active sheets and")],
)
async def test_the_refusal_counts_in_singular_and_plural(held: int, words: str) -> None:
    assert words in SheetKeyLimitReachedError(held, 1, "key").message
    assert "may hold at most 1." in SheetKeyLimitReachedError(held, 1, "key").message


async def test_a_cap_of_one_still_lets_a_key_create_a_sheet() -> None:
    async with running() as rig:
        await _caps(rig, hub=1)
        assert (await _create(rig, rig.key)).status_code == 201


async def test_discarding_an_own_sheet_frees_the_share() -> None:
    async with running() as rig:
        await _caps(rig, hub=5)
        admin = await _key("admin")
        codes = [(await _create(rig, rig.key)).json()["code"] for _ in range(4)]
        _key_limit(await _create(rig, rig.key), 4, 4, "key")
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
        for _ in range(4):
            assert (await _create(rig, rig.key)).status_code == 201
        async with _factory()() as session:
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


async def test_a_key_racing_itself_never_passes_its_share(production_engine) -> None:
    async with running() as rig:
        await _caps(rig, hub=5)  # share: 4
        results = await asyncio.gather(*[_create(rig, rig.key) for _ in range(10)])

        ok = sum(r.status_code == 201 for r in results)
        # A writer that waits too long loses with another 409; nobody ever exceeds a share.
        assert ok <= 4
        assert await _count(Sheet) == ok
        for _ in range(4 - ok):
            assert (await _create(rig, rig.key)).status_code == 201
        _key_limit(await _create(rig, rig.key), 4, 4, "key")


async def test_a_print_cannot_open_sheets_beyond_the_share() -> None:
    async with running() as rig:
        await _caps(rig, per_type=3)  # share: 2
        for _ in range(2):
            assert (await _create(rig, rig.key)).status_code == 201
        body = {
            "items": [_item(i) for i in range(3)],
            "placements": [{"new_sheet": {"type": "acme-t1"}}],
        }

        resp = await rig.print(body)

        _key_limit(resp, 2, 2, "key_type")
        assert await _count(Sheet) == 2
        assert await _count(SheetCell) == 0
        assert [r for r in rig.fake.received if r.operation == "Print-Job"] == []
