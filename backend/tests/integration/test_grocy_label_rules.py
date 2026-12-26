# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Grocy's label route through the rule set (P3 Task 15, spec 7, 9; ADR 0059 untouched).

The real app runs against a temp database with one tape printer behind a recording mock backend
(the ``hub`` fixture of the webhook suite). Every installation here starts from the migrated
1.8.x rules (``hub.running`` seeds them); a test then replaces the rule rows with the rule set
it needs. No wall-clock assertions: the duplicate window runs on a fake clock, and "answered
without a print" is proved by zero job rows, zero preflight calls and the outcome.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
import pytest
from app.inbox.events import inbox_summary as events_inbox_summary
from app.inbox.idempotency import DuplicateWindow
from app.models.api_key import ApiKey
from app.models.inbox import InboxItem
from app.models.job import Job as DbJob
from app.models.rules import IntegrationPrintDefault, PrintRule
from app.schemas.grocy_label import MAX_GROCY_LABEL_BODY
from sqlalchemy import delete, select

from tests.helpers.narrow import present
from tests.integration.test_grocy_label_webhook import (
    PRINT_KEY,
    RESTRICTED_KEY,
    STOCK_ENTRY,
    URL,
    Hub,
    _ends,
    _error_code,
    _key_row,
    _post,
    _row_count,
    hub,  # noqa: F401  (the fixture)
)

pytestmark = pytest.mark.asyncio
# ruff: noqa: F811  (the ``hub`` fixture is imported from the webhook suite and used by name)

INBOX = {"target": "inbox"}
CHORE = {"chore": "Descale kettle", "grocycode": "grcy:c:3"}
QR2 = {"kind": "content_type", "content_type": "qr_two_lines"}


def _print_now(printer: str | None = "tape-1", **over: Any) -> dict[str, Any]:
    return {"target": "print_now", "printer": printer, "layout": QR2, **over}


def _outcome(*decisions: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "print", "decisions": list(decisions)}


async def _set_rules(
    default: dict[str, Any] | None,
    rules: list[tuple[list[dict[str, Any]], dict[str, Any]]] = (),  # type: ignore[assignment]
    *,
    raw_rules: list[dict[str, Any]] = (),  # type: ignore[assignment]
) -> list[UUID]:
    """Replace the Grocy rule set: ``rules`` are (conditions, outcome) in order."""
    import app.db.engine as eng

    ids: list[UUID] = []
    async with eng.async_session() as s:
        await s.execute(delete(PrintRule))
        await s.execute(delete(IntegrationPrintDefault))
        if default is not None:
            s.add(IntegrationPrintDefault(integration="grocy", decision=default, version=1))
        for position, (conditions, outcome) in enumerate(rules):
            rule_id = uuid4()
            ids.append(rule_id)
            s.add(
                PrintRule(
                    id=rule_id,
                    integration="grocy",
                    position=position,
                    name=f"rule {position}",
                    conditions=conditions,
                    outcome=outcome,
                )
            )
        for offset, raw in enumerate(raw_rules, start=len(rules)):
            s.add(PrintRule(integration="grocy", position=offset, **raw))
        await s.commit()
    return ids


async def _inbox_rows() -> list[InboxItem]:
    import app.db.engine as eng

    async with eng.async_session() as s:
        return list((await s.execute(select(InboxItem).order_by(InboxItem.created_at))).scalars())  # type: ignore[arg-type]


def _preflight_counter(hub: Hub) -> list[int]:
    calls = [0]
    original = hub.backend.preflight_check

    async def counted() -> Any:
        calls[0] += 1
        return await original()

    hub.backend.preflight_check = counted  # type: ignore[method-assign]
    return calls


# --- parking ---------------------------------------------------------------------------------


