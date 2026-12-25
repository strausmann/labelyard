# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label styles and the choice of one variant per medium (1.9.0 P5b, #551).

A pure table, no drawing: ``resolve_variant`` maps (style, direction, kind, medium) to exactly
one :class:`Variant` with the fixed fallback of the spec (5.3): the requested style, its
neighbour, the Kept style, Name first, the Tower; then the other direction. The lookup, the
webhook, the rule tester and the print check all read this one source; the renderer draws the
variant it names.

Direction is the existing :class:`LabelOrientation`: ``along`` is side by side (QR left),
``across`` is stacked (QR above). On a roll or tape the direction picks the arrangement; on a
sheet cell the stacked arrangement is not a rotation: only an explicit ``across`` turns the
cell by 90 degrees (spec 5.4).

On the QL 62 mm roll a Kept label prints across only, in every style: ``along`` draws the
style's automatic form and the variant says why. The same holds for the Tower on every roll
and tape that has a Tower form: a chosen style wins over a stored direction it cannot take.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from app.integrations.kept.lines import Kind
from app.schemas.kept_style import KeptStyle as KeptStyle  # re-exported: its home is app.schemas
from app.schemas.label_layout import LabelOrientation

ALONG: Final = LabelOrientation.ALONG
ACROSS: Final = LabelOrientation.ACROSS

Arrangement = Literal["side_by_side", "stacked"]
QrContent = Literal["address", "short_code", "none"]


class VariantUnavailable(ValueError):  # noqa: N818 (the name the plan fixes)
    """No Kept variant exists for the medium; the argument is a reason key."""


@dataclass(frozen=True)
class Medium:
    """What the label goes on: a QL roll, P-touch tape (``width_mm`` 4 is the 3.5 mm tape) or a
    sheet cell (``cell_w_hmm`` x ``cell_h_hmm``, hundredths of a millimetre, the cell itself)."""

    kind: Literal["ql", "pt", "cell"]
    width_mm: int | None = None
    cell_w_hmm: int | None = None
    cell_h_hmm: int | None = None


#: Roll widths of the QL series; every other width is P-touch tape (the QL 12 mm roll has no
#: Kept variant, and 12 mm is the tape).
QL_ROLL_WIDTHS: Final = frozenset({29, 38, 50, 54, 62, 102})


def medium_for_tape(tape_mm: int) -> Medium:
    """The medium of a tape width: a QL roll, else P-touch tape (4 is the 3.5 mm tape)."""
    return Medium("ql" if tape_mm in QL_ROLL_WIDTHS else "pt", width_mm=tape_mm)


#: The resolution a tape label is drawn at: QL rolls 300 dpi, P-touch tape 180 dpi (one source for
#: the size a preview reports).
QL_DPI: Final = 300
PT_DPI: Final = 180


def medium_dpi(medium: Medium) -> int | None:
    """The dpi the label is drawn at on a tape (``None`` for a sheet cell: the cell is the size)."""
    return {"ql": QL_DPI, "pt": PT_DPI}.get(medium.kind)


@dataclass(frozen=True)
class Variant:
    """The variant that prints. ``module_dots`` is the QR module size in dots (``None``: the
    renderer fits it to the cell).

    ``direction`` is what the medium is asked to do: ``kept_compact`` has direction ``across``
    although its arrangement is side by side (QR left, the label across the roll). Consumers key
    on ``id`` and ``arrangement``, never on the direction, to tell the layouts apart."""

    id: str
    style: KeptStyle
    direction: LabelOrientation
    arrangement: Arrangement
    lines: int
    qr: QrContent
    fallback_from: KeptStyle | None = None
    direction_note: str | None = None
    cell_turned: bool = False
    module_dots: int | None = None


@dataclass(frozen=True)
class _Form:
    id: str
    arrangement: Arrangement
    lines: int
    qr: QrContent
    module_dots: int | None


#: The module size of the tape forms follows the tape (spec 5.2: 4 dots on 24 mm, 3 on 18 mm).
_BY_WIDTH: Final = -1

#: Cell thresholds in hundredths of a millimetre (spec 5.4).
_CELL_MIN_HMM: Final = 1000
_CELL_TWO_LINES_H: Final = 2100
_CELL_THREE_LINES_H: Final = 2500
_CELL_NAME_AND_QR: Final = (3800, 2100)
_CELL_WIDE: Final = (7000, 3600)
_CELL_TOWER: Final = (6000, 8000)

