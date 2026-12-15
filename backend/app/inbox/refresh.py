# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Refresh data of the print inbox: lookups, the diff and the purge (P3 spec 8.5, 10.2, M7).

A refresh looks refreshable lines up again and writes **no** snapshot; it stores a candidate per
changed line, which an accept writes later. The diff shows display fields only: a changed
``qr_payload`` (of the label or of a listing row) is reported as the flag ``link_changed``, never
with its values, because the stored code can hold the internal hub address (ADR 0033).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.inbox.layouts import InboxApiError
from app.inbox.lookup import lookup_snapshot
from app.inbox.resolve import FALLBACK_ERRORS
from app.inbox.snapshot import snapshot_hash, to_snapshot
from app.models.inbox import InboxItem, InboxRefresh, InboxRefreshItem
from app.schemas.label_data import LabelData
from app.schemas.print_request import RawLabelData
from app.services.errors import AmbiguousLookupError, AppLookupNotFoundError, LookupTooBroadError
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService

logger = logging.getLogger(__name__)

REFRESH_TTL = timedelta(minutes=15)

RefreshStatus = Literal["changed", "unchanged", "unavailable", "deleted", "no_source"]

# Field labels of the diff (B24): a fixed mapping per source, the generic one for the others, the
# key itself as the last fallback. A list field names its row: "Details 3".
_GENERIC_LABELS = {
    "title": "Title",
    "primary_id": "ID",
    "secondary": "Details",
    "items": "Listing",
    "swatch": "Spool data",
}
_SOURCE_LABELS: dict[str, dict[str, str]] = {
    "grocy": {"title": "Name", "primary_id": "Grocy ID"},
    # Kept's lines collapse upward (``line_map``): a label is named by position, not by content.
    "kept": {"primary_id": "Name", "title": "Second line", "secondary": "Third line"},
}


class RefreshRunningError(InboxApiError):
    status = 409
    error_code = "refresh_running"
    message = "A refresh is already running."


class RefreshNotFoundError(InboxApiError):
    status = 404
    error_code = "refresh_not_found"
    message = "The refresh does not exist."


class RefreshExpiredError(InboxApiError):
    status = 409
    error_code = "refresh_expired"
    message = "The refresh has expired. Refresh again."


class NotChangedError(InboxApiError):
    status = 422
    error_code = "not_changed"
    message = "The line has no change to accept in this refresh."


#: List fields that hold one row by construction: their label carries no row number.
_ONE_ROW_FIELDS = frozenset({("kept", "secondary")})


def field_label(source_app: str, key: str) -> str:
    """The label of a diff field: the source's wording, the generic one, else ``key``."""
    base, bracket, row = key.partition("[")
    label = _SOURCE_LABELS.get(source_app, {}).get(base) or _GENERIC_LABELS.get(base)
    if label is None:
        return key
    if bracket and (source_app, base) not in _ONE_ROW_FIELDS:
        return f"{label} {int(row.rstrip(']')) + 1}"
    return label


@dataclass(frozen=True)
class FieldChange:
    field: str
    label: str
    before: str | None
    after: str | None


@dataclass
class SnapshotDiff:
    changes: list[FieldChange] = field(default_factory=list)
    link_changed: bool = False


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _rows(snapshot: RawLabelData) -> dict[str, tuple[str | None, str | None]]:
    """Every display value by field key, with the row's link kept apart as ``(text, link)``."""
    rows: dict[str, tuple[str | None, str | None]] = {
        "title": (snapshot.title, None),
        "primary_id": (snapshot.primary_id, None),
        "swatch": (
            _text(snapshot.swatch.model_dump(mode="json", exclude_none=True))
            if snapshot.swatch is not None
            else None,
            None,
        ),
    }
    for i, line in enumerate(snapshot.secondary):
        rows[f"secondary[{i}]"] = (line, None)
    for i, entry in enumerate(snapshot.items):
        rows[f"items[{i}]"] = (entry.item, entry.qr_payload)
    return rows


def _sort_key(key: str) -> tuple[int, int]:
    order = ["title", "primary_id", "secondary", "items", "swatch"]
    base, _, row = key.partition("[")
    return order.index(base), int(row.rstrip("]") or 0) if row else 0


def diff_snapshots(source_app: str, before: RawLabelData, after: RawLabelData) -> SnapshotDiff:
    """The fields whose value differs; list rows are compared per row.

    A row missing on one side is ``None`` there. The links of the label and of listing rows are
    compared but never returned: ``link_changed`` says only that one differs.
    """
    old, new = _rows(before), _rows(after)
    diff = SnapshotDiff(link_changed=before.qr_payload != after.qr_payload)
    for key in sorted(old.keys() | new.keys(), key=_sort_key):
        old_text, old_link = old.get(key, (None, None))
        new_text, new_link = new.get(key, (None, None))
        if old_link != new_link:
            diff.link_changed = True
        if old_text != new_text:
            diff.changes.append(FieldChange(key, field_label(source_app, key), old_text, new_text))
    return diff


