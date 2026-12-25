# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The lines of a Kept label: pure rules, no network (1.9.0 P4, #173, ADR 0081).

The agreed container label (QL 62 mm, ``qr_three_lines``) shows three lines: the thing's name
large, its brand and model, and ``Kept <code>``. A place prints its name, its path and the code;
a thing prints its name, the full place path and the code. The QR code is no line: it is the
item's ``/l/<code>`` address, built from the web address.

``qr_three_lines`` draws ``primary_id`` large, ``title`` medium and ``secondary[0]`` small, so
the three lines go to those fields in that order (:class:`LineMap`). The rules live here only:
the webhook (P5a) and the lookup both call these functions, and the frontend holds no copy.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from app.integrations.kept.codes import printed_code
from app.integrations.kept.glyphs import ELLIPSIS, PATH_SEPARATOR
from app.integrations.kept.path import fit_path
from app.schemas.kept_style import KeptKind
from app.sheets.text import strip_invisible

if TYPE_CHECKING:
    from app.schemas.label_data import KeptFacts

Kind = KeptKind

#: Characters of one printed line. A label shows far less; this keeps a hostile or huge name
#: from reaching the renderer and the stored snapshot whole.
LINE_MAX: Final = 60
#: A joined path is cut here (the plugin read the same bound).
TEXT_MAX: Final = 200

#: A leading "Box " (one word, then more text).
_LEADING_BOX: Final = re.compile(r"^box\s+(?=\S)", re.IGNORECASE)
#: A trailing size in brackets: two or three numbers joined by x or the multiplication sign,
#: with an optional unit.
_NUM: Final = r"\d+(?:[.,]\d+)?"
_DIMENSION_SUFFIX: Final = re.compile(
    rf"\s*\(\s*{_NUM}(?:\s*[x\xd7]\s*{_NUM}){{1,2}}\s*(?:mm|cm|m)?\s*\)\s*$",
    re.IGNORECASE,
)


#: The separator of a place path as a person reads it, and the steps a path shows (a thing sits
#: a few levels deep, never hundreds). One place for the lookup and the webhook (P5a).
PATH_MAX: Final = 12


def _bounded(text: str | None) -> str:
    """``text`` with white space collapsed, cut to :data:`LINE_MAX` characters ending in an
    ellipsis when it was longer."""
    clean = " ".join((text or "").split())
    return clean if len(clean) <= LINE_MAX else clean[: LINE_MAX - 1].rstrip() + ELLIPSIS


#: Control characters (``Cc``): a space on a label, never a glyph.
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean_line(text: str | None) -> str:
    """``text`` as one printed line, by the repo's text standard (``sheets.text``, #204).

    The bidi controls and invisible format characters go (one definition,
    :func:`~app.sheets.text.strip_invisible`), control characters become spaces, white space is
    collapsed, the text is NFC-normalised **after** every removal, and it is cut to
    :data:`LINE_MAX` characters ending in an ellipsis. The facts of a label use it; it is
    idempotent.
    """
    cleaned = _CONTROL.sub(" ", strip_invisible(text or ""))
    return _bounded(unicodedata.normalize("NFC", " ".join(cleaned.split())))


def join_path(steps: Sequence[str]) -> str:
    """The names of the place steps joined for reading; empty names are left out."""
    names = [name for step in steps[:PATH_MAX] if (name := " ".join(step.split()))]
    return PATH_SEPARATOR.join(names)[:TEXT_MAX]


def _steps(path: str | Sequence[str] | None) -> list[str]:
    if path is None:
        return []
    if isinstance(path, str):
        return [part for part in path.split(PATH_SEPARATOR) if part]
    return [part for part in path if part]


def _joined(path: str | Sequence[str] | None) -> str:
    if isinstance(path, str):
        return path
    return join_path(path or ())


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
    return f"Kept {printed_code(code)}" if code else ""


def container_lines(
    name: str, brand: str | None, model: str | None, code: str | None
) -> tuple[str, str, str]:
    """Name, ``brand model`` cleaned, ``Kept 7KQ-4MZ``. The place is left off on purpose.

    Only a container is cleaned (a leading "Box " and a size in brackets are the habit of how
    boxes are named); a place or thing name is printed as written.
    """
    # The rules apply to the model on its own (a leading "Box " starts the model, not the
    # brand) and to the joined text (a container without a brand starts with the model).
    cleaned_model = clean_name_line(model) if model else ""
    brand_model = clean_name_line(" ".join(part for part in (brand, cleaned_model) if part))
    return _bounded(name), _bounded(brand_model), _code_line(code)


def place_lines(
    name: str, path: str | Sequence[str] | None, code: str | None
) -> tuple[str, str, str]:
    """Name, the path of the place (a joined text or its steps), ``Kept <code>``."""
    return _bounded(name), _bounded(_joined(path)), _code_line(code)


