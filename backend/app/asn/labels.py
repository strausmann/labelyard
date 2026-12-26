# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN label and its cell design (1.9.0 P4, #151, spec 10.1, mockups p4-07a and p4-07c).

One label is a QR code at the left and the same text beside it, large (mockup: about 3 mm high):
``ASN00107``, or with a series marker ``ASN-GEM-20107``. The QR code carries exactly that text
(Paperless strips its barcode prefix and reads the digits). The QR code is drawn here, locally,
never fetched from a service; nothing is imported from ``kept_label`` (that prints a Kept short
code).

**Why a design of its own.** The generic QR content types draw the QR code in the cell's content
box, which is the label minus an inset of 1.0 mm plus 0.3 times the corner radius: 22.5 x 7.1 mm
in the 25.4 x 10 mm cell of the A4 189-up sheet (L4731REV, radius 1.5 mm), with a quiet zone of
four modules inside it. In 7.1 mm the smallest symbol (version 1, 21 modules, 29 with the quiet
zone) gets 2 dots per module at 300 dpi and 5 at 600 dpi, both below ``sheet_min_module_px``
(0.25 mm: 3 dots at 300 dpi, 6 at 600). **The generic path does not refuse that**: it asks for
one dot per module only (``build_qr``, ``_qr_fits_at``) and would draw such an ASN label
silently, at 0.17 mm modules. The floor applies to the spool layouts, the swatch and the margin
QR, not to the generic QR types. So the ASN label has a cell design of its own, and **every place
that draws, fit-checks or previews a sheet cell sends a cell with the source ``paperless-asn``
here** (``app.sheets.cell_dispatch``), while the generic renderer refuses that source instead of
drawing it. The Kept ``qr_and_code`` cell draws 2 dots at 300 dpi on purpose, below the floor;
the ASN label does not follow it: **the floor is kept**, and the cell is drawn so that it is met
at 300 dpi.

**The text is cut by its parts, never by its digits.** A prefix may end in a digit (``ASN2``) and
a marker has none; a label that read its two lines off the last run of digits would turn
``ASN2`` + ``0000000107`` into ``ASN`` / ``20000000107``, a number of eleven digits. The label data
carries the head (``asn.text.head``) in ``title`` and the text in ``primary_id`` and
``qr_payload``; the number is what follows the head. A label without a head is set in one line.

**The design** (measured, ``test_asn_labels.py``, table in the task report):

* The box is the **label** (``label_w`` x ``label_h`` of the geometry, 25.4 x 10 mm) less a print
  safety inset of :data:`SAFE_INSET_MM` (0.5 mm) on every side: 24.4 x 9.0 mm, 288 x 106 dots at
  300 dpi, 576 x 213 at 600. The caller passes the label's size, not the generic content box.
* The QR code (error correction M, as everywhere in the hub) is drawn with a whole number of dots
  per module, the largest that fits the box height with a quiet zone of four modules; when that
  would fall below ``sheet_min_module_px`` the quiet zone shrinks to two modules (the rest of it is
  the blank label around the box, at least the inset), never the module. Below the floor even then
  the label is refused (:class:`AsnLabelDoesNotFitError`), never drawn smaller.
* Measured (``ASN00107``, ``ASN-GEM-20107``, ``ASN-ABCDEFGH-0000020107``): version 1 for the first
  two (up to 14 characters in byte mode, 20 in alphanumeric mode), version 2 for the third. At 300
  dpi 3 dots a module (0.254 mm) with four modules of quiet zone, at 600 dpi 7 dots (0.296 mm) for
  version 1 and 6 (0.254 mm) for version 2. Capitals, digits and hyphens are alphanumeric mode, so
  a text of up to 20 characters is version 1 and up to 38 is version 2. A text that needs version 4
  (a lower-case prefix of 32 characters, byte mode) does not meet the floor and is refused.
