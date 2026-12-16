# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""App-agnostic label data passed from lookup-clients to the LayoutEngine.

LabelData is what a `*_client.lookup(id)` call produces. It is the
serialisable view of a real-world entity (Snipe-IT asset, Grocy product,
Spoolman spool, Hangar location) condensed into the minimal set of fields
a label may need: an optional title, an optional identifier, an optional
QR payload, optional secondary lines, and a source-app tag.

Phase 1k.1a: All content fields are optional because ContentType selects
which fields are required for a given render call. The LayoutEngine
validates per-ContentType requirements in `_validate_data()` and raises
`ContentTypeDataMismatchError` if the required fields are missing.

Only `source_app` remains required — it is used for downstream routing,
logging, and metrics independent of the chosen ContentType.

Layout, font, geometry, and tape-fit decisions live in TapeGeometry +
LayoutEngine, NOT here.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.label_data_item import LabelDataItem
from app.schemas.spool_swatch import SpoolSwatch

#: Apps whose label carries the item's name as ``primary_id`` (line 1, the large one) and
#: something else as ``title``: Kept (``qr_three_lines`` draws ``primary_id`` large).
NAME_IN_PRIMARY_ID: frozenset[str] = frozenset({"kept"})


def name_and_other(
    source_app: str | None, title: str | None, primary_id: str | None
) -> tuple[str | None, str | None]:
    """``(title, primary_id)`` in the order that puts the item's name first.

    Where a name is wanted (a sheet cell's purpose, a job's title) the first of the two is it.
    """
    if source_app in NAME_IN_PRIMARY_ID:
        return primary_id, title
    return title, primary_id


def stored_display(
    source_app: str | None, name: str | None, primary_id: str | None
) -> dict[str, str | None]:
    """Display data a client sent without a lookup, in the order the app's snapshots keep.

    The inverse of :func:`name_and_other`: an app whose label carries its name in ``primary_id``
    (Kept) stores the client's name there; the label's second line is unknown until a refresh
    (the client's own id is not it), so ``title`` holds the name too: a text layout needs a title
    and prints the name meanwhile. Every reader then finds the name where it looks.
    """
    if source_app in NAME_IN_PRIMARY_ID:
        shown = name or primary_id
        return {"title": shown, "primary_id": shown}
    return {"title": name, "primary_id": primary_id}


class LabelSource(BaseModel):
    """Where one part of a label comes from, with what it holds for this item.

    ``line`` is ``qr`` or ``line_1`` to ``line_3``; ``source`` names the origin (``address``,
    ``name``, ``brand_model``, ``place_path``, ``in_place``, ``code``). The client renders a
    translated name for the origin and the value, and holds no rule of its own.
    """

    model_config = ConfigDict(frozen=True)

    line: str
    source: str
    value: str | None = None


class LabelDefaults(BaseModel):
    """How an integration wants one of its items printed (Kept, 1.9.0 P4, #173).

    The values are runtime settings, so there is one rule on the server and the client holds no
    copy. ``medium`` names the roll the defaults were agreed on.
    """

    model_config = ConfigDict(frozen=True)

    content_type: str
    layout_preset: str
    orientation: str
    copies: int
    medium: str
    sources: tuple[LabelSource, ...] = ()
    """Where each part of the label comes from, in print order (the QR code, then the three lines);
    the lookup route fills the QR address with the public link."""
    note: str | None = None
    """A key for a remark the dialog shows with the sources (``place_left_off``: a box label has no
    place on purpose); the client translates it."""
    kind: str
    """``container``, ``place`` or ``thing``: the label rules the item follows, so the print dialog
    can say where each line comes from without holding the rules itself."""


class LabelData(BaseModel):
    """Immutable, app-agnostic label payload."""

    model_config = ConfigDict(frozen=True)

    source_app: str
    """Source application tag (e.g. 'snipeit', 'grocy', 'spoolman', 'hangar', 'manual')."""

    title: str | None = None
    """Optional title; required by qr_two_lines, qr_three_lines, text_two_lines."""

    primary_id: str | None = None
    """Optional primary identifier.

    Required by qr_one_line, *_two_lines, *_three_lines, text_one_line,
    qr_with_listing (header).
    """

    qr_payload: str | None = None
    """Optional URL/payload for the QR code; required by qr_only, qr_*_line(s), qr_with_listing."""

    secondary: tuple[str, ...] = ()
    """Optional additional text lines; first entry rendered by qr_three_lines."""

    items: tuple[LabelDataItem, ...] = ()
    """Child items for qr_with_listing aggregation labels (Kallax-Regal-Uebersicht etc.)."""

    swatch: SpoolSwatch | None = None
    """Spoolman spool data of the swatch label (#346); required by spool_swatch only."""

    item_name: str | None = Field(default=None, exclude=True)
    """The item's own name when the label's lines show something else (Kept: line 1 is the name,
    but ``title`` is line 2). The lookup answers it as ``name``. Left out of every dump, so
    no job payload or snapshot stores it."""

    label_defaults: LabelDefaults | None = Field(default=None, exclude=True)
    """How the integration wants this item printed; the lookup route answers it as
    ``extra["label_defaults"]``. Left out of every dump: not part of a printed or stored label."""
