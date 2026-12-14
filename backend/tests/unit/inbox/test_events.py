# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``inbox`` event channel and the summary (P3 Task 5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.inbox import events
from app.inbox.events import (
    INBOX_CHANGED,
    INBOX_CHANNEL,
    INBOX_EXPIRING,
    inbox_summary,
    publish_changed,
    publish_expiring,
)
from app.models.inbox import InboxItem, InboxState
from app.services.event_bus import EventBus
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CHANGED_KEYS = {"revision", "reason", "item_ids", "lines", "labels", "waiting"}


def _publish(bus: EventBus | None, **extra: object) -> None:
    publish_changed(
        bus,
        revision=7,
        reason="added",
        item_ids=[uuid4()],
        lines=2,
        labels=3,
        waiting=1,
        **extra,  # type: ignore[arg-type]
    )


def test_changed_event_has_exactly_the_documented_keys_and_no_text() -> None:
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    item_id = uuid4()
    publish_changed(
        bus, revision=7, reason="added", item_ids=[item_id], lines=2, labels=3, waiting=1
    )
    event = queue.get_nowait()
    assert event is not None
    assert event.channel == INBOX_CHANNEL
    assert event.event_type == INBOX_CHANGED
    assert set(event.data) == CHANGED_KEYS
    assert event.data["item_ids"] == [str(item_id)]
    assert event.data["revision"] == 7


def test_connect_snapshot_frame_has_the_shape_of_a_published_change() -> None:
    """The events route builds its connect frame from ``changed_data``, not a copy of the dict."""
    from app.api.routes.events_v1 import _inbox_snapshot_item

    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    publish_changed(bus, revision=7, reason="added", item_ids=[], lines=2, labels=3, waiting=1)
    published = queue.get_nowait()
    assert published is not None
    summary = events.InboxSummary(
        lines=2, labels=3, waiting=1, expiring_soon_lines=0, expiring_soon_labels=0, revision=7
    )
    frame = _inbox_snapshot_item(summary)
    assert frame["type"] == INBOX_CHANGED and frame["channel"] == INBOX_CHANNEL
    assert set(frame["data"]) == set(published.data) == CHANGED_KEYS
    assert frame["data"] == {**published.data, "reason": "snapshot"}


def test_the_event_builder_cannot_take_a_title() -> None:
    """The real builder: its parameters and its output are exactly the documented keys.

    A title (or any other text) has to be added to ``changed_data`` first, which changes both
    sets and fails here, instead of being checked against a patched copy of the publisher.
    """
    import inspect

    from app.inbox.events import changed_data

    assert set(inspect.signature(changed_data).parameters) == CHANGED_KEYS
    data = changed_data(
        revision=1, reason="added", item_ids=[uuid4()], lines=1, labels=1, waiting=0
    )
    assert set(data) == CHANGED_KEYS


def test_expiring_event_carries_counts_and_the_earliest_time() -> None:
    bus = EventBus()
    queue = bus.subscribe(INBOX_CHANNEL, "s1")
    publish_expiring(bus, lines=2, labels=5, earliest_expires_at=NOW)
    event = queue.get_nowait()
    assert event is not None
    assert event.event_type == INBOX_EXPIRING
    assert event.data == {"lines": 2, "labels": 5, "earliest_expires_at": NOW.isoformat()}


def test_publish_without_a_bus_is_a_no_op() -> None:
    _publish(None)
    publish_expiring(None, lines=0, labels=0, earliest_expires_at=NOW)


class _BrokenBus(EventBus):
    def publish(self, channel: str, event: object) -> None:  # type: ignore[override]
        raise RuntimeError("subscriber exploded")


def test_publish_survives_a_failing_subscriber(caplog: pytest.LogCaptureFixture) -> None:
    bus = _BrokenBus()
    with caplog.at_level("ERROR"):
        _publish(bus)
        publish_expiring(bus, lines=1, labels=1, earliest_expires_at=NOW)
    messages = [r.getMessage() for r in caplog.records]
    assert any("inbox.changed" in m for m in messages)
    assert any("inbox.expiring" in m for m in messages)


def _item(*, copies: int, origin: str, expires_in_days: int) -> InboxItem:
    return InboxItem(
        kind="label",
        source_app="grocy",
        copies=copies,
        origin=origin,
        snapshot_hash=uuid4().hex,
        expires_at=NOW + timedelta(days=expires_in_days),
    )


@pytest.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]):
    async with async_session_factory() as s:
        yield s


async def test_summary_counts_labels_not_lines_and_waiting_by_origin(
    session: AsyncSession,
) -> None:
    session.add_all(
        [
            _item(copies=3, origin="ui", expires_in_days=20),
            _item(copies=2, origin="webhook", expires_in_days=20),
            _item(copies=4, origin="api", expires_in_days=2),
            _item(copies=1, origin="ui", expires_in_days=3),
            _item(copies=5, origin="webhook", expires_in_days=4),
        ]
    )
    await session.merge(InboxState(id=1, revision=42))
    await session.commit()

    summary = await inbox_summary(session, now=NOW)

    assert summary.lines == 5
    assert summary.labels == 15  # copies, not lines
    assert summary.waiting == 11  # webhook 2 + api 4 + webhook 5; the UI's own lines do not wait
    assert summary.expiring_soon_lines == 2  # the 2-day and the 3-day line; 4 days is outside
    assert summary.expiring_soon_labels == 5
    assert summary.revision == 42


async def test_summary_of_an_empty_inbox_is_all_zero(session: AsyncSession) -> None:
    summary = await inbox_summary(session, now=NOW)
    assert (summary.lines, summary.labels, summary.waiting) == (0, 0, 0)
    assert (summary.expiring_soon_lines, summary.expiring_soon_labels) == (0, 0)
    assert summary.revision >= 0


async def test_expiring_soon_follows_the_bound_warning_days(session: AsyncSession) -> None:
    """One window for count, page text and warning job: a line on day 4 counts at 5, not at 3."""
    session.add_all(
        [
            _item(copies=2, origin="ui", expires_in_days=4),
            _item(copies=1, origin="ui", expires_in_days=30),
        ]
    )
    await session.commit()
    assert (await inbox_summary(session, now=NOW)).expiring_soon_labels == 0
    previous = events.bind_warning_days(lambda: 5)
    try:
        assert events.warning_days() == 5
        summary = await inbox_summary(session, now=NOW)
        assert (summary.expiring_soon_lines, summary.expiring_soon_labels) == (1, 2)
    finally:
        events.bind_warning_days(previous)
