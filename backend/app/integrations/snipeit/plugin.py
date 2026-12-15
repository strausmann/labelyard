# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Snipe-IT REST API client — asset lookup by asset_tag.

The client emits domain-level `LabelData` records so downstream consumers
(LabelRenderer, queue submitters) never see Snipe-IT's raw schema. Add new
fields by extending the mapping in `lookup()`, never by leaking the upstream
shape.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Any, TypedDict, cast

from app.integrations.live_config import StoreBoundPlugin, read_json_bounded
from app.schemas.label_data import LabelData
from app.services.errors import (
    MAX_LOOKUP_CANDIDATES,
    AmbiguousLookupError,
    AppLookupNotFoundError,
    LookupCandidate,
    LookupTooBroadError,
)


class _SnipeITAssetResponse(TypedDict, total=False):
    """Subset of Snipe-IT `/api/v1/hardware/bytag/{tag}` response we actually
    read. Strikt-typisiert statt `dict[str, Any]` — beschränkt sich auf die
    Felder die `_payload_to_label` konsumiert. `total=False` weil alle Felder
    außer `id` optional sind (User-Mapping kann Snipe-IT-fields ausblenden).

    Audit #67 / PR #51 Finding: das alte `dict[str, Any]` hat das Hub-mypy-
    strict-Verbot von `Any` in Plugin-Responses verletzt.
    """

    id: int
    asset_tag: str | None
    name: str | None
    serial: str | None


class SnipeITNotFoundError(AppLookupNotFoundError):
    """Raised when no Snipe-IT asset or location matches the given value."""


class SnipeITAmbiguousLocationError(AmbiguousLookupError):
    """Several Snipe-IT locations carry the same code, so none can be picked for the scan."""


class SnipeITLocationSearchTruncatedError(LookupTooBroadError):
    """The location search matched too many rows to read them all, so no answer is certain."""


#: ``loc:<id>`` addresses a location; every other value is an asset (tag or numeric id).
LOCATION_PREFIX = "loc:"
# Identifiers go into URL paths. quote() leaves dots alone and httpx collapses dot-segments, so
# ".." would reach another endpoint: allow letters, digits, "-", "_" and "." (never dots only).
_ASSET_TAG = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,64}")
_DIGITS = re.compile(r"[0-9]{1,20}")
#: Snipe-IT names a location ``<code>`` or ``<code> <dash> <title>``; people type any dash.
_TITLE_SEPARATORS = "-\u2013\u2014"
#: Page size of the code search and the most pages read for one scan (2000 rows). The search is a
#: substring search (``SH-1`` also matches ``SH-10``), so a short code can match many rows.
_LOCATION_PAGE_SIZE = 100
_LOCATION_MAX_ROWS = _LOCATION_PAGE_SIZE * 20
#: Requests one code search may make, whatever the step: a clamped page size cannot multiply them.
_LOCATION_MAX_REQUESTS = 20
#: Time the code search may take; below the lookup deadline (15 s), so a slow search answers
#: "too broad" (422) instead of the service's generic timeout (502).
_LOCATION_SEARCH_BUDGET_S = 10.0
#: A candidate's name as relayed: control, format (bidi, zero-width) and line/paragraph
#: separator characters removed, at most this long.
_CANDIDATE_NAME_MAX = 120
_HIDDEN = frozenset({"Cc", "Cf", "Zl", "Zp"})


def _as_object(response_json: object, what: str) -> dict[str, Any]:
    if not isinstance(response_json, dict):
        raise ValueError(f"Snipe-IT response for {what} is not an object")
    return response_json


class _SearchProgress:
    """How far the code search got: tells a slow first page from a search that ran long."""

    pages_read = 0


def _incomplete(value: str) -> str:
    return f"Snipe-IT answered an incomplete location search for {value!r}"


def _too_many(code: str) -> str:
    return f"The code {code!r} matches too many Snipe-IT locations to read; use a longer code"


def _clean_name(name: str) -> str:
    """A name safe to relay: hidden characters dropped, cut to :data:`_CANDIDATE_NAME_MAX`.

    Dropped are control characters (Cc), format characters (Cf: bidi overrides and isolates,
    zero-width space, joiners, byte order mark) and line and paragraph separators (Zl, Zp).
    The zero-width joiner is a format character too, so it is removed from emoji sequences in a
    name as well; the emoji then show as their separate parts. That is the price of closing
    the display-spoofing gap.
    """
    cleaned = "".join(ch for ch in name if unicodedata.category(ch) not in _HIDDEN).strip()
    if len(cleaned) > _CANDIDATE_NAME_MAX:
        return cleaned[: _CANDIDATE_NAME_MAX - 1].rstrip() + "\u2026"
    return cleaned


def _candidates(hits: list[dict[str, Any]]) -> list[LookupCandidate]:
    """The clashing locations as ``{id, name}``; only what validates (upstream data)."""
    found: list[LookupCandidate] = []
    for hit in hits:
        loc_id, name = hit.get("id"), hit.get("name")
        if isinstance(loc_id, int) and not isinstance(loc_id, bool) and isinstance(name, str):
            cleaned = _clean_name(name)
            if cleaned:  # nothing readable left: still a match (the caller counts it), not listed
                found.append({"id": loc_id, "name": cleaned})
    return found[:MAX_LOOKUP_CANDIDATES]


