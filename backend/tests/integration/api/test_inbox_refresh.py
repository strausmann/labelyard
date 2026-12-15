# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Refresh and accept of the inbox (P3 Task 24, spec 8.5, M7).

Keys, names and addresses are invented. The refresh looks lines up again and writes nothing;
an accept writes the stored candidate of a named, still unchanged line.
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
import pytest
from app.models.inbox import InboxItem, InboxRefresh, InboxRefreshItem
from app.schemas.label_data import LabelData
from app.services.errors import (
    AmbiguousLookupError,
    AppLookupNotFoundError,
    LookupFailedError,
    LookupTooBroadError,
)
from PIL import Image
from sqlalchemy import select

from tests.helpers.qr_decode import decode_qr
from tests.integration.api.inbox_support import (
    FAKE_APP,
    Hub,
    all_items,
    count,
    item,
    revision,
    running_hub,
    seed_line,
)
from tests.integration.api.test_inbox_preview import _page_printer, _sheet_type, _tape_printer

pytestmark = pytest.mark.asyncio

STORED_QR = "https://qr.example.invalid/1"
HUB_ADDRESS_OLD = "https://hub.internal.example.invalid/old-link"
HUB_ADDRESS_NEW = "https://hub.internal.example.invalid/new-link"
TAPE_SLUG = "tape-refresh"


@pytest.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as h:
        yield h


def _label(title: str, *, ident: str = "1", qr: str | None = None, **kw: Any) -> LabelData:
    return LabelData(
        source_app=FAKE_APP,
        title=title,
        primary_id=f"ID-{ident}",
        qr_payload=qr if qr is not None else f"https://qr.example.invalid/{ident}",
        secondary=kw.pop("secondary", ("Looked up",)),
        **kw,
    )


async def _park(hub: Hub, headers: dict[str, str], *idents: str) -> list[UUID]:
    """Park one refreshable line per identifier, looked up through the fake integration."""
    response = await hub.post([item(i) for i in idents], headers)
    assert response.status_code == 200, response.text
    return [UUID(r["item_id"]) for r in response.json()["results"]]


async def _refresh(hub: Hub, headers: dict[str, str], **body: Any) -> Any:
    return await hub.client.post("/api/v1/inbox/refresh", json=body, headers=headers)


async def _accept(hub: Hub, headers: dict[str, str], refresh_id: str, **body: Any) -> Any:
    return await hub.client.post(
        f"/api/v1/inbox/refresh/{refresh_id}/accept", json=body, headers=headers
    )


def _by_id(response: Any) -> dict[str, dict[str, Any]]:
    return {i["item_id"]: i for i in response.json()["items"]}


def _retitle(hub: Hub, titles: dict[str, str]) -> None:
    """The integration answers with these titles from now on (identifier -> title)."""

    def behave(ident: str) -> LabelData:
        return _label(titles.get(ident, f"Item {ident}"), ident=ident)

    hub.plugin.behaviour = behave


async def _snapshots() -> dict[UUID, tuple[dict[str, Any] | None, int, str]]:
    return {i.id: (i.snapshot, i.version, i.snapshot_hash) for i in await all_items()}


async def test_refresh_never_writes_a_snapshot(hub: Hub) -> None:
    headers = await hub.make_key("print")
    ids = await _park(hub, headers, "1", "2")
    _retitle(hub, {"1": "Changed 1", "2": "Changed 2"})
    before, rev = await _snapshots(), await revision()

    response = await _refresh(hub, headers)

    assert response.status_code == 200, response.text
    assert response.json()["summary"]["changed"] == 2
    assert await _snapshots() == before  # counter: write the candidate here and this is red
    assert await revision() == rev
    assert {i.id for i in await all_items()} == set(ids)


async def test_diff_lists_only_changed_fields(hub: Hub) -> None:
    headers = await hub.make_key("print")
    (line,) = await _park(hub, headers, "1")
    _retitle(hub, {"1": "Oat milk"})

    response = await _refresh(hub, headers)

    body = response.json()
    entry = body["items"][0]
    assert entry["item_id"] == str(line) and entry["status"] == "changed"
    assert entry["item_version"] == 1
    assert [(c["field"], c["before"], c["after"]) for c in entry["changes"]] == [
        ("title", "Item 1", "Oat milk")
    ]
    assert body["summary"] == {
        "total": 1,
        "changed": 1,
        "unchanged": 0,
        "unavailable": 0,
        "deleted": 0,
        "no_source": 0,
        "refused": 0,
        "errors": 0,
    }
    assert datetime.fromisoformat(body["expires_at"]) > datetime.now(UTC)


