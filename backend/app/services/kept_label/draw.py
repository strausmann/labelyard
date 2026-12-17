# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The drawing blocks every Kept label variant is made of (1.9.0 P5b, #551).

Whole-dot QR codes (never resampled, never shrunk: an address that does not fit its box is
refused), the bold code, the name wrapped to N lines ending in ``…``, the place path cut at the
front, and the measuring they need. Every text is cut by pixel width before it is drawn, so a
label never inks outside its box whatever the name holds.
"""

from __future__ import annotations

import enum
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw, ImageFont

from app.integrations.kept.codes import printed_code
from app.integrations.kept.path import fit_path
from app.printer_backends.exceptions import QrPayloadTooLongError
from app.schemas.label_data import KeptFacts
from app.services.fonts import load_truetype
from app.services.ql_layout import DOTS_PER_MM, INK_THRESHOLD, QR_MODULES, QrBox, build_box_qr
from app.services.spool_label.draw import BareQr, build_bare_qr, max_payload_bytes

ELLIPSIS: Final = "…"
#: More characters than any line can show at the smallest size: text beyond is cut before measuring.
TEXT_BOUND: Final = 200

_FONT_DIR: Final = Path(__file__).resolve().parents[2] / "page_render" / "fonts"
_MONO_BOLD: Final = _FONT_DIR / "IBMPlexMono-Bold.ttf"
_SANS_VARIABLE: Final = _FONT_DIR / "AtkinsonHyperlegibleNext-Variable.ttf"


def mm(value: float) -> int:
    """Millimetres as dots at 300 dpi."""
    return round(value * DOTS_PER_MM)


class Face(enum.Enum):
    """The three kinds of text on a Kept label; each has its own font."""

    CODE = "code"  # IBM Plex Mono Bold: the code leads, bold
    NAME = "name"  # Atkinson Hyperlegible Next Bold
    PATH = "path"  # Atkinson Hyperlegible Next Regular: path, brand and model


@lru_cache(maxsize=64)
def font(face: Face, size_px: int) -> ImageFont.FreeTypeFont:
    """The font of ``face`` at ``size_px`` (the variable sans gets its weight set once)."""
    if face is Face.CODE:
        return load_truetype(str(_MONO_BOLD), size_px)
    loaded = load_truetype(str(_SANS_VARIABLE), size_px)
    loaded.set_variation_by_axes([700 if face is Face.NAME else 400])
    return loaded


@lru_cache(maxsize=512)
def _renderable(face: ImageFont.FreeTypeFont, char: str) -> bool:
    """Whether ``face`` has a glyph for ``char``: its mask is not the font's missing-glyph box
    (the repo ships no broader fallback face, so coverage is checked, not guessed)."""
    if char.isspace():
        return True
    missing = face.getmask("\uffff")
    mask = face.getmask(char)
    return bool(mask.size != missing.size or bytes(mask) != bytes(missing))


def printable(text: str, face: ImageFont.FreeTypeFont) -> str:
    """``text`` with every run of characters ``face`` cannot draw (Arabic, emoji, ...) replaced
    by one ``?``: a visible substitute instead of an empty box. Invisible format characters
    (zero width space and joiners, direction marks) and variation selectors are dropped, not
    substituted. Do this before measuring."""
    out: list[str] = []
    for char in text:
        if unicodedata.category(char) == "Cf" or char in "\ufe0e\ufe0f":
            continue  # invisible format characters and variation selectors draw nothing
        if _renderable(face, char):
            out.append(char)
        elif not out or out[-1] != "?":
            out.append("?")
    return "".join(out)


def text_width(text: str, face: ImageFont.FreeTypeFont) -> int:
    """The width of ``text`` in whole dots, rounded up."""
    return int(face.getlength(text) + 0.999)


def line_height(face: ImageFont.FreeTypeFont) -> int:
    """The height of one line of ``face``: ascent plus descent."""
    ascent, descent = face.getmetrics()
    return int(ascent + descent)


def text_line(
    pen: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    face: ImageFont.FreeTypeFont,
    fill: int = 0,
) -> None:
    """Draw one line with its top-left corner at ``xy``, black (``fill`` 0) or, on a solid bar,
    white (255). Every text of a Kept label goes through here."""
    pen.text(xy, text, font=face, fill=fill, anchor="la")


def _fitting_prefix(text: str, face: ImageFont.FreeTypeFont, width: int, suffix: str = "") -> int:
    """Largest ``n`` with ``text[:n] + suffix`` no wider than ``width`` (binary search)."""
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if face.getlength(text[:mid].rstrip() + suffix) <= width:
            low = mid
        else:
            high = mid - 1
    return low


def _whole(text: str) -> str:
    """``text`` without a trailing joiner or variation selector a cut may have left."""
    return text.rstrip().rstrip("‍︎️")


def ellipsize(text: str, face: ImageFont.FreeTypeFont, width: int) -> str:
    """``text`` if it fits, else its longest prefix that fits with a trailing ``…``."""
    if face.getlength(text) <= width:
        return text
    cut = _fitting_prefix(text, face, width, ELLIPSIS)
    return _whole(text[:cut]) + ELLIPSIS


def wrap(text: str, face: ImageFont.FreeTypeFont, width: int, max_lines: int) -> list[str]:
    """``text`` as at most ``max_lines`` lines of at most ``width``; the last one ends in ``…``
    when text is left over. A word wider than a line is cut inside the word."""
    rest = " ".join(text.split())[: (max_lines + 1) * TEXT_BOUND]
    lines: list[str] = []
    while rest and len(lines) < max_lines:
        if len(lines) == max_lines - 1:
            lines.append(ellipsize(rest, face, width))
            break
        cut = _fitting_prefix(rest, face, width)
        if cut >= len(rest):
            lines.append(rest)
            break
        space = rest.rfind(" ", 0, cut + 1)
        cut = space if space > 0 else max(1, cut)
        lines.append(_whole(rest[:cut]))
        rest = rest[cut:].lstrip()
    return lines


@dataclass(frozen=True)
class TextLine:
    """One laid-out line: its text, font and the gap above it."""

    text: str
    face: ImageFont.FreeTypeFont
    gap: int = 0

    @property
    def height(self) -> int:
        return self.gap + line_height(self.face)


def block_height(lines: list[TextLine]) -> int:
    return sum(line.height for line in lines)


def block_width(lines: list[TextLine]) -> int:
    return max((text_width(line.text, line.face) for line in lines), default=0)


def paint_block(pen: ImageDraw.ImageDraw, x: int, y: int, lines: list[TextLine]) -> None:
    """Draw ``lines`` from the top-left corner ``(x, y)``, one below the other."""
    for line in lines:
        y += line.gap
        text_line(pen, (x, y), line.text, line.face)
        y += line_height(line.face)


def third_text(
    facts: KeptFacts, face: ImageFont.FreeTypeFont, width: int, *, last_steps: int | None = None
) -> str:
    """The third line of a Kept label: the path of a place or thing (cut at the front; only its
    ``last_steps`` final steps when given) or the brand and model of a container, at most
    ``width`` wide; empty when there is nothing to show."""
    if facts.kind == "container":
        return ellipsize(printable(facts.brand_model or "", face), face, width)
    steps = [printable(step, face) for step in facts.place_path[-12:]]
    return fit_path(steps, lambda s: int(face.getlength(s)), width, last_steps=last_steps)


def compose_text(
    facts: KeptFacts,
    *,
    sizes_px: tuple[int, int, int],
    width: int,
    name_lines: int,
    lines: int,
    gap: int,
    room: int | None = None,
) -> list[TextLine]:
    """The text block of a Kept label: the grouped code (bold, first), the name (up to
    ``name_lines`` lines, then ``…``) and, from three lines on, the path of a place or thing
    (cut at the front) or the brand and model of a container.

    ``lines`` is the variant's line count; ``room`` the height the block may take: the name
    gives up lines, then the third line goes, rather than ink beyond the label.
    """
    code_px, name_px, path_px = sizes_px
    code = TextLine(printed_code(facts.code), font(Face.CODE, code_px))
    name_face = font(Face.NAME, name_px)
    path_face = font(Face.PATH, path_px)
    third = third_text(facts, path_face, width) if lines >= 3 else ""
    for count in range(name_lines, 0, -1):
        block = [code]
        if lines >= 2 and facts.name:
            block += [
                TextLine(t, name_face, gap if i == 0 else 0)
                for i, t in enumerate(
                    wrap(printable(facts.name, name_face), name_face, width, count)
                )
            ]
        if third:
            block.append(TextLine(third, path_face, gap))
        if room is None or block_height(block) <= room:
            return block
    return [code]


def finish(canvas: Image.Image) -> Image.Image:
    """The 1-bit image the backends take (the same threshold as the QL layouts)."""
    return canvas.point(lambda v: 0 if v < INK_THRESHOLD else 255, "1")


def build_qr(payload: str, dots: int, *, quiet_across: int, quiet_along: int) -> Image.Image:
    """The QR symbol of ``payload`` at exactly ``dots`` dots per module, without a quiet zone.

    The box is sized for version 3 (the 37-character address); a shorter payload gets a
    smaller symbol at the same module size, a payload that needs more modules than the box
    holds is **refused** (``QrPayloadTooLongError``), never drawn smaller. The quiet zone is the
    caller's: ``quiet_across`` and ``quiet_along`` modules around the symbol inside its box.
    """

    def box(modules: int) -> QrBox:
        return QrBox(
            across=(modules + 2 * quiet_across) * dots,
            along=(modules + 2 * quiet_along) * dots,
            quiet_across=quiet_across,
            quiet_along=quiet_along,
        )

    image, module = build_box_qr(payload, box(QR_MODULES))
    if module < dots:
        raise QrPayloadTooLongError(
            length=len(payload.encode("utf-8")),
            max_bytes=max_payload_bytes(QR_MODULES * dots, dots),
        )
    if module > dots:  # a shorter payload: a smaller symbol, same module size
        image, module = build_box_qr(payload, box(image.width // module))
    return image


def build_code_qr(code: str, dots: int) -> BareQr:
    """The QR symbol of the bare six-character short code (version 1, 21 modules) at ``dots``
    dots per module: what the 9 and 6 mm tape carry (spec 8)."""
    bare = build_bare_qr(code, 21 * dots, dots)
    if bare is None or bare.module_px != dots:
        raise QrPayloadTooLongError(
            length=len(code.encode("utf-8")), max_bytes=max_payload_bytes(21 * dots, dots)
        )
    return bare


def build_tape_qr(payload: str, dots: int) -> Image.Image:
    """The QR symbol of ``payload`` on P-touch tape at exactly ``dots`` dots per module (no quiet
    zone): the smallest version that holds it, **refused** (``QrPayloadTooLongError``) when that
    is more than version 3 (29 modules, the 37-character address), never drawn smaller. The QL
    helper ``build_qr`` asks for 4 dots at least; tape runs at 4, 3 and 2."""
    edge = QR_MODULES * dots
    bare = build_bare_qr(payload, edge, dots)
    if bare is None:
        raise QrPayloadTooLongError(
            length=len(payload.encode("utf-8")), max_bytes=max_payload_bytes(edge, dots)
        )
    if bare.module_px > dots:  # a shorter payload: a smaller symbol, same module size
        bare = build_bare_qr(payload, bare.modules * dots, dots)
        assert bare is not None and bare.module_px == dots
    return bare.image
