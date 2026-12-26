# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The number list of the ASN preview as typed runs (spec 10.1; ADR 0082).

The backend gives *runs of neighbouring numbers* and an open tail, never a sentence. The display
text, for example ``ASN00107, 00112, 00118-00121, then from 00461`` and its German form, is
composed by the frontend from these fields plus the label head and the padding of the series
(Lingui cannot translate a sentence the server built). How two or three neighbours are written is
presentation too: a run is always one ``(first, last)`` here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.asn.text import check_number


@dataclass(frozen=True, slots=True)
class NumberRun:
    """Neighbouring numbers ``first`` to ``last``, both included (one number: ``first == last``)."""

    first: int
    last: int

    def __post_init__(self) -> None:
        check_number(self.first)
        check_number(self.last)
        if self.last < self.first:
            raise ValueError(f"number run must be ordered, not {self.first} to {self.last}")

    @property
    def size(self) -> int:
        return self.last - self.first + 1


@dataclass(frozen=True, slots=True)
class NumberRuns:
    """What the API returns for a list of numbers: the runs, ascending, and an optional open tail.

    ``open_from`` means "and then everything from this number on" (the part above the highest
    number of a ``continue`` preview); ``None`` is no open tail. The runs are a tuple, so a caller
    cannot grow them.
    """

    runs: tuple[NumberRun, ...]
    open_from: int | None = None


def number_runs(numbers: Iterable[int], *, open_from: int | None = None) -> NumberRuns:
    """The numbers as ascending runs of neighbours; input order and duplicates do not matter.

    ``[107, 112, 118, 119, 120, 121]`` is the runs ``107``, ``112`` and ``118`` to ``121``; with
    ``open_from=461`` the open tail is ``461``. An empty list is no run. A number that is no ASN
    the hub could print (below 1, above 4294967295, or not an integer) is refused.
    """
    runs: list[NumberRun] = []
    for number in sorted(set(numbers)):
        check_number(number)
        if runs and number == runs[-1].last + 1:
            runs[-1] = NumberRun(runs[-1].first, number)
        else:
            runs.append(NumberRun(number, number))
    if open_from is not None:
        check_number(open_from)
        if runs and open_from <= runs[-1].last:
            # "and then everything from here on" at or below the list says the opposite of it
            raise ValueError(
                f"open_from {open_from} must lie above the last number {runs[-1].last}"
            )
    return NumberRuns(runs=tuple(runs), open_from=open_from)
