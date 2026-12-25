# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The stacked Kept forms (QR code on top) on QL 62 and on 24 / 18 mm tape (1.9.0 P5b, #551,
spec 5.2): ``kept_stacked`` and ``kept_stacked_tape``, and what holds for every style's stacked
form. A stacked tape label is the band (height = the head's pins); ``_upright`` turns it back.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.integrations.kept.glyphs import PATH_SEPARATOR
from app.integrations.kept.styles import Medium
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.kept_label import render_kept_label
from app.services.kept_label.tape import TAPE_MAX_LENGTH_PX
from app.services.layout_engine import LayoutEngine
from app.services.ql_layout import (
    ACROSS_MAX_LENGTH_PX,
    ALONG_MAX_LENGTH_PX,
    KEPT_ACROSS_MAX_LENGTH_PX,
)
from PIL import Image

from tests.unit.services.kept_label.conftest import (
    ADDRESS,
    PRINTED,
    WORST_NAMES,
    Drawn,
    assert_whole_dots,
    decode,
    facts,
    ink_box,
    qr_ink,
)

ACROSS = LabelOrientation.ACROSS
KEPT = KeptStyle.KEPT
QL62 = Medium("ql", width_mm=62)
UNTURN = Image.Transpose.ROTATE_270


def _pt(width: int) -> Medium:
    return Medium("pt", width_mm=width)


def _draw(medium: Medium, style: KeptStyle, **changes: Any) -> Image.Image:
    """The stacked label as the renderer returns it (tape: the band)."""
    return render_kept_label(
        facts(style=style, orientation=ACROSS, **changes), ADDRESS, medium
    ).image


def _upright(medium: Medium, style: KeptStyle, **changes: Any) -> Image.Image:
    """The stacked label upright: a tape band turned back."""
    image = _draw(medium, style, **changes)
    return image.transpose(UNTURN) if medium.kind == "pt" else image


def name_lines_of(spy: list[Drawn]) -> list[str]:
    """The lines drawn in the size of the name (the second text of a stacked label)."""
    return [d.text for d in spy if d.size == spy[1].size]


def _texts(spy: list[Drawn]) -> list[str]:
    return [d.text for d in spy]


class TestKeptStackedOnQl62:
    def test_the_qr_is_on_top_at_12_dots_then_code_name_and_path_below_it(
        self, text_spy: list[Drawn]
    ) -> None:
        image = _draw(QL62, KEPT)
        assert image.width == 696 and decode(image) == [ADDRESS]
        box = qr_ink(image, 12)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * 12, 29 * 12)
        assert_whole_dots(image, box, 12)
        assert _texts(text_spy) == [
            PRINTED,
            "Cordless drill",
            PATH_SEPARATOR.join(("Basement", "Workshop", "Shelf 2")),
        ]
        code, name, path = text_spy
        assert box[3] <= code.xy[1] < name.xy[1] < path.xy[1]
        assert code.xy[0] == name.xy[0] == path.xy[0]  # left aligned, as the mockup draws it
        assert code.size > name.size > path.size  # the code leads, bold and largest

    def test_a_container_shows_brand_and_model_as_the_third_line(
        self, text_spy: list[Drawn]
    ) -> None:
        _draw(QL62, KEPT, kind="container", place_path=(), brand_model="IKEA SAMLA 22 l")
        assert _texts(text_spy)[-1] == "IKEA SAMLA 22 l"

    def test_a_place_without_a_path_has_code_and_name_only(self, text_spy: list[Drawn]) -> None:
        image = _draw(QL62, KEPT, kind="place", name="Shelf 2", place_path=())
        assert _texts(text_spy) == [PRINTED, "Shelf 2"] and decode(image) == [ADDRESS]

    def test_a_stacked_ql62_label_is_not_cut_at_50_mm_and_keeps_its_qr_size(
        self, text_spy: list[Drawn]
    ) -> None:
        long_path = tuple(f"Step number {n} of the long path" for n in range(1, 9))
        image = _draw(
            QL62, KEPT, name="Cordless drill with a very long name " * 6, place_path=long_path
        )
        assert ACROSS_MAX_LENGTH_PX < image.height <= KEPT_ACROSS_MAX_LENGTH_PX
        assert KEPT_ACROSS_MAX_LENGTH_PX == ALONG_MAX_LENGTH_PX
        assert len(name_lines_of(text_spy)) == 2  # the name keeps both lines: nothing was cut
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, 12)
        assert box[2] - box[0] == 29 * 12
        assert name_lines_of(text_spy)[-1].endswith("…")  # the name ends in an ellipsis

    def test_a_huge_name_is_cut_with_an_ellipsis_and_never_grows_past_the_cap(self) -> None:
        image = _draw(QL62, KEPT, name="word " * 2000)
        assert image.height <= KEPT_ACROSS_MAX_LENGTH_PX
        assert decode(image) == [ADDRESS]


