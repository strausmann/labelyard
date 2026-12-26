# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The text of an ASN label (spec 10.1, 10.7): QR payload and the text beside it are the same.

``<instance prefix><zero-padded number>`` (``ASN00107``), or with a series marker
``<instance prefix>-<marker>-<zero-padded number>`` (``ASN-GEM-20107``). Paperless strips the
instance prefix by length, removes every non-digit from the rest and parses an integer, so the
digits of a label belong to the number only: a marker holds the capital letters A to Z, the
hyphens are harmless, and a digit inside the instance prefix is harmless too because the prefix
is cut off first.
"""

from __future__ import annotations

import re

#: The largest ASN Paperless stores (an unsigned 32-bit integer); the smallest the hub hands out
#: is 1 (a number of 0 or below is never a label).
MAX_NUMBER = 4_294_967_295
MIN_PADDING = 3
MAX_PADDING = 10
_MARKER = re.compile(r"[A-Z]{0,8}")
_MARKER_INPUT = re.compile(r"[A-Za-z]{0,8}")


def check_number(number: int) -> None:
    """Refuse an integer that is no ASN the hub could print (below 1 or above ``MAX_NUMBER``)."""
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError("an ASN number is an integer")
    if not 1 <= number <= MAX_NUMBER:
        raise ValueError(f"number must be between 1 and {MAX_NUMBER}, not {number}")


def check_marker(marker: str) -> None:
    """Refuse a marker of anything but up to eight capital letters A to Z (the stored form)."""
    if _MARKER.fullmatch(marker) is None:
        raise ValueError("marker must be up to eight ASCII letters and hold no digit")


def normalise_marker(marker: str) -> str:
    """The stored form of a typed marker: up to eight ASCII letters in either case, upper-cased.

    Only ASCII letters qualify, checked before the case changes (``ß`` would become ``SS``).
    """
    if _MARKER_INPUT.fullmatch(marker) is None:
        raise ValueError("marker must be up to eight ASCII letters and hold no digit")
    return marker.upper()


def head(prefix: str, marker: str) -> str:
    """What precedes the number: the instance prefix, then ``-<marker>-`` when there is a marker."""
    if not prefix:
        raise ValueError("prefix must not be empty: the label text starts with it")
    check_marker(marker)
    return f"{prefix}-{marker}-" if marker else prefix


def padded(number: int, padding: int) -> str:
    """The number, zero-padded to ``padding`` digits (a wider number is not cut)."""
    check_number(number)
    if not MIN_PADDING <= padding <= MAX_PADDING:
        raise ValueError(f"padding must be between {MIN_PADDING} and {MAX_PADDING}")
    return f"{number:0{padding}d}"


def asn_text(prefix: str, marker: str, number: int, padding: int) -> str:
    """The text and QR payload of one ASN label; it always starts with the instance prefix."""
    return f"{head(prefix, marker)}{padded(number, padding)}"
