# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Paperless-ngx read client (1.9.0 P4, #151, spec 10.1 and 10.5).

One instance per Paperless connection. It sends **only GET** requests and reads one thing of a
document: its archive serial number (ASN). It never asks for ``content``, a title or a
correspondent; the two calls that count documents without a filter ask for ``fields=id`` and
``page_size=1``.

What the client relies on, from the spike against paperless-ngx 3.6.3 (Task 21):

- Paperless clamps a larger ``page_size`` and falls back to 25 on a bad one, and ignores an
  unknown ``ordering``, all silently. The client therefore checks every answer instead of
  trusting it: the rows of a page, the count, the order. A read that does not add up fails with
  an explicit error and never returns a partial set as if it were complete.
- The ``next`` link of a page is an absolute URL built from the request host. It is never
  followed, and a redirect is never followed either, so the token goes to the connection's host
  only.
- The token has no read-only scope. It must belong to a user who sees every document, else used
  numbers look free (:meth:`PaperlessClient.visibility`).

The numbers are read by key, not by page number (``archive_serial_number__gt`` on the last number
read, verified for 3.6.3: it is in the filter set and strict). The ASN is unique, so the order is
total and a cursor on it is exact: a delete or an add before the cursor shifts nothing. This is
**not a snapshot**: a number that is added below the cursor while the read runs is missed, and a
number deleted after it was read stays in the set (the safe side). What covers the rest is the
hub's own reservations and Paperless itself, which refuses a scanned page whose number is taken.
The ``count`` of an answer after the first one is the number of rows left above the cursor, so
each answer is checked on its own (rows against count, strictly above the cursor and ascending),
never against the first count.

