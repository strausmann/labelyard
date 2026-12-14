# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""PATCH/DELETE of inbox lines, bulk remove and clear (P3 Task 7, spec 8.3)."""

from __future__ import annotations

import io
import json
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from app.inbox.images import check_image
from app.inbox.service import NewImageLine, add_image_line
from app.models.inbox import InboxIdempotency, InboxImage, InboxItem
from app.repositories.write_lock import write_transaction
from PIL import Image

from tests.integration.api.inbox_support import (
    LAYOUT,
    LIMITS,
    all_items,
    count,
    item,
    revision,
    seed_line,
)

pytestmark = pytest.mark.asyncio

QR_SECRET = "https://qr.example.invalid/never-in-a-conflict"
OTHER_LAYOUT = {"kind": "content_type", "content_type": "qr_one_line"}


def _detail(response: Any) -> dict[str, Any]:
    detail: dict[str, Any] = response.json()["detail"]
    return detail


async def _image_line() -> Any:
    import app.db.engine as engine_module

    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(buf, format="PNG")
    data = buf.getvalue()
    checked = check_image(data, max_bytes=LIMITS.max_image_bytes)
    async with engine_module.async_session() as s:
        async with write_transaction(s):
            result = await add_image_line(
                s,
                NewImageLine(
                    source_app="manual",
                    origin="ui",
                    origin_detail=None,
                    image=checked,
                    data=data,
                    medium_key="m",
                ),
                limits=LIMITS,
            )
        await s.commit()
    return result.item_id


