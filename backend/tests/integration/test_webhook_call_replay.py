# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Replay of a recorded webhook call (P3 Task 28, builder's call B36).

Same hub (one tape printer, recording mock backend) and rule helpers as the Grocy suites. A call
is made to fail for a configuration reason (the rule names a printer that does not exist), the
rules are fixed, and the admin replays it. Keys are invented; key-shaped values are built at
runtime.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from app.models.webhook_call import WebhookCall
from httpx import AsyncClient
from sqlalchemy import select

from tests.integration.test_grocy_label_rules import (
    INBOX,
    _outcome,
    _print_now,
    _set_rules,
)
from tests.integration.test_grocy_label_webhook import (
    ADMIN_KEY,
    PRINT_KEY,
    PRODUCT,
    RESTRICTED_KEY,
    UNKNOWN_KEY,
    Hub,
    _ends,
    _post,
    hub,  # noqa: F401
)

pytestmark = pytest.mark.asyncio
# ruff: noqa: F811  (the ``hub`` fixture is imported by name)

ADMIN = {"X-Label-Hub-Key": ADMIN_KEY}
PRINT = {"X-Label-Hub-Key": PRINT_KEY}
BASE = "/api/v1/admin/webhook-calls"
NO_PRINTER = "grocy_label_printer_unavailable"
FAKE_KEY = "lh_pat_" + "q" * 43


def _replay_url(call_id: UUID | str) -> str:
    return f"{BASE}/{call_id}/replay"


async def _calls() -> list[WebhookCall]:
    import app.db.engine as eng

    async with eng.async_session() as s:
        rows = (await s.execute(select(WebhookCall))).scalars().all()
    return sorted(rows, key=lambda r: r.received_at)


async def _misconfigured_call(
    client: AsyncClient, body: Any = PRODUCT, *, token: str = PRINT_KEY
) -> WebhookCall:
    """One recorded call that failed because the rule names a printer that does not exist."""
    await _set_rules(_print_now("no-such-printer"))
    r = await _post(client, body, token=token)
    assert r.status_code == 503, r.text
    assert r.json()["detail"]["error_code"] == NO_PRINTER
    (call,) = await _calls()
    return call


async def _fix_rules_to_print() -> None:
    await _set_rules(INBOX, [([], _outcome(_print_now()))])


