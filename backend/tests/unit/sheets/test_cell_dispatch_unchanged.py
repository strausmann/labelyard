# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every cell that is not an ASN cell is drawn bit by bit as before the cell dispatch (1.9.0 P4,
#151, review 28a, I1).

The dispatch decides by the cell source how a cell is drawn, fit-checked and previewed. For every
other source the answer must be the generic renderer's, unchanged. The hashes below were taken on
the code **before** the dispatch existed (the preview picture of a page, the cell image of the
preview, the stored cell's picture of the sheet archive, and the PDF of the page job), for
representative cells in two geometries; this test runs the same calls after it. A change of the
generic renderer is a deliberate edit of the hashes.
"""

# ruff: noqa: E501  (the lines of hashes)
from __future__ import annotations

import hashlib
from dataclasses import asdict
from typing import Any
from uuid import uuid4

import pytest
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.services.page_jobs import PagePayload
from app.sheets import cell_label
from app.sheets.cell_render import DEFAULT_CELL_RENDERER, content_box
from app.sheets.geometry import Geometry
from app.sheets.print_service import _CellJob, _draw_page
from app.sheets.sheet_page import SheetCellPayload, SheetPageDetail, render_sheet_page

L4731 = Geometry("A4", 21000, 29700, 2540, 1000, 7, 27, 2790, 1000, 1350, 860, 150, "rectangle")
L4736 = Geometry("A4", 21000, 29700, 4570, 2120, 4, 12, 4820, 2120, 2130, 985, None, "rectangle")
GEOMETRIES = {"l4731": L4731, "l4736": L4736}

CELLS: dict[str, tuple[ContentType, LabelData]] = {
    "qr_one_line": (
        ContentType.QR_ONE_LINE,
        LabelData(source_app="manual", primary_id="ASN00107", qr_payload="ASN00107"),
    ),
    "qr_two_lines": (
        ContentType.QR_TWO_LINES,
        LabelData(
            source_app="api", primary_id="R-1", title="Item one", qr_payload="https://r.example/1"
        ),
    ),
    "qr_three_lines": (
        ContentType.QR_THREE_LINES,
        LabelData(
            source_app="api",
            primary_id="R-2",
            title="Item two",
            secondary=("Shelf 4",),
            qr_payload="https://r.example/2",
        ),
    ),
    "qr_only": (ContentType.QR_ONLY, LabelData(source_app="api", qr_payload="https://r.example/3")),
    "text_one_line": (
        ContentType.TEXT_ONE_LINE,
        LabelData(source_app="api", primary_id="Screws M4"),
    ),
    "text_two_lines": (
        ContentType.TEXT_TWO_LINES,
        LabelData(source_app="api", primary_id="Screws", title="M4 x 12"),
    ),
}

#: ``"<geometry>/<cell>/<path>" -> sha256``. Paths: ``page`` (``_draw_page``: the preview cell and
#: the page picture), ``archive`` (``render_cell_preview``), ``pdf`` (``render_sheet_page``).
GOLDEN: dict[str, str] = {
    "l4731/qr_one_line/archive": "863b9294aa12204b4838a5579a4b7e77f7f29e4b18013f295c07b3ca18f1c2d7",
    "l4731/qr_one_line/page": "5722aa46d6efb4df7030dc6609d5a9a5ee33e399c8b592709f446bc110546b0d",
    "l4731/qr_one_line/pdf": "f3f235bc9b9cbea4e107831bae24fd4d3dcac412046643340f24f619718a613d",
    "l4731/qr_only/archive": "4b3cee0e5b3702e7716a29392e396acf4a0915ae3c6e0bc98ad866b80aa72470",
    "l4731/qr_only/page": "fdb59a880ad356c1aae679f6012616f8d444212586f25f1039b74838c01cbedc",
    "l4731/qr_only/pdf": "49ca5e1f3107d3e0c19e7a1451bf5a28462e2831280b2eaf836be4f99842dc59",
    "l4731/qr_three_lines/archive": "c9ea7b72444ae4d1304230b812d88b44b565c87fcc6fe843d381ca7e6b05e975",
    "l4731/qr_three_lines/page": "40f8b88e710d76f7dc8943c39c57793307d616d29857c22ce5fe8f35f547e13d",
    "l4731/qr_three_lines/pdf": "5c571f6c11f59c5a72580886a7fc50a07e6876b187d0dee712f6e2f5fdcbe28f",
    "l4731/qr_two_lines/archive": "52b0b17031acd575950652ca5b1557ef41bc94b7fa192e15fee1fa62fdddaf9a",
    "l4731/qr_two_lines/page": "66213ebab06f21bd04cd356aed6047f7e81edcdcc1dec2e328a12fc3ac5b20ff",
    "l4731/qr_two_lines/pdf": "7930fe2e870e86326c1cf5d0b6653308fce780765f645b4180e11e60eae37002",
    "l4731/text_one_line/archive": "70e9f03fb74082520a96c92cfb0f11e3a59092ea5d9a0bc9984aa33bcd919e91",
    "l4731/text_one_line/page": "29426fe29b62127052d9beb6cd81746f3d452108b481db413940e2c7ff714d3c",
    "l4731/text_one_line/pdf": "86b61795cd43cdddc92ae760f2b4b8d5b4daca0acec68fb64feb9b71e0f67c2b",
    "l4731/text_two_lines/archive": "b57e70fa4bd22e2050690b1ca49c18ade09c055afb14402ff673eaa81c03a7a9",
    "l4731/text_two_lines/page": "9eb137da4a9071b3d3546116be18af53c83c1067b72ba439f190db4fd5cc8324",
    "l4731/text_two_lines/pdf": "d1255ed01cb5d4d669baa5d174f8dd8f7e65bca827d312fc38ffd552a0e295d8",
    "l4736/qr_one_line/archive": "14555caff5970f0a768aee586379f4ec718ea329e7e3b48fcb4a9a51ccaa6c70",
    "l4736/qr_one_line/page": "02f5aa508f9240e6afb0830d485ceb60c667f68a6d55fe6b760dcb8e97272517",
    "l4736/qr_one_line/pdf": "70df47324d9367fe6f7bde23aec10da53b64bd6a3f00841c32ea2e87c6f48a0b",
    "l4736/qr_only/archive": "c996b020e3711868aeac6843dc9890f7c40350f7d30422521bdac696bb7d2306",
    "l4736/qr_only/page": "e7a2712fef6f6ebb589173e882adeebbaf4c15fe07217f45fae7620fc4745db3",
    "l4736/qr_only/pdf": "fcc13b1720bbefd44f1a047db1720f390c3f417a3387cde72a8b22fe7d9e75d4",
    "l4736/qr_three_lines/archive": "45682aad388c34a47e2dd656d4ae23e99b87e8a949b9abab95c79cff5df096fe",
    "l4736/qr_three_lines/page": "60555b5bbf13a4dfaa132fbd3ae761de20fbe7ccfd948d912c7bd42aef5c0244",
    "l4736/qr_three_lines/pdf": "3843cd784188b9eefc06f5d4c02cfbd0b4810b39a8c7ffb177e49850494ef9d2",
    "l4736/qr_two_lines/archive": "6863f7cbf149c3c26d6d05e7bc0e600ea55e101dff52a4ab4458df552d17317e",
    "l4736/qr_two_lines/page": "ee0aaf32b0f1d468da6306d33b0a618a0c81e8365f2cb63f010f5c6eaf5a29e1",
    "l4736/qr_two_lines/pdf": "6e0602235fd1a43bb03234f65223ad697ce4dde32ef0a902659a6078c3755720",
    "l4736/text_one_line/archive": "a8529c4f19712e02475864d93b5d95e7af84e0de6c00247f76de5840570e1bde",
    "l4736/text_one_line/page": "8d685386a1dde076abcdd09ae8d6ba17ee4754e4bfaf08902ad60b23244374cb",
    "l4736/text_one_line/pdf": "471365f01e0f0933e52d8a3154c663389a8efca8eaf0568e21b25c6537a7252a",
    "l4736/text_two_lines/archive": "1b5be0db0c6ff46fb8757251897929b3b2bf0e7936165e39840050fb18f7fc50",
    "l4736/text_two_lines/page": "c72b9f13f5a01f0ecd086e8a6154028efe16b704b40df939e0502137fe693b02",
    "l4736/text_two_lines/pdf": "0453f958387e9cb3f3ce852ddc1201ff9a363c3602fd58eea405d339e763d68e",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _observed() -> dict[str, str]:
    seen: dict[str, str] = {}
    for gname, geometry in GEOMETRIES.items():
        for cname, (content_type, data) in CELLS.items():
            key = f"{gname}/{cname}"
            drawn = _draw_page(
                DEFAULT_CELL_RENDERER,
                geometry,
                [_CellJob(2, content_type, data, 0)],
                None,
                None,
                300,
            )
            image = drawn.images[0][1].image
            seen[f"{key}/page"] = _sha(
                repr((image.size, image.mode)).encode() + image.tobytes() + drawn.png
            )
            box = content_box(geometry, 2)
            seen[f"{key}/archive"] = _sha(
                cell_label.render_cell_preview(
                    data.model_dump(mode="json"),
                    content_type.value,
                    box.w / 100,
                    box.h / 100,
                    geometry,
                )
            )
            detail = SheetPageDetail(
                sheet_id=uuid4(),
                sheet_code="L4731-0001",
                type_key="l4731rev",
                type_version_id=uuid4(),
                geometry=asdict(geometry),
                allow_qr=True,
                cells=[
                    SheetCellPayload(
                        cell=2,
                        content_type=content_type,
                        label_data=data.model_dump(mode="json"),
                        mapped=False,
                    )
                ],
                job_summary={"sheet_code": "L4731-0001", "cell_count": 1},
            )
            payload = PagePayload(
                kind="sheet_page",
                media="A4",
                tray="auto",
                render_dpi=300,
                job_name="Sheet",
                calibration=None,
                detail=detail.model_dump(mode="json"),
            )
            seen[f"{key}/pdf"] = _sha(render_sheet_page(payload, compress=False))
    return seen


@pytest.mark.parametrize("path", ["page", "archive", "pdf"])
def test_every_other_source_is_drawn_bit_by_bit_as_before_the_dispatch(path: str) -> None:
    observed: dict[str, Any] = {k: v for k, v in _observed().items() if k.endswith(f"/{path}")}
    assert observed == {k: v for k, v in GOLDEN.items() if k.endswith(f"/{path}")}
