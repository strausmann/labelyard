# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Request and response bodies of the Paperless connection and ASN series API (spec 10.7).

A response never carries a token, and the list a print key may read carries no address (the
address of a connection is for an admin). The request bodies refuse an unknown field; their
validation errors are answered with field paths only (``app.api.error_handlers``), so a token
sent in a wrong shape is not repeated in the 422 body. ``token`` has ``repr=False`` and is marked
write-only in the OpenAPI document.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_serializer,
    model_validator,
)

from app.schemas._datetime import serialize_datetime_utc
from app.schemas.sheet_print import PrintedPage
from app.settings_store.probes import ProbeOutcome
from app.settings_store.registry import PAPERLESS_NAME_MAX

#: Whether the token's user sees every document (spec 10.5); a warning, never a refusal.
Visibility = Literal["ok", "hidden_documents", "unverified"]
TokenState = Literal["ok", "not_set", "undecryptable"]
#: What a connection list shows: a probe outcome, or ``checking`` while none is known yet (a probe
#: runs in the background and the list never waits for it). One flat enumeration, so that the
#: generated client has one type; a test keeps it equal to ``ProbeOutcome`` plus ``checking``.
ConnectionState = Literal[
    "connected", "not_configured", "access_denied", "not_reachable", "error", "checking"
]

NAME_MAX = PAPERLESS_NAME_MAX
SLUG_MAX = 32
URL_MAX = 2048
TOKEN_MAX = 4096
MARKER_INPUT_MAX = 64
"""A marker is up to eight letters; the body takes more, so the check can say what is wrong."""

Strict = ConfigDict(extra="forbid")
_Timeout = Annotated[float, Field(strict=True)]
_TOKEN_DOC = "The Paperless API token. Sent to the connection's address only; never returned."


def _token_field(*, required: bool) -> Any:
    return Field(
        ... if required else None,
        max_length=TOKEN_MAX,
        repr=False,
        json_schema_extra={"writeOnly": True},
        description=_TOKEN_DOC,
    )


# -- series ------------------------------------------------------------------------------------


class SeriesIn(BaseModel):
    """The body that creates a series, and the candidate :func:`validate_series` checks."""

    model_config = Strict

    name: str = Field(min_length=1, max_length=NAME_MAX)
    marker: str = Field(default="", max_length=MARKER_INPUT_MAX)
    range_from: StrictInt
    range_to: StrictInt
    padding: StrictInt


class SeriesPatch(BaseModel):
    """The body that changes a series: the fields that are sent replace the stored ones."""

    model_config = Strict

    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    marker: str | None = Field(default=None, max_length=MARKER_INPUT_MAX)
    range_from: StrictInt | None = None
    range_to: StrictInt | None = None
    padding: StrictInt | None = None


class SeriesRow(BaseModel):
    """One series as the API returns it.

    ``example`` is the label text of the 107th number of the range (or the last, in a shorter
    range), built by the server with the connection's prefix: no client holds a copy of the
    label format.
    """

    id: UUID
    name: str
    marker: str
    range_from: int
    range_to: int
    padding: int
    example: str


# -- connections -------------------------------------------------------------------------------


class ConnectionView(BaseModel):
    """A connection as a print key sees it: no address, no token, no reason of a failed probe."""

    id: str = Field(description="The identifier; `default` is the connection of the settings.")
    name: str
    prefix: str
    state: ConnectionState = Field(
        description="The last known probe outcome (cached for a minute), or `checking` while "
        "none is known: a probe runs in the background, so this answer never waits for "
        "Paperless. Ask again until it is not `checking`."
    )
    visibility: Visibility | None = Field(
        default=None,
        description="Set when the probe connected: whether the token's user sees every "
        "document. A warning only; it never changes `state`.",
    )
    series_count: int
    address_shared: bool = Field(
        default=False,
        description="True when another connection (the default one included) points to the same "
        "address. The numbers of the two are separate in the hub, so one number could be printed "
        "twice. A warning only: a settings change cannot be refused for this.",
    )


class ConnectionDetail(ConnectionView):
    """A connection as an admin sees it: the address, never the token."""

    url: str
    timeout: float
    stale_days: int
    token_state: TokenState
    editable: bool = Field(
        description="False for `default`: its address, token and timeout are in the settings."
    )


