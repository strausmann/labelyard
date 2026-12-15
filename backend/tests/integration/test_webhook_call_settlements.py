# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every path that settles a line notes it on the webhook call records (P3 Task 16b, B47, F6b)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest
from app.inbox.claims import LineRef, PrintedLine, claim_lines, finish_print
from app.inbox.service import (
    InboxLimits,
    NewLabelLine,
    add_label_line,
    clear,
    remove_lines,
)
from app.inbox.settlements import settle
from app.inbox.snapshot import to_snapshot
from app.models.inbox import InboxItem, InboxState
from app.models.webhook_call import WebhookCall
from app.repositories.write_lock import write_transaction
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.helpers.narrow import present

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
LIMITS = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=64 * 1024 * 1024)


@pytest.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]):
    async with async_session_factory() as s:
        yield s


async def _park(session: AsyncSession, title: str = "Milk") -> UUID:
    async with write_transaction(session):
        result = await add_label_line(
            session,
            NewLabelLine(
                source_app="grocy",
                item_ref=None,
                layout=LAYOUT,
                snapshot=to_snapshot({"title": title}),
                copies=1,
                refreshable=False,
                origin="ui",
                origin_detail=None,
            ),
            limits=LIMITS,
            now=NOW,
        )
    await session.commit()
    return result.item_id


async def _call(session: AsyncSession, *item_ids: UUID) -> UUID:
    row = WebhookCall(
        route="inbox/items",
        http_status=201,
        inbox_item_ids=[str(i) for i in item_ids],
        authenticated=True,
    )
    session.add(row)
    await session.commit()
    return row.id


