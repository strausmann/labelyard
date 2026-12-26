# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Schemas of the print inbox API (P3 spec 8.1, 8.2).

``InboxItemRead`` is the one serialiser of a stored line: ``GET /inbox``, the 409 details, the
PATCH answer and the import answer all go through :func:`item_read`. A label line shows the
``title`` and ``primary_id`` of its snapshot and nothing else: the QR payload and the listing
rows stay in the database (ADR 0033), and no route returns the model raw.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.inbox.events import InboxSummary
from app.inbox.service import MAX_COPIES
from app.models.inbox import InboxItem
from app.schemas._datetime import serialize_datetime_utc
from app.schemas.label_data import name_and_other
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.print_batch import BatchResponse
from app.schemas.print_request import PrintLookupRequest, RawLabelData
from app.schemas.sheet_print import (
    ExpectedPageModel,
    PlacementInModel,
    SheetPreview,
    SheetPrintResponse,
)

MAX_ITEMS_PER_REQUEST = 50
IDEMPOTENCY_KEY_PATTERN = r"^[\x20-\x7e]{1,128}$"
"""1 to 128 printable ASCII characters (spec 8.2)."""
_SECONDS_PER_DAY = 86_400


# ---------------------------------------------------------------- adding


class InboxItemIn(BaseModel):
    """One line to add: a ``lookup``, ``data`` or both (display data when the source is down).

    No ``image`` field in P3 (spec 6.3): an unknown field is refused 422.
    """

    model_config = ConfigDict(extra="forbid")

    layout: dict[str, Any] | None = Field(
        default=None,
        max_length=8,
        description=(
            'A tagged layout reference, e.g. {"kind": "content_type", '
            '"content_type": "qr_two_lines"}. Left out, the integration\'s own default for the '
            "item applies (Kept: the format of its kind); an integration without one refuses the "
            "line with 422."
        ),
    )
    copies: int | None = Field(
        default=None,
        ge=1,
        le=MAX_COPIES,
        description="Left out: the integration's default for the item, else 1.",
    )
    lookup: PrintLookupRequest | None = None
    data: RawLabelData | None = None
    idempotency_key: str | None = Field(
        default=None,
        pattern=IDEMPOTENCY_KEY_PATTERN,
        description="1 to 128 printable ASCII characters; a retry with it adds nothing.",
    )

    @model_validator(mode="after")
    def _needs_content(self) -> Self:
        if self.lookup is None and self.data is None:
            raise ValueError("an item needs a lookup, data, or both")
        if self.layout is None and self.lookup is None:
            raise ValueError("an item without a layout needs a lookup to take the default from")
        return self


class InboxAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InboxItemIn] = Field(min_length=1, max_length=MAX_ITEMS_PER_REQUEST)


class InboxAddResult(BaseModel):
    """The answer for one item; it never carries the stored snapshot (spec 8.2)."""

    index: int
    outcome: Literal["parked", "merged", "printed"]
    item_id: UUID | None = Field(
        description=(
            "The line; null when the record of a replayed key no longer has one "
            "(its outcome is the stored one)."
        )
    )
    duplicate: bool


class InboxAddResponse(BaseModel):
    revision: int
    results: list[InboxAddResult]


# ---------------------------------------------------------------- importing

MAX_IMPORT_LINES = 500


class InboxImportLine(BaseModel):
    """One line of the browser's old local cart (the shape ``lph.cart`` stored)."""

    model_config = ConfigDict(extra="forbid")

    app: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(max_length=500)
    content_type: str = Field(max_length=64)
    copies: int = Field(description="Clamped to 1..10: an old cart may hold any number.")


class InboxImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    lines: list[InboxImportLine] = Field(max_length=MAX_IMPORT_LINES)


class InboxImportResult(BaseModel):
    index: int
    outcome: Literal["parked", "merged", "refused"]
    item_id: UUID | None
    duplicate: bool
    snapshot_complete: bool | None = Field(
        description="Null for a line that was refused or whose stored line is gone."
    )
    reason: (
        Literal[
            "inbox_full",
            "inbox_key_limit_reached",
            "integration_unknown_app",
            "app-lookup-not-found",
            "app-lookup-ambiguous",
            "app-lookup-too-broad",
            "integration_not_configured",
        ]
        | None
    ) = Field(default=None, description="Why a line was refused; null otherwise.")


