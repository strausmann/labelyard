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
import json
import math
import re
import time
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, TypedDict, cast
from urllib.parse import quote, unquote, urlsplit

from app.images.errors import ImageRefused
from app.images.fetch import check_path
from app.images.source import ImageSource, ImageTarget, UpstreamImage, make_base_key
from app.integrations.base import LocationAssets, SearchHits
from app.integrations.details import RawField, build_fields
from app.integrations.links import check_web_url
from app.integrations.live_config import StoreBoundPlugin, read_json_bounded
from app.schemas.label_data import LabelData
from app.schemas.lookup import Fact, ItemDetails, LookupHit
from app.services.errors import (
    MAX_LOOKUP_CANDIDATES,
    AmbiguousLookupError,
    AppLookupNotFoundError,
    LookupCandidate,
    LookupRefusedError,
    LookupTooBroadError,
)
from app.settings_store.registry import person_switch_key_of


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


class SnipeITInvalidLocationCodeError(LookupRefusedError):
    """The text cannot be a location code, so nothing was asked of Snipe-IT (HTTP 422).

    Distinct from "not found": that answer comes only from a search that was made.
    """

    status = 422
    code = "location_code_invalid"
    message = "This is not a valid location code."


#: ``loc:<id>`` addresses a location; every other value is an asset (tag or numeric id).
LOCATION_PREFIX = "loc:"
#: ``id:<number>``: an asset by its database id. A bare number may also be another asset's tag; a
#: tag the hub takes holds no colon, so this form can name nothing else.
ASSET_ID_PREFIX = "id:"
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
#: Characters of each text taken from Snipe-IT for a search hit (a name, a model, a status).
#: The lookup service cuts hits to the label caps again; this bounds what the plugin builds.
TEXT_MAX: Final = 200
#: ``/hardware/<id>`` and ``/locations/<id>`` under the web address: the links a label carries.
_LABEL_LINK = re.compile(r"/(hardware|locations)/([0-9]{1,20})/?")
_CODE_SEPARATOR = re.compile(rf"\s+[{_TITLE_SEPARATORS}]\s+")
#: With the person switch off (ADR 0080) a search may only match fields that cannot hold a
#: person: the catalogue and place fields of an asset (Snipe-IT's field ``filter``, never its
#: global search, which also matches the assignee) and a location's name and address. Never
#: notes, custom fields, order number, ``assigned_to`` or ``created_by``. The keys were
#: confirmed against Snipe-IT v8.8.7 (verified on that version only, see the docs).
_PRIVATE_ASSET_KEYS = (
    "asset_tag",
    "name",
    "serial",
    "model",
    "model_number",
    "manufacturer",
    "category",
    "status_label",
    "location",
    "rtd_location",
    "company",
    "supplier",
)
#: Of those keys, the ones whose row value is an object with a ``name``.
_PRIVATE_ASSET_NAMED = frozenset(_PRIVATE_ASSET_KEYS[3:]) - {"model_number"}
_PRIVATE_LOCATION_FIELDS = ("name", "address", "address2", "city", "state", "zip", "country")
#: Most rows of one kind such a search reads (two pages); beyond them the answer is ``truncated``.
_PRIVATE_LOCATION_ROWS = 200
_PRIVATE_ASSET_ROWS = 200
#: How long the bounded read of one text is kept, so the pages of one search cost one read.
_PRIVATE_TTL_SECONDS = 30.0
#: Most reads one kind may take (Snipe-IT may clamp a page below the size asked).
_PRIVATE_READS = 8
_PRIVATE_CACHE_MAX = 16
#: Snipe-IT reads these leading markers of a filter value as an operator (negation, exact match).
_VALUE_OPERATORS = ("is_not:", "not:", "is:", "!")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_AMOUNT = re.compile(r"[0-9][0-9.,']*")


def _as_object(response_json: object, what: str) -> dict[str, Any]:
    if not isinstance(response_json, dict):
        raise ValueError(f"Snipe-IT response for {what} is not an object")
    return response_json


def _obj(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: object, limit: int = TEXT_MAX) -> str | None:
    """Text from Snipe-IT: hidden characters dropped, trimmed, cut to ``limit``; else ``None``."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(ch for ch in value if unicodedata.category(ch) not in _HIDDEN).strip()
    return cleaned[:limit] if cleaned else None


def _int_id(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _origin(url: str) -> tuple[str, str, int | None] | None:
    """Scheme, host and port of an http(s) address without user info, else ``None``."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return None
    return parts.scheme, host.casefold(), port or (443 if parts.scheme == "https" else 80)


