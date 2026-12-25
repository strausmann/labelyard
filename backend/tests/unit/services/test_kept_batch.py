# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A batch with Kept labels: each prints in its own direction (1.9.0 P5b, plan Task 10).

The QL backend turns every image of an ``along`` batch with ``ROTATE_270`` and none of an
``across`` batch; ``kept_label_for_batch`` turns a Kept image first so that the backend's turn
leaves it in the direction it was drawn in. The tests simulate the backend's rotation and compare
with the single print.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.printer_backends.exceptions import SpoolLabelOnlyTapeError
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_layout import LabelOrientation
from app.schemas.print_request import PrintOptions, PrintRequest, RawLabelData
from app.services.kept_label.batch import kept_label_for_batch
from PIL import Image

from tests.unit.services.kept_label.conftest import ADDRESS, facts
from tests.unit.services.test_print_service_kept import live, same, stored
from tests.unit.services.test_print_service_layout import _printed

ALONG = LabelOrientation.ALONG
ACROSS = LabelOrientation.ACROSS


def at_the_head(image: Image.Image, flag: LabelOrientation | None) -> Image.Image:
    """What the QL backend does with an image under a direction flag (``prepare_image``)."""
    return image.transpose(Image.Transpose.ROTATE_270) if flag is ALONG else image


def kept_request(**changes: Any) -> PrintRequest:
    return PrintRequest(
        content_type=ContentType.KEPT_LABEL,
        data=RawLabelData(kept=facts(**changes), qr_payload=ADDRESS),
        options=PrintOptions(),
    )


def generic_request() -> PrintRequest:
    return PrintRequest(
        content_type=ContentType.QR_TWO_LINES,
        data=RawLabelData(title="Oat milk", primary_id="1", qr_payload="https://x.invalid/1"),
        options=PrintOptions(),
    )


@pytest.mark.parametrize("variant", [ALONG, ACROSS])
@pytest.mark.parametrize("batch", [ALONG, ACROSS, None])
def test_the_backends_turn_leaves_a_kept_image_in_its_own_direction(
    variant: LabelOrientation, batch: LabelOrientation | None
) -> None:
    image = Image.new("L", (696, 300))
    image.putpixel((1, 2), 255)
    image.putpixel((100, 200), 128)
    # what a single print of that direction puts at the head
    single = at_the_head(image, variant)
    batched = at_the_head(kept_label_for_batch(image, variant, batch), batch)
    if batch is None:  # no batch flag: the backend decides by size, the image is left alone
        assert kept_label_for_batch(image, variant, batch) is image
    else:
        assert same(batched, single)


def test_the_same_direction_is_left_unchanged() -> None:
    image = Image.new("L", (696, 300))
    assert kept_label_for_batch(image, ACROSS, ACROSS) is image
    assert kept_label_for_batch(image, ALONG, ALONG) is image


def test_an_along_image_in_an_across_batch_is_turned_270_and_an_across_image_in_an_along_batch_90():
    image = Image.new("L", (40, 20))
    image.putpixel((3, 4), 255)
    assert same(
        kept_label_for_batch(image, ALONG, ACROSS), image.transpose(Image.Transpose.ROTATE_270)
    )
    assert same(
        kept_label_for_batch(image, ACROSS, ALONG), image.transpose(Image.Transpose.ROTATE_90)
    )


async def test_a_batch_of_a_side_by_side_and_a_stacked_label_prints_each_in_its_own_direction() -> (
    None
):
    # QL 29: the Kept style runs along there and the Tower across.
    svc, backend, store, queue = await live(29)
    try:
        side = {"style": KeptStyle.KEPT, "orientation": ALONG, "name": "Side"}
        stacked = {"style": KeptStyle.TOWER, "name": "Stacked"}
        ids = await svc.submit_batch_job(
            [kept_request(**side), kept_request(**stacked)], half_cut=False
        )
        await _printed(backend, 2)
        flag = backend.printed_orientations[0]
        assert flag is not None and all(o is flag for o in backend.printed_orientations)
        singles = []
        for changes in (side, stacked):
            svc2, backend2, _store2, queue2 = await live(29)
            try:
                await svc2.submit_print_job(kept_request(**changes))
                await _printed(backend2, 1)
                singles.append(
                    at_the_head(backend2.printed_images[0], backend2.printed_orientations[0])
                )
            finally:
                await queue2.stop()
        for image, single in zip(backend.printed_images, singles, strict=True):
            assert same(at_the_head(image, flag), single)
        # the rows say so, and a re-render (restart, retry) turns the same way
        for job_id, image in zip(ids, backend.printed_images, strict=True):
            payload = await stored(store, job_id)
            assert payload["options"]["orientation"] == str(flag)
            assert same(queue._rerender_from_db_payload(payload), image)
    finally:
        await queue.stop()


async def test_a_kept_label_does_not_decide_the_batch_flag() -> None:
    """A generic label next to a Kept label: the generic one's direction is the batch's."""
    svc, backend, _store, queue = await live(62)
    try:
        await svc.submit_batch_job(
            [kept_request(style=KeptStyle.KEPT, orientation=ALONG), generic_request()],
            half_cut=False,
        )
        await _printed(backend, 2)
        # 62 mm generic default is across, and so is the Kept label whatever it stored
        assert backend.printed_orientations == [ACROSS, ACROSS]
    finally:
        await queue.stop()