_NEIGHBOUR: Final = {
    KeptStyle.NAME_FIRST: KeptStyle.HEADLINE,
    KeptStyle.HEADLINE: KeptStyle.NAME_FIRST,
}
_K, _N, _H, _B, _T, _C = (
    KeptStyle.KEPT,
    KeptStyle.NAME_FIRST,
    KeptStyle.HEADLINE,
    KeptStyle.KIND_BAR,
    KeptStyle.TOWER,
    KeptStyle.CLASSIC,
)
_SIDE: Final[Arrangement] = "side_by_side"
_STACK: Final[Arrangement] = "stacked"


def _f(id_: str, arr: Arrangement, lines: int, qr: QrContent, dots: int | None) -> _Form:
    return _Form(id_, arr, lines, qr, dots)


#: The rows of spec 5.2: (family, direction) -> style -> form. A style missing from a row has
#: no form there and falls back (spec 5.3).
_ROWS: Final[dict[tuple[str, LabelOrientation], dict[KeptStyle, _Form]]] = {
    ("ql62", ACROSS): {
        _C: _f("classic", _SIDE, 3, "address", None),
        _K: _f("kept_compact", _SIDE, 3, "address", 6),
        _H: _f("headline", _SIDE, 3, "address", 6),
        _B: _f("kind_bar", _SIDE, 3, "address", 6),
        _T: _f("tower", _STACK, 3, "address", 12),
    },
    ("ql29", ALONG): {
        _K: _f("kept_ql29", _SIDE, 3, "address", 8),
        _N: _f("name_first_ql29", _SIDE, 3, "address", 8),
    },
    ("ql29", ACROSS): {_T: _f("tower_ql29", _STACK, 3, "address", 8)},
    ("pt_wide", ALONG): {
        _C: _f("classic_tape", _SIDE, 3, "address", None),
        _K: _f("kept_tape", _SIDE, 3, "address", _BY_WIDTH),
        _N: _f("name_first_tape", _SIDE, 3, "address", _BY_WIDTH),
    },
    ("pt_wide", ACROSS): {
        _K: _f("kept_stacked_tape", _STACK, 3, "address", _BY_WIDTH),
        _N: _f("name_first_stacked_tape", _STACK, 3, "address", _BY_WIDTH),
        _B: _f("kind_bar_stacked_tape", _STACK, 3, "address", _BY_WIDTH),
        _T: _f("tower_tape", _STACK, 3, "address", _BY_WIDTH),
    },
    ("pt12", ALONG): {
        _C: _f("classic_tape", _SIDE, 3, "address", None),
        _K: _f("kept_tape_12", _SIDE, 3, "address", 2),
        _N: _f("name_first_tape", _SIDE, 3, "address", 2),
    },
    ("pt9", ALONG): {
        _K: _f("kept_tape_9_short", _SIDE, 2, "short_code", 2),
        _N: _f("text_only_9", _SIDE, 2, "none", None),
    },
    ("pt6", ALONG): {
        _K: _f("one_line_short_6", _SIDE, 1, "short_code", 1),
        _N: _f("one_line_short_6", _SIDE, 1, "short_code", 1),
    },
    ("pt35", ALONG): {
        _K: _f("text_only_3_5", _SIDE, 1, "none", None),
        _N: _f("text_only_3_5", _SIDE, 1, "none", None),
    },
}

#: Chosen ``across`` on QL 62 draws the stacked forms; no direction keeps the compact ones.
_QL62_STACKED: Final[dict[KeptStyle, _Form]] = {
    # Classic has no stacked form: a Classic request never leaves Classic on QL 62.
    _C: _f("classic", _SIDE, 3, "address", None),
    _K: _f("kept_stacked", _STACK, 3, "address", 12),
    _H: _f("headline_stacked", _STACK, 3, "address", 10),
    _B: _f("kind_bar_stacked", _STACK, 3, "address", 10),
    _T: _f("tower", _STACK, 3, "address", 12),
}

_NO_KEPT: Final = "no_kept_variants"
_ACROSS_NARROW: Final = "tape_too_narrow_for_across"
_ACROSS_QL29: Final = "ql29_across_tower_only"
_ALONG_QL62: Final = "ql62_across_only"
_TOWER_STACKED: Final = "tower_is_stacked"
_CELL_SMALL: Final = "cell_too_small"
_CLASSIC_TAPE_ACROSS: Final = "tape_has_no_across_layout"
_CLASSIC_CELL_TURN: Final = "classic_cell_is_not_turned"

