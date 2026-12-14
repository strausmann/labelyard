# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Expiry warning, removal, notice and the scheduled purge (P3 Task 26, M14, I5)."""

from __future__ import annotations

import io
import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from app.inbox import expiry
from app.inbox.claims import LineRef, claim_lines
from app.inbox.events import INBOX_CHANGED, INBOX_CHANNEL, INBOX_EXPIRING
from app.inbox.expiry import ExpiryResult, expire_once
from app.inbox.idempotency import remember
from app.inbox.images import check_image
from app.inbox.service import (
    InboxLimits,
    NewImageLine,
    NewLabelLine,
    add_image_line,
    add_label_line,
)
from app.inbox.snapshot import to_snapshot
from app.models.app_setting import AppSetting
from app.models.inbox import (
    InboxIdempotency,
    InboxImage,
    InboxItem,
    InboxRefresh,
    InboxRefreshItem,
)
from app.models.webhook_call import WebhookCall
from app.repositories.write_lock import write_transaction
from app.seed.sheet_seed import NOTICES_KEY
from app.services.event_bus import EventBus
from app.settings_store import SettingsStore
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
LIMITS = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=64 * 1024 * 1024)


@pytest.fixture
async def factory(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> async_sessionmaker[AsyncSession]:
    return async_session_factory


@pytest.fixture
async def session(factory: async_sessionmaker[AsyncSession]):
    async with factory() as s:
        yield s


def _label(ref: str = "grcy:p:1", title: str = "Milk") -> NewLabelLine:
    return NewLabelLine(
        source_app="grocy",
        item_ref=ref,
        layout=LAYOUT,
        snapshot=to_snapshot({"title": title}),
        copies=1,
        refreshable=True,
        origin="webhook",
        origin_detail="stock_added",
    )


async def _park(
    session: AsyncSession, expires_at: datetime, ref: str = "grcy:p:1", copies: int = 1
) -> UUID:
    """A line whose ``expires_at`` is exactly ``expires_at``."""
    async with write_transaction(session):
        result = await add_label_line(session, _label(ref), limits=LIMITS, now=NOW)
        item = await session.get(InboxItem, result.item_id)
        assert item is not None
        item.expires_at = expires_at
        item.copies = copies
        session.add(item)
    await session.commit()
    return result.item_id


async def _items(session: AsyncSession) -> list[InboxItem]:
    session.expire_all()
    return list((await session.execute(select(InboxItem))).scalars())


def _events(bus: EventBus, name: str = "s1") -> list:
    queue = bus.subscribe(INBOX_CHANNEL, name)
    return [queue]


def _drain(queue) -> list:
    out = []
    while not queue.empty():
        out.append(queue.get_nowait())
    return out


async def _notices(session: AsyncSession) -> list[dict]:
    session.expire_all()
    row = await session.get(AppSetting, NOTICES_KEY)
    return json.loads(row.value_json) if row and row.value_json else []


async def test_warns_once_per_line(factory, session) -> None:
    item_id = await _park(session, NOW + timedelta(days=2))
    store, bus = SettingsStore(), EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    first = await expire_once(factory, store=store, bus=bus, now=NOW)
    assert (first.warned, first.removed) == (1, 0)
    (item,) = await _items(session)
    assert item.id == item_id and item.expiry_warned_at is not None
    events = _drain(queue)
    assert [e.event_type for e in events] == [INBOX_EXPIRING]
    assert events[0].data["lines"] == 1
    second = await expire_once(factory, store=store, bus=bus, now=NOW + timedelta(hours=1))
    assert second.warned == 0
    assert _drain(queue) == []


async def test_the_warning_names_the_earliest_expiry_in_utc(factory, session) -> None:
    await _park(session, NOW + timedelta(days=2, hours=5), "grcy:p:1")
    await _park(session, NOW + timedelta(days=1, hours=7), "grcy:p:2")
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    (event,) = [e for e in _drain(queue) if e.event_type == INBOX_EXPIRING]
    assert event.data["earliest_expires_at"] == (NOW + timedelta(days=1, hours=7)).isoformat()
    assert event.data["earliest_expires_at"].endswith("+00:00")


async def test_mixed_naive_and_aware_expiry_times_do_not_break_the_warning(
    factory, session, monkeypatch
) -> None:
    """``earliest`` compares times from the database (naive on SQLite) with aware ones."""
    aware = NOW + timedelta(days=1)
    await _park(session, aware, "grcy:p:1")
    await _park(session, NOW + timedelta(days=2), "grcy:p:2")
    real_utc = expiry.as_utc
    seen: list[datetime] = []

    def spy(value: datetime) -> datetime:
        seen.append(value)
        return real_utc(value)

    monkeypatch.setattr(expiry, "as_utc", spy)
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    result = await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    assert result.warned == 2 and result.steps_failed == 0
    assert len(seen) == 2  # every time goes through the one normaliser before the comparison
    (event,) = [e for e in _drain(queue) if e.event_type == INBOX_EXPIRING]
    assert event.data["earliest_expires_at"] == aware.isoformat()


async def test_line_at_exactly_the_warning_boundary_is_warned(factory, session) -> None:
    inside = await _park(session, NOW + timedelta(days=3), "grcy:p:1")
    await _park(session, NOW + timedelta(days=3, seconds=1), "grcy:p:2")
    result = await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    assert result.warned == 1
    warned = [i.id for i in await _items(session) if i.expiry_warned_at is not None]
    assert warned == [inside]


async def test_line_at_exactly_expires_at_is_removed_with_event_and_notice(
    factory, session
) -> None:
    await _park(session, NOW)
    await _park(session, NOW + timedelta(days=10), "grcy:p:2")
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    result = await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    assert result.removed == 1
    assert len(await _items(session)) == 1
    changed = [e for e in _drain(queue) if e.event_type == INBOX_CHANGED]
    assert len(changed) == 1
    assert changed[0].data["reason"] == "expired" and changed[0].data["lines"] == 1
    (notice,) = await _notices(session)
    assert notice["kind"] == "inbox_expired" and notice["count"] == 1
    assert notice["at"].startswith("2026-12-20T12:00:00")
    assert "Milk" not in json.dumps(notice)


async def test_an_unreadable_summary_still_tells_open_clients_the_inbox_changed(
    factory, session, monkeypatch
) -> None:
    await _park(session, NOW)

    async def broken(*args, **kwargs):
        raise RuntimeError("summary unavailable")

    monkeypatch.setattr(expiry, "inbox_summary", broken)
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    result = await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    assert result.removed == 1
    (changed,) = [e for e in _drain(queue) if e.event_type == INBOX_CHANGED]
    assert changed.data["reason"] == "expired"
    assert changed.data["revision"] == 2  # the revision the removal committed (add was 1)
    assert len(changed.data["item_ids"]) == 1


async def test_a_summary_that_fails_once_is_read_again_before_publishing(
    factory, session, monkeypatch
) -> None:
    await _park(session, NOW)
    real = expiry.inbox_summary
    calls: list[int] = []

    async def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("busy")
        return await real(*args, **kwargs)

    monkeypatch.setattr(expiry, "inbox_summary", flaky)
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    (changed,) = [e for e in _drain(queue) if e.event_type == INBOX_CHANGED]
    assert (changed.data["lines"], changed.data["labels"]) == (0, 0)  # the real, read-back counts
    assert len(calls) == 2


async def test_nothing_removed_means_no_event_and_no_notice(factory, session) -> None:
    await _park(session, NOW + timedelta(days=10))
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    assert _drain(queue) == []
    assert await _notices(session) == []


async def test_merge_does_not_postpone_removal(factory, session) -> None:
    item_id = await _park(session, NOW)
    async with write_transaction(session):
        merged = await add_label_line(session, _label(), limits=LIMITS, now=NOW)
    await session.commit()
    assert merged.outcome == "merged" and merged.item_id == item_id
    result = await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    assert result.removed == 1 and await _items(session) == []


async def test_removal_settles_idempotency_and_the_call_log(factory, session) -> None:
    item_id = await _park(session, NOW)
    await remember(session, "scope-a", "hash", item_id=item_id, outcome="parked")
    call = WebhookCall(
        route="inbox/items", http_status=201, inbox_item_ids=[str(item_id)], authenticated=True
    )
    session.add(call)
    await session.commit()
    await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    session.expire_all()
    record = (await session.execute(select(InboxIdempotency))).scalar_one()
    assert record.final_state == "expired" and record.settled_at is not None
    row = (await session.execute(select(WebhookCall))).scalar_one()
    assert [(n["item_id"], n["state"]) for n in row.settlements or []] == [
        (str(item_id), "expired")
    ]


async def test_settled_idempotency_is_purged_after_the_retention(factory, session) -> None:
    old = InboxIdempotency(
        scope_key="old", request_hash="h", outcome="parked", settled_at=NOW - timedelta(days=8)
    )
    fresh = InboxIdempotency(
        scope_key="fresh", request_hash="h", outcome="parked", settled_at=NOW - timedelta(days=6)
    )
    open_ = InboxIdempotency(scope_key="open", request_hash="h", outcome="parked")
    session.add_all([old, fresh, open_])
    await session.commit()
    await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    session.expire_all()
    kept = set((await session.execute(select(InboxIdempotency.scope_key))).scalars())
    assert kept == {"fresh", "open"}


async def test_expired_refresh_rows_are_deleted(factory, session) -> None:
    gone, live = InboxRefresh(expires_at=NOW), InboxRefresh(expires_at=NOW + timedelta(minutes=5))
    session.add_all([gone, live])
    await session.flush()
    session.add(
        InboxRefreshItem(
            refresh_id=gone.id, item_id=uuid4(), item_version=1, status="unchanged", candidate=None
        )
    )
    await session.commit()
    await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    session.expire_all()
    assert [r.id for r in (await session.execute(select(InboxRefresh))).scalars()] == [live.id]
    assert (await session.execute(select(func.count()).select_from(InboxRefreshItem))).scalar() == 0


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (1, 2, 3)).save(buf, format="PNG")
    return buf.getvalue()