* The text sits to the right of the QR code, vertically centred, as large as fits up to a cap
  height of 3 mm and down to the 1.6 mm floor of the cell renderer. It is **never cut**: when one
  line does not fit at the floor, the number gets a line of its own below the head
  (``ASN-GEM-`` / ``20107``), and when that does not fit either the head is split after its last
  hyphen (``ASN-`` / ``ABCDEFGH-`` / ``0000020107``), the head lines in one size, the number
  largest. When even that does not fit the label is refused. There is **no length that always
  fits** (review 28a, I2): the answer depends on the prefix, the marker, the padding, the width of
  the letters and the resolution (ten capital ``A`` fit at 300 dpi and not at 600; a marker of
  eight ``W`` is refused with a short prefix). Real texts (``ASN``, ``ASN-GEM-``) fit at both. The
  remedy is a shorter prefix or marker. ``asn_series_fits`` tells the job before it reserves
  anything.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, Literal

import qrcode
import qrcode.constants
import qrcode.exceptions
from PIL import Image, ImageDraw

from app.asn.errors import AsnApiError
from app.asn.settle import ASN_CELL_SOURCE
from app.asn.text import asn_text
from app.asn.text import head as label_head
from app.models.asn import AsnSeries
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.schemas.label_data import LabelData
from app.sheets.cell_render import (
    MIN_CAP_HEIGHT_MM,
    cap_height_px,
    load_cell_font,
    min_font_px,
    qr_version,
    sheet_min_module_px,
)

#: The blank margin the cell keeps on every side (print placement tolerance, the rounded corners).
SAFE_INSET_MM: Final = 0.5
#: The cap height the text grows to at most (mockup p4-07c: about 3 mm).
MAX_CAP_MM: Final = 3.0
#: The gap between the QR code's quiet zone and the text.
TEXT_GAP_MM: Final = 0.6
#: The quiet zone in modules: four when the module floor allows it, two as the least.
QUIET_PREFERRED: Final = 4
QUIET_LEAST: Final = 2
#: The line gap of a two line text, in dots per 300 dpi.
_LINE_GAP_MM: Final = 0.4

#: The content type an ASN item stores (no content type of its own: the item is routed by its
#: source, ``paperless-asn``, never by this type).
ASN_CONTENT_TYPE: Final = "qr_one_line"
#: The size the widest digit of the active font is looked for at (relative widths only).
_PROBE_PX: Final = 100


class AsnLabelDoesNotFitError(ContentTypeDataMismatchError):
    """The label cannot be drawn in the cell without going below a floor or cutting the text.

    ``reason`` is ``qr`` (the QR code would need modules below ``sheet_min_module_px`` even with
    the least quiet zone) or ``text`` (the text does not fit at the cap height floor, in one line
    or in two).

    A :class:`ContentTypeDataMismatchError` like ``QrDoesNotFitError``, so the layers between the
    cell and the route treat it as a refusal of the content and never as a defect (it is **not** a
    ``ValueError``: ``retry_sheet_page``'s callers turn every ``ValueError`` into "the stored page
    is not valid"). The ASN job and the retry answer it with :func:`refusal`.
    """

    def __init__(self, reason: Literal["qr", "text"], text: str) -> None:
        self.reason = reason
        super().__init__(
            content_type=ASN_CONTENT_TYPE,
            missing_fields=("qr_payload",) if reason == "qr" else ("primary_id",),
        )
        # The text of the label is left out of the message on purpose (review 28a, N4): a log line
        # of the error must not print a label's text, and the caller knows it anyway.
        del text
        self.args = (f"the ASN label does not fit the cell: {reason}",)


#: ``reason`` of :class:`AsnLabelDoesNotFitError` -> the registered code (``app.asn.errors``).
REFUSAL_CODES: Final[dict[str, str]] = {
    "qr": "asn_label_qr_too_small",
    "text": "asn_label_text_too_long",
}


def refusal(error: AsnLabelDoesNotFitError) -> AsnApiError:
    """The 422 answer for a label that does not fit: its own code and fixed text per reason."""
    return AsnApiError(REFUSAL_CODES[error.reason])


@dataclass(frozen=True, slots=True)
class TextLine:
    """One line of the text beside the QR code and the font size (dots) it is set in."""

    text: str
    size_px: int