@dataclass(frozen=True)
class LookedUp:
    """The outcome of one refreshable line's lookup."""

    status: RefreshStatus
    candidate: RawLabelData | None = None
    diff: SnapshotDiff | None = None
    reason: Literal["app-lookup-ambiguous", "app-lookup-too-broad"] | None = None
    """Why a line is unavailable when the hub can name it (the reference is not unique)."""
    error: bool = False
    """An unavailable line whose lookup failed in the hub itself (not the source)."""


async def look_up_lines(
    lines: Sequence[InboxItem], *, lookup: AppLookupService, deadline: BatchDeadline
) -> dict[tuple[str, str], LabelData | Exception]:
    """Each distinct ``(app, ref)`` once through the gate; a failure is returned, not raised.

    Any failure of one source (upstream, network, a bug in its plugin) is that line's
    ``unavailable``: it must not fail the run of the others. The log names the type only.
    """
    keys = list(
        dict.fromkeys(
            (line.source_app, line.item_ref)
            for line in lines
            if line.refreshable and line.item_ref is not None and line.kind == "label"
        )
    )

    async def one(key: tuple[str, str]) -> LabelData | Exception:
        try:
            return await lookup_snapshot(lookup, key[0], key[1], deadline)
        except Exception as exc:
            if is_source_failure(exc):
                logger.info("refresh lookup failed (%s)", type(exc).__name__)
            else:  # a bug in the hub or a plugin: the type only, never message or payload
                logger.error("refresh lookup raised an unexpected error (%s)", type(exc).__name__)
            return exc

    found = await asyncio.gather(*(one(k) for k in keys))
    return dict(zip(keys, found, strict=True))


def is_source_failure(exc: BaseException) -> bool:
    """The source or the network failed (integration, timeout, connection): expected."""
    return isinstance(exc, (*FALLBACK_ERRORS, OSError, TimeoutError))


def classify(line: InboxItem, result: LabelData | Exception | None) -> LookedUp:
    """``no_source`` for a line without a source, ``deleted`` for the plugin's not-found,
    ``unavailable`` for any other failure (an ambiguous or too broad reference carries its
    ``reason`` and is no hub error), else changed or unchanged by the stored hash."""
    if not line.refreshable or line.item_ref is None or line.kind != "label":
        return LookedUp("no_source")
    if isinstance(result, AppLookupNotFoundError):
        return LookedUp("deleted")
    if isinstance(result, AmbiguousLookupError | LookupTooBroadError):
        # The item still exists, its reference is just not unique (or too short) any more: never
        # "deleted".
        if isinstance(result, AmbiguousLookupError):
            return LookedUp("unavailable", reason="app-lookup-ambiguous")
        return LookedUp("unavailable", reason="app-lookup-too-broad")
    if isinstance(result, Exception):
        return LookedUp("unavailable", error=not is_source_failure(result))
    if result is None:
        return LookedUp("unavailable")
    candidate = to_snapshot(result)
    if snapshot_hash(candidate) == line.snapshot_hash:
        return LookedUp("unchanged")
    stored = RawLabelData.model_validate(line.snapshot or {})
    return LookedUp("changed", candidate, diff_snapshots(line.source_app, stored, candidate))


async def store_refresh(
    session: AsyncSession,
    lines: Sequence[InboxItem],
    outcomes: dict[Any, LookedUp],
    *,
    now: datetime,
) -> InboxRefresh:
    """Write the refresh and one row per line (the version at refresh time, never a snapshot)."""
    refresh = InboxRefresh(created_at=now, expires_at=now + REFRESH_TTL)
    session.add(refresh)
    await session.flush()
    for line in lines:
        outcome = outcomes[line.id]
        session.add(
            InboxRefreshItem(
                refresh_id=refresh.id,
                item_id=line.id,
                item_version=line.version,
                status=outcome.status,
                candidate=(
                    outcome.candidate.model_dump(mode="json", exclude_none=True)
                    if outcome.candidate is not None
                    else None
                ),
            )
        )
    await session.flush()
    return refresh


async def purge_expired(session: AsyncSession, *, now: datetime) -> int:
    """Delete the refreshes that have expired with their lines; returns how many.

    The caller commits. Task 26's expiry task and every new refresh call it.
    """
    ids = list(
        (
            await session.execute(
                select(col(InboxRefresh.id)).where(col(InboxRefresh.expires_at) <= now)
            )
        ).scalars()
    )
    if not ids:
        return 0
    await session.execute(delete(InboxRefreshItem).where(col(InboxRefreshItem.refresh_id).in_(ids)))
    await session.execute(delete(InboxRefresh).where(col(InboxRefresh.id).in_(ids)))
    await session.flush()
    return len(ids)
