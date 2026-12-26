# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The last known numbers of a series: process memory, bounded, dropped by every change that makes
them wrong (1.9.0 P4, #151, spec 10.5, mockup p4-07b ``down``).

The store holds the assigned numbers of a series' range exactly as one complete read answered them,
with the time of that read. It holds nothing else: what the hub itself holds is read from the
database when the numbers are shown, never from here.
"""

from __future__ import annotations

import gc
import weakref
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.asn.last_known import LAST_KNOWN_MAX, LAST_KNOWN_PER_CONNECTION, LastKnown

AT = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
RANGE = (20001, 20100)


class _Client:
    """Stands in for a Paperless client: only its identity matters."""


class _Holder:
    """Stands in for the connections holder: which client is current for a connection."""

    def __init__(self) -> None:
        self.clients: dict[str, object] = {}

    def current(self, connection_id: str) -> object | None:
        return self.clients.get(connection_id)

    def store(self) -> LastKnown:
        return LastKnown(self.current)


def _remember(
    store: LastKnown,
    connection: str,
    series: UUID,
    client: object,
    *,
    assigned: Collection[int] = (20001, 20002, 20050),
    read_at: datetime = AT,
) -> bool:
    return store.remember(
        connection, series, client=client, rng=RANGE, assigned=assigned, read_at=read_at
    )


def _fixture(*connections: str) -> tuple[LastKnown, _Holder, _Client]:
    """A store whose current client of every named connection is the one returned."""
    holder, client = _Holder(), _Client()
    for name in connections or ("archive",):
        holder.clients[name] = client
    return holder.store(), holder, client


def test_a_remembered_read_comes_back_exactly_with_the_time_of_the_read() -> None:
    store, _, client = _fixture()
    series = uuid4()
    assert _remember(store, "archive", series, client)
    known = store.recall("archive", series, client=client, rng=RANGE)
    assert known is not None
    assert known.assigned == frozenset({20001, 20002, 20050})
    assert known.read_at == AT


def test_nothing_is_known_before_a_read_and_for_another_series_or_connection() -> None:
    store, _, client = _fixture("archive", "other")
    series = uuid4()
    assert store.recall("archive", series, client=client, rng=RANGE) is None
    _remember(store, "archive", series, client)
    assert store.recall("archive", uuid4(), client=client, rng=RANGE) is None
    assert store.recall("other", series, client=client, rng=RANGE) is None


def test_a_new_client_means_a_changed_address_or_token_and_drops_the_numbers() -> None:
    """The holder builds a new client when the address, the token or the timeout changes; the
    numbers of the old one are not the numbers of that Paperless any more."""
    store, holder, old = _fixture()
    series = uuid4()
    _remember(store, "archive", series, old)
    new = _Client()
    holder.clients["archive"] = new
    assert store.recall("archive", series, client=new, rng=RANGE) is None
    # and it is gone, not only hidden: the old client does not bring it back
    assert len(store) == 0


def test_a_changed_range_drops_the_numbers() -> None:
    store, _, client = _fixture()
    series = uuid4()
    _remember(store, "archive", series, client)
    assert store.recall("archive", series, client=client, rng=(20001, 20200)) is None
    assert len(store) == 0


def test_forgetting_a_connection_drops_all_its_series_and_only_its() -> None:
    store, _, client = _fixture("archive", "business")
    one, two, other = uuid4(), uuid4(), uuid4()
    _remember(store, "archive", one, client)
    _remember(store, "archive", two, client)
    _remember(store, "business", other, client)
    store.forget_connection("archive")
    assert store.recall("archive", one, client=client, rng=RANGE) is None
    assert store.recall("archive", two, client=client, rng=RANGE) is None
    assert store.recall("business", other, client=client, rng=RANGE) is not None


def test_forgetting_a_series_drops_that_series_only() -> None:
    store, _, client = _fixture()
    one, two = uuid4(), uuid4()
    _remember(store, "archive", one, client)
    _remember(store, "archive", two, client)
    store.forget_series("archive", one)
    assert store.recall("archive", one, client=client, rng=RANGE) is None
    assert store.recall("archive", two, client=client, rng=RANGE) is not None


def test_a_connection_is_bounded_by_its_own_series_limit_and_its_oldest_read_goes() -> None:
    store, _, client = _fixture()
    series = [uuid4() for _ in range(LAST_KNOWN_PER_CONNECTION + 3)]
    for one in series:
        _remember(store, "archive", one, client)
    assert len(store) == LAST_KNOWN_PER_CONNECTION
    assert store.recall("archive", series[0], client=client, rng=RANGE) is None
    assert store.recall("archive", series[-1], client=client, rng=RANGE) is not None


def test_the_limits_are_the_series_limit_of_a_connection_and_four_times_that_in_all() -> None:
    from app.asn.series import MAX_SERIES_PER_CONNECTION

    assert LAST_KNOWN_PER_CONNECTION == MAX_SERIES_PER_CONNECTION
    assert LAST_KNOWN_MAX == 4 * LAST_KNOWN_PER_CONNECTION


def test_a_full_connection_never_evicts_the_reads_of_another_connection() -> None:
    """Review 28a re-review, M4: the bound was one for all, so a connection with all its series
    pushed the entries of a second connection out while their clients were alive and current;
    during an outage of the second the page then showed the message alone."""
    store, _, client = _fixture("archive", "other")
    mine = [uuid4() for _ in range(LAST_KNOWN_PER_CONNECTION)]
    for one in mine:
        _remember(store, "other", one, client)
    for _ in range(LAST_KNOWN_PER_CONNECTION + 5):  # the other connection reads more than it holds
        _remember(store, "archive", uuid4(), client)
    assert all(store.recall("other", s, client=client, rng=RANGE) is not None for s in mine)
    assert len(store) == 2 * LAST_KNOWN_PER_CONNECTION


def test_the_whole_store_is_bounded_too_and_the_oldest_read_of_all_goes() -> None:
    names = [f"c{i}" for i in range(6)]
    store, _, client = _fixture(*names)
    first = uuid4()
    _remember(store, "c0", first, client)
    for name in names:  # six connections with sixteen series each: ninety-six reads
        for _ in range(LAST_KNOWN_PER_CONNECTION):
            _remember(store, name, uuid4(), client)
    assert len(store) == LAST_KNOWN_MAX
    assert store.recall("c0", first, client=client, rng=RANGE) is None  # the very oldest


def test_a_newer_read_of_a_series_replaces_the_older_one_and_keeps_it_young() -> None:
    store, _, client = _fixture()
    first = uuid4()
    _remember(store, "archive", first, client, assigned=frozenset({1}))
    for _ in range(LAST_KNOWN_PER_CONNECTION - 1):
        _remember(store, "archive", uuid4(), client)
    _remember(store, "archive", first, client, assigned=frozenset({1, 2}))  # read again: young
    _remember(store, "archive", uuid4(), client)  # one over the bound: the oldest goes, not `first`
    known = store.recall("archive", first, client=client, rng=RANGE)
    assert known is not None and known.assigned == frozenset({1, 2})


def test_a_new_hub_knows_nothing_because_nothing_is_stored() -> None:
    """Process memory only: a restart is a new object."""
    old, holder, client = _fixture()
    series = uuid4()
    _remember(old, "archive", series, client)
    assert holder.store().recall("archive", series, client=client, rng=RANGE) is None


def test_the_read_is_copied_so_a_later_change_of_the_caller_s_set_changes_nothing() -> None:
    store, _, client = _fixture()
    series = uuid4()
    mine = {20001, 20002}
    _remember(store, "archive", series, client, assigned=mine)
    mine.add(20003)
    known = store.recall("archive", series, client=client, rng=RANGE)
    assert known is not None and known.assigned == frozenset({20001, 20002})


# ------------------------------------------------------- review 28a: M3 (identity) and M4 (client)
def test_the_same_read_answered_again_is_not_copied_again() -> None:
    """The client answers a repeat from its 30 s cache with the same frozenset object. Rebuilding
    a sorted copy of 100,000 numbers for it, on every request, is work for nothing (review 28a,
    M3): the entry keeps the object it was given, and the repeat only moves the time."""
    store, _, client = _fixture()
    series = uuid4()
    read = frozenset({20001, 20002, 20050})
    _remember(store, "archive", series, client, assigned=read)
    first = store.recall("archive", series, client=client, rng=RANGE)
    _remember(store, "archive", series, client, assigned=read, read_at=AT + timedelta(seconds=9))
    again = store.recall("archive", series, client=client, rng=RANGE)
    assert first is not None and again is not None
    assert again.assigned is read and first.assigned is read  # no copy at any point
    assert again.read_at == AT + timedelta(seconds=9)


def test_a_repeat_with_other_numbers_replaces_the_entry() -> None:
    store, _, client = _fixture()
    series = uuid4()
    _remember(store, "archive", series, client, assigned=frozenset({20001}))
    _remember(store, "archive", series, client, assigned=frozenset({20001, 20002}))
    known = store.recall("archive", series, client=client, rng=RANGE)
    assert known is not None and known.assigned == frozenset({20001, 20002})


def test_a_client_that_is_not_the_current_one_is_refused() -> None:
    """A slow read of the old client finishing after the address changed must not write an entry
    (it would replace a newer one of the new client, review 28a, M4)."""
    store, holder, old = _fixture()
    series = uuid4()
    new = _Client()
    holder.clients["archive"] = new
    assert _remember(store, "archive", series, new, assigned=frozenset({20001}))
    assert not _remember(store, "archive", series, old, assigned=frozenset({20002}))  # refused
    known = store.recall("archive", series, client=new, rng=RANGE)
    assert known is not None and known.assigned == frozenset({20001})  # the newer entry stands


def test_a_connection_that_is_gone_refuses_every_read() -> None:
    store, holder, client = _fixture()
    holder.clients.clear()
    assert not _remember(store, "archive", uuid4(), client)
    assert len(store) == 0


def test_the_entry_does_not_keep_a_retired_client_alive() -> None:
    """The entry names its client by a weak reference: a retired client (with its range cache) is
    freed although its entry has not been recalled or evicted yet (review 28a, M4)."""
    store, holder, client = _fixture()
    series = uuid4()
    _remember(store, "archive", series, client)
    probe = weakref.ref(client)
    del holder.clients["archive"]
    del client
    gc.collect()
    assert probe() is None  # nothing in the store holds it
    assert store.recall("archive", series, client=_Client(), rng=RANGE) is None
    assert len(store) == 0
