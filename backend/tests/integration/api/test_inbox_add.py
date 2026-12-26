# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""POST /api/v1/inbox/items (P3 Task 6, spec 8.2): lookups, idempotency, limits, errors."""

from __future__ import annotations

import asyncio
import json
from typing import Any, cast
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import pytest
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_inbox
from app.inbox import idempotency as idem
from app.inbox.service import add_label_line as service_add_label_line
from app.models.inbox import InboxIdempotency, InboxItem
from app.schemas.label_data import LabelData
from app.services.errors import (
    AmbiguousLookupError,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
    LookupTooBroadError,
)
from app.services.lookup_service import LookupFailedError

from tests.integration.api.inbox_support import (
    FAKE_APP,
    LAYOUT,
    all_items,
    count,
    item,
    manual,
    revision,
    seed_line,
)

pytestmark = pytest.mark.asyncio

KEY = "evt-" + "k" * 12  # a made-up idempotency key
UPSTREAM_SECRET = "https://snipe.internal.example.invalid/api/v1/hardware/9?token=abc123"


async def _set_max_items(hub: Any, value: int) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"inbox.max_items": value})


def _error(response: httpx.Response) -> dict[str, Any]:
    detail: dict[str, Any] = response.json()["detail"]
    return detail


# --------------------------------------------------------------------------- lookups