Every request takes a slot of the process-wide lookup gate and runs under one deadline (the
connection's timeout setting) that also covers the wait for the slot and the retry without an
API version (ADR 0069). A whole read of the assigned numbers has a second deadline,
:data:`READ_DEADLINE_S`: a read of up to 100 pages is not a fan-out batch, so the batch deadline
``integrations.lookup_batch_deadline_s`` does not fit it. Closing follows ``live_config``: a
closed client finishes the requests in flight, refuses new ones as unavailable and closes its HTTP
client after the last user. Nothing the upstream answers is echoed: the errors carry fixed
texts, and the token is neither in an error, a log line nor the representation of the client.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Literal, TypeGuard
from urllib.parse import urlencode, urlsplit

import httpx

from app.integrations.live_config import (
    ClientSlot,
    LookupResponseCompressedError,
    LookupResponseTooLargeError,
    read_json_bounded,
)
from app.integrations.urls import base_url as normalise_base_url
from app.services.errors import LookupFailedError
from app.services.lookup_gate import lookup_gate

_log = logging.getLogger(__name__)

# The only paths the client reads (a test pins this list).
DOCUMENTS: Final = "/api/documents/"
NEXT_ASN: Final = "/api/documents/next_asn/"
CONFIG: Final = "/api/config/"
UI_SETTINGS: Final = "/api/ui_settings/"
STATISTICS: Final = "/api/statistics/"

ACCEPT_VERSION: Final = "application/json; version=10"
ACCEPT_PLAIN: Final = "application/json"

PAGE_SIZE: Final = 1000
"""Rows asked per page: about 0.9 s a page on 100,000 documents, 5 times faster overall than 100."""
ASSIGNED_CAP: Final = 100_000
"""Documents with an ASN above which the full read gives up (:class:`TooManyDocumentsError`)."""
ASN_MAX: Final = 4_294_967_295
"""Paperless stores an ASN as an unsigned 32-bit number."""
CACHE_SECONDS: Final = 30.0
"""How long the assigned set is reused: one burst of requests, not a store."""
READ_DEADLINE_S: Final = 240.0
"""The longest a whole read of the assigned numbers may take (up to 100 requests).

Measured on a throwaway paperless-ngx 3.6.3 (SQLite, one worker) with 100,000 numbers: 80 s
through this client, 0.8 s a request. The deadline is three times that."""
PREFIX_ENV_VARIABLE: Final = "PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX"
DEFAULT_PREFIX: Final = "ASN"
PREFIX_MAX: Final = 32

UNAVAILABLE_MESSAGE: Final = "Paperless did not answer"
UNEXPECTED_MESSAGE: Final = "Paperless answered something unexpected"
TOO_MANY_MESSAGE: Final = "Paperless holds more numbered documents than the hub reads"

Visibility = Literal["ok", "hidden_documents", "unverified"]
"""Whether the token's user sees every document (spec 10.5, "Visibility check")."""


class PaperlessUnavailableError(LookupFailedError):
    """Paperless did not give a usable answer (HTTP 502 ``integration_lookup_failed``).

    A wrong token (401), a missing right (403), an unknown API version (406 twice), a 5xx, a
    timeout, a connection error, an answer that is not what Paperless sends, or an answer that
    contradicts itself. The text is fixed: the upstream's answer and the token are never in it.
    """


class TooManyDocumentsError(Exception):
    """More documents carry an ASN than the full read accepts; no partial set is returned."""


# Extension point, spec 10.8 (an open operator decision): a document in the Paperless trash keeps
# its ASN until the trash is emptied, but neither the document list nor ``next_asn`` shows it. A
# method that reads the trash would go here. None exists on purpose: until the operator decides,
# the client does not read it and no behaviour is hidden. Do not add one without that decision.


@dataclass(frozen=True, slots=True)
class _Cached:
    asns: frozenset[int]
    at: float


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _unexpected() -> PaperlessUnavailableError:
    return PaperlessUnavailableError(UNEXPECTED_MESSAGE)


def _count_of(body: object) -> int:
    """The ``count`` of a list answer; anything but a whole number from 0 up is refused."""
    count = body.get("count") if isinstance(body, dict) else None
    if not _is_int(count) or count < 0:
        raise _unexpected()
    return count


def _asns_of(body: object, *, limit: int) -> list[int]:
    """The ASNs of the rows of a list answer; at most ``limit`` rows, each a valid ASN."""
    rows = body.get("results") if isinstance(body, dict) else None
    if not isinstance(rows, list) or len(rows) > limit:
        raise _unexpected()
    asns: list[int] = []
    for row in rows:
        value = row.get("archive_serial_number") if isinstance(row, dict) else None
        if not _is_int(value) or not 0 <= value <= ASN_MAX:
            raise _unexpected()
        asns.append(value)
    return asns


def _prefix_is_usable(prefix: object) -> bool:
    return (
        isinstance(prefix, str)
        and 0 < len(prefix) <= PREFIX_MAX
        and all(0x21 <= ord(c) <= 0x7E for c in prefix)
    )


class PaperlessClient:
    """Reads the ASNs of one Paperless instance. GET only; see the module text."""

    def __init__(
        self,
        base_url: str,
        token: str,
        timeout: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        read_deadline: float = READ_DEADLINE_S,
    ) -> None:
        parts = urlsplit(base_url)
        if parts.username is not None or parts.password is not None:
            # Not shown: httpx would turn it into a Basic header over the token, and a repr
            # would print it. The settings refuse such an address too (ADR 0073).
            raise ValueError("the Paperless address must not carry credentials")
        self._base = normalise_base_url(base_url, strip_api=True)
        self._token = token
        self._timeout = timeout
        self._clock = clock
        self._read_deadline = read_deadline
        # Never a redirect: the token goes to the connection's host and nowhere else. The slot
        # is the one of live_config: a closed client closes its HTTP client after its last user.
        self._slot = ClientSlot(httpx.AsyncClient(timeout=timeout, follow_redirects=False))
        self._closed = False
        self._cached: _Cached | None = None
        self._read: asyncio.Task[frozenset[int]] | None = None
        self._read_cap = 0

    @property
    def _read_task(self) -> asyncio.Task[frozenset[int]] | None:
        """The read that is running now, if any (tests look at it)."""
        return self._read

    def __repr__(self) -> str:
        return f"PaperlessClient(base_url={self._base!r})"

    async def aclose(self) -> None:
        """Retire the client: requests in flight finish, new ones are unavailable.

        The HTTP client closes now when nobody uses it, else after the last user. A read of the
        assigned numbers that is running is ended (it would only fill a cache nobody can ask),
        and its callers get :class:`PaperlessUnavailableError`. Safe to call more than once.
        """
        self._closed = True
        read = self._read
        if read is not None and not read.done():
            read.cancel()
            await asyncio.wait({read})
        if self._slot.retire():
            await self._slot.client.aclose()

    # -- one request ----------------------------------------------------------------------

    async def _get(
        self,
        path: str,
        params: list[tuple[str, str]],
        *,
        soft: frozenset[int] = frozenset(),
    ) -> tuple[int, Any]:
        """GET ``path``: the status and the parsed JSON body (only for a 200).

        A status other than 200 is :class:`PaperlessUnavailableError` unless it is in ``soft``,
        which the caller decides on. The request takes one gate slot and runs under one deadline.
        """
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        failure: str | None = None
        result: tuple[int, Any] | None = None
        try:
            async with asyncio.timeout(self._timeout):  # the wait for the slot counts too
                async with lookup_gate():
                    result = await self._fetch(path, params)
        except (TimeoutError, httpx.TimeoutException):
            failure = "timeout"
        except (LookupResponseTooLargeError, LookupResponseCompressedError):
            failure = "an answer that is too large or compressed"
        except ValueError:
            failure = "an answer that is not JSON"
        except (httpx.HTTPError, httpx.InvalidURL):
            failure = "a connection error"
        # Raised here, outside the handlers: the error carries no httpx exception (and so no
        # request detail) as its cause or context.
        if failure is not None or result is None:
            _log.warning("Paperless request failed: %s", failure)
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        status, payload = result
        if status != 200 and status not in soft:
            _log.warning("Paperless answered HTTP %d", status)
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        return status, payload

    async def _fetch(self, path: str, params: list[tuple[str, str]]) -> tuple[int, Any]:
        """One request, and a second without an API version when Paperless answers 406."""
        if self._closed:  # closed while this request waited for its gate slot
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        slot = self._slot
        slot.acquire()
        try:
            status = 0
            for accept in (ACCEPT_VERSION, ACCEPT_PLAIN):
                headers = {
                    "Authorization": f"Token {self._token}",
                    "Accept": accept,
                    "Accept-Encoding": "identity",
                }
                async with slot.client.stream(
                    "GET", self._base + path, params=urlencode(params), headers=headers
                ) as response:
                    status = response.status_code
                    if status == 406 and accept == ACCEPT_VERSION:
                        continue  # an older Paperless does not know version 10
                    body = await read_json_bounded(response) if status == 200 else None
                    return status, body
            return status, None
        finally:
            if slot.release():
                await slot.client.aclose()

    # -- the assigned numbers -------------------------------------------------------------

    @staticmethod
    def _list_params(cursor: int | None) -> list[tuple[str, str]]:
        params = [
            ("archive_serial_number__isnull", "false"),
            ("fields", "archive_serial_number"),
            ("ordering", "archive_serial_number"),
            ("page_size", str(PAGE_SIZE)),
        ]
        if cursor is not None:
            params.append(("archive_serial_number__gt", str(cursor)))
        return params

    async def assigned_asns(self, *, cap: int = ASSIGNED_CAP) -> frozenset[int]:
        """Every ASN a document carries (the trash is not read, see the note above).

        The read is by key (see the module text): each request asks for the rows above the last
        number read. The first answer's ``count`` is the total and decides the cap before a
        second request; a later ``count`` is what is left above the cursor, and the running total
        stays under the cap too. Every answer is checked on its own: its rows against its count,
        every row strictly above the cursor and ascending (an ignored ``gt`` or ``ordering`` is
        noticed at once), a valid type and range. Where count and rows of one answer disagree
        (they are two queries) that one request is repeated once. Anything else is an error,
        never a smaller set.

        The read is **one shared task** that the callers await (through a shield): a caller that
        is cancelled, the first one too, neither stops it nor loses it, and its result goes into
        the cache. Callers that arrive meanwhile join it, and share its failure; a later call
        reads again. The task ends at :meth:`aclose`. The set is reused for
        :data:`CACHE_SECONDS` counted from the **start** of the read, so 30 s are the age of the
        numbers, not of the cache entry; a read that takes longer than that fills a cache that
        is already used up, and the caller must pass the set on instead of asking again.

        Raises:
            TooManyDocumentsError: more than ``cap`` documents carry an ASN.
            PaperlessUnavailableError: Paperless did not answer, or not consistently, or the
                client was closed.
        """
        if not _is_int(cap) or cap < 0:
            raise ValueError("cap must be a whole number from 0 up")
        while True:
            if self._closed:
                raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
            cached = self._cached
            if cached is not None and self._clock() - cached.at < CACHE_SECONDS:
                found = cached.asns
                break
            read = self._read
            if read is None or read.done():
                read = self._start_read(cap)
            elif self._read_cap < cap:
                # A read with a smaller cap may refuse what this caller accepts: let it end
                # (a cancelled caller does not cancel it), then look again.
                await asyncio.wait({read})
                continue
            found = await self._join(read)
            break
        if len(found) > cap:
            raise TooManyDocumentsError(TOO_MANY_MESSAGE)
        return found

    def _start_read(self, cap: int) -> asyncio.Task[frozenset[int]]:
        read = asyncio.get_running_loop().create_task(self._read_and_cache(cap))
        self._read, self._read_cap = read, cap
        read.add_done_callback(self._read_done)
        return read

    def _read_done(self, read: asyncio.Task[frozenset[int]]) -> None:
        """Forget a finished read, and consume its failure: nobody may be left to await it."""
        if not read.cancelled():
            read.exception()  # marks it retrieved, so asyncio does not log it as never retrieved
        if self._read is read:
            self._read = None

    async def _read_and_cache(self, cap: int) -> frozenset[int]:
        started = self._clock()  # the numbers are as old as the start of the read
        found = await self._read_assigned(cap)
        self._cached = _Cached(found, started)
        return found

    @staticmethod
    async def _join(read: asyncio.Task[frozenset[int]]) -> frozenset[int]:
        """Await the shared read without owning it: cancelling this caller leaves it running."""
        ended = False
        try:
            return await asyncio.shield(read)
        except asyncio.CancelledError:
            me = asyncio.current_task()
            if not read.cancelled() or (me is not None and me.cancelling() > 0):
                raise  # this caller was cancelled, the read goes on
            ended = True  # the read was ended by ``aclose``
        if ended:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _read_assigned(self, cap: int) -> frozenset[int]:
        """One read under the overall deadline."""
        found: frozenset[int] | None = None
        try:
            async with asyncio.timeout(self._read_deadline):
                found = await self._read_by_key(cap)
        except TimeoutError:
            pass
        if found is None:
            _log.warning("Paperless read of the numbers ran out of time")
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        return found

    async def _read_by_key(self, cap: int) -> frozenset[int]:
        found: list[int] = []
        cursor: int | None = None
        for _request in range(-(-cap // PAGE_SIZE) + 2):  # ceil(cap / 1000) and two more, no more
            count, rows = await self._read_page(cursor)
            found.extend(rows)
            if len(found) + (count - len(rows)) > cap:  # the first answer: count > cap
                raise TooManyDocumentsError(TOO_MANY_MESSAGE)
            if len(rows) < PAGE_SIZE:
                # Only a short page ends the read. A full one may be followed by an empty one:
                # count and rows are two queries, so a full page does not prove it is the last.
                return frozenset(found)
            cursor = rows[-1]
        raise _unexpected()  # still more after the most a consistent upstream can send

    async def _read_page(self, cursor: int | None) -> tuple[int, list[int]]:
        """The count and rows of one answer, checked on their own."""
        for _try in range(2):
            _status, body = await self._get(DOCUMENTS, self._list_params(cursor))
            count = _count_of(body)
            rows = _asns_of(body, limit=PAGE_SIZE)
            if len(rows) == min(PAGE_SIZE, count):
                break
        else:
            raise _unexpected()  # a clamped, short or lying answer, twice
        ahead = cursor if cursor is not None else -1
        for asn in rows:
            if asn <= ahead:
                raise _unexpected()  # unsorted, repeated, or not above the cursor
            ahead = asn
        return count, rows

    async def highest_asn(self, *, within: tuple[int, int] | None = None) -> int | None:
        """The highest ASN, or ``None`` when no document has one.

        Two rows are asked for and must be strictly descending, so an ``ordering`` that Paperless
        ignores silently is noticed (one row alone could be any number); one row is right when
        the count is 1. With ``within=(low, high)`` the highest number inside that range (a
        series); an answer outside the range (an older Paperless that ignores the filter) is an
        error.
        """
        params = [
            ("archive_serial_number__isnull", "false"),
            ("fields", "archive_serial_number"),
            ("ordering", "-archive_serial_number"),
            ("page_size", "2"),
        ]
        if within is not None:
            low, high = within
            if not (_is_int(low) and _is_int(high) and 0 <= low <= high <= ASN_MAX):
                raise ValueError("within must be a range of ASNs, low first")
            params += [
                ("archive_serial_number__gte", str(low)),
                ("archive_serial_number__lte", str(high)),
            ]
        _status, body = await self._get(DOCUMENTS, params)
        count = _count_of(body)
        rows = _asns_of(body, limit=2)
        if len(rows) != min(2, count) or (len(rows) == 2 and rows[0] <= rows[1]):
            raise _unexpected()
        if not rows:
            return None
        if within is not None and not all(within[0] <= asn <= within[1] for asn in rows):
            raise _unexpected()
        return rows[0]

    async def next_asn(self) -> int:
        """The instance's own next number (highest plus one); a cross-check for the highest."""
        _status, body = await self._get(NEXT_ASN, [])
        if not _is_int(body) or not 1 <= body <= ASN_MAX + 1:
            raise _unexpected()
        return body

    # -- the prefix and the token -----------------------------------------------------------

    async def barcode_prefix(self) -> str | None:
        """The prefix Paperless expects on a barcode, or ``None`` when it cannot be read.

        ``barcode_asn_prefix`` is a string when it was set in the Paperless admin. When it is
        empty, the environment variable decides: not named in ``externally_configured_variables``
        means the built-in ``ASN``, named means the value is not readable. A 403 (the token may
        not view the configuration), a 404 (an older Paperless) and an answer without the key
        are "cannot be checked".
        """
        status, body = await self._get(CONFIG, [], soft=frozenset({403, 404}))
        if status != 200 or not isinstance(body, list) or not body:
            return None
        item = body[0]
        if not isinstance(item, dict) or "barcode_asn_prefix" not in item:
            return None
        prefix = item["barcode_asn_prefix"]
        if prefix is None or prefix == "":  # Paperless: ``barcode_asn_prefix or <environment>``
            names = item.get("externally_configured_variables")
            if not isinstance(names, list) or PREFIX_ENV_VARIABLE in names:
                return None
            return DEFAULT_PREFIX
        return prefix if _prefix_is_usable(prefix) else None

    async def visibility(self) -> Visibility:
        """Whether the token's user sees every document (spec 10.5, "Visibility check").

        A superuser does. Otherwise the statistics (all documents for a user with the global
        right) are compared with the unfiltered list (only what the user may see): fewer in the
        list proves that documents are hidden. Equal counts prove nothing.
        """
        status, body = await self._get(UI_SETTINGS, [], soft=frozenset({403, 404}))
        user = body.get("user") if status == 200 and isinstance(body, dict) else None
        if isinstance(user, dict) and user.get("is_superuser") is True:
            return "ok"
        status, body = await self._get(STATISTICS, [], soft=frozenset({403, 404}))
        total = body.get("documents_total") if status == 200 and isinstance(body, dict) else None
        if not _is_int(total) or total < 0:
            return "unverified"
        _status, body = await self._get(DOCUMENTS, [("page_size", "1"), ("fields", "id")])
        listed = body.get("count") if isinstance(body, dict) else None
        if not _is_int(listed) or listed < 0:
            return "unverified"
        return "hidden_documents" if listed < total else "unverified"
