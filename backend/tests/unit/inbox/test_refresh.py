# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The diff of a refresh and the purge of its rows (P3 Task 24, spec 8.5, 10.2)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from app.inbox.refresh import REFRESH_TTL, diff_snapshots, field_label, purge_expired
from app.inbox.snapshot import to_snapshot
from app.models.inbox import InboxRefresh, InboxRefreshItem
from app.schemas.print_request import RawLabelData
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
QR_OLD = "https://hub.internal.example.invalid/old-code"
QR_NEW = "https://hub.internal.example.invalid/new-code"


@pytest.fixture
async def session(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        yield s


def _snap(**kw: Any) -> RawLabelData:
    return to_snapshot({"title": "Milk", "primary_id": "P-1", **kw})


def test_only_changed_fields_are_listed() -> None:
    diff = diff_snapshots("grocy", _snap(secondary=["a"]), _snap(title="Oat milk", secondary=["a"]))
    assert [(c.field, c.before, c.after) for c in diff.changes] == [("title", "Milk", "Oat milk")]
    assert diff.link_changed is False


def test_list_rows_are_compared_per_row() -> None:
    diff = diff_snapshots(
        "grocy", _snap(secondary=["one", "two", "three"]), _snap(secondary=["one", "TWO"])
    )
    assert [(c.field, c.before, c.after) for c in diff.changes] == [
        ("secondary[1]", "two", "TWO"),
        ("secondary[2]", "three", None),
    ]


def test_listing_rows_compare_text_and_never_expose_row_links() -> None:
    before = _snap(items=[{"item": "Eggs", "qr_payload": QR_OLD}])
    after = _snap(items=[{"item": "Eggs", "qr_payload": QR_NEW}, {"item": "Flour"}])
    diff = diff_snapshots("grocy", before, after)
    assert [(c.field, c.before, c.after) for c in diff.changes] == [("items[1]", None, "Flour")]
    assert diff.link_changed is True
    assert QR_OLD not in repr(diff) and QR_NEW not in repr(diff)


def test_a_changed_link_is_a_flag_without_values() -> None:
    diff = diff_snapshots("grocy", _snap(qr_payload=QR_OLD), _snap(qr_payload=QR_NEW))
    assert diff.changes == []
    assert diff.link_changed is True
    assert QR_OLD not in repr(diff) and QR_NEW not in repr(diff)


def test_labels_come_from_the_source_mapping_with_the_key_as_fallback() -> None:
    assert field_label("grocy", "title") == "Name"  # a source's own wording
    assert field_label("fakeapp", "title") == "Title"  # the generic mapping
    assert field_label("grocy", "zzz_unmapped") == "zzz_unmapped"  # the key itself
    assert field_label("grocy", "secondary[2]") == "Details 3"  # the label of a list and its row


async def test_purge_deletes_expired_refreshes_and_their_lines(session: AsyncSession) -> None:
    old, live = uuid4(), uuid4()
    session.add(
        InboxRefresh(
            id=old, created_at=NOW - REFRESH_TTL * 2, expires_at=NOW - timedelta(seconds=1)
        )
    )
    session.add(InboxRefresh(id=live, created_at=NOW, expires_at=NOW + REFRESH_TTL))
    await session.flush()
    for rid in (old, live):
        session.add(
            InboxRefreshItem(
                refresh_id=rid, item_id=uuid4(), item_version=1, status="changed", candidate={}
            )
        )
    await session.commit()

    assert await purge_expired(session, now=NOW) == 1
    await session.commit()

    ids = set((await session.execute(select(InboxRefresh.id))).scalars())  # type: ignore[call-overload]
    assert ids == {live}
    left = (await session.execute(select(func.count()).select_from(InboxRefreshItem))).scalar_one()
    assert left == 1
