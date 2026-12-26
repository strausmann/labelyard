# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The four number sets and how a job picks from them (spec 10.2, 10.5, 10.7; ADR 0082).

- **assigned**: Paperless, read live by the caller; the function gets it as a set (fill gaps) or
  as the one highest number inside the series' range (continue), never both.
- **held** (stored in ``asn_reservations``): ``pending``, ``printed``, ``seen`` and ``lost``
  rows of the connection. ``released`` rows are free again and not held.
- **free**: everything inside the series' range that is neither of the two.

The picking functions are pure and bounded. A range may span the whole ASN space (about four
billion integers), so nothing here builds the range, a set of it or a list of its free numbers:
the work is proportional to the numbers *taken* inside the range and to the *count* asked for,
which has a hard upper bound (``MAX_COUNT``, far above any sheet). Both functions return exactly
``count`` ascending numbers or raise ``SeriesExhaustedError`` and return nothing, so a job never
reserves part of its numbers.

Input rules, stated once:

- ``count`` 0 picks nothing and is not an error; a negative count or one above ``MAX_COUNT`` is a
  ``ValueError``.
- A range must satisfy ``1 <= from <= to <= MAX_RANGE_END``, the ASN space of Paperless (the hub
  never prints ASN 0 or below, and none above 4294967295); anything else is a ``ValueError``.
  The series table holds the same ceiling, so a stored range always passes.
- Numbers of 0 or below, and numbers outside the range, in ``assigned`` or ``held`` are ignored:
  they cannot fall inside the range. The one exception is the highest assigned number of
  ``pick_continue``: it is read for the range, so a value above the range is a caller bug.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.asn.text import MAX_NUMBER
from app.models.asn import ASN_HELD_STATES, AsnReservation

#: The largest end of a range: the largest number Paperless stores. One number space, shared with
#: the label text, the reservation CHECK and the series table.
MAX_RANGE_END = MAX_NUMBER
#: The most numbers one pick returns. A sheet holds a few hundred cells; the bound keeps a wrong
#: caller from building a list of ``10**10`` numbers out of a huge, empty range.
MAX_COUNT = 100_000


PickMode = Literal["fill_gaps", "continue"]


class SeriesExhaustedError(Exception):
    """The series' range has fewer free numbers than the job asks for (raised before any reserve).

    The text is fixed: it is what the person reads (spec 10.7, rule 4). ``available`` and ``mode``
    belong to the call that raised it: in ``continue`` a free gap below the highest number may
    exist while nothing is left above it, so whoever maps the error (the numbers route, the job)
    decides ``exhausted`` per mode and never from one flag.
    """

    def __init__(self, *, requested: int, available: int, mode: PickMode) -> None:
        super().__init__("This series has no free numbers left")
        self.requested = requested
        self.available = available
        self.mode = mode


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


def top_taken(taken: Iterable[int], rng: tuple[int, int]) -> int:
    """The highest number of ``taken`` inside the range; ``range_from - 1`` when none lies in it.

    The number after it is where the open tail of the range begins: everything above is free.
    """
    low, high = _check_range(rng)
    return max([low - 1, *_taken_inside(taken, low, high)])


def pick_fill_gaps(
    assigned: frozenset[int], held: frozenset[int], rng: tuple[int, int], count: int
) -> list[int]:
    """The ``count`` lowest free numbers of the range: real gaps first, then everything above.

    ``assigned`` is the assigned set of Paperless for this series' range (the caller reads it with
    ``assigned_asns(within=...)``; a bigger set does no harm, a number outside the range is
    ignored), ``held`` the hub's reservations of the connection that count as taken.
    """
    low, high = _check_range(rng)
    _check_count(count)
    taken = _taken_inside(assigned | held, low, high)
    available = (high - low + 1) - len(taken)
    if count > available:
        raise SeriesExhaustedError(requested=count, available=available, mode="fill_gaps")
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
    one row and works at any archive size) and the held numbers inside the range; held numbers
    outside the range are ignored. Gaps below the highest are not looked at. A Paperless highest
    *below* the range is ignored (nothing of this series exists yet); one *above* it is a
    ``ValueError``: the value is already limited to the range, so a number above it means the
    caller passed the global highest, and the series would start again at ``range_from``.
    """
    if highest_assigned is not None and (
        isinstance(highest_assigned, bool) or not isinstance(highest_assigned, int)
    ):
        raise TypeError("highest_assigned is the one highest number (or None), not the whole set")
    low, high = _check_range(rng)
    _check_count(count)
    if highest_assigned is not None and highest_assigned > high:
        raise ValueError(
            f"highest_assigned {highest_assigned} lies above the range {rng}: "
            "it must be the highest number inside the range"
        )
    top = low - 1
    if highest_assigned is not None and highest_assigned >= low:
        top = highest_assigned
    top = max([top, *_taken_inside(held, low, high)])
    available = high - top
    if count > available:
        raise SeriesExhaustedError(requested=count, available=available, mode="continue")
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