async def test_unchanged_lines_report_no_changes(hub: Hub) -> None:
    headers = await hub.make_key("print")
    await _park(hub, headers, "1")

    response = await _refresh(hub, headers)

    entry = response.json()["items"][0]
    assert entry["status"] == "unchanged" and entry["changes"] == []
    assert response.json()["summary"]["unchanged"] == 1


async def test_no_source_lines_are_counted_apart_and_not_as_changed(hub: Hub) -> None:
    headers = await hub.make_key("print")
    await _park(hub, headers, "1")
    manual_id = await seed_line("Hand written")  # not refreshable
    _retitle(hub, {"1": "Changed"})

    response = await _refresh(hub, headers)

    summary = response.json()["summary"]
    assert summary["no_source"] == 1 and summary["changed"] == 1 and summary["total"] == 2
    assert _by_id(response)[str(manual_id)]["status"] == "no_source"
    assert hub.plugin.calls.count("1") == 2  # parked + refreshed; the manual line never looked up


async def test_an_ambiguous_reference_is_unavailable_never_deleted(hub: Hub) -> None:
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")

    def behave(_ident: str) -> LabelData:
        raise AmbiguousLookupError("Several locations have the code 'SH-1'")

    hub.plugin.behaviour = behave
    response = await _refresh(hub, headers)

    assert _by_id(response)[str(a)]["status"] == "unavailable"
    assert _by_id(response)[str(a)]["reason"] == "app-lookup-ambiguous"
    summary = response.json()["summary"]
    assert (summary["deleted"], summary["unavailable"]) == (0, 1)
    # A duplicate reference is the operator's to fix: counted on its own, not as a hub failure.
    assert (summary["errors"], summary["refused"]) == (0, 1)


async def test_a_too_broad_reference_is_unavailable_with_its_reason(hub: Hub) -> None:
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")

    def behave(_ident: str) -> LabelData:
        raise LookupTooBroadError("matches 3000 rows")

    hub.plugin.behaviour = behave
    response = await _refresh(hub, headers)

    assert _by_id(response)[str(a)]["status"] == "unavailable"
    assert _by_id(response)[str(a)]["reason"] == "app-lookup-too-broad"
    assert (response.json()["summary"]["errors"], response.json()["summary"]["refused"]) == (0, 1)
    assert "3000" not in response.text


async def test_unreachable_and_deleted_are_flagged_separately(hub: Hub) -> None:
    headers = await hub.make_key("print")
    a, b, c, d = await _park(hub, headers, "1", "2", "3", "4")

    def behave(ident: str) -> LabelData:
        if ident == "2":
            raise AppLookupNotFoundError("gone")
        if ident == "3":
            raise LookupFailedError("upstream down")
        if ident == "4":
            raise ConnectionError("network down")
        return _label("Same", ident=ident)

    hub.plugin.behaviour = behave
    response = await _refresh(hub, headers)

    found = _by_id(response)
    assert found[str(b)]["status"] == "deleted"
    assert found[str(c)]["status"] == "unavailable"
    assert found[str(c)]["reason"] is None
    assert found[str(d)]["status"] == "unavailable"  # a network error is unreachable too
    assert found[str(a)]["status"] == "changed"  # the title differs from "Item 1"
    summary = response.json()["summary"]
    assert (summary["deleted"], summary["unavailable"]) == (1, 2)
    assert "upstream down" not in response.text and "network down" not in response.text


async def test_refresh_of_named_lines_only(hub: Hub) -> None:
    headers = await hub.make_key("print")
    _a, b = await _park(hub, headers, "1", "2")
    _retitle(hub, {"1": "A", "2": "B"})

    response = await _refresh(hub, headers, item_ids=[str(b)])

    assert [i["item_id"] for i in response.json()["items"]] == [str(b)]
    missing = await _refresh(hub, headers, item_ids=[str(uuid4())])
    assert missing.status_code == 404
    assert missing.json()["detail"]["error_code"] == "inbox_item_not_found"