#: The media where Classic is not drawn: rc.2 refused QL 29, and its address QR does not scan on
#: the narrow tapes (maintainer decision 2026-12-17). Classic continues as the Kept style there.
_CLASSIC_FALLBACK_FAMILIES: Final = frozenset({"ql29", "pt9", "pt6", "pt35"})


def has_kept_variants(medium: Medium) -> bool:
    """True where the Kept variants exist: QL 62 and 29, every P-touch width, every cell.
    QL 102 and the other roll widths keep the P4 label (spec 5.2)."""
    if medium.kind == "ql":
        return medium.width_mm in (62, 29)
    return True


def _family(medium: Medium) -> str:
    if medium.kind == "ql":
        return "ql62" if medium.width_mm == 62 else "ql29"
    width = medium.width_mm or 0
    if width >= 18:
        return "pt_wide"
    if width >= 12:
        return "pt12"
    if width >= 9:
        return "pt9"
    if width >= 6:
        return "pt6"
    return "pt35"


def _asked(style: KeptStyle, medium: Medium) -> KeptStyle:
    """The style the choice continues with: Classic becomes the Kept style where it is not drawn
    (QL 29 and the narrow tapes); every other case is the style itself."""
    if style is _C and medium.kind != "cell" and _family(medium) in _CLASSIC_FALLBACK_FAMILIES:
        return _K
    return style


def _tower_has_form(medium: Medium) -> bool:
    return medium.kind != "cell" and (_T in _ROWS.get((_family(medium), ACROSS), {}))


def _across_reason(style: KeptStyle, medium: Medium) -> str | None:
    """Why ``across`` is not drawn on a roll or tape (``None``: it is)."""
    family = _family(medium)
    if style is _C:
        return None if family == "ql62" else _CLASSIC_TAPE_ACROSS
    if family == "ql29" and style is not _T:
        return _ACROSS_QL29
    if family in ("pt12", "pt9", "pt6", "pt35"):
        return _ACROSS_NARROW
    return None


def _along_reason(style: KeptStyle, medium: Medium) -> str | None:
    """Why ``along`` is not drawn on a roll or tape (``None``: it is chosen as asked). The Tower
    stands across wherever it has a form; the 62 mm roll prints no Kept label along."""
    if style is _T and _tower_has_form(medium):
        return _TOWER_STACKED
    return _ALONG_QL62 if _family(medium) == "ql62" else None


def _canvas(medium: Medium, turned: bool) -> tuple[int, int]:
    w, h = medium.cell_w_hmm or 0, medium.cell_h_hmm or 0
    return (h, w) if turned else (w, h)


def effective_direction(
    style: KeptStyle, direction: LabelOrientation | None, medium: Medium
) -> LabelOrientation:
    """The direction that is drawn. On a roll or tape with a Tower form the Tower is across,
    whatever was asked. Every other style: automatic is QL 62 across and everything else along;
    a requested ``across`` the medium cannot draw becomes ``along``, and ``along`` on QL 62
    becomes ``across``. On a cell only an explicit ``across`` turns the cell.

    Call :func:`has_kept_variants` first: QL 102 and the other roll widths keep the P4 label
    and raise :class:`VariantUnavailable` here."""
    if not has_kept_variants(medium):
        raise VariantUnavailable(_NO_KEPT)
    if medium.kind == "cell":
        return ACROSS if direction is ACROSS and style is not _C else ALONG
    style = _asked(style, medium)
    if style is _T and _tower_has_form(medium):
        return ACROSS
    if direction is ACROSS:
        return ALONG if _across_reason(style, medium) else ACROSS
    # Along and automatic are the medium's own: the 62 mm roll across, everything else along.
    return ACROSS if _family(medium) == "ql62" else ALONG


def available_directions(style: KeptStyle, medium: Medium) -> dict[LabelOrientation, str | None]:
    """Per direction ``None`` where it can be drawn, else the reason key for the UI."""
    if not has_kept_variants(medium):
        return {ALONG: _NO_KEPT, ACROSS: _NO_KEPT}
    if medium.kind == "cell":
        too_small = min(_canvas(medium, False)) < _CELL_MIN_HMM
        reason = _CELL_SMALL if too_small else None
        if style is _C:
            return {ALONG: None, ACROSS: _CLASSIC_CELL_TURN}
        return {ALONG: reason, ACROSS: reason}
    style = _asked(style, medium)
    return {ALONG: _along_reason(style, medium), ACROSS: _across_reason(style, medium)}