@dataclass(frozen=True, slots=True)
class CellPlan:
    """How one ASN label is drawn in a cell: the decisions, measured in dots."""

    text: str
    dpi: int
    width_px: int
    height_px: int
    inset_px: int
    version: int
    modules: int  # modules per side of the symbol, without the quiet zone
    module_px: int
    quiet_modules: int
    lines: tuple[TextLine, ...]
    text_x: int

    @property
    def qr_px(self) -> int:
        """Edge of the symbol itself, without the quiet zone."""
        return self.modules * self.module_px

    @property
    def module_mm(self) -> float:
        return self.module_px * 25.4 / self.dpi


def asn_label(prefix: str, series: AsnSeries, number: int) -> LabelData:
    """The label data of one number: QR payload and text are the same ``asn_text`` (so they start
    with the instance ``prefix``), and the head (``asn.text.head``) is in ``title``, so the cell is
    set by the parts of the text and never by its digits. Rendered locally by
    :func:`render_asn_cell`; it is the item's stored label (content type
    :data:`ASN_CONTENT_TYPE`, source ``paperless-asn``).

    Takes the prefix, not a connection view (re-review 28a, P6): the listing that gives a view
    starts background probes, and the job builds its text from the prefix it checked
    (``ConfirmedPrefix.configured``), never from a second read."""
    text = asn_text(prefix, series.marker, number, series.padding)
    return LabelData(
        source_app=ASN_CELL_SOURCE,
        title=label_head(prefix, series.marker),
        primary_id=text,
        qr_payload=text,
    )


def _mismatch(field: str) -> ContentTypeDataMismatchError:
    return ContentTypeDataMismatchError(content_type=ASN_CONTENT_TYPE, missing_fields=(field,))


def label_parts(data: LabelData) -> tuple[str, str]:
    """``(head, number)`` of an ASN label: the head is ``title``, the number is what follows it.

    The QR payload and the printed text are one text, and the head is its start. A label without a
    head (``title`` empty) has no known split: ``("", text)``, set in one line. Raises
    :class:`ContentTypeDataMismatchError` for a label that is not one (the texts differ, the head
    is not the start of the text, the rest is not digits).

    The head in ``title`` is load-bearing (re-review 28a, N5): it is how the cell is cut by its
    parts and never by its digits. A stored cell written without a title (none exists before
    1.9.0, and the job always writes it) is a one-line label **by design**, not a defect: it is
    drawn, checked and retried at another resolution the same way, and a text that needs the two
    line layout is refused instead of being guessed apart.
    """
    text = data.qr_payload or ""
    if not text or data.primary_id != text:
        raise _mismatch("qr_payload")
    head = data.title or ""
    if not head:
        return "", text
    number = text[len(head) :]
    if not text.startswith(head) or not (number.isascii() and number.isdigit()):
        raise _mismatch("title")
    return head, number


def widest_digit() -> str:
    """The digit the active font sets widest (the bundled font has one width for all ten, then
    ``0``; ``LABELYARD_PDF_FONT`` can name a font with proportional digits)."""
    font = load_cell_font(_PROBE_PX)
    return max("0123456789", key=font.getlength)


def longest_number_digits(series: AsnSeries) -> int:
    """The most digits a number of the series is written with: its padding, or more for a range
    that reaches a wider number (``padded`` never cuts)."""
    return max(series.padding, len(str(series.range_to)))


def _mm(value: float, dpi: int) -> int:
    return max(1, round(value / 25.4 * dpi))


def _version_modules(version: int) -> int:
    return 17 + 4 * version


def _module_for(version: int, height_px: int, floor: int) -> tuple[int, int] | None:
    """``(module_px, quiet_modules)``: the largest whole-dot module that fits the height with the
    preferred quiet zone, else with the least; ``None`` when either is below ``floor``."""
    modules = _version_modules(version)
    for quiet in (QUIET_PREFERRED, QUIET_LEAST):
        module = height_px // (modules + 2 * quiet)
        if module >= floor:
            return module, quiet
    return None