class InboxImportResponse(BaseModel):
    revision: int
    results: list[InboxImportResult]


# ---------------------------------------------------------------- changing and removing

MAX_REMOVE_REFS = 500


class InboxPatchRequest(BaseModel):
    """Change a line: ``copies`` and/or ``layout`` (the tagged format), guarded by ``version``."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, description="The line's `version` as the caller last saw it.")
    copies: int | None = Field(default=None, ge=1, le=MAX_COPIES)
    layout: dict[str, Any] | None = Field(
        default=None,
        max_length=8,
        description="A tagged layout reference; a label line only. Bumps `version`.",
    )

    @model_validator(mode="after")
    def _needs_a_change(self) -> Self:
        if self.copies is None and self.layout is None:
            raise ValueError("a change needs copies, layout or both")
        return self


class InboxRemoveRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    version: int = Field(ge=1)


class InboxRemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InboxRemoveRef] = Field(min_length=1, max_length=MAX_REMOVE_REFS)


class InboxClearRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(ge=0, description="The inbox `revision` the caller last saw.")


class InboxRemoveResponse(BaseModel):
    revision: int
    removed: list[UUID]


# ---------------------------------------------------------------- reading


class InboxSnapshotRead(BaseModel):
    """What the list shows of a label snapshot: title and primary id, never the QR payload."""

    title: str | None = Field(default=None, description="The item's name as a person reads it.")
    primary_id: str | None = Field(
        default=None,
        description=(
            "The label's other identifying line. For Kept it is the label's second line (its "
            "name is `title`); for the other integrations it is the item's id."
        ),
    )


class InboxImageRead(BaseModel):
    mime: str
    width_px: int
    height_px: int
    size_bytes: int


class InboxItemRead(BaseModel):
    id: UUID
    kind: Literal["label", "image"]
    source_app: str
    item_ref: str | None
    layout: dict[str, Any] | None
    copies: int
    title: str | None
    snapshot: InboxSnapshotRead | None
    image: InboxImageRead | None
    snapshot_at: datetime
    snapshot_complete: bool
    has_kept_facts: bool = Field(
        default=False,
        description=(
            "Whether a Kept line has, or will get at print time, the facts a style and a "
            "direction apply to: the stored snapshot carries them, or the line is refreshable "
            "and `inbox.freshness` is not `snapshot` (the print then looks the item up again and "
            "builds them, so a line parked before styles existed or while its short ID was "
            "pending qualifies). False for a Kept line that prints from its stored data without "
            "stored facts, and for every other integration."
        ),
    )
    refreshable: bool
    version: int
    origin: str
    origin_detail: str | None
    intended_printer_id: UUID | None
    created_at: datetime
    expires_at: datetime
    expires_in_days: int

    @field_serializer("snapshot_at", "created_at", "expires_at")
    def _serialise_time(self, dt: datetime, _info: object) -> str:
        return serialize_datetime_utc(dt, _info)


class InboxLimitsRead(BaseModel):
    max_items: int
    expiry_days: int
    # Lines that expire within this many days are warned about (``summary.expiring_soon``).
    warning_days: int


class InboxExpiringSoon(BaseModel):
    count: int
    labels: int


class InboxSummaryRead(BaseModel):
    lines: int
    labels: int
    waiting: int
    expiring_soon: InboxExpiringSoon


class InboxRead(BaseModel):
    revision: int
    items: list[InboxItemRead]
    limits: InboxLimitsRead
    freshness: str
    summary: InboxSummaryRead


class InboxSummaryResponse(BaseModel):
    """``GET /inbox/summary``: the counts and limits of ``GET /inbox`` without the lines."""

    revision: int
    limits: InboxLimitsRead
    summary: InboxSummaryRead


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def item_read(
    item: InboxItem,
    *,
    freshness: str,
    image: InboxImageRead | None = None,
    now: datetime | None = None,
) -> InboxItemRead:
    """The one serialiser of a stored line."""
    snapshot = item.snapshot if isinstance(item.snapshot, dict) else None
    # What a person reads is the item's name; for Kept the label's line 2 is stored in ``title``.
    title, other = (
        name_and_other(
            item.source_app,
            _text(snapshot.get("title")),
            _text(snapshot.get("primary_id")),
        )
        if snapshot is not None
        else (None, None)
    )
    remaining = _aware(item.expires_at) - (now or datetime.now(UTC))
    return InboxItemRead(
        id=item.id,
        kind=item.kind,  # type: ignore[arg-type]
        source_app=item.source_app,
        item_ref=item.item_ref,
        layout=item.layout,
        copies=item.copies,
        title=title,
        snapshot=(
            InboxSnapshotRead(title=title, primary_id=other) if snapshot is not None else None
        ),
        image=image,
        snapshot_at=item.snapshot_at,
        snapshot_complete=item.snapshot_complete,
        has_kept_facts=item.source_app == "kept"
        and item.kind == "label"
        and (
            (snapshot is not None and snapshot.get("kept") is not None)
            # The print looks a refreshable line up again under every setting but ``snapshot``.
            or (item.refreshable and freshness != "snapshot")
        ),
        refreshable=item.refreshable,
        version=item.version,
        origin=item.origin,
        origin_detail=item.origin_detail,
        intended_printer_id=item.intended_printer_id,
        created_at=item.created_at,
        expires_at=item.expires_at,
        expires_in_days=max(0, math.ceil(remaining.total_seconds() / _SECONDS_PER_DAY)),
    )


def summary_read(summary: InboxSummary) -> InboxSummaryRead:
    """``InboxSummary`` is internal; the API serialises it as spec 8.1 (F7)."""
    return InboxSummaryRead(
        lines=summary.lines,
        labels=summary.labels,
        waiting=summary.waiting,
        expiring_soon=InboxExpiringSoon(
            count=summary.expiring_soon_lines, labels=summary.expiring_soon_labels
        ),
    )


__all__ = [
    "IDEMPOTENCY_KEY_PATTERN",
    "InboxAddRequest",
    "InboxAddResponse",
    "InboxAddResult",
    "InboxClearRequest",
    "InboxImageRead",
    "InboxImportLine",
    "InboxImportRequest",
    "InboxImportResponse",
    "InboxImportResult",
    "InboxItemIn",
    "InboxItemRead",
    "InboxNotPrintable",
    "InboxPatchRequest",
    "InboxRead",
    "InboxRemoveRef",
    "InboxRemoveRequest",
    "InboxRemoveResponse",
    "InboxSheetMapEntry",
    "InboxSheetNext",
    "InboxSheetPreview",
    "InboxSheetPrintResponse",
    "InboxSheetRequest",
    "InboxSummaryRead",
    "InboxSummaryResponse",
    "NotPrintableReason",
    "item_read",
    "summary_read",
]


# ---------------------------------------------------------------- printing (spec 8.4)

MAX_PRINT_LINES = 500
MAX_PRINT_LABELS = 500
"""Labels (copies included) one print takes; more answers 422 ``selection_too_large``."""


class InboxPrintRequest(BaseModel):
    """The lines to print as the client read them (id and version) and an optional cut."""

    model_config = ConfigDict(extra="forbid")

    items: list[InboxRemoveRef] = Field(min_length=1, max_length=MAX_PRINT_LINES)
    half_cut_override: bool | None = Field(
        default=None,
        description=(
            "Half cut between the labels. Omitted: the printer's 'Half cut by default' decides; "
            "never a half cut on a printer without a half cutter."
        ),
    )
    orientation: LabelOrientation | None = Field(
        default=None,
        description=(
            "`across` or `along`, as for the batch route. Omitted: the printer's stored default "
            "for the loaded tape. `across` on a tape without an across layout is 409 "
            "`unsupported_tape`."
        ),
    )
    layout_preset: QlLayoutPreset | None = Field(
        default=None,
        description=(
            "QL 62 and 102 mm across preset, as for the batch route. Ignored for `along`."
        ),
    )


class InboxPrintDataSource(BaseModel):
    """Where the data of one printed line came from."""

    item_id: UUID
    data_source: Literal["fresh", "stored", "snapshot", "snapshot_fallback"] = Field(
        description=(
            "`fresh`: looked up for this print. `stored`: a line without a source, printed as "
            "stored. `snapshot`: the stored data, as the setting asks. `snapshot_fallback`: the "
            "stored data because the lookup failed (a warning for the client)."
        )
    )


class InboxPrintResponse(BatchResponse):
    """The batch answer plus what happened to the inbox lines."""

    data_sources: list[InboxPrintDataSource]
    kept_changed: list[UUID] = Field(
        description=(
            "Lines that stay in the inbox because they were changed or removed while the print ran."
        )
    )
    unsettled: list[UUID] = Field(
        default_factory=list,
        description=(
            "Lines that were printed but could not be removed from the inbox (the settlement "
            "failed twice). Their claim is held for up to five minutes, so a reprint answers 409 "
            "`inbox_item_printing`; remove them yourself."
        ),
    )


# ---------------------------------------------------------------- preview and check (Task 10a)

MAX_CHECK_LINES = 50


class InboxPreviewRequest(BaseModel):
    """One line drawn from its stored snapshot for a printer's medium."""

    model_config = ConfigDict(extra="forbid")

    item_id: UUID
    printer_key: str = Field(min_length=1, max_length=128, description="Printer slug or UUID.")
    layout: dict[str, Any] | None = Field(
        default=None,
        max_length=8,
        description="A tagged layout not saved yet; omitted: the line's own layout.",
    )
    orientation: LabelOrientation | None = Field(
        default=None,
        description=(
            "`across` or `along`, as for the batch route. Omitted: the printer's stored default "
            "for the loaded tape. `across` on a tape without an across layout is 409 "
            "`unsupported_tape`."
        ),
    )
    layout_preset: QlLayoutPreset | None = Field(
        default=None,
        description=(
            "QL 62 and 102 mm across preset, as for the batch route. Ignored for `along`."
        ),
    )
    sheet_type: str | None = Field(
        default=None,
        max_length=128,
        description="Page printer only: the sheet type whose first cell the line is drawn into.",
    )


