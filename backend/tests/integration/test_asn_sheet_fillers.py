# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Grocy and Kept fillers leave ASN-tagged sheets alone (1.9.0 P4, #151, ADR 0084).

The real app and lifespan with the page printer in front of the fake IPP printer (the Grocy sheet
rig). A Grocy label comes in through its webhook, a Kept delivery through the same filler with
``source="kept"`` (``GrocySheetLabels.accept``, what the Kept webhook and the inbox call). The
rule picks the fullest started sheet of the type, so an ASN sheet that is nearly full is exactly
the one that would be chosen without the filter.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.models.printer import Printer
from app.printer_backends.mock_backend import MockPrinterBackend
from app.schemas.content_type import ContentType
from app.schemas.print_request import RawLabelData
from app.sheets.grocy_sheet import GrocySheetLabels

from tests.integration.api.test_asn_sheets import _asn_sheet, _tag
from tests.integration.api.test_sheet_print_api import _sheet
from tests.integration.api.test_sheet_types_api import _factory
from tests.integration.test_grocy_sheet_label import (  # noqa: F401  (autouse fixtures)
    TYPE,
    _cells,
    _ends,
    _grocy_cells,
    _page_polls_at_once,
    _seed_base,
    _settled,
    _sheet_codes,
    _tape_backend,
    _until,
    _used,
    running,
)

pytestmark = pytest.mark.asyncio


async def _kept_label(rig: Any, *, short_code: str = "K7D2QX") -> str:
    """One Kept delivery for a page printer: what the Kept webhook hands to the sheet filler."""
    async with _factory()() as s:
        printer = await s.get(Printer, rig.page_id)
    assert printer is not None
    job_id = await rig.app.state.grocy_sheet_labels.accept(
        printer,
        sheet_type=TYPE,
        raw=RawLabelData(
            title="Box",
            primary_id=short_code,
            qr_payload=f"https://kept.example.invalid/l/{short_code}",
        ),
        content_type=ContentType.QR_TWO_LINES,
        ref=short_code,
        api_key_id=None,
        source_ip=None,
        source="kept",
    )
    return str(job_id)


async def _kept_cells() -> list[tuple[str, int, str]]:
    return [(code, c.cell_no, c.state) for code, c in await _cells() if c.source == "kept"]


async def test_grocy_label_skips_an_asn_sheet_and_takes_another(
    _tape_backend: MockPrinterBackend,  # noqa: F811
) -> None:
    seeded = await _seed_base()
    asn = await _asn_sheet(used=40)  # 8 free: the fullest started sheet
    plain = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(1))

    assert await _grocy_cells() == [(plain, 6, "used")]
    assert asn in await _sheet_codes()


async def test_grocy_label_opens_a_new_sheet_when_only_asn_sheets_have_room(
    _tape_backend: MockPrinterBackend,  # noqa: F811
) -> None:
    seeded = await _seed_base()
    asn = await _asn_sheet(used=10)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(1))

    (new,) = [c for c in await _sheet_codes() if c != asn]
    assert await _grocy_cells() == [(new, 1, "used")]


async def test_kept_delivery_filler_skips_asn_sheets(
    _tape_backend: MockPrinterBackend,  # noqa: F811
) -> None:
    seeded = await _seed_base()
    asn = await _asn_sheet(used=40)
    plain = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        job_id = await _kept_label(rig)
        await _ends(job_id, "done")

        async def settled() -> bool:
            return await _kept_cells() == [(plain, 6, "used")]

        await _until(settled)

    assert asn in await _sheet_codes()
    assert all(code != asn for code, _n, _s in await _kept_cells())


async def test_a_sheet_tagged_between_the_choice_and_the_reservation_is_not_printed_on(
    _tape_backend: MockPrinterBackend,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = await _seed_base()
    chosen = await _sheet(used=40)  # the filler picks it ...

    async def tag_after_choice(_self: GrocySheetLabels, code: str | None) -> None:
        if code == chosen:
            await _tag(code)  # ... and the ASN job tags it before the cells are reserved

    monkeypatch.setattr(GrocySheetLabels, "_after_choice", tag_after_choice)
    async with running(_tape_backend, seeded=seeded) as rig:
        resp = await rig.post()
        assert resp.status_code == 202, resp.text
        await _ends(resp.json()["job_id"], "done")
        await _until(lambda: _settled(1))

    (cell,) = await _grocy_cells()
    assert cell[0] != chosen  # the label went to a new sheet, not onto the tagged one
    assert cell[1:] == (1, "used")
    assert not await _used(chosen, 41)
