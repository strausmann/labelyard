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

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.kept_style import KeptKind, KeptStyle
from app.schemas.label_data_item import LabelDataItem
from app.schemas.label_layout import LabelOrientation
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
    ``name``, ``brand_model``, ``place_path``, ``code``). The client renders a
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

    style: str
    """The style the kind prints in (``kept``, ``classic``, ...), a ``KeptStyle`` value."""
    orientation: str
    """``auto``, ``across`` or ``along``: the direction; ``auto`` lets the medium decide."""
    classic_content_type: str
    classic_layout_preset: str
    """What the Classic style draws with (the rc.2 label); the other styles do not read them."""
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
    has_facts: bool = False
    """Whether the hub built Kept facts for the item. A thing whose short ID is still pending has
    none: a style and a direction mean nothing for it and it prints its generic label."""


class ClassicLayout(BaseModel):
    """The two stored choices of the Classic style: what the rc.2 label took from the settings.

    The literals are spelled here because a schema cannot import the registry; the 422 and the
    engine's ``QlLayoutPreset(...)`` conversion read the same words. ``None`` preset is
    ``compact``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    content_type: Literal["qr_three_lines", "qr_two_lines", "qr_one_line", "qr_only"]
    layout_preset: Literal["compact", "small_qr", "standard"] | None = None


class KeptLayout(BaseModel):
    """The look a person chose for one Kept label: the wire form of a ``kept_style`` layout.

    A lookup-based print or preview has no stored line to carry it, so the request does (the
    print dialog of an item). ``orientation`` absent is the kind's direction; ``auto`` is
    automatic. ``classic`` only with the Classic style. The layout wins over the facts.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["kept_style"] = "kept_style"
    style: KeptStyle
    orientation: Literal["auto", "across", "along"] | None = None
    classic: ClassicLayout | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_explicit_null(cls, data: Any) -> Any:
        """Absent is the kind's direction / no Classic block; an explicit ``null`` is no value."""
        keys = ("orientation", "classic")
        if isinstance(data, dict) and any(key in data and data[key] is None for key in keys):
            raise ValueError("orientation and classic are absent or a value, never null")
        return data

    @model_validator(mode="after")
    def _classic_only_with_classic(self) -> KeptLayout:
        if self.classic is not None and self.style is not KeptStyle.CLASSIC:
            raise ValueError("a classic block needs the classic style")
        return self

    def as_layout(self) -> dict[str, Any]:
        """The stored layout shape (``apply_kept_layout`` reads it): unset keys stay absent."""
        return self.model_dump(mode="json", exclude_none=True)


class KeptFacts(BaseModel):
    """What a Kept label is drawn from: the item's own facts, not text lines.

    The renderer picks the variant for the medium and lays these out. Every text is cut to a
    bound, never refused. ``style`` and ``orientation`` are the defaults when the facts were
    built; a ``kept_style`` layout of a line or a rule replaces them when the label prints.
    """

    # Bounds: names and path steps to LINE_MAX characters, the path to PATH_MAX steps and TEXT_MAX
    # characters in all (see app.integrations.kept.lines), so a sheet cell's stored label (4 KiB
    # as compact JSON) stays within its cap. The Kept helpers are imported inside the validators:
    # importing app.integrations runs plugin discovery, which imports this module.

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: KeptKind
    code: str
    """The six-character short ID, folded to upper case."""
    name: str
    place_path: tuple[str, ...] = ()
    """The place steps without the location, outermost first; empty for a box and for a thing in
    no place."""
    brand_model: str | None = None
    """Brand and model of a container, cleaned like the P4 label; ``None`` for the other kinds."""
    style: KeptStyle
    orientation: LabelOrientation | None = None
    """``None`` is automatic."""
    classic: ClassicLayout | None = None
    """The content type and preset of the Classic style; valid only with style ``classic``.
    ``None`` with that style is the rc.2 default: ``qr_three_lines``, ``compact``."""

    @model_validator(mode="after")
    def _classic_only_with_classic(self) -> KeptFacts:
        if self.classic is not None and self.style is not KeptStyle.CLASSIC:
            raise ValueError("a classic block needs the classic style")
        return self

    @field_validator("code", mode="before")
    @classmethod
    def _fold_code(cls, value: object) -> str:
        from app.integrations.kept.codes import fold_short_code

        folded = fold_short_code(value) if isinstance(value, str) else None
        if folded is None:
            raise ValueError("not a short code")
        return folded

    @field_validator("name", mode="before")
    @classmethod
    def _clean_name(cls, value: object) -> str:
        from app.integrations.kept.lines import clean_line

        if not isinstance(value, str):
            raise ValueError("a name is text")
        return clean_line(value)

    @field_validator("brand_model", mode="before")
    @classmethod
    def _clean_brand_model(cls, value: object) -> str | None:
        from app.integrations.kept.lines import clean_line

        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("brand and model are text")
        return clean_line(value) or None

    @field_validator("place_path", mode="before")
    @classmethod
    def _cut_path(cls, value: object) -> tuple[str, ...]:
        from app.integrations.kept.glyphs import ELLIPSIS, PATH_SEPARATOR
        from app.integrations.kept.lines import PATH_MAX, TEXT_MAX, clean_line

        if not isinstance(value, Sequence) or isinstance(value, str):
            raise ValueError("a path is a list of steps")
        if not all(isinstance(step, str) for step in value):
            raise ValueError("a path step is text")
        # The last steps say most about where a thing is: they stay, the front is cut.
        steps = [step for step in (clean_line(raw) for raw in value) if step][-PATH_MAX:]
        if len(PATH_SEPARATOR.join(steps)) <= TEXT_MAX:
            return tuple(steps)
        budget = TEXT_MAX - len(ELLIPSIS) - len(PATH_SEPARATOR)
        kept: list[str] = []
        used = 0
        for step in reversed(steps):
            add = len(step) + (len(PATH_SEPARATOR) if kept else 0)
            if used + add > budget:
                break
            kept.append(step)
            used += add
        return (ELLIPSIS, *reversed(kept))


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

    kept: KeptFacts | None = None
    """The facts of a Kept label (1.9.0 P5b, #551); required by ``kept_label`` only."""

    item_name: str | None = Field(default=None, exclude=True)
    """The item's own name when the label's lines show something else (Kept: line 1 is the name,
    but ``title`` is line 2). The lookup answers it as ``name``. Left out of every dump, so
    no job payload or snapshot stores it."""

    label_defaults: LabelDefaults | None = Field(default=None, exclude=True)
    """How the integration wants this item printed; the lookup route answers it as
    ``extra["label_defaults"]``. Left out of every dump: not part of a printed or stored label."""