async def test_inbox_decision_parks_from_the_payload_without_any_plugin_call(hub: Hub) -> None:
    calls = _preflight_counter(hub)
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await _post(client)
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["outcome"] == "parked"
        assert body["job_id"] is None
        assert body["job_ids"] == []
        assert len(body["item_ids"]) == 1
        rows = await _inbox_rows()
    assert calls == [0]  # no print path was entered
    assert await _row_count() == 0  # no job
    assert hub.backend.printed_images == []
    assert [str(row.id) for row in rows] == body["item_ids"]
    row = rows[0]
    assert (row.source_app, row.item_ref, row.refreshable) == ("grocy", "grcy:p:12", False)
    assert (row.origin, row.origin_detail) == ("webhook", "grocy")
    assert present(row.snapshot)["title"] == "Oat milk"
    assert present(row.snapshot)["qr_payload"] == "grcy:p:12"
    assert row.layout == QR2
    assert row.origin_rule_id is None  # the default decided
    assert row.intended_printer_id is None


async def test_rule_decision_records_rule_and_intended_printer(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        ids = await _set_rules(
            INBOX,
            [
                (
                    [{"property": "label_type", "op": "is", "value": "chore"}],
                    _outcome({"target": "inbox", "printer": "tape-1", "copies": 3}),
                )
            ],
        )
        r = await _post(client, CHORE)
        assert r.status_code == 202, r.text
        row = (await _inbox_rows())[0]
    assert row.origin_rule_id == ids[0]
    assert row.intended_printer_id == hub.printer_id
    assert row.copies == 3


async def test_two_decisions_print_and_park(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX, [([], _outcome(_print_now(), {"target": "inbox", "layout": QR2}))])
        r = await _post(client)
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["outcome"] == "mixed"
        assert len(body["job_ids"]) == 1
        assert body["job_id"] == body["job_ids"][0]
        assert len(body["item_ids"]) == 1
        await _ends(body["job_id"], "done")
    assert len(hub.backend.printed_images) == 1


async def test_skip_rule_stores_nothing_and_answers_skipped(hub: Hub) -> None:
    calls = _preflight_counter(hub)
    async with hub.running() as (client, _app):
        await _set_rules(INBOX, [([], {"kind": "skip"})])
        r = await _post(client)
        assert r.status_code == 202, r.text
        assert r.json() == {"job_id": None, "outcome": "skipped", "item_ids": [], "job_ids": []}
        assert await _inbox_rows() == []
    assert calls == [0]
    assert await _row_count() == 0


async def test_new_integration_defaults_to_the_inbox_on_any_printer_kind(hub: Hub) -> None:
    async with hub.running(
        {"integrations.grocy.label.printer": "tape-1"}  # a 1.8.x tape mapping exists, unread
    ) as (client, _app):
        await _set_rules(None)  # no rows at all: the preset
        r = await _post(client)
        assert r.status_code == 202, r.text
        assert r.json()["outcome"] == "parked"
        assert len(await _inbox_rows()) == 1
    assert await _row_count() == 0


async def test_stock_entry_parks_its_due_date_line(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        assert (await _post(client, STOCK_ENTRY)).status_code == 202
        row = (await _inbox_rows())[0]
    assert present(row.snapshot)["secondary"] == ["DD: 2026-12-01"]
    assert row.item_ref == "grcy:p:12"


# --- the duplicate window ----------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_repeated_parked_body_within_ten_seconds_parks_once(hub: Hub) -> None:
    clock = _Clock()
    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=clock)
        await _set_rules(INBOX)
        first = await _post(client)
        clock.now += 5
        second = await _post(client)
        assert second.json()["outcome"] == "duplicate"
        assert second.json()["item_ids"] == first.json()["item_ids"]
        rows = await _inbox_rows()
        assert len(rows) == 1 and rows[0].copies == 1
        clock.now += 6  # 11 s after the first: the window has closed
        third = await _post(client)
        assert third.json()["outcome"] == "parked"
        assert third.json()["item_ids"] == first.json()["item_ids"]
        rows = await _inbox_rows()
    assert len(rows) == 1 and rows[0].copies == 2  # merged into the same line


async def test_a_rule_change_inside_the_window_makes_the_repeat_a_new_request(hub: Hub) -> None:
    import app.db.engine as eng

    clock = _Clock()
    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=clock)
        await _set_rules(INBOX)
        await _post(client)
        async with eng.async_session() as s:  # an admin saves the rules: the version moves on
            row = await s.get(IntegrationPrintDefault, "grocy")
            assert row is not None
            row.version += 1
            await s.commit()
        clock.now += 5
        again = await _post(client)
    # decided afresh by the rule set now in force, not answered with the earlier result
    assert again.json()["outcome"] == "parked"