async def _image_row(session: AsyncSession, item_id: UUID) -> None:
    session.add(
        InboxImage(
            item_id=item_id, data=b"x", mime="image/png", width_px=1, height_px=1,
            sha256="0" * 64, size_bytes=1,
        )
    )  # fmt: skip
    await session.commit()


async def test_orphan_image_rows_are_deleted(factory, session, monkeypatch) -> None:
    await _image_row(session, uuid4())  # no line references it
    kept_line = await _park(session, NOW + timedelta(days=10))
    await _image_row(session, kept_line)
    await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    session.expire_all()
    assert [i.item_id for i in (await session.execute(select(InboxImage))).scalars()] == [kept_line]


async def test_orphan_image_rows_stay_without_the_purge_step(factory, session, monkeypatch) -> None:
    """Counter: with the orphan step disabled the row remains (the test sees the step)."""
    await _image_row(session, uuid4())

    async def nothing(*_a, **_k) -> int:
        return 0

    monkeypatch.setattr(expiry, "_delete_orphan_images", nothing)
    await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    session.expire_all()
    assert (await session.execute(select(func.count()).select_from(InboxImage))).scalar() == 1


async def test_expired_image_line_goes_with_its_image_row(factory, session) -> None:
    raw = _png()
    async with write_transaction(session):
        result = await add_image_line(
            session,
            NewImageLine(
                source_app="manual", origin="api", origin_detail="upload",
                image=check_image(raw), data=raw, medium_key="tape-12",
            ),
            limits=LIMITS, now=NOW - timedelta(days=30),
        )  # fmt: skip
    await session.commit()
    out = await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    assert out.removed == 1 and result.outcome == "parked"
    session.expire_all()
    assert (await session.execute(select(func.count()).select_from(InboxImage))).scalar() == 0