def _settings(head: str, number: str) -> list[list[str]]:
    """The ways to set ``head`` + ``number``, fewest lines first: one line; the head above the
    number (``ASN-GEM-`` / ``20107``); the head split after its last hyphen (``ASN-`` / ``GEM-`` /
    ``20107``). The number is always a line of its own, so it stays the large part. Where the
    text is cut is decided by the parts, never by looking for digits."""
    options = [[head + number]]
    if not head or not number:
        return options
    options.append([head, number])
    cut = head.rstrip("-").rfind("-")
    if cut >= 0:
        options.append([head[: cut + 1], head[cut + 1 :], number])
    return options


def _fit_size(text: str, room: int, cap_max_px: int, floor_px: int) -> int | None:
    """The largest font size whose cap height is at most ``cap_max_px`` and whose line fits
    ``room``; ``None`` when even ``floor_px`` does not fit."""
    best: int | None = None
    size = max(floor_px, 1)
    while size <= floor_px * 8:
        font = load_cell_font(size)
        if font.getlength(text) > room:
            break  # the width only grows with the size
        if best is not None and cap_height_px(font) > cap_max_px:
            break
        best = size
        size += 1
    return best


def plan_cell(head: str, number: str, width_px: int, height_px: int, dpi: int) -> CellPlan:
    """Decide how the text ``head`` + ``number`` is drawn in a label of ``width_px`` x
    ``height_px`` dots at ``dpi``.

    Raises :class:`AsnLabelDoesNotFitError` rather than go below the module floor or cut the text.
    """
    text = head + number
    inset = _mm(SAFE_INSET_MM, dpi)
    inner_w, inner_h = width_px - 2 * inset, height_px - 2 * inset
    version = qr_version(text)
    if version is None or inner_h < 1:
        raise AsnLabelDoesNotFitError("qr", text)
    chosen = _module_for(version, inner_h, sheet_min_module_px(dpi))
    if chosen is None:
        raise AsnLabelDoesNotFitError("qr", text)
    module, quiet = chosen
    modules = _version_modules(version)
    block = (modules + 2 * quiet) * module  # the symbol with its quiet zone, in dots
    text_x = inset + block + _mm(TEXT_GAP_MM, dpi)
    room = inner_w - (text_x - inset)
    cap_max = max(1, math.ceil(MAX_CAP_MM / 25.4 * dpi))
    floor = min_font_px(dpi)
    lines: tuple[TextLine, ...] | None = None
    for option in _settings(head, number):
        lines = _set_lines(option, room, cap_max, floor, inner_h, _mm(_LINE_GAP_MM, dpi))
        if lines is not None:
            break
    if lines is None:
        raise AsnLabelDoesNotFitError("text", text)
    return CellPlan(
        text, dpi, width_px, height_px, inset, version, modules, module, quiet, lines, text_x
    )


def _set_lines(
    parts: list[str], room: int, cap_max: int, floor: int, inner_h: int, gap: int
) -> tuple[TextLine, ...] | None:
    """``parts`` as lines of the largest size that fits (the head lines share one size, the
    number, the last part, has its own), or ``None`` when one does not fit at the floor or the
    stack is taller than the box."""
    if room <= 0:
        return None
    sizes = [_fit_size(part, room, cap_max, floor) for part in parts]
    if any(size is None for size in sizes):
        return None
    fitted = [size for size in sizes if size is not None]
    if len(parts) > 1:
        shared = min(fitted[:-1])  # the head lines look alike
        fitted = [*([shared] * (len(parts) - 1)), fitted[-1]]
    lines = tuple(TextLine(p, s) for p, s in zip(parts, fitted, strict=True))
    stacked = sum(cap_height_px(load_cell_font(line.size_px)) for line in lines)
    if stacked + gap * (len(lines) - 1) > inner_h:
        return None
    return lines


