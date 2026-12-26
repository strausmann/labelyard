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
number deleted after it was read stays in the set (the safe side). What covers the rest: the hub's
own reservations cover only the numbers the hub printed itself; for every other number the one
guard is Paperless, which refuses a scanned page whose number is taken.
The ``count`` of an answer after the first one is the number of rows left above the cursor, so
each answer is checked on its own (rows against count, strictly above the cursor and ascending),
never against the first count.

A series reads only its own range (``assigned_asns(within=...)``: ``__gte`` and ``__lte`` next to
the cursor, a cached set and a shared read per range). A set of numbers that a person has already
seen is checked with :meth:`PaperlessClient.taken_among`, which asks about exactly those numbers,
in spans read by the same key, and is never cached.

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
import contextvars
import dataclasses
import enum
import functools
import logging
import time
from collections.abc import Callable, Collection
from contextlib import AsyncExitStack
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
FALLBACK_STARTED_MAX_AGE_S: Final = 300.0
FALLBACK_ENDED_MAX_AGE_S: Final = 60.0
"""The two bounds of the ASN job's too-wide fallback (``assigned_asns(fallback=True)``): it joins
a read that runs, and uses a finished one only if it **ended** at most ``FALLBACK_ENDED_MAX_AGE_S``
ago **and began** at most ``FALLBACK_STARTED_MAX_AGE_S`` ago. The two numbers live here and nowhere
else (the spec, the plan and both user pages quote them).

Why two. The start bound lies above :data:`READ_DEADLINE_S`: a read that still runs began at most
that long ago, so a repeated request always finds the read its first request started and leads
forward, instead of starting a read of its own that the wait can never outlast. Alone it would be
too loose: a read that took a second would count for five minutes, and a number a document got
meanwhile would pass. The end bound keeps that window to the time a person needs to repeat a
request after a long read (one minute), not to the age of the numbers. What is left is the
weaker check the user page names; Paperless itself is the last guard (a scan of a duplicate number
fails). The cache keeps a finished set as long as the start bound, so that the fallback can see
it."""
LONG_READ_IDLE_S: Final = 60.0
LONG_READ_MAX_AGE_S: Final = 600.0
"""How long the result of a read that took longer than :data:`CACHE_SECONDS` is reused.

A caller that polls (it waits 20 s, gives up and asks again 5 s later) must find the result of a
read that ended between two of its requests, and a series picker needs the results of several such
reads, made one after the other, at the same time. So the result stays while somebody asks for it
at least once in ``LONG_READ_IDLE_S``, at most until its numbers are ``LONG_READ_MAX_AGE_S`` old:
the ten minutes after which the page stops asking (``READING_LIMIT_MS``). A print never relies on
it: the job checks its numbers live."""
MAX_RANGE_KEYS: Final = 16
"""How many ranges the client keeps a read or a cached set for at the same time.

A connection has a handful of series, each a range. The bound is fixed so a caller that asks for
ever new ranges cannot make the client hold ever more sets: the cache gives up its oldest entry,
and a seventeenth read that would run next to sixteen others is refused, not queued."""
TAKEN_MAX_NUMBERS: Final = 1000
"""The most numbers :meth:`PaperlessClient.taken_among` takes (a sheet holds a few hundred)."""
TAKEN_MAX_REQUESTS: Final = 16
"""The most requests one :meth:`PaperlessClient.taken_among` call may send, all spans together.

At about 0.8 s a request that is about 13 s. A call that would need more is refused with
:class:`TooWideToCheckError` instead of reading on: the caller then reads the range once
(:meth:`PaperlessClient.assigned_asns` with ``within``), which is the shared, cached read."""
TAKEN_SPAN_GAP: Final = 1000
"""Numbers at most this far apart are read as one span (one request holds 1000 rows)."""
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