async def _settlements(session: AsyncSession, call_id: UUID) -> list[dict]:
    session.expire_all()
    row = (
        await session.execute(
            select(WebhookCall)
            .where(WebhookCall.id == call_id)  # type: ignore[arg-type]
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return list(row.settlements or [])


async def test_finish_print_notes_printed_with_the_job_ids(session: AsyncSession) -> None:
    item_id = await _park(session)
    call_id = await _call(session, item_id)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    await finish_print(
        session,
        claim_id,
        [PrintedLine(item_id, 1, line.version)],
        job_ids=["job-1"],
        now=NOW,
        bus=None,
    )
    (note,) = await _settlements(session, call_id)
    assert (note["item_id"], note["state"], note["job_ids"]) == (str(item_id), "printed", ["job-1"])


async def test_remove_notes_removed(session: AsyncSession) -> None:
    item_id = await _park(session)
    call_id = await _call(session, item_id)
    async with write_transaction(session):
        await remove_lines(session, [(item_id, 1)])
    await session.commit()
    (note,) = await _settlements(session, call_id)
    assert (note["item_id"], note["state"], note["job_ids"]) == (str(item_id), "removed", [])


async def test_clear_notes_removed_for_every_line(session: AsyncSession) -> None:
    a = await _park(session, "A")
    b = await _park(session, "B")
    call_a = await _call(session, a)
    call_b = await _call(session, b)
    state = await session.get(InboxState, 1)
    assert state is not None
    async with write_transaction(session):
        await clear(session, state.revision)
    await session.commit()
    assert [n["state"] for n in await _settlements(session, call_a)] == ["removed"]
    assert [n["state"] for n in await _settlements(session, call_b)] == ["removed"]


async def test_a_call_that_did_not_name_the_line_is_left_alone(session: AsyncSession) -> None:
    item_id = await _park(session)
    other = await _park(session, "Other")
    stranger = await _call(session, other)
    async with write_transaction(session):
        await remove_lines(session, [(item_id, 1)])
    await session.commit()
    assert await _settlements(session, stranger) == []


async def test_settle_notes_expired_and_each_line_of_a_multi_line_call(
    session: AsyncSession,
) -> None:
    a = await _park(session, "A")
    b = await _park(session, "B")
    call_id = await _call(session, a, b)
    async with write_transaction(session):
        await settle(session, [a], "expired", now=NOW)
    await session.commit()
    notes = await _settlements(session, call_id)
    assert [(n["item_id"], n["state"]) for n in notes] == [(str(a), "expired")]
    async with write_transaction(session):
        await remove_lines(session, [(b, 1)])
    await session.commit()
    notes = await _settlements(session, call_id)
    assert [(n["item_id"], n["state"]) for n in notes] == [
        (str(a), "expired"),
        (str(b), "removed"),
    ]


async def _park_copies(session: AsyncSession, copies: int) -> UUID:
    async with write_transaction(session):
        result = await add_label_line(
            session,
            NewLabelLine(
                source_app="grocy",
                item_ref=None,
                layout=LAYOUT,
                snapshot=to_snapshot({"title": "Multi"}),
                copies=copies,
                refreshable=False,
                origin="ui",
                origin_detail=None,
            ),
            limits=LIMITS,
            now=NOW,
        )
    await session.commit()
    return result.item_id


async def _call_row(session: AsyncSession, call_id: UUID) -> WebhookCall:
    session.expire_all()
    return (
        await session.execute(
            select(WebhookCall)
            .where(WebhookCall.id == call_id)  # type: ignore[arg-type]
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def test_partly_printed_line_keeps_its_job_and_later_shows_removed(
    session: AsyncSession,
) -> None:
    item_id = await _park_copies(session, 3)
    call_id = await _call(session, item_id)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    await finish_print(
        session,
        claim_id,
        [PrintedLine(item_id, 1, line.version)],
        job_ids=["job-1"],
        now=NOW,
        bus=None,
    )
    row = await _call_row(session, call_id)
    assert row.job_ids == ["job-1"] and not row.settlements  # still parked, job noted
    async with write_transaction(session):
        (current,) = (await session.execute(select(InboxItem))).scalars().all()
        await remove_lines(session, [(item_id, current.version)])
    await session.commit()
    row = await _call_row(session, call_id)
    assert row.job_ids == ["job-1"]
    assert [(n["item_id"], n["state"]) for n in present(row.settlements)] == [
        (str(item_id), "removed")
    ]


async def test_a_second_partial_print_with_the_same_job_is_noted_once(
    session: AsyncSession,
) -> None:
    item_id = await _park_copies(session, 3)
    call_id = await _call(session, item_id)
    for _ in range(2):
        version = (await _only_item(session)).version
        claim_id, (line,) = await claim_lines(
            session, [LineRef(item_id, version)], now=NOW, bus=None
        )
        await finish_print(
            session,
            claim_id,
            [PrintedLine(item_id, 1, line.version)],
            job_ids=["job-1"],
            now=NOW,
            bus=None,
        )
    assert (await _call_row(session, call_id)).job_ids == ["job-1"]


async def test_a_malformed_call_record_never_blocks_removal(session: AsyncSession) -> None:
    item_id = await _park(session)
    good = await _call(session, item_id)
    bad = WebhookCall(route="inbox/items", http_status=201, inbox_item_ids=[], authenticated=True)
    bad.inbox_item_ids = 7  # type: ignore[assignment]  # a JSON number, not a list
    session.add(bad)
    await session.commit()
    async with write_transaction(session):
        removed = await remove_lines(session, [(item_id, 1)])
    await session.commit()
    assert removed == [item_id]
    assert (await session.execute(select(InboxItem))).first() is None
    assert [n["state"] for n in await _settlements(session, good)] == ["removed"]


async def test_a_database_error_on_the_log_never_blocks_settling(session: AsyncSession) -> None:
    item_id = await _park_copies(session, 2)
    await _call(session, item_id)
    await session.execute(text("ALTER TABLE webhook_calls RENAME TO webhook_calls_gone"))
    await session.commit()
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    result = await finish_print(
        session, claim_id, [PrintedLine(item_id, 1, line.version)], job_ids=["j"], now=NOW, bus=None
    )
    assert result.reduced == [item_id]
    async with write_transaction(session):
        await remove_lines(session, [(item_id, (await _only_item(session)).version)])
    await session.commit()
    assert (await session.execute(select(InboxItem))).first() is None
    await session.execute(text("ALTER TABLE webhook_calls_gone RENAME TO webhook_calls"))
    await session.commit()


async def _only_item(session: AsyncSession) -> InboxItem:
    session.expire_all()
    return (await session.execute(select(InboxItem))).scalars().one()


async def test_calls_naming_matches_in_the_database_across_chunks(session: AsyncSession) -> None:
    from uuid import uuid4

    from app.inbox.settlements import _calls_naming

    item_id = await _park(session)
    named = await _call(session, item_id)
    await _call(session, uuid4())  # names another line
    other = WebhookCall(route="inbox/items", http_status=201, inbox_item_ids=[], authenticated=True)
    other.inbox_item_ids = "not-a-list"  # type: ignore[assignment]
    session.add(other)
    await session.commit()
    wanted = {str(uuid4()) for _ in range(1200)} | {str(item_id)}  # three chunks
    rows = await _calls_naming(session, wanted)
    assert [r.id for r in rows] == [named]
    assert await _calls_naming(session, set()) == []
