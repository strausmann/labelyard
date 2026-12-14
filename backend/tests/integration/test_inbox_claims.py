# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Claims on inbox lines and the settlement after a print (P3 spec 6.1, 8.4, Task 9)."""

from __future__ import annotations

import socket
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.inbox import claims as claims_module
from app.inbox.claims import (
    CLAIM_TTL,
    InboxItemPrintingError,
    LineRef,
    PrintedLine,
    apply_printed,
    claim_lines,
    finish_print,
    release_claim,
)
from app.inbox.idempotency import remember
from app.inbox.images import check_image
from app.inbox.service import (
    InboxItemChangedError,
    InboxItemNotFoundError,
    InboxLimits,
    NewImageLine,
    NewLabelLine,
    add_image_line,
    add_label_line,
    remove_lines,
    update_item,
)
from app.inbox.snapshot import to_snapshot
from app.models.inbox import InboxIdempotency, InboxImage, InboxItem, InboxState
from app.repositories.write_lock import write_transaction
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
LIMITS = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=64 * 1024 * 1024)


@pytest.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]):
    async with async_session_factory() as s:
        yield s


async def _park(
    session: AsyncSession, title: str = "Milk", *, copies: int = 1, ref: str | None = "grcy:p:1"
) -> UUID:
    async with write_transaction(session):
        result = await add_label_line(
            session,
            NewLabelLine(
                source_app="grocy",
                item_ref=ref,
                layout=LAYOUT,
                snapshot=to_snapshot({"title": title}),
                copies=copies,
                refreshable=True,
                origin="ui",
                origin_detail=None,
            ),
            limits=LIMITS,
            now=NOW,
        )
    await session.commit()
    return result.item_id


