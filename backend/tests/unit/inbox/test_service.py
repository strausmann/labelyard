# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The inbox line writers (P3 spec 6.2, 6.3, 6.4): identity, limits, revision."""

from __future__ import annotations

import io
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from app.inbox.images import InboxImageError, check_image
from app.inbox.service import (
    AddResult,
    InboxFullError,
    InboxImageBudgetError,
    InboxLimits,
    InboxLineError,
    NewImageLine,
    NewLabelLine,
    add_image_line,
    add_label_line,
    labels_in_inbox,
)
from app.inbox.snapshot import snapshot_hash, to_snapshot
from app.models.inbox import InboxImage, InboxItem, InboxState
from app.settings_store import SettingsStore
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
LIMITS = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=64 * 1024 * 1024)


def _line(**kw: object) -> NewLabelLine:
    base: dict[str, object] = {
        "source_app": "grocy",
        "item_ref": "grcy:p:12",
        "layout": LAYOUT,
        "snapshot": to_snapshot({"title": "Milk", "secondary": ["best before 2026-12-24"]}),
        "copies": 1,
        "refreshable": True,
        "origin": "webhook",
        "origin_detail": "stock_added",
    }
    base.update(kw)
    return NewLabelLine(**base)  # type: ignore[arg-type]


def _png(color: int = 10) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (color, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _image_line(
    data: bytes | None = None, medium_key: str = "tape-12", **kw: object
) -> NewImageLine:
    raw = data if data is not None else _png()
    base: dict[str, object] = {
        "source_app": "manual",
        "origin": "api",
        "origin_detail": "upload",
        "image": check_image(raw),
        "data": raw,
        "medium_key": medium_key,
    }
    base.update(kw)
    return NewImageLine(**base)  # type: ignore[arg-type]


@pytest.fixture
async def session(async_session_factory: async_sessionmaker[AsyncSession]):
    async with async_session_factory() as s:
        yield s


async def _items(session: AsyncSession) -> list[InboxItem]:
    return list(
        (await session.execute(select(InboxItem).order_by(col(InboxItem.created_at)))).scalars()
    )


async def _revision(session: AsyncSession) -> int:
    row = await session.get(InboxState, 1)
    return row.revision if row else 0


async def test_label_line_is_stored_with_snapshot_hash_and_expiry(session: AsyncSession) -> None:
    line = _line(origin_rule_id=None, intended_printer_id=None, snapshot_complete=False)
    result = await add_label_line(session, line, limits=LIMITS, now=NOW)
    assert isinstance(result, AddResult)
    assert result.outcome == "parked"
    (item,) = await _items(session)
    assert result.item_id == item.id
    assert item.kind == "label" and item.version == 1 and item.copies == 1
    assert item.snapshot_hash == snapshot_hash(line.snapshot)
    assert item.snapshot == line.snapshot.model_dump(mode="json", exclude_none=True)
    assert item.layout == LAYOUT
    assert item.snapshot_complete is False and item.refreshable is True
    assert (item.origin, item.origin_detail) == ("webhook", "stock_added")
    assert item.cut == "printer_default"
    assert item.expires_at.replace(tzinfo=UTC) == NOW + timedelta(days=30)
    assert item.created_at.replace(tzinfo=UTC) == NOW
    assert item.image_id is None


async def test_identical_label_merges_copies(session: AsyncSession) -> None:
    first = await add_label_line(session, _line(copies=2), limits=LIMITS, now=NOW)
    second = await add_label_line(session, _line(copies=3), limits=LIMITS, now=NOW)
    assert second.outcome == "merged" and second.item_id == first.item_id
    (item,) = await _items(session)
    assert (item.copies, item.version) == (5, 2)


async def test_different_date_or_code_is_a_new_line(session: AsyncSession) -> None:
    await add_label_line(session, _line(), limits=LIMITS, now=NOW)
    other_date = _line(snapshot=to_snapshot({"title": "Milk", "secondary": ["best before 2027"]}))
    other_code = _line(item_ref="grcy:p:13")
    other_layout = _line(layout={"kind": "content_type", "content_type": "qr_only"})
    for line in (other_date, other_code, other_layout):
        assert (await add_label_line(session, line, limits=LIMITS, now=NOW)).outcome == "parked"
    assert len(await _items(session)) == 4


async def test_label_without_item_ref_merges_on_the_rest(session: AsyncSession) -> None:
    a = await add_label_line(session, _line(item_ref=None), limits=LIMITS, now=NOW)
    b = await add_label_line(session, _line(item_ref=None), limits=LIMITS, now=NOW)
    assert b.outcome == "merged" and b.item_id == a.item_id


async def test_merge_clamps_copies_at_ten(session: AsyncSession) -> None:
    await add_label_line(session, _line(copies=8), limits=LIMITS, now=NOW)
    await add_label_line(session, _line(copies=7), limits=LIMITS, now=NOW)
    (item,) = await _items(session)
    assert item.copies == 10
    assert await labels_in_inbox(session) == 10


async def test_merge_does_not_extend_expiry(session: AsyncSession) -> None:
    await add_label_line(session, _line(), limits=LIMITS, now=NOW)
    later = NOW + timedelta(days=10)
    await add_label_line(session, _line(), limits=LIMITS, now=later)
    (item,) = await _items(session)
    assert item.expires_at.replace(tzinfo=UTC) == NOW + timedelta(days=30)
    assert item.updated_at.replace(tzinfo=UTC) == later
    assert item.snapshot_at.replace(tzinfo=UTC) == NOW  # the snapshot stays


async def test_limit_counts_labels_at_the_boundary(session: AsyncSession) -> None:
    # 499 labels, spread over lines of up to 10 copies
    for i in range(49):
        await add_label_line(
            session, _line(item_ref=f"grcy:p:{i}", copies=10), limits=LIMITS, now=NOW
        )
    await add_label_line(session, _line(item_ref="grcy:p:a", copies=9), limits=LIMITS, now=NOW)
    assert await labels_in_inbox(session) == 499
    revision = await _revision(session)
    with pytest.raises(InboxFullError) as exc:
        await add_label_line(session, _line(item_ref="grcy:p:b", copies=2), limits=LIMITS, now=NOW)
    assert (exc.value.labels, exc.value.max) == (499, 500)
    assert exc.value.status == 409 and exc.value.error_code == "inbox_full"
    assert await labels_in_inbox(session) == 499  # nothing stored
    assert await _revision(session) == revision  # and no revision bump
    await add_label_line(session, _line(item_ref="grcy:p:c", copies=1), limits=LIMITS, now=NOW)
    assert await labels_in_inbox(session) == 500
    # a merge that adds a copy is a new label too
    with pytest.raises(InboxFullError):
        await add_label_line(session, _line(item_ref="grcy:p:c"), limits=LIMITS, now=NOW)


async def test_merge_at_the_clamp_adds_nothing_so_it_fits_a_full_inbox(
    session: AsyncSession,
) -> None:
    small = InboxLimits(max_items=10, expiry_days=30, max_image_bytes=1024)
    await add_label_line(session, _line(copies=10), limits=small, now=NOW)
    result = await add_label_line(session, _line(copies=5), limits=small, now=NOW)
    assert result.outcome == "merged"
    assert await labels_in_inbox(session) == 10


async def test_revision_bumps_per_write(session: AsyncSession) -> None:
    assert await _revision(session) == 0
    a = await add_label_line(session, _line(), limits=LIMITS, now=NOW)
    b = await add_label_line(session, _line(), limits=LIMITS, now=NOW)  # a merge writes too
    c = await add_label_line(session, _line(item_ref="grcy:p:99"), limits=LIMITS, now=NOW)
    assert (a.revision, b.revision, c.revision) == (1, 2, 3)
    assert await _revision(session) == 3


@pytest.mark.parametrize("bad", ["", "Grocy", "1grocy", "gro cy", "g" * 33, "grocy!"])
async def test_source_app_pattern_is_checked(session: AsyncSession, bad: str) -> None:
    with pytest.raises(InboxLineError) as exc:
        await add_label_line(session, _line(source_app=bad), limits=LIMITS, now=NOW)
    assert exc.value.status == 422
    assert await _items(session) == []
    with pytest.raises(InboxLineError):
        await add_image_line(session, _image_line(source_app=bad), limits=LIMITS, now=NOW)


async def test_copies_origin_and_layout_are_checked(session: AsyncSession) -> None:
    for bad in (_line(copies=0), _line(copies=11), _line(origin="cron")):
        with pytest.raises(InboxLineError):
            await add_label_line(session, bad, limits=LIMITS, now=NOW)
    assert await _items(session) == []


async def test_png_image_line_is_stored_with_its_image(session: AsyncSession) -> None:
    line = _image_line()
    result = await add_image_line(session, line, limits=LIMITS, now=NOW)
    assert result.outcome == "parked"
    (item,) = await _items(session)
    assert item.kind == "image" and item.layout is None and item.snapshot is None
    assert item.medium_key == "tape-12" and item.snapshot_hash == line.image.sha256
    assert item.refreshable is False
    image = (await session.execute(select(InboxImage))).scalar_one()
    assert item.image_id == image.id and image.item_id == item.id
    assert image.data == line.data and image.mime == "image/png"
    assert (image.width_px, image.height_px) == (4, 3)
    assert image.size_bytes == len(line.data) and image.sha256 == line.image.sha256


async def test_a_line_owns_at_most_one_image_in_the_database(session: AsyncSession) -> None:
    await add_image_line(session, _image_line(), limits=LIMITS, now=NOW)
    (item,) = await _items(session)
    raw = _png(99)
    extra = check_image(raw)
    session.add(
        InboxImage(
            item_id=item.id,
            data=raw,
            mime=extra.mime,
            width_px=extra.width_px,
            height_px=extra.height_px,
            sha256=extra.sha256,
            size_bytes=extra.size_bytes,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_image_identity_is_hash_and_medium_key(session: AsyncSession) -> None:
    first = await add_image_line(session, _image_line(), limits=LIMITS, now=NOW)
    same = await add_image_line(session, _image_line(copies=2), limits=LIMITS, now=NOW)
    assert same.outcome == "merged" and same.item_id == first.item_id
    other_medium = await add_image_line(
        session, _image_line(medium_key="tape-24"), limits=LIMITS, now=NOW
    )
    other_bytes = await add_image_line(session, _image_line(_png(99)), limits=LIMITS, now=NOW)
    assert other_medium.outcome == other_bytes.outcome == "parked"
    assert len(await _items(session)) == 3
    assert (await session.execute(select(func.count()).select_from(InboxImage))).scalar_one() == 3
    merged = await session.get(InboxItem, first.item_id)
    assert merged is not None and (merged.copies, merged.version) == (3, 2)


async def test_total_image_bytes_limit(session: AsyncSession) -> None:
    one, two = _png(1), _png(2)
    budget = len(one) + len(two) - 1
    tight = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=budget)
    await add_image_line(session, _image_line(one), limits=tight, now=NOW)
    revision = await _revision(session)
    with pytest.raises(InboxImageBudgetError) as exc:
        await add_image_line(session, _image_line(two), limits=tight, now=NOW)
    assert exc.value.status == 409 and exc.value.error_code == "inbox_image_budget"
    assert len(await _items(session)) == 1 and await _revision(session) == revision
    # the same image again is a merge: no new bytes, so it still fits
    assert (
        await add_image_line(session, _image_line(one), limits=tight, now=NOW)
    ).outcome == "merged"


async def test_image_lines_count_as_labels(session: AsyncSession) -> None:
    small = InboxLimits(max_items=2, expiry_days=30, max_image_bytes=10_000_000)
    await add_image_line(session, _image_line(copies=2), limits=small, now=NOW)
    with pytest.raises(InboxFullError):
        await add_label_line(session, _line(), limits=small, now=NOW)


async def test_image_error_codes_stay_distinct() -> None:
    with pytest.raises(InboxImageError) as exc:
        check_image(b"nope")
    assert exc.value.code == "image_unsupported"


def test_limits_from_store_reads_the_settings() -> None:
    store = SettingsStore()
    limits = InboxLimits.from_store(store)
    assert limits == InboxLimits(max_items=500, expiry_days=30, max_image_bytes=64 * 1024 * 1024)
    store._values.update({"inbox.max_items": 7, "inbox.expiry_days": 2, "inbox.max_image_mib": 3})
    assert InboxLimits.from_store(store) == InboxLimits(
        max_items=7, expiry_days=2, max_image_bytes=3 * 1024 * 1024
    )


async def test_only_the_checked_bytes_can_be_stored(session: AsyncSession) -> None:
    """A caller that passes the upload itself instead of ``CheckedImage.data`` is refused."""
    line = _image_line()
    with pytest.raises(ValueError, match="checked"):
        await add_image_line(
            session, replace(line, data=line.data + b"trailer"), limits=LIMITS, now=NOW
        )
    assert await _items(session) == []
