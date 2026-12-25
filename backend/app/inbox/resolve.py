# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Resolve a claimed inbox line to the data a print uses (P3 spec 10.1, Task 9).

Only a refreshable line (one with a lookup source) has fresh data. Every other line prints as
stored under every setting and is never looked up. A lookup never overwrites the stored
snapshot; what it returns goes through ``to_snapshot`` (the one bounds step), so an over-long
upstream value is clipped and never answered with a 500.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Literal

from app.inbox.claims import ClaimedLine
from app.inbox.layouts import generic_content_type_of
from app.inbox.lookup import lookup_snapshot
from app.inbox.snapshot import snapshot_to_label, to_snapshot
from app.integrations.kept.label import apply_kept_layout, kept_defaults_of, needs_web_address
from app.integrations.links import WEB_ADDRESS_ONLY_APPS, bound_settings, stored_code_link
from app.schemas.content_type import ContentType, has_qr
from app.schemas.label_data import LabelData
from app.schemas.print_request import RawLabelData
from app.services.errors import (
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
    LookupFailedError,
    LookupRefusedError,
    WebAddressRequiredError,
)
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService
from app.settings_store.registry import INBOX_FRESHNESS_CHOICES

DataSource = Literal["fresh", "stored", "snapshot", "snapshot_fallback"]

# The failures ``fresh_with_fallback`` answers with the snapshot (spec 10.1). Anything else is a
# bug and propagates.
FALLBACK_ERRORS = (
    LookupFailedError,
    IntegrationNotConfiguredError,
    AppLookupNotFoundError,
    LookupDeadlineError,
)


@dataclass(frozen=True)
class ResolvedLine:
    """A line with the label to print; ``label`` is ``None`` for an image line (no label data)."""

    line: ClaimedLine
    label: LabelData | None
    data_source: DataSource


class LinePreviewCache:
    """Lookups made for a preview, per ``(app, ref)`` for ``ttl_s``; failures are held too.

    The print path passes no cache and always looks up again. ``clock`` is injectable so tests
    move time without waiting.
    """

    def __init__(
        self,
        ttl_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 1024,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._ttl = ttl_s
        self._clock = clock
        self._max = max_entries
        # Insertion order is the order of ``put``: the oldest entry is the first.
        self._entries: dict[tuple[str, str], tuple[float, LabelData | Exception]] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: tuple[str, str]) -> LabelData | Exception | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        stored_at, value = entry
        if self._clock() - stored_at >= self._ttl:
            del self._entries[key]
            return None
        return value

    def put(self, key: tuple[str, str], value: LabelData | Exception) -> None:
        self._entries.pop(key, None)  # a new answer moves the key to the newest place
        while len(self._entries) >= self._max:
            del self._entries[next(iter(self._entries))]
        self._entries[key] = (self._clock(), value)


def _stored(line: ClaimedLine) -> LabelData:
    snapshot = RawLabelData.model_validate(line.snapshot or {})
    return snapshot_to_label(snapshot, source_app=line.source_app)


async def _fetch(
    line: ClaimedLine,
    *,
    lookup: AppLookupService,
    deadline: BatchDeadline,
    cache: LinePreviewCache | None,
) -> LabelData:
    """The looked-up label, clipped to the snapshot bounds; raises the integration's error."""
    if line.item_ref is None:  # not an assert: it must hold under ``python -O`` too
        raise ValueError("a line without an item reference has nothing to look up")
    key = (line.source_app, line.item_ref)
    cached = cache.get(key) if cache is not None else None
    if isinstance(cached, Exception):
        # The one instance serves every hit; without this each raise would add frames to its
        # traceback for as long as the entry lives.
        raise cached.with_traceback(None)
    if cached is not None:
        return cached
    try:
        found = await lookup_snapshot(lookup, line.source_app, line.item_ref, deadline)
    except FALLBACK_ERRORS as exc:
        if cache is not None:
            cache.put(key, exc)
        raise
    label = snapshot_to_label(to_snapshot(found), source_app=line.source_app)
    if cache is not None:
        cache.put(key, label)
    return label