async def _row(session: AsyncSession, item_id: UUID) -> InboxItem | None:
    return (
        await session.execute(
            select(InboxItem)
            .where(InboxItem.id == item_id)  # type: ignore[arg-type]
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _revision(session: AsyncSession) -> int:
    session.expire_all()
    state = await session.get(InboxState, 1)
    return state.revision if state else 0


def _utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.replace(tzinfo=UTC)


async def test_claim_takes_lines_and_sets_expiry(session: AsyncSession) -> None:
    item_id = await _park(session, copies=3)
    claim_id, lines = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    (line,) = lines
    assert (line.id, line.copies, line.kind, line.source_app) == (item_id, 3, "label", "grocy")
    assert (
        (line.snapshot or {}).get("title") == "Milk" and line.refreshable and line.snapshot_complete
    )
    row = await _row(session, item_id)
    assert row is not None
    assert row.claim_id == claim_id
    assert _utc(row.claimed_until) == NOW + CLAIM_TTL
    assert timedelta(minutes=5) == CLAIM_TTL


async def test_claim_and_release_bump_the_version(session: AsyncSession) -> None:
    item_id = await _park(session)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    assert line.version == 2  # the returned line carries the post-claim version
    row = await _row(session, item_id)
    assert row is not None and row.version == 2
    assert await release_claim(session, claim_id, bus=None) == 1
    row = await _row(session, item_id)
    assert row is not None
    assert (row.version, row.claim_id, row.claimed_until) == (3, None, None)


async def test_release_is_idempotent_and_touches_only_its_own_claim(
    session: AsyncSession,
) -> None:
    a = await _park(session, "A", ref="grcy:p:1")
    b = await _park(session, "B", ref="grcy:p:2")
    claim_a, _ = await claim_lines(session, [LineRef(a, 1)], now=NOW, bus=None)
    claim_b, _ = await claim_lines(session, [LineRef(b, 1)], now=NOW, bus=None)
    assert await release_claim(session, claim_a, bus=None) == 1
    assert await release_claim(session, claim_a, bus=None) == 0  # no second bump
    assert await release_claim(session, uuid4(), bus=None) == 0
    row_a, row_b = await _row(session, a), await _row(session, b)
    assert row_a is not None and row_b is not None
    assert (row_a.version, row_a.claim_id) == (3, None)
    assert (row_b.version, row_b.claim_id) == (2, claim_b)


async def test_second_claim_of_the_same_lines_is_refused(session: AsyncSession) -> None:
    item_id = await _park(session)
    first, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    with pytest.raises(InboxItemPrintingError) as err:
        await claim_lines(
            session, [LineRef(item_id, line.version)], now=NOW + timedelta(minutes=1), bus=None
        )
    assert err.value.status == 409 and err.value.error_code == "inbox_item_printing"
    row = await _row(session, item_id)
    assert row is not None and row.claim_id == first  # the first claim is untouched


async def test_a_refused_claim_takes_none_of_the_lines(session: AsyncSession) -> None:
    a = await _park(session, "A", ref="grcy:p:1")
    b = await _park(session, "B", ref="grcy:p:2")
    _, (line_b,) = await claim_lines(session, [LineRef(b, 1)], now=NOW, bus=None)
    with pytest.raises(InboxItemPrintingError):
        await claim_lines(session, [LineRef(a, 1), LineRef(b, line_b.version)], now=NOW, bus=None)
    row_a = await _row(session, a)
    assert row_a is not None and (row_a.claim_id, row_a.version) == (None, 1)


async def test_expired_claim_can_be_taken_over(session: AsyncSession) -> None:
    item_id = await _park(session)
    first, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    later = NOW + CLAIM_TTL  # the claim ends exactly now: not live any more
    second, (taken,) = await claim_lines(
        session, [LineRef(item_id, line.version)], now=later, bus=None
    )
    assert second != first and taken.version == 3
    row = await _row(session, item_id)
    assert row is not None and row.claim_id == second
    assert _utc(row.claimed_until) == later + CLAIM_TTL


async def test_claim_is_still_live_one_second_before_expiry(session: AsyncSession) -> None:
    item_id = await _park(session)
    _, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    with pytest.raises(InboxItemPrintingError):
        await claim_lines(
            session,
            [LineRef(item_id, line.version)],
            now=NOW + CLAIM_TTL - timedelta(seconds=1),
            bus=None,
        )


async def test_stale_version_is_409_and_nothing_is_claimed(session: AsyncSession) -> None:
    a = await _park(session, "A", ref="grcy:p:1")
    b = await _park(session, "B", ref="grcy:p:2")
    with pytest.raises(InboxItemChangedError) as err:
        await claim_lines(session, [LineRef(a, 1), LineRef(b, 7)], now=NOW, bus=None)
    assert err.value.status == 409 and err.value.item_id == b
    for item_id in (a, b):
        row = await _row(session, item_id)
        assert row is not None and (row.claim_id, row.version) == (None, 1)


async def test_unknown_line_is_404(session: AsyncSession) -> None:
    with pytest.raises(InboxItemNotFoundError):
        await claim_lines(session, [LineRef(uuid4(), 1)], now=NOW, bus=None)


async def test_claim_runs_no_network_call(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id = await _park(session)

    async def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a claim must not look anything up")

    def no_socket(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a claim must not open a connection")

    monkeypatch.setattr("app.inbox.lookup.lookup_snapshot", boom)
    monkeypatch.setattr("app.inbox.resolve.lookup_snapshot", boom)
    monkeypatch.setattr(socket.socket, "connect", no_socket)
    _, lines = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    assert len(lines) == 1


async def test_claim_rolls_back_when_the_write_fails(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id = await _park(session)

    async def failing_flush(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(session, "flush", failing_flush)
    with pytest.raises(RuntimeError):
        await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    monkeypatch.undo()
    row = await _row(session, item_id)
    assert row is not None and (row.claim_id, row.version) == (None, 1)


async def test_a_released_claim_makes_the_line_claimable_again(session: AsyncSession) -> None:
    """``release_claim`` frees the line; the route's own exit paths are tested in
    ``api/test_inbox_print_tape.py`` (``_assert_kept_and_free`` after each refusal)."""
    item_id = await _park(session)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    try:
        raise RuntimeError("the print failed")
    except RuntimeError:
        await release_claim(session, claim_id, bus=None)
    _, (again,) = await claim_lines(
        session, [LineRef(item_id, line.version + 1)], now=NOW, bus=None
    )
    assert again.version == line.version + 2


async def test_finish_removes_printed_reduces_partial_keeps_changed(
    session: AsyncSession,
) -> None:
    done = await _park(session, "Done", copies=2, ref="grcy:p:1")
    partial = await _park(session, "Partial", copies=5, ref="grcy:p:2")
    edited = await _park(session, "Edited", copies=2, ref="grcy:p:3")
    untouched = await _park(session, "Untouched", copies=1, ref="grcy:p:4")
    claim_id, lines = await claim_lines(
        session, [LineRef(i, 1) for i in (done, partial, edited, untouched)], now=NOW, bus=None
    )
    version = {line.id: line.version for line in lines}
    # copies edited meanwhile: proceeds on the server, the print reports the line as kept
    async with write_transaction(session):
        await update_item(session, edited, version[edited], copies=4)
    await session.commit()
    before = await _revision(session)

    result = await finish_print(
        session,
        claim_id,
        [
            PrintedLine(done, 2, version[done]),
            PrintedLine(partial, 3, version[partial]),
            PrintedLine(edited, 2, version[edited]),
        ],
        job_ids=["job-1"],
        now=NOW,
        bus=None,
    )

    assert result.kept_changed == [edited]
    assert result.removed == [done]
    assert await _row(session, done) is None
    row = await _row(session, partial)
    assert row is not None
    assert (row.copies, row.version, row.claim_id, row.claimed_until) == (
        2,
        version[partial] + 1,
        None,
        None,
    )
    row = await _row(session, edited)
    assert row is not None and row.copies == 4 and row.claim_id is None
    row = await _row(session, untouched)
    assert row is not None and row.claim_id is None  # claimed but not printed: released
    assert await _revision(session) == before + 1


async def test_finish_deletes_the_image_rows_of_a_printed_image_line(
    session: AsyncSession,
) -> None:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (1, 2, 3)).save(buf, format="PNG")
    raw = buf.getvalue()
    async with write_transaction(session):
        added = await add_image_line(
            session,
            NewImageLine(
                source_app="manual",
                origin="api",
                origin_detail=None,
                image=check_image(raw),
                data=raw,
                medium_key="tape-12",
            ),
            limits=LIMITS,
            now=NOW,
        )
    await session.commit()
    claim_id, (line,) = await claim_lines(session, [LineRef(added.item_id, 1)], now=NOW, bus=None)
    assert line.kind == "image" and line.image_id is not None and line.snapshot is None
    await finish_print(
        session,
        claim_id,
        [PrintedLine(added.item_id, 1, line.version)],
        job_ids=["j"],
        now=NOW,
        bus=None,
    )
    count = (await session.execute(select(func.count()).select_from(InboxImage))).scalar_one()
    assert count == 0 and await _row(session, added.item_id) is None


async def test_a_duplicate_item_id_in_printed_is_refused_not_first_wins(
    session: AsyncSession,
) -> None:
    item_id = await _park(session, copies=2)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    async with write_transaction(session):
        with pytest.raises(ValueError, match="more than once"):
            await apply_printed(
                session,
                claim_id,
                [PrintedLine(item_id, 1, line.version), PrintedLine(item_id, 1, line.version)],
                job_ids=["j"],
                now=NOW,
            )
    session.expire_all()
    row = await _row(session, item_id)
    assert row is not None and row.copies == 2 and row.claim_id == claim_id  # nothing settled


async def test_finish_settles_the_printed_line_with_its_jobs(session: AsyncSession) -> None:
    item_id = await _park(session)
    async with write_transaction(session):
        await remember(session, "ui:k1", "h", item_id=item_id, outcome="parked")
    await session.commit()
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    await finish_print(
        session,
        claim_id,
        [PrintedLine(item_id, 1, line.version)],
        job_ids=["job-9"],
        now=NOW,
        bus=None,
    )
    session.expire_all()
    rec = (await session.execute(select(InboxIdempotency))).scalar_one()
    assert (rec.final_state, rec.job_ids) == ("printed", ["job-9"])
    assert _utc(rec.settled_at) == NOW


async def test_finish_after_claim_expiry_does_not_remove_a_line_another_claim_holds(
    session: AsyncSession,
) -> None:
    item_id = await _park(session, copies=2)
    first, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    second, (taken,) = await claim_lines(
        session, [LineRef(item_id, line.version)], now=NOW + CLAIM_TTL, bus=None
    )
    result = await finish_print(
        session,
        first,
        [PrintedLine(item_id, 2, line.version)],
        job_ids=["j"],
        now=NOW + CLAIM_TTL,
        bus=None,
    )
    assert result.kept_changed == [item_id] and result.removed == []
    row = await _row(session, item_id)
    assert row is not None
    assert (row.claim_id, row.version, row.copies) == (second, taken.version, 2)


async def test_finish_for_a_line_removed_meanwhile_is_kept_changed_and_settles_nothing_twice(
    session: AsyncSession,
) -> None:
    item_id = await _park(session)
    async with write_transaction(session):
        await remember(session, "ui:k2", "h", item_id=item_id, outcome="parked")
    await session.commit()
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    async with write_transaction(session):
        await remove_lines(session, [(item_id, line.version)])  # settles "removed"
    await session.commit()
    before = await _revision(session)
    result = await finish_print(
        session, claim_id, [PrintedLine(item_id, 1, line.version)], job_ids=["j"], now=NOW, bus=None
    )
    assert result.kept_changed == [item_id] and result.removed == []
    session.expire_all()
    rec = (await session.execute(select(InboxIdempotency))).scalar_one()
    assert rec.final_state == "removed"  # write-once: the earlier settlement stays
    assert await _revision(session) == before  # nothing was written


async def test_finish_does_not_raise_when_nothing_was_printed(session: AsyncSession) -> None:
    item_id = await _park(session)
    claim_id, _ = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    result = await finish_print(session, claim_id, [], job_ids=[], now=NOW, bus=None)
    assert (result.kept_changed, result.removed) == ([], [])
    row = await _row(session, item_id)
    assert row is not None and row.claim_id is None


class _Bus:
    def __init__(self) -> None:
        self.events: list[Any] = []
        self._n = 0

    def next_event_id(self, _channel: str) -> int:
        self._n += 1
        return self._n

    def publish(self, _channel: str, event: Any) -> None:
        self.events.append(event)


async def test_finish_publishes_printed_after_commit(session: AsyncSession) -> None:
    item_id = await _park(session)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    bus = _Bus()
    await finish_print(
        session,
        claim_id,
        [PrintedLine(item_id, 1, line.version)],
        job_ids=["j"],
        now=NOW,
        bus=bus,  # type: ignore[arg-type]
    )
    (event,) = bus.events
    assert event.event_type == "inbox.changed"
    assert event.data["reason"] == "printed" and event.data["item_ids"] == [str(item_id)]
    assert event.data["lines"] == 0 and event.data["revision"] == await _revision(session)


async def test_finish_publishes_nothing_on_rollback(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    item_id = await _park(session)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)

    async def failing(*_a: Any, **_k: Any) -> int:
        raise RuntimeError("settle failed")

    monkeypatch.setattr(claims_module, "settle", failing)
    bus = _Bus()
    with pytest.raises(RuntimeError):
        await finish_print(
            session,
            claim_id,
            [PrintedLine(item_id, 1, line.version)],
            job_ids=["j"],
            now=NOW,
            bus=bus,  # type: ignore[arg-type]
        )
    monkeypatch.undo()
    assert bus.events == []
    row = await _row(session, item_id)
    assert row is not None and row.claim_id == claim_id  # nothing was removed


async def test_finish_of_an_unprinted_claim_releases_and_publishes_updated(
    session: AsyncSession,
) -> None:
    item_id = await _park(session)
    claim_id, _ = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    before = await _revision(session)
    bus = _Bus()
    await finish_print(session, claim_id, [], job_ids=[], now=NOW, bus=bus)  # type: ignore[arg-type]
    assert await _revision(session) == before + 1
    (event,) = bus.events
    assert event.data["reason"] == "updated" and event.data["item_ids"] == [str(item_id)]


async def test_claim_moves_the_revision_and_publishes_updated_after_commit(
    session: AsyncSession,
) -> None:
    item_id = await _park(session)
    before = await _revision(session)
    bus = _Bus()
    await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=bus)  # type: ignore[arg-type]
    assert await _revision(session) == before + 1
    (event,) = bus.events
    assert event.event_type == "inbox.changed" and event.data["reason"] == "updated"
    assert event.data["item_ids"] == [str(item_id)]
    assert event.data["revision"] == before + 1


async def test_refused_claim_moves_no_revision_and_publishes_nothing(
    session: AsyncSession,
) -> None:
    item_id = await _park(session)
    await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    before = await _revision(session)
    bus = _Bus()
    with pytest.raises(InboxItemPrintingError):
        await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=bus)  # type: ignore[arg-type]
    assert await _revision(session) == before and bus.events == []


async def test_release_moves_the_revision_and_publishes_updated(session: AsyncSession) -> None:
    item_id = await _park(session)
    claim_id, _ = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    before = await _revision(session)
    bus = _Bus()
    assert await release_claim(session, claim_id, bus=bus) == 1  # type: ignore[arg-type]
    assert await _revision(session) == before + 1
    (event,) = bus.events
    assert event.data["reason"] == "updated" and event.data["item_ids"] == [str(item_id)]
    # releasing again changes nothing: no bump, no event
    assert await release_claim(session, claim_id, bus=bus) == 0  # type: ignore[arg-type]
    assert await _revision(session) == before + 1 and len(bus.events) == 1


async def test_second_device_with_the_pre_claim_version_gets_printing(
    session: AsyncSession,
) -> None:
    item_id = await _park(session)
    await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    with pytest.raises(InboxItemPrintingError):
        await claim_lines(session, [LineRef(item_id, 1)], now=NOW + timedelta(minutes=1), bus=None)


async def test_stale_version_on_an_unclaimed_line_is_still_changed(session: AsyncSession) -> None:
    item_id = await _park(session)
    with pytest.raises(InboxItemChangedError):
        await claim_lines(session, [LineRef(item_id, 9)], now=NOW, bus=None)


async def test_apply_printed_runs_in_the_callers_transaction(session: AsyncSession) -> None:
    """B40: the reduction of a partly placed line lands with the caller's other writes."""
    item_id = await _park(session, copies=4)
    claim_id, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    try:
        async with write_transaction(session):
            outcome = await apply_printed(
                session, claim_id, [PrintedLine(item_id, 1, line.version)], job_ids=["j"], now=NOW
            )
            assert outcome.removed == []
            raise RuntimeError("the queue refused the job")
    except RuntimeError:
        pass
    row = await _row(session, item_id)
    assert row is not None and row.copies == 4 and row.claim_id == claim_id  # rolled back

    async with write_transaction(session):
        await apply_printed(
            session, claim_id, [PrintedLine(item_id, 1, line.version)], job_ids=["j"], now=NOW
        )
    await session.commit()
    row = await _row(session, item_id)
    assert row is not None and (row.copies, row.version) == (3, line.version + 1)


async def test_merge_of_a_new_add_into_a_claimed_line_is_blocked(session: AsyncSession) -> None:
    item_id = await _park(session, copies=2)
    claim_id, _ = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)

    async def add_again(when: datetime) -> Any:
        async with write_transaction(session):
            result = await add_label_line(
                session,
                NewLabelLine(
                    source_app="grocy",
                    item_ref="grcy:p:1",
                    layout=LAYOUT,
                    snapshot=to_snapshot({"title": "Milk"}),
                    copies=1,
                    refreshable=True,
                    origin="ui",
                    origin_detail=None,
                ),
                limits=LIMITS,
                now=when,
            )
        await session.commit()
        return result

    blocked = await add_again(NOW + timedelta(minutes=1))
    assert blocked.outcome == "parked" and blocked.item_id != item_id
    row = await _row(session, item_id)
    assert row is not None and row.copies == 2 and row.claim_id == claim_id
    # After the claim ended the original may merge again (the new line was parked first by
    # created_at order, so the older line is found first).
    merged = await add_again(NOW + CLAIM_TTL + timedelta(seconds=1))
    assert merged.outcome == "merged" and merged.item_id == item_id


async def test_merge_of_a_new_image_into_a_claimed_image_line_is_blocked(
    session: AsyncSession,
) -> None:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (9, 9, 9)).save(buf, format="PNG")
    raw = buf.getvalue()

    async def add(when: datetime) -> Any:
        async with write_transaction(session):
            res = await add_image_line(
                session,
                NewImageLine(
                    source_app="manual",
                    origin="api",
                    origin_detail=None,
                    image=check_image(raw),
                    data=raw,
                    medium_key="tape-12",
                ),
                limits=LIMITS,
                now=when,
            )
        await session.commit()
        return res

    first = await add(NOW)
    await claim_lines(session, [LineRef(first.item_id, 1)], now=NOW, bus=None)
    second = await add(NOW + timedelta(minutes=1))
    assert second.outcome == "parked" and second.item_id != first.item_id


async def test_finish_checks_the_claim_itself_not_only_the_version(session: AsyncSession) -> None:
    """Counter for the claim guard: the version matches, the claim is another print's."""
    item_id = await _park(session, copies=2)
    first, (line,) = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    second, (taken,) = await claim_lines(
        session, [LineRef(item_id, line.version)], now=NOW + CLAIM_TTL, bus=None
    )
    result = await finish_print(
        session,
        first,  # not the claim that holds the line
        [PrintedLine(item_id, 2, taken.version)],  # the current version
        job_ids=["j"],
        now=NOW + CLAIM_TTL,
        bus=None,
    )
    assert result.kept_changed == [item_id] and result.removed == []
    row = await _row(session, item_id)
    assert row is not None and row.claim_id == second and row.copies == 2


async def test_a_forgotten_bus_is_a_type_error_not_a_missing_event(session: AsyncSession) -> None:
    """``bus`` is required on the three functions that publish (controller ruling, Task 10)."""
    item_id = await _park(session)
    with pytest.raises(TypeError, match="bus"):
        await claim_lines(session, [LineRef(item_id, 1)], now=NOW)  # type: ignore[call-arg]
    claim_id, _ = await claim_lines(session, [LineRef(item_id, 1)], now=NOW, bus=None)
    with pytest.raises(TypeError, match="bus"):
        await release_claim(session, claim_id)  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="bus"):
        await finish_print(session, claim_id, [], job_ids=[])  # type: ignore[call-arg]
