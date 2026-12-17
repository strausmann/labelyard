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

from app.integrations.kept.label import kept_lines
from app.integrations.kept.lines import classic_lines, fit_content_type, line_map
from app.schemas.content_type import ContentType
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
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


def _drawable(lines: tuple[str, str, str]) -> tuple[str, str, str]:
    """The lines with every run the generic fonts cannot draw (emoji, Arabic) replaced by ``?``
    and invisible format characters dropped, as the Kept renderers do (``draw.printable``): the
    Classic label never prints an empty missing-glyph box. Identity with rc.2 holds wherever
    rc.2's output was legible (the fonts cover the text); the generic layouts use the same
    font files, so coverage is checked once, at a nominal size."""
    face = font(Face.NAME, 40)
    first, second, third = (printable(line, face) for line in lines)
    return first, second, third


def classic_request(facts: KeptFacts, data: LabelData, tape_mm: int) -> ClassicRender:
    """The generic request that draws the Classic label (the 1.9.0-rc.2 label, spec M11).

    The lines are those of :func:`classic_lines` (a thing says ``In <last step>``) through the
    rc.2 line map (undrawable characters shown as ``?``); the content type is the stored one,
    fitted to the lines the item has; the
    preset is the stored one (``compact`` when none). The direction is ``facts.orientation`` on a
    tape that has an across layout (QL 62 and 102) and the generic default (along) elsewhere, so
    an ``across`` stored for P-touch tape draws along instead of raising.
    """
    lines = _drawable(classic_lines(facts))
    fields = line_map(facts.kind).apply(lines)
    generic = data.model_copy(update={**fields, "kept": None})
    stored = facts.classic
    wanted = stored.content_type if stored else CLASSIC_DEFAULT_CONTENT_TYPE
    preset = QlLayoutPreset((stored.layout_preset if stored else None) or QlLayoutPreset.COMPACT)
    orientation = facts.orientation if tape_mm in ACROSS_TAPES_MM else None
    return ClassicRender(ContentType(fit_content_type(wanted, lines)), generic, orientation, preset)