async def resolve_line(
    line: ClaimedLine,
    *,
    freshness: str,
    lookup: AppLookupService,
    deadline: BatchDeadline,
    cache: LinePreviewCache | None = None,
    refuse_without_address: bool = True,
    tape_mm: int | None = None,
    read_tape: Callable[[], Awaitable[int | None]] | None = None,
) -> ResolvedLine:
    """:func:`_resolve_line`, and a refusal for a line that cannot print its code.

    A label of an app whose code is its web address (Kept) that has no QR payload, fresh or
    from the stored snapshot, would reach the renderer and be refused as a missing field. It
    answers ``web_address_required`` here, the same fixed text a print of the item gives.

    ``refuse_without_address=False``: the caller decides later, once it knows what the
    destination draws. The sheet routes pass it, because a sheet type without QR draws a QR layout
    as text; the sheet print then refuses (``resolve_items``) the lines whose sheet draws a code.

    ``tape_mm``: the tape of the printer the line prints on, when the caller knows it; the variant
    of a ``kept_style`` line on that tape decides whether it needs the address. ``None``: any tape
    (a variant of that style on any tape needing it is enough). ``read_tape`` reads it lazily: it
    is awaited only when the line has no address to print (a configured hub never asks the printer).
    """
    resolved = await _resolve_line(
        line, freshness=freshness, lookup=lookup, deadline=deadline, cache=cache
    )
    label = resolved.label
    if label is not None and label.qr_payload is None and line.source_app in WEB_ADDRESS_ONLY_APPS:
        # A snapshot stored before the address was set has no code: build it from the address
        # as it is now and the item the line names; refuse only when that is not possible.
        link = stored_code_link(line.source_app, line.item_ref, bound_settings())
        if link is not None:
            return replace(resolved, label=label.model_copy(update={"qr_payload": link}))
        # A text layout draws no code and prints without the address; a Kept style layout asks
        # the variant on the printer's tape (any tape when the caller knows none).
        if (
            tape_mm is None
            and read_tape is not None
            and (line.layout or {}).get("kind") == "kept_style"
        ):
            tape_mm = await read_tape()
        if refuse_without_address and _line_needs_address(line, label, tape_mm):
            raise WebAddressRequiredError("web address required")
    return resolved


def read_once(read: Callable[[], Awaitable[int | None]]) -> Callable[[], Awaitable[int | None]]:
    """``read`` shared by every line of one request: lines resolve concurrently, so the first
    caller reads and the others wait for its answer (exactly one read per request)."""
    lock = asyncio.Lock()
    done: list[int | None] = []

    async def once() -> int | None:
        async with lock:
            if not done:
                done.append(await read())
            return done[0]

    return once


def _line_needs_address(line: ClaimedLine, label: LabelData, tape_mm: int | None = None) -> bool:
    """Whether the line's layout draws a code that needs the web address.

    A ``kept_style`` layout is asked of the Kept variants: the variant on ``tape_mm`` decides;
    with no tape known, an address is needed when the variant of that style on any tape needs it
    (ADR 0090). Any other layout is
    its content type's own (``has_qr``)."""
    layout = line.layout or {}
    if layout.get("kind") == "kept_style" and label.kept is not None:
        defaults = kept_defaults_of(bound_settings(), label.kept.kind)
        applied = apply_kept_layout(label.kept, layout, defaults)
        return needs_web_address(ContentType.KEPT_LABEL, applied, tape_mm)
    return has_qr(generic_content_type_of(layout))


async def _resolve_line(
    line: ClaimedLine,
    *,
    freshness: str,
    lookup: AppLookupService,
    deadline: BatchDeadline,
    cache: LinePreviewCache | None = None,
) -> ResolvedLine:
    """The data ``line`` prints with under the ``inbox.freshness`` setting.

    Raises the integration's own error under ``fresh``; ``fresh_with_fallback`` answers
    ``FALLBACK_ERRORS`` with the stored snapshot flagged ``snapshot_fallback``, except an
    ambiguous or too broad reference (``LookupRefusedError``), which is raised in every mode.
    """
    if freshness not in INBOX_FRESHNESS_CHOICES:  # first: a bad setting is never silent
        raise ValueError(f"unknown freshness setting: {freshness!r}")
    if line.kind != "label":
        return ResolvedLine(line, None, "stored")
    if not line.refreshable or line.item_ref is None:
        return ResolvedLine(line, _stored(line), "stored")
    if freshness == "snapshot":
        return ResolvedLine(line, _stored(line), "snapshot")
    if freshness == "fresh":
        return ResolvedLine(
            line, await _fetch(line, lookup=lookup, deadline=deadline, cache=cache), "fresh"
        )
    try:
        label = await _fetch(line, lookup=lookup, deadline=deadline, cache=cache)
    except LookupRefusedError:
        # Not transient: the reference itself is ambiguous or too broad, so the stored snapshot
        # would print a label the person has not picked. They must fix the code.
        raise
    except FALLBACK_ERRORS:
        return ResolvedLine(line, _stored(line), "snapshot_fallback")
    return ResolvedLine(line, label, "fresh")
