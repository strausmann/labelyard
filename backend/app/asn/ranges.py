# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The number list of the ASN preview, written short (spec 10.1)."""

from __future__ import annotations

from collections.abc import Sequence

from app.asn.text import check_number, head, padded

_DASH = "\u2013"  # an en dash between the ends of a range
_MIN_RUN = 3  # three neighbours or more are a range; two are listed


def _runs(numbers: Sequence[int]) -> list[tuple[int, int]]:
    """Ascending, duplicate-free runs of neighbouring integers as ``(first, last)``."""
    runs: list[tuple[int, int]] = []
    for number in sorted(set(numbers)):
        check_number(number)
        if runs and number == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], number)
        else:
            runs.append((number, number))
    return runs


def compress(
    numbers: Sequence[int],
    *,
    prefix: str,
    marker: str,
    padding: int,
    open_from: int | None = None,
) -> str:
    """The numbers as one line: a list with runs of neighbours as ranges, and an open tail.

    ``[107, 112, 118, 119, 120, 121]`` reads ``ASN00107, 00112, 00118`` to ``00121`` (the ends of
    the last run joined by an en dash) and with ``open_from=461`` ends in ``, then from 00461``.
    Only the first number carries the prefix (and marker, ``ASN-GEM-20107, 20112``). The input
    order and duplicates do not matter. A run of three or more neighbours is written as a range,
    two neighbours are listed. ``open_from`` alone (no numbers) reads ``from ASN00461``; an empty
    list without an open tail is an empty string.
    """
    lead = head(prefix, marker)
    parts: list[str] = []
    for first, last in _runs(numbers):
        if last - first + 1 >= _MIN_RUN:
            parts.append(f"{padded(first, padding)}{_DASH}{padded(last, padding)}")
        else:
            parts.extend(padded(n, padding) for n in range(first, last + 1))
    if parts:
        parts[0] = lead + parts[0]
    text = ", ".join(parts)
    if open_from is None:
        return text
    tail = padded(open_from, padding)
    return f"{text}, then from {tail}" if text else f"from {lead}{tail}"