class ConnectionCreate(BaseModel):
    model_config = Strict

    slug: str = Field(
        max_length=SLUG_MAX, description="Lower case letters, digits and hyphens; never changes."
    )
    name: str = Field(min_length=1, max_length=NAME_MAX)
    url: str = Field(max_length=URL_MAX)
    token: str = _token_field(required=True)
    timeout: _Timeout = 5.0
    prefix: str = Field(default="ASN", max_length=NAME_MAX)
    stale_days: StrictInt = 30


class ConnectionPatch(BaseModel):
    """The fields that are sent replace the stored ones; a changed address needs the token."""

    model_config = Strict

    slug: str | None = Field(
        default=None,
        max_length=SLUG_MAX,
        description="Refused unless it equals the stored identifier: it never changes.",
    )
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    url: str | None = Field(default=None, max_length=URL_MAX)
    token: str | None = _token_field(required=False)
    timeout: _Timeout | None = None
    prefix: str | None = Field(default=None, max_length=NAME_MAX)
    stale_days: StrictInt | None = None


class ProbeIn(BaseModel):
    """Unsaved values to test; what is left out is taken from the saved connection.

    The saved token is only used with the saved address: another address needs a token here.
    """

    model_config = Strict

    url: str | None = Field(default=None, max_length=URL_MAX)
    token: str | None = _token_field(required=False)
    timeout: _Timeout | None = None


class ProbeAnswer(BaseModel):
    outcome: ProbeOutcome
    status: int | None = Field(description="The HTTP status Paperless answered, when it did.")
    visibility: Visibility | None = None
    detail: str = Field(description="A short fixed text; it never carries the address.")


# -- sheets ------------------------------------------------------------------------------------


class AsnSheetRow(BaseModel):
    """A sheet the ASN job printed that still has room: what "use up a started sheet" offers."""

    id: UUID = Field(description="The sheet's id, what a job's `sheet_id` names.")
    code: str = Field(description="The sheet's code, for example `L4731REV-0004`.")
    free_cells: int = Field(description="Cells that are not used, reserved or unconfirmed.")
    total_cells: int = Field(description="Cells of the sheet's pinned type version.")
    last_printed_at: datetime | None = Field(
        description="When a label of this sheet last printed; `null` while none has."
    )

    @field_serializer("last_printed_at")
    def _ser_last_printed(self, dt: datetime | None, info: Any) -> str | None:
        return None if dt is None else serialize_datetime_utc(dt, info)


# -- numbers (Task 27, spec 10.2, 10.3, 10.5) ---------------------------------------------------

NumberMode = Literal["fill_gaps", "continue"]
NUMBERS_LISTED_MAX = 1000
"""The most numbers one ``numbers`` answer lists (a sheet holds a few hundred cells)."""


class NumberRun(BaseModel):
    """Neighbouring numbers ``first`` to ``last``, both included (one number: ``first == last``)."""

    first: int
    last: int


class FreeNumbers(BaseModel):
    """A list of numbers as typed runs and an optional open tail: never a sentence.

    The frontend composes the text in the user's language from the runs, the label head and the
    padding, for example ``ASN00107, 00112, 00118-00121, then from 00461``.
    """

    runs: list[NumberRun]
    open_from: int | None = Field(
        description="`and then everything from this number on` (the part above the highest "
        "taken number of the range); `null` when the list never reaches it."
    )


class NumberCounts(BaseModel):
    """The sets of one series range, each number in exactly one of them.

    `assigned` counts what Paperless holds in the range and the `seen` numbers of the hub (a
    document that was deleted later still holds its number). `printed` counts the numbers that
    are reserved or printed and not yet scanned (`pending` and `printed` rows): held, never
    free. `lost` never comes back. `free` is the rest of the range.
    """

    assigned: int | None = Field(
        description="`null` for `continue`: that mode reads only the highest number."
    )
    printed: int
    lost: int = Field(description="All lost numbers; `lost_numbers` lists the lowest of them.")
    free: int | None = Field(description="`null` for `continue`, like `assigned`.")
    gaps: int | None = Field(
        description="How many of the free numbers lie below the highest taken number (the "
        "real gaps; the rest is the open tail above it). `null` for `continue`, like `free`."
    )
    printed_sheets: int = Field(
        description="On how many sheets the `printed` numbers were printed: the distinct sheet "
        "codes of those numbers. A sheet that was purged still counts (its code stays on the "
        "number and its labels may still exist); a number without a sheet code counts for none."
    )


