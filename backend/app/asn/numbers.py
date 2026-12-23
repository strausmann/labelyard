# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The four number sets and how a job picks from them (spec 10.2, 10.5, 10.7; ADR 0082).

- **assigned**: Paperless, read live by the caller; the function gets it as a set (fill gaps) or
  as the one highest number inside the series' range (continue), never both.
- **held** (stored in ``asn_reservations``): ``pending``, ``printed``, ``seen`` and ``lost``
  rows of the connection. ``released`` rows are free again and not held.
- **free**: everything inside the series' range that is neither of the two.

The picking functions are pure and bounded. A range may span ``10**10`` integers, so nothing here
builds the range, a set of it or a list of its free numbers: the work is proportional to the
numbers *taken* inside the range and to the *count* asked for, which has a hard upper bound
(``MAX_COUNT``, far above any sheet). Both functions return exactly ``count`` ascending numbers or
raise ``SeriesExhaustedError`` and return nothing, so a job never reserves part of its numbers.

Input rules, stated once:

- ``count`` 0 picks nothing and is not an error; a negative count or one above ``MAX_COUNT`` is a
  ``ValueError``.
- A range must satisfy ``1 <= from <= to <= MAX_RANGE_END`` (the hub never prints ASN 0 or
  below); anything else is a ``ValueError``. That the end stays inside Paperless' ASN space
  (4294967295) is the series validation's rule, not this module's.
- Numbers of 0 or below, and numbers outside the range, in ``assigned`` or ``held`` are ignored:
  they cannot fall inside the range.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.models.asn import ASN_HELD_STATES, AsnReservation

#: The largest end of a range the pure functions accept: well above the ASN space (a range wider
#: than that is a caller bug, and the series validation of Task 24 holds the real ceiling of
#: 4294967295), and the size the memory bound is shown on.
MAX_RANGE_END = 10**10
#: The most numbers one pick returns. A sheet holds a few hundred cells; the bound keeps a wrong
#: caller from building a list of ``10**10`` numbers out of a huge, empty range.
MAX_COUNT = 100_000


class SeriesExhaustedError(Exception):
    """The series' range has fewer free numbers than the job asks for (raised before any reserve).

    The text is fixed: it is what the person reads (spec 10.7, rule 4).
    """

    def __init__(self, *, requested: int, available: int) -> None:
        super().__init__("This series has no free numbers left")
        self.requested = requested
        self.available = available


def _check_range(rng: tuple[int, int]) -> tuple[int, int]:
    low, high = rng
    if not 1 <= low <= high <= MAX_RANGE_END:
        raise ValueError(f"range must satisfy 1 <= from <= to <= {MAX_RANGE_END}, not {rng}")
    return low, high


def _check_count(count: int) -> None:
    if isinstance(count, bool) or not isinstance(count, int):
        raise TypeError("count must be an integer")
    if not 0 <= count <= MAX_COUNT:
        raise ValueError(f"count must be between 0 and {MAX_COUNT}, not {count}")


def _taken_inside(numbers: Iterable[int], low: int, high: int) -> list[int]:
    return sorted({n for n in numbers if low <= n <= high})


def pick_fill_gaps(
    assigned: frozenset[int], held: frozenset[int], rng: tuple[int, int], count: int
) -> list[int]:
    """The ``count`` lowest free numbers of the range: real gaps first, then everything above.

    ``assigned`` is the connection's whole assigned set from Paperless (a number outside this
    series' range may belong to another series; it only matters where it lies inside this range),
    ``held`` the hub's reservations of the connection that count as taken.
    """
    low, high = _check_range(rng)
    _check_count(count)
    taken = _taken_inside(assigned | held, low, high)
    available = (high - low + 1) - len(taken)
    if count > available:
        raise SeriesExhaustedError(requested=count, available=available)
    picked: list[int] = []
    cursor = low
    for stop in (*taken, high + 1):
        picked.extend(range(cursor, cursor + min(stop - cursor, count - len(picked))))
        if len(picked) == count:
            break
        cursor = stop + 1
    return picked


def pick_continue(
    highest_assigned: int | None, held: frozenset[int], rng: tuple[int, int], count: int
) -> list[int]:
    """The ``count`` numbers after the highest number inside the range, or from ``range_from``.

    The highest is the greatest of the Paperless highest (read for this range only, so it needs
    one row and works at any archive size) and the held numbers inside the range; numbers outside
    the range are ignored. Gaps below the highest are not looked at.
    """
    if highest_assigned is not None and (
        isinstance(highest_assigned, bool) or not isinstance(highest_assigned, int)
    ):
        raise TypeError("highest_assigned is the one highest number (or None), not the whole set")
    low, high = _check_range(rng)
    _check_count(count)
    top = low - 1
    if highest_assigned is not None and low <= highest_assigned <= high:
        top = highest_assigned
    top = max([top, *_taken_inside(held, low, high)])
    available = high - top
    if count > available:
        raise SeriesExhaustedError(requested=count, available=available)
    return list(range(top + 1, top + 1 + count))


async def held_numbers(
    session: AsyncSession, connection_id: str, rng: tuple[int, int]
) -> frozenset[int]:
    """The numbers of this connection the hub holds inside the range, whatever their series.

    ``pending``, ``printed``, ``seen`` and ``lost``: a printed label may exist, a ``seen`` number
    stays taken also when its document is deleted in Paperless later, a lost number is never
    reused. A ``released`` row is free again. The read is bounded by the number of rows, not by the
    size of the range.
    """
    low, high = _check_range(rng)
    result = await session.execute(
        select(col(AsnReservation.number)).where(
            col(AsnReservation.connection_id) == connection_id,
            col(AsnReservation.state).in_(ASN_HELD_STATES),
            col(AsnReservation.number).between(low, high),
        )
    )
    return frozenset(result.scalars().all())