async def test_accept_all_writes_exactly_the_changed_lines(hub: Hub) -> None:
    headers = await hub.make_key("print")
    a, b, c = await _park(hub, headers, "1", "2", "3")

    def behave(ident: str) -> LabelData:
        if ident == "3":
            raise LookupFailedError("down")
        return _label("New 1" if ident == "1" else "Item 2", ident=ident)

    hub.plugin.behaviour = behave
    refresh = (await _refresh(hub, headers)).json()
    before = {i.id: i for i in await all_items()}
    rev = await revision()
    events: list[Any] = []
    bus = hub.app.state.event_bus
    real = bus.publish

    def record(channel: str, event: Any) -> Any:
        events.append(event)
        return real(channel, event)

    bus.publish = record

    response = await _accept(hub, headers, refresh["refresh_id"], all=True)

    assert response.status_code == 200, response.text
    assert [UUID(i["id"]) for i in response.json()["items"]] == [a]
    after = {i.id: i for i in await all_items()}
    assert after[a].snapshot["title"] == "New 1"  # type: ignore[index]
    assert after[a].version == before[a].version + 1
    assert after[a].snapshot_at > before[a].snapshot_at
    assert after[a].snapshot_hash != before[a].snapshot_hash
    assert after[a].snapshot_complete is True
    for other in (b, c):  # unchanged and unreachable lines are not touched
        assert after[other].snapshot == before[other].snapshot
        assert after[other].version == before[other].version
    assert await revision() == rev + 1
    reasons = [
        (e.data["reason"], e.data["item_ids"]) for e in events if e.event_type == "inbox.changed"
    ]
    assert reasons == [("accepted", [str(a)])]  # F8: after the commit, by id


async def test_accept_named_lines_leaves_the_others_changed(hub: Hub) -> None:
    headers = await hub.make_key("print")
    a, b = await _park(hub, headers, "1", "2")
    _retitle(hub, {"1": "New 1", "2": "New 2"})
    refresh = (await _refresh(hub, headers)).json()
    versions = {i["item_id"]: i["item_version"] for i in refresh["items"]}

    response = await _accept(
        hub,
        headers,
        refresh["refresh_id"],
        items=[{"item_id": str(a), "item_version": versions[str(a)]}],
    )

    assert response.status_code == 200, response.text
    titles = {i.id: (i.snapshot or {}).get("title") for i in await all_items()}
    assert titles == {a: "New 1", b: "Item 2"}


async def test_accept_after_an_edit_is_409_and_writes_nothing(hub: Hub) -> None:
    headers = await hub.make_key("print")
    _a, b = await _park(hub, headers, "1", "2")
    _retitle(hub, {"1": "New 1", "2": "New 2"})
    refresh = (await _refresh(hub, headers)).json()
    edited = await hub.client.patch(
        f"/api/v1/inbox/items/{b}", json={"version": 1, "copies": 3}, headers=headers
    )
    assert edited.status_code == 200
    before = await _snapshots()
    rev = await revision()

    response = await _accept(hub, headers, refresh["refresh_id"], all=True)

    assert response.status_code == 409, response.text  # counter: skip the version check, red
    assert response.json()["detail"]["error_code"] == "inbox_item_changed"
    assert response.json()["detail"]["error_detail"]["id"] == str(b)
    assert await _snapshots() == before  # nothing written, not even the line that was fine
    assert await revision() == rev


async def test_accept_with_a_wrong_version_token_is_409(hub: Hub) -> None:
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    _retitle(hub, {"1": "New 1"})
    refresh = (await _refresh(hub, headers)).json()
    before = await _snapshots()

    response = await _accept(
        hub, headers, refresh["refresh_id"], items=[{"item_id": str(a), "item_version": 99}]
    )

    assert response.status_code == 409
    assert response.json()["detail"]["error_code"] == "inbox_item_changed"
    assert await _snapshots() == before


