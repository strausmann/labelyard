# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One decision by the cell source: how a sheet cell is drawn, fit-checked and previewed (1.9.0 P4,
#151, review 28a, I1 and G2).

The review proved that the generic QR path draws an ASN label silently at 0.17 mm modules (it asks
for one dot per module only), so the ASN source must never reach it. ``cell_dispatch`` is the one
place that says "this cell is an ASN cell": the label box, not the content box, is its box; it is
drawn by ``render_asn_cell``, fit-checked by the label design and previewed from the same drawing;
and the generic path refuses the source. Each site that draws or checks a cell has a test here
(and a counter-test in the task report: the branch removed, the test red).
"""

from __future__ import annotations

import io
from dataclasses import asdict
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
import zxingcpp
from app.asn.labels import AsnLabelDoesNotFitError, asn_label, label_parts
from app.models.asn import AsnSeries
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.services.page_jobs import PagePayload
from app.sheets import cell_label
from app.sheets.cell_dispatch import (
    cell_box,
    check_fits,
    is_asn_cell,
    refuse_generic,
)
from app.sheets.cell_render import (
    DEFAULT_CELL_RENDERER,
    PREVIEW_QR_MASK,
    box_px,
    content_box,
)
from app.sheets.errors import ItemContentMismatchError
from app.sheets.geometry import Geometry, cell_origin
from app.sheets.print_service import (
    ResolvedItem,
    _CellJob,
    _check_plan_items,
    _check_retry_fits,
    _draw_page,
    check_item_fits,
    downscale_to_preview,
)
from app.sheets.reservation import ItemMeta
from app.sheets.sheet_page import (
    PREVIEW_DPI,
    SheetCellPayload,
    SheetPageDetail,
    render_sheet_page,
)
from PIL import Image

ASN = "paperless-asn"
L4731 = Geometry("A4", 21000, 29700, 2540, 1000, 7, 27, 2790, 1000, 1350, 860, 150, "rectangle")
SHORT = Geometry("A4", 21000, 29700, 2540, 600, 7, 45, 2790, 600, 1350, 860, 150, "rectangle")
ROUND = Geometry("A4", 21000, 29700, 2500, 2500, 7, 10, 2700, 2700, 1000, 1000, None, "round")


def _label(prefix: str = "ASN", marker: str = "", number: int = 107) -> LabelData:
    series = AsnSeries(
        connection_id="archive",
        name="S",
        marker=marker,
        range_from=1,
        range_to=99999,
        padding=5,
    )
    return asn_label(prefix, series, number)


def _item(label: LabelData | None = None, source: str = ASN) -> ResolvedItem:
    label = label or _label()
    return ResolvedItem(
        label=label,
        content_type=ContentType.QR_ONE_LINE,
        meta=ItemMeta(source, label.primary_id or "", "107"),
        lookup=None,
    )


def _decode(image: Image.Image) -> list[str]:
    reader = zxingcpp.read_barcodes(
        image.convert("L"), formats=zxingcpp.barcode_formats_from_str("QRCode")
    )
    return [r.text for r in reader]


# ------------------------------------------------------------------------------ the decision
def test_a_cell_is_an_asn_cell_by_its_source_only() -> None:
    assert is_asn_cell(ASN)
    for other in (None, "", "api", "hub", "kept", "paperless", "paperless-asn2", "ASN"):
        assert not is_asn_cell(other)


def test_the_box_of_an_asn_cell_is_the_label_and_of_every_other_cell_the_content_box() -> None:
    ox, oy = cell_origin(L4731, 5)
    label = cell_box(L4731, 5, ASN)
    assert (label.x, label.y, label.w, label.h) == (ox, oy, L4731.label_w, L4731.label_h)
    assert cell_box(L4731, 5, "api") == content_box(L4731, 5)
    assert cell_box(L4731, 5, None) == content_box(L4731, 5)


def test_the_generic_path_refuses_the_asn_source_and_a_label_of_that_source_app() -> None:
    with pytest.raises(ContentTypeDataMismatchError) as by_source:
        refuse_generic(ASN)
    assert by_source.value.missing_fields == ("source",)
    with pytest.raises(ContentTypeDataMismatchError):
        refuse_generic("api", _label())  # the label says it is an ASN label
    refuse_generic("api", LabelData(source_app="api", primary_id="x"))  # nothing to say
    refuse_generic(None)


def test_the_generic_renderer_refuses_a_label_of_the_asn_source_app() -> None:
    """The deepest guard: whatever site forgot the dispatch, the renderer does not draw it (it
    would draw it at 2 dots a module, below the floor, without a word)."""
    with pytest.raises(ContentTypeDataMismatchError):
        DEFAULT_CELL_RENDERER.render(
            box_w_mm=22.5,
            box_h_mm=7.1,
            dpi=300,
            content_type=ContentType.QR_ONE_LINE,
            data=_label(),
        )


# --------------------------------------------------------------- site: check_item_fits (G2)
def test_an_asn_item_that_fits_the_label_box_passes_the_check() -> None:
    check_item_fits(_item(), 0, allow_qr=True, geometry=L4731, cell=3, render_dpi=300)


def test_an_asn_item_in_a_cell_too_short_for_the_floor_is_refused_by_the_label_design() -> None:
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        check_item_fits(_item(), 0, allow_qr=True, geometry=SHORT, cell=3, render_dpi=300)
    assert refused.value.reason == "qr"


def test_an_asn_item_whose_text_does_not_fit_is_refused_with_the_text_reason() -> None:
    label = _label(prefix="P" * 32, marker="ABCDEFGH", number=4294967295)
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        check_item_fits(_item(label), 0, allow_qr=True, geometry=L4731, cell=3, render_dpi=300)
    assert refused.value.reason == "text"


@pytest.mark.parametrize("dpi", [300, 600])
def test_a_stored_cell_without_a_title_is_a_one_line_label_at_every_resolution(dpi: int) -> None:
    """Re-review 28a, N5: the head in ``title`` is what cuts the cell by its parts. A cell stored
    without one is a one-line label by design; the retry at another resolution checks it as such
    (the same text both times: no guess about where the number starts)."""
    label = _label().model_copy(update={"title": None})
    check_item_fits(_item(label), 0, allow_qr=True, geometry=L4731, cell=3, render_dpi=dpi)
    assert label_parts(label) == ("", "ASN00107")


@pytest.mark.parametrize("geometry", [L4731, ROUND])
def test_an_asn_item_is_refused_on_a_type_without_qr_and_on_round_cells(
    geometry: Geometry,
) -> None:
    with pytest.raises(ItemContentMismatchError) as refused:
        check_item_fits(
            _item(), 0, allow_qr=geometry is not L4731, geometry=geometry, cell=1, render_dpi=300
        )
    assert refused.value.detail == {"item_index": 0, "missing_fields": ["qr_payload"]}


def test_check_fits_answers_for_the_asn_source_only() -> None:
    assert check_fits(
        ASN, _label(), index=0, allow_qr=True, geometry=L4731, render_dpi=300
    )  # handled: an ASN cell that fits
    assert not check_fits(
        "api", _label(), index=0, allow_qr=True, geometry=L4731, render_dpi=300
    )  # not its business: the generic check goes on


def test_another_source_keeps_the_generic_check_with_the_same_label() -> None:
    """The counterpart: the same text from any other source takes the generic path as before."""
    other = _item(LabelData(source_app="api", primary_id="ASN00107", qr_payload="ASN00107"), "api")
    check_item_fits(other, 0, allow_qr=True, geometry=L4731, cell=3, render_dpi=300)


def test_the_generic_check_refuses_a_label_of_the_asn_source_app_under_any_source() -> None:
    sneaky = _item(_label(), "api")  # the cell's source says api, the label says it is an ASN label
    with pytest.raises(ItemContentMismatchError) as refused:
        check_item_fits(sneaky, 0, allow_qr=True, geometry=L4731, cell=3, render_dpi=300)
    assert refused.value.detail == {"item_index": 0, "missing_fields": ["source"]}


# ------------------------------------------------ sites: _check_plan_items, _check_retry_fits
def _plan(geometry: Geometry, cell: int = 2) -> Any:
    sheet = SimpleNamespace(geometry=geometry, allow_qr=True, code="L4731-0001", code_hint=None)
    return SimpleNamespace(id_cell=None, item_cells=[cell], sheet=sheet)


def test_the_plan_check_sends_the_asn_item_through_the_dispatch() -> None:
    _check_plan_items([_plan(L4731)], [_item()], 300, lambda c: f"s:{c}")
    with pytest.raises(AsnLabelDoesNotFitError):
        _check_plan_items([_plan(SHORT)], [_item()], 300, lambda c: f"s:{c}")


def _detail(geometry: Geometry, label: LabelData | None = None, source: str | None = ASN) -> Any:
    return SheetPageDetail(
        sheet_id=uuid4(),
        sheet_code="L4731-0001",
        type_key="l4731rev",
        type_version_id=uuid4(),
        geometry=asdict(geometry),
        allow_qr=True,
        cells=[
            SheetCellPayload(
                cell=2,
                content_type=ContentType.QR_ONE_LINE,
                label_data=(label or _label()).model_dump(mode="json"),
                mapped=False,
                source=source,
                purpose="ASN00107",
                ref="107",
            )
        ],
        job_summary={"sheet_code": "L4731-0001", "cell_count": 1},
    )


def test_the_retry_check_sends_the_stored_asn_cell_through_the_dispatch_at_the_new_dpi() -> None:
    _check_retry_fits(_detail(L4731), 300)
    _check_retry_fits(_detail(L4731), 600)
    with pytest.raises(AsnLabelDoesNotFitError) as refused:
        _check_retry_fits(_detail(SHORT), 300)  # a stored page on cells too short for the floor
    assert not isinstance(refused.value, ValueError)  # the jobs route would call it a bad payload


# ------------------------------------------------------- site: _draw_page (preview of a page)
def _ink(png: bytes) -> tuple[int, int, int, int]:
    box = Image.open(io.BytesIO(png)).convert("L").point(lambda p: 255 if p < 128 else 0).getbbox()
    assert box is not None
    return box


def test_the_page_preview_draws_an_asn_cell_in_the_label_box() -> None:
    label = _label()
    drawn = _draw_page(
        DEFAULT_CELL_RENDERER,
        L4731,
        [_CellJob(2, ContentType.QR_ONE_LINE, label, 0, source=ASN)],
        None,
        None,
        300,
    )
    image = drawn.images[0][1].image
    assert image.size == box_px(L4731.label_w / 100, L4731.label_h / 100, PREVIEW_DPI)
    label_box = cell_box(L4731, 2, ASN)
    k = PREVIEW_DPI / 2540
    left, top = round(label_box.x * k), round(label_box.y * k)
    page = Image.open(io.BytesIO(drawn.png)).convert("1")
    # the picture sits exactly at the label's corner (not at the content box's, 1.45 mm in)
    assert page.crop((left, top, left + image.width, top + image.height)).tobytes() == (
        image.convert("1").tobytes()
    )
    ink = _ink(drawn.png)
    assert ink[0] >= left and ink[1] >= top  # and nothing is inked outside the label's corner


def test_the_page_preview_draws_the_asn_cell_as_the_job_prints_it_reduced() -> None:
    from app.asn.labels import render_asn_cell

    label = _label()
    box = cell_box(L4731, 2, ASN)
    drawn = _draw_page(
        DEFAULT_CELL_RENDERER,
        L4731,
        [_CellJob(2, ContentType.QR_ONE_LINE, label, 0, source=ASN)],
        None,
        None,
        600,
    )
    w, h = box_px(box.w / 100, box.h / 100, 600)
    job = render_asn_cell(label, width_px=w, height_px=h, dpi=600, qr_mask=PREVIEW_QR_MASK)
    assert drawn.images[0][1].image.tobytes() == downscale_to_preview(job, box).tobytes()


def test_the_page_preview_refuses_an_asn_cell_that_does_not_fit_with_the_asn_error() -> None:
    """Not turned into a generic mismatch: the job and the preview route answer it themselves."""
    with pytest.raises(AsnLabelDoesNotFitError):
        _draw_page(
            DEFAULT_CELL_RENDERER,
            SHORT,
            [_CellJob(2, ContentType.QR_ONE_LINE, _label(), 0, source=ASN)],
            None,
            None,
            300,
        )


# ---------------------------------------------------- site: render_sheet_page (the job's PDF)
def _pdf(geometry: Geometry, source: str | None, label: LabelData | None = None) -> bytes:
    detail = _detail(geometry, label, source)
    payload = PagePayload(
        kind="sheet_page",
        media="A4",
        tray="auto",
        render_dpi=300,
        job_name="Sheet",
        calibration=None,
        detail=detail.model_dump(mode="json"),
    )
    return render_sheet_page(payload, compress=False)


def test_the_job_pdf_places_an_asn_cell_at_the_label_box() -> None:
    from tests.helpers import pdf_inspect as pi

    pdf = _pdf(L4731, ASN)
    (m,) = [m for m in pi.cm_matrices(pdf) if m[1] == 0 and m[2] == 0 and m[0] > 0 and m[3] > 0]
    box = cell_box(L4731, 2, ASN)
    k = 72 / 25.4 / 100
    assert m == pytest.approx(
        (box.w * k, 0, 0, box.h * k, box.x * k, (L4731.page_h - box.y - box.h) * k), abs=1e-3
    )


def test_the_job_pdf_of_an_asn_cell_that_does_not_fit_is_refused_not_drawn_small() -> None:
    with pytest.raises(AsnLabelDoesNotFitError):
        _pdf(SHORT, ASN)


def test_the_job_pdf_of_the_same_label_from_another_source_is_refused_by_the_generic_renderer() -> (
    None
):
    """The stored cell says ``api`` but its label says ASN: no site may draw it generically."""
    with pytest.raises(ContentTypeDataMismatchError):
        _pdf(L4731, "api")


# ------------------------------------------------ site: cell_label.render_cell_preview (archive)
def test_the_archive_picture_of_an_asn_cell_is_the_label_box_and_scans() -> None:
    label = _label(marker="GEM", number=20107)
    box = cell_box(L4731, 2, ASN)
    png = cell_label.render_cell_preview(
        label.model_dump(mode="json"),
        "qr_one_line",
        box.w / 100,
        box.h / 100,
        L4731,
        source=ASN,
    )
    image = Image.open(io.BytesIO(png))
    assert image.size == box_px(box.w / 100, box.h / 100, cell_label.PREVIEW_DPI)
    assert _decode(image) == ["ASN-GEM-20107"]


def test_the_archive_refuses_an_asn_label_of_a_cell_without_the_source() -> None:
    box = content_box(L4731, 2)
    with pytest.raises(ContentTypeDataMismatchError):
        cell_label.render_cell_preview(
            _label().model_dump(mode="json"), "qr_one_line", box.w / 100, box.h / 100, L4731
        )


def test_the_inbox_picture_refuses_a_label_of_the_asn_source_app() -> None:
    """The inbox draws through the same function without a cell source: nothing of the ASN
    source may reach it (an inbox line can never carry it), and the guard says so."""
    from app.api.routes import inbox_preview

    box = content_box(L4731, 1)
    with pytest.raises(ContentTypeDataMismatchError):
        inbox_preview._draw_cell(
            _label().model_dump(mode="json"),
            ContentType.QR_ONE_LINE,
            box.w / 100,
            box.h / 100,
            L4731,
        )
