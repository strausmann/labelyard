# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The errors of the Paperless connection and ASN series API (1.9.0 P4, #151, spec 10.7).

Every error is a code with a fixed status and a fixed text, answered in the hub's error envelope
(``{"detail": {"error_code", "error_message", "error_detail"}}``). The texts never carry a value
the caller sent (an address, a token, a name) and never an answer of Paperless. A detail names the
field that was refused and, for an overlap, the series the range runs into (what the hub stored:
its id, name and range), so that the form can say which one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from fastapi import HTTPException

from app.services.errors import (
    HUB_STOPPING_CODE,
    HUB_STOPPING_MESSAGE,
    HUB_STOPPING_RETRY_AFTER_S,
    IntegrationNotConfiguredError,
)

#: Seconds a client waits before it asks again: the ``Retry-After`` of every HTTP 202 ``reading``
#: answer and of 409 ``asn_busy``, so that a page does not hard-code a polling interval.
RETRY_AFTER_S: Final = 5

#: The codes whose answer carries a ``Retry-After`` and how many seconds it names: a busy hub and a
#: read that still runs (a moment), the stop (a restart, ``HUB_STOPPING_RETRY_AFTER_S``).
RETRY_AFTER_BY_CODE: Final[dict[str, int]] = {
    "asn_busy": RETRY_AFTER_S,
    "asn_reading": RETRY_AFTER_S,
    HUB_STOPPING_CODE: HUB_STOPPING_RETRY_AFTER_S,
}

#: ``code -> (HTTP status, fixed message)``. The one table: the routes, the OpenAPI text and the
#: tests read it, so a code cannot exist without a text.
ERRORS: Final[dict[str, tuple[int, str]]] = {
    "asn_busy": (
        409,
        "The hub is reading other number ranges right now; ask again in a moment.",
    ),
    "asn_count_above_room": (
        422,
        "The sheet takes fewer labels than asked for: ask for fewer labels or choose a sheet "
        "type with more cells.",
    ),
    "asn_invalid_value": (422, "A value of the request is not allowed."),
    "asn_label_qr_too_small": (
        422,
        "The label text is too long for a QR code that the cell can hold at a size a scanner "
        "reads: use a shorter prefix or a shorter marker, or choose a sheet type with larger "
        "cells.",
    ),
    "asn_label_text_too_long": (
        422,
        "The label text is too long to be set in full in the cell: use a shorter prefix or a "
        "shorter marker, or choose a sheet type with larger cells.",
    ),
    "asn_marker_has_digits": (
        422,
        "A marker holds letters only: Paperless reads every digit after the prefix as part of "
        "the number.",
    ),
    "asn_marker_invalid": (422, "A marker is up to eight letters, A to Z."),
    "asn_number_not_found": (404, "Number not found."),
    "asn_number_state_conflict": (
        409,
        "The number is in a state that does not allow this: a running job still holds it, "
        "Paperless has it, or it was settled the other way.",
    ),
    "asn_number_taken": (
        409,
        "A number of this page is held or assigned now: nothing was reserved.",
    ),
    "asn_prefix_changed": (
        409,
        "The prefix or the address of the connection changed meanwhile; check it again.",
    ),
    "asn_prefix_mismatch": (
        422,
        "The prefix of the connection is not the one Paperless expects: change it in the "
        "settings; it cannot be confirmed.",
    ),
    "asn_prefix_unconfirmed": (
        409,
        "Paperless does not tell its barcode prefix: confirm that the prefix of the connection "
        "matches it before the first ASN job.",
    ),
    "asn_preview_stale": (
        409,
        "The preview is out of date: a number is taken, or the cells of the sheet changed since "
        "it was made. Look at the new list and print again.",
    ),
    "asn_previewed_invalid": (422, "The list of numbers is not valid: ask for a new preview."),
    "asn_reading": (
        409,
        "The hub is still reading the numbers of this series from Paperless; ask again in a "
        "moment.",
    ),
    "asn_release_needs_confirmation": (
        422,
        "Confirm that the old label is destroyed before the number is released.",
    ),
    "asn_series_changed": (
        409,
        "The connection or the series of these labels was changed or removed after they were "
        "made, so the same labels cannot be printed again: print a new page.",
    ),
    "asn_series_exhausted": (
        422,
        "This series has no free number left that this way of numbering can use: widen the "
        "range of the series or use another series; when continuing after the highest number and "
        "gaps are left below it, fill the gaps instead.",
    ),
    "asn_series_in_use": (
        422,
        "The series has numbers that are not released and cannot be deleted.",
    ),
    "asn_series_limit": (422, "The connection has the most series it can hold."),
    "asn_series_not_found": (404, "Series not found."),
    "asn_series_overlap": (422, "The range overlaps another series of the connection."),
    "asn_series_padding_invalid": (422, "The padding is between 3 and 10 digits."),
    "asn_series_range_excludes_reservations": (
        422,
        "The new range leaves a reservation of the series outside it.",
    ),
    "asn_series_range_invalid": (
        422,
        "A range runs from 1 to 4294967295 and its start is not above its end.",
    ),
    "asn_series_short": (
        422,
        "This series has fewer free numbers left than this job needs: ask for fewer labels, "
        "choose a sheet with fewer free cells, or widen the range of the series.",
    ),
    "asn_sheet_full": (
        409,
        "This sheet has no free cell left: choose another sheet or prepare a new one. If you "
        "sent the request twice, the first one is printing.",
    ),
    "asn_sheet_not_usable": (
        409,
        "This sheet cannot take ASN labels: it must be an active ASN sheet of the chosen type. "
        "Choose another sheet.",
    ),
    "asn_too_many_documents": (
        422,
        "Paperless holds more numbered documents in this range than the hub reads.",
    ),
    "asn_write_conflict": (409, "Another change got there first; try again."),
    # The stop of the hub: the queue refuses every print from the signal on (``HubStoppingError``).
    # It is the sheet and ASN routes' own answer in their envelope, with ``Retry-After``.
    HUB_STOPPING_CODE: (503, HUB_STOPPING_MESSAGE),
    # A connection without address or token. Asking again cannot help: no ``Retry-After``.
    "integration_not_configured": (503, "Paperless is not configured."),
    "integration_lookup_failed": (502, "Paperless did not answer."),
    "paperless_connection_default_in_settings": (
        422,
        "The default connection is changed in the settings.",
    ),
    "paperless_connection_address_in_use": (
        422,
        "Another connection already points to this address: every connection must be a "
        "different Paperless.",
    ),
    "paperless_connection_exists": (409, "A connection with this identifier exists."),
    "paperless_connection_in_use": (
        422,
        "The connection has series or reservations, or it is the default connection, and "
        "cannot be removed.",
    ),
    "paperless_connection_limit": (422, "The hub holds the most connections it can."),
    "paperless_connection_not_found": (404, "Connection not found."),
    "paperless_connection_slug_immutable": (
        422,
        "The identifier of a connection cannot be changed.",
    ),
    "paperless_connection_slug_reserved": (
        422,
        "The identifier default is reserved for the connection of the settings.",
    ),
    "paperless_token_required": (
        422,
        "The address changed: enter the token again so that it is only sent to the new address.",
    ),
}