class InboxCheckRequest(BaseModel):
    """Lines to check against a printer's medium. The versions are accepted and not compared."""

    model_config = ConfigDict(extra="forbid")

    printer_key: str = Field(min_length=1, max_length=128, description="Printer slug or UUID.")
    sheet_type: str | None = Field(
        default=None, max_length=128, description="Page printer only (as for the preview)."
    )
    orientation: LabelOrientation | None = Field(
        default=None,
        description=(
            "`across` or `along`, as for the batch route. Omitted: the printer's stored default "
            "for the loaded tape. `across` on a tape without an across layout is 409 "
            "`unsupported_tape`."
        ),
    )
    layout_preset: QlLayoutPreset | None = Field(
        default=None,
        description=(
            "QL 62 and 102 mm across preset, as for the batch route. Ignored for `along`."
        ),
    )
    items: list[InboxRemoveRef] = Field(min_length=1, max_length=MAX_CHECK_LINES)


class KeptVariantRead(BaseModel):
    """The Kept variant that draws a line on the medium (1.9.0 P5b, spec 9.3)."""

    id: str
    style: str
    """The style that is drawn: the one asked for, or the one it falls back to."""
    direction: Literal["across", "along"]
    arrangement: Literal["side_by_side", "stacked"]
    fallback_from: str | None = None
    """The style that was asked for when another is drawn (the dialog says so)."""
    direction_note: str | None = None
    """A reason key when the direction asked for is not drawn (the other one is)."""
    short_code_qr: bool
    """The QR code holds the bare short code (9 and 6 mm tape), not the web address."""
    width_mm: float | None = None
    height_mm: float | None = None
    """The size of the drawn label in millimetres, as the image is (the label preview answers it;
    the check does not draw, so it leaves both out)."""


