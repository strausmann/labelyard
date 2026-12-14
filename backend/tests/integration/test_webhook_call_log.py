# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The webhook call log, recording side (P3 Task 16a, spec 9.3, B39, plan review I8).

The real app and lifespan run against the per-test database with a fake integration. Keys, hosts
and addresses are invented; key-shaped values are built at runtime from a fake pattern.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from app.models.webhook_call import WebhookCall
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from tests.integration.api.inbox_support import Hub, manual, running_hub

pytestmark = pytest.mark.asyncio

LABEL = "/api/v1/webhook/grocy/label"
LEGACY_GROCY = "/api/v1/webhook/grocy"
SPOOLMAN = "/api/v1/webhook/spoolman"
INBOX = "/api/v1/inbox/items"
JSON_HEADERS = {"Content-Type": "application/json"}
FAKE_KEY = "lh_pat_" + "z" * 43
SECRET_TOKEN = "tok-" + "s3cr3t" * 4


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


async def _calls() -> list[WebhookCall]:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        rows = await s.execute(select(WebhookCall).order_by(WebhookCall.received_at))  # type: ignore[arg-type]
        return list(rows.scalars())


async def _only_call() -> WebhookCall:
    rows = await _calls()
    assert len(rows) == 1, [(r.route, r.http_status) for r in rows]
    return rows[0]


async def _enable_grocy_label(hub: Hub) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"integrations.grocy.label.enabled": True})


def _dump(call: WebhookCall) -> str:
    return json.dumps(call.model_dump(mode="json"), default=str)


# ---------------------------------------------------------------------- every listed route


async def test_every_listed_route_records_including_rejected_calls_without_a_key_id(
    hub: Hub,
) -> None:
    print_key = await hub.make_key("print", name="grocy-print")
    read_key = await hub.make_key("read")
    inbox_key = await hub.make_key("inbox", rate_limit=1)
    seen: dict[str, int] = {}

    async def go(label: str, *args: Any, **kwargs: Any) -> None:
        response = await hub.client.post(*args, **kwargs)
        seen[label] = response.status_code

    # 503: a valid key, the Grocy label webhook is switched off
    await go("503", LABEL, json={"product": "Oat milk"}, headers=print_key)
    await _enable_grocy_label(hub)
    # 401: no key
    await go("401", LABEL, json={"product": "x"})
    # 403: a read key on a print route
    await go("403", LABEL, json={"product": "x"}, headers=read_key)
    # 415: not JSON
    await go("415", LABEL, content=b"a=b", headers={**print_key, "Content-Type": "text/plain"})
    # 413: refused by the global limit before the app starts
    await go(
        "413",
        LABEL,
        headers={**print_key, "Content-Length": "2097153", **JSON_HEADERS},
    )
    # 422: a body the inbox add does not accept
    await go("422", INBOX, json={"nope": 1}, headers=inbox_key)
    # 429: the second call of a key limited to one a minute
    await go("429", INBOX, json={"nope": 1}, headers=inbox_key)

    assert seen == {
        "503": 503,
        "401": 401,
        "403": 403,
        "415": 415,
        "413": 413,
        "422": 422,
        "429": 429,
    }
    rows = await _calls()
    assert [r.http_status for r in rows] == [503, 401, 403, 415, 413, 422, 429]
    assert {r.route for r in rows} == {"grocy/label", "inbox/items"}
    by_status = {r.http_status: r for r in rows}
    for status in (401, 403, 413):
        assert by_status[status].key_id is None  # refused before a key authenticated
    for status in (503, 415, 422):
        assert by_status[status].key_id is not None  # the key authenticated, the route refused
    assert by_status[413].payload is None
    assert by_status[413].body_size_class == "> 1 MiB"
    assert all(r.outcome for r in rows)
    assert by_status[401].reason == "invalid_token"
    assert by_status[413].reason == "body_too_large"


async def test_legacy_webhook_routes_are_recorded(hub: Hub) -> None:
    await hub.client.post(SPOOLMAN, json={"spool_id": "1"})
    await hub.client.post(LEGACY_GROCY, json={"product_id": "1"})
    rows = await _calls()
    assert [r.route for r in rows] == ["spoolman", "grocy"]
    assert [r.integration for r in rows] == ["spoolman", "grocy"]
    assert all(r.http_status >= 400 for r in rows)