async def test_a_kept_label_does_not_conflict_with_an_explicit_orientation_of_a_generic_one() -> (
    None
):
    svc, backend, _store, queue = await live(62)
    try:
        generic = generic_request().model_copy(update={"options": PrintOptions(orientation=ALONG)})
        await svc.submit_batch_job(
            [kept_request(style=KeptStyle.KEPT, orientation=ACROSS), generic], half_cut=False
        )
        await _printed(backend, 2)
        assert backend.printed_orientations == [ALONG, ALONG]
    finally:
        await queue.stop()


@pytest.mark.parametrize("first", [ALONG, ACROSS])
async def test_an_all_kept_batch_takes_the_first_items_direction(
    first: LabelOrientation,
) -> None:
    # QL 29: the Kept style runs along there and the Tower across.
    along = {"style": KeptStyle.KEPT}
    across = {"style": KeptStyle.TOWER}
    one, two = (along, across) if first is ALONG else (across, along)
    svc, backend, _store, queue = await live(29)
    try:
        await svc.submit_batch_job(
            [kept_request(**one), kept_request(**two, name="Second")],
            half_cut=False,
        )
        await _printed(backend, 2)
        assert backend.printed_orientations == [first, first]
    finally:
        await queue.stop()


async def test_a_kept_batch_on_ql_29_is_not_refused_as_spool_only() -> None:
    svc, backend, store, queue = await live(29)
    try:
        ids = await svc.submit_batch_job(
            [
                kept_request(style=KeptStyle.TOWER),
                kept_request(style=KeptStyle.KEPT, name="Hammer"),
            ],
            half_cut=False,
        )
        await _printed(backend, 2)
        assert len(ids) == 2
        # a generic label next to them is still refused: it does not print on QL 29
        with pytest.raises(SpoolLabelOnlyTapeError) as caught:
            await svc.submit_batch_job([kept_request(), generic_request()], half_cut=False)
        assert caught.value.content_types == ("qr_two_lines",)
        _ = store
    finally:
        await queue.stop()


async def test_a_p_touch_batch_needs_no_turn() -> None:
    """P-touch images are bands: a stacked label (across) and a side-by-side one print as drawn."""
    svc, backend, _store, queue = await live(24)
    try:
        await svc.submit_batch_job(
            [kept_request(style=KeptStyle.TOWER), kept_request(style=KeptStyle.KEPT)],
            half_cut=False,
        )
        await _printed(backend, 2)
        single_svc, single_backend, _s, single_queue = await live(24)
        try:
            await single_svc.submit_print_job(kept_request(style=KeptStyle.TOWER))
            await _printed(single_backend, 1)
            assert same(backend.printed_images[0], single_backend.printed_images[0])
        finally:
            await single_queue.stop()
    finally:
        await queue.stop()


async def test_a_classic_label_is_stored_and_batched_in_the_direction_it_was_drawn() -> None:
    from app.schemas.label_data import ClassicLayout

    classic = {
        "style": KeptStyle.CLASSIC,
        "classic": ClassicLayout(content_type="qr_three_lines", layout_preset=None),
    }
    cases = [
        (62, ACROSS, ACROSS),
        (62, ALONG, ACROSS),  # the 62 mm roll takes no along
        (102, ALONG, ALONG),
        (102, None, ACROSS),
        (24, ACROSS, ALONG),  # a P-touch tape has no across: Classic prints along
    ]
    for tape_mm, stored_dir, expected in cases:
        svc, backend, store, queue = await live(tape_mm)
        try:
            job_id = await svc.submit_print_job(kept_request(orientation=stored_dir, **classic))
            await _printed(backend, 1)
            payload = await stored(store, job_id)
            assert payload["options"]["orientation"] == str(expected), (tape_mm, stored_dir)
            assert backend.printed_orientations[0] is expected
        finally:
            await queue.stop()
    # a batch of an along and an across Classic label on 102 mm: each in its own direction
    svc, backend, _store, queue = await live(102)
    try:
        await svc.submit_batch_job(
            [
                kept_request(orientation=ALONG, **classic),
                kept_request(orientation=ACROSS, name="Second", **classic),
            ],
            half_cut=False,
        )
        await _printed(backend, 2)
        flag = backend.printed_orientations[0]
        assert flag is ACROSS  # 102 mm: the tape's default; the along label is turned for it
        singles = []
        for changes in (
            {"orientation": ALONG, **classic},
            {"orientation": ACROSS, "name": "Second", **classic},
        ):
            s2, b2, _st2, q2 = await live(102)
            try:
                await s2.submit_print_job(kept_request(**changes))
                await _printed(b2, 1)
                singles.append(at_the_head(b2.printed_images[0], b2.printed_orientations[0]))
            finally:
                await q2.stop()
        for image, single in zip(backend.printed_images, singles, strict=True):
            assert same(at_the_head(image, flag), single)
    finally:
        await queue.stop()
