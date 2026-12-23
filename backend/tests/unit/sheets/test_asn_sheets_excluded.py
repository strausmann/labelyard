# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ASN-tagged sheets take no other label (1.9.0 P4, #151, spec 10.1, ADR 0084).

A sheet printed by the ASN job carries ``Sheet.asn``. The fillers (the Grocy and Kept filler
``choose_grocy_sheet``, the listing with its ``asn`` filter) skip such a sheet, and the place
where cells are reserved refuses it for everything but the ASN job: the check runs under the
sheet write lock, so a sheet that is tagged after it was chosen is refused as well. The ASN job
passes the internal ``allow_asn=True``; no request model can carry it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from app.models.sheet import Sheet, SheetCell
from app.page_render.transform import Deviation
from app.repositories.write_lock import write_transaction
from app.schemas.content_type import ContentType
from app.schemas.sheet_print import (
    NewSheetModel,
    PlacementInModel,
    SheetItem,
    SheetPrintRequest,
    SheetRawLabelData,
)
from app.sheets import print_service
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.errors import SheetDiscardedError, SheetNotAsnError, SheetReservedForAsnError
from app.sheets.geometry import Geometry
from app.sheets.grocy_sheet import choose_grocy_sheet
from app.sheets.planner import MarginContext
from app.sheets.reservation import (
    ItemMeta,
    NewSheetIn,
    PlacementRequest,
    reserve,
    reserve_exact,
)
from app.sheets.sheet_service import MarkedCell
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

# 2 x 5 = 10 cells: small, so "free n" is easy to set up.
G10 = Geometry("A4", 21000, 29700, 4570, 2120, 2, 5, 4850, 2120, 2150, 840, None, "rectangle")
KEY = "asn-t10"
MARGIN = MarginContext(
    deviation=Deviation(), scan_payload=lambda c: f"sheet:{c}", render_dpi=600, language=None
)


