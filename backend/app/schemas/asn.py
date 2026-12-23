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
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_serializer

from app.schemas._datetime import serialize_datetime_utc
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

    code: str = Field(description="The sheet's code, for example `L4731REV-0004`.")
    free_cells: int = Field(description="Cells that are not used, reserved or unconfirmed.")
    total_cells: int = Field(description="Cells of the sheet's pinned type version.")
    last_printed_at: datetime | None = Field(
        description="When a label of this sheet last printed; `null` while none has."
    )

    @field_serializer("last_printed_at")
    def _ser_last_printed(self, dt: datetime | None, info: Any) -> str | None:
        return None if dt is None else serialize_datetime_utc(dt, info)