async def test_patch_copies_bumps_version(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk", copies=1)
    before = await revision()
    with patch("app.api.routes.inbox.publish_changed") as published:
        response = await inbox_hub.client.patch(
            f"/api/v1/inbox/items/{line_id}", json={"version": 1, "copies": 4}, headers=headers
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["id"], body["copies"], body["version"]) == (str(line_id), 4, 2)
    [line] = await all_items()
    assert (line.copies, line.version) == (4, 2)
    assert await revision() == before + 1
    assert published.call_args.kwargs["reason"] == "updated"
    assert published.call_args.kwargs["item_ids"] == [line_id]
    assert published.call_args.kwargs["revision"] == before + 1


async def test_patch_that_asks_for_what_the_line_already_is_changes_nothing(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk", copies=3)
    before = await revision()
    for body in ({"copies": 3}, {"layout": LAYOUT}, {"copies": 3, "layout": LAYOUT}):
        with patch("app.api.routes.inbox.publish_changed") as published:
            response = await inbox_hub.client.patch(
                f"/api/v1/inbox/items/{line_id}", json={"version": 1, **body}, headers=headers
            )
        assert response.status_code == 200, response.text
        assert response.json()["version"] == 1
        published.assert_not_called()
    [line] = await all_items()
    assert (line.copies, line.version) == (3, 1)
    assert await revision() == before
    bad = await inbox_hub.client.patch(  # an unchanged value is still validated
        f"/api/v1/inbox/items/{line_id}", json={"version": 1, "copies": 99}, headers=headers
    )
    assert bad.status_code == 422


async def test_patch_with_stale_version_is_409_and_returns_the_line(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk", copies=2)
    before = await revision()
    with patch("app.api.routes.inbox.publish_changed") as published:
        response = await inbox_hub.client.patch(
            f"/api/v1/inbox/items/{line_id}", json={"version": 7, "copies": 9}, headers=headers
        )
    published.assert_not_called()
    assert response.status_code == 409, response.text
    detail = _detail(response)
    assert detail["error_code"] == "inbox_item_changed"
    current = detail["error_detail"]
    assert (current["id"], current["copies"], current["version"]) == (str(line_id), 2, 1)
    [line] = await all_items()
    assert (line.copies, line.version) == (2, 1)  # nothing changed
    assert await revision() == before


async def test_conflict_detail_has_no_qr_payload(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk", extra={"qr_payload": QR_SECRET})
    [stored] = await all_items()
    # Counter: serialised raw, the stored line does carry the payload, so a leak would show.
    assert "qr_payload" in json.dumps(stored.snapshot)
    assert QR_SECRET in json.dumps(stored.snapshot)
    response = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}", json={"version": 5, "copies": 2}, headers=headers
    )
    assert response.status_code == 409
    assert "qr_payload" not in response.text
    assert QR_SECRET not in response.text
    assert _detail(response)["error_detail"]["snapshot"]["title"] == "Milk"


async def test_delete_unknown_line_is_404(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    with patch("app.api.routes.inbox.publish_changed") as published:
        response = await inbox_hub.client.delete(
            f"/api/v1/inbox/items/{uuid4()}", params={"version": 1}, headers=headers
        )
        patched = await inbox_hub.client.patch(
            f"/api/v1/inbox/items/{uuid4()}", json={"version": 1, "copies": 2}, headers=headers
        )
    published.assert_not_called()
    assert response.status_code == 404
    assert _detail(response)["error_code"] == "inbox_item_not_found"
    assert patched.status_code == 404
    assert _detail(patched)["error_code"] == "inbox_item_not_found"


async def test_delete_removes_the_line_and_publishes(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    with patch("app.api.routes.inbox.publish_changed") as published:
        response = await inbox_hub.client.delete(
            f"/api/v1/inbox/items/{line_id}", params={"version": 1}, headers=headers
        )
    assert response.status_code == 200, response.text
    assert response.json() == {"revision": await revision(), "removed": [str(line_id)]}
    assert await all_items() == []
    assert published.call_args.kwargs["reason"] == "removed"
    assert published.call_args.kwargs["lines"] == 0


async def test_delete_with_stale_version_is_409(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    with patch("app.api.routes.inbox.publish_changed") as published:
        response = await inbox_hub.client.delete(
            f"/api/v1/inbox/items/{line_id}", params={"version": 3}, headers=headers
        )
    published.assert_not_called()
    assert response.status_code == 409
    assert _detail(response)["error_code"] == "inbox_item_changed"
    assert len(await all_items()) == 1


async def test_remove_is_all_or_nothing(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    first = await seed_line("One")
    second = await seed_line("Two")
    third = await seed_line("Three")
    before = await revision()
    refs = [
        {"id": str(first), "version": 1},
        {"id": str(second), "version": 9},  # stale
        {"id": str(third), "version": 1},
    ]
    response = await inbox_hub.client.post(
        "/api/v1/inbox/remove", json={"items": refs}, headers=headers
    )
    assert response.status_code == 409, response.text
    assert _detail(response)["error_code"] == "inbox_item_changed"
    assert _detail(response)["error_detail"]["id"] == str(second)
    assert len(await all_items()) == 3
    assert await revision() == before
    refs[1]["version"] = 1
    ok = await inbox_hub.client.post("/api/v1/inbox/remove", json={"items": refs}, headers=headers)
    assert ok.status_code == 200, ok.text
    assert sorted(ok.json()["removed"]) == sorted(map(str, (first, second, third)))
    assert await all_items() == []
    assert await revision() == before + 1  # one bump for the whole request


async def test_remove_with_an_unknown_line_removes_nothing(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("One")
    refs = [{"id": str(line_id), "version": 1}, {"id": str(uuid4()), "version": 1}]
    response = await inbox_hub.client.post(
        "/api/v1/inbox/remove", json={"items": refs}, headers=headers
    )
    assert response.status_code == 404
    assert len(await all_items()) == 1


async def test_clear_needs_current_revision(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    await seed_line("One")
    await seed_line("Two")
    current = await revision()
    wrong = await inbox_hub.client.request(
        "DELETE", "/api/v1/inbox", json={"revision": current - 1}, headers=headers
    )
    assert wrong.status_code == 409
    assert _detail(wrong)["error_code"] == "inbox_changed"
    assert _detail(wrong)["error_detail"] == {"revision": current}
    assert len(await all_items()) == 2
    with patch("app.api.routes.inbox.publish_changed") as published:
        ok = await inbox_hub.client.request(
            "DELETE", "/api/v1/inbox", json={"revision": current}, headers=headers
        )
    assert ok.status_code == 200, ok.text
    assert len(ok.json()["removed"]) == 2
    assert ok.json()["revision"] == await revision() == current + 1
    assert await all_items() == []
    assert published.call_args.kwargs["reason"] == "removed"


@pytest.mark.parametrize("scope", ["read", "inbox"])
async def test_read_key_cannot_change_or_remove(inbox_hub, scope: str) -> None:
    headers = await inbox_hub.make_key(scope)
    line_id = await seed_line("Milk")
    calls = [
        ("PATCH", f"/api/v1/inbox/items/{line_id}", {"version": 1, "copies": 2}, None),
        ("DELETE", f"/api/v1/inbox/items/{line_id}", None, {"version": 1}),
        ("POST", "/api/v1/inbox/remove", {"items": [{"id": str(line_id), "version": 1}]}, None),
        ("DELETE", "/api/v1/inbox", {"revision": await revision()}, None),
    ]
    for method, url, body, params in calls:
        response = await inbox_hub.client.request(
            method, url, json=body, params=params, headers=headers
        )
        assert response.status_code == 403, (method, url, response.text)
    [line] = await all_items()
    assert (line.copies, line.version) == (1, 1)


async def test_read_key_can_still_add(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await inbox_hub.post([item("5")], headers)
    assert response.status_code == 200, response.text


async def test_print_key_can_change(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    response = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}", json={"version": 1, "copies": 2}, headers=headers
    )
    assert response.status_code == 200


async def test_removed_line_is_settled_for_idempotency(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    first = await inbox_hub.post([item("17", idempotency_key="chg-" + "k" * 8)], headers)
    line_id = first.json()["results"][0]["item_id"]
    removed = await inbox_hub.client.delete(
        f"/api/v1/inbox/items/{line_id}", params={"version": 1}, headers=headers
    )
    assert removed.status_code == 200
    import app.db.engine as engine_module
    from sqlalchemy import select

    async with engine_module.async_session() as s:
        [record] = (await s.execute(select(InboxIdempotency))).scalars().all()
    assert record.settled_at is not None
    assert record.final_state == "removed"
    retry = await inbox_hub.post([item("17", idempotency_key="chg-" + "k" * 8)], headers)
    assert retry.status_code == 200
    assert retry.json()["results"][0]["duplicate"] is True
    assert await all_items() == []  # the retry added nothing


async def test_clear_settles_every_removed_line(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    await inbox_hub.post([item("1", idempotency_key="clr-" + "a" * 8)], headers)
    response = await inbox_hub.client.request(
        "DELETE", "/api/v1/inbox", json={"revision": await revision()}, headers=headers
    )
    assert response.status_code == 200
    import app.db.engine as engine_module
    from sqlalchemy import select

    async with engine_module.async_session() as s:
        [record] = (await s.execute(select(InboxIdempotency))).scalars().all()
    assert record.final_state == "removed"


@pytest.mark.parametrize("copies", [0, 11, -1])
async def test_copies_out_of_range_is_422(inbox_hub, copies: int) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    response = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}", json={"version": 1, "copies": copies}, headers=headers
    )
    assert response.status_code == 422
    assert (await all_items())[0].copies == 1


async def test_patch_needs_a_change_and_a_version(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    for body in ({"version": 1}, {"copies": 2}, {"version": 1, "copies": 2, "x": 1}):
        response = await inbox_hub.client.patch(
            f"/api/v1/inbox/items/{line_id}", json=body, headers=headers
        )
        assert response.status_code == 422, body


async def test_patch_layout_bumps_version_and_rejects_an_unregistered_kind(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    ok = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}",
        json={"version": 1, "layout": OTHER_LAYOUT},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["layout"] == OTHER_LAYOUT
    assert ok.json()["version"] == 2
    [line] = await all_items()
    assert (line.layout, line.version) == (OTHER_LAYOUT, 2)
    bad = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}",
        json={"version": 2, "layout": {"kind": "template", "name": "x"}},
        headers=headers,
    )
    assert bad.status_code == 422
    assert _detail(bad)["error_code"] == "layout_kind_not_supported"
    [line] = await all_items()
    assert (line.layout, line.version) == (OTHER_LAYOUT, 2)


async def test_patch_layout_of_an_image_line_is_refused(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await _image_line()
    response = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}", json={"version": 1, "layout": LAYOUT}, headers=headers
    )
    assert response.status_code == 422
    assert _detail(response)["error_code"] == "invalid_request"


async def test_removing_an_image_line_removes_its_bytes(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    line_id = await _image_line()
    assert await count(InboxImage) == 1
    response = await inbox_hub.client.delete(
        f"/api/v1/inbox/items/{line_id}", params={"version": 1}, headers=headers
    )
    assert response.status_code == 200, response.text
    assert await count(InboxImage) == 0
    assert await count(InboxItem) == 0


async def test_clear_removes_image_bytes_too(inbox_hub) -> None:
    headers = await inbox_hub.make_key("print")
    await _image_line()
    response = await inbox_hub.client.request(
        "DELETE", "/api/v1/inbox", json={"revision": await revision()}, headers=headers
    )
    assert response.status_code == 200
    assert await count(InboxImage) == 0


async def test_oversized_body_is_413(inbox_hub) -> None:
    # The size cap runs before body validation: ``pad`` is an unknown field that
    # ``extra="forbid"`` would refuse with a 422, so the 413 shows the cap came first.
    headers = await inbox_hub.make_key("print")
    line_id = await seed_line("Milk")
    big = {"version": 1, "copies": 2, "pad": "x" * 300_000}
    response = await inbox_hub.client.patch(
        f"/api/v1/inbox/items/{line_id}", json=big, headers=headers
    )
    assert response.status_code == 413
    assert _detail(response)["error_code"] == "body_too_large"


async def test_each_change_route_documents_only_the_codes_it_can_answer(inbox_hub) -> None:
    paths = inbox_hub.app.openapi()["paths"]
    delete_item = set(paths["/api/v1/inbox/items/{item_id}"]["delete"]["responses"])
    clear = set(paths["/api/v1/inbox"]["delete"]["responses"])
    remove = set(paths["/api/v1/inbox/remove"]["post"]["responses"])
    patch = set(paths["/api/v1/inbox/items/{item_id}"]["patch"]["responses"])
    assert "413" not in delete_item  # no body to be too large
    assert "404" not in clear  # addresses no single line
    assert {"404", "409", "413", "422"} <= remove and {"404", "409", "413", "422"} <= patch
    assert {"404", "409", "422"} <= delete_item and {"409", "413", "422"} <= clear