async def test_replay_runs_the_stored_payload_through_current_rules(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        assert call.payload == PRODUCT
        await _fix_rules_to_print()

        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 201, r.text
        new = r.json()
        assert new["http_status"] == 202
        assert new["outcome"] == "printed"
        assert new["replay_of"] == str(call.id)
        (job_id,) = [j["id"] for j in new["produced"]["jobs"]]
        await _ends(job_id, "done")
        assert len(hub.backend.printed_images) == 1

        # The same payload, now through a rule set that parks: the *current* rules decide.
        again = await _misconfigured_call_again(client)
        await _set_rules(INBOX)
        parked = await client.post(_replay_url(again.id), headers=ADMIN)
        assert parked.status_code == 201, parked.text
        assert parked.json()["outcome"] == "parked"
        assert len(parked.json()["produced"]["items"]) == 1


async def _misconfigured_call_again(client: AsyncClient) -> WebhookCall:
    await _set_rules(_print_now("no-such-printer"))
    r = await _post(client)
    assert r.status_code == 503
    rows = [c for c in await _calls() if c.http_status == 503 and c.replay_of is None]
    return rows[-1]


async def test_replay_refuses_auth_failures(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(_print_now("no-such-printer"))
        assert (await _post(client, token=UNKNOWN_KEY)).status_code == 401
        assert (await _post(client, token=ADMIN_KEY)).status_code == 403  # key scope too wide
        rows = await _calls()
        assert len(rows) == 2
        await _fix_rules_to_print()
        for row in rows:
            r = await client.post(_replay_url(row.id), headers=ADMIN)
            assert r.status_code == 409, r.text
            assert r.json()["detail"]["error_code"] == "replay_not_allowed"
        assert len(await _calls()) == 2  # nothing was run or recorded
    assert hub.backend.printed_images == []


async def test_replay_refuses_a_call_that_was_not_a_configuration_rejection(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        assert (await _post(client)).status_code == 202  # accepted: nothing to replay
        (call,) = await _calls()
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["error_code"] == "replay_not_allowed"


async def test_replay_refuses_a_record_of_a_printer_restricted_key(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client, token=RESTRICTED_KEY)
        assert call.key_id == hub.keys["restricted"]
        await _fix_rules_to_print()
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["error_code"] == "replay_not_allowed"
        assert len(await _calls()) == 1
    assert hub.backend.printed_images == []  # the admin's credentials never widened the key


async def test_replay_refuses_a_payload_with_a_redacted_content_field(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client, {**PRODUCT, "product": f"Oat {FAKE_KEY}"})
        assert call.redacted_paths == ["$.product"]  # the stored name is not the sent one
        await _fix_rules_to_print()
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["error_code"] == "replay_not_possible"
        assert len(await _calls()) == 1
    assert hub.backend.printed_images == []


async def test_replay_refuses_a_record_without_a_payload(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        # A body the schema refuses stores no payload; the 503 came before the content check.
        call = await _misconfigured_call(client, {"product": "Oat", "grocycode": "grcy:x:1"})
        assert call.payload is None
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["error_code"] == "replay_not_possible"


async def test_new_record_links_to_the_old_one(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()
        new_id = (await client.post(_replay_url(call.id), headers=ADMIN)).json()["id"]
        (old, new) = await _calls()
        assert old.id == call.id and str(new.id) == new_id
        assert new.replay_of == old.id
        assert old.replay_of is None  # the original is never changed
        assert new.authenticated is True
        assert new.key_id == hub.keys["admin"]  # the admin's own credentials, not the original key
        assert new.route == "grocy/label" and new.integration == "grocy"
        assert new.payload == old.payload
        assert new.query is None  # the original token is never carried over
        listed = (await client.get(BASE, headers=ADMIN)).json()
        assert [r["replay_of"] for r in listed if r["id"] == new_id] == [str(call.id)]


async def test_replay_needs_admin(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()
        assert (await client.post(_replay_url(call.id), headers=PRINT)).status_code == 403
        assert (await client.post(_replay_url(call.id))).status_code in (401, 403)
        assert len(await _calls()) == 1


async def test_replay_of_an_unknown_call_is_404(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        r = await client.post(_replay_url("0" * 8 + "-0000-4000-8000-" + "0" * 12), headers=ADMIN)
        assert r.status_code == 404
        assert r.json()["detail"]["error_code"] == "webhook_call_not_found"


async def test_a_double_click_replays_once(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()
        a, b = await asyncio.gather(
            client.post(_replay_url(call.id), headers=ADMIN),
            client.post(_replay_url(call.id), headers=ADMIN),
        )
        assert sorted([a.status_code, b.status_code]) == [201, 409]
        refused = a if a.status_code == 409 else b
        assert refused.json()["detail"]["error_code"] == "replay_already_done"
        ok = a if a.status_code == 201 else b
        await _ends(ok.json()["produced"]["jobs"][0]["id"], "done")
        # A click after the answer is the same double click.
        late = await client.post(_replay_url(call.id), headers=ADMIN)
        assert late.status_code == 409
        assert len(await _calls()) == 2
    assert len(hub.backend.printed_images) == 1


async def test_a_replay_that_failed_again_can_be_tried_once_more(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        # The cause is not fixed yet: the replay is a new record with the same refusal.
        first = await client.post(_replay_url(call.id), headers=ADMIN)
        assert first.status_code == 201, first.text
        assert first.json()["http_status"] == 503
        assert first.json()["reason"] == NO_PRINTER
        assert first.json()["replay_of"] == str(call.id)
        await _fix_rules_to_print()
        second = await client.post(_replay_url(call.id), headers=ADMIN)
        assert second.status_code == 201, second.text
        assert second.json()["http_status"] == 202
        third = await client.post(_replay_url(call.id), headers=ADMIN)
        assert third.status_code == 409  # a replay that went through is not repeated


async def test_a_replay_is_not_swallowed_by_the_duplicate_window(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        await _set_rules(INBOX)
        # The same body parked just now, inside the 10 s window of its own key.
        first = await _post(client)
        assert first.json()["outcome"] == "parked"
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 201, r.text
        assert r.json()["outcome"] == "parked"  # a deliberate re-run, never "duplicate"


async def _change_key(key_id: UUID, **fields: Any) -> None:
    import app.db.engine as eng
    from app.models.api_key import ApiKey

    async with eng.async_session() as s:
        key = await s.get(ApiKey, key_id)
        assert key is not None
        for name, value in fields.items():
            setattr(key, name, value)
        await s.commit()


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": False},
        {"expires_at": datetime(2020, 1, 1, tzinfo=UTC)},
        {"scopes": ["read"]},
        {"scopes": ["admin"]},
        {"scopes": []},
    ],
    ids=["disabled", "expired", "read_scope", "admin_scope", "no_scope"],
)
async def test_replay_refuses_a_key_that_could_not_make_the_call_now(
    hub: Hub, change: dict[str, Any]
) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()
        await _change_key(hub.keys["print"], **change)
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["error_code"] == "replay_not_allowed"
        assert len(await _calls()) == 1
    assert hub.backend.printed_images == []


async def test_replay_answers_503_when_the_webhook_is_switched_off(hub: Hub) -> None:
    async with hub.running() as (client, app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()
        await _set_enabled(app, False)
        r = await client.post(_replay_url(call.id), headers=ADMIN)
        assert r.status_code == 201, r.text
        assert r.json()["http_status"] == 503
        assert r.json()["reason"] == "grocy_label_disabled"
        assert r.json()["replay_of"] == str(call.id)
        # Switched on again, the same call can be replayed (a refused replay is no replay).
        await _set_enabled(app, True)
        again = await client.post(_replay_url(call.id), headers=ADMIN)
        assert again.status_code == 201 and again.json()["http_status"] == 202
        # The label is accepted before it prints: the test waits for the end of the job, or the
        # stop that follows would cut the deferred print (a race that was red at 9cd74724).
        await _ends(again.json()["produced"]["jobs"][0]["id"], "done")
    assert len(hub.backend.printed_images) == 1


async def _set_enabled(app: Any, value: bool) -> None:
    import app.db.engine as eng

    async with eng.async_session() as s:
        await app.state.settings_store.set_many(s, {"integrations.grocy.label.enabled": value})


async def test_the_detail_names_the_replay_that_went_through(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        first = await client.get(f"{BASE}/{call.id}", headers=ADMIN)
        assert first.json()["replayed_by"] is None
        await _fix_rules_to_print()
        new_id = (await client.post(_replay_url(call.id), headers=ADMIN)).json()["id"]
        after = await client.get(f"{BASE}/{call.id}", headers=ADMIN)
        assert after.json()["replayed_by"] == new_id


async def test_an_unexpected_failure_still_leaves_a_record_and_the_replay_can_be_retried(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.inbox import grocy_execute

    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        real = grocy_execute.process_label

        async def boom(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_rule"](None)
            raise RuntimeError("something nobody planned for: payload-value-4711")

        monkeypatch.setattr(grocy_execute, "process_label", boom)
        with caplog.at_level(logging.ERROR, logger="app.inbox.replay"), pytest.raises(RuntimeError):
            await client.post(_replay_url(call.id), headers=ADMIN)
        # The log names the error's type only: a pydantic error would carry the payload's values.
        [record] = [r for r in caplog.records if r.name == "app.inbox.replay"]
        assert "RuntimeError" in record.getMessage()
        assert "4711" not in caplog.text and "nobody planned" not in caplog.text
        assert record.exc_info is None
        monkeypatch.setattr(grocy_execute, "process_label", real)

        failed = [c for c in await _calls() if c.replay_of == call.id]
        assert [(c.http_status, c.outcome, c.reason) for c in failed] == [
            (500, "rejected", "internal_error")
        ]
        assert "planned for" not in (failed[0].response_body or "")  # no message of the error
        # a 500 is not "already done": the replay can be tried again
        await _fix_rules_to_print()
        again = await client.post(_replay_url(call.id), headers=ADMIN)
        assert again.status_code == 201, again.text


async def test_a_validation_error_value_never_reaches_any_log_nor_the_raised_error(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The error that goes on to the framework is sanitised: a pydantic error holds input values."""
    from app.inbox import grocy_execute
    from pydantic import BaseModel, ValidationError

    class _Model(BaseModel):
        count: int

    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)

        async def boom(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_rule"](None)
            _Model.model_validate({"count": "payload-value-4711"})  # raises ValidationError

        with pytest.raises(ValidationError) as probe:
            _Model.model_validate({"count": "payload-value-4711"})
        assert "4711" in str(probe.value)  # the probe: this error type does carry the value
        monkeypatch.setattr(grocy_execute, "process_label", boom)
        with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as raised:
            await client.post(_replay_url(call.id), headers=ADMIN)
        assert "4711" not in str(raised.value)
        assert raised.value.__cause__ is None and raised.value.__context__ is None
        assert "4711" not in caplog.text


async def test_a_replay_after_the_stop_signal_is_503_and_records_nothing(hub: Hub) -> None:
    """The hub is told to stop: the replay would print after the restart for an admin who is told
    to try again. 503 with ``Retry-After``, and no record of a replay that never ran."""
    async with hub.running() as (client, app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()
        app.state.print_queue.begin_drain()

        r = await client.post(_replay_url(call.id), headers=ADMIN)

        assert r.status_code == 503, r.text
        assert r.headers["Retry-After"].isdigit()
        assert r.json()["type"] == "hub-stopping"
        assert len(await _calls()) == 1
    assert hub.backend.printed_images == []


async def test_a_stop_between_two_copies_records_the_queued_copy_and_no_replay_prints_it_again(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two copies: the first is accepted, then the signal lands. What is queued prints after the
    restart, so the record says so (202 ``printed``, the job id, reason ``hub_stopping``) and a
    later replay is "already done": it never prints the first copy a second time. Counter-test:
    without the catch the record is 503 ``rejected`` with no job id and the second replay runs."""
    from app.inbox import grocy_execute

    async with hub.running() as (client, app):
        call = await _misconfigured_call(client)
        await _set_rules(_print_now(copies=2))
        real = grocy_execute._accept

        async def accept_then_stop(*a: Any, **k: Any) -> Any:
            job = await real(*a, **k)
            app.state.print_queue.begin_drain()  # the signal lands between copy 1 and copy 2
            return job

        with monkeypatch.context() as patched:
            patched.setattr(grocy_execute, "_accept", accept_then_stop)
            r = await client.post(_replay_url(call.id), headers=ADMIN)

        assert r.status_code == 201, r.text
        recorded = r.json()
        assert (recorded["http_status"], recorded["outcome"]) == (202, "printed")
        assert recorded["reason"] == "hub_stopping"
        assert len(recorded["produced"]["jobs"]) == 1, "the queued copy is recorded"
        app.state.print_queue._draining = False  # the restart: the door is open again
        again = await client.post(_replay_url(call.id), headers=ADMIN)
        assert again.status_code == 409, again.text
        assert again.json()["detail"]["error_code"] == "replay_already_done"
        assert len(await _calls()) == 2, "the refused second replay leaves no record"


async def test_a_stop_that_comes_during_the_replay_is_recorded_not_a_500(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The signal lands after the check at the door, inside the run: the attempt is recorded as
    refused (503 ``hub_stopping``) like any refusal of a replay, the route answers 201 with that
    record, and the call can be replayed again after the restart."""
    from app.inbox import grocy_execute
    from app.services.errors import HubStoppingError

    async with hub.running() as (client, _app):
        call = await _misconfigured_call(client)
        await _fix_rules_to_print()

        async def stopping(*_a: Any, **_k: Any) -> Any:
            raise HubStoppingError

        with monkeypatch.context() as patched:
            patched.setattr(grocy_execute, "process_label", stopping)
            r = await client.post(_replay_url(call.id), headers=ADMIN)

        assert r.status_code == 201, r.text
        assert r.json()["http_status"] == 503
        assert r.json()["reason"] == "hub_stopping"
        assert r.json()["outcome"] == "rejected"
        assert r.json()["replay_of"] == str(call.id)
        again = await client.post(_replay_url(call.id), headers=ADMIN)  # not "already done"
        assert again.status_code == 201, again.text
        assert again.json()["http_status"] == 202
        await _ends(again.json()["produced"]["jobs"][0]["id"], "done")
