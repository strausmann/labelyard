# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The webhook call log admin API (P3 Task 16b, spec 9.3, B47).

Keys and addresses are invented; key-shaped values are built at runtime.
"""

from __future__ import annotations

import asyncio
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
    assert {"id": "job-77", "state": "gone", "sheet_code": None, "cells": None} in done["produced"][
        "jobs"
    ]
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


# Pins existing behaviour (no counter-run); still guards a mix-up of session and admin scope.
async def test_a_signed_in_session_without_admin_is_refused_and_an_admin_session_is_not(
    hub: Hub,
) -> None:
    """The session cookie carries the key's scope: a print session is signed in but not admin."""
    call_id = await _row()
    print_key = (await hub.make_key("print"))["X-Label-Hub-Key"]
    signed_in = await hub.client.post("/api/v1/auth/session", json={"key": print_key})
    assert signed_in.status_code == 204, signed_in.text
    try:
        assert (await hub.client.get(URL)).status_code == 403
        assert (await hub.client.get(f"{URL}/{call_id}")).status_code == 403
    finally:
        hub.client.cookies.clear()
    admin_key = (await hub.make_key("admin"))["X-Label-Hub-Key"]
    assert (
        await hub.client.post("/api/v1/auth/session", json={"key": admin_key})
    ).status_code == 204
    try:
        assert (await hub.client.get(URL)).status_code == 200
    finally:
        hub.client.cookies.clear()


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


async def _page_job(state: str, *, code: str | None, cells: list[int]) -> UUID:
    import app.db.engine as engine_module
    from app.models.job import Job
    from app.models.printer import Printer

    async with engine_module.async_session() as s:
        tag = uuid4().hex[:6]
        printer = Printer(name=f"P {tag}", slug=f"p-{tag}", model="m", backend="mock")
        s.add(printer)
        await s.flush()
        job = Job(
            printer_id=printer.id,
            state=state,
            payload={
                "kind": "sheet_page",
                "detail": {
                    "sheet_id": str(uuid4()),
                    "sheet_code": code,
                    "cells": [{"cell": c} for c in cells],
                },
            },
        )
        s.add(job)
        await s.commit()
        return job.id


# The lifespan's periodic tasks (``CleanupTask.start``): their statements belong to no request.
_BACKGROUND_TASKS = frozenset({"job-cleanup", "job-memory-evict"})