def _under(url: str, root: str) -> str | None:
    """The path of ``url`` below ``root`` (same scheme, host and port), or ``None``."""
    if not root or _origin(url) != _origin(root):
        return None
    prefix = urlsplit(root).path.rstrip("/")
    path = urlsplit(url).path
    return path[len(prefix) :] if path.startswith(f"{prefix}/") else None


def _image_path(value: object, roots: Sequence[str]) -> str | None:
    """A picture address as a path below the configured base address, or ``None``.

    Snipe-IT writes the ``image`` field as an absolute address built from its own public
    address. It is accepted when it lies under one of ``roots`` (the configured base address or
    the web address); only its path is kept, to be joined to the base address again. A relative
    path, an address on another host, a scheme-relative one, a path the image proxy refuses (dot
    segments, backslashes, spaces, control characters), and an empty or non-text value give none.
    """
    if not isinstance(value, str) or not value or value != value.strip():
        return None
    if "\\" in value or any(ord(ch) < 32 for ch in value) or value.startswith("//"):
        return None
    path = next((p for root in roots if (p := _under(value, root)) is not None), None)
    if not path or not path.startswith("/"):
        return None
    if {".", ".."} & set(unquote(unquote(path)).split("/")):
        return None
    try:
        return check_path(path)  # the image proxy's own rule: a hit never promises a refused path
    except ImageRefused:
        return None


def _date(value: object) -> str | None:
    """An ISO date (``YYYY-MM-DD``) from Snipe-IT's ``{date|datetime, formatted}`` or a string.

    The client formats it in the viewer's locale; Snipe-IT's own ``formatted`` text is not used.
    """
    raw = value.get("date") or value.get("datetime") if isinstance(value, Mapping) else value
    if not isinstance(raw, str):
        return None
    found = _ISO_DATE.match(raw.strip())
    return found[0] if found else None


def _money(value: object) -> str | None:
    """An amount as a plain decimal (``1234.50``) from Snipe-IT's formatted cost, else ``None``.

    Snipe-IT formats the cost with the separators of its own settings (``1,234.50`` or
    ``1.234,50``). The last separator followed by one or two digits is the decimal mark; a group
    of three digits after it is a thousands group.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _AMOUNT.fullmatch(text):
        return None
    mark = max(text.rfind("."), text.rfind(","))
    whole, fraction = (text, "") if mark < 0 else (text[:mark], text[mark + 1 :])
    if fraction and not (len(fraction) in (1, 2) and fraction.isdigit()):
        whole, fraction = text, ""
    digits = "".join(ch for ch in whole if ch.isdigit())
    return f"{digits}.{fraction}" if fraction else digits


def _fold(text: str) -> str:
    """``text`` without accents and case, for comparing what a person typed with Snipe-IT's text."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _folded(value: object) -> str:
    return _fold(value) if isinstance(value, str) else ""


def _neutral(text: str) -> str:
    """``text`` without a leading Snipe-IT value operator (``!``, ``not:``, ``is:``, ``is_not:``).

    Snipe-IT reads such a prefix in a filter or search value as negation or exact match, so
    typed text must never start with one. The hub's own literal check keeps the original text.
    """
    out = text.strip()
    while True:
        lowered = out.casefold()
        marker = next((m for m in _VALUE_OPERATORS if lowered.startswith(m)), None)
        if marker is None:
            return out
        out = out[len(marker) :].lstrip()


def _asset_names(row: object, needle: str) -> bool:
    """The folded ``needle`` is literally in a catalogue or place field of the asset.

    No field that holds a person is read. Snipe-IT treats ``%`` and ``_`` as wildcards and may
    answer more rows than the text names; this check keeps only the literal matches.
    """
    data = _obj(row)
    for key in _PRIVATE_ASSET_KEYS:
        value = data.get(key)
        text = _folded(_obj(value).get("name") if key in _PRIVATE_ASSET_NAMED else value)
        if needle in text:
            return True
    return False


def _location_names(row: object, needle: str) -> bool:
    """The folded ``needle`` (as one phrase) is in one field of the location that holds no person.

    Snipe-IT's location search may match more (its own relations); a row it returned for any
    other reason is left out (fail closed, ADR 0080).
    """
    data = _obj(row)
    texts = [_folded(data.get(k)) for k in _PRIVATE_LOCATION_FIELDS]
    texts.append(_folded(_obj(data.get("parent")).get("name")))
    return any(needle in text for text in texts)


def _person_name(value: object) -> str | None:
    """The display name of a Snipe-IT person object (read only while the switch is on)."""
    data = _obj(value)
    first, last = _text(data.get("first_name")), _text(data.get("last_name"))
    return _text(data.get("name")) or _text(" ".join(p for p in (first, last) if p))


def _named(value: object) -> str | None:
    return _text(_obj(value).get("name"))


