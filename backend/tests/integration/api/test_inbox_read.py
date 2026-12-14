# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""GET /api/v1/inbox and the image route (P3 Task 6, spec 8.1)."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pytest
from app.inbox.images import check_image
from app.inbox.service import NewImageLine, add_image_line
from app.repositories.write_lock import write_transaction
from PIL import Image

from tests.integration.api.inbox_support import LIMITS, revision, seed_line

pytestmark = pytest.mark.asyncio

QR_SECRET_TEXT = "https://qr.example.invalid/never-in-the-list"


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


async def test_get_inbox_lists_lines_with_counts(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    now = datetime.now(UTC)
    await seed_line("First", copies=2, when=now - timedelta(days=28))  # expires within 3 days
    await seed_line("Second", copies=3, when=now - timedelta(days=1))
    response = await inbox_hub.client.get("/api/v1/inbox", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [i["title"] for i in body["items"]] == ["First", "Second"]  # oldest first
    assert body["revision"] == await revision() == 2
    assert body["limits"] == {"max_items": 500, "expiry_days": 30, "warning_days": 3}
    assert body["freshness"] == "fresh_with_fallback"
    assert body["summary"] == {
        "lines": 2,
        "labels": 5,
        "waiting": 0,
        "expiring_soon": {"count": 1, "labels": 2},
    }
    first = body["items"][0]
    assert first["kind"] == "label"
    assert first["copies"] == 2
    assert first["layout"] == {"kind": "content_type", "content_type": "qr_two_lines"}
    assert first["image"] is None
    assert first["expires_in_days"] == 2  # a part of a day counts as a day
    assert body["items"][1]["expires_in_days"] == 29


async def test_get_snapshot_has_no_qr_payload(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    await seed_line(
        "Milk",
        extra={
            "qr_payload": QR_SECRET_TEXT,
            "items": [{"item": "Row text", "qr_payload": QR_SECRET_TEXT}],
        },
    )
    response = await inbox_hub.client.get("/api/v1/inbox", headers=headers)
    assert response.status_code == 200
    assert QR_SECRET_TEXT not in response.text  # ADR 0033: raw text, not the parsed model
    assert "Row text" not in response.text
    assert response.json()["items"][0]["snapshot"] == {"title": "Milk", "primary_id": "P-1"}


async def _image_line() -> str:
    import app.db.engine as engine_module

    raw = _png()
    async with engine_module.async_session() as s:
        async with write_transaction(s):
            result = await add_image_line(
                s,
                NewImageLine(
                    source_app="manual",
                    origin="api",
                    origin_detail="upload",
                    image=check_image(raw),
                    data=raw,
                    medium_key="tape:12",
                ),
                limits=LIMITS,
            )
        await s.commit()
    return str(result.item_id)


async def test_image_route_sets_nosniff_and_sandbox_headers(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    item_id = await _image_line()
    response = await inbox_hub.client.get(f"/api/v1/inbox/items/{item_id}/image", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["content-disposition"] == "inline"
    # The route sets it itself; the app-wide security headers add the same value again.
    assert set(response.headers.get_list("x-content-type-options")) == {"nosniff"}
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.content == _png()
    listed = (await inbox_hub.client.get("/api/v1/inbox", headers=headers)).json()["items"][0]
    assert listed["kind"] == "image"
    assert listed["snapshot"] is None
    assert listed["image"] == {
        "mime": "image/png",
        "width_px": 4,
        "height_px": 3,
        "size_bytes": len(_png()),
    }


async def test_image_route_is_404_for_a_label_line_and_an_unknown_id(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    label_id = await seed_line("Label")
    for target in (str(label_id), "00000000-0000-4000-8000-000000000000"):
        url = f"/api/v1/inbox/items/{target}/image"
        response = await inbox_hub.client.get(url, headers=headers)
        assert response.status_code == 404
        assert response.json()["detail"]["error_code"] == "inbox_item_not_found"


async def test_get_needs_read_scope(inbox_hub) -> None:
    inbox_key = await inbox_hub.make_key("inbox")
    read_key = await inbox_hub.make_key("read")
    assert (await inbox_hub.client.get("/api/v1/inbox")).status_code == 401
    refused = await inbox_hub.client.get("/api/v1/inbox", headers=inbox_key)
    assert refused.status_code == 403
    assert refused.json()["detail"]["error_code"] == "insufficient_scope"
    assert (await inbox_hub.client.get("/api/v1/inbox", headers=read_key)).status_code == 200
    image = await inbox_hub.client.get(
        "/api/v1/inbox/items/00000000-0000-4000-8000-000000000000/image", headers=inbox_key
    )
    assert image.status_code == 403


async def test_a_bad_item_id_is_an_envelope_not_an_echo(inbox_hub) -> None:
    headers = await inbox_hub.make_key("read")
    response = await inbox_hub.client.get(
        "/api/v1/inbox/items/not-a-uuid-zzz/image", headers=headers
    )
    assert response.status_code == 422
    assert response.json()["detail"]["error_code"] == "invalid_request"
    assert "not-a-uuid-zzz" not in response.text


async def test_get_inbox_reports_the_configured_warning_days(inbox_hub) -> None:
    """The page words its expiry note with the stored value, not with a built-in 3."""
    import app.db.engine as engine_module

    headers = await inbox_hub.make_key("read")
    async with engine_module.async_session() as s:
        await inbox_hub.app.state.settings_store.set_many(s, {"inbox.expiry_warning_days": 5})
    response = await inbox_hub.client.get("/api/v1/inbox", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["limits"]["warning_days"] == 5


async def test_expiring_soon_and_the_echoed_warning_days_agree(inbox_hub) -> None:
    """With the window at 5 days a line expiring on day 4 counts, and the echo says 5."""
    import app.db.engine as engine_module

    headers = await inbox_hub.make_key("read")
    now = datetime.now(UTC)
    await seed_line("Soon", copies=3, when=now - timedelta(days=26))  # expires in about 4 days
    async with engine_module.async_session() as s:
        await inbox_hub.app.state.settings_store.set_many(s, {"inbox.expiry_warning_days": 5})
    body = (await inbox_hub.client.get("/api/v1/inbox", headers=headers)).json()
    assert body["limits"]["warning_days"] == 5
    assert body["summary"]["expiring_soon"] == {"count": 1, "labels": 3}


async def test_summary_route_answers_the_counts_without_the_lines(inbox_hub) -> None:
    """The bell reads this instead of the whole list; the numbers are the list's own."""
    headers = await inbox_hub.make_key("read")
    await seed_line("First", copies=2)
    await seed_line("Second", copies=3, source_app="grocy", extra=None)
    full = (await inbox_hub.client.get("/api/v1/inbox", headers=headers)).json()
    light = await inbox_hub.client.get("/api/v1/inbox/summary", headers=headers)
    assert light.status_code == 200, light.text
    body = light.json()
    assert "items" not in body
    assert body == {key: full[key] for key in ("revision", "limits", "summary")}


async def test_summary_route_needs_a_key(inbox_hub) -> None:
    assert (await inbox_hub.client.get("/api/v1/inbox/summary")).status_code in (401, 403)
