# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One API key holds only a share of the print inbox (the inbox counterpart of ADR 0095).

At most 80 % of ``inbox.max_items`` labels (and of the picture byte budget) per key below admin
scope; a key with only the ``inbox`` scope never adds copies to another caller's line; a merge
that adds nothing changes nothing.
"""

from __future__ import annotations

import asyncio
import io
from typing import Any
from uuid import uuid4

import httpx
import pytest
from app.inbox.images import check_image
from app.inbox.service import (
    InboxKeyLimitError,
    InboxLimits,
    LineAuthor,
    NewImageLine,
    add_image_line,
    update_item,
)
from app.models.api_key import ApiKey
from app.repositories.write_lock import write_transaction
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from tests.integration.api.inbox_support import LIMITS, all_items, manual, revision

pytestmark = pytest.mark.asyncio

AS_POSTED: dict[str, Any] = {"primary_id": None}
"""Makes a seeded line identical to the one ``manual`` posts, so the two could merge."""


async def _set_max_items(hub: Any, value: int) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"inbox.max_items": value})


def _error(response: httpx.Response) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["detail"]
    return body


def _png(shade: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (shade, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


async def _labels() -> int:
    return sum(line.copies for line in await all_items())


async def _held(headers: dict[str, str]) -> int:
    """The labels of the lines the key of ``headers`` holds."""
    prefix = headers["X-Label-Hub-Key"][:16]
    async with engine_session() as s:
        key_id = (
            await s.execute(select(col(ApiKey.id)).where(col(ApiKey.key_prefix) == prefix))
        ).scalar_one()
    return sum(line.copies for line in await all_items() if line.created_by_key_id == key_id)


def engine_session() -> AsyncSession:
    import app.db.engine as engine_module

    return engine_module.async_session()


def _picture(data: bytes, author: LineAuthor) -> NewImageLine:
    return NewImageLine(
        source_app="manual",
        origin="api",
        origin_detail="upload",
        image=check_image(data),
        data=data,
        medium_key="tape-12",
        author=author,
    )


@pytest.mark.parametrize("scope", ["inbox", "read", "print"])
async def test_one_key_holds_at_most_four_fifths(inbox_hub, scope: str) -> None:
    await _set_max_items(inbox_hub, 10)
    key = await inbox_hub.make_key(scope)
    other = await inbox_hub.make_key("print")
    assert (await inbox_hub.post([manual("a", copies=8)], key)).status_code == 200

    refused = await inbox_hub.post([manual("b")], key)

    assert refused.status_code == 409, refused.text
    assert _error(refused)["error_code"] == "inbox_key_limit_reached"
    assert _error(refused)["error_detail"] == {"held": 8, "cap": 8, "scope": "labels"}
    assert "8" in _error(refused)["error_message"]
    assert await _labels() == 8
    assert (await inbox_hub.post([manual("b", copies=2)], other)).status_code == 200


async def test_one_request_over_the_share_stores_nothing(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 10)
    key = await inbox_hub.make_key("inbox")
    before = await revision()

    refused = await inbox_hub.post([manual(f"junk {i}", copies=10) for i in range(5)], key)

    assert refused.status_code == 409
    assert _error(refused)["error_code"] == "inbox_key_limit_reached"
    assert await all_items() == []
    assert await revision() == before


async def test_admin_keys_and_people_are_held_by_the_total_only(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 10)
    admin = await inbox_hub.make_key("admin")
    assert (await inbox_hub.post([manual("a", copies=10)], admin)).status_code == 200
    full = await inbox_hub.post([manual("b")], admin)
    assert _error(full)["error_code"] == "inbox_full"


async def test_lines_without_a_key_count_for_nobody(inbox_hub) -> None:
    from tests.integration.api.inbox_support import seed_line

    await _set_max_items(inbox_hub, 10)
    await seed_line("from a person", copies=2)
    key = await inbox_hub.make_key("inbox")
    assert (await inbox_hub.post([manual("a", copies=8)], key)).status_code == 200


async def test_an_inbox_key_never_merges_into_another_callers_line(inbox_hub) -> None:
    from tests.integration.api.inbox_support import seed_line

    owner = await inbox_hub.make_key("print")
    attacker = await inbox_hub.make_key("inbox")
    await inbox_hub.post([manual("Spice jar")], owner)
    await seed_line("Flour", extra=AS_POSTED)

    answer = await inbox_hub.post(
        [manual("Spice jar", copies=10), manual("Flour", copies=10)], attacker
    )

    assert [r["outcome"] for r in answer.json()["results"]] == ["parked", "parked"]
    assert [line.copies for line in await all_items()] == [1, 1, 10, 10]
    assert [line.version for line in (await all_items())[:2]] == [1, 1]


@pytest.mark.parametrize("scope", ["read", "print", "admin"])
async def test_every_holder_gets_its_own_line_and_count(inbox_hub, scope: str) -> None:
    from tests.integration.api.inbox_support import seed_line

    first = await inbox_hub.make_key("print")
    second = await inbox_hub.make_key(scope)
    await inbox_hub.post([manual("Spice jar")], first)
    await seed_line("Flour", extra=AS_POSTED)

    answer = await inbox_hub.post([manual("Spice jar"), manual("Flour")], second)

    assert [r["outcome"] for r in answer.json()["results"]] == ["parked", "parked"]
    assert [line.copies for line in await all_items()] == [1, 1, 1, 1]
    again = await inbox_hub.post([manual("Spice jar")], second)
    assert again.json()["results"][0]["outcome"] == "merged"


async def test_callers_without_a_key_merge_with_each_other_only(inbox_hub) -> None:
    from tests.integration.api.inbox_support import seed_line

    await inbox_hub.post([manual("Flour")], await inbox_hub.make_key("print"))
    await seed_line("Flour", extra=AS_POSTED)
    await seed_line("Flour", extra=AS_POSTED)

    keyed, keyless = await all_items()
    assert (keyed.copies, keyless.copies, keyless.created_by_key_id) == (1, 2, None)


async def test_a_key_cannot_pass_its_share_through_another_keys_line(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 20)  # one key holds at most 16
    first = await inbox_hub.make_key("print")
    second = await inbox_hub.make_key("print")
    await inbox_hub.post([manual("b"), manual("c")], second)
    # Each addition is within the share on its own; together they are 18.
    assert (await inbox_hub.post([manual("b", copies=9)], first)).status_code == 200

    refused = await inbox_hub.post([manual("c", copies=9)], first)

    assert refused.status_code == 409, refused.text
    assert _error(refused)["error_code"] == "inbox_key_limit_reached"
    assert (await _held(first), await _held(second), await _labels()) == (9, 2, 11)


async def _patch(hub: Any, line: Any, headers: dict[str, str], **body: Any) -> httpx.Response:
    response: httpx.Response = await hub.client.patch(
        f"/api/v1/inbox/items/{line.id}", json={"version": line.version, **body}, headers=headers
    )
    return response


async def test_raising_copies_of_another_callers_line_takes_it_over(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 10)
    owner = await inbox_hub.make_key("print")
    other = await inbox_hub.make_key("print")
    await inbox_hub.post([manual("a", copies=4)], owner)
    await inbox_hub.post([manual("b", copies=5)], other)
    theirs = (await all_items())[0]

    # The whole line counts, not only the increase: 5 + 5 is over the share of 8.
    refused = await _patch(inbox_hub, theirs, other, copies=5)
    assert refused.status_code == 409, refused.text
    assert _error(refused)["error_detail"] == {"held": 5, "cap": 8, "scope": "labels"}
    same = (await all_items())[0]
    assert (same.copies, same.version, same.created_by_key_id) == (
        4,
        theirs.version,
        theirs.created_by_key_id,
    )

    lower = await _patch(inbox_hub, theirs, other, copies=3)
    assert lower.status_code == 200, lower.text
    lowered = (await all_items())[0]
    assert lowered.created_by_key_id == theirs.created_by_key_id  # a decrease keeps the holder

    assert (await _held(owner), await _held(other)) == (3, 5)


async def test_a_taken_over_line_leaves_the_previous_holders_count(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 20)
    owner = await inbox_hub.make_key("print")
    other = await inbox_hub.make_key("print")
    await inbox_hub.post([manual("a", copies=4)], owner)

    taken = await _patch(inbox_hub, (await all_items())[0], other, copies=6)

    assert taken.status_code == 200, taken.text
    assert (await _held(owner), await _held(other)) == (0, 6)


async def test_an_increase_by_a_person_leaves_the_line_to_nobody(inbox_hub) -> None:
    await inbox_hub.post([manual("a")], await inbox_hub.make_key("print"))
    [line] = await all_items()

    async with engine_session() as s, write_transaction(s):
        await update_item(s, line.id, line.version, copies=2, limits=LIMITS)
        await s.commit()

    assert (await all_items())[0].created_by_key_id is None


async def test_taking_over_a_picture_line_needs_room_for_the_picture(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    data = [_png(shade) for shade in (10, 90)]
    size = len(data[0])
    limits = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=size * 2)
    first, second = LineAuthor(uuid4(), True), LineAuthor(uuid4(), True)

    async with async_session_factory() as s:
        theirs = await add_image_line(s, _picture(data[0], first), limits=limits)
        await add_image_line(s, _picture(data[1], second), limits=limits)
        with pytest.raises(InboxKeyLimitError) as refused:
            await update_item(s, theirs.item_id, 1, copies=2, limits=limits, author=second)

    assert refused.value.detail == {
        "held": size,
        "cap": size * 2 * 80 // 100,
        "scope": "image_bytes",
    }


async def test_an_inbox_key_merges_into_its_own_line(inbox_hub) -> None:
    key = await inbox_hub.make_key("inbox")
    await inbox_hub.post([manual("Spice jar")], key)
    again = await inbox_hub.post([manual("Spice jar", copies=2)], key)
    assert again.json()["results"][0]["outcome"] == "merged"
    assert [line.copies for line in await all_items()] == [3]


async def test_a_merge_that_adds_nothing_changes_nothing(inbox_hub) -> None:
    key = await inbox_hub.make_key("print")
    await inbox_hub.post([manual("Spice jar", copies=10)], key)
    before = (await revision(), (await all_items())[0])

    again = await inbox_hub.post([manual("Spice jar", copies=3)], key)

    assert again.status_code == 200
    assert again.json()["results"][0]["outcome"] == "merged"
    assert again.json()["revision"] == before[0]
    line = (await all_items())[0]
    assert (await revision(), line.version, line.updated_at) == (
        before[0],
        before[1].version,
        before[1].updated_at,
    )


async def test_two_concurrent_adds_cannot_both_pass_the_share(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 10)
    key = await inbox_hub.make_key("inbox")
    await inbox_hub.post([manual("a", copies=7)], key)

    answers = await asyncio.gather(
        inbox_hub.post([manual("b")], key), inbox_hub.post([manual("c")], key)
    )

    assert sorted(a.status_code for a in answers) == [200, 409]
    assert await _labels() == 8


async def test_raising_copies_counts_against_the_share(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 10)
    key = await inbox_hub.make_key("print")
    admin = await inbox_hub.make_key("admin")
    await inbox_hub.post([manual("a", copies=7)], key)
    line = (await all_items())[0]
    url = f"/api/v1/inbox/items/{line.id}"

    refused = await inbox_hub.client.patch(url, json={"version": 1, "copies": 9}, headers=key)

    assert refused.status_code == 409, refused.text
    assert _error(refused)["error_code"] == "inbox_key_limit_reached"
    fits = await inbox_hub.client.patch(url, json={"version": 1, "copies": 8}, headers=key)
    assert fits.status_code == 200, fits.text
    by_admin = await inbox_hub.client.patch(url, json={"version": 2, "copies": 9}, headers=admin)
    assert by_admin.status_code == 200, by_admin.text


async def test_one_key_holds_at_most_four_fifths_of_the_picture_bytes(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    pictures = [_png(shade) for shade in (10, 90)]
    size = len(pictures[0])
    limits = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=size * 2)
    author = LineAuthor(uuid4(), held_to_share=True)

    async with async_session_factory() as s:
        await add_image_line(s, _picture(pictures[0], author), limits=limits)
        with pytest.raises(InboxKeyLimitError) as refused:
            await add_image_line(s, _picture(pictures[1], author), limits=limits)
        assert refused.value.detail == {
            "held": size,
            "cap": size * 2 * 80 // 100,
            "scope": "image_bytes",
        }
        # The total is not used up: a caller without a key still adds.
        await add_image_line(s, _picture(pictures[1], LineAuthor()), limits=limits)


async def test_the_import_names_the_share_per_line(inbox_hub) -> None:
    await _set_max_items(inbox_hub, 2)
    key = await inbox_hub.make_key("read")
    lines = [
        {
            "app": "fakeapp",
            "id": str(i),
            "name": f"n{i}",
            "content_type": "qr_two_lines",
            "copies": 1,
        }
        for i in (1, 2)
    ]

    answer = await inbox_hub.client.post(
        "/api/v1/inbox/import",
        json={"device_id": "device-0001", "lines": lines},
        headers=key,
    )

    assert answer.status_code == 409, answer.text
    detail = _error(answer)
    assert [r["outcome"] for r in detail["error_detail"]["results"]] == ["parked", "refused"]
    assert detail["error_detail"]["results"][1]["reason"] == "inbox_key_limit_reached"
    assert detail["error_code"] == "inbox_key_limit_reached"