def _chain(style: KeptStyle) -> list[KeptStyle]:
    """Requested style, its neighbour, then the Kept style, Name first and the Tower."""
    out: list[KeptStyle] = []
    for candidate in (style, _NEIGHBOUR.get(style), _K, _N, _T):
        if candidate is not None and candidate not in out:
            out.append(candidate)
    return out


def _dots(form: _Form, medium: Medium) -> int | None:
    if form.module_dots == _BY_WIDTH:
        return 4 if (medium.width_mm or 0) >= 24 else 3
    return form.module_dots


def _resolve_tape(
    requested: KeptStyle, direction: LabelOrientation | None, medium: Medium
) -> Variant:
    style = _asked(requested, medium)
    eff = effective_direction(style, direction, medium)
    note = None
    if direction is ACROSS and eff is ALONG:
        note = _across_reason(style, medium)
    elif direction is ALONG and eff is ACROSS:
        note = _along_reason(style, medium)
    family = _family(medium)
    for candidate in _chain(style):
        if family == "ql62" and eff is ACROSS and direction is ACROSS:
            form = _QL62_STACKED.get(candidate)
        else:
            form = _ROWS.get((family, eff), {}).get(candidate)
        if form is not None:
            return Variant(
                id=form.id,
                style=candidate,
                direction=eff,
                arrangement=form.arrangement,
                lines=form.lines,
                qr=form.qr,
                fallback_from=None if candidate is requested else requested,
                direction_note=note,
                module_dots=_dots(form, medium),
            )
    raise VariantUnavailable(_NO_KEPT)  # unreachable: every family has a Kept row


def _wide(id_: str, canvas: tuple[int, int]) -> _Form | None:
    fits = canvas[0] >= _CELL_WIDE[0] and canvas[1] >= _CELL_WIDE[1]
    return _f(id_, _SIDE, 3, "address", None) if fits else None


def _cell_form(candidate: KeptStyle, canvas: tuple[int, int]) -> _Form | None:
    w, h = canvas
    if candidate is _T:
        return (
            _f("tower_cell", _STACK, 3, "address", None)
            if (w >= _CELL_TOWER[0] and h >= _CELL_TOWER[1])
            else None
        )
    if candidate is _N:
        return None  # Name first stands in as the Headline (the neighbour step)
    if candidate is _H:
        return _wide("headline_cell", canvas)
    if candidate is _B:
        return _wide("kind_bar_cell", canvas)
    if w < _CELL_NAME_AND_QR[0] or h < _CELL_TWO_LINES_H:
        return _f("qr_and_code", _SIDE, 1, "address", None)
    if h < _CELL_THREE_LINES_H:
        return _f("kept_cell_2", _SIDE, 2, "address", None)
    return _f("kept_cell_3", _SIDE, 3, "address", None)


def _resolve_cell(style: KeptStyle, direction: LabelOrientation | None, medium: Medium) -> Variant:
    if style is _C:
        # The rc.2 cell label: never turned, and the cell's own fit check decides (no Kept
        # threshold), so a small cell is not refused here.
        return Variant(
            id="classic_cell",
            style=_C,
            direction=ALONG,
            arrangement=_SIDE,
            lines=3,
            qr="address",
            direction_note=_CLASSIC_CELL_TURN if direction is ACROSS else None,
        )
    turned = direction is ACROSS
    canvas = _canvas(medium, turned)
    if min(canvas) < _CELL_MIN_HMM:
        raise VariantUnavailable(_CELL_SMALL)
    for candidate in _chain(style):
        form = _cell_form(candidate, canvas)
        if form is not None:
            return Variant(
                id=form.id,
                style=candidate,
                direction=ACROSS if turned else ALONG,
                arrangement=form.arrangement,
                lines=form.lines,
                qr=form.qr,
                fallback_from=None if candidate is style else style,
                cell_turned=turned,
            )
    raise VariantUnavailable(_CELL_SMALL)  # unreachable: the Kept form always exists


def resolve_variant(
    style: KeptStyle,
    direction: LabelOrientation | None,
    kind: Kind,  # noqa: ARG001 (the signature callers use; no variant depends on the kind now)
    medium: Medium,
) -> Variant:
    """The one variant that prints for ``style`` and ``direction`` on ``medium`` (pure).

    Raises :class:`VariantUnavailable` for a medium without Kept variants (QL 102 and the other
    roll widths) and for a cell below 10 mm."""
    if not has_kept_variants(medium):
        raise VariantUnavailable(_NO_KEPT)
    if medium.kind == "cell":
        return _resolve_cell(style, direction, medium)
    return _resolve_tape(style, direction, medium)