@pytest.mark.parametrize(("tape", "dots", "width"), [(24, 4, 128), (18, 3, 112)])
class TestKeptStackedOnTape:
    def test_the_qr_is_across_the_width_then_code_name_and_path(
        self, tape: int, dots: int, width: int, text_spy: list[Drawn]
    ) -> None:
        image = _upright(_pt(tape), KEPT)
        assert image.width == width == TAPE_GEOMETRY[tape].printable_px
        assert decode(image) == [ADDRESS]
        box = qr_ink(image, dots)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * dots, 29 * dots)
        assert_whole_dots(image, box, dots)
        assert box[0] == (width - 29 * dots) // 2  # centred across the tape
        assert _texts(text_spy)[0] == PRINTED
        assert text_spy[0].xy[1] >= box[3]  # the code below the QR code
        assert text_spy[1].xy[1] > text_spy[0].xy[1]
        assert min(d.size for d in text_spy) >= 18  # 2.5 mm em at 180 dpi

    def test_the_length_follows_the_content(self, tape: int, dots: int, width: int) -> None:
        short = _upright(_pt(tape), KEPT, name="Drill", place_path=())
        long = _upright(_pt(tape), KEPT, name="Cordless drill " * 6)
        assert short.width == long.width == width
        assert short.height < long.height <= TAPE_MAX_LENGTH_PX

    def test_nothing_is_inked_outside_the_printable_width(
        self, tape: int, dots: int, width: int
    ) -> None:
        for name in WORST_NAMES.values():
            image = _upright(_pt(tape), KEPT, name=name)
            ink = ink_box(image)
            assert ink[0] >= 0 and ink[2] <= width and decode(image) == [ADDRESS]


# Classic has no stacked form (the rc.2 label); test_classic.py covers it.
STYLES = [s for s in KeptStyle if s is not KeptStyle.CLASSIC]
MEDIA = [QL62, _pt(24), _pt(18)]
MEDIA_IDS = ["ql62", "pt24", "pt18"]
#: What each style draws when across is chosen (spec 5.2: every style has a stacked form).
STACKED_IDS = {
    ("ql", KEPT): "kept_stacked",
    ("ql", KeptStyle.NAME_FIRST): "headline_stacked",
    ("ql", KeptStyle.HEADLINE): "headline_stacked",
    ("ql", KeptStyle.KIND_BAR): "kind_bar_stacked",
    ("ql", KeptStyle.TOWER): "tower",
    ("pt", KEPT): "kept_stacked_tape",
    ("pt", KeptStyle.NAME_FIRST): "name_first_stacked_tape",
    ("pt", KeptStyle.HEADLINE): "name_first_stacked_tape",
    ("pt", KeptStyle.KIND_BAR): "kind_bar_stacked_tape",
    ("pt", KeptStyle.TOWER): "tower_tape",
}


@pytest.mark.parametrize("medium", MEDIA, ids=MEDIA_IDS)
@pytest.mark.parametrize("style", STYLES)
def test_every_style_has_a_stacked_form_on_ql62_and_tape_24_and_18(
    style: KeptStyle, medium: Medium
) -> None:
    rendered = render_kept_label(facts(style=style, orientation=ACROSS), ADDRESS, medium)
    assert rendered.variant.arrangement == "stacked"
    assert rendered.variant.id == STACKED_IDS[(medium.kind, style)]
    assert rendered.variant.direction is ACROSS and decode(rendered.image) == [ADDRESS]


def test_across_on_12_mm_tape_is_replaced_by_along_and_says_so() -> None:
    for style in STYLES:
        rendered = render_kept_label(facts(style=style, orientation=ACROSS), ADDRESS, _pt(12))
        assert rendered.variant.direction is LabelOrientation.ALONG
        assert rendered.variant.arrangement == "side_by_side"
        assert rendered.variant.direction_note == "tape_too_narrow_for_across"
        assert rendered.image.height == TAPE_GEOMETRY[12].printable_px  # the along band


def test_the_direction_is_part_of_the_answer() -> None:
    ids = {
        direction: render_kept_label(facts(style=KEPT, orientation=direction), ADDRESS, QL62)
        for direction in (None, ACROSS, LabelOrientation.ALONG)
    }
    assert [r.variant.id for r in ids.values()] == ["kept_compact", "kept_stacked", "kept_compact"]
    assert len({r.image.size for r in ids.values()}) == 2
    assert ids[LabelOrientation.ALONG].variant.direction_note == "ql62_across_only"
    for tape in (24, 18):
        stacked = render_kept_label(facts(style=KEPT, orientation=ACROSS), ADDRESS, _pt(tape))
        side = render_kept_label(
            facts(style=KEPT, orientation=LabelOrientation.ALONG), ADDRESS, _pt(tape)
        )
        assert stacked.variant.id != side.variant.id
        assert stacked.image.height == side.image.height == TAPE_GEOMETRY[tape].printable_px


