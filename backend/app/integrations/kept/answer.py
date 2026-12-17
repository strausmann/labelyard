# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the check and the preview say about a Kept label on a medium (1.9.0 P5b, spec 9.3).

The variant that draws, and the two directions with the reason one of them is not available,
from the same pure functions the print uses (:func:`resolve_variant`,
:func:`available_directions`), so the dialog cannot promise what the print does not do.
"""

from __future__ import annotations

from typing import Final

from app.integrations.kept.styles import (
    Medium,
    VariantUnavailable,
    available_directions,
    medium_dpi,
    resolve_variant,
)
from app.schemas.inbox import KeptDirectionRead, KeptDirectionsRead, KeptVariantRead
from app.schemas.label_data import KeptFacts
from app.schemas.label_layout import LabelOrientation

VARIANT_HEADER: Final = "X-Labelyard-Variant"
DIRECTIONS_HEADER: Final = "X-Labelyard-Directions"


def answer_headers(
    variant: KeptVariantRead | None, directions: KeptDirectionsRead
) -> dict[str, str]:
    """The two JSON headers a preview answers with (the body is the PNG): the variant that is
    drawn (``null`` where the medium keeps the plain label) and what each direction does."""
    return {
        VARIANT_HEADER: variant.model_dump_json() if variant is not None else "null",
        DIRECTIONS_HEADER: directions.model_dump_json(),
    }


def sized(
    variant: KeptVariantRead | None, medium: Medium, size_px: tuple[int, int]
) -> KeptVariantRead | None:
    """``variant`` with the size in millimetres of the image that was drawn: the pixels at the
    tape's dpi, or the cell itself."""
    if variant is None:
        return None
    dpi = medium_dpi(medium)
    if dpi is None:
        assert medium.cell_w_hmm is not None and medium.cell_h_hmm is not None
        width, height = medium.cell_w_hmm / 100, medium.cell_h_hmm / 100
    else:
        width, height = size_px[0] / dpi * 25.4, size_px[1] / dpi * 25.4
    return variant.model_copy(update={"width_mm": round(width, 1), "height_mm": round(height, 1)})


def variant_answer(
    facts: KeptFacts, medium: Medium, *, hidden: bool = False
) -> tuple[KeptVariantRead | None, KeptDirectionsRead]:
    """The variant that prints ``facts`` on ``medium`` (``None``: the medium keeps the plain
    label, QL 102 and the other roll widths) and what each direction does there.

    ``hidden``: the medium is a die-cut roll, which the QL models refuse today.
    """
    reasons = available_directions(facts.style, medium)
    directions = KeptDirectionsRead(
        across=_direction(reasons[LabelOrientation.ACROSS]),
        along=_direction(reasons[LabelOrientation.ALONG]),
        hidden=hidden,
    )
    try:
        variant = resolve_variant(facts.style, facts.orientation, facts.kind, medium)
    except VariantUnavailable:
        return None, directions
    return (
        KeptVariantRead(
            id=variant.id,
            style=variant.style.value,
            direction=variant.direction.value,
            arrangement=variant.arrangement,
            fallback_from=variant.fallback_from.value if variant.fallback_from else None,
            direction_note=variant.direction_note,
            short_code_qr=variant.qr == "short_code",
        ),
        directions,
    )


def _direction(reason: str | None) -> KeptDirectionRead:
    return KeptDirectionRead(available=reason is None, reason=reason)