@pytest_asyncio.fixture
async def session(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(
            s, ts.TypeFields(KEY, "AT", "Acme", ["A-1"], None, None), G10, actor="t"
        )
        yield s


async def _sheet(session: AsyncSession, *, free: int, asn: bool = False) -> str:
    """A sheet with ``free`` free cells; ``asn`` tags it the way the ASN job does."""
    total = G10.cols * G10.rows
    marks = dict.fromkeys(range(1, total - free + 1), "hand")
    async with write_transaction(session):
        sheet, _t, _v = await ss.create_sheet_locked(
            session,
            type_key=KEY,
            version=None,
            id_placement="manual",
            marks=marks,
            note=None,
            actor="t",
            asn=asn,
        )
        await session.commit()
    return sheet.code


async def _tag(session: AsyncSession, code: str) -> None:
    """Tag a sheet that exists (what a later step can do between choice and reservation)."""
    sheet = (await session.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
    sheet.asn = True
    await session.commit()


def _items(n: int) -> list[ItemMeta]:
    return [ItemMeta("api", f"item {i}", f"ref-{i}") for i in range(n)]


async def _reserve(
    session: AsyncSession, placements: list[PlacementRequest], n: int, **kw: Any
) -> Any:
    return await reserve(
        session,
        placements=placements,
        items=_items(n),
        expected=None,
        hw_margins_hmm=None,
        margin=MARGIN,
        required_type_key=None,
        actor="t",
        **kw,
    )


async def _cell_count(session: AsyncSession) -> int:
    return int((await session.execute(select(func.count()).select_from(SheetCell))).scalar_one())


def _existing(code: str) -> PlacementRequest:
    return PlacementRequest(sheet_code=code, new_sheet=None)


def _new(*, asn: bool = False, count: int | None = None) -> PlacementRequest:
    return PlacementRequest(
        sheet_code=None,
        new_sheet=NewSheetIn(type_key=KEY, version=None, id_placement="manual", asn=asn),
        count=count,
    )


# ---------------------------------------------------------------------------- the flag


async def test_create_sheet_locked_sets_asn_flag(session: AsyncSession) -> None:
    plain = await _sheet(session, free=10)
    tagged = await _sheet(session, free=10, asn=True)

    rows = {
        s.code: s.asn
        for s in (await session.execute(select(Sheet).execution_options(populate_existing=True)))
        .scalars()
        .all()
    }
    assert rows == {plain: False, tagged: True}


async def test_a_sheet_made_without_the_flag_is_not_tagged(session: AsyncSession) -> None:
    sheet = await ss.create_sheet(
        session,
        type_key=KEY,
        version=None,
        id_placement="manual",
        used_cells=[MarkedCell(1)],
        note=None,
        actor="t",
    )
    assert sheet.asn is False


async def test_the_listing_filters_by_the_flag(session: AsyncSession) -> None:
    plain = await _sheet(session, free=4)
    tagged = await _sheet(session, free=4, asn=True)

    everything = await ss.list_sheets(session)
    only_plain = await ss.list_sheets(session, asn=False)
    only_tagged = await ss.list_sheets(session, asn=True)

    assert {r.sheet.code for r in everything.rows} == {plain, tagged}
    assert [r.sheet.code for r in only_plain.rows] == [plain]
    assert [r.sheet.code for r in only_tagged.rows] == [tagged]


# ---------------------------------------------------------------------------- the fillers


async def test_grocy_filler_skips_asn_sheets(session: AsyncSession) -> None:
    await _sheet(session, free=1, asn=True)  # the fullest started sheet: the rule would pick it
    roomy = await _sheet(session, free=6)

    assert await choose_grocy_sheet(session, KEY) == roomy


async def test_the_filler_opens_a_new_sheet_when_only_asn_sheets_have_room(
    session: AsyncSession,
) -> None:
    await _sheet(session, free=5, asn=True)

    assert await choose_grocy_sheet(session, KEY) is None


# ---------------------------------------------------------------------------- the reservation


async def test_reserve_refuses_an_asn_sheet_and_writes_nothing(session: AsyncSession) -> None:
    code = await _sheet(session, free=5, asn=True)
    before = await _cell_count(session)

    with pytest.raises(SheetReservedForAsnError):
        await _reserve(session, [_existing(code)], 2)

    assert await _cell_count(session) == before


async def test_a_sheet_tagged_after_it_was_chosen_is_refused_under_the_lock(
    session: AsyncSession,
) -> None:
    code = await _sheet(session, free=5)  # chosen as an ordinary sheet
    await _tag(session, code)  # ... and tagged before the cells are reserved
    before = await _cell_count(session)

    with pytest.raises(SheetReservedForAsnError):
        await _reserve(session, [_existing(code)], 2)

    assert await _cell_count(session) == before


async def test_a_refused_run_leaves_no_new_sheet_and_no_counter_step(
    session: AsyncSession,
) -> None:
    code = await _sheet(session, free=5, asn=True)
    sheets_before = int(
        (await session.execute(select(func.count()).select_from(Sheet))).scalar_one()
    )

    with pytest.raises(SheetReservedForAsnError):
        await _reserve(session, [_new(count=1), _existing(code)], 2)  # the new sheet rolls back

    sheets_after = int(
        (await session.execute(select(func.count()).select_from(Sheet))).scalar_one()
    )
    assert sheets_after == sheets_before


async def test_a_new_tagged_sheet_without_the_permission_is_refused(
    session: AsyncSession,
) -> None:
    with pytest.raises(SheetReservedForAsnError):
        await _reserve(session, [_new(asn=True)], 2)

    assert await _cell_count(session) == 0


async def test_the_asn_job_may_fill_a_tagged_sheet(session: AsyncSession) -> None:
    code = await _sheet(session, free=5, asn=True)

    (page,) = await _reserve(session, [_existing(code)], 3, allow_asn=True)

    assert page.sheet_code == code
    assert len(page.assignments) == 3


async def test_the_asn_job_never_fills_a_sheet_that_is_not_tagged(session: AsyncSession) -> None:
    code = await _sheet(session, free=5)
    before = await _cell_count(session)

    with pytest.raises(SheetNotAsnError):
        await _reserve(session, [_existing(code)], 2, allow_asn=True)

    assert await _cell_count(session) == before


async def test_the_asn_job_makes_a_tagged_new_sheet(session: AsyncSession) -> None:
    (page,) = await _reserve(session, [_new(asn=True)], 2, allow_asn=True)

    row = (
        await session.execute(select(Sheet).where(col(Sheet.code) == page.sheet_code))
    ).scalar_one()
    assert row.asn is True


async def test_the_asn_job_refuses_an_untagged_new_sheet(session: AsyncSession) -> None:
    with pytest.raises(SheetNotAsnError):
        await _reserve(session, [_new(asn=False)], 2, allow_asn=True)

    assert await _cell_count(session) == 0


# ---------------------------------------------------------------------------- the dry plan


def _request(code: str) -> SheetPrintRequest:
    item = SheetItem(
        content_type=ContentType.QR_TWO_LINES,
        data=SheetRawLabelData(title="T", primary_id="1", qr_payload="https://x.example.invalid/1"),
    )
    return SheetPrintRequest(items=[item], placements=[PlacementInModel(sheet=code)])


async def test_the_dry_plan_of_a_print_refuses_an_asn_sheet_before_any_lookup(
    session: AsyncSession,
) -> None:
    code = await _sheet(session, free=5, asn=True)

    with pytest.raises(SheetReservedForAsnError):
        await print_service._placements(session, _request(code))

    placements, _infos, _new = await print_service._placements(
        session, _request(code), allow_asn=True
    )
    assert [p.sheet.asn for p in placements] == [True]


async def test_the_dry_plan_of_the_asn_job_refuses_an_untagged_sheet(session: AsyncSession) -> None:
    code = await _sheet(session, free=5)

    with pytest.raises(SheetNotAsnError):
        await print_service._placements(session, _request(code), allow_asn=True)


async def test_the_dry_plan_of_the_asn_job_makes_its_new_sheets_tagged(
    session: AsyncSession,
) -> None:
    request = SheetPrintRequest(
        items=_request("x").items,
        placements=[PlacementInModel(new_sheet=NewSheetModel(type=KEY))],
    )

    placements, _infos, _new = await print_service._placements(session, request, allow_asn=True)

    assert [p.sheet.asn for p in placements] == [True]
    plain, _infos, _new = await print_service._placements(session, request)
    assert [p.sheet.asn for p in plain] == [False]  # without the flag: an ordinary sheet


# ---------------------------------------------------------------------------- the retry


async def _reserve_exact(session: AsyncSession, code: str, **kw: Any) -> Any:
    return await reserve_exact(
        session,
        job_id=uuid4(),
        sheet_code=code,
        cells=[(1, ItemMeta("api", "again", "ref"))],
        id_cell=None,
        hw_margins_hmm=None,
        margin=MARGIN,
        actor="t",
        **kw,
    )


async def test_a_retry_onto_an_asn_sheet_is_refused(session: AsyncSession) -> None:
    code = await _sheet(session, free=10, asn=True)

    with pytest.raises(SheetReservedForAsnError):
        await _reserve_exact(session, code)

    assert await _cell_count(session) == 0


async def test_a_retry_onto_an_asn_sheet_is_allowed_for_the_asn_job(session: AsyncSession) -> None:
    code = await _sheet(session, free=10, asn=True)

    page = await _reserve_exact(session, code, allow_asn=True)

    assert [a.cell for a in page.assignments] == [1]


async def test_a_retry_onto_an_ordinary_sheet_still_works(session: AsyncSession) -> None:
    code = await _sheet(session, free=10)

    page = await _reserve_exact(session, code)

    assert [a.cell for a in page.assignments] == [1]


# ---------------------------------------------------------------------------- the order of refusals


async def _discarded_asn_sheet(session: AsyncSession) -> str:
    code = await _sheet(session, free=5, asn=True)
    await ss.discard_sheet(session, code, actor="t")
    return code


async def test_a_discarded_asn_sheet_is_refused_as_discarded_by_the_reservation(
    session: AsyncSession,
) -> None:
    """One order on every path: a discarded sheet is ``sheet_discarded`` before it is ASN."""
    code = await _discarded_asn_sheet(session)
    before = await _cell_count(session)

    with pytest.raises(SheetDiscardedError):
        await _reserve(session, [_existing(code)], 2)

    assert await _cell_count(session) == before


async def test_a_discarded_asn_sheet_is_refused_as_discarded_by_the_dry_plan(
    session: AsyncSession,
) -> None:
    code = await _discarded_asn_sheet(session)

    with pytest.raises(SheetDiscardedError):
        await print_service._placements(session, _request(code))


async def test_a_discarded_asn_sheet_is_refused_as_discarded_by_the_retry(
    session: AsyncSession,
) -> None:
    code = await _discarded_asn_sheet(session)

    with pytest.raises(SheetDiscardedError):
        await _reserve_exact(session, code)


async def test_a_discarded_ordinary_sheet_is_refused_as_discarded_for_the_asn_job_too(
    session: AsyncSession,
) -> None:
    code = await _sheet(session, free=5)
    await ss.discard_sheet(session, code, actor="t")

    with pytest.raises(SheetDiscardedError):
        await _reserve(session, [_existing(code)], 2, allow_asn=True)
