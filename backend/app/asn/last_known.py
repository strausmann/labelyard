# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The last known numbers of a series, for the page that says "Paperless is not answering".

Mockup p4-07b (``down``) shows the numbers of the last check with their time while Paperless is
down. This is that memory, and nothing more.

**What it is.** The assigned numbers of a series' range exactly as one complete read of
Paperless answered them, and the time of that read, per (connection, series). Process memory
only: nothing is written to the database or to a file, a restart forgets it, and the number of
entries is bounded (:data:`LAST_KNOWN_PER_CONNECTION` for a connection, :data:`LAST_KNOWN_MAX` in
all; the oldest read goes first). A read is kept only for
the client that is the connection's current one, and the entry holds that client weakly.

**What it is not.** It is **display only**. It answers the one question "what did the numbers page
last see", and only :func:`app.asn.service.numbers_of_series` asks it, only after a read of
Paperless failed. No preview, no job, no retry, no mark-lost and no release ever reads it: a
number is chosen, printed or freed on the word of Paperless asked right now, never on a memory
(``test_asn_last_known_guard.py`` fails when any other function calls :meth:`LastKnown.recall`).
The hub's own held numbers are not stored here either: they change in the hub itself (a job
reserves, a person marks a number lost), so the page reads them from the database each time it
shows these numbers, and a number the hub holds by now is never shown as free.

**When it is dropped.** A memory is only used while it still describes what it was read from; a
change drops it, and every one of these also drops it when it is checked, not only when the
change is announced, so a missed announcement cannot bring back a wrong set:

* the connection's address, token or timeout changes (the holder builds a new client: the entry
  names the client it was read with, :meth:`recall` compares identity), or the connection is
  removed (:meth:`forget_connection`, called when the client is retired);
* the series is deleted (:meth:`forget_series`; a series that is gone is never asked for);
* the series' range changes (the entry names the range it was read for).
"""

from __future__ import annotations

import weakref
from collections import OrderedDict
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

#: The most series the store remembers **per connection**: the most series a connection can hold
#: (``asn.series.MAX_SERIES_PER_CONNECTION``, 16), so a connection with all its series loses none,
#: and the number of range reads a Paperless client keeps cached itself. A connection over its
#: bound drops its own oldest read, never another connection's (review 28a re-review, M4).
LAST_KNOWN_PER_CONNECTION: Final = 16
#: The most the store remembers **in all**, whatever the number of connections. The entry of a read
#: the client still caches shares its set, so the store costs nothing more for it; a read the
#: client has dropped is held here alone, and at the cap of 100,000 numbers a read is a few
#: megabytes, so this bound is what keeps the store small: the oldest read of all goes first.
LAST_KNOWN_MAX: Final = 4 * LAST_KNOWN_PER_CONNECTION

_Key = tuple[str, UUID]


@dataclass(frozen=True, slots=True)
class Known:
    """What one complete read answered: the assigned numbers of the range and when it was read."""

    assigned: frozenset[int]
    read_at: datetime


@dataclass(frozen=True, slots=True)
class _Entry:
    #: The client the numbers were read with: a new client is a new Paperless. Weak, so a retired
    #: client (with its range cache) is freed although its entry is still waiting to be dropped.
    client: weakref.ReferenceType[object]
    rng: tuple[int, int]
    numbers: frozenset[int]  # the object the read answered (shared), or a copy of a mutable one
    read_at: datetime


class LastKnown:
    """The bounded memory of the last complete read of each series. See the module text.

    ``current_client`` answers which client the holder uses for a connection now (``None``: there
    is none): a read of any other client is refused, so a slow read of a retired client never
    writes over what the new one remembers.
    """

    def __init__(self, current_client: Callable[[str], object | None]) -> None:
        self._current = current_client
        self._entries: OrderedDict[_Key, _Entry] = OrderedDict()

    def __len__(self) -> int:
        return len(self._entries)

    def remember(
        self,
        connection_id: str,
        series_id: UUID,
        *,
        client: object,
        rng: tuple[int, int],
        assigned: Collection[int],
        read_at: datetime,
    ) -> bool:
        """Keep a complete read of ``rng``; ``False`` when it is refused.

        Refused: ``client`` is not the connection's current client (a retired one answering late).
        A ``frozenset`` is kept as it is (it cannot change, and the client's own cache holds the
        same object for its 30 s), any other collection is copied, so a caller's later change is
        never seen. Nothing is copied or sorted for a repeat of the same read (the numbers page
        asks on every request, also when the client answers from its cache: review 28a, M3).

        ``read_at`` is when the read began (the hub's clock); an answer served from the client's
        cache is at most 30 s older, after a long read its duration and a minute.
        """
        if self._current(connection_id) is not client:
            return False
        key = (connection_id, series_id)
        numbers = assigned if isinstance(assigned, frozenset) else frozenset(assigned)
        self._entries[key] = _Entry(weakref.ref(client), rng, numbers, read_at)
        self._entries.move_to_end(key)
        own = [k for k in self._entries if k[0] == connection_id]  # oldest first
        for oldest in own[: max(0, len(own) - LAST_KNOWN_PER_CONNECTION)]:
            del self._entries[oldest]  # this connection's own oldest, nobody else's
        while len(self._entries) > LAST_KNOWN_MAX:
            self._entries.popitem(last=False)  # the oldest read of all
        return True

    def recall(
        self, connection_id: str, series_id: UUID, *, client: object, rng: tuple[int, int]
    ) -> Known | None:
        """The last complete read of the series, or ``None`` when there is none or it no longer
        describes this client and this range (it is dropped then).

        **Only the numbers page asks this, and only after a read of Paperless failed** (module
        text). A caller that needs numbers to act on reads Paperless.
        """
        key = (connection_id, series_id)
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.client() is not client or entry.rng != rng:
            del self._entries[key]
            return None
        return Known(entry.numbers, entry.read_at)

    def forget_connection(self, connection_id: str) -> None:
        """Drop every series of a connection (address, token or timeout changed, or it is gone)."""
        for key in [k for k in self._entries if k[0] == connection_id]:
            del self._entries[key]

    def forget_series(self, connection_id: str, series_id: UUID) -> None:
        """Drop one series (it was deleted, or its range changed)."""
        self._entries.pop((connection_id, series_id), None)