def _address(data: Mapping[str, Any]) -> str | None:
    town = " ".join(t for t in (_text(data.get("zip")), _text(data.get("city"))) if t)
    parts = (_text(data.get("address")), _text(data.get("address2")), town or None)
    rest = (_text(data.get("state")), _text(data.get("country")))
    joined = ", ".join(p for p in (*parts, *rest) if p)
    return joined[:TEXT_MAX] or None


def _asset_count(data: Mapping[str, Any]) -> int | None:
    return next(
        (
            c
            for k in ("assets_count", "assigned_assets_count")
            if (c := _int_id(data.get(k))) is not None
        ),
        None,
    )


def _location_code(name: str) -> str | None:
    """The code of a location named ``<code>`` or ``<code> <dash> <title>``."""
    code = _CODE_SEPARATOR.split(name, maxsplit=1)[0].strip()
    return code if _ASSET_TAG.fullmatch(code) else None


#: Most child locations and most assets one location listing reads (Task 10); beyond them the
#: answer is ``truncated``. Assets are requested 200 rows at a time (five reads cover the bound).
#: If Snipe-IT clamps a page lower (``MAX_RESULTS``), the reader advances by the rows that came
#: back, so the bound is reached later and the answer says ``truncated``; nothing is skipped.
_CHILD_ROWS = 200
_ASSET_ROWS = 1000
_ASSET_STEP = 200
#: Asset reads of the whole request (the location and its children together). A child whose row
#: says it holds no assets is not read; when the budget ends with readable children left, the
#: answer is ``truncated``, never a timeout.
_ASSET_READS = 24


@dataclass(frozen=True)
class ResolvedLocation:
    """A location found by code or id: its id, the row Snipe-IT answered, the base address."""

    id: int
    row: Mapping[str, Any]
    base: str


class _ReadBudget:
    """Reads left for one request; shared by every :meth:`SnipeITPlugin._read_bounded` of it."""

    def __init__(self, left: int) -> None:
        self.left = left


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


