# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label renderer (1.9.0 P5b, #551): the variant for the medium, drawn from the facts.

The label carries the item's facts (``KeptFacts``), not text lines; the variant is chosen here,
when the roll, tape or cell is known (``app.integrations.kept.styles.resolve_variant``). The
layout engine dispatches ``kept_label`` to :func:`render_kept` before it looks at its tape
geometry, as it does for the spool labels, so QL 29 (which ``TAPE_GEOMETRY`` does not list) is
drawn. A medium without Kept variants gets the plain P4 label (``plain``).

The image comes in the form the backend takes: an ``along`` variant as the along band (the
roll's printable width high), an ``across`` variant as the across image (that wide).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from PIL import Image

from app.integrations.kept.styles import (
    Medium,
    Variant,
    effective_direction,
    has_kept_variants,
    resolve_variant,
)
from app.printer_backends.exceptions import ContentTypeDataMismatchError, UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import kind_bar, name_first, ql, stacked, tower
from app.services.kept_label.band import to_pt_band
from app.services.kept_label.plain import classic_request, plain_request
from app.services.kept_label.tape import TAPE_VARIANTS, render_tape
from app.services.ql_layout import ACROSS_TAPES_MM

#: Roll widths of the QL series; every other width is P-touch tape (the QL 12 mm roll has no
#: Kept variant, and 12 mm is the tape).
QL_ROLL_WIDTHS: Final = frozenset({29, 38, 50, 54, 62, 102})

_QL_DRAWERS: Final[dict[str, Callable[[KeptFacts, str], Image.Image]]] = {
    "kept_compact": ql.render_compact,
    "kept_large": ql.render_large,
    "kept_ql29": ql.render_ql29,
    "headline": name_first.render_headline,
    "headline_stacked": name_first.render_headline_stacked,
    "name_first_ql29": name_first.render_name_first_ql29,
    "kept_stacked": stacked.render_kept_stacked,
    "kind_bar": kind_bar.render_kind_bar,
    "kind_bar_stacked": kind_bar.render_kind_bar_stacked,
    "tower": tower.render_tower,
    "tower_ql29": tower.render_tower_ql29,
}

#: The stacked tape forms, drawn upright (the printable dots wide) and turned into the band here:
#: the tape backend takes only a band whose height equals the head's pins (``band``).
_UPRIGHT_TAPE: Final[dict[str, Callable[[KeptFacts, str, int], Image.Image]]] = {
    "kept_stacked_tape": stacked.render_kept_stacked_tape,
    "name_first_stacked_tape": name_first.render_name_first_stacked_tape,
    "kind_bar_stacked_tape": kind_bar.render_kind_bar_stacked_tape,
    "tower_tape": tower.render_tower_tape,
}


#: The engine's generic render, as the Kept renderer calls it: content type, data, and the
#: orientation and preset to draw with (``None``: the layout's own defaults).
GenericRender = Callable[
    [ContentType, LabelData, LabelOrientation | None, QlLayoutPreset | None], Image.Image
]


@dataclass(frozen=True)
class RenderedKept:
    """A drawn Kept label and the variant that was drawn."""

    image: Image.Image
    variant: Variant


def medium_for_tape(tape_mm: int) -> Medium:
    """The medium of a tape width: a QL roll, else P-touch tape (4 is the 3.5 mm tape)."""
    return Medium("ql" if tape_mm in QL_ROLL_WIDTHS else "pt", width_mm=tape_mm)


def kept_variant_for(tape_mm: int, data: LabelData) -> Variant:
    """The variant that prints ``data`` on ``tape_mm`` (pure): the facts of ``data.kept`` on the
    medium of the tape. The one entry the print paths use. Raises ``VariantUnavailable`` for a
    medium without Kept variants (QL 102 and the other roll widths: they print the plain
    label)."""
    facts = _facts_of(data)
    return resolve_variant(facts.style, facts.orientation, facts.kind, medium_for_tape(tape_mm))


def kept_label_direction(tape_mm: int, data: LabelData) -> LabelOrientation:
    """The direction ``data`` is drawn in on ``tape_mm``: what the backend must be told. A
    medium without Kept variants keeps its P4 direction (QL 62 and 102 across, the rest along);
    its Classic label follows the stored ``along`` as rc.2 did."""
    facts = _facts_of(data)
    medium = medium_for_tape(tape_mm)
    if not has_kept_variants(medium):
        across = tape_mm in ACROSS_TAPES_MM
        if across and facts.style is KeptStyle.CLASSIC and facts.orientation is not None:
            return facts.orientation
        return LabelOrientation.ACROSS if across else LabelOrientation.ALONG
    return effective_direction(facts.style, facts.orientation, medium)


def render_kept_label(facts: KeptFacts, qr_payload: str | None, medium: Medium) -> RenderedKept:
    """Draw the variant of ``facts`` on ``medium``.

    A variant that carries the address and gets ``qr_payload=None`` raises
    ``ContentTypeDataMismatchError`` (missing ``qr_payload``): a last safety, the print paths
    ask earlier. An address that does not fit the variant's QR box raises
    ``QrPayloadTooLongError``; the QR code never shrinks.
    """
    variant = resolve_variant(facts.style, facts.orientation, facts.kind, medium)
    if variant.id.startswith("classic"):
        raise AssertionError("classic is drawn by render_kept")
    if variant.qr == "address" and not qr_payload:
        raise ContentTypeDataMismatchError(
            content_type=str(ContentType.KEPT_LABEL), missing_fields=("qr_payload",)
        )
    if medium.kind == "pt" and variant.id in TAPE_VARIANTS:
        return RenderedKept(
            render_tape(facts, qr_payload or "", variant, medium.width_mm or 0), variant
        )
    upright = _UPRIGHT_TAPE.get(variant.id) if medium.kind == "pt" else None
    if upright is not None:
        tape_mm = medium.width_mm or 0
        if tape_mm not in stacked.TAPE_DOTS:
            raise UnsupportedTapeError(tape_mm=tape_mm, layout=variant.id)
        stacked_tape = upright(facts, qr_payload or "", tape_mm)
        return RenderedKept(to_pt_band(stacked_tape, TAPE_GEOMETRY[tape_mm].printable_px), variant)
    if medium.kind == "pt" and variant.id in name_first.TAPE_VARIANTS:
        return RenderedKept(
            name_first.render_name_first_tape(
                facts, qr_payload or "", variant.id, medium.width_mm or 0
            ),
            variant,
        )
    drawer = _QL_DRAWERS.get(variant.id) if medium.kind == "ql" else None
    if drawer is None:
        # The sheet cell variants arrive with the sheet task.
        raise UnsupportedTapeError(tape_mm=medium.width_mm or 0, layout=variant.id)
    return RenderedKept(drawer(facts, qr_payload or ""), variant)


def render_kept(
    tape_mm: int,
    facts: KeptFacts,
    data: LabelData,
    render_generic: GenericRender,
) -> Image.Image:
    """The engine's entry: the Kept variant for the tape, or the plain P4 label (drawn by
    ``render_generic``, the engine's own generic render) where the medium has no Kept variants.

    The Classic style is drawn by the generic render too, on every medium where it has a form
    (``classic*`` variants, and QL 102, which has no Kept variants); where Classic falls back
    (QL 29, the narrow tapes) the Kept style's variant is drawn."""
    medium = medium_for_tape(tape_mm)
    if not has_kept_variants(medium):
        return render_plain(facts, data, render_generic, tape_mm)
    if facts.style is KeptStyle.CLASSIC:
        variant = resolve_variant(facts.style, facts.orientation, facts.kind, medium)
        if variant.id.startswith("classic"):
            return render_plain(facts, data, render_generic, tape_mm)
    return render_kept_label(facts, data.qr_payload, medium).image


def render_plain(
    facts: KeptFacts,
    data: LabelData,
    render_generic: GenericRender,
    tape_mm: int | None = None,
) -> Image.Image:
    """The plain label: the P4 label of ``facts`` through the generic layouts and their refusals.

    The Classic style takes its own request (``tape_mm`` is then required): the rc.2 lines, the
    stored content type, preset and orientation."""
    if facts.style is KeptStyle.CLASSIC:
        assert tape_mm is not None, "the Classic request needs the tape width"
        request = classic_request(facts, data, tape_mm)
        return render_generic(
            request.content_type, request.data, request.orientation, request.preset
        )
    content_type, generic = plain_request(facts, data)
    return render_generic(content_type, generic, None, None)


def _facts_of(data: LabelData) -> KeptFacts:
    if data.kept is None:
        raise ContentTypeDataMismatchError(
            content_type=str(ContentType.KEPT_LABEL), missing_fields=("kept",)
        )
    return data.kept