class KeptDirectionRead(BaseModel):
    available: bool
    reason: str | None = None
    """A reason key for the UI when the direction cannot be drawn on the medium."""


class KeptDirectionsRead(BaseModel):
    """What each direction does on the medium, for the direction control (spec 5.5)."""

    across: KeptDirectionRead
    along: KeptDirectionRead
    hidden: bool = False
    """The medium is a die-cut roll: the QL models refuse it today (``media_type_mismatch``), so
    the control is not offered."""


class InboxCheckResult(BaseModel):
    """The verdict for one line; texts are fixed and the detail never carries label data."""

    item_id: UUID
    ok: bool
    error_code: str | None = None
    error_message: str | None = None
    error_detail: dict[str, Any] | None = None
    variant: KeptVariantRead | None = None
    """The Kept variant that prints the line on this medium (a Kept line with facts only)."""
    directions: KeptDirectionsRead | None = None


class InboxCheckResponse(BaseModel):
    results: list[InboxCheckResult]


# ---------------------------------------------------------------- sheet preview and print (Task 11)

NotPrintableReason = Literal[
    "content_type_not_supported",
    "unavailable",
    "image_print_not_available",
    "app-lookup-ambiguous",
    "app-lookup-too-broad",
]
"""Why a line is left out of a sheet run: the sheet type cannot show it, its lookup failed under
``fresh``, its reference is ambiguous or too broad (the print answers the same code), or it is an
image line (printing images arrives with P5; no size is checked in P3)."""