async def test_unknown_webhook_path_is_not_recorded(hub: Hub) -> None:
    key = await hub.make_key("print")
    for path in (
        "/api/v1/webhook/",
        "/api/v1/webhook/nope",
        "/api/v1/webhook/grocy/label/",
        "/api/v1/webhook/grocy/label/extra",
        f"/api/v1/webhook/{FAKE_KEY}",
        "/api/v1/inbox/items/x",
        "/api/v1/inbox/itemsx",
    ):
        await hub.client.post(path, json={}, headers=key)
    assert await _calls() == []


async def test_patch_and_delete_on_inbox_items_are_not_recorded(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    assert (await hub.client.patch(INBOX, json={}, headers=key)).status_code == 405
    assert (await hub.client.delete(INBOX, headers=key)).status_code == 405
    assert (await hub.client.patch(f"{INBOX}/{uuid4()}", json={}, headers=key)).status_code >= 400
    assert (await hub.client.get(LABEL, headers=key)).status_code == 405
    assert await _calls() == []


# ----------------------------------------------------------- I8: only key adds on the inbox


async def test_api_key_adds_are_recorded(hub: Hub) -> None:
    key = await hub.make_key("inbox", name="fridge-bot")
    response = await hub.post([manual("Spice jar")], key)
    assert response.status_code == 200
    call = await _only_call()
    assert call.route == "inbox/items"
    assert call.http_status == 200
    assert call.key_name == "fridge-bot"
    assert call.key_id is not None
    assert call.inbox_item_ids == [response.json()["results"][0]["item_id"]]


async def test_a_call_with_no_credential_at_all_is_recorded(hub: Hub) -> None:
    response = await hub.client.post(INBOX, json={"items": []})
    assert response.status_code == 401
    assert (await _only_call()).http_status == 401


async def test_ui_session_adds_are_not_recorded(hub: Hub) -> None:
    key = await hub.make_key("print")
    signed_in = await hub.client.post("/api/v1/auth/session", json={"key": key["X-Label-Hub-Key"]})
    assert signed_in.status_code == 204
    csrf = hub.client.cookies.get("lph_csrf")
    response = await hub.client.post(
        INBOX, json={"items": [manual("By click")]}, headers={"X-CSRF-Token": csrf or ""}
    )
    assert response.status_code == 200, response.text
    assert await _calls() == []
    # the same session, refused before authentication finished (413): still the user's click
    refused = await hub.client.post(INBOX, headers={"Content-Length": "2097153", **JSON_HEADERS})
    assert refused.status_code == 413
    assert await _calls() == []


async def test_sso_and_bypass_style_credentials_are_not_recorded(hub: Hub) -> None:
    for headers in (
        {"Authorization": "Basic Y2xhdWRlLWF1dG9tYXRpb246eA=="},
        {"X-Pangolin-User": "someone"},
    ):
        await hub.client.post(INBOX, json={"items": [manual("x")]}, headers=headers)
    assert await _calls() == []


# ------------------------------------------------------------------------- what is stored


async def test_no_body_is_stored_for_a_call_refused_before_reading(hub: Hub) -> None:
    await hub.client.post(LABEL, content=b'{"product": "Oat milk"}', headers=JSON_HEADERS)
    call = await _only_call()
    assert call.http_status == 401
    assert call.payload is None
    assert call.body_size_class == "≤ 1 KiB"
    assert call.content_type == "application/json"
    assert "Oat milk" not in _dump(call)


async def test_non_json_body_is_not_stored(hub: Hub) -> None:
    key = await hub.make_key("print")
    await _enable_grocy_label(hub)
    response = await hub.client.post(
        LABEL, content=b"this is { not json", headers={**key, **JSON_HEADERS}
    )
    assert response.status_code == 202  # the route answers a rejected job
    call = await _only_call()
    assert call.payload is None
    assert call.payload_truncated is False
    assert call.body_bytes == len(b"this is { not json")
    assert "not json" not in _dump(call)


async def test_redaction_is_built_in(hub: Hub, caplog: pytest.LogCaptureFixture) -> None:
    """Grocy body with undeclared secrets and a query token: nothing of it is stored."""
    key = await hub.make_key("print")
    await _enable_grocy_label(hub)
    body = {
        "product": "Oat milk",
        "grocycode": "grcy:p:12",
        "token": SECRET_TOKEN,
        "password": SECRET_TOKEN,
        "jwt": SECRET_TOKEN,
        "details": {"api_secret": SECRET_TOKEN, "note": f"see {FAKE_KEY} please"},
        "headers": [{"field": "Authorization", "val": SECRET_TOKEN}],
        "authorization": f"Bearer {SECRET_TOKEN}",
        "cookie": f"lph_session={SECRET_TOKEN}",
    }
    response = await hub.client.post(
        f"{LABEL}?token={SECRET_TOKEN}&jwt={SECRET_TOKEN}&a=1&x={FAKE_KEY}",
        json=body,
        headers=key,
    )
    assert response.status_code == 202, response.text
    call = await _only_call()
    dump = _dump(call)
    assert SECRET_TOKEN not in dump
    assert FAKE_KEY not in dump
    assert key["X-Label-Hub-Key"] not in dump
    assert key["X-Label-Hub-Key"][:16] not in dump
    assert call.payload == {"product": "Oat milk", "grocycode": "grcy:p:12"}
    assert call.dropped_fields >= 7 + 3  # the undeclared body keys and the query parameters
    assert call.query == "token=[redacted]"
    assert SECRET_TOKEN not in caplog.text


async def test_the_answer_is_stored_redacted_and_cut_at_2_kib(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    await hub.client.post(INBOX, json={"nope": 1}, headers=key)
    call = await _only_call()
    assert call.response_body is not None
    assert "validation" in call.response_body.lower() or "error" in call.response_body.lower()
    assert len(call.response_body) <= 2048


async def test_payload_is_cut_at_32_kib_and_flagged(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    text = "a" * 400
    line = {
        "layout": {"kind": "content_type", "content_type": "qr_two_lines"},
        "data": {"title": text, "primary_id": text, "qr_payload": text},
    }
    response = await hub.client.post(INBOX, json={"items": [line] * 50}, headers=key)
    assert response.status_code == 200, response.text
    call = await _only_call()
    assert call.payload_truncated is True
    assert isinstance(call.payload, str)
    assert len(call.payload) == 32 * 1024
    assert call.dropped_fields == 0


async def test_a_small_payload_is_stored_whole_and_not_flagged(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    body = {
        "items": [
            {
                "layout": {"kind": "content_type", "content_type": "qr_two_lines"},
                "data": {"title": "Jar"},
            }
        ]
    }
    await hub.client.post(INBOX, json=body, headers=key)
    call = await _only_call()
    assert call.payload == body
    assert call.payload_truncated is False
    assert call.body_size_class == "≤ 1 KiB"


async def test_an_invalid_body_stores_no_payload_only_size_type_and_code(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    response = await hub.client.post(
        INBOX, json={"items": [], "password": SECRET_TOKEN, "jwt": SECRET_TOKEN}, headers=key
    )
    assert response.status_code == 422
    call = await _only_call()
    assert call.payload is None
    assert call.body_size_class == "≤ 1 KiB"
    assert call.content_type == "application/json"
    assert call.reason is not None
    assert SECRET_TOKEN not in _dump(call)


async def test_an_undeclared_nested_pair_object_in_a_valid_grocy_body_is_dropped(hub: Hub) -> None:
    key = await hub.make_key("print")
    await _enable_grocy_label(hub)
    body = {
        "product": "Oat milk",
        "grocycode": "grcy:p:12",
        "details": {"headers": [{"name": "X-Whatever", "value": SECRET_TOKEN}]},
        "password": SECRET_TOKEN,
        "jwt": SECRET_TOKEN,
    }
    await hub.client.post(LABEL, json=body, headers=key)
    call = await _only_call()
    assert call.payload == {"product": "Oat milk", "grocycode": "grcy:p:12"}
    assert call.dropped_fields == 3
    assert SECRET_TOKEN not in _dump(call)


async def test_user_agent_cut_to_200(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    await hub.client.post(INBOX, json={"nope": 1}, headers={**key, "User-Agent": "u" * 300})
    call = await _only_call()
    assert call.user_agent == "u" * 200


async def test_key_name_is_recorded_never_the_key(hub: Hub) -> None:
    key = await hub.make_key("inbox", name="pantry-bot")
    await hub.post([manual("x")], key)
    call = await _only_call()
    assert call.key_name == "pantry-bot"
    assert key["X-Label-Hub-Key"] not in _dump(call)
    assert key["X-Label-Hub-Key"][-12:] not in _dump(call)


async def test_no_credential_header_is_ever_stored(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    await hub.client.post(
        INBOX,
        json={"nope": 1},
        headers={**key, "Cookie": f"lph_session={SECRET_TOKEN}", "Authorization": SECRET_TOKEN},
    )
    call = await _only_call()
    assert SECRET_TOKEN not in _dump(call)
    assert key["X-Label-Hub-Key"] not in _dump(call)


async def test_duration_and_the_source_address_after_proxy_resolution(hub: Hub) -> None:
    transport = hub.client._transport
    assert isinstance(transport, ASGITransport)
    async with AsyncClient(
        transport=ASGITransport(app=transport.app, client=("203.0.113.9", 5555)),
        base_url="http://t",
    ) as client:
        await client.post(INBOX, json={"items": []})
    call = await _only_call()
    assert call.source_ip == "203.0.113.9"
    assert isinstance(call.duration_ms, int)
    assert call.duration_ms >= 0


async def test_received_at_is_recent_and_utc(hub: Hub) -> None:
    before = datetime.now(UTC) - timedelta(seconds=5)
    await hub.client.post(INBOX, json={"items": []})
    call = await _only_call()
    received = call.received_at if call.received_at.tzinfo else call.received_at.replace(tzinfo=UTC)
    assert before <= received <= datetime.now(UTC) + timedelta(seconds=5)


# ---------------------------------------------------------------------------- retention


async def _bulk_insert(rows: list[WebhookCall]) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        s.add_all(rows)
        await s.commit()


def _row(*, key: bool, age: timedelta = timedelta(0), index: int = 0) -> WebhookCall:
    return WebhookCall(
        received_at=datetime.now(UTC) - age - timedelta(milliseconds=index),
        route="inbox/items",
        key_id=uuid4() if key else None,
        authenticated=key,
        http_status=200,
        outcome="accepted",
    )


async def _count(*, keyed: bool) -> int:
    import app.db.engine as engine_module

    cond = WebhookCall.authenticated.is_(keyed)  # type: ignore[attr-defined]
    async with engine_module.async_session() as s:
        return int(
            (
                await s.execute(select(func.count()).select_from(WebhookCall).where(cond))
            ).scalar_one()
        )


async def test_retention_14_days_and_2000_rows_at_write_time(hub: Hub) -> None:
    key = await hub.make_key("inbox")
    await _bulk_insert(
        [_row(key=True, age=timedelta(days=15), index=i) for i in range(5)]
        + [_row(key=True, age=timedelta(days=13), index=i) for i in range(2005)]
    )
    await hub.post([manual("x")], key)
    rows = await _calls()
    assert len(rows) == 2000  # 14 days: the five old rows go; the cap: the oldest of the rest
    assert all(
        (r.received_at if r.received_at.tzinfo else r.received_at.replace(tzinfo=UTC))
        > datetime.now(UTC) - timedelta(days=14)
        for r in rows
    )
    assert rows[-1].http_status == 200  # the new call survived its own pruning


async def test_unauthenticated_flood_evicts_nothing_authenticated(hub: Hub) -> None:
    await _bulk_insert(
        [_row(key=True, index=i) for i in range(2000)]
        + [_row(key=False, index=i) for i in range(560)]
    )
    await hub.client.post(INBOX, json={"items": []})  # one more call without a key
    assert await _count(keyed=True) == 2000
    assert await _count(keyed=False) == 500


async def test_anonymous_rows_are_capped_at_500_even_with_no_key_ids_anywhere(hub: Hub) -> None:
    await _bulk_insert([_row(key=False, index=i) for i in range(520)])
    await hub.client.post(LABEL, json={"product": "x"})
    assert await _count(keyed=False) == 500


LEGACY_KEY = "legacy-webhook-key-" + "w" * 20


async def _set_legacy_key(hub: Hub) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"access.webhook_api_key": LEGACY_KEY})


async def test_a_legacy_webhook_call_counts_as_authenticated(hub: Hub) -> None:
    await _set_legacy_key(hub)
    body = {"spool_id": "1", "type": "updated", "extra": {"jwt": SECRET_TOKEN}}
    await hub.client.post(SPOOLMAN, json=body, headers={"X-API-Key": LEGACY_KEY})
    call = await _only_call()
    assert call.authenticated is True
    assert call.key_id is None  # not an api_keys row
    assert call.payload == {"spool_id": "1", "type": "updated"}
    assert call.dropped_fields == 1
    assert LEGACY_KEY not in _dump(call)
    assert SECRET_TOKEN not in _dump(call)


async def test_a_wrong_legacy_key_is_not_authenticated(hub: Hub) -> None:
    await _set_legacy_key(hub)
    body = {"spool_id": "1", "type": "updated"}
    await hub.client.post(SPOOLMAN, json=body, headers={"X-API-Key": "x" * 40})
    call = await _only_call()
    assert call.authenticated is False
    assert call.http_status == 401


async def test_an_anonymous_flood_cannot_evict_legacy_authenticated_rows(hub: Hub) -> None:
    await _bulk_insert(
        [
            WebhookCall(route="spoolman", authenticated=True, http_status=202, outcome="printed")
            for _ in range(30)
        ]
        + [_row(key=False, index=i) for i in range(700)]
    )
    await hub.client.post(LABEL, json={"product": "x"})
    assert await _count(keyed=True) == 30
    assert await _count(keyed=False) == 500


# ----------------------------------------------------------------------------- resilience


async def test_log_write_failure_does_not_break_the_call(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import app.api.webhook_call_log as call_log

    async def boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError(f"disk on fire {SECRET_TOKEN}")

    monkeypatch.setattr(call_log, "write_call_row", boom)
    key = await hub.make_key("inbox")
    with caplog.at_level(logging.WARNING):
        response = await hub.post([manual("Still works")], key)
    assert response.status_code == 200
    assert len(response.json()["results"]) == 1
    assert await _calls() == []
    assert any("webhook call" in r.getMessage().lower() for r in caplog.records)
    assert SECRET_TOKEN not in caplog.text  # no payload, no exception text


async def test_record_outside_a_recorded_call_is_a_no_op() -> None:
    from app.api.webhook_call_log import record
    from starlette.requests import Request

    request = Request({"type": "http", "method": "POST", "path": "/x", "headers": []})
    record(request, integration="grocy", inbox_item_ids=[uuid4()])  # must not raise


# ------------------------------------------------- the pre-authentication write budget (I1)


async def test_unauthenticated_calls_over_the_budget_are_answered_but_not_recorded(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    calls = {"inserts": 0, "prunes": 0}
    real_write = call_log.write_call_row

    async def counting_write(row: WebhookCall, *, prune: bool = True) -> None:
        calls["inserts"] += 1
        calls["prunes"] += 1 if prune else 0  # the scheduled purge prunes on its own, not counted
        await real_write(row, prune=prune)

    monkeypatch.setattr(call_log, "write_call_row", counting_write)
    monkeypatch.setattr("app.api.webhook_call_log.time.monotonic", lambda: 5000.0)  # one window
    budget = call_log.UNAUTH_CALLS_PER_WINDOW
    calls.update(inserts=0, prunes=0)  # startup work (cleanup tick) is not under test
    statuses = {
        (await hub.client.post(LABEL, json={"product": "x"})).status_code
        for _ in range(budget + 25)
    }
    assert statuses == {401}  # the answer to the caller does not change
    assert calls["inserts"] == budget  # nothing written past the budget
    assert calls["prunes"] == 1  # the unauthenticated bucket pruned once, not per insert
    assert await _count(keyed=False) == budget


async def test_the_unrecorded_calls_are_written_as_one_summary_row_when_the_window_ends(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    now = [1000.0]
    monkeypatch.setattr("app.api.webhook_call_log.time.monotonic", lambda: now[0])
    budget = call_log.UNAUTH_CALLS_PER_WINDOW
    for _ in range(budget + 7):
        await hub.client.post(LABEL, json={"product": "x"})
    now[0] += call_log.UNAUTH_WINDOW_SECONDS + 1
    await hub.client.post(LABEL, json={"product": "x"})  # first call of the next window
    rows = await _calls()
    summaries = [r for r in rows if r.outcome == call_log.SUMMARY_OUTCOME]
    assert len(summaries) == 1
    assert summaries[0].reason == "7 unauthenticated calls not recorded"
    assert len(rows) == budget + 1 + 1  # budget, summary, first call of the new window


async def test_a_refused_call_hidden_by_an_unverified_header_is_counted_not_stored(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    now = [3000.0]
    monkeypatch.setattr("app.api.webhook_call_log.time.monotonic", lambda: now[0])
    for _ in range(3):  # an Authorization header marks it as UI or proxy traffic: not stored
        refused = await hub.client.post(
            call_log.INBOX_ITEMS_PATH, json={}, headers={"Authorization": "Bearer not-a-hub-key"}
        )
        assert refused.status_code in (401, 403)
    assert await _calls() == []
    now[0] += call_log.UNAUTH_WINDOW_SECONDS + 1
    await hub.client.post(call_log.INBOX_ITEMS_PATH, json={})  # next window: writes the summary
    summaries = [r for r in await _calls() if r.outcome == call_log.SUMMARY_OUTCOME]
    assert [r.reason for r in summaries] == ["3 unauthenticated calls not recorded"]


async def test_only_a_refused_hidden_call_is_counted_not_a_successful_session_add(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    key = await hub.make_key("print")
    await hub.client.post("/api/v1/auth/session", json={"key": key["X-Label-Hub-Key"]})
    headers = {"X-CSRF-Token": hub.client.cookies.get("lph_csrf") or ""}
    counted: list[int] = []
    real_hide = call_log._UnauthBudget.hide

    def spy(self: call_log._UnauthBudget) -> int:
        counted.append(1)
        return real_hide(self)

    monkeypatch.setattr(call_log._UnauthBudget, "hide", spy)
    for _ in range(3):
        ok = await hub.client.post(INBOX, json={"items": [manual("By click")]}, headers=headers)
        assert ok.status_code == 200, ok.text
    assert counted == []  # a successful session add is ordinary traffic: not counted
    hub.client.cookies.clear()
    refused = await hub.client.post(
        INBOX, json={}, headers={"Authorization": "Bearer not-a-hub-key"}
    )
    assert refused.status_code in (401, 403)
    assert counted == [1]  # a refused call hidden by an unverified header is counted


async def test_authenticated_calls_are_still_recorded_during_an_anonymous_flood(
    hub: Hub,
) -> None:
    import app.api.webhook_call_log as call_log

    key = await hub.make_key("inbox")
    for _ in range(call_log.UNAUTH_CALLS_PER_WINDOW + 5):
        await hub.client.post(LABEL, json={"product": "x"})
    response = await hub.post([manual("Still recorded")], key)
    assert response.status_code == 200
    assert await _count(keyed=True) == 1


async def test_many_source_addresses_never_leave_more_than_the_row_cap(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    monkeypatch.setattr(call_log, "MAX_UNKEYED_ROWS", 5)
    for index in range(20):  # each address uses its own budget, so every call is admitted
        await call_log.write_call_row(
            WebhookCall(
                route="grocy/label",
                source_ip=f"198.51.100.{index}",
                authenticated=False,
                http_status=401,
                outcome="rejected",
            ),
            prune=False,  # the throttled path: no age-based delete
        )
        assert await _count(keyed=False) <= 5
    assert await _count(keyed=False) == 5


async def test_addresses_in_one_ipv6_prefix_share_one_budget(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    monkeypatch.setattr("app.api.webhook_call_log.time.monotonic", lambda: 7000.0)  # one window
    transport = hub.client._transport
    assert isinstance(transport, ASGITransport)
    budget = call_log.UNAUTH_CALLS_PER_WINDOW
    statuses = set()
    for index in range(budget + 20):  # every call from its own address inside one /64
        async with AsyncClient(
            transport=ASGITransport(app=transport.app, client=(f"2001:db8:1:2::{index + 1:x}", 1)),
            base_url="http://t",
        ) as client:
            statuses.add((await client.post(LABEL, json={"product": "x"})).status_code)
    assert statuses == {401}  # the answer to the caller does not change
    assert await _count(keyed=False) == budget  # one /64, one budget


async def test_distinct_ipv4_sources_never_record_more_than_the_global_cap(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    monkeypatch.setattr("app.api.webhook_call_log.time.monotonic", lambda: 7100.0)  # one window
    monkeypatch.setattr(call_log, "UNAUTH_CALLS_PER_WINDOW_GLOBAL", 12)
    transport = hub.client._transport
    assert isinstance(transport, ASGITransport)
    statuses = set()
    for index in range(30):  # every call from its own IPv4 address, each far below its own budget
        async with AsyncClient(
            transport=ASGITransport(app=transport.app, client=(f"198.51.100.{index + 1}", 1)),
            base_url="http://t",
        ) as client:
            statuses.add((await client.post(LABEL, json={"product": "x"})).status_code)
    assert statuses == {401}  # the answer to the caller does not change
    assert await _count(keyed=False) == 12


async def test_calls_over_the_global_cap_are_counted_into_the_summary_row(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.webhook_call_log as call_log

    now = [8000.0]
    monkeypatch.setattr("app.api.webhook_call_log.time.monotonic", lambda: now[0])
    monkeypatch.setattr(call_log, "UNAUTH_CALLS_PER_WINDOW_GLOBAL", 5)
    transport = hub.client._transport
    assert isinstance(transport, ASGITransport)

    async def call(address: str) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=transport.app, client=(address, 1)), base_url="http://t"
        ) as client:
            await client.post(LABEL, json={"product": "x"})

    for index in range(9):
        await call(f"198.51.100.{index + 1}")
    now[0] += call_log.UNAUTH_WINDOW_SECONDS + 1
    await call("198.51.100.200")
    summaries = [r for r in await _calls() if r.outcome == call_log.SUMMARY_OUTCOME]
    assert [r.reason for r in summaries] == ["4 unauthenticated calls not recorded"]


async def test_budget_key_groups_ipv6_by_prefix_and_ipv4_by_address() -> None:
    import app.api.webhook_call_log as call_log

    key = call_log._budget_key
    assert key("2001:db8:1:2::1") == key("2001:db8:1:2:ffff:ffff:ffff:ffff")
    assert key("2001:db8:1:2::1") != key("2001:db8:1:3::1")
    assert key("198.51.100.1") != key("198.51.100.2")
    assert key("not-an-address") == key("") == key("also bad")


async def test_budget_key_uses_the_ipv4_address_of_a_mapped_ipv6_address() -> None:
    import app.api.webhook_call_log as call_log

    key = call_log._budget_key
    assert key("::ffff:198.51.100.1") != key("::ffff:198.51.100.2")
    assert key("::ffff:198.51.100.1") == key("198.51.100.1")


async def test_only_the_media_type_is_stored_not_its_parameters(hub: Hub) -> None:
    await hub.client.post(
        LABEL,
        content=b'{"product": "Oat milk"}',
        headers={"Content-Type": "Application/JSON; charset=utf-8; boundary=abc"},
    )
    call = await _only_call()
    assert call.content_type == "application/json"


async def test_a_long_json_answer_is_redacted_before_it_is_cut(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An answer over 2 KiB is still parsed and redacted; only the stored text is cut."""
    from app.api import webhook_call_log as log
    from fastapi.responses import JSONResponse

    path = "/api/v1/_long_answer"
    monkeypatch.setitem(
        log.RECORDED_PATHS, path, log._Route("long", None, "app.schemas.inbox:InboxAddRequest")
    )

    async def long_answer() -> JSONResponse:
        return JSONResponse({"api_key": "sekret-value-never-stored", "pad": "x" * 4000})

    hub.app.add_api_route(path, long_answer, methods=["POST"])
    await hub.client.post(path, json={})
    call = await _only_call()
    assert call.response_body is not None
    assert len(call.response_body) <= 2048
    assert "sekret-value-never-stored" not in call.response_body
    assert "[redacted]" in call.response_body


async def test_an_answer_over_32_kib_is_not_stored(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Too large to read whole, a JSON answer cannot be redacted by key: nothing is stored."""
    from app.api import webhook_call_log as log
    from fastapi.responses import JSONResponse

    path = "/api/v1/_huge_answer"
    monkeypatch.setitem(
        log.RECORDED_PATHS, path, log._Route("huge", None, "app.schemas.inbox:InboxAddRequest")
    )

    async def huge_answer() -> JSONResponse:
        return JSONResponse({"api_key": "sekret-value-never-stored", "pad": "x" * 40_000})

    hub.app.add_api_route(path, huge_answer, methods=["POST"])
    await hub.client.post(path, json={})
    call = await _only_call()
    assert call.response_body is None


async def test_an_answer_just_under_32_kib_is_stored(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control for the test above: the same route stores an answer below the cap."""
    from app.api import webhook_call_log as log
    from fastapi.responses import JSONResponse

    path = "/api/v1/_big_answer"
    monkeypatch.setitem(
        log.RECORDED_PATHS, path, log._Route("big", None, "app.schemas.inbox:InboxAddRequest")
    )

    async def big_answer() -> JSONResponse:
        return JSONResponse({"pad": "x" * 30_000})

    hub.app.add_api_route(path, big_answer, methods=["POST"])
    await hub.client.post(path, json={})
    call = await _only_call()
    assert call.response_body is not None