def test_other_content_types_keep_the_50_mm_across_cap() -> None:
    long = LabelData(
        source_app="manual",
        title="Cordless drill with a very long name " * 12,
        primary_id="K7D-2QX",
        secondary=("More text " * 30,),
        qr_payload=ADDRESS,
    )
    image = LayoutEngine().render(62, ContentType.QR_THREE_LINES, long, orientation=ACROSS)
    assert image.size[0] == 696 and image.height <= ACROSS_MAX_LENGTH_PX
    stacked = _draw(QL62, KEPT, name="Cordless drill with a very long name " * 6)
    assert stacked.height > ACROSS_MAX_LENGTH_PX  # the Kept label is not cut there


#: (id, medium, style, module dots): the stacked and Tower variants of this task.
NEW = [
    ("kept_stacked", QL62, KEPT, 12),
    ("kept_stacked_tape", _pt(24), KEPT, 4),
    ("kept_stacked_tape", _pt(18), KEPT, 3),
    ("kind_bar", QL62, KeptStyle.KIND_BAR, 6),
    ("kind_bar_stacked", QL62, KeptStyle.KIND_BAR, 10),
    ("kind_bar_stacked_tape", _pt(24), KeptStyle.KIND_BAR, 4),
    ("kind_bar_stacked_tape", _pt(18), KeptStyle.KIND_BAR, 3),
    ("tower", QL62, KeptStyle.TOWER, 12),
    ("tower_ql29", Medium("ql", width_mm=29), KeptStyle.TOWER, 8),
    ("tower_tape", _pt(24), KeptStyle.TOWER, 4),
    ("tower_tape", _pt(18), KeptStyle.TOWER, 3),
]


def test_the_style_table_matches_what_is_drawn() -> None:
    """``Variant.lines`` and ``module_dots`` say what the renderer draws (the table is the one
    source the lookup and the tester read)."""
    from app.integrations.kept.styles import resolve_variant

    for vid, medium, style, dots in NEW:
        direction = (
            ACROSS if medium.kind == "pt" or vid in {"kept_stacked", "kind_bar_stacked"} else None
        )
        v = resolve_variant(style, direction, "thing", medium)
        assert (v.id, v.lines, v.module_dots) == (vid, 3, dots)


@pytest.mark.parametrize("variant", NEW, ids=[f"{v[0]}-{v[1].width_mm}" for v in NEW])
class TestWorstCase:
    @pytest.mark.parametrize("label", [*sorted(WORST_NAMES), "huge", "controls", "empty"])
    @pytest.mark.parametrize("kind", ["thing", "container", "place"])
    def test_worst_case_names_on_every_kind(
        self, variant: tuple[Any, ...], label: str, kind: str
    ) -> None:
        vid, medium, style, dots = variant
        names = {
            **WORST_NAMES,
            "huge": "word " * 2000,
            "controls": "Box\x00\x07\u200b\u202e one\ttwo\nthree " * 8,
            "empty": "",
        }
        extra: dict[str, Any] = {"kind": kind, "name": names[label]}
        if kind == "container":
            extra.update(place_path=(), brand_model="IKEA SAMLA 22 l " * 8)
        direction = (
            ACROSS if medium.kind == "pt" or vid in {"kept_stacked", "kind_bar_stacked"} else None
        )
        rendered = render_kept_label(
            facts(style=style, orientation=direction, **extra), ADDRESS, medium
        )
        assert rendered.variant.id == vid
        image = rendered.image
        upright = image.transpose(UNTURN) if medium.kind == "pt" else image
        assert decode(upright) == [ADDRESS]
        box = qr_ink(upright, dots)
        assert (box[2] - box[0], box[3] - box[1]) == (29 * dots, 29 * dots), "QR never shrinks"
        assert_whole_dots(upright, box, dots)
        ink = ink_box(image)
        assert ink[0] >= 0 and ink[2] <= image.width and ink[3] <= image.height
        if medium.kind == "pt":
            assert image.height == TAPE_GEOMETRY[medium.width_mm or 0].printable_px
            assert image.width <= TAPE_MAX_LENGTH_PX
        else:
            assert max(image.size) <= max(KEPT_ACROSS_MAX_LENGTH_PX, 696)

    def test_an_address_too_long_for_the_box_is_refused_never_shrunk(
        self, variant: tuple[Any, ...]
    ) -> None:
        from app.printer_backends.exceptions import QrPayloadTooLongError

        vid, medium, style, _ = variant
        direction = (
            ACROSS if medium.kind == "pt" or vid in {"kept_stacked", "kind_bar_stacked"} else None
        )
        too_long = ADDRESS + "/a-much-longer-path-that-needs-version-four"
        with pytest.raises(QrPayloadTooLongError):
            render_kept_label(facts(style=style, orientation=direction), too_long, medium)
