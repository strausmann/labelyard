# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The cart check gives a Kept label a verdict on QL 29 and P-touch tape (1.9.0 P5b, Task 10).

``TAPE_GEOMETRY`` has no QL 29 and ``resolve_layout`` refuses ``across`` on P-touch tape; the Kept
label is drawn by its own renderer, so a cart with Kept labels is checked item by item, as a cart
with spool labels is, and a Kept label is never called "only the spool label prints here".
"""

from __future__ import annotations

import pytest
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.render_check import check_items, validate_layout

from tests.unit.services.kept_label.conftest import ADDRESS, facts
from tests.unit.services.test_render_check import _FakeLookups, _item, _req


def _kept_lookups(**changes: object) -> _FakeLookups:
    return _FakeLookups(
        data=LabelData(source_app="snipeit", kept=facts(**changes), qr_payload=ADDRESS)
    )


def _kept_item():
    return _item(content_type=ContentType.KEPT_LABEL)


@pytest.mark.parametrize("tape_mm", [62, 29, 24, 12, 9, 102])
async def test_render_check_gives_a_kept_label_a_verdict_on_ql_29(tape_mm: int) -> None:
    out = await check_items(_req(_kept_item(), tape_mm=tape_mm), _kept_lookups())
    assert [(r.ok, r.error_code) for r in out.results] == [(True, None)], tape_mm


@pytest.mark.parametrize("tape_mm", [29, 24])
async def test_a_stacked_tower_is_checked_on_tape_that_resolve_layout_refuses_across(
    tape_mm: int,
) -> None:
    out = await check_items(
        _req(_kept_item(), tape_mm=tape_mm), _kept_lookups(style=KeptStyle.TOWER)
    )
    assert out.results[0].ok


async def test_a_request_orientation_does_not_refuse_a_kept_cart_on_p_touch_tape() -> None:
    request = _req(_kept_item(), tape_mm=24)
    request = request.model_copy(update={"orientation": LabelOrientation.ACROSS})
    validate_layout(request)  # raises UnsupportedTapeError if the generic check still ran
    out = await check_items(request, _kept_lookups())
    assert out.results[0].ok


async def test_a_kept_label_is_not_called_spool_only_where_another_label_is() -> None:
    items = [_kept_item(), _item("A1", content_type=ContentType.QR_TWO_LINES)]
    lookups = _FakeLookups(
        data=lambda identifier: LabelData(
            source_app="snipeit",
            kept=facts(),
            qr_payload=ADDRESS,
            primary_id=identifier,
            title="T",
        )
    )
    out = await check_items(_req(*items, tape_mm=29), lookups)
    kept, other = out.results
    assert kept.ok
    assert (other.ok, other.error_code) == (False, "unsupported_tape")


def test_a_cart_without_kept_labels_on_ql_29_is_still_refused_as_before() -> None:
    with pytest.raises(UnsupportedTapeError):
        validate_layout(_req(_item(), tape_mm=29))


async def test_a_kept_label_on_a_medium_without_variants_gets_the_plain_verdict() -> None:
    """QL 102 keeps the P4 label: it is drawn, so it is ok."""
    out = await check_items(_req(_kept_item(), tape_mm=102), _kept_lookups())
    assert out.results[0].ok


async def test_the_refusal_of_another_label_on_29_mm_names_the_kept_label_too() -> None:
    lookups = _FakeLookups(
        data=lambda identifier: LabelData(
            source_app="snipeit", kept=facts(), qr_payload=ADDRESS, primary_id=identifier, title="T"
        )
    )
    out = await check_items(_req(_kept_item(), _item("A1"), tape_mm=29), lookups)
    assert out.results[1].error_message == (
        "Only the spool label and the Kept label print on 29 mm tape; this layout needs 62 mm tape."
    )


async def test_the_refusal_on_38_mm_keeps_its_old_text() -> None:
    from tests.unit.services.test_render_check import _swatch_lookups

    items = [_item("7", content_type=ContentType.SPOOL_SWATCH, app="spoolman"), _item("A1")]
    out = await check_items(_req(*items, tape_mm=38), _swatch_lookups())
    assert out.results[1].error_message == (
        "Only the spool label prints on 38 mm tape; this layout needs 62 mm tape."
    )


# --- the check carries the chosen style and answers the variant (whole-branch review M8) ----------


def _styled(layout: dict[str, object] | None, identifier: str = "A1"):
    from app.schemas.label_data import KeptLayout
    from app.schemas.render_check import RenderCheckItem, RenderCheckLookup

    return RenderCheckItem(
        content_type=ContentType.KEPT_LABEL,
        lookup=RenderCheckLookup(app="snipeit", identifier=identifier),
        kept_layout=KeptLayout.model_validate(layout) if layout else None,
    )


async def test_the_check_answers_the_variant_and_the_directions_of_a_kept_label() -> None:
    out = await check_items(_req(_styled(None), tape_mm=62), _kept_lookups())
    result = out.results[0]
    assert result.variant is not None and result.directions is not None
    assert result.variant.style == "kept"
    assert result.directions.across.available
    assert result.directions.along.available is False  # the 62 mm roll: across only
    assert result.directions.along.reason == "ql62_across_only"


async def test_the_chosen_style_is_checked_not_the_kinds() -> None:
    """Two items of the same lookup with different looks are two checks, each with its own
    variant (the look is part of the dedupe key)."""
    request = _req(
        _styled(None),
        _styled({"kind": "kept_style", "style": "tower", "orientation": "across"}),
        _styled({"kind": "kept_style", "style": "tower", "orientation": "across"}),
        tape_mm=62,
    )
    out = await check_items(request, _kept_lookups())
    styles = [r.variant.style if r.variant else None for r in out.results]
    assert styles == ["kept", "tower", "tower"]
    assert out.results[1].variant is not None and out.results[1].variant.arrangement == "stacked"


async def test_a_style_without_a_form_on_the_tape_says_what_is_drawn_instead() -> None:
    out = await check_items(
        _req(_styled({"kind": "kept_style", "style": "tower"}), tape_mm=12), _kept_lookups()
    )
    variant = out.results[0].variant
    assert variant is not None
    assert variant.style == "kept" and variant.fallback_from == "tower"


async def test_a_label_that_is_no_kept_label_has_no_variant() -> None:
    out = await check_items(_req(_item(), tape_mm=62), _FakeLookups())
    assert (out.results[0].variant, out.results[0].directions) == (None, None)
