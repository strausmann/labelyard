# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Inbox lines as sheet items, and what a one-sheet run did with them (P3 spec 8.4, Task 11).

A sheet print takes one item per label, so a line of three copies becomes three items, in the
order the lines were sent. The existing sheet route plans one sheet per run and says how many of
the items it placed (``placed``); everything after that index is the leftover (``next_sheet``).
A line may be split: its first copies are on this sheet and the rest is leftover ("n of m").

The items carry **raw** data (the stored or freshly looked-up snapshot, clipped by
``to_snapshot``): the freshness decision is the inbox's, so the sheet route never looks anything
up again. What a raw item cannot say (the line's own ``source_app``, whether its data is a
lookup's, where it came from) travels in ``ItemHint`` beside the item.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.inbox.resolve import ResolvedLine
from app.inbox.snapshot import snapshot_to_sheet_data, to_snapshot
from app.integrations.kept.label import print_form
from app.integrations.links import bound_settings
from app.schemas.label_data import name_and_other
from app.schemas.sheet_print import ASN_SOURCE, RESERVED_SOURCE, TEXT_MAX, SheetItem
from app.sheets.print_service import ItemHint

_SOURCE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")  # SheetItem.source


@dataclass(frozen=True)
class Owner:
    """The line an expanded item belongs to: its index in the resolved list and the 1-based copy."""

    line_index: int
    copy: int


@dataclass(frozen=True)
class Expansion:
    """One item per copy, in the order sent, with what each item needs beside it."""

    lines: list[ResolvedLine]
    items: list[SheetItem]
    hints: list[ItemHint]
    owners: list[Owner]


@dataclass(frozen=True)
class NextSheetLine:
    """A line with copies the first sheet did not take (``copies_placed`` may be zero)."""

    inbox_item_id: UUID
    copies_placed: int
    copies_total: int


def _source(source_app: str) -> str | None:
    """The cell's source: the line's app when it is a valid source name, else the default."""
    ok = _SOURCE.fullmatch(source_app) is not None and source_app not in (
        RESERVED_SOURCE,
        ASN_SOURCE,
    )  # a line cannot mint the source of the ID label or of an ASN label
    return source_app if ok else None


def _label_app(source_app: str) -> str:
    """The ``source_app`` the item's label carries: the line's app, unless it is a name a line may
    not mint (the ASN source, the ID label's). Both places that carry the name, the cell source
    (``_source``) and the label (this), are rewritten in one step, so nothing of the foreign name
    reaches the item and ``cell_dispatch.refuse_generic`` (it refuses on either) stays a guard."""
    return source_app if source_app not in (RESERVED_SOURCE, ASN_SOURCE) else "manual"


def expand(resolved: Sequence[ResolvedLine]) -> Expansion:
    """Expand printable label lines into one ``SheetItem`` per copy.

    ``source = source_app``, ``ref = item_ref`` and ``purpose = title`` are what the sheet records
    for a looked-up item today. The data goes through ``to_snapshot`` (the one bounds step), so
    an over-long upstream value is clipped and never answered with a 500.
    """
    items: list[SheetItem] = []
    hints: list[ItemHint] = []
    owners: list[Owner] = []
    for line_index, entry in enumerate(resolved):
        line = entry.line
        assert entry.label is not None  # image lines were set aside before
        assert line.layout is not None  # a label line always has a layout
        content_type, snapshot = print_form(line.layout, to_snapshot(entry.label), bound_settings())
        data = snapshot_to_sheet_data(snapshot)
        app = _label_app(line.source_app)
        title, _other = name_and_other(app, snapshot.title, snapshot.primary_id)
        purpose = None if not title else title[:TEXT_MAX]
        ref = None if line.item_ref is None else line.item_ref[:TEXT_MAX]
        hint = ItemHint(
            source_app=app,
            from_lookup=bool(line.refreshable and line.item_ref),
            data_source=entry.data_source,
        )
        for copy in range(1, line.copies + 1):
            items.append(
                SheetItem(
                    content_type=content_type,
                    data=data,
                    purpose=purpose,
                    source=_source(line.source_app),
                    ref=ref,
                )
            )
            hints.append(hint)
            owners.append(Owner(line_index, copy))
    return Expansion(list(resolved), items, hints, owners)


def expand_lines(resolved: Sequence[ResolvedLine]) -> list[SheetItem]:
    """The items of ``expand`` alone."""
    return expand(resolved).items


def placed_counts(expansion: Expansion, placed: int) -> dict[UUID, int]:
    """How many copies of each line are among the first ``placed`` items (none: not listed)."""
    counts: dict[UUID, int] = {}
    for owner in expansion.owners[:placed]:
        line_id = expansion.lines[owner.line_index].line.id
        counts[line_id] = counts.get(line_id, 0) + 1
    return counts


def next_sheet(expansion: Expansion, placed: int) -> list[NextSheetLine]:
    """The lines with copies after index ``placed``, in line order, each with its split.

    A line the sheet took only in part appears with ``copies_placed`` of ``copies_total``; a
    line it did not reach has ``copies_placed`` 0. A fully placed line is not listed.
    """
    placed_by_line = placed_counts(expansion, placed)
    out: list[NextSheetLine] = []
    seen: set[int] = set()
    for owner in expansion.owners[placed:]:
        if owner.line_index in seen:
            continue
        seen.add(owner.line_index)
        line = expansion.lines[owner.line_index].line
        out.append(NextSheetLine(line.id, placed_by_line.get(line.id, 0), line.copies))
    return out