class AsnApiError(Exception):
    """A refusal of the connection or series API: a known ``code``, a field name and, where the
    form needs it to build its sentence, structured ``extra`` fields.

    ``extra`` holds only what the hub itself stored (the series an overlap runs into: its id, its
    name and its range), never a value the caller sent.
    """

    def __init__(
        self, code: str, *, field: str | None = None, extra: Mapping[str, Any] | None = None
    ) -> None:
        if code not in ERRORS:
            raise ValueError(f"unknown ASN error code {code!r}")
        self.code = code
        self.field = field
        self.extra: dict[str, Any] = dict(extra or {})
        self.status, self.message = ERRORS[code]
        super().__init__(self.message)

    def to_http(self) -> HTTPException:
        fields: dict[str, Any] = {"field": self.field} if self.field is not None else {}
        detail = {**fields, **self.extra} or None
        return HTTPException(
            status_code=self.status,
            detail={
                "error_code": self.code,
                "error_message": self.message,
                "error_detail": detail,
            },
            headers=self.headers(),
        )

    def headers(self) -> dict[str, str] | None:
        """The ``Retry-After`` of the codes that ask the client to come back, else ``None``."""
        seconds = RETRY_AFTER_BY_CODE.get(self.code)
        return None if seconds is None else {"Retry-After": str(seconds)}


class AsnNotConfiguredError(AsnApiError, IntegrationNotConfiguredError):
    """A connection of the ASN API without address or token: answered in this API's envelope, and
    still an ``IntegrationNotConfiguredError`` for the code that catches that."""

    def __init__(self) -> None:
        super().__init__("integration_not_configured")


class SeriesInvalidError(AsnApiError):
    """:func:`app.asn.series.validate_series` refused a candidate series (``code`` says why)."""


def documented(
    *codes: str, notes: Mapping[str, str] | None = None
) -> dict[int | str, dict[str, Any]]:
    """The refusals of a route for its OpenAPI entry: one response per status, the fixed text of
    each of its codes (and the note that says what ``error_detail`` carries, where there is one)."""
    grouped: dict[int, list[str]] = {}
    for code in codes:
        note = f" {notes[code]}" if notes and code in notes else ""
        grouped.setdefault(ERRORS[code][0], []).append(f"`{code}`: {ERRORS[code][1]}{note}")
    return {status: {"description": " ".join(texts)} for status, texts in grouped.items()}