class TooManyRangesError(Exception):
    """:data:`MAX_RANGE_KEYS` other ranges are being read, so one more is refused, not queued.

    Not :class:`PaperlessUnavailableError`: Paperless is fine, the hub is busy, and the person must
    not read "Paperless did not answer". The caller asks again a moment later.
    """


class LookupGateBusyError(Exception):
    """No lookup-gate slot came free within the wait the caller allowed (``gate_wait``).

    Paperless was not asked: like :class:`TooManyRangesError` this is the hub being busy, and the
    person must not read "Paperless did not answer". Not a :class:`LookupFailedError`.
    """


class TooWideToCheckError(Exception):
    """The numbers lie too far apart, or among too many assigned ones, to be checked one by one.

    Raised by :meth:`PaperlessClient.taken_among` before it sends the request that would go over
    :data:`TAKEN_MAX_REQUESTS`, never with a partial answer. It says nothing about Paperless
    being down. The caller falls back to the range read (``assigned_asns(within=...)``).
    """


# The client has no trash method on purpose: the Paperless trash is not read (spec 10.8, ADR 0082).


_Key = tuple[int, int] | None
"""The range a read or a cached set belongs to: ``None`` is the whole archive."""


@dataclass(frozen=True, slots=True)
class _Cached:
    asns: frozenset[int]
    at: float
    """The client's clock when the read began (the age of the numbers)."""
    ended: float
    """The client's clock when the read ended (the fallback counts from here as well)."""
    asked: float
    """The client's clock when an ordinary caller last used it, at first the end of the read."""

    @property
    def long(self) -> bool:
        """Whether the read outlasted :data:`CACHE_SECONDS`: used up when it ended."""
        return self.ended - self.at >= CACHE_SECONDS


@dataclass(frozen=True, slots=True)
class _Running:
    task: asyncio.Task[frozenset[int]]
    cap: int
    seq: int
    """Which read of this client it is (1, 2, ...); a read begun after a call has a higher one."""
    started: float
    """The client's clock when the read began (the fallback's start bound counts from here)."""


class _Budget:
    """The requests one ``taken_among`` call may still send."""

    def __init__(self, requests: int) -> None:
        self.left = requests

    def spend(self) -> None:
        if self.left <= 0:
            raise TooWideToCheckError("the numbers are too wide to check one by one")
        self.left -= 1


def _checked_range(within: object) -> tuple[int, int]:
    """``within`` as ``(low, high)``; anything but two ASNs, low first, is a programming error."""
    if (
        isinstance(within, tuple)
        and len(within) == 2
        and _is_int(within[0])
        and _is_int(within[1])
        and 0 <= within[0] <= within[1] <= ASN_MAX
    ):
        return within[0], within[1]
    raise ValueError("within must be a range of ASNs, low first")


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


def _last_page(rows: list[int], within: _Key) -> bool:
    """Whether this page ends a read.

    Only a short page does: a full one may be followed by an empty one, because count and rows
    are two queries and a full page does not prove it is the last. In a range, a page whose last
    row is the top of the range does too, since nothing above that can lie inside it.
    """
    return len(rows) < PAGE_SIZE or (within is not None and rows[-1] >= within[1])


class PrefixReading(enum.Enum):
    """What :meth:`PaperlessClient.barcode_prefix` returns instead of a text."""

    UNWRITABLE = "unwritable"


UNWRITABLE_PREFIX: Final = PrefixReading.UNWRITABLE
"""Paperless reports a prefix, but one the hub can never write: not 1 to :data:`PREFIX_MAX`
printable ASCII characters. The text is foreign data and is not returned. The prefix of a
connection is always writable, so the two differ: a definite mismatch, not "cannot be read"."""