def _asset_id_of(identifier: str) -> str | None:
    """The number of ``id:<number>``, or ``None`` for any other form."""
    number = identifier.removeprefix(ASSET_ID_PREFIX)
    return number if number != identifier and _DIGITS.fullmatch(number) else None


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

    #: The facts that name a person (ADR 0080): masked unless ``show_person_names`` is on.
    person_fact_keys: frozenset[str] = frozenset({"assigned_to"})

    def __init__(self) -> None:
        self._init_live()
        #: needle -> (read at, location hits, asset hits, truncated); the switch-off search only.
        self._private_cache: dict[str, tuple[float, list[LookupHit], list[LookupHit], bool]] = {}
        #: the (address, token) the cache was read over; a change empties the cache.
        self._private_scope: tuple[str, str, str] | None = None
        #: bumped whenever the connection changes; a read keeps the one it started under.
        self._generation = 0

    def _show_person(self) -> bool:
        """Whether an admin turned on the person names (``show_person_names``, ADR 0080)."""
        store = self._store
        return store is not None and store.get(person_switch_key_of(self.name)) is True

    @staticmethod
    def _headers(key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}", "Accept": "application/json"}

    async def lookup(self, asset_tag: str) -> LabelData:
        """Resolve ``loc:<id>`` to a location, anything else to an asset.

        ``id:<number>`` is the asset with that id. Otherwise an asset is found by its tag; a
        purely numeric value that is no tag is tried as the numeric asset id (the number in a
        printed ``/asset/<id>`` link).
        Raises SnipeITNotFoundError when nothing matches.
        """
        self._require_configured()
        if asset_tag.startswith(LOCATION_PREFIX):
            return await self._lookup_location(asset_tag, asset_tag[len(LOCATION_PREFIX) :])
        payload, base = await self._read_asset(asset_tag)
        plain = asset_tag.removeprefix(ASSET_ID_PREFIX)
        return self._payload_to_label(cast(_SnipeITAssetResponse, payload), plain, base)

    async def _read_asset(self, asset_tag: str) -> tuple[dict[str, Any], str]:
        """The asset's payload and the base address the request used; not found raises."""
        if (asset_id := _asset_id_of(asset_tag)) is not None:
            return await self._read_asset_by_id(asset_id)
        if not _ASSET_TAG.fullmatch(asset_tag):
            raise SnipeITNotFoundError(f"Asset {asset_tag!r} not found")
        response, base = await self._get(f"/api/v1/hardware/bytag/{asset_tag}", self._headers)

        body = await read_json_bounded(response) if response.status_code == 200 else None
        if response.status_code == 404 or _is_error_payload(body):
            if _DIGITS.fullmatch(asset_tag):
                return await self._read_asset_by_id(asset_tag)
            raise SnipeITNotFoundError(f"Asset {asset_tag!r} not found")
        # 401/403/5xx surface as httpx.HTTPStatusError — callers (AppLookupService)
        # decide whether to treat them as configuration errors vs transient failures.
        response.raise_for_status()

        payload = _as_object(
            body if body is not None else await read_json_bounded(response), repr(asset_tag)
        )
        return payload, base

    async def _read_asset_by_id(self, asset_id: str) -> tuple[dict[str, Any], str]:
        response, base = await self._get(f"/api/v1/hardware/{asset_id}", self._headers)
        body = await read_json_bounded(response) if response.status_code == 200 else None
        if response.status_code == 404 or _is_error_payload(body):
            raise SnipeITNotFoundError(f"Asset {asset_id!r} not found")
        response.raise_for_status()
        payload = _as_object(
            body if body is not None else await read_json_bounded(response), repr(asset_id)
        )
        return payload, base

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
        resolved = await self.resolve_location(code)
        return self._location_label(dict(resolved.row), value, resolved.base)

    async def resolve_location(self, code_or_id: str) -> ResolvedLocation:
        """The one accessor of a location by code or numeric id (label lookup and asset list).

        A code is searched once (:meth:`_find_location_by_code`: paging and duplicate
        detection); digits are read by id. A value that is neither is "not found" without a
        request.
        """
        value = code_or_id.removeprefix(LOCATION_PREFIX)
        if _DIGITS.fullmatch(value):
            row, base = await self._read_location_by_id(code_or_id, value)
        elif _ASSET_TAG.fullmatch(value):
            row, base = await self._find_location_by_code(code_or_id, value)
        else:
            raise SnipeITInvalidLocationCodeError("Not a location code")
        loc_id = _int_id(row.get("id"))
        if loc_id is None:
            raise ValueError("Snipe-IT answered a location without a usable id")
        return ResolvedLocation(id=loc_id, row=row, base=base)

    async def _find_location_by_code(self, value: str, code: str) -> tuple[dict[str, Any], str]:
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
        return hits[0], base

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
        payload, base = await self._read_location_by_id(value, location_id)
        return self._location_label(payload, value, base)

    async def _read_location_by_id(
        self, value: str, location_id: str
    ) -> tuple[dict[str, Any], str]:
        response, base = await self._get(f"/api/v1/locations/{location_id}", self._headers)
        body = await read_json_bounded(response) if response.status_code == 200 else None
        if response.status_code == 404 or _is_error_payload(body):
            raise SnipeITNotFoundError(f"Location {location_id!r} not found")
        response.raise_for_status()
        payload = _as_object(
            body if body is not None else await read_json_bounded(response), repr(value)
        )
        return payload, base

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

    # -- identifiers --------------------------------------------------------------------

    def _web_base(self) -> str:
        """The web address people open (``integrations.snipeit.web_url``), or ``""``."""
        store = self._store
        return check_web_url(str(store.get(self._key("web_url")) or "")) if store else ""

    def canonical_id(self, identifier: str) -> str | None:
        """The form a hit's ``id`` takes (no network): an asset's tag, ``id:<id>``, ``loc:<id>``.

        A location keeps its prefix, so ``12`` (an asset) and ``loc:12`` (a location) never
        collide. A label link under the web address names its item: ``/hardware/<id>`` the asset
        with that id (``id:<id>``, never another asset with that number as its tag) and
        ``/locations/<id>`` the location.
        """
        text = identifier.strip()
        if text.startswith(LOCATION_PREFIX):
            rest = text[len(LOCATION_PREFIX) :]
            return f"{LOCATION_PREFIX}{rest}" if _ASSET_TAG.fullmatch(rest) else None
        if _ASSET_TAG.fullmatch(text) or _asset_id_of(text) is not None:
            return text
        return self._link_id(text)

    def _link_id(self, text: str) -> str | None:
        web = self._web_base()
        if not web or "?" in text or "#" in text:
            return None
        remainder = _under(text, web)
        found = _LABEL_LINK.fullmatch(remainder) if remainder else None
        if found is None:
            return None
        prefix = ASSET_ID_PREFIX if found[1] == "hardware" else LOCATION_PREFIX
        return f"{prefix}{found[2]}"

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    def could_be_a_word(self, identifier: str) -> bool:
        """A tag-shaped text (``AT-0012``, ``laptop``) may be a word; digits, prefixes, links not.

        Digits and ``id:<id>`` name an asset by its id, ``loc:<id>`` a location and a link its
        item: none of them is an ordinary word.
        """
        text = identifier.strip()
        return (
            _DIGITS.fullmatch(text) is None
            and not text.startswith((LOCATION_PREFIX, ASSET_ID_PREFIX))
            and self.canonical_id(text) == text
        )

    # -- images -------------------------------------------------------------------------

    def image_target(self) -> ImageTarget | None:
        """Where and how the image service fetches: the configured address and the read token.

        The cache key follows the address and a credential id kept beside the sealed token (a
        new random one on every save); the token itself is never part of it.
        """
        if not self.is_configured() or self._store is None:
            return None
        base, headers = self._base_url, self._headers(self._api_key)
        identity = f"integrations.snipeit.api_key#{self._store.credential_id(self._key('api_key'))}"
        return ImageTarget(
            base_url=base,
            base_key=make_base_key(base, identity),
            auth_headers=lambda: headers,
        )

    async def image(self, identifier: str) -> ImageSource | None:
        """The item's picture as a path below the base address, or ``None``.

        Snipe-IT writes ``image`` as an absolute address built from its own public address; it is
        accepted under the base address or the web address, and only its path is kept.
        """
        self._require_configured()
        try:
            payload, base = await self._read_item(identifier)
        except LookupRefusedError:  # an ambiguous or too broad ``loc:<code>``: no picture
            return None
        path = _image_path(payload.get("image"), (base, self._web_base()))
        return UpstreamImage(path) if path else None

    async def _read_item(self, identifier: str) -> tuple[dict[str, Any], str]:
        """The payload of an asset, or of the location ``loc:<id or code>``."""
        if not identifier.startswith(LOCATION_PREFIX):
            return await self._read_asset(identifier)
        location = identifier[len(LOCATION_PREFIX) :]
        if _DIGITS.fullmatch(location):
            return await self._read_location_by_id(identifier, location)
        if not _ASSET_TAG.fullmatch(location):
            raise SnipeITNotFoundError(f"Location {identifier!r} not found")
        return await self._find_location_by_code(identifier, location)

    # -- details ------------------------------------------------------------------------

    async def details(self, identifier: str) -> ItemDetails:
        """The fixed fields of an asset or a location (spec 6.1), people masked by default.

        The assignee is a person (milestone decision D10, ADR 0080): with the switch off the row
        keeps its key and loses its value, and its name is never read from the payload.
        """
        self._require_configured()
        payload, base = await self._read_item(identifier)
        show_person = self._show_person()
        if identifier.startswith(LOCATION_PREFIX):
            title = _text(payload.get("name")) or f"Location {_int_id(payload.get('id'))}"
            rows, kind = self._location_rows(payload), "location"
        else:
            tag = _text(payload.get("asset_tag"), 64)
            title = _text(payload.get("name")) or tag or identifier.removeprefix(ASSET_ID_PREFIX)
            rows, kind = self._asset_rows(payload, show_person=show_person), "asset"
        facts, restricted = build_fields(rows, show_person=show_person)
        return ItemDetails(
            title=title,
            kind=kind,
            fields=facts,
            image=_image_path(payload.get("image"), (base, self._web_base())) is not None,
            restricted=restricted,
        )

    @staticmethod
    def _asset_rows(data: Mapping[str, Any], *, show_person: bool) -> list[RawField]:
        assignee = _obj(data.get("assigned_to"))
        # The name is read only inside the branch where the switch is on; with it off only the
        # existence of an assignee is known, so the masked row can say that there is one.
        person = _person_name(assignee) if show_person else ("hidden" if assignee else None)
        # The day the assignee got the asset (`last_checkout`, a `{datetime, formatted}` object in
        # Snipe-IT's asset answer) belongs to the person: read only with the switch on and an
        # assignee (Snipe-IT keeps the value after a check-in), a plain fact so that it is absent,
        # not masked, when the switch is off.  The day is Snipe-IT's own formatted value, in the
        # time zone of the Snipe-IT server (its first ten characters), shown unshifted: the day
        # Snipe-IT's own page shows, not necessarily the viewer's local day near midnight.
        checked_out = _date(data.get("last_checkout")) if show_person and assignee else None
        return [
            RawField("tag", "Asset tag", _text(data.get("asset_tag"), 64), "text"),
            RawField("name", "Name", _text(data.get("name")), "text"),
            RawField("model", "Model", _named(data.get("model")), "text"),
            RawField("manufacturer", "Manufacturer", _named(data.get("manufacturer")), "text"),
            RawField("serial", "Serial", _text(data.get("serial")), "text"),
            RawField("category", "Category", _named(data.get("category")), "text"),
            RawField("status", "Status", _named(data.get("status_label")), "badge"),
            RawField("assigned_to", "Assigned to", person, "text", person=True),
            RawField("checked_out", "Checked out", checked_out, "date"),
            RawField("location", "Location", _named(data.get("location")), "text"),
            RawField(
                "default_location", "Default location", _named(data.get("rtd_location")), "text"
            ),
            RawField("company", "Company", _named(data.get("company")), "text"),
            RawField("supplier", "Supplier", _named(data.get("supplier")), "text"),
            RawField("purchase_date", "Purchase date", _date(data.get("purchase_date")), "date"),
            # Snipe-IT's asset answer has no currency (a location has one): a plain amount.
            RawField("purchase_cost", "Purchase cost", _money(data.get("purchase_cost")), "money"),
            RawField("last_audit", "Last audit", _date(data.get("last_audit_date")), "date"),
            RawField("next_audit", "Next audit", _date(data.get("next_audit_date")), "date"),
        ]

    @staticmethod
    def _location_rows(data: Mapping[str, Any]) -> list[RawField]:
        name = _text(data.get("name"))
        count = _asset_count(data)
        return [
            RawField("name", "Name", name, "text"),
            RawField("code", "Code", _location_code(name) if name else None, "text"),
            RawField("parent", "Parent", _named(data.get("parent")), "text"),
            RawField("address", "Address", _address(data), "text"),
            RawField("asset_count", "Assets", None if count is None else str(count), "quantity"),
        ]

    # -- the assets at a location ------------------------------------------------------

    async def location_assets(
        self, code_or_id: str, *, offset: int, limit: int, include_sublocations: bool
    ) -> LocationAssets:
        """The location, its child locations and a slice of its assets (Task 10, #236).

        The children are the locations whose names start with ``<code>-`` (spec 8), found by a
        bounded search (:data:`_CHILD_ROWS`). Assets are read per location up to
        :data:`_ASSET_ROWS` in all; the child's assets show the child code as their location.
        The hits carry no person field (:func:`_asset_hit` reads none), whatever the switch says.
        """
        self._require_configured()
        resolved = await self.resolve_location(code_or_id)
        web = self._web_base()
        location = self._location_hit(resolved.row, resolved.base, web)
        if location is None:  # resolve_location checked the id
            raise ValueError("Snipe-IT answered a location without a usable id")
        code = _location_code(_text(resolved.row.get("name"), 200) or "")
        children: list[tuple[LookupHit, str | None, int | None]] = []
        truncated = False
        if code is not None:
            prefix = f"{code}-".casefold()
            rows, base, cut = await self._read_bounded(
                "locations", f"search={quote(code + '-', safe='')}&", _CHILD_ROWS
            )
            truncated = cut
            for row in rows:
                name = _text(_obj(row).get("name"), 200)
                hit = self._location_hit(row, base, web)
                if hit is not None and name and name.strip().casefold().startswith(prefix):
                    children.append(
                        (hit, _location_code(name), _int_id(_obj(row).get("assets_count")))
                    )
        assets: list[LookupHit] = []
        targets: list[tuple[int, str | None]] = [(resolved.id, None)]
        if include_sublocations:
            # A child whose row counts no assets is listed but never read.
            targets += [
                (int(h.id.removeprefix(LOCATION_PREFIX)), c) for h, c, n in children if n != 0
            ]
        budget = _ReadBudget(_ASSET_READS)
        for loc_id, child_code in targets:
            room = _ASSET_ROWS - len(assets)
            if room <= 0 or budget.left <= 0:
                truncated = True  # a location that may hold assets is left unread
                break
            rows, base, cut = await self._read_bounded(
                "hardware",
                f"location_id={loc_id}&",
                room,
                order="&sort=updated_at&order=desc",
                step=_ASSET_STEP,
                budget=budget,
            )
            truncated = truncated or cut
            roots = (base, web)
            for row in rows:
                hit = _asset_hit(row, base, roots)
                if hit is not None:
                    assets.append(
                        hit
                        if child_code is None
                        else hit.model_copy(update={"location": child_code})
                    )
        return LocationAssets(
            location=location,
            sublocations=[h for h, _, _ in children],
            hits=assets[offset : offset + limit],
            total=len(assets),
            truncated=truncated,
        )

    # -- search -------------------------------------------------------------------------

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        """The locations matching ``query``, then the assets; a blank query lists them all.

        One virtual list: every matching location first, then the matching assets (newest
        change first). ``total`` is the location total plus the asset total on every page, so
        a page's offset, limit and the total agree wherever the page starts. A page that starts
        below the location total reads its location rows and fills the rest from the first
        assets; a later page reads assets at ``offset`` minus the location total.
        """
        self._require_configured()
        text = query.strip()
        if text and not self._show_person():
            return await self._search_without_people(text, offset=offset, limit=limit)
        find = f"search={quote(text, safe='')}&" if text else ""

        _, location_total, _ = await self._page("locations", find, limit=1)
        taken, location_base = 0, ""
        location_rows: list[Any] = []
        if offset < location_total:
            taken = min(limit, location_total - offset)
            location_rows, _, location_base = await self._page(
                "locations", find, limit=taken, offset=offset, expect=taken
            )
        # A page full of locations still reads one asset: the asset total is part of ``total``.
        asked = limit - taken
        asset_offset = max(0, offset - location_total)
        asset_rows, asset_total, asset_base = await self._page(
            "hardware",
            find,
            limit=asked or 1,
            offset=asset_offset,
            order="&sort=updated_at&order=desc",
            expect=asked,
        )
        web = self._web_base()
        hits = [
            h for r in location_rows if (h := self._location_hit(r, location_base, web)) is not None
        ]
        if asked:
            roots = (asset_base, web)
            hits += [h for r in asset_rows if (h := _asset_hit(r, asset_base, roots)) is not None]
        return SearchHits(hits=tuple(hits), total=location_total + asset_total)

    async def _search_without_people(self, text: str, *, offset: int, limit: int) -> SearchHits:
        """:meth:`search` with the person switch off: no field that holds a person is matched.

        The text is one phrase for assets and locations alike. Assets are asked with Snipe-IT's
        field ``filter`` on the catalogue and place fields (``or``), never its global search,
        which also reads the assignee. Locations are asked with ``search=`` and matched by the
        hub on name and address. Both are read up to a bound, then checked literally (folded,
        so ``%`` and ``_`` cannot widen the result), and the one list is the matching locations
        followed by the matching assets. ``total`` is its length: the same on every page, and
        ``truncated`` when a read hit its bound. The read is kept for a short time, so the
        pages of one search cost one read. A row that does not name the text in a safe field
        is dropped (fail closed: an old Snipe-IT that ignores the filter shows fewer rows).
        """
        needle = _fold(text)
        locations, assets, truncated = await self._private_hits(text, needle)
        everything = [*locations, *assets]
        return SearchHits(
            hits=tuple(everything[offset : offset + limit]),
            total=len(everything),
            truncated=truncated,
        )

    async def _private_hits(
        self, text: str, needle: str
    ) -> tuple[list[LookupHit], list[LookupHit], bool]:
        """The location and asset hits of one text with the switch off, read once per TTL."""
        now = time.monotonic()
        generation = self._generation  # before the first await: the connection this read is for
        key = self._private_key(needle)
        cached = self._private_cache.get(key)
        if cached is not None and now - cached[0] < _PRIVATE_TTL_SECONDS:
            return cached[1], cached[2], cached[3]
        typed = _neutral(text)
        web = self._web_base()
        location_rows, location_base, location_cut = await self._read_bounded(
            "locations", f"search={quote(typed, safe='')}&", _PRIVATE_LOCATION_ROWS
        )
        fields = dict.fromkeys(_PRIVATE_ASSET_KEYS, typed)
        asset_rows, asset_base, asset_cut = await self._read_bounded(
            "hardware",
            f"filter={quote(json.dumps(fields, separators=(',', ':')), safe='')}"
            "&filter_operator=or&",
            _PRIVATE_ASSET_ROWS,
            order="&sort=updated_at&order=desc",
        )
        roots = (asset_base, web)
        locations = [
            h
            for r in location_rows
            if _location_names(r, needle)
            and (h := self._location_hit(r, location_base, web)) is not None
        ]
        assets = [
            h
            for r in asset_rows
            if _asset_names(r, needle) and (h := _asset_hit(r, asset_base, roots)) is not None
        ]
        truncated = location_cut or asset_cut
        if generation != self._generation:
            # The connection changed while this read was in flight: it belongs to the old one.
            return locations, assets, truncated
        if len(self._private_cache) >= _PRIVATE_CACHE_MAX:
            self._private_cache.pop(next(iter(self._private_cache)))
        self._private_cache[key] = (now, locations, assets, truncated)
        return locations, assets, truncated

    def _private_key(self, needle: str) -> str:
        """The cache key: the text and the addresses it was read over.

        The credential is not part of the key and never hashed. The connection generation is:
        :meth:`_refresh` bumps it and empties the cache whenever the address or the token
        changes, and a read that started under an older generation is never stored.
        """
        return "\x00".join((str(self._generation), self._base_url, self._web_base(), needle))

    def _refresh(self) -> None:
        """Take the settings; a read kept for, or still running over, the old connection is out."""
        super()._refresh()
        scope = (self._base_url, self._web_base(), self._api_key)
        if scope != self._private_scope:
            self._private_scope = scope
            self._generation += 1
            self._private_cache.clear()

    async def _read_bounded(
        self,
        kind: str,
        find: str,
        bound: int,
        *,
        order: str = "",
        step: int = _LOCATION_PAGE_SIZE,
        budget: _ReadBudget | None = None,
    ) -> tuple[list[Any], str, bool]:
        """Up to ``bound`` rows of a list route, and whether Snipe-IT had more.

        Snipe-IT may answer fewer rows than asked (a lower ``MAX_RESULTS``), so the read advances
        by what came back and stops at the bound, an empty page, the end, or a budget of
        :data:`_PRIVATE_READS` reads; a read that ends early with rows left is ``truncated``.
        """
        rows: list[Any] = []
        base = ""
        total = 0
        for _ in range(_PRIVATE_READS):
            if budget is not None:
                if budget.left <= 0:
                    break
                budget.left -= 1
            page, total, base = await self._page(
                kind, find, limit=step, offset=len(rows), order=order
            )
            rows += page
            if not page or len(rows) >= min(bound, total):
                break
        del rows[bound:]
        return rows, base, total > len(rows)

    async def _page(
        self,
        kind: str,
        find: str,
        *,
        limit: int,
        offset: int | None = None,
        order: str = "",
        expect: int | None = None,
    ) -> tuple[list[Any], int, str]:
        """One read of a Snipe-IT list route: its rows, its ``total`` and the base address used.

        ``expect`` is how many rows the page must hold if Snipe-IT has them; fewer rows while
        the answer's own total says more exist means Snipe-IT cut the page (a lower
        ``MAX_RESULTS``).
        """
        path = f"/api/v1/{kind}?{find}limit={limit}"
        if offset is not None:
            path += f"&offset={offset}"
        response, base = await self._get(path + order, self._headers)
        # 401/403/429/5xx surface as httpx.HTTPStatusError; the lookup service maps them to a
        # fixed text, so neither the answer, the key nor the query reaches a response.
        response.raise_for_status()
        body = await read_json_bounded(response)
        if _is_error_payload(body):
            raise ValueError(f"Snipe-IT answered an error for the {kind} listing")
        answer = _as_object(body, f"the {kind} listing")
        rows, total = answer.get("rows"), answer.get("total")
        count = _int_id(total)
        if not isinstance(rows, list) or count is None:
            raise ValueError(f"Snipe-IT answered an incomplete {kind} listing")
        if expect and len(rows) < min(expect, max(0, count - (offset or 0))):
            raise ValueError(f"Snipe-IT cut the {kind} listing short")
        return rows, count, base

    @staticmethod
    def _location_hit(row: object, base: str, web: str) -> LookupHit | None:
        data = _obj(row)
        loc_id = _int_id(data.get("id"))
        if loc_id is None:
            return None
        name = _text(data.get("name"))
        count = next(
            (
                c
                for k in ("assets_count", "assigned_assets_count")
                if (c := _int_id(data.get(k))) is not None
            ),
            None,
        )
        facts = [
            Fact(
                key="code", label="Code", value=_location_code(name) if name else None, kind="text"
            ),
            Fact(
                key="parent",
                label="Parent",
                value=_text(_obj(data.get("parent")).get("name")),
                kind="text",
            ),
            Fact(
                key="asset_count",
                label="Assets",
                value=None if count is None else str(count),
                kind="quantity",
            ),
        ]
        return LookupHit(
            id=f"{LOCATION_PREFIX}{loc_id}",
            name=name or f"Location {loc_id}",
            url=f"{base}/locations/{loc_id}",
            kind="location",
            facts=[f for f in facts if f.value],
            image=_image_path(data.get("image"), (base, web)) is not None,
        )


