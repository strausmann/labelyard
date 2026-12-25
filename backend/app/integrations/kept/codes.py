# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The identifier forms of Kept: short codes, their links and the id forms (no network).

Kept gives every thing and place a permanent 6-character short ID of Crockford base32 (digits
and the letters without I, L, O and U), printed 3 + 3 around a hyphen (``7KQ-4MZ``). A person
types it in any case, with or without the hyphen, or scans a label whose QR code is a link
``<host>/l/<code>``; the host does not matter. A thing page is ``/t/<id>`` and a place page
``/p/<id>``. A thing id and a place id are both UUIDs, so a place keeps its kind in the hub's
own form ``place:<id>``.

The folding follows Kept's own reader of typed codes (``normaliseInputCode``): upper case,
white space and the hyphens (U+2010 to U+2015 included) dropped, ``O`` is ``0``, ``I`` and ``L``
are ``1``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal
from urllib.parse import unquote, urlsplit

#: A canonical short code (Kept's ``SHORT_CODE``).
_SHORT_CODE: Final = re.compile(r"[0-9A-HJKMNP-TV-Z]{6}")
_UUID: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_HYPHENS: Final = re.compile(r"[\s\u2010-\u2015-]+")
#: The last two segments of a label or page link: ``/l/<code>``, ``/t/<id>``, ``/p/<id>``.
_LINK_PATH: Final = re.compile(r"(?:^|/)(l|t|p)/([^/]+)/?$")
#: Longer text is no identifier (and is not worth parsing).
MAX_REFERENCE_LENGTH: Final = 2048

RefKind = Literal["code", "thing", "place"]


@dataclass(frozen=True)
class KeptRef:
    """What an identifier names: a short code, a thing id or a place id (all normalised)."""

    kind: RefKind
    value: str


def _fold(text: str) -> str | None:
    folded = _HYPHENS.sub("", text.upper()).replace("O", "0")
    folded = folded.replace("I", "1").replace("L", "1")
    return folded if _SHORT_CODE.fullmatch(folded) else None


def _link_path(text: str) -> str | None:
    """The path of ``text`` when it is an http(s) link or a path starting with ``/``."""
    try:
        if text.startswith("/"):
            return urlsplit(text, allow_fragments=False).path
        parts = urlsplit(text)
    except ValueError:
        return None
    return parts.path if parts.scheme in ("http", "https") and parts.netloc else None


def parse_reference(identifier: str) -> KeptRef | None:
    """The item ``identifier`` names, or ``None`` when it is none of Kept's forms."""
    text = identifier.strip()
    if not text or len(text) > MAX_REFERENCE_LENGTH:
        return None
    if (path := _link_path(text)) is not None:
        match = _LINK_PATH.search(unquote(path))
        if match is None:
            return None
        kind, segment = match.group(1), match.group(2)
        if kind == "l":
            code = _fold(segment)
            return KeptRef("code", code) if code else None
        if not _UUID.fullmatch(segment):
            return None
        return KeptRef("thing" if kind == "t" else "place", segment.lower())
    if _UUID.fullmatch(text):
        return KeptRef("thing", text.lower())
    if text.lower().startswith("place:") and _UUID.fullmatch(text[6:].strip()):
        return KeptRef("place", text[6:].strip().lower())
    code = _fold(text)
    return KeptRef("code", code) if code else None


def fold_short_code(value: str) -> str | None:
    """The 6 upper-case characters of a short code or an ``/l/<code>`` link, else ``None``.

    A thing or place link carries no short code and gives ``None``; see :func:`parse_reference`.
    """
    ref = parse_reference(value)
    return ref.value if ref is not None and ref.kind == "code" else None


def canonical_form(ref: KeptRef) -> str:
    """The form a hit's ``id`` takes: the code, a thing id, or ``place:<id>``."""
    return f"place:{ref.value}" if ref.kind == "place" else ref.value


def printed_code(code: str) -> str:
    """A short code as the label shows it: 3 + 3 around an ASCII hyphen (``7KQ-4MZ``).

    This is Kept's ``printedCode`` (``packages/shared/src/short-code.ts``) with U+002D instead of
    its non-breaking hyphen U+2011: Plex Mono and Atkinson have no glyph for U+2011 (spec 6).
    """
    return f"{code[:3]}-{code[3:]}" if len(code) == 6 else code


def page_path(ref: KeptRef) -> str:
    """The item's page below an address: ``/l/<code>``, ``/t/<id>`` or ``/p/<id>``."""
    if ref.kind == "code":
        return f"/l/{ref.value}"
    return f"/t/{ref.value}" if ref.kind == "thing" else f"/p/{ref.value}"