class InboxSheetRequest(BaseModel):
    """The lines (id and version as the client read them) and where they go on one sheet.

    ``placements`` and ``expected_cells`` are the sheet routes': one run plans one sheet, and the
    print refuses a plan that differs from the preview's (``409 plan_changed``).
    """

    model_config = ConfigDict(extra="forbid")

    items: list[InboxRemoveRef] = Field(min_length=1, max_length=MAX_PRINT_LINES)
    placements: list[PlacementInModel] = Field(min_length=1, max_length=50)
    tray: str | None = Field(default=None, min_length=1, max_length=100)
    expected_cells: list[ExpectedPageModel] | None = Field(default=None, max_length=50)


class InboxSheetMapEntry(BaseModel):
    """One item of the run: which line and which copy it is. ``index`` is the cell's
    ``item_index`` in the preview."""

    index: int
    inbox_item_id: UUID
    # ``copy`` is the wire name; the attribute differs because ``BaseModel.copy`` exists.
    copy_no: int = Field(alias="copy", description="1-based number of the copy within its line.")
    source_app: str
    title: str | None


class InboxSheetNext(BaseModel):
    """A line with copies this sheet does not take: ``copies_placed`` of ``copies_total`` are on
    it (0 when the line is left for the next sheet entirely)."""

    inbox_item_id: UUID
    copies_placed: int
    copies_total: int


class InboxNotPrintable(BaseModel):
    inbox_item_id: UUID
    reason: NotPrintableReason
    detail: dict[str, object] | None = Field(
        default=None,
        description="The structured values of the refusal: for `app-lookup-ambiguous` the "
        "`candidates` (`id`, `name`) and the `total`; null otherwise.",
    )


class InboxSheetPreview(SheetPreview):
    """The sheet preview plus how the inbox lines map onto it."""

    item_map: list[InboxSheetMapEntry]
    next_sheet: list[InboxSheetNext]
    not_printable: list[InboxNotPrintable]
    data_sources: list[InboxPrintDataSource]


class InboxSheetPrintResponse(SheetPrintResponse):
    """The accepted sheet print plus what happened to the inbox lines."""

    data_sources: list[InboxPrintDataSource]
    next_sheet: list[InboxSheetNext]
    not_printable: list[InboxNotPrintable]
    kept_changed: list[UUID] = Field(
        description=(
            "Lines that stay in the inbox because they were changed or removed while the print ran."
        )
    )
    unsettled: list[UUID] = Field(
        default_factory=list,
        description=(
            "Lines that were printed but could not be removed from the inbox (the settlement "
            "failed twice). Their claim is held for up to five minutes; remove them yourself."
        ),
    )