class StaleNumber(BaseModel):
    """A printed number that was not seen in Paperless for the connection's stale days."""

    number: int
    sheet_code: str | None = Field(
        description="The code of the sheet the label is on; kept when the sheet was purged."
    )
    cell: int | None = Field(description="The cell of the label on that sheet.")
    days: int = Field(description="Whole days since the number was recorded as printed.")
    printed_at: datetime = Field(
        description="When the hub recorded the number as printed (UTC): the date the list shows. "
        "It is the moment the job ended, not the moment the printer made the label (a number "
        "promoted by a restart or a discard carries that moment)."
    )
    reason: Literal["not_scanned", "reported_not_printed"] = Field(
        description="Why the number is listed. `not_scanned`: recorded as printed `stale_days` "
        "days ago and not seen in Paperless. `reported_not_printed`: listed at once, because a "
        "person resolved the cells of its page as not printed (the cell is free, the number is "
        "not: release it after destroying the label, or mark it lost). A purged sheet and a "
        "number without a sheet are `not_scanned`."
    )

    @field_serializer("printed_at")
    def _ser_printed_at(self, dt: datetime, info: Any) -> str:
        return serialize_datetime_utc(dt, info)


class AsnNumbers(BaseModel):
    """The numbers of one series: counts, the free list of a mode and the stale list."""

    state: Literal["ready"] = "ready"
    mode: NumberMode
    reconciled: bool = Field(
        description="True when the answer was compared with the assigned set of the range "
        "(`fill_gaps`): printed numbers found in Paperless were closed as `seen` first. "
        "`continue` reads only the highest row, so it compares nothing."
    )
    exhausted: bool = Field(
        description="True when this mode finds no free number at all. `continue` can be "
        "exhausted while `fill_gaps` still finds a gap below the highest number."
    )
    counts: NumberCounts
    highest: int | None = Field(
        description="The highest number held or assigned inside the series' range (the open "
        "tail begins after it); `null` when nothing in the range is taken."
    )
    lost_numbers: list[int] = Field(
        description="The lost numbers, ascending, at most 1000 of them; `counts.lost` is the "
        "total, so a client knows when the list is cut. In `continue` mode nothing is compared "
        "with Paperless, so the list (like `counts.lost`) can name a number that Paperless "
        "holds by now; in `fill_gaps` such a number counts as assigned and is not listed."
    )
    checked_at: datetime | None = Field(
        description="When the read of the assigned numbers began (UTC): what the page shows as "
        '"checked just now" or "checked 13:58". A read served from the client\'s 30 second '
        "cache is at most that much older. `null` when no assigned number was read (`continue` "
        "reads only the highest row and compares nothing)."
    )
    free: FreeNumbers = Field(
        description="The first `count` free numbers of the mode: the gaps as runs and, when the "
        "list reaches it, the open tail above the highest taken number."
    )
    head: str = Field(description="What precedes the number on the label, `ASN-GEM-` for example.")
    padding: int
    stale: list[StaleNumber] | None = Field(
        description="The printed numbers not seen for `stale_days` days, and, at once, the ones "
        "whose cell a person resolved as not printed (`reason`): those first, then the oldest "
        "first. Only reliable when `reconciled` is true: `continue` compares nothing, so it "
        "answers `null`; read the list in the `fill_gaps` mode."
    )
    stale_total: int | None = Field(
        description="All stale numbers; `stale` lists the reported ones and the oldest of the "
        "rest. `null` like `stale`."
    )
    stale_days: int = Field(description="The connection's limit in days.")

    @field_serializer("checked_at")
    def _ser_checked_at(self, dt: datetime | None, info: Any) -> str | None:
        return None if dt is None else serialize_datetime_utc(dt, info)


class AsnReading(BaseModel):
    """The answer (HTTP 202) while a long read of Paperless still runs: ask again."""

    state: Literal["reading"] = "reading"


class AsnLastKnown(BaseModel):
    """The numbers of the last complete read of Paperless, for the page while it is down."""

    read_at: datetime = Field(
        description="When that read began (UTC). A read served from the client's 30 second "
        "cache is at most that much older. A request that joined a read that was already running "
        "reports the start of its own call, which is later than the read began by at most the "
        "length of that read. Show it with the numbers: they are not live."
    )
    numbers: AsnNumbers = Field(
        description="The `fill_gaps` answer built from that read. What Paperless held is as it "
        "was at `read_at`; what the hub holds (`counts.printed`, `counts.lost`, the free list) is "
        "read from the database when this is answered, so a number the hub holds by now is not "
        "shown as free."
    )

    @field_serializer("read_at")
    def _ser_read_at(self, dt: datetime, info: Any) -> str:
        return serialize_datetime_utc(dt, info)