def _asset_hit(row: object, base: str, roots: Sequence[str]) -> LookupHit | None:
    data = _obj(row)
    asset_id = _int_id(data.get("id"))
    if asset_id is None:
        return None
    tag = _text(data.get("asset_tag"), 64)
    where = _text(_obj(data.get("location")).get("name"))
    model = _text(_obj(data.get("model")).get("name"))
    facts = [
        Fact(key="tag", label="Asset tag", value=tag, kind="text"),
        Fact(key="model", label="Model", value=model, kind="text"),
        Fact(key="serial", label="Serial", value=_text(data.get("serial")), kind="text"),
        Fact(
            key="status",
            label="Status",
            value=_text(_obj(data.get("status_label")).get("name")),
            kind="badge",
        ),
        Fact(key="location", label="Location", value=where, kind="text"),
    ]
    return LookupHit(
        # The tag names the asset for the item lookup; an asset without a usable tag is named by
        # its id, in the form no other asset's tag can take.
        id=tag if tag and _ASSET_TAG.fullmatch(tag) else f"{ASSET_ID_PREFIX}{asset_id}",
        name=_text(data.get("name")) or tag or f"Asset {asset_id}",
        url=f"{base}/hardware/{asset_id}",
        detail=model,
        location=where,
        kind="asset",
        facts=[f for f in facts if f.value],
        image=_image_path(data.get("image"), roots) is not None,
    )