def thing_lines(
    name: str,
    brand_model: str | None,
    place_path: str | Sequence[str] | None,
    code: str | None,
) -> tuple[str, str, str]:
    """Name, the full place path, ``Kept <code>`` (ADR 0091).

    The path is what Kept shows (``UG › Büro``): every step of ``place_path``, the
    location's name left out by the caller. A thing outside any place has an empty path and two
    lines. ``brand_model`` is accepted for symmetry with the container and is not printed.
    """  # noqa: RUF002
    del brand_model
    # Cut at the front, by characters: the last steps say most about where a thing is.
    where = fit_path(_steps(place_path), len, LINE_MAX, last_steps=PATH_MAX)
    return _bounded(name), where, _code_line(code)


def classic_lines(facts: KeptFacts) -> tuple[str, str, str]:
    """The three lines of the Classic style, the 1.9.0-rc.2 label (spec M11).

    A container ``(name, brand and model, Kept <code>)``, a place ``(name, path, Kept <code>)``,
    a thing ``(name, In <last step>, Kept <code>)``: the pre-ADR-0091 wording, kept for the
    labels already stuck on containers; the other styles show the full path. ``brand_model`` is
    read as it is (the facts cleaned it when they were built). A thing outside any place has no
    line 2. The facts' own cleaning (invisible characters, NFC) and the 12-step path cut are the
    only differences to rc.2, for hostile input.
    """
    name = _bounded(facts.name)
    code_line = _code_line(facts.code)
    if facts.kind == "container":
        return name, facts.brand_model or "", code_line
    if facts.kind == "place":
        return place_lines(name, facts.place_path, facts.code)
    steps = _steps(facts.place_path)
    where = _bounded(f"In {steps[-1]}") if steps else ""
    return name, where, code_line


def _present(lines: tuple[str, str, str]) -> list[str]:
    return [line for line in lines if line]


def content_type_for(lines: tuple[str, str, str]) -> str:
    """The content type that draws the lines that exist: three, two or one."""
    count = len(_present(lines))
    return {3: "qr_three_lines", 2: "qr_two_lines"}.get(count, "qr_one_line")


@dataclass(frozen=True)
class LineMap:
    """Which label field each of the three lines goes to, for one kind of item."""

    kind: Kind
    content_type: str = "qr_three_lines"
    line_1: str = "primary_id"
    line_2: str = "title"
    line_3: str = "secondary"

    def apply(self, lines: tuple[str, str, str]) -> dict[str, Any]:
        """The label fields of ``lines``, empty lines collapsed upward.

        The name stays first and the next line takes an empty one's place, so a label with fewer
        lines is drawn by a content type with fewer lines (:func:`content_type_for`).
        """
        present = _present(lines)
        fields: dict[str, Any] = {
            self.line_1: present[0] if present else None,
            self.line_2: present[1] if len(present) > 1 else None,
            self.line_3: (present[2],) if len(present) > 2 else (),
        }
        return fields


#: Lines each content type draws (a setting that asks for fewer than the item has is kept).
LINES_OF: Final = {"qr_only": 0, "qr_one_line": 1, "qr_two_lines": 2, "qr_three_lines": 3}


def fit_content_type(wanted: str, lines: tuple[str, str, str]) -> str:
    """The content type that draws the lines the item has (:func:`content_type_for`).

    A ``wanted`` type that asks for fewer lines than the item has is kept: an admin who chose
    fewer lines gets them.
    """
    fitting = content_type_for(lines)
    return fitting if LINES_OF.get(wanted, 3) >= LINES_OF[fitting] else wanted


def line_map(kind: Kind) -> LineMap:
    """The line mapping of ``kind``: all three kinds use ``qr_three_lines`` today.

    Registered per kind so the layout catalogue (P6) can wrap each as a layout without a data
    migration (decision D12).
    """
    return LineMap(kind=kind)


#: Where line 2 of each kind comes from (line 1 is always the name, line 3 the code).
_SECOND_LINE_SOURCE: Final = {
    "container": "brand_model",
    "place": "place_path",
    "thing": "place_path",
}


def line_sources(kind: Kind, lines: tuple[str, str, str]) -> list[tuple[str, str, str | None]]:
    """``(line, source, value)`` of the QR code and the three lines, for the print dialog.

    The QR address is not known here (the lookup route sets it from the public web address), so
    its value is ``None``. An empty line has the value ``None``; the label itself collapses it
    upward (:meth:`LineMap.apply`), the dialog names what each position holds.
    """
    first, second, third = lines
    return [
        ("qr", "address", None),
        ("line_1", "name", first or None),
        ("line_2", _SECOND_LINE_SOURCE[kind], second or None),
        ("line_3", "code", third or None),
    ]