async def _statements_of(hub: Hub, admin: dict[str, str]) -> int:
    """How many SQL statements one list request runs."""
    import app.db.engine as engine_module

    seen: list[str] = []

    def count(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        # The lifespan's cleanup loop runs its first purge (it prunes the call log) on its own
        # schedule, so it can land inside the window of whichever request is counted: that is
        # not a cost of the list. The loops are told apart by the task that runs them.
        task = asyncio.current_task()
        if task is not None and task.get_name() in _BACKGROUND_TASKS:
            return
        seen.append(statement)

    from sqlalchemy import event

    sync_engine = engine_module.engine.sync_engine
    event.listen(sync_engine, "before_cursor_execute", count)
    try:
        resp = await hub.client.get(URL, headers=admin)
        assert resp.status_code == 200, resp.text
    finally:
        event.remove(sync_engine, "before_cursor_execute", count)
    return len(seen)


async def test_list_carries_the_live_final_status(hub: Hub) -> None:
    import app.db.engine as engine_module

    admin = await hub.make_key("admin")
    parked = await seed_line("Milk")
    claimed = await seed_line("Tea")
    removed = await seed_line("Gone")
    job_id = await _page_job("done", code="L4736-0012", cells=[25])
    async with engine_module.async_session() as s:
        await claim_lines(s, [LineRef(claimed, 1)], bus=None)
    a = await _row(inbox_item_ids=[str(parked), str(claimed)])
    b = await _row(inbox_item_ids=[str(removed)], job_ids=[str(job_id), str(uuid4())])
    resp = await hub.client.post(
        "/api/v1/inbox/remove", json={"items": [{"id": str(removed), "version": 1}]}, headers=admin
    )
    assert resp.status_code == 200, resp.text
    c = await _row(outcome="rejected", http_status=401)

    rows = {r["id"]: r for r in (await hub.client.get(URL, headers=admin)).json()}
    assert rows[str(a)]["final_status"] == {"items": ["parked", "claimed"], "jobs": []}
    assert rows[str(b)]["final_status"] == {"items": ["removed"], "jobs": ["done", "gone"]}
    assert rows[str(c)]["final_status"] == {"items": [], "jobs": []}
    # The list reads states only: no job payload (sheet facts belong to the detail).
    assert "sheet_code" not in rows[str(b)]


async def test_a_list_page_costs_the_same_statements_for_one_call_or_many(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    line = await seed_line("One")
    await _row(
        inbox_item_ids=[str(line)], job_ids=[str(await _page_job("done", code="A", cells=[1]))]
    )
    # The first request pays one-off statements (key lookup, caches); count from the second.
    assert (await hub.client.get(URL, headers=admin)).status_code == 200
    one = await _statements_of(hub, admin)
    for _ in range(8):
        extra = await seed_line("More")
        job = await _page_job("queued", code="B", cells=[2])
        await _row(inbox_item_ids=[str(extra)], job_ids=[str(job)])
    many = await _statements_of(hub, admin)
    assert many == one


async def test_detail_names_the_rule_and_the_sheet_of_a_sheet_job(hub: Hub) -> None:
    import app.db.engine as engine_module
    from app.models.rules import PrintRule

    admin = await hub.make_key("admin")
    rule_id = uuid4()
    async with engine_module.async_session() as s:
        s.add(
            PrintRule(
                id=rule_id,
                integration="grocy",
                position=0,
                name="Stock labels",
                conditions=[],
                outcome={"kind": "print", "decisions": [{"target": "inbox"}]},
            )
        )
        await s.commit()
    sheet_job = await _page_job("done", code="L4736-0012", cells=[26, 25])
    call_id = await _row(rule_id=rule_id, job_ids=[str(sheet_job)])
    body = await _detail(hub, admin, call_id)
    assert body["rule_name"] == "Stock labels"
    assert body["produced"]["jobs"] == [
        {"id": str(sheet_job), "state": "done", "sheet_code": "L4736-0012", "cells": [25, 26]}
    ]
    assert body["final_status"] == {"items": [], "jobs": ["done"]}

    async with engine_module.async_session() as s:
        await s.delete(await s.get(PrintRule, rule_id))
        await s.commit()
    assert (await _detail(hub, admin, call_id))["rule_name"] is None


async def test_detail_of_a_tape_job_has_no_sheet(hub: Hub) -> None:
    import app.db.engine as engine_module
    from app.models.job import Job
    from app.models.printer import Printer

    admin = await hub.make_key("admin")
    async with engine_module.async_session() as s:
        printer = Printer(name="T", slug="t-one", model="m", backend="mock")
        s.add(printer)
        await s.flush()
        job = Job(printer_id=printer.id, state="done", payload={"label": "x"})
        s.add(job)
        await s.commit()
        job_id = job.id
    body = await _detail(hub, admin, await _row(job_ids=[str(job_id)]))
    assert body["produced"]["jobs"] == [
        {"id": str(job_id), "state": "done", "sheet_code": None, "cells": None}
    ]


async def test_malformed_settlement_notes_never_make_the_detail_or_list_fail(hub: Hub) -> None:
    admin = await hub.make_key("admin")
    good = {
        "item_id": "11111111-1111-1111-1111-111111111111",
        "state": "printed",
        "job_ids": [],
        "at": "2026-12-01T12:00:00+00:00",
    }
    notes: list[Any] = [
        7,
        "text",
        None,
        {"item_id": 5},
        {**good, "state": "teleported"},
        {**good, "job_ids": "not-a-list"},
        {**good, "at": "yesterday-ish"},
        good,
    ]
    call_id = await _row(inbox_item_ids=[good["item_id"]], settlements=notes)
    detail = await _detail(hub, admin, call_id)
    assert [n["item_id"] for n in detail["settlements"]] == [good["item_id"]]
    listed = await hub.client.get(URL, headers=admin)
    assert listed.status_code == 200, listed.text