async def test_another_key_or_body_is_not_a_duplicate(hub: Hub) -> None:
    clock = _Clock()
    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=clock)
        await _set_rules(INBOX)
        await _post(client)
        other = await _post(client, {"product": "Oat milk", "grocycode": "grcy:p:13"})
        assert other.json()["outcome"] == "parked"
        assert len(await _inbox_rows()) == 2


async def test_print_now_repeat_is_unchanged(hub: Hub) -> None:
    clock = _Clock()
    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=clock)
        await _set_rules(_print_now())
        first = await _post(client)
        second = await _post(client)
        assert first.json()["outcome"] == second.json()["outcome"] == "printed"
        assert first.json()["job_id"] != second.json()["job_id"]
        await _ends(first.json()["job_id"], "done")
        await _ends(second.json()["job_id"], "done")
    assert len(hub.backend.printed_images) == 2


# --- content errors never park -----------------------------------------------------------------

_JSON = {"content-type": "application/json"}


@pytest.mark.parametrize(
    "send",
    [
        {"content": b"{not json", "headers": _JSON},
        {"json": ["grcy:p:12"]},
        {"json": {"product": "Oat", "grocycode": "grcy:x:1"}},
        {"json": {"chore": "Descale kettle", "grocycode": "grcy:p:12"}},  # wrong type
        {"json": {"grocycode": "grcy:p:12"}},  # no name field
        {"json": {"product": 123, "grocycode": "grcy:p:12"}},  # non-string upstream value
    ],
    ids=["not-json", "array", "unknown-code", "wrong-type", "missing-name", "non-string"],
)
async def test_content_errors_never_park(hub: Hub, send: dict[str, Any]) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await client.post(f"{URL}?token={PRINT_KEY}", **send)
        assert r.status_code == 202, r.text
        assert r.json()["outcome"] == "rejected"
        assert r.json()["item_ids"] == []
        assert await _inbox_rows() == []
    assert await _row_count() == 0


async def test_oversized_body_parks_nothing(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await client.post(
            f"{URL}?token={PRINT_KEY}", content=b" " * (MAX_GROCY_LABEL_BODY + 1), headers=_JSON
        )
        assert r.status_code == 413
        assert await _inbox_rows() == []


async def test_content_error_with_a_print_now_target_is_a_failed_job(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX, [([], _outcome(_print_now(), INBOX))])
        r = await _post(client, {"product": "Oat", "grocycode": "grcy:x:1"})
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["outcome"] == "rejected" and body["item_ids"] == []
        row = await _ends(body["job_id"], "failed")
        assert await _inbox_rows() == []
    assert row.error is not None and row.error.startswith("grocy_label_invalid")


# --- pre-checks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("printer", ["tape-gone", "tape-off"])
async def test_unusable_print_now_printer_keeps_its_503_and_parks_nothing(
    hub: Hub, printer: str
) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX, [([], _outcome(INBOX, _print_now(printer)))])
        r = await _post(client)
        assert r.status_code == 503, r.text
        assert _error_code(r.json()) == "grocy_label_printer_unavailable"
        assert await _inbox_rows() == []
    assert await _row_count() == 0


async def test_one_failing_print_now_stores_and_prints_nothing(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX, [([], _outcome(_print_now(), INBOX, _print_now("tape-gone")))])
        r = await _post(client)
        assert r.status_code == 503, r.text
        assert await _inbox_rows() == []
    assert await _row_count() == 0
    assert hub.backend.printed_images == []