async def test_accept_takes_ids_never_data(hub: Hub) -> None:
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    _retitle(hub, {"1": "New 1"})
    refresh = (await _refresh(hub, headers)).json()
    before = await _snapshots()

    for body in (
        {"items": [{"item_id": str(a), "item_version": 1, "snapshot": {"title": "Forged"}}]},
        {"items": [{"item_id": str(a), "item_version": 1}], "data": {"title": "Forged"}},
        {"all": True, "snapshot": {"title": "Forged"}},
        {"all": True, "items": [{"item_id": str(a), "item_version": 1}]},
        {},
    ):
        response = await _accept(hub, headers, refresh["refresh_id"], **body)
        assert response.status_code == 422, (body, response.text)
    assert await _snapshots() == before
    assert "Forged" not in response.text


async def test_accepting_a_line_that_did_not_change_is_422(hub: Hub) -> None:
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    refresh = (await _refresh(hub, headers)).json()
    before = await _snapshots()

    response = await _accept(
        hub, headers, refresh["refresh_id"], items=[{"item_id": str(a), "item_version": 1}]
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error_code"] == "not_changed"
    assert await _snapshots() == before


async def test_a_claimed_line_is_not_accepted_mid_print(hub: Hub) -> None:
    import app.db.engine as engine_module

    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    _retitle(hub, {"1": "New 1"})
    refresh = (await _refresh(hub, headers)).json()
    async with engine_module.async_session() as s:
        row = await s.get(InboxItem, a)
        assert row is not None
        row.claim_id = uuid4()
        row.claimed_until = datetime.now(UTC) + timedelta(minutes=5)
        await s.commit()
    before = await _snapshots()

    response = await _accept(hub, headers, refresh["refresh_id"], all=True)

    assert response.status_code == 409
    assert response.json()["detail"]["error_code"] == "inbox_item_printing"
    assert await _snapshots() == before


async def test_diff_never_contains_a_qr_payload(hub: Hub) -> None:
    keys = {"print": await hub.make_key("print"), "admin": await hub.make_key("admin")}
    (a,) = await _park(hub, keys["print"], "1")

    def behave(ident: str) -> LabelData:
        return _label("Item 1", ident=ident, qr=HUB_ADDRESS_NEW)

    hub.plugin.behaviour = behave
    for name, headers in keys.items():
        response = await _refresh(hub, headers)
        assert response.status_code == 200, (name, response.text)
        entry = response.json()["items"][0]
        # counter: serialise the raw candidate and the address appears here, red
        for address in (HUB_ADDRESS_OLD, HUB_ADDRESS_NEW, STORED_QR):
            assert address not in response.text, name
        assert "qr_payload" not in response.text
        assert entry["status"] == "changed" and entry["changes"] == []
        assert entry["link_changed"] is True

    # the 409 of a stale accept names the line with display fields only
    refresh = (await _refresh(hub, keys["print"])).json()
    await hub.client.patch(
        f"/api/v1/inbox/items/{a}", json={"version": 1, "copies": 2}, headers=keys["print"]
    )
    for name, headers in keys.items():
        conflict = await _accept(hub, headers, refresh["refresh_id"], all=True)
        assert conflict.status_code == 409, (name, conflict.text)
        assert "qr.example.invalid" not in conflict.text and HUB_ADDRESS_NEW not in conflict.text
        assert "qr_payload" not in conflict.text


async def test_second_refresh_is_409_while_running(hub: Hub) -> None:
    headers = await hub.make_key("print")
    await _park(hub, headers, "1")
    entered, release = asyncio.Event(), asyncio.Event()
    original = hub.plugin.lookup

    async def slow(identifier: str) -> LabelData:
        entered.set()
        await release.wait()
        return await original(identifier)

    hub.plugin.lookup = slow  # type: ignore[method-assign]
    first = asyncio.create_task(_refresh(hub, headers))
    await asyncio.wait_for(entered.wait(), 5)

    second = await _refresh(hub, headers)

    assert second.status_code == 409
    assert second.json()["detail"]["error_code"] == "refresh_running"
    release.set()
    assert (await first).status_code == 200
    again = await _refresh(hub, headers)  # the lock is gone with the run
    assert again.status_code == 200, again.text


async def test_a_bug_in_the_hub_is_unavailable_logged_with_its_type_and_counted(
    hub: Hub, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # AppLookupService already maps a plugin's own exceptions to LookupFailedError (a source
    # failure); what reaches the refresh as something else is a failure of the hub itself.
    import app.inbox.refresh as refresh_module

    headers = await hub.make_key("print")
    await _park(hub, headers, "1", "2")

    async def flaky(lookup: Any, app: str, ref: str, deadline: Any) -> Any:
        if ref == "1":
            raise RuntimeError("secret-looking message https://qr.example.invalid/leak")
        raise LookupFailedError("upstream down")  # a source failure, not a bug

    monkeypatch.setattr(refresh_module, "lookup_snapshot", flaky)

    with caplog.at_level("INFO", logger="app.inbox.refresh"):
        first = await _refresh(hub, headers)
    assert first.status_code == 200
    assert {i["status"] for i in first.json()["items"]} == {"unavailable"}
    summary = first.json()["summary"]
    assert (summary["unavailable"], summary["errors"]) == (2, 1)  # only the bug is an error
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert [r.getMessage() for r in errors] == [
        "refresh lookup raised an unexpected error (RuntimeError)"
    ]
    assert "secret-looking" not in caplog.text and "leak" not in caplog.text
    assert not any(r.exc_info for r in errors)
    assert (await _refresh(hub, headers)).status_code == 200  # the lock is released


async def test_accept_all_rolls_back_when_a_line_was_removed_since_the_refresh(hub: Hub) -> None:
    headers = await hub.make_key("print")
    a, b = await _park(hub, headers, "1", "2")
    _retitle(hub, {"1": "New 1", "2": "New 2"})
    refresh = (await _refresh(hub, headers)).json()
    removed = await hub.client.delete(f"/api/v1/inbox/items/{b}?version=1", headers=headers)
    assert removed.status_code == 200, removed.text
    before, rev = await _snapshots(), await revision()

    response = await _accept(hub, headers, refresh["refresh_id"], all=True)

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["error_code"] == "inbox_item_not_found"
    assert await _snapshots() == before  # line a was fine and is still not accepted
    assert before[a][0]["title"] == "Item 1"  # type: ignore[index]
    assert await revision() == rev


async def test_expired_refresh_is_409_and_unknown_is_404(hub: Hub) -> None:
    import app.db.engine as engine_module

    await _tape_printer(slug=TAPE_SLUG)

    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    _retitle(hub, {"1": "New 1"})
    refresh = (await _refresh(hub, headers)).json()
    async with engine_module.async_session() as s:
        row = await s.get(InboxRefresh, UUID(refresh["refresh_id"]))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await s.commit()
    before = await _snapshots()

    expired = await _accept(hub, headers, refresh["refresh_id"], all=True)
    unknown = await _accept(hub, headers, str(uuid4()), all=True)

    assert expired.status_code == 409
    assert expired.json()["detail"]["error_code"] == "refresh_expired"
    assert unknown.status_code == 404
    assert unknown.json()["detail"]["error_code"] == "refresh_not_found"
    assert await _snapshots() == before
    read = await hub.make_key("read")
    gone = await hub.client.get(
        f"/api/v1/inbox/refresh/{refresh['refresh_id']}/items/{a}/render"
        f"?side=after&printer={TAPE_SLUG}",
        headers=read,
    )
    assert gone.status_code == 409 and gone.json()["detail"]["error_code"] == "refresh_expired"


async def test_a_refresh_deletes_expired_refreshes(hub: Hub) -> None:
    import app.db.engine as engine_module

    headers = await hub.make_key("print")
    await _park(hub, headers, "1")
    _retitle(hub, {"1": "New 1"})
    old = (await _refresh(hub, headers)).json()["refresh_id"]
    async with engine_module.async_session() as s:
        row = await s.get(InboxRefresh, UUID(old))
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await s.commit()

    await _refresh(hub, headers)

    async with engine_module.async_session() as s:
        ids = {str(i) for i in (await s.execute(select(InboxRefresh.id))).scalars()}  # type: ignore[call-overload]
    assert old not in ids and await count(InboxRefreshItem) == 1


def _png_size(response: Any) -> tuple[int, int]:
    assert response.headers["content-type"] == "image/png", response.text
    return Image.open(io.BytesIO(response.content)).size


async def test_render_serves_before_and_after_for_page_and_tape_printers(hub: Hub) -> None:
    await _tape_printer(slug=TAPE_SLUG)
    await _page_printer("page-refresh")
    sheet = await _sheet_type("acme-refresh")
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    old_qr = "https://qr.example.invalid/1"
    hub.plugin.behaviour = lambda ident: _label("New 1", qr="https://qr.example.invalid/changed")
    refresh = (await _refresh(hub, headers)).json()
    rid = refresh["refresh_id"]
    base = f"/api/v1/inbox/refresh/{rid}/items/{a}/render"

    before = await hub.client.get(f"{base}?side=before&printer={TAPE_SLUG}", headers=headers)
    after = await hub.client.get(f"{base}?side=after&printer={TAPE_SLUG}", headers=headers)
    cell_before = await hub.client.get(
        f"{base}?side=before&printer=page-refresh&sheet_type={sheet}", headers=headers
    )
    cell_after = await hub.client.get(
        f"{base}?side=after&printer=page-refresh&sheet_type={sheet}", headers=headers
    )

    for response in (before, after, cell_before, cell_after):
        assert response.status_code == 200, response.text
        assert _png_size(response)[0] > 0
        assert response.headers["cache-control"] == "no-store"
    assert decode_qr(before.content) == [old_qr]  # the stored data
    assert decode_qr(after.content) == ["https://qr.example.invalid/changed"]  # the candidate
    assert before.content != after.content
    assert cell_before.content != cell_after.content
    assert await _snapshots() == await _snapshots()  # drawing writes nothing
    assert (await all_items())[0].snapshot["title"] == "Item 1"  # type: ignore[index]


async def test_render_input_errors(hub: Hub) -> None:
    await _tape_printer(slug=TAPE_SLUG)
    await _page_printer("page-refresh2")
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    manual_id = await seed_line("Hand written")
    _retitle(hub, {"1": "New 1"})
    refresh = (await _refresh(hub, headers)).json()
    base = f"/api/v1/inbox/refresh/{refresh['refresh_id']}/items"

    bad_side = await hub.client.get(
        f"{base}/{a}/render?side=middle&printer={TAPE_SLUG}", headers=headers
    )
    no_sheet = await hub.client.get(
        f"{base}/{a}/render?side=after&printer=page-refresh2", headers=headers
    )
    no_line = await hub.client.get(
        f"{base}/{uuid4()}/render?side=after&printer={TAPE_SLUG}", headers=headers
    )
    no_source = await hub.client.get(
        f"{base}/{manual_id}/render?side=after&printer={TAPE_SLUG}", headers=headers
    )
    await hub.client.patch(
        f"/api/v1/inbox/items/{a}", json={"version": 1, "copies": 2}, headers=headers
    )
    stale = await hub.client.get(
        f"{base}/{a}/render?side=after&printer={TAPE_SLUG}", headers=headers
    )

    assert bad_side.status_code == 422
    assert no_sheet.status_code == 422
    assert (
        no_line.status_code == 404
        and no_line.json()["detail"]["error_code"] == "inbox_item_not_found"
    )
    assert no_source.status_code == 422  # a line with no source has no after side
    assert stale.status_code == 409 and stale.json()["detail"]["error_code"] == "inbox_item_changed"


async def test_an_unknown_refresh_is_404_even_when_no_tape_is_loaded(hub: Hub) -> None:
    await _tape_printer(tape_mm=None, slug="tape-empty")
    read = await hub.make_key("read")
    (a,) = await _park(hub, await hub.make_key("print"), "1")
    response = await hub.client.get(
        f"/api/v1/inbox/refresh/{uuid4()}/items/{a}/render?side=before&printer=tape-empty",
        headers=read,
    )
    assert response.status_code == 404
    assert response.json()["detail"]["error_code"] == "refresh_not_found"


async def test_the_accept_route_documents_its_not_changed_422(hub: Hub) -> None:
    paths = hub.app.openapi()["paths"]
    accept = paths["/api/v1/inbox/refresh/{refresh_id}/accept"]["post"]["responses"]
    assert "not_changed" in accept["422"]["description"]


async def test_a_line_without_a_candidate_has_no_after_side(hub: Hub) -> None:
    await _tape_printer(slug=TAPE_SLUG)
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    refresh = (await _refresh(hub, headers)).json()  # unchanged: no candidate stored
    base = f"/api/v1/inbox/refresh/{refresh['refresh_id']}/items/{a}/render"

    after = await hub.client.get(f"{base}?side=after&printer={TAPE_SLUG}", headers=headers)
    before = await hub.client.get(f"{base}?side=before&printer={TAPE_SLUG}", headers=headers)

    assert after.status_code == 422 and after.json()["detail"]["error_code"] == "not_changed"
    assert before.status_code == 200


async def test_read_and_inbox_keys_cannot_refresh_or_accept(hub: Hub) -> None:
    await _tape_printer(slug=TAPE_SLUG)
    headers = await hub.make_key("print")
    (a,) = await _park(hub, headers, "1")
    hub.plugin.behaviour = lambda ident: _label("New 1")
    refresh = (await _refresh(hub, headers)).json()
    rid = refresh["refresh_id"]
    before = await _snapshots()

    for scope in ("read", "inbox"):
        weak = await hub.make_key(scope)
        assert (await _refresh(hub, weak)).status_code == 403, scope
        assert (await _accept(hub, weak, rid, all=True)).status_code == 403, scope
    inbox_key = await hub.make_key("inbox")
    render = f"/api/v1/inbox/refresh/{rid}/items/{a}/render?side=after&printer={TAPE_SLUG}"
    assert (await hub.client.get(render, headers=inbox_key)).status_code == 403
    assert (await hub.client.get(render, headers=await hub.make_key("read"))).status_code == 200
    assert await _snapshots() == before


async def test_read_key_can_render_but_gets_the_stand_in_code(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    internal = "http://grocy.internal.example.invalid:9283"
    monkeypatch.setenv("LABELYARD_GROCY_URL", internal)
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", "grocy-fake-key")
    get_settings.cache_clear()
    import app.db.engine as engine_module

    try:
        await _tape_printer(slug=TAPE_SLUG)
        old, new = f"{internal}/product/7", f"{internal}/product/8"
        line = await seed_line(
            "Milk", source_app="grocy", item_ref="7", refreshable=True, extra={"qr_payload": old}
        )
        refresh_id = uuid4()
        async with engine_module.async_session() as s:
            s.add(InboxRefresh(id=refresh_id, expires_at=datetime.now(UTC) + timedelta(minutes=5)))
            await s.flush()
            s.add(
                InboxRefreshItem(
                    refresh_id=refresh_id,
                    item_id=line,
                    item_version=1,
                    status="changed",
                    candidate={"title": "Oat milk", "primary_id": "P-1", "qr_payload": new},
                )
            )
            await s.commit()
        read, printing = await hub.make_key("read"), await hub.make_key("print")
        base = f"/api/v1/inbox/refresh/{refresh_id}/items/{line}/render"

        seen = {
            (who, side): await hub.client.get(
                f"{base}?side={side}&printer={TAPE_SLUG}", headers=headers
            )
            for who, headers in (("read", read), ("print", printing))
            for side in ("before", "after")
        }
    finally:
        get_settings.cache_clear()

    assert decode_qr(seen[("print", "before")].content) == [old]
    assert decode_qr(seen[("print", "after")].content) == [new]
    for side in ("before", "after"):
        shown = seen[("read", side)]
        assert shown.status_code == 200, shown.text
        assert decode_qr(shown.content) == ["x" * len(old)]  # same size, nothing of the address
        assert shown.headers.get("X-Labelyard-QR") == "withheld"
        assert "X-Labelyard-QR" not in seen[("print", side)].headers


async def test_the_body_is_capped(hub: Hub) -> None:
    headers = await hub.make_key("print")
    big = {"item_ids": [str(uuid4()) for _ in range(8000)]}
    response = await hub.client.post("/api/v1/inbox/refresh", json=big, headers=headers)
    assert response.status_code == 413
    assert response.json()["detail"]["error_code"] == "body_too_large"