async def test_expiry_warning_days_setting_applies_without_restart(factory, session) -> None:
    await _park(session, NOW + timedelta(days=5))
    store = SettingsStore()
    first = await expire_once(factory, store=store, bus=EventBus(), now=NOW)
    assert first.warned == 0  # default 3 days
    await store.set_many(session, {"inbox.expiry_warning_days": 5})
    await session.commit()
    second = await expire_once(factory, store=store, bus=EventBus(), now=NOW)
    assert second.warned == 1


async def test_a_line_being_printed_is_not_expired_mid_print(factory, session) -> None:
    item_id = await _park(session, NOW)
    claim_id, _ = await claim_lines(session, [LineRef(item_id, 1)], bus=None, now=NOW)
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    result = await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW)
    assert result.removed == 0
    (item,) = await _items(session)
    assert item.claim_id == claim_id
    assert _drain(queue) == [] and await _notices(session) == []
    # Once the claim has lapsed, the line goes at the next run.
    later = await expire_once(factory, store=SettingsStore(), bus=bus, now=NOW + timedelta(hours=1))
    assert later.removed == 1 and await _items(session) == []


async def test_a_failing_step_does_not_stop_the_others(
    factory, session, monkeypatch, caplog: pytest.LogCaptureFixture
) -> None:
    await _park(session, NOW)
    session.add(InboxRefresh(expires_at=NOW))
    await session.commit()

    async def boom(*_a, **_k) -> int:
        raise RuntimeError("secret-looking detail must not be logged")

    monkeypatch.setattr(expiry.idempotency, "purge", boom)
    with caplog.at_level(logging.INFO):
        out = await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    assert out.removed == 1 and out.refreshes_purged == 1
    assert "secret-looking" not in caplog.text
    assert any(r.levelno >= logging.ERROR for r in caplog.records)
    session.expire_all()
    assert await _items(session) == []