async def test_restricted_key_is_refused_for_a_print_now_decision(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX, [([], _outcome(INBOX, _print_now()))])
        r = await _post(client, token=RESTRICTED_KEY)
        assert r.status_code == 403, r.text
        assert await _inbox_rows() == []


async def test_inbox_only_decisions_need_no_printer_access(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await _post(client, token=RESTRICTED_KEY)
        assert r.status_code == 202, r.text
        assert r.json()["outcome"] == "parked"


async def test_inbox_only_key_is_still_refused_on_this_route(hub: Hub) -> None:
    import app.db.engine as eng

    from tests.integration.test_grocy_label_webhook import _key

    inbox_key = _key("grocyinbox", "I")
    async with eng.async_session() as s:
        s.add(_key_row(inbox_key, ["inbox"]))
        await s.commit()
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await _post(client, token=inbox_key)
        assert r.status_code == 403, r.text
        assert await _inbox_rows() == []


# --- secrets -------------------------------------------------------------------------------------


async def test_token_never_appears_in_answer_logs_or_parked_line(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await _post(client)
        assert r.status_code == 202
        # The test client's own request log is the caller's, not the hub's.
        hub_logs = "\n".join(
            rec.getMessage()
            for rec in caplog.records
            if not rec.name.startswith(("httpx", "httpcore"))
        )
        dumped = r.text + hub_logs
        for row in await _inbox_rows():
            dumped += json.dumps(row.snapshot) + json.dumps(row.layout) + str(row.origin_detail)
    assert PRINT_KEY not in dumped
    assert PRINT_KEY[:20] not in dumped


# --- corrupt rules -------------------------------------------------------------------------


async def test_a_corrupt_stored_rule_is_skipped_and_evaluation_continues(
    hub: Hub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    async with hub.running() as (client, _app):
        await _set_rules(
            INBOX,
            raw_rules=[
                {
                    "name": "SECRET-RULE-NAME",
                    "conditions": [],
                    "outcome": {"kind": "print", "decisions": [{"target": "nowhere"}]},
                },
                {
                    "name": "bad-op",
                    "conditions": [{"property": "label_type", "op": "contains", "value": "p"}],
                    "outcome": {"kind": "skip"},
                },
                {
                    "name": "good",
                    "conditions": [],
                    "outcome": {"kind": "skip"},
                },
            ],
        )
        r = await _post(client)
        assert r.status_code == 202, r.text
        assert r.json()["outcome"] == "skipped"  # the third rule decided
    assert "SECRET-RULE-NAME" not in caplog.text
    assert "nowhere" not in caplog.text


async def test_a_corrupt_default_falls_back_to_the_inbox(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules({"target": "print_now", "copies": 99})
        r = await _post(client)
        assert r.status_code == 202, r.text
        assert r.json()["outcome"] == "parked"


async def test_job_id_present_when_something_printed_and_null_when_parked(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(
            INBOX,
            [([{"property": "label_type", "op": "is", "value": "chore"}], _outcome(_print_now()))],
        )
        printed = await _post(client, CHORE)
        parked = await _post(client)
        assert printed.json()["job_id"] is not None
        assert parked.json()["job_id"] is None
        await _ends(printed.json()["job_id"], "done")


async def test_copies_of_a_print_now_decision_make_one_job_each(hub: Hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(_print_now(copies=2))
        r = await _post(client)
        ids = r.json()["job_ids"]
        assert len(ids) == 2 and r.json()["job_id"] == ids[0]
        for job_id in ids:
            await _ends(job_id, "done")
    assert len(hub.backend.printed_images) == 2


async def test_a_stop_between_two_copies_answers_with_the_copy_that_is_queued(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The signal lands after copy 1 is accepted: the answer is 202 with that one job (it prints
    after the restart), never a 503 that makes Grocy send the label again and print copy 1 twice.
    A stop before the first copy stays the plain 503."""
    from app.inbox import grocy_execute

    async with hub.running() as (client, app):
        await _set_rules(_print_now(copies=2))
        real = grocy_execute._accept

        async def accept_then_stop(*a: Any, **k: Any) -> Any:
            job = await real(*a, **k)
            app.state.print_queue.begin_drain()
            return job

        with monkeypatch.context() as patched:
            patched.setattr(grocy_execute, "_accept", accept_then_stop)
            r = await _post(client)

        assert r.status_code == 202, r.text
        assert r.json()["outcome"] == "printed"
        assert len(r.json()["job_ids"]) == 1
        again = await _post(client)  # copy 1 is queued; the door is closed for anything new
        assert again.status_code == 503, again.text


async def test_event_is_published_after_the_commit(hub: Hub) -> None:
    async with hub.running() as (client, app):
        await _set_rules(INBOX)
        queue = app.state.event_bus.subscribe("inbox", "t15")
        try:
            r = await _post(client)
            assert r.status_code == 202
            event = await queue.get()
        finally:
            app.state.event_bus.unsubscribe("inbox", "t15")
        rows = await _inbox_rows()  # the line is readable when the event arrives
    assert event is not None and event.event_type == "inbox.changed"
    assert event.data["reason"] == "added"
    assert event.data["item_ids"] == r.json()["item_ids"] == [str(rows[0].id)]
    assert event.data["labels"] == 1
    assert "Oat milk" not in json.dumps(event.data)  # counts and ids only


_ = (ApiKey, DbJob)  # imported for the model registry


# --- a full inbox refuses the whole call; a failed print leaves no line (fix round 1) ----------


async def _set_inbox_max(app: Any, value: int) -> None:
    import app.db.engine as eng

    async with eng.async_session() as s:
        await app.state.settings_store.set_many(s, {"inbox.max_items": value})


async def test_full_inbox_answers_409_and_leaves_nothing_behind(hub: Hub) -> None:
    clock = _Clock()
    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=clock)
        await _set_rules(
            INBOX,
            [
                (
                    [{"property": "label_type", "op": "is", "value": "chore"}],
                    _outcome(_print_now(), INBOX),
                )
            ],
        )
        await _set_inbox_max(app, 1)
        # The webhook key holds its share after this one; its lines count for it.
        assert (await _post(client)).json()["outcome"] == "parked"
        r = await _post(client, CHORE)
        assert r.status_code == 409, r.text
        assert (
            r.json()["detail"]["error_code"] == "inbox_key_limit_reached"
        )  # the webhook's key counts
        assert PRINT_KEY not in r.text
        assert len(await _inbox_rows()) == 1  # only the first line
        assert await _row_count() == 0  # nothing was printed
        assert hub.backend.printed_images == []
        # Room is freed; the same call is processed, not answered as a duplicate.
        await _set_inbox_max(app, 10)
        retry = await _post(client, CHORE)
        assert retry.status_code == 202, retry.text
        assert retry.json()["outcome"] == "mixed"
        assert len(retry.json()["job_ids"]) == 1 and len(retry.json()["item_ids"]) == 1
        await _ends(retry.json()["job_id"], "done")
        assert len(await _inbox_rows()) == 2


@pytest.mark.parametrize("merge", [False, True], ids=["new-line", "merged-line"])
async def test_a_failed_print_after_parking_leaves_no_line_behind(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, merge: bool
) -> None:
    from app.inbox import grocy_execute

    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX, [([], _outcome(INBOX, _print_now()))])
        if merge:  # the line exists already (another day's call): the park would merge into it
            await _set_rules(INBOX)
            assert (await _post(client)).json()["outcome"] == "parked"
            app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
            await _set_rules(INBOX, [([], _outcome(INBOX, _print_now()))])
        before = [(row.id, row.copies) for row in await _inbox_rows()]

        async def boom(*_a: Any, **_k: Any) -> UUID:
            raise RuntimeError("storage failure")

        real_accept = grocy_execute._accept
        monkeypatch.setattr(grocy_execute, "_accept", boom)
        with pytest.raises(RuntimeError):
            await _post(client)
        assert [(row.id, row.copies) for row in await _inbox_rows()] == before
        monkeypatch.setattr(grocy_execute, "_accept", real_accept)
        retry = await _post(client)  # the failed call left no window entry behind
        assert retry.status_code == 202, retry.text
        assert retry.json()["outcome"] == "mixed"
        await _ends(retry.json()["job_id"], "done")


# --- the undo of a park is guarded (fix round 2) -----------------------------------------


async def _interleaved_failure(
    hub: Hub,
    monkeypatch: pytest.MonkeyPatch,
    between: Any,
    *,
    existing: bool = False,
) -> tuple[list[Any], Any]:
    """Post a mixed call whose print fails; ``between(session, item)`` runs after the park."""
    import app.db.engine as eng
    from app.inbox import grocy_execute

    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX)
        if existing:
            assert (await _post(client)).json()["outcome"] == "parked"
            app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX, [([], _outcome(INBOX, _print_now()))])

        async def hook(*_a: Any, **_k: Any) -> UUID:
            async with eng.async_session() as s:
                item = (await s.execute(select(InboxItem))).scalars().one()
                await between(s, item)
                await s.commit()
            raise RuntimeError("storage failure")

        monkeypatch.setattr(grocy_execute, "_accept", hook)
        with pytest.raises(RuntimeError):
            await _post(client)
        return await _inbox_rows(), app


async def test_unpark_leaves_a_line_alone_that_another_caller_changed(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def edit(_s: Any, item: InboxItem) -> None:
        item.copies = 4  # someone raised the copies after this call parked
        item.version += 1

    rows, _app = await _interleaved_failure(hub, monkeypatch, edit)
    assert [(row.copies, row.version) for row in rows] == [(4, 2)]


async def test_unpark_leaves_a_merged_line_alone_that_another_caller_changed(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def merge(_s: Any, item: InboxItem) -> None:
        item.copies += 1  # a third caller merged into it
        item.version += 1

    rows, _app = await _interleaved_failure(hub, monkeypatch, merge, existing=True)
    assert [row.copies for row in rows] == [3]  # 1 existing + 1 ours + 1 theirs, none taken back


async def test_unpark_leaves_a_claimed_line_alone(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    async def claim(_s: Any, item: InboxItem) -> None:
        item.claim_id = uuid4()  # a print holds the line; claiming does not change the version
        item.claimed_until = datetime.now(UTC) + timedelta(minutes=5)

    rows, _app = await _interleaved_failure(hub, monkeypatch, claim)
    assert len(rows) == 1 and rows[0].claim_id is not None


async def test_unpark_takes_back_an_untouched_line(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nothing(_s: Any, _item: InboxItem) -> None:
        return None

    rows, _app = await _interleaved_failure(hub, monkeypatch, nothing)
    assert rows == []


async def test_unpark_ignores_an_outcome_it_cannot_undo(hub: Hub) -> None:
    """Only ``parked`` and ``merged`` are undone; anything else leaves the line as it is."""
    from types import SimpleNamespace

    from app.inbox import grocy_execute

    async with hub.running() as (client, app):
        await _set_rules(INBOX)
        item_id = UUID((await _post(client)).json()["item_ids"][0])
        import app.db.engine as eng

        async with eng.async_session() as s:
            version = (await s.get(InboxItem, item_id)).version  # type: ignore[union-attr]
            await grocy_execute._unpark(
                SimpleNamespace(app=app),  # type: ignore[arg-type]
                s,
                [grocy_execute._Added(item_id, "unchanged", 1, version)],
                auth=SimpleNamespace(api_key_id=uuid4()),  # type: ignore[arg-type]
                body_hash="x",
            )
        rows = await _inbox_rows()
    assert [(row.id, row.copies) for row in rows] == [(item_id, 1)]


# --- the version is recorded inside the park transaction (fix round 3) -------------------------


async def test_an_edit_right_after_the_park_commit_is_not_undone(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window between the park commit and the next step must not count as "ours"."""
    import app.db.engine as eng
    from app.inbox import grocy_execute

    real_summary = events_inbox_summary
    fired: list[bool] = []

    async def edit_then_summary(session: Any, **kw: Any) -> Any:
        if not fired:  # the first post-commit step of the park
            fired.append(True)
            async with eng.async_session() as s:
                item = (await s.execute(select(InboxItem))).scalars().one()
                item.copies = 5
                item.version += 1
                await s.commit()
        return await real_summary(session, **kw)

    async def boom(*_a: Any, **_k: Any) -> UUID:
        raise RuntimeError("storage failure")

    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX, [([], _outcome(INBOX, _print_now()))])
        monkeypatch.setattr(grocy_execute, "inbox_summary", edit_then_summary)
        monkeypatch.setattr(grocy_execute, "_accept", boom)
        with pytest.raises(RuntimeError):
            await _post(client)
        rows = await _inbox_rows()
    assert [row.copies for row in rows] == [5]


@pytest.mark.parametrize("existing", [False, True], ids=["new-line", "merged-line"])
async def test_two_decisions_on_one_line_are_undone_as_a_total(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    from app.inbox import grocy_execute

    async def boom(*_a: Any, **_k: Any) -> UUID:
        raise RuntimeError("storage failure")

    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX)
        if existing:
            assert (await _post(client)).json()["outcome"] == "parked"
            app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        before = [(row.id, row.copies) for row in await _inbox_rows()]
        await _set_rules(INBOX, [([], _outcome(INBOX, INBOX, _print_now()))])
        monkeypatch.setattr(grocy_execute, "_accept", boom)
        with pytest.raises(RuntimeError):
            await _post(client)
        rows = await _inbox_rows()
    # a new line (parked wins over the merge into it) goes entirely; a merged one loses both copies
    assert [(row.id, row.copies) for row in rows] == before


# --- the undo subtracts what was added, and checks every guard before deleting (fix round 4) ----


async def test_unpark_of_a_capped_merge_subtracts_only_the_copies_that_were_added(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """9 existing + 5 requested is capped at 10: a failed print takes back 1, not 5."""
    import app.db.engine as eng
    from app.inbox import grocy_execute

    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX)
        assert (await _post(client)).json()["outcome"] == "parked"
        async with eng.async_session() as s:
            row = (await s.execute(select(InboxItem))).scalars().one()
            row.copies = 9
            row.version += 1
            await s.commit()
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(INBOX, [([], _outcome({**INBOX, "copies": 5}, _print_now()))])

        async def boom(*_a: Any, **_k: Any) -> UUID:
            raise RuntimeError("storage failure")

        monkeypatch.setattr(grocy_execute, "_accept", boom)
        with pytest.raises(RuntimeError):
            await _post(client)
        rows = await _inbox_rows()
    assert [row.copies for row in rows] == [9]


async def test_unpark_of_two_new_lines_takes_both_back(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting the first line must not break the guard check of the second (expired rows)."""
    from app.inbox import grocy_execute

    other = {"kind": "content_type", "content_type": "qr_only"}
    async with hub.running() as (client, app):
        app.state.grocy_duplicate_window = DuplicateWindow(10.0, clock=_Clock())
        await _set_rules(
            INBOX,
            [([], _outcome(INBOX, {**INBOX, "layout": other}, _print_now()))],
        )

        async def boom(*_a: Any, **_k: Any) -> UUID:
            raise RuntimeError("storage failure")

        monkeypatch.setattr(grocy_execute, "_accept", boom)
        with pytest.raises(RuntimeError):
            await _post(client)
        rows = await _inbox_rows()
    assert rows == []