class AsnLookupFailedDetail(BaseModel):
    """What ``error_detail`` of a failed numbers read carries."""

    last_known: AsnLastKnown | None = Field(
        description="The last complete `fill_gaps` read of this series, or `null` when there is "
        "none (the hub keeps it in memory only, so a restart, a changed address, token or range "
        "and a deleted series leave none) or when the mode is `continue`."
    )


class AsnLookupFailedBody(BaseModel):
    error_code: Literal["integration_lookup_failed"]
    error_message: str
    error_detail: AsnLookupFailedDetail


class AsnLookupFailed(BaseModel):
    """The 502 of ``GET /asn/numbers`` when Paperless does not answer (fixed text), with what the
    page may show instead: the last known numbers, marked with their time (mockup p4-07b)."""

    detail: AsnLookupFailedBody


class SeriesSummary(BaseModel):
    """What the series picker needs of one series, typed fields only."""

    series_id: UUID
    state: Literal["ready", "reading"] = Field(
        description="`reading` while the read of the series' range still runs: the other fields "
        "are empty, ask again."
    )
    next_free: int | None = Field(description="The lowest free number; `null` when none is left.")
    exhausted: bool | None = Field(
        description="No free number in the range at all; `null` while `reading`."
    )
    continue_exhausted: bool | None = Field(
        description="Nothing is left above the highest number of the range: `continue` has no "
        "number, though `fill_gaps` may still find a gap; `null` while `reading`."
    )
    free_count: int | None = Field(description="How many numbers of the range are free.")
    gaps: int | None = Field(
        description="How many free numbers lie below the highest taken number (`0`: the series "
        "just continues); `null` while `reading`."
    )
    highest: int | None = Field(
        description="The highest number held or assigned in the range; `null` when none is, "
        "and while `reading`."
    )


class ReleaseIn(BaseModel):
    """The body of a release: the person states that the old label is destroyed."""

    model_config = Strict

    confirm_label_destroyed: StrictBool = Field(
        default=False,
        description="Must be `true`: the old label may still exist, and a number printed twice "
        "makes one of its documents unfindable.",
    )


class NumberChange(BaseModel):
    """What mark lost or release did to one number."""

    number: int
    state: Literal["lost", "released"]
    changed: bool = Field(
        description="False when the number already was in that state (the repeat is safe)."
    )
    sheet_code: str | None = Field(
        description="The sheet the label is on (kept when the sheet was purged), so the page "
        "can say where it is without asking again."
    )
    cell: int | None = Field(description="The cell of the label on that sheet.")


# -- the prefix check (Task 29, spec 10.1, 10.5) -------------------------------------------------

PrefixState = Literal["match", "mismatch", "cannot_be_checked"]
MismatchKind = Literal["different", "not_writable"]
PREFIX_INPUT_MAX = 32
"""What the body of a confirmation may carry: the longest prefix of a connection. A longer text is
no prefix and is a validation error (422), not "changed meanwhile"."""


class PrefixCheck(BaseModel):
    """What the badge "Paperless prefix" shows: the prefix of the connection, the one Paperless
    expects and whether a person confirmed an unreadable one."""

    configured: str = Field(description="The prefix of the connection: what the labels carry.")
    expected: str | None = Field(
        description="The prefix Paperless expects, read from its configuration: set in its admin, "
        "or the built-in `ASN` when the environment variable is not named there. `null` when it "
        "cannot be read (the variable is named, the token may not view the configuration, an "
        "older Paperless, or an answer that is no text), and `null` for `mismatch_kind` "
        "`not_writable` (the foreign text is not echoed). Text of another system: show it as "
        "text; it is at most 32 printable ASCII characters."
    )
    state: PrefixState = Field(
        description="`match`, `mismatch` (`mismatch_kind` says which) or `cannot_be_checked` "
        "(`expected` is `null`: the person confirms the prefix by hand)."
    )
    mismatch_kind: MismatchKind | None = Field(
        description="Only for `mismatch`, else `null`. `different`: Paperless uses another "
        "prefix and `expected` names it. `not_writable`: Paperless uses a prefix that Labelyard "
        "can never print (not 1 to 32 visible ASCII characters), `expected` is `null`. The page "
        "writes the sentence for each; the backend sends none. Neither is ever confirmed."
    )
    confirmed: bool = Field(
        description="A confirmation of exactly this prefix at this address is recorded and "
        "counts. Only ever true for `cannot_be_checked`: a `match` and a `mismatch` need or allow "
        "none (a check that sees them deletes the stored confirmation). The ASN job asks for a "
        "confirmation only while the state is `cannot_be_checked`."
    )
    checked_at: datetime = Field(
        description="When Paperless answered (UTC); every call reads Paperless live. A page that "
        "shows the age of the answer keeps `checked_at` and computes the age itself: it does "
        "not poll to refresh it, each call is one request to Paperless."
    )

    @field_serializer("checked_at")
    def _ser_checked_at(self, dt: datetime, info: Any) -> str:
        return serialize_datetime_utc(dt, info)


