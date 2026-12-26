# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The picture of a stored ASN cell in the sheet archive (1.9.0 P4, #151, review 28a, I1, G2).

``GET /api/v1/sheets/{code}/cells/{n}/preview.png`` draws the stored label of a cell. A cell with
the source ``paperless-asn`` is drawn by the ASN design in the whole label (not the generic QR
path, which would draw it below the module floor, in the content box), and its picture scans.
"""

from __future__ import annotations

import io

import pytest
import zxingcpp
from app.sheets import cell_label
from app.sheets.cell_render import box_px
from PIL import Image

from tests.integration.api.test_cell_labels import _row
from tests.integration.api.test_sheet_print_api import G48, _sheet, running

pytestmark = pytest.mark.asyncio


async def test_the_archive_picture_of_a_stored_asn_cell_is_the_whole_label_and_scans() -> None:
    record = cell_label.cell_label_record(
        source="paperless-asn",
        purpose="ASN-GEM-20107",
        ref="20107",
        content_type="qr_one_line",
        label_data={
            "source_app": "paperless-asn",
            "title": "ASN-GEM-",
            "primary_id": "ASN-GEM-20107",
            "qr_payload": "ASN-GEM-20107",
        },
        allow_qr=True,
    )
    async with running() as rig:
        code = await _sheet()
        await _row(
            code, 7, source="paperless-asn", purpose="ASN-GEM-20107", ref="20107", label=record
        )

        r = await rig.client.get(f"/api/v1/sheets/{code}/cells/7/preview.png", headers=rig.reader)

    assert r.status_code == 200, r.text
    image = Image.open(io.BytesIO(r.content))
    # the whole label of the sheet, not its content box (the label less 1.0 mm and the radius)
    assert image.size == box_px(G48.label_w / 100, G48.label_h / 100, cell_label.PREVIEW_DPI)
    read = zxingcpp.read_barcodes(
        image.convert("L"), formats=zxingcpp.barcode_formats_from_str("QRCode")
    )
    assert [b.text for b in read] == ["ASN-GEM-20107"]
