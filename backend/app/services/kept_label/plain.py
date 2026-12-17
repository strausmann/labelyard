# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The plain Kept label: the P4 label from the facts (1.9.0 P5b, #551, spec 5.3).

For a medium without Kept variants (QL 102 and the other roll widths) the label is what P4
printed: the facts go through the old three-line map into ``LabelData`` and the generic ``qr_*``
layout draws them. Because that layout is the generic one, its refusals stay too: QL 38, 50 and
54 mm have no generic layout and answer ``unsupported_tape`` as before.
"""

from __future__ import annotations

from app.integrations.kept.label import kept_lines
from app.integrations.kept.lines import fit_content_type, line_map
from app.schemas.content_type import ContentType
from app.schemas.label_data import KeptFacts, LabelData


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