def _is_error_payload(response_json: object) -> bool:
    """Snipe-IT answers some unknown ids with 200 and ``{"status": "error", ...}``."""
    return isinstance(response_json, dict) and response_json.get("status") == "error"


class SnipeITPlugin(StoreBoundPlugin):
    """Snipe-IT integration plugin.

    Implements the IntegrationPlugin protocol — exposes `name`,
    `display_name`, and an async `lookup` resolving asset_tag → LabelData.
    Configuration (base URL, API key, timeout) is injected so the same
    instance can hit the user's live Snipe-IT from production and a
    respx-mocked endpoint from tests, with no hidden global state.

    A single ``httpx.AsyncClient`` is created at construction time and
    reused for the lifetime of the plugin instance, enabling TCP/TLS
    connection pooling. Call ``aclose()`` on application shutdown to
    release the underlying connection pool gracefully.
    """

    name = "snipeit"
    display_name = "Snipe-IT"

    secret_suffix = "api_key"

    def __init__(self) -> None:
        self._init_live()

    @staticmethod
    def _headers(key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}", "Accept": "application/json"}

    async def lookup(self, asset_tag: str) -> LabelData:
        """Resolve ``loc:<id>`` to a location, anything else to an asset.

        An asset is found by its tag; a purely numeric value that is no tag is tried
        as the numeric asset id (the number in a printed ``/asset/<id>`` link).
        Raises SnipeITNotFoundError when nothing matches.
        """
        self._require_configured()
        if asset_tag.startswith(LOCATION_PREFIX):
            return await self._lookup_location(asset_tag, asset_tag[len(LOCATION_PREFIX) :])
        if not _ASSET_TAG.fullmatch(asset_tag):
            raise SnipeITNotFoundError(f"Asset {asset_tag!r} not found")
        response, base = await self._get(f"/api/v1/hardware/bytag/{asset_tag}", self._headers)

        body = await read_json_bounded(response) if response.status_code == 200 else None
        if response.status_code == 404 or _is_error_payload(body):
            if _DIGITS.fullmatch(asset_tag):
                return await self._lookup_asset_by_id(asset_tag)
            raise SnipeITNotFoundError(f"Asset {asset_tag!r} not found")
        # 401/403/5xx surface as httpx.HTTPStatusError — callers (AppLookupService)
        # decide whether to treat them as configuration errors vs transient failures.
        response.raise_for_status()

        payload = cast(
            _SnipeITAssetResponse,
            _as_object(
                body if body is not None else await read_json_bounded(response), repr(asset_tag)
            ),
        )
        return self._payload_to_label(payload, asset_tag, base)

    async def _lookup_asset_by_id(self, asset_id: str) -> LabelData:
        response, base = await self._get(f"/api/v1/hardware/{asset_id}", self._headers)
        body = await read_json_bounded(response) if response.status_code == 200 else None
        if response.status_code == 404 or _is_error_payload(body):
            raise SnipeITNotFoundError(f"Asset {asset_id!r} not found")
        response.raise_for_status()
        payload = cast(
            _SnipeITAssetResponse,
            _as_object(
                body if body is not None else await read_json_bounded(response), repr(asset_id)
            ),
        )
        return self._payload_to_label(payload, asset_id, base)

    async def _lookup_location(self, value: str, location_id: str) -> LabelData:
        """Resolve ``loc:<id>`` (digits) by id, any other ``loc:<code>`` by location name."""
        if _DIGITS.fullmatch(location_id):
            return await self._lookup_location_by_id(value, location_id)
        # A code goes into the query string, so it keeps the identifier charset; anything else
        # (empty, slashes, spaces, dots only) cannot be a code and is "not found" without a request.
        if not _ASSET_TAG.fullmatch(location_id):
            raise SnipeITNotFoundError(f"Location {value!r} not found")
        return await self._lookup_location_by_code(value, location_id)

    async def _lookup_location_by_code(self, value: str, code: str) -> LabelData:
        """Find the location named ``code`` or ``code - <title>`` (any case, any dash).

        Reads the search result page by page until Snipe-IT's ``total`` is reached, so an exact
        row behind 100 near-misses is found and a duplicate behind them is not missed. When the
        result is too large to read (:data:`_LOCATION_MAX_ROWS` rows) or Snipe-IT's answer is
        inconsistent, it raises instead of guessing.
        """
        progress = _SearchProgress()
        try:
            async with asyncio.timeout(_LOCATION_SEARCH_BUDGET_S) as budget:
                hits, base = await self._search_location_pages(value, code, progress)
        except TimeoutError:
            # Only the budget's own expiry after a page was read means "too many rows"; a slow
            # first page is a slow Snipe-IT, and a TimeoutError of the call itself is not ours.
            if not budget.expired() or progress.pages_read == 0:
                raise
            raise SnipeITLocationSearchTruncatedError(
                f"The search for the code {code!r} took too long; use a longer code"
            ) from None
        if not hits:
            raise SnipeITNotFoundError(f"No Snipe-IT location has the code {code!r}")
        if len(hits) > 1:
            raise SnipeITAmbiguousLocationError(
                f"Several Snipe-IT locations have the code {code!r}",
                candidates=_candidates(hits),
                total=len(hits),
            )
        return self._location_label(hits[0], value, base)

    async def _search_location_pages(
        self, value: str, code: str, progress: _SearchProgress
    ) -> tuple[list[dict[str, Any]], str]:
        """The rows named ``code``, read page by page; and the base URL the requests used."""
        named = re.compile(rf"{re.escape(code)}(?:\s+[{_TITLE_SEPARATORS}]\s+.*)?", re.IGNORECASE)
        hits: list[dict[str, Any]] = []
        base = ""
        step = _LOCATION_PAGE_SIZE  # rows asked per page; Snipe-IT may clamp it (MAX_RESULTS)
        offset = 0
        while offset < _LOCATION_MAX_ROWS and progress.pages_read < _LOCATION_MAX_REQUESTS:
            # ``code`` is safe in a query string: _ASSET_TAG (the gate) allows no ``& = # ? %``.
            response, base = await self._get(
                f"/api/v1/locations?search={code}&limit={step}&offset={offset}", self._headers
            )
            # 401/403/5xx surface as httpx.HTTPStatusError, like every other Snipe-IT lookup.
            response.raise_for_status()
            body = await read_json_bounded(response)
            progress.pages_read += 1
            # A page that cannot be read (error payload, no list of rows) is never "no more rows":
            # the search would look complete while a duplicate sits on the unseen page.
            if _is_error_payload(body):
                raise ValueError(_incomplete(value))
            answer = _as_object(body, repr(value))
            rows = answer.get("rows")
            if not isinstance(rows, list):
                raise ValueError(_incomplete(value))
            for row in rows:
                # A location's name is mandatory in Snipe-IT: a row without one is a broken answer,
                # not a row to skip.
                if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                    raise ValueError(_incomplete(value))
                if named.fullmatch(row["name"].strip()):
                    hits.append(row)
            total = answer.get("total")
            if isinstance(total, int) and not isinstance(total, bool):
                if offset + len(rows) >= total:
                    return hits, base
                if offset == 0 and 0 < len(rows) < step:
                    step = len(rows)  # Snipe-IT clamped the limit: its page size is the step
                if total > min(_LOCATION_MAX_ROWS, _LOCATION_MAX_REQUESTS * step):
                    # Announced up front: more than the hub can read with this step, so do not
                    # read any further.
                    raise SnipeITLocationSearchTruncatedError(_too_many(code))
                if len(rows) < step:
                    # A short page before the announced total: Snipe-IT cut the answer off.
                    raise ValueError(_incomplete(value))
            elif offset == 0 and 0 < len(rows) < step:
                # No total to tell a clamped limit from the end: read on with the clamped step; an
                # empty or short page then ends the search.
                step = len(rows)
            elif len(rows) < step:
                return hits, base
            offset += step
        raise SnipeITLocationSearchTruncatedError(_too_many(code))

    async def _lookup_location_by_id(self, value: str, location_id: str) -> LabelData:
        response, base = await self._get(f"/api/v1/locations/{location_id}", self._headers)
        body = await read_json_bounded(response) if response.status_code == 200 else None
        if response.status_code == 404 or _is_error_payload(body):
            raise SnipeITNotFoundError(f"Location {location_id!r} not found")
        response.raise_for_status()
        payload = _as_object(
            body if body is not None else await read_json_bounded(response), repr(value)
        )
        return self._location_label(payload, value, base)

    @staticmethod
    def _location_label(payload: dict[str, Any], value: str, base: str) -> LabelData:
        loc_id = payload.get("id")
        if loc_id is None:
            raise ValueError(f"Snipe-IT response for {value!r} is missing required field 'id'")
        address = payload.get("address")
        return LabelData(
            title=str(payload.get("name") or f"Location {loc_id}"),
            primary_id=f"{LOCATION_PREFIX}{loc_id}",
            qr_payload=f"{base}/locations/{loc_id}",
            source_app="snipeit",
            secondary=(str(address),) if address else (),
        )

    def _payload_to_label(
        self, payload: _SnipeITAssetResponse, asset_tag: str, base: str | None = None
    ) -> LabelData:
        asset_id = payload.get("id")
        if asset_id is None:
            raise ValueError(f"Snipe-IT response for {asset_tag!r} is missing required field 'id'")
        secondary: list[str] = []
        serial = payload.get("serial")
        if serial:
            secondary.append(f"S/N: {serial}")
        return LabelData(
            title=str(payload.get("name") or asset_tag),
            primary_id=str(payload.get("asset_tag") or asset_tag),
            qr_payload=f"{base if base is not None else self._base_url}/hardware/{asset_id}",
            source_app="snipeit",
            secondary=tuple(secondary),
        )