def prefix_is_usable(prefix: object) -> bool:
    """Whether a text is a prefix the hub reads from Paperless: printable ASCII, at most
    :data:`PREFIX_MAX` characters. ``expected`` of the prefix check is foreign text and is bounded
    by this at the client and again where the check is answered."""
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
        # One cached set and one running read per range (None: the whole archive), at most
        # MAX_RANGE_KEYS of each.
        self._cached: dict[_Key, _Cached] = {}
        self._reads: dict[_Key, _Running] = {}
        self._seq = 0  # reads started so far, for ``fresh``

    @property
    def _read_task(self) -> asyncio.Task[frozenset[int]] | None:
        """The read of the whole archive that is running now, if any (tests look at it)."""
        running = self._reads.get(None)
        return running.task if running is not None else None

    def __repr__(self) -> str:
        return f"PaperlessClient(base_url={self._base!r})"

    async def aclose(self) -> None:
        """Retire the client: requests in flight finish, new ones are unavailable.

        The HTTP client closes now when nobody uses it, else after the last user. Every read of
        the assigned numbers that is running (the whole archive and each range) is ended (it
        would only fill a cache nobody can ask), and its callers get
        :class:`PaperlessUnavailableError`. Safe to call more than once.
        """
        self._closed = True
        reads = [running.task for running in self._reads.values() if not running.task.done()]
        try:
            for read in reads:
                read.cancel()
            if reads:
                await asyncio.wait(reads)
        finally:  # a caller that gives up on ``aclose`` must not leave the HTTP client open
            if self._slot.retire():
                await self._slot.client.aclose()

    # -- one request ----------------------------------------------------------------------

    async def _get(
        self,
        path: str,
        params: list[tuple[str, str]],
        *,
        soft: frozenset[int] = frozenset(),
        gate_wait: float | None = None,
        read_within: float | None = None,
    ) -> tuple[int, Any]:
        """GET ``path``: the status and the parsed JSON body (only for a 200).

        A status other than 200 is :class:`PaperlessUnavailableError` unless it is in ``soft``,
        which the caller decides on. The request takes one gate slot and runs under one deadline.

        With ``gate_wait`` the wait for the slot is apart from the deadline: it is bounded by
        ``gate_wait`` (then :class:`LookupGateBusyError`, Paperless was not asked) and the
        deadline, the connection's timeout or ``read_within`` when that is shorter, starts when
        the slot is held.
        """
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        failure: str | None = None
        result: tuple[int, Any] | None = None
        try:
            if gate_wait is None:
                async with asyncio.timeout(self._timeout):  # the wait for the slot counts too
                    async with lookup_gate():
                        result = await self._fetch(path, params)
            else:
                result = await self._fetch_after_the_wait(
                    path, params, gate_wait, self._timeout if read_within is None else read_within
                )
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

    async def _fetch_after_the_wait(
        self, path: str, params: list[tuple[str, str]], gate_wait: float, read_within: float
    ) -> tuple[int, Any]:
        """:meth:`_fetch` with the wait for the gate slot apart from the read deadline."""
        async with AsyncExitStack() as held:
            wait = asyncio.timeout(gate_wait)
            try:
                async with wait:
                    await held.enter_async_context(lookup_gate())
            except TimeoutError:
                if wait.expired():
                    raise LookupGateBusyError("No lookup slot came free") from None
                raise
            async with asyncio.timeout(min(self._timeout, read_within)):
                return await self._fetch(path, params)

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
    def _list_params(cursor: int | None, within: _Key = None) -> list[tuple[str, str]]:
        params = [
            ("archive_serial_number__isnull", "false"),
            ("fields", "archive_serial_number"),
            ("ordering", "archive_serial_number"),
            ("page_size", str(PAGE_SIZE)),
        ]
        if within is not None:
            params += [
                ("archive_serial_number__gte", str(within[0])),
                ("archive_serial_number__lte", str(within[1])),
            ]
        if cursor is not None:
            params.append(("archive_serial_number__gt", str(cursor)))
        return params

    async def assigned_asns(
        self,
        *,
        within: tuple[int, int] | None = None,
        cap: int = ASSIGNED_CAP,
        fresh: bool = False,
        fallback: bool = False,
    ) -> frozenset[int]:
        """Every ASN a document carries, or those inside ``within`` (the trash is not read).

        The read is by key (see the module text): each request asks for the rows above the last
        number read. The first answer's ``count`` is the total and decides the cap before a
        second request; a later ``count`` is what is left above the cursor, and the running total
        stays under the cap too. Every answer is checked on its own: its rows against its count,
        every row strictly above the cursor and ascending (an ignored ``gt`` or ``ordering`` is
        noticed at once), a valid type and range. Where count and rows of one answer disagree
        (they are two queries) that one request is repeated once. Anything else is an error,
        never a smaller set.

        With ``within=(low, high)`` only that range is read (``archive_serial_number__gte`` and
        ``__lte`` next to the cursor), every row must lie inside it, and the cap is the cap of
        the **range's** count: a series of a few hundred numbers is read in a request or two on
        an archive of 100,000. The whole archive and each range are separate keys: each has its
        own shared read and its own cache entry, at most :data:`MAX_RANGE_KEYS` of each (the
        oldest cached set goes, expired ones first; a read of one more range than that is refused
        with :class:`TooManyRangesError` while that many run, so a caller cannot make the client
        hold ever more).

        ``fresh=True`` is for the read directly before printing (the fallback when
        :meth:`taken_among` is too wide): it never uses the cache and starts or joins only a read
        that **began after the call**. A read that is already running began before it, so the
        caller waits for it to end (a cancelled caller does not cancel it) and then starts one
        itself, or joins one that another fresh caller started meanwhile. The result fills the
        cache like any other read.

        ``fallback`` is the other way, for the job's too-wide fallback: it joins a read that runs
        (if it began at most :data:`FALLBACK_STARTED_MAX_AGE_S` ago) and uses a finished one only
        if it **ended** at most :data:`FALLBACK_ENDED_MAX_AGE_S` ago and **began** at most
        :data:`FALLBACK_STARTED_MAX_AGE_S` ago (the 30 second cache does not apply). A read
        outside these bounds is never used: a running one is waited for and a read of its own
        follows, as with ``fresh``. This is what lets a repeated request lead forward when the
        read takes longer than the caller's wait: it finds the read the first request started.
        It cannot be combined with ``fresh``.

        A read is **one shared task** that the callers of its key await (without owning it): a
        caller that is cancelled, the first one too, neither stops it nor loses it, and its
        result goes into the cache. Callers of that key that arrive meanwhile join it, and share
        its failure; a later call reads again. Reads of other keys run beside it. All end at
        :meth:`aclose`. The set is reused for :data:`CACHE_SECONDS` counted from the **start** of
        the read, so 30 s are the age of the numbers, not of the cache entry. A read that took
        longer than that would be used up when it ends, and a caller that polls (it waits a while,
        gives up and asks again) would never see one: it stays usable while it is asked for
        (:data:`LONG_READ_IDLE_S`, :data:`LONG_READ_MAX_AGE_S`), never for ``fresh``.

        Raises:
            TooManyDocumentsError: more than ``cap`` documents carry an ASN (in the range).
            PaperlessUnavailableError: Paperless did not answer, or not consistently, or the
                client was closed.
            TooManyRangesError: too many other ranges are being read right now.
            ValueError: ``cap`` is not a whole number from 0 up, or ``within`` is not a range.
        """
        if not _is_int(cap) or cap < 0:
            raise ValueError("cap must be a whole number from 0 up")
        if fallback and fresh:
            raise ValueError("fallback and fresh are two ways of reading and exclude each other")
        key = _checked_range(within) if within is not None else None
        floor = self._seq  # a read with a higher number began after this call
        while True:
            if self._closed:
                raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
            cached = self._cached.get(key)
            now = self._clock()
            if not fresh and cached is not None and self._usable(cached, now, fallback):
                found = cached.asns
                if not fallback:
                    self._cached[key] = dataclasses.replace(cached, asked=now)
                break
            running = self._reads.get(key)
            if running is None or running.task.done():
                read = self._start_read(key, cap)
            elif fresh and running.seq <= floor:
                # It began before this call, so its numbers may be older than the call: let it
                # end (a cancelled caller does not cancel it) and read after it.
                await asyncio.wait({running.task})
                continue
            elif fallback and now - running.started >= FALLBACK_STARTED_MAX_AGE_S:
                # Too old for this caller (the read deadline is below the bound, so it takes a
                # slow clock to see that): let it end, then look again.
                await asyncio.wait({running.task})
                continue
            elif running.cap < cap:
                # A read with a smaller cap may refuse what this caller accepts: let it end
                # (a cancelled caller does not cancel it), then look again.
                await asyncio.wait({running.task})
                continue
            else:
                read = running.task
            found = await self._join(read)
            break
        if len(found) > cap:
            raise TooManyDocumentsError(TOO_MANY_MESSAGE)
        return found

    @staticmethod
    def _usable(cached: _Cached, now: float, fallback: bool) -> bool:
        """Whether a finished read may be reused now: for everyone the 30 seconds of
        :data:`CACHE_SECONDS` from its start, and a read that took longer than that while it is
        asked for (:data:`LONG_READ_IDLE_S`); for the fallback it must have ended at
        most :data:`FALLBACK_ENDED_MAX_AGE_S` ago and begun at most
        :data:`FALLBACK_STARTED_MAX_AGE_S` ago (the cache keeps a set for the start bound, see
        ``_read_and_cache``)."""
        if not fallback:
            return now - cached.at < CACHE_SECONDS or (
                cached.long
                and now - cached.asked < LONG_READ_IDLE_S
                and now - cached.at < LONG_READ_MAX_AGE_S
            )
        return (
            now - cached.ended < FALLBACK_ENDED_MAX_AGE_S
            and now - cached.at < FALLBACK_STARTED_MAX_AGE_S
        )

    def _start_read(self, key: _Key, cap: int) -> asyncio.Task[frozenset[int]]:
        busy = [k for k, running in self._reads.items() if k != key and not running.task.done()]
        if len(busy) >= MAX_RANGE_KEYS:
            _log.warning("Paperless: too many ranges are being read at once")
            raise TooManyRangesError("Too many number ranges are being read at once")
        # An empty context: the read outlives the caller that started it, so it must not keep that
        # caller's context variables (a request's owner, a render slot) alive.
        read = asyncio.get_running_loop().create_task(
            self._read_and_cache(key, cap), context=contextvars.Context()
        )
        self._seq += 1
        self._reads[key] = _Running(read, cap, self._seq, self._clock())
        read.add_done_callback(functools.partial(self._read_done, key))
        return read

    def _read_done(self, key: _Key, read: asyncio.Task[frozenset[int]]) -> None:
        """Forget a finished read, and consume its failure: nobody may be left to await it.

        The joiners (:meth:`_join`) may all be gone by then (cancelled), and a read that fails
        with nobody left to retrieve it would be logged as "exception was never retrieved"
        (tested). A read that was cancelled has no exception to retrieve, and asking for it
        would raise ``CancelledError`` out of this callback.
        """
        if not read.cancelled():
            read.exception()
        running = self._reads.get(key)
        if running is not None and running.task is read:
            del self._reads[key]

    async def _read_and_cache(self, key: _Key, cap: int) -> frozenset[int]:
        started = self._clock()  # the numbers are as old as the start of the read
        found = await self._read_assigned(key, cap)
        for expired in [
            k
            for k, c in self._cached.items()
            if started - c.at >= (LONG_READ_MAX_AGE_S if c.long else FALLBACK_STARTED_MAX_AGE_S)
        ]:
            del self._cached[expired]  # nobody may use it any more, so it need not stay
        while key not in self._cached and len(self._cached) >= MAX_RANGE_KEYS:
            del self._cached[min(self._cached, key=lambda k: self._cached[k].at)]  # the oldest
        ended = self._clock()
        self._cached[key] = _Cached(found, started, ended, asked=ended)
        return found

    @staticmethod
    async def _join(read: asyncio.Task[frozenset[int]]) -> frozenset[int]:
        """Await the shared read without owning it: cancelling this caller leaves it running.

        ``asyncio.wait`` never cancels what it waits for, and it leaves the read's exception to
        :meth:`_read_done`. ``asyncio.shield`` did the same job, but since CPython 3.14 it also
        hands the failure of a read whose callers were all cancelled to the loop's exception
        handler ("exception in shielded future"), so a failed read that nobody was waiting for
        any more was reported at ERROR level there and not on 3.12.
        """
        await asyncio.wait({read})  # a cancelled caller gets its CancelledError here
        if read.cancelled():
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)  # ended by ``aclose``
        failure = read.exception()
        if failure is None:
            return read.result()
        if isinstance(failure, PaperlessUnavailableError | TooManyDocumentsError):
            # A copy for each caller: the joiners of one read do not stack their tracebacks on
            # one shared instance, and no context is chained.
            raise type(failure)(*failure.args)
        raise failure

    async def _read_assigned(self, key: _Key, cap: int) -> frozenset[int]:
        """One read under the overall deadline."""
        found: frozenset[int] | None = None
        try:
            async with asyncio.timeout(self._read_deadline):
                found = await self._read_by_key(key, cap)
        except TimeoutError:
            pass
        if found is None:
            _log.warning("Paperless read of the numbers ran out of time")
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        return found

    async def _read_by_key(self, within: _Key, cap: int) -> frozenset[int]:
        found: list[int] = []
        cursor: int | None = None
        # ceil(cap / 1000) pages and two more, no more; a page whose count and rows disagree is
        # asked once more, so the bound on *requests* is twice that.
        for _request in range(-(-cap // PAGE_SIZE) + 2):
            count, rows = await self._read_page(cursor, within)
            found.extend(rows)
            if len(found) + (count - len(rows)) > cap:  # the first answer: count > cap
                raise TooManyDocumentsError(TOO_MANY_MESSAGE)
            if _last_page(rows, within):
                return frozenset(found)
            cursor = rows[-1]
        raise _unexpected()  # still more after the most a consistent upstream can send

    async def _read_page(
        self, cursor: int | None, within: _Key = None, budget: _Budget | None = None
    ) -> tuple[int, list[int]]:
        """The count and rows of one answer, checked on their own.

        With ``within`` every row must lie inside the range, so a Paperless that ignores
        ``__gte`` or ``__lte`` is noticed at once. A ``budget`` is charged for each request,
        the repeat of a disagreeing answer included.
        """
        for _try in range(2):
            if budget is not None:
                budget.spend()
            _status, body = await self._get(DOCUMENTS, self._list_params(cursor, within))
            count = _count_of(body)
            rows = _asns_of(body, limit=PAGE_SIZE)
            if len(rows) == min(PAGE_SIZE, count):
                break
        else:
            raise _unexpected()  # a clamped, short or lying answer, twice
        ahead = cursor if cursor is not None else (within[0] - 1 if within is not None else -1)
        for asn in rows:
            if asn <= ahead or (within is not None and asn > within[1]):
                raise _unexpected()  # unsorted, repeated, not above the cursor, or outside
            ahead = asn
        return count, rows

    async def taken_among(self, numbers: Collection[int]) -> frozenset[int]:
        """Which of exactly these numbers a document carries **right now**; never cached.

        This is the check for a set of numbers a person has already seen (the preview of an ASN
        job): it asks Paperless about those numbers and nothing else, so it is cheap and as
        fresh as one request, where the cached range read may be 30 s old plus the time it took.

        The numbers are sorted, and neighbours at most :data:`TAKEN_SPAN_GAP` apart share a
        **span**. Each span is read by key with ``__gte``/``__lte`` of its first and last
        number, with the same per-answer checks as :meth:`assigned_asns` (rows against count,
        above the cursor, ascending, inside the span), one span after the other, and only the
        asked numbers are kept. A span that holds many assigned numbers between its ends costs a
        request per 1000 of them; all spans together may send at most
        :data:`TAKEN_MAX_REQUESTS` requests (a repeat of a disagreeing answer counts). When the
        numbers need more, or more spans than that, the check is refused with
        :class:`TooWideToCheckError` before it sends the request that would go over; it never
        returns a guess. Each request takes a gate slot and runs under the request deadline.

        What this does not cover: a document that gets one of the numbers after its span was read
        (the same "not a snapshot" the range read has, spec 10.5).

        Raises:
            TooWideToCheckError: too many spans, or too many assigned numbers between them.
            PaperlessUnavailableError: Paperless did not answer, or not consistently, or the
                client was closed.
            ValueError: a number is not an ASN, or there are more than
                :data:`TAKEN_MAX_NUMBERS` distinct numbers.
        """
        if not isinstance(numbers, Collection) or isinstance(numbers, str | bytes):
            raise ValueError("numbers must be a collection of ASNs")
        distinct: set[int] = set()
        for (
            number
        ) in numbers:  # never a copy of the whole collection: a range of billions stops here
            if not (_is_int(number) and 0 <= number <= ASN_MAX):
                raise ValueError("every number must be an ASN")
            distinct.add(number)
            if len(distinct) > TAKEN_MAX_NUMBERS:
                raise ValueError(f"at most {TAKEN_MAX_NUMBERS} numbers can be checked at once")
        wanted = sorted(distinct)
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        if not wanted:
            return frozenset()
        spans = [(wanted[0], wanted[0])]
        for number in wanted[1:]:
            low, high = spans[-1]
            if number - high <= TAKEN_SPAN_GAP:
                spans[-1] = (low, number)
            else:
                spans.append((number, number))
        if len(spans) > TAKEN_MAX_REQUESTS:
            raise TooWideToCheckError("the numbers are too wide to check one by one")
        asked = frozenset(wanted)
        budget = _Budget(TAKEN_MAX_REQUESTS)
        taken: set[int] = set()
        for span in spans:
            cursor: int | None = None
            while True:
                _count, rows = await self._read_page(cursor, span, budget)
                taken.update(asn for asn in rows if asn in asked)
                if _last_page(rows, span):
                    break
                cursor = rows[-1]
        return frozenset(taken)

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
            low, high = _checked_range(within)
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

    async def barcode_prefix(
        self, *, gate_wait: float | None = None, read_within: float | None = None
    ) -> str | PrefixReading | None:
        """The prefix Paperless expects on a barcode, or ``None`` when it cannot be read.

        ``barcode_asn_prefix`` is a string when it was set in the Paperless admin. When it is
        empty, the environment variable decides: not named in ``externally_configured_variables``
        means the built-in ``ASN``, named means the value is not readable. A 403 (the token may
        not view the configuration), a 404 (an older Paperless), an answer without the key and
        a value that is no text are "cannot be checked" (``None``). A text the hub can never
        write (:data:`UNWRITABLE_PREFIX`) is read, but not returned: it is no prefix of any
        connection, so it is a mismatch and not "cannot be checked".

        ``gate_wait`` and ``read_within``: see :meth:`_get` (the caller bounds the wait for a
        gate slot and the read apart).
        """
        status, body = await self._get(
            CONFIG, [], soft=frozenset({403, 404}), gate_wait=gate_wait, read_within=read_within
        )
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
        if not isinstance(prefix, str):
            return None  # nothing is known about what Paperless reads
        return prefix if prefix_is_usable(prefix) else UNWRITABLE_PREFIX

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