def asn_cell_fits(head: str, number: str, width_px: int, height_px: int, dpi: int) -> bool:
    """Whether :func:`render_asn_cell` can draw ``head`` + ``number`` in this label."""
    try:
        plan_cell(head, number, width_px, height_px, dpi)
    except AsnLabelDoesNotFitError:
        return False
    return True


def asn_series_fits(head: str, digits: int, width_px: int, height_px: int, dpi: int) -> bool:
    """Whether **every** number of a series with this ``head`` and up to ``digits`` digits can be
    drawn, asked before anything is reserved.

    The question is asked with the widest digit of the active font, repeated: with the bundled
    font all digits are one width and the length decides, but ``LABELYARD_PDF_FONT`` can name a
    font with proportional digits, and then another number of the same length is wider than the
    one that was asked about (it would fit at the check and fail at the render, after the cells
    were reserved; review 28a, M7). The QR code needs no such care: its version depends on the
    length and the character set of the text, which the digits do not change.
    """
    return asn_cell_fits(head, widest_digit() * digits, width_px, height_px, dpi)


def _matrix(text: str, version: int, mask: int | None) -> list[list[bool]]:
    qr = qrcode.QRCode(
        version=version,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        border=0,
        mask_pattern=mask,
    )
    qr.add_data(text)
    qr.make(fit=False)
    return [list(row) for row in qr.get_matrix()]


def render_asn_cell(
    data: LabelData, *, width_px: int, height_px: int, dpi: int, qr_mask: int | None = None
) -> Image.Image:
    """Draw one ASN label into a 1-bit image of exactly ``width_px`` x ``height_px`` (the label,
    not the generic content box; the safety inset is inside). ``qr_mask`` fixes the QR mask
    (a preview); ``None`` searches the best one, as a job does.

    Raises :class:`AsnLabelDoesNotFitError`; never draws below the module floor, never cuts the
    text. A label whose QR payload and printed text differ, or whose head is not the start of its
    text, is a :class:`ContentTypeDataMismatchError` (see :func:`label_parts`).
    """
    head, number = label_parts(data)
    text = head + number
    plan = plan_cell(head, number, width_px, height_px, dpi)
    canvas = Image.new("L", (width_px, height_px), 255)
    pen = ImageDraw.Draw(canvas)
    inner_h = height_px - 2 * plan.inset_px
    top = plan.inset_px + (inner_h - plan.qr_px) // 2
    left = plan.inset_px + plan.quiet_modules * plan.module_px
    matrix = _matrix(text, plan.version, qr_mask)
    for row, cells in enumerate(matrix):
        for col, dark in enumerate(cells):
            if dark:
                x, y = left + col * plan.module_px, top + row * plan.module_px
                pen.rectangle((x, y, x + plan.module_px - 1, y + plan.module_px - 1), fill=0)
    _draw_text(pen, plan)
    return canvas.convert("1", dither=Image.Dither.NONE)


def _draw_text(pen: ImageDraw.ImageDraw, plan: CellPlan) -> None:
    gap = _mm(_LINE_GAP_MM, plan.dpi)
    fonts = [load_cell_font(line.size_px) for line in plan.lines]
    caps = [cap_height_px(f) for f in fonts]
    total = sum(caps) + gap * (len(caps) - 1)
    y = (plan.height_px - total) // 2
    for line, font, cap in zip(plan.lines, fonts, caps, strict=True):
        _, top, _, _ = font.getbbox("H")
        pen.text((plan.text_x, y - top), line.text, font=font, fill=0)
        y += cap + gap


__all__ = [
    "ASN_CONTENT_TYPE",
    "MAX_CAP_MM",
    "MIN_CAP_HEIGHT_MM",
    "QUIET_LEAST",
    "QUIET_PREFERRED",
    "REFUSAL_CODES",
    "SAFE_INSET_MM",
    "AsnLabelDoesNotFitError",
    "CellPlan",
    "TextLine",
    "asn_cell_fits",
    "asn_label",
    "asn_series_fits",
    "label_parts",
    "longest_number_digits",
    "plan_cell",
    "refusal",
    "render_asn_cell",
    "widest_digit",
]