async def test_the_call_log_is_pruned_on_the_schedule(factory, session) -> None:
    old = WebhookCall(
        route="inbox/items", http_status=201, authenticated=True,
        received_at=NOW - timedelta(days=15),
    )  # fmt: skip
    new = WebhookCall(
        route="inbox/items", http_status=201, authenticated=True,
        received_at=NOW - timedelta(days=1),
    )  # fmt: skip
    session.add_all([old, new])
    await session.commit()
    await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    session.expire_all()
    assert [c.id for c in (await session.execute(select(WebhookCall))).scalars()] == [new.id]


def test_result_defaults() -> None:
    assert ExpiryResult() == ExpiryResult(warned=0, removed=0)


async def test_unknown_notice_kind_is_skipped_by_an_older_parser() -> None:
    from typing import Literal

    from app.api.routes import notices as route
    from app.schemas.notices import SheetTypeNotice
    from pydantic import BaseModel, ValidationError

    class OldNotice(BaseModel):
        id: str
        kind: Literal["sheet_type_verified", "sheet_type_updated", "catalog_migration_failed"]
        key: str
        code: str
        at: datetime

    record = {
        "id": "x",
        "kind": "inbox_expired",
        "key": "",
        "code": "",
        "at": NOW.isoformat(),
        "count": 2,
    }
    with pytest.raises(ValidationError):  # the old model rejects the new kind
        OldNotice.model_validate(record)
    (new,) = route._parse([record])
    assert isinstance(new, SheetTypeNotice) and new.count == 2


async def test_removal_notice_counts_labels_not_lines(factory, session) -> None:
    """One line of three copies and one of two: five labels expired, from two lines (M9: labels)."""
    await _park(session, NOW, "grcy:p:1", copies=3)
    await _park(session, NOW - timedelta(hours=1), "grcy:p:2", copies=2)
    result = await expire_once(factory, store=SettingsStore(), bus=EventBus(), now=NOW)
    assert result.removed == 2
    (notice,) = await _notices(session)
    assert notice["count"] == 5