async def test_lookup_add_stores_the_looked_up_snapshot(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox", name="fridge-bot")
    response = await inbox_hub.post([item("17", copies=2)], headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert inbox_hub.plugin.calls == ["17"]  # the plugin was asked once
    assert body["revision"] == await revision()
    assert body["results"] == [
        {
            "index": 0,
            "outcome": "parked",
            "item_id": body["results"][0]["item_id"],
            "duplicate": False,
        }
    ]
    [line] = await all_items()
    assert str(line.id) == body["results"][0]["item_id"]
    assert (line.source_app, line.item_ref, line.refreshable) == (FAKE_APP, "17", True)
    assert line.snapshot_complete is True
    assert line.copies == 2
    assert line.snapshot is not None
    assert line.snapshot["title"] == "Item 17"
    assert line.snapshot["qr_payload"] == "https://qr.example.invalid/17"
    assert line.layout == LAYOUT


async def test_data_only_add_is_manual(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    response = await inbox_hub.post([manual("Spice jar")], headers)
    assert response.status_code == 200, response.text
    [line] = await all_items()
    assert (line.source_app, line.item_ref, line.refreshable) == ("manual", None, False)
    assert line.snapshot is not None and line.snapshot["title"] == "Spice jar"
    assert inbox_hub.plugin.calls == []


async def test_identical_lines_merge_their_copies(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    first = (await inbox_hub.post([manual("Same", copies=2)], headers)).json()
    second = (await inbox_hub.post([manual("Same", copies=3, idempotency_key=KEY)], headers)).json()
    assert second["results"][0]["outcome"] == "merged"
    assert second["results"][0]["item_id"] == first["results"][0]["item_id"]
    [line] = await all_items()
    assert line.copies == 5


# --------------------------------------------------------------------------- origin (F2)


async def test_origin_is_api_with_the_key_name_for_a_key(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox", name="fridge-bot")
    await inbox_hub.post([manual("From a key")], headers)
    [line] = await all_items()
    assert (line.origin, line.origin_detail) == ("api", "fridge-bot")


@pytest.mark.parametrize("source", ["session", "pangolin-sso", "pangolin-bypass"])
async def test_origin_is_ui_for_a_session_sso_or_bypass(inbox_hub, source: str) -> None:
    context = AuthContext(
        source=source,  # type: ignore[arg-type]
        scope="inbox",  # SSO and bypass arrive with the required scope
        api_key_id=uuid4() if source == "session" else None,
        ip="127.0.0.1",
        user=None if source == "pangolin-bypass" else "alice",
    )
    inbox_hub.app.dependency_overrides[require_inbox] = lambda: context
    try:
        response = await inbox_hub.client.post(
            "/api/v1/inbox/items", json={"items": [manual("From a person")]}
        )
    finally:
        inbox_hub.app.dependency_overrides.pop(require_inbox, None)
    assert response.status_code == 200, response.text
    [line] = await all_items()
    assert (line.origin, line.origin_detail) == ("ui", None)


async def test_inbox_key_can_add_but_not_read(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    assert (await inbox_hub.post([manual("Enqueued")], headers)).status_code == 200
    assert (await inbox_hub.client.get("/api/v1/inbox", headers=headers)).status_code == 403
    assert await count(InboxItem) == 1


async def test_read_print_and_admin_keys_can_add(inbox_hub) -> None:
    for scope in ("read", "print", "admin"):
        headers = await inbox_hub.make_key(scope)
        response = await inbox_hub.post([manual(f"By {scope}")], headers)
        assert response.status_code == 200, (scope, response.text)


# --------------------------------------------------------------------------- idempotency


async def test_same_key_twice_is_one_line(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    first = (await inbox_hub.post([item("17", idempotency_key=KEY)], headers)).json()
    second = (await inbox_hub.post([item("17", idempotency_key=KEY)], headers)).json()
    assert first["results"][0]["duplicate"] is False
    assert second["results"][0]["duplicate"] is True
    assert second["results"][0]["item_id"] == first["results"][0]["item_id"]
    assert await count(InboxItem) == 1
    assert inbox_hub.plugin.calls == ["17"]  # the retry made no upstream call
    [line] = await all_items()
    assert line.copies == 1


async def test_the_idempotency_key_header_equals_the_item_key(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    first = await inbox_hub.post([manual("Hdr")], {**headers, "Idempotency-Key": KEY})
    second = await inbox_hub.post([manual("Hdr")], {**headers, "Idempotency-Key": KEY})
    assert second.json()["results"][0]["duplicate"] is True
    assert second.json()["results"][0]["item_id"] == first.json()["results"][0]["item_id"]
    # The same key sent in the body is the same record.
    third = await inbox_hub.post([manual("Hdr", idempotency_key=KEY)], headers)
    assert third.json()["results"][0]["duplicate"] is True
    assert await count(InboxItem) == 1


async def test_the_header_needs_a_single_item_and_agrees_with_the_body(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    many = await inbox_hub.post([manual("A"), manual("B")], {**headers, "Idempotency-Key": KEY})
    assert many.status_code == 422
    clash = await inbox_hub.post(
        [manual("A", idempotency_key="other-key")], {**headers, "Idempotency-Key": KEY}
    )
    assert clash.status_code == 422
    assert KEY not in many.text + clash.text
    assert await count(InboxItem) == 0


async def test_two_parallel_requests_with_the_same_key_make_one_line(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    one, two = await asyncio.gather(
        inbox_hub.post([item("17", idempotency_key=KEY)], headers),
        inbox_hub.post([item("17", idempotency_key=KEY)], headers),
    )
    assert (one.status_code, two.status_code) == (200, 200), (one.text, two.text)
    flags = sorted(r.json()["results"][0]["duplicate"] for r in (one, two))
    assert flags == [False, True]
    assert one.json()["results"][0]["item_id"] == two.json()["results"][0]["item_id"]
    assert await count(InboxItem) == 1
    assert await count(InboxIdempotency) == 1
    [line] = await all_items()
    assert line.copies == 1  # the loser did not merge its copy into the winner's line


async def test_a_lost_idempotency_race_rolls_back_and_answers_as_a_replay(inbox_hub) -> None:
    """The record appears between the re-check and ``remember``: nothing of the loser stays."""
    headers = await inbox_hub.make_key("inbox")
    first = (await inbox_hub.post([manual("Raced", idempotency_key=KEY)], headers)).json()
    real_lookup = idem.lookup
    misses = {"left": 2}  # the pre-check and the first in-transaction re-check see nothing

    async def blind(*args: Any, **kwargs: Any) -> Any:
        if misses["left"] > 0:
            misses["left"] -= 1
            return None
        return await real_lookup(*args, **kwargs)

    with patch("app.api.routes.inbox.lookup", blind):
        second = await inbox_hub.post([manual("Raced", idempotency_key=KEY)], headers)
    assert second.status_code == 200, second.text
    result = second.json()["results"][0]
    assert result["duplicate"] is True
    assert result["item_id"] == first["results"][0]["item_id"]
    [line] = await all_items()
    assert line.copies == 1  # the merge of the lost attempt was rolled back
    assert await count(InboxIdempotency) == 1


async def test_same_key_other_body_is_409_naming_only_the_index(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    await inbox_hub.post([manual("First body", idempotency_key=KEY)], headers)
    response = await inbox_hub.post(
        [
            manual("Fine", idempotency_key="other-" + KEY),
            manual("Second body", idempotency_key=KEY),
        ],
        headers,
    )
    assert response.status_code == 409
    detail = _error(response)
    assert detail["error_code"] == "idempotency_conflict"
    assert detail["error_detail"] == {"index": 1}
    assert KEY not in response.text
    assert "Second body" not in response.text
    assert await count(InboxItem) == 1  # the fine item of the refused request was not stored


async def test_keyless_repeat_within_60s_is_a_duplicate(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    first = (await inbox_hub.post([item("17")], headers)).json()
    second = (await inbox_hub.post([item("17")], headers)).json()
    assert second["results"][0]["duplicate"] is True
    assert second["results"][0]["item_id"] == first["results"][0]["item_id"]
    assert await count(InboxItem) == 1
    [line] = await all_items()
    assert line.copies == 1
    other = await inbox_hub.make_key("inbox")  # another caller is not the same caller
    third = (await inbox_hub.post([item("17")], other)).json()
    assert third["results"][0]["duplicate"] is False


# --------------------------------------------------------------------------- source down


async def test_source_down_with_display_data_parks_incomplete(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = LookupFailedError(UPSTREAM_SECRET)
    response = await inbox_hub.post([item("17", data={"title": "Milk 1 l"})], headers)
    assert response.status_code == 200, response.text
    [line] = await all_items()
    assert line.snapshot is not None and line.snapshot["title"] == "Milk 1 l"
    assert line.snapshot_complete is False
    assert (line.refreshable, line.item_ref, line.source_app) == (True, "17", FAKE_APP)


async def test_a_deadline_overrun_counts_as_source_down(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = LookupDeadlineError()
    parked = await inbox_hub.post([item("17", data={"title": "Milk"})], headers)
    assert parked.status_code == 200
    refused = await inbox_hub.post([item("18")], headers)
    assert refused.status_code == 503


async def test_source_down_reference_only_is_503_and_stores_nothing(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")

    def flaky(identifier: str) -> LabelData:
        if identifier == "down":
            raise LookupFailedError(UPSTREAM_SECRET)
        return LabelData(source_app=FAKE_APP, title="Fine", primary_id=identifier)

    inbox_hub.plugin.behaviour = flaky
    response = await inbox_hub.post([item("ok"), item("down")], headers)
    assert response.status_code == 503
    assert response.headers["retry-after"] == "30"
    detail = _error(response)
    assert detail["error_code"] == "integration_unavailable"
    assert detail["error_detail"] == {"item_index": 1}
    assert UPSTREAM_SECRET not in response.text
    assert await count(InboxItem) == 0  # all or nothing, the first item included
    assert await revision() == 0


@pytest.mark.parametrize(
    "failure",
    [LookupFailedError(UPSTREAM_SECRET), httpx.ConnectError(UPSTREAM_SECRET)],
    ids=["upstream-error", "network-error"],
)
async def test_upstream_and_network_errors_map_to_503_with_a_fixed_message(
    inbox_hub, failure: Exception
) -> None:
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = failure
    response = await inbox_hub.post([item("17")], headers)
    assert response.status_code == 503
    assert _error(response)["error_code"] == "integration_unavailable"
    assert _error(response)["error_message"] == "The integration could not be reached."
    assert "snipe" not in response.text and "abc123" not in response.text


async def test_unknown_item_is_404_with_the_item_index(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = AppLookupNotFoundError("asset 42 not found")
    response = await inbox_hub.post([manual("Fine"), item("42", data={"title": "x"})], headers)
    assert response.status_code == 404  # not found is not "down": display data does not park it
    detail = _error(response)
    assert detail["error_code"] == "app-lookup-not-found"
    assert detail["error_detail"] == {"item_index": 1}
    assert await count(InboxItem) == 0


@pytest.mark.parametrize("scope", ["read", "print", "admin"])
async def test_an_ambiguous_reference_is_409_and_never_parks_display_data(
    inbox_hub, scope: str
) -> None:
    headers = await inbox_hub.make_key(scope)
    inbox_hub.plugin.behaviour = AmbiguousLookupError(
        UPSTREAM_SECRET,
        candidates=[{"id": 4, "name": "SH-1"}, {"id": 5, "name": "SH-1 - B"}],
        total=2,
    )
    response = await inbox_hub.post([item("SH-1", data={"title": "x"})], headers)
    assert response.status_code == 409  # not "down": display data must not park a duplicate code
    detail = _error(response)
    assert detail["error_code"] == "app-lookup-ambiguous"
    assert detail["error_detail"] == {
        "item_index": 0,
        "candidates": [{"id": 4, "name": "SH-1"}, {"id": 5, "name": "SH-1 - B"}],
        "total": 2,
    }
    assert UPSTREAM_SECRET not in response.text
    assert await count(InboxItem) == 0


async def test_an_inbox_key_learns_nothing_about_an_ambiguous_reference(inbox_hub) -> None:
    """The ``inbox`` scope adds and reads nothing (ADR 0076): no name, no id, no count."""
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = AmbiguousLookupError(
        UPSTREAM_SECRET,
        candidates=[{"id": 4, "name": "SH-1"}, {"id": 5, "name": "SH-1 - B"}],
        total=2,
    )
    response = await inbox_hub.post([manual("Fine"), item("17")], headers)
    assert response.status_code == 409
    detail = _error(response)
    assert detail["error_code"] == "app-lookup-ambiguous"
    assert detail["error_detail"] == {"item_index": 1}
    assert "SH-1" not in response.text
    assert await count(InboxItem) == 0


async def test_a_too_broad_reference_is_422_with_its_own_code(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = LookupTooBroadError(UPSTREAM_SECRET)
    response = await inbox_hub.post([item("S", data={"title": "x"})], headers)
    assert response.status_code == 422
    assert _error(response)["error_code"] == "app-lookup-too-broad"
    assert UPSTREAM_SECRET not in response.text
    assert await count(InboxItem) == 0


async def test_unconfigured_integration_is_503_integration_not_configured(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    inbox_hub.plugin.behaviour = IntegrationNotConfiguredError("Fake is not configured")
    response = await inbox_hub.post([item("17", data={"title": "x"})], headers)
    assert response.status_code == 503
    assert _error(response)["error_code"] == "integration_not_configured"
    assert "Retry-After" not in response.headers
    assert await count(InboxItem) == 0


async def test_unknown_app_is_422(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    body = {"layout": LAYOUT, "lookup": {"app": "nosuchapp", "identifier": "1"}}
    response = await inbox_hub.post([body | {"data": {"title": "x"}}], headers)
    assert response.status_code == 422  # display data does not park an unknown app either
    assert _error(response)["error_code"] == "integration_unknown_app"
    assert await count(InboxItem) == 0


# --------------------------------------------------------------------------- limits


async def test_inbox_full_is_409_and_stores_nothing(inbox_hub) -> None:
    headers = await inbox_hub.make_key("admin")  # held by the total only, no key share
    await _set_max_items(inbox_hub, 3)
    await seed_line("Already there", copies=1)
    response = await inbox_hub.post([manual("Fits"), manual("Does not", copies=2)], headers)
    assert response.status_code == 409
    detail = _error(response)
    assert detail["error_code"] == "inbox_full"
    assert detail["error_detail"] == {"labels": 2, "max": 3}
    assert await count(InboxItem) == 1
    assert await revision() == 1  # only the seeded line


async def test_two_concurrent_adds_at_499_labels_cannot_both_pass(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    for n in range(49):
        await seed_line(f"Bulk {n}", copies=10)
    await seed_line("Bulk last", copies=9)  # 499 labels
    one, two = await asyncio.gather(
        inbox_hub.post([manual("Racer one")], headers),
        inbox_hub.post([manual("Racer two")], headers),
    )
    assert sorted((one.status_code, two.status_code)) == [200, 409], (one.text, two.text)
    assert sum(i.copies for i in await all_items()) == 500


# --------------------------------------------------------------------------- atomicity


async def test_a_failure_between_line_and_record_leaves_nothing(inbox_hub_500) -> None:
    hub = inbox_hub_500
    headers = await hub.make_key("inbox")

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the record could not be stored")

    with patch("app.api.routes.inbox.remember", broken):
        response = await hub.post([manual("Atomic", idempotency_key=KEY)], headers)
    assert response.status_code == 500
    assert await count(InboxItem) == 0  # one transaction: no line without its record
    assert await count(InboxIdempotency) == 0
    assert await revision() == 0
    retry = await hub.post([manual("Atomic", idempotency_key=KEY)], headers)
    assert retry.status_code == 200
    assert retry.json()["results"][0]["duplicate"] is False


# --------------------------------------------------------------------------- the answer


async def test_answer_never_contains_the_snapshot(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    response = await inbox_hub.post([item("17"), manual("Secret inventory title")], headers)
    assert response.status_code == 200
    raw = response.text
    for forbidden in ("Item 17", "ID-17", "qr.example", "Secret inventory title", "snapshot"):
        assert forbidden not in raw
    assert set(json.loads(raw)) == {"revision", "results"}
    assert set(json.loads(raw)["results"][0]) == {"index", "outcome", "item_id", "duplicate"}
    UUID(json.loads(raw)["results"][0]["item_id"])


async def test_hostile_text_is_stored_bounded_and_listed_as_text(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    read = await inbox_hub.make_key("read")
    titles = [
        "<script>alert(1)</script><img src=x onerror=alert(2)>",
        "nul\x00byte",
        "rtl‮override",
        "x" * 500,
        "emoji \U0001f9c3\U0001f600" * 20,
    ]
    for n, title in enumerate(titles):
        response = await inbox_hub.post([manual(title)], headers)
        assert response.status_code == 200, (n, response.text)
    listed = (await inbox_hub.client.get("/api/v1/inbox", headers=read)).json()["items"]
    assert [i["title"] for i in listed] == titles  # unchanged and unescaped, as data
    assert all(len(i["title"]) <= 512 for i in listed)
    too_long = await inbox_hub.post([manual("y" * 513)], headers)
    assert too_long.status_code == 422  # the bound holds
    assert await count(InboxItem) == len(titles)


async def test_lookup_over_the_bounds_is_clipped_not_a_500(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")

    def big(identifier: str) -> LabelData:
        return LabelData(
            source_app=FAKE_APP,
            title="T" * 5000,
            primary_id=identifier,
            secondary=tuple(f"line {n}" for n in range(40)),
        )

    inbox_hub.plugin.behaviour = big
    response = await inbox_hub.post([item("17")], headers)
    assert response.status_code == 200, response.text
    [line] = await all_items()
    assert line.snapshot is not None
    assert len(line.snapshot["title"]) <= 512
    assert len(line.snapshot["secondary"]) <= 10


async def test_a_wrong_typed_upstream_value_is_coerced_not_a_500(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    broken = LabelData.model_construct(
        source_app=FAKE_APP, title=12345, primary_id="x", secondary=("a", None)
    )

    async def garbage(*args: Any, **kwargs: Any) -> LabelData:
        return broken

    with patch("app.api.routes.inbox.lookup_snapshot", garbage):
        response = await inbox_hub.post([item("17")], headers)
    assert response.status_code == 200, response.text
    [line] = await all_items()
    assert line.snapshot is not None
    assert line.snapshot["title"] == "12345" and line.snapshot["secondary"] == ["a"]


async def test_an_upstream_value_that_cannot_be_stored_is_422_not_a_500(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    broken = LabelData.model_construct(source_app=FAKE_APP, title="x", swatch="not a swatch")

    async def garbage(*args: Any, **kwargs: Any) -> LabelData:
        return broken

    with patch("app.api.routes.inbox.lookup_snapshot", garbage):
        response = await inbox_hub.post([item("17")], headers)
    assert response.status_code == 422
    assert _error(response)["error_code"] == "invalid_request"
    assert await count(InboxItem) == 0


async def test_the_read_transaction_ends_before_the_upstream_lookup(inbox_hub) -> None:
    """A lookup that takes seconds must not hold the pre-check's WAL snapshot open."""
    from sqlalchemy.ext.asyncio import AsyncSession

    headers = await inbox_hub.make_key("inbox")
    seen: list[str] = []
    original = AsyncSession.rollback

    async def spy(self: AsyncSession) -> None:
        seen.append("rollback")
        await original(self)

    def lookup_behaviour(identifier: str) -> LabelData:
        seen.append("lookup")
        return LabelData(source_app=FAKE_APP, title=f"Item {identifier}")

    inbox_hub.plugin.behaviour = lookup_behaviour
    with patch.object(AsyncSession, "rollback", spy):
        response = await inbox_hub.post([item("17", idempotency_key=KEY)], headers)
    assert response.status_code == 200, response.text
    assert "lookup" in seen and "rollback" in seen
    assert seen.index("rollback") < seen.index("lookup")


async def test_a_failing_commit_is_rolled_back_by_the_write_block(inbox_hub_500) -> None:
    """The commit inside the write block fails; the block rolls that session back.

    Only the request's own session is watched: the app's background tasks (expiry, call log) run
    on other sessions in the same process and also take the write lock and commit, so a flag
    that is global to the process was set by them before the request got to its commit (the CI
    failure this replaces). The request's session is the one that inserts the line.
    """
    import app.api.routes.inbox as inbox_routes
    from sqlalchemy.ext.asyncio import AsyncSession

    hub = inbox_hub_500
    headers = await hub.make_key("inbox")
    original_commit, original_rollback = AsyncSession.commit, AsyncSession.rollback
    original_add = service_add_label_line
    request_sessions: set[int] = set()
    rollbacks_after_insert: list[int] = []

    async def recording_add(session: AsyncSession, *args: Any, **kwargs: Any) -> Any:
        request_sessions.add(id(session))  # only the inbox add route calls this
        return await original_add(session, *args, **kwargs)

    async def failing_commit(self: AsyncSession) -> None:
        if id(self) in request_sessions:  # the commit inside the write block
            raise RuntimeError("commit failed")
        await original_commit(self)

    async def spy_rollback(self: AsyncSession) -> None:
        if id(self) in request_sessions:
            rollbacks_after_insert.append(id(self))
        await original_rollback(self)

    with (
        patch.object(inbox_routes, "add_label_line", recording_add),
        patch.object(AsyncSession, "commit", failing_commit),
        patch.object(AsyncSession, "rollback", spy_rollback),
    ):
        response = await hub.post([manual("Commit fails")], headers)
    assert response.status_code == 500
    assert request_sessions, "the request never reached the insert"
    assert rollbacks_after_insert  # the block rolled the failed commit back
    assert await count(InboxItem) == 0


async def test_a_recorded_outcome_is_looked_up_one_way_for_every_write_path(
    inbox_hub_500,
) -> None:
    """``_recorded`` is the one lookup/conflict step of the add and import routes."""
    import app.db.engine as engine_module
    from app.api.routes.inbox import _recorded
    from app.inbox.idempotency import remember
    from fastapi import HTTPException

    async with engine_module.async_session() as s:
        assert await _recorded(s, 3, None, "h") is None  # a keyless line has no record
        assert await _recorded(s, 3, "c:k", "h") is None  # no record yet
        await remember(s, "c:k", "h", item_id=None, outcome="parked")
        await s.commit()
        hit = await _recorded(s, 3, "c:k", "h")
        assert hit is not None and hit.duplicate is True and hit.outcome == "parked"
        with pytest.raises(HTTPException) as conflict:
            await _recorded(s, 3, "c:k", "other-hash")
        assert conflict.value.status_code == 409
        assert cast("dict[str, Any]", conflict.value.detail)["error_detail"]["index"] == 3


async def test_caller_names_the_key_the_user_or_the_shared_credential() -> None:
    from app.api.routes.inbox import _caller

    def ctx(source: str, key: UUID | None = None, user: str | None = None) -> AuthContext:
        return AuthContext(source=source, scope="inbox", api_key_id=key, ip="127.0.0.1", user=user)  # type: ignore[arg-type]

    key_id = uuid4()
    assert _caller(ctx("api-key", key=key_id)) == str(key_id)
    assert _caller(ctx("session", key=key_id)) == str(key_id)  # the key it was minted from
    assert _caller(ctx("pangolin-sso", user="ada")) == "user:ada"
    # One shared credential is one caller: these cannot collide with a key id or a user.
    assert _caller(ctx("pangolin-bypass")) == "pangolin-bypass"
    assert _caller(ctx("bootstrap")) == "bootstrap"


# --------------------------------------------------------------------------- bad requests


async def test_an_image_field_is_refused_422(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    response = await inbox_hub.post(
        [
            {
                "layout": LAYOUT,
                "data": {"title": "Has display data"},  # valid on its own: only `image` is wrong
                "image": {"data": "AAAA", "medium_key": "tape:12"},
            }
        ],
        headers,
    )
    assert response.status_code == 422
    assert "image" not in response.text.replace("invalid_request", "")  # no field name echoed
    assert await count(InboxItem) == 0


async def test_error_bodies_do_not_echo_body_or_key(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    secret_key = "Zq9-never-echo-this-key"
    secret_text = "never-echo-this-title"
    bodies = [
        {"items": [{"layout": LAYOUT, "data": {"title": secret_text}, "bogus": secret_key}]},
        {"items": [{"layout": LAYOUT, "idempotency_key": secret_key + "é"}]},
        {"items": [{"layout": LAYOUT, "copies": 99, "data": {"title": secret_text}}]},
        {"items": [{"layout": {"kind": "catalogue", "layout_id": secret_text}, "data": {}}]},
        {"items": [{"layout": {"kind": "content_type", "content_type": secret_text}, "data": {}}]},
        {"items": []},
    ]
    for body in bodies:
        response = await inbox_hub.client.post("/api/v1/inbox/items", json=body, headers=headers)
        assert response.status_code == 422, (body, response.text)
        assert secret_key not in response.text and secret_text not in response.text
    not_json = await inbox_hub.client.post(
        "/api/v1/inbox/items", content=b'{"items": [' + secret_text.encode(), headers=headers
    )
    assert not_json.status_code == 422 and secret_text not in not_json.text
    unsupported = await inbox_hub.post(
        [{"layout": {"kind": "catalogue", "layout_id": "x"}, "data": {"title": "t"}}], headers
    )
    assert _error(unsupported)["error_code"] == "layout_kind_not_supported"
    bad_layout = await inbox_hub.post(
        [{"layout": {"kind": "content_type", "content_type": "nope"}, "data": {"title": "t"}}],
        headers,
    )
    assert _error(bad_layout)["error_code"] == "invalid_request"
    assert await count(InboxItem) == 0


async def test_an_item_needs_a_lookup_or_data(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    response = await inbox_hub.post([{"layout": LAYOUT}], headers)
    assert response.status_code == 422


async def test_body_over_256_kib_is_413(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    padding = "p" * 300_000
    response = await inbox_hub.client.post(
        "/api/v1/inbox/items",
        content=json.dumps({"items": [manual("Big")], "padding": padding}).encode(),
        headers=headers,
    )
    assert response.status_code == 413
    assert _error(response)["error_code"] == "body_too_large"
    assert await count(InboxItem) == 0


# --------------------------------------------------------------------------- rate limits


async def test_the_per_key_rate_limit_answers_429(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox", rate_limit=2)
    assert (await inbox_hub.post([manual("One")], headers)).status_code == 200
    assert (await inbox_hub.post([manual("Two")], headers)).status_code == 200
    third = await inbox_hub.post([manual("Three")], headers)
    assert third.status_code == 429
    assert _error(third)["error_code"] == "rate_limit_exceeded"
    assert "retry-after" in third.headers
    assert await count(InboxItem) == 2


async def test_lookups_are_charged_to_the_key_with_charge_lookup_fan_out(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox", rate_limit=3)
    # The request's own token pays for the first lookup; two more are charged: the bucket is empty.
    assert (await inbox_hub.post([item("1"), item("2"), item("3")], headers)).status_code == 200
    refused = await inbox_hub.post([manual("Next")], headers)
    assert refused.status_code == 429
    # Without lookups nothing is charged beyond the request's own token.
    fresh = await inbox_hub.make_key("inbox", rate_limit=3)
    for n in range(2):
        assert (await inbox_hub.post([manual(f"Plain {n}")], fresh)).status_code == 200


async def test_a_replay_makes_no_lookup_and_is_not_charged(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox", rate_limit=3)
    body = [item("1", idempotency_key=KEY + "a"), item("2", idempotency_key=KEY + "b")]
    assert (await inbox_hub.post(body, headers)).status_code == 200  # 1 + 1 charged = 2 of 3
    assert (await inbox_hub.post(body, headers)).status_code == 200  # 1 token, no lookups
    assert inbox_hub.plugin.calls == ["1", "2"]


# --------------------------------------------------------------------------- fix round 1


async def test_two_concurrent_identical_keyless_requests_make_one_line(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    one, two = await asyncio.gather(
        inbox_hub.post([manual("Double submit", copies=2)], headers),
        inbox_hub.post([manual("Double submit", copies=2)], headers),
    )
    assert (one.status_code, two.status_code) == (200, 200), (one.text, two.text)
    assert sorted(r.json()["results"][0]["duplicate"] for r in (one, two)) == [False, True]
    assert one.json()["results"][0]["item_id"] == two.json()["results"][0]["item_id"]
    [line] = await all_items()
    assert line.copies == 2  # not merged to 4


async def test_a_failed_first_keyless_request_does_not_poison_the_window(inbox_hub_500) -> None:
    hub = inbox_hub_500
    headers = await hub.make_key("inbox")
    original = hub.app.state  # the window lives on the app state

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the line could not be stored")

    with patch("app.api.routes.inbox.add_label_line", broken):
        failed = await hub.post([manual("Retry me")], headers)
    assert failed.status_code == 500
    retry = await hub.post([manual("Retry me")], headers)
    assert retry.status_code == 200
    assert retry.json()["results"][0]["duplicate"] is False  # the failure was released
    assert original is hub.app.state
    assert await count(InboxItem) == 1


async def test_a_record_without_a_line_answers_as_the_stored_outcome(inbox_hub_500) -> None:
    import app.db.engine as engine_module
    from sqlalchemy import update

    hub = inbox_hub_500
    headers = await hub.make_key("inbox")
    first = await hub.post([manual("Settled", idempotency_key=KEY)], headers)
    assert first.status_code == 200
    async with engine_module.async_session() as s:  # a record that has no line (item_id NULL)
        await s.execute(update(InboxIdempotency).values(item_id=None, outcome="printed"))
        await s.commit()
    again = await hub.post([manual("Settled", idempotency_key=KEY)], headers)
    assert again.status_code == 200, again.text
    result = again.json()["results"][0]
    assert result == {"index": 0, "outcome": "printed", "item_id": None, "duplicate": True}
    assert await count(InboxItem) == 1  # nothing was added, nothing looped


_HOSTILE_QR = "https://evil.example.invalid/phish"
_HOSTILE_ROW_QR = "https://evil-row.example.invalid/phish"


async def test_source_down_fallback_keeps_display_fields_only(inbox_hub) -> None:
    headers = await inbox_hub.make_key("inbox")
    read = await inbox_hub.make_key("read")
    inbox_hub.plugin.behaviour = LookupFailedError(UPSTREAM_SECRET)
    data = {
        "title": "Milk 1 l",
        "primary_id": "P-9",
        "secondary": ["Fridge", "x" * 512],
        "qr_payload": _HOSTILE_QR,
        "items": [{"item": "Row", "qr_payload": _HOSTILE_ROW_QR}],
    }
    response = await inbox_hub.post([item("17", data=data)], headers)
    assert response.status_code == 200, response.text
    [line] = await all_items()
    assert line.snapshot_complete is False and line.refreshable is True
    assert line.snapshot == {
        "title": "Milk 1 l",
        "primary_id": "P-9",
        "secondary": ["Fridge", "x" * 512],
        "items": [],  # no client listing rows
    }
    assert "evil" not in json.dumps(line.snapshot)
    listed = await inbox_hub.client.get("/api/v1/inbox", headers=read)
    assert "evil" not in listed.text