class PrefixConfirmIn(BaseModel):
    """The body of a confirmation: the prefix the person saw, so that a prefix that changed
    meanwhile is refused instead of confirming another value."""

    model_config = Strict

    prefix: str = Field(
        min_length=1,
        max_length=PREFIX_INPUT_MAX,
        description="The `configured` prefix of the answer the person looked at.",
    )


# -- the preview and the job (Task 28, spec 10.1, 10.2) ---------------------------------------

PREVIEWED_MAX = 1000
"""The most numbers one job names: what a sheet holds and what Paperless is asked about at once."""
JobMode = Literal["new", "use_up"]


class AsnPreviewIn(BaseModel):
    """What a person chose: the series, the sheet, the printer and how many labels.

    ``new`` prepares a fresh sheet of ``sheet_type``: ``count`` labels, or ``complete`` for every
    free cell (the cell of the sheet ID is not one of them). ``use_up`` fills exactly the free
    cells of the started ASN sheet ``sheet_id`` (of ``sheet_type``).
    """

    model_config = Strict

    connection: str = Field(max_length=SLUG_MAX, description="The connection's identifier.")
    series: UUID = Field(description="The series the numbers are taken from.")
    sheet_type: str = Field(max_length=64, description="The sheet type's key.")
    printer_id: str = Field(max_length=100, description="The page printer: its id or its slug.")
    mode: JobMode = Field(description="`new` sheet, or `use_up` a started ASN sheet.")
    sheet_id: UUID | None = Field(default=None, description="The sheet to use up (`use_up` only).")
    count: int | None = Field(
        default=None, ge=1, le=PREVIEWED_MAX, description="How many labels (`new`, not complete)."
    )
    complete: StrictBool = Field(default=False, description="Fill the whole new sheet (`new`).")
    number_mode: Literal["fill_gaps", "continue"] = Field(
        default="fill_gaps", description="Take the gaps first, or continue after the highest."
    )

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.mode == "new":
            if self.sheet_id is not None:
                raise ValueError("sheet_id is for use_up")
            if (self.count is None) == (not self.complete):
                raise ValueError("a new sheet takes either a count or complete, not both")
        else:
            if self.sheet_id is None:
                raise ValueError("use_up names the sheet")
            if self.count is not None or self.complete:
                raise ValueError("use_up fills the free cells of the sheet: no count, not complete")
        return self


class AsnJobIn(AsnPreviewIn):
    """The preview's request and the numbers the person saw.

    ``previewed`` is validated by the job itself, before any request to Paperless, so a bad list
    is the fixed 422 ``asn_previewed_invalid`` and not a validation error of the framework.
    """

    previewed: Any = Field(
        description=(
            "The numbers of the preview, in the order of the cells: integers from 1 to "
            f"4294967295 inside the series' range, no duplicate, at most {PREVIEWED_MAX}. A list "
            "with fewer or more numbers than the cells to fill is `asn_preview_stale`."
        ),
        json_schema_extra={"type": "array", "items": {"type": "integer"}},
    )


class AsnPreview(BaseModel):
    """The numbers a job would take, typed: never a sentence (the client composes the text from
    the runs, ``head`` and ``padding``)."""

    numbers: list[int] = Field(description="The numbers in the order of the cells.")
    count: int = Field(description="How many numbers (and labels).")
    free: FreeNumbers = Field(description="The numbers as runs and an open tail.")
    head: str = Field(description="The start of every label text: instance prefix and marker.")
    padding: int = Field(description="Digits of a written number (zero padded).")
    ends_at: int | None = Field(description="The last number of the list; `null` when empty.")
    highest: int | None = Field(
        description="The highest number held or assigned in the range; `null` when none."
    )


class AsnJobOut(BaseModel):
    """What a started job answers: the page job of the sheet and the numbers it holds."""

    batch_id: UUID
    pages: list[PrintedPage] = Field(description="The page job, its sheet and cells.")
    numbers: list[int] = Field(description="The numbers of the labels, now held as `pending`.")
