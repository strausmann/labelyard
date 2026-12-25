# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The plain Kept label: the P4 label from the facts (1.9.0 P5b, #551, spec 5.3).

For a medium without Kept variants (QL 102 and the other roll widths) the label is what P4
printed: the facts go through the old three-line map into ``LabelData`` and the generic ``qr_*``
layout draws them. Because that layout is the generic one, its refusals stay too: QL 38, 50 and
54 mm have no generic layout and answer ``unsupported_tape`` as before.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PIL import ImageFont

from app.integrations.kept.label import kept_lines
from app.integrations.kept.lines import classic_lines, fit_content_type, line_map
from app.integrations.kept.styles import has_kept_variants, medium_for_tape
from app.schemas.content_type import ContentType
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.services.fonts import load_truetype
from app.services.kept_label.draw import Face, font, printable
from app.services.ql_layout import ACROSS_TAPES_MM

#: The rc.2 defaults of the Classic style when the facts carry no ``classic`` block.
CLASSIC_DEFAULT_CONTENT_TYPE: Final = "qr_three_lines"


@dataclass(frozen=True)
class ClassicRender:
    """What the generic layout is asked to draw for the Classic style: the rc.2 request, with the
    stored content type, preset and orientation (``None``: the layout's own default)."""

    content_type: ContentType
    data: LabelData
    orientation: LabelOrientation | None
    preset: QlLayoutPreset | None


def plain_request(facts: KeptFacts, data: LabelData) -> tuple[ContentType, LabelData]:
    """The generic content type and label data that draw ``facts`` the way P4 did.

    ``data`` carries the QR address and the source; its lines are replaced by the facts' lines.
    """
    lines = kept_lines(
        facts.kind,
        name=facts.name,
        brand=facts.brand_model,
        model=None,
        place_path=facts.place_path,
        code=facts.code,
    )
    fields = line_map(facts.kind).apply(lines)
    generic = data.model_copy(update={**fields, "kept": None})
    return ContentType(fit_content_type("qr_three_lines", lines)), generic


def _faces(tape_mm: int) -> tuple[ImageFont.FreeTypeFont, ...] | None:
    """The faces the generic layout draws the first, second and third line in, on ``tape_mm``:
    QL 62 and 102 draw the name line in IBM Plex Mono Bold and the others in Atkinson (bold,
    then regular; ``ql_layout._font``); P-touch tape draws every line in DejaVu Sans
    (``LayoutEngine._load_font``). ``None`` where DejaVu is missing (the bitmap fallback)."""
    if tape_mm in ACROSS_TAPES_MM:
        return (font(Face.CODE, 40), font(Face.NAME, 40), font(Face.PATH, 40))
    try:
        dejavu = load_truetype("DejaVuSans.ttf", 40)
    except OSError:
        return None
    return (dejavu, dejavu, dejavu)


def _drawable(lines: tuple[str, str, str], tape_mm: int) -> tuple[str, str, str]:
    """The lines with every run the face that draws them lacks (emoji, Arabic) replaced by ``?``
    and invisible format characters dropped, as the Kept renderers do (``draw.printable``): the
    Classic label never prints an empty missing-glyph box (controller ruling 2026-12-17).

    Each line is checked against the exact face the generic render uses for it on this medium
    (:func:`_faces`), so text rc.2 printed legibly stays as it was. Coverage differs per face:
    Atkinson is Latin only; Plex Mono Bold adds Cyrillic and Vietnamese (no Greek, no Arabic);
    DejaVu Sans covers Greek, Cyrillic, Vietnamese, Arabic and arrows and check marks. The lines
    collapse upward when one is empty, so the face follows the position among the lines that
    exist."""
    faces = _faces(tape_mm)
    if faces is None:
        return lines
    shown = iter(
        printable(line, face) for line, face in zip([x for x in lines if x], faces, strict=False)
    )
    first, second, third = (next(shown) if line else "" for line in lines)
    return first, second, third


def classic_request(facts: KeptFacts, data: LabelData, tape_mm: int) -> ClassicRender:
    """The generic request that draws the Classic label (the 1.9.0-rc.2 label, spec M11).

    The lines are those of :func:`classic_lines` (a thing says ``In <last step>``) through the
    rc.2 line map (undrawable characters shown as ``?``); the content type is the stored one,
    fitted to the lines the item has; the
    preset is the stored one (``compact`` when none). ``facts.orientation`` is followed on QL 102
    only. QL 62 takes the layout's own default, across (a Kept label is never printed along it),
    and elsewhere the generic default is along, so an ``across`` stored for P-touch tape draws
    along instead of raising.
    """
    lines = _drawable(classic_lines(facts), tape_mm)
    fields = line_map(facts.kind).apply(lines)
    generic = data.model_copy(update={**fields, "kept": None})
    stored = facts.classic
    wanted = stored.content_type if stored else CLASSIC_DEFAULT_CONTENT_TYPE
    preset = QlLayoutPreset((stored.layout_preset if stored else None) or QlLayoutPreset.COMPACT)
    follows_stored = tape_mm in ACROSS_TAPES_MM and not has_kept_variants(medium_for_tape(tape_mm))
    orientation = facts.orientation if follows_stored else None
    return ClassicRender(ContentType(fit_content_type(wanted, lines)), generic, orientation, preset)


def classic_cell_request(facts: KeptFacts, qr_payload: str | None) -> tuple[ContentType, LabelData]:
    """The generic request that draws the Classic label on a sheet cell (the rc.2 sheet mapping).

    The lines are those of :func:`classic_lines` through the rc.2 line map, each with the runs the
    cell's font cannot draw replaced by ``?`` (the Classic rule on every medium); the content type
    is the stored one fitted to the lines the item has, and a sheet without a QR code (no
    ``qr_payload``) draws its text type (``map_content_type``). No preset: a cell has none."""
    from app.sheets.cell_render import load_cell_font, map_content_type

    face = load_cell_font(40)
    lines = classic_lines(facts)
    shown = iter(printable(line, face) for line in lines if line)
    first, second, third = (next(shown) if line else "" for line in lines)
    fields = line_map(facts.kind).apply((first, second, third))
    data = LabelData(source_app="kept", qr_payload=qr_payload, **fields)
    stored = facts.classic
    wanted = stored.content_type if stored else CLASSIC_DEFAULT_CONTENT_TYPE
    fitted = ContentType(fit_content_type(wanted, (first, second, third)))
    return map_content_type(fitted, qr_payload is not None)[0], data
