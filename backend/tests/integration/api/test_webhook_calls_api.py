# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The webhook call log admin API (P3 Task 16b, spec 9.3, B47).

Keys and addresses are invented; key-shaped values are built at runtime.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.inbox.claims import LineRef, PrintedLine, claim_lines, finish_print
from app.models.webhook_call import WebhookCall

from tests.integration.api.inbox_support import Hub, item, manual, running_hub, seed_line

pytestmark = pytest.mark.asyncio

URL = "/api/v1/admin/webhook-calls"
FAKE_KEY = "lh_pat_" + "q" * 43


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


async def _row(**over: Any) -> UUID:
    import app.db.engine as engine_module

    base: dict[str, Any] = {
        "route": "inbox/items",
        "http_status": 201,
        "authenticated": True,
        "outcome": "parked",
        "received_at": datetime.now(UTC),
    }
    base.update(over)
    row = WebhookCall(**base)
    async with engine_module.async_session() as s:
        s.add(row)
        await s.commit()
    return row.id


async def _detail(hub: Hub, admin: dict[str, str], call_id: UUID) -> dict[str, Any]:
    resp = await hub.client.get(f"{URL}/{call_id}", headers=admin)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_final_status_follows_a_parked_line_to_printed(hub: Hub) -> None:
    import app.db.engine as engine_module

    admin = await hub.make_key("admin")
    item_id = await seed_line("Milk")
    call_id = await _row(inbox_item_ids=[str(item_id)])

    live = await _detail(hub, admin, call_id)
    assert live["produced"]["items"] == [{"id": str(item_id), "state": "parked"}]

    async with engine_module.async_session() as s:
        claim_id, (line,) = await claim_lines(s, [LineRef(item_id, 1)], bus=None)
    claimed = await _detail(hub, admin, call_id)
    assert claimed["produced"]["items"][0]["state"] == "claimed"

    async with engine_module.async_session() as s:
        await finish_print(
            s, claim_id, [PrintedLine(item_id, 1, line.version)], job_ids=["job-77"], bus=None
        )
    done = await _detail(hub, admin, call_id)
    assert done["produced"]["items"] == [{"id": str(item_id), "state": "printed"}]
    assert {"id": "job-77", "state": "gone"} in done["produced"]["jobs"]
    assert [(n["item_id"], n["state"]) for n in done["settlements"]] == [(str(item_id), "printed")]


async def test_removed_line_shows_removed(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    item_id = await seed_line("Gone soon")
    call_id = await _row(inbox_item_ids=[str(item_id)])
    resp = await hub.client.post(
        "/api/v1/inbox/remove", json={"items": [{"id": str(item_id), "version": 1}]}, headers=admin
    )
    assert resp.status_code == 200, resp.text
    done = await _detail(hub, admin, call_id)
    assert done["produced"]["items"] == [{"id": str(item_id), "state": "removed"}]


async def test_call_log_is_admin_only(hub: Hub) -> None:
    call_id = await _row()
    for scope in ("read", "print", "inbox"):
        key = await hub.make_key(scope)
        assert (await hub.client.get(URL, headers=key)).status_code == 403
        assert (await hub.client.get(f"{URL}/{call_id}", headers=key)).status_code == 403
    assert (await hub.client.get(URL)).status_code in (401, 403)
    admin = await hub.make_key("admin")
    assert (await hub.client.get(URL, headers=admin)).status_code == 200


async def test_filters_and_paging_by_link_header(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    now = datetime.now(UTC)
    ids = [
        await _row(
            integration="grocy",
            outcome="parked",
            received_at=now - timedelta(minutes=10 - i),
        )
        for i in range(3)
    ]
    other = await _row(
        integration="spoolman", outcome="rejected", received_at=now - timedelta(days=2)
    )

    everything = (await hub.client.get(URL, headers=admin)).json()
    assert len(everything) == 4
    assert everything[0]["id"] == str(ids[2])  # newest first

    page = await hub.client.get(URL, params={"limit": 2}, headers=admin)
    assert [r["id"] for r in page.json()] == [str(ids[2]), str(ids[1])]
    link = page.headers["Link"]
    assert 'rel="next"' in link and "offset=2" in link
    nxt = await hub.client.get(link.split(";")[0].strip("<>"), headers=admin)
    assert [r["id"] for r in nxt.json()] == [str(ids[0]), str(other)]
    assert "Link" not in nxt.headers

    by_integration = (
        await hub.client.get(URL, params={"integration": "spoolman"}, headers=admin)
    ).json()
    assert [r["id"] for r in by_integration] == [str(other)]
    by_outcome = (await hub.client.get(URL, params={"outcome": "rejected"}, headers=admin)).json()
    assert [r["id"] for r in by_outcome] == [str(other)]
    since = (now - timedelta(days=1)).isoformat()
    recent = (await hub.client.get(URL, params={"since": since}, headers=admin)).json()
    assert str(other) not in [r["id"] for r in recent] and len(recent) == 3
    until = (now - timedelta(days=1)).isoformat()
    old = (await hub.client.get(URL, params={"until": until}, headers=admin)).json()
    assert [r["id"] for r in old] == [str(other)]


async def test_detail_never_contains_a_token_or_key(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    writer = await hub.make_key("inbox", name="the-writer")
    resp = await hub.post([manual("Shelf")], writer)
    assert resp.status_code in (200, 201), resp.text
    listed = (await hub.client.get(URL, headers=admin)).json()
    assert len(listed) == 1 and listed[0]["key_name"] == "the-writer"
    detail = await _detail(hub, admin, UUID(listed[0]["id"]))
    dump = json.dumps(detail) + json.dumps(listed)
    for header in (admin, writer):
        assert header["X-Label-Hub-Key"] not in dump
    assert "key_hash" not in dump and "lh_pat_" not in dump


async def test_list_and_detail_have_no_qr_payload(hub: Hub) -> None:
    """The fake integration's lookup carries a QR payload; no read of the log shows it."""
    admin = await hub.make_key("admin")
    writer = await hub.make_key("inbox")
    resp = await hub.post([item("17")], writer)
    assert resp.status_code in (200, 201), resp.text
    assert hub.plugin.calls == ["17"]
    listed = (await hub.client.get(URL, headers=admin)).json()
    assert len(listed) == 1 and "payload" not in listed[0]
    detail = await _detail(hub, admin, UUID(listed[0]["id"]))
    for text in (json.dumps(listed), json.dumps(detail)):
        assert "qr_payload" not in text and "qr.example.invalid" not in text
    assert hub.plugin.calls == ["17"]  # reading the log looked nothing up


async def test_detail_returns_the_stored_payload_as_stored(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    stored = {"title": "Milk", "copies": 2}
    call_id = await _row(payload=stored, dropped_fields=3, redacted_paths=["a.b"])
    detail = await _detail(hub, admin, call_id)
    assert detail["payload"] == stored
    assert (detail["dropped_fields"], detail["redacted_paths"]) == (3, ["a.b"])


async def test_unknown_id_answers_the_envelope_404(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    resp = await hub.client.get(f"{URL}/{uuid4()}", headers=admin)
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "webhook_call_not_found"
    bad = await hub.client.get(URL, params={"limit": "x"}, headers=admin)
    assert bad.status_code == 422 and "detail" in bad.json()
