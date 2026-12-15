# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The lines of a Kept label: pure rules, no network (1.9.0 P4, #173, ADR 0081).

The agreed container label (QL 62 mm, ``qr_three_lines``) shows three lines: the thing's name
large, its brand and model, and ``Kept <code>``. A place prints its name, its path and the code;
a thing prints its name, brand and model, and where it is. The QR code is no line: it is the
item's ``/l/<code>`` address, built from the web address.

``qr_three_lines`` draws ``primary_id`` large, ``title`` medium and ``secondary[0]`` small, so
the three lines go to those fields in that order (:class:`LineMap`). The rules live here only:
the webhook (P5a) and the lookup both call these functions, and the frontend holds no copy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final, Literal

from app.integrations.kept.codes import printed_code

Kind = Literal["container", "place", "thing"]

#: Characters of one printed line. A label shows far less; this keeps a hostile or huge name
#: from reaching the renderer and the stored snapshot whole.
LINE_MAX: Final = 60

#: A leading "Box " (one word, then more text).
_LEADING_BOX: Final = re.compile(r"^box\s+(?=\S)", re.IGNORECASE)
#: A trailing size in brackets: two or three numbers joined by x or the multiplication sign,
#: with an optional unit.
_NUM: Final = r"\d+(?:[.,]\d+)?"
_DIMENSION_SUFFIX: Final = re.compile(
    rf"\s*\(\s*{_NUM}(?:\s*[x\xd7]\s*{_NUM}){{1,2}}\s*(?:mm|cm|m)?\s*\)\s*$",
    re.IGNORECASE,
)


def _bounded(text: str | None) -> str:
    """``text`` trimmed, white space collapsed and cut to :data:`LINE_MAX` characters."""
    return " ".join((text or "").split())[:LINE_MAX]


def clean_name_line(name: str) -> str:
    """``name`` without a leading "Box " and without a trailing size such as ``(14 x 18 cm)``.

    A rule never empties the line: "Box" alone and a name that is only a size stay as written
    (a leading "Box " still goes when a size follows it).
    """
    text = " ".join(name.split())
    without_size = _DIMENSION_SUFFIX.sub("", text)
    if without_size:
        text = without_size
    without_box = _LEADING_BOX.sub("", text)
    return without_box or text


def _code_line(code: str | None) -> str:
    return _bounded(f"Kept {printed_code(code)}") if code else ""


def container_lines(
    name: str, brand: str | None, model: str | None, code: str | None
) -> tuple[str, str, str]:
    """Name, ``brand model`` cleaned, ``Kept 7KQ-4MZ``. The place is left off on purpose."""
    # The rules apply to the model on its own (a leading "Box " starts the model, not the
    # brand) and to the joined text (a container without a brand starts with the model).
    cleaned_model = clean_name_line(model) if model else ""
    brand_model = clean_name_line(" ".join(part for part in (brand, cleaned_model) if part))
    return _bounded(name), _bounded(brand_model), _code_line(code)


def place_lines(name: str, path: str | None, code: str | None) -> tuple[str, str, str]:
    """Name, the path of the place, ``Kept <code>``."""
    return _bounded(name), _bounded(path), _code_line(code)


def thing_lines(
    name: str, brand_model: str | None, place_path: str | None, code: str | None
) -> tuple[str, str, str]:
    """Name, ``brand model`` cleaned, where the thing is (the code is the QR code's job)."""
    del code
    return (
        _bounded(name),
        _bounded(clean_name_line(brand_model or "")),
        _bounded(place_path),
    )


@dataclass(frozen=True)
class LineMap:
    """Which label field each of the three lines goes to, for one kind of item."""

    kind: Kind
    content_type: str = "qr_three_lines"
    line_1: str = "primary_id"
    line_2: str = "title"
    line_3: str = "secondary"

    def apply(self, lines: tuple[str, str, str]) -> dict[str, Any]:
        """The label fields of ``lines``; an empty line is left empty (``None`` or no entry)."""
        one, two, three = lines
        fields: dict[str, Any] = {self.line_1: one or None, self.line_2: two or None}
        fields[self.line_3] = (three,) if three else ()
        return fields


def line_map(kind: Kind) -> LineMap:
    """The line mapping of ``kind``: all three kinds use ``qr_three_lines`` today.

    Registered per kind so the layout catalogue (P6) can wrap each as a layout without a data
    migration (decision D12).
    """
    return LineMap(kind=kind)
