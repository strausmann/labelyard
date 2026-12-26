# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN preview and job over HTTP (1.9.0 P4, #151, Task 28b1, spec 10.1, 10.2, 10.5; ADR 0082).

``POST /api/v1/asn/preview`` names the numbers a job would take; ``POST /api/v1/asn/jobs`` prints
exactly the list the person saw, after it has checked that list against Paperless (outside every
lock) and against the hub's own records (under the write lock, inside the transaction that
reserves the cells). The real app, queue and fake IPP printer of the sheet print tests; Paperless
is a fake that holds a set of numbers. Every host, token, number and code is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Iterator
from typing import Any
from uuid import UUID

import app.asn.service as service
import app.integrations.paperless.client as client_module
import httpx
import pytest
import respx
from app.integrations.paperless.client import TooManyRangesError
from app.models.sheet import Sheet, SheetCell
from app.sheets import print_service
from sqlalchemy import select
from sqlmodel import col

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_job_support import (
    JOBS,
    KEY,
    L4731,
    NO_QR,
    JobArchive,
    JobRig,
    code_of,
    job_rig,
)
from tests.integration.api.asn_support import (
    CANARY,
    HOST_B,
    HOST_C,
    Archive,
    make_connection,
    make_series,
    reservation_of,
    seed_reservation,
    serve,
    states_of,
)
from tests.integration.api.test_asn_sheets import _asn_sheet
from tests.integration.api.test_page_job_retry import REJECTED, _until_job
from tests.integration.api.test_sheet_cap import _caps
from tests.integration.api.test_sheet_print_api import _body, _cells, _used
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


async def _sheet_id(code: str) -> str:
    async with _factory()() as s:
        row = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
        return str(row.id)


async def _sheets() -> list[Sheet]:
    async with _factory()() as s:
        return list((await s.execute(select(Sheet))).scalars())


async def _asn_cells() -> list[SheetCell]:
    return [c for c in await _cells() if c.source == "paperless-asn"]


async def _mark_by_hand(code: str, cell_numbers: Iterable[int]) -> None:
    """Mark cells of a sheet by hand, as a person does on the sheet page (a copy of a used cell)."""
    async with _factory()() as s:
        sheet = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
        template = (
            (await s.execute(select(SheetCell).where(col(SheetCell.sheet_id) == sheet.id)))
            .scalars()
            .first()
        )
        assert template is not None
        for number in cell_numbers:
            s.add(
                SheetCell(
                    sheet_id=sheet.id,
                    cell_no=number,
                    state=template.state,
                    source=template.source,
                    marked_by_hand=True,
                )
            )
        await s.commit()


class _Meet:
    """The Paperless answers of every request wait until ``parties`` requests have asked: all of
    them then meet at the lock. Later calls pass at once (the loser's fresh preview)."""

    def __init__(self, parties: int) -> None:
        self.parties = parties
        self.arrived = 0
        self.met = asyncio.Event()

    async def __call__(self, _request: httpx.Request) -> None:
        self.arrived += 1
        if self.arrived >= self.parties:
            self.met.set()
        await asyncio.wait_for(self.met.wait(), 60)


async def _until_states(want: dict[int, str]) -> None:
    async with asyncio.timeout(15):
        while await states_of("archive") != want:
            await asyncio.sleep(0.02)


def _asn_requests(archive: Archive) -> list[httpx.Request]:
    """The requests that an ASN preview or job makes (the connection's own probe makes others)."""
    return [
        r
        for r in archive.requests
        if r.url.path in {"/api/config/", "/api/documents/next_asn/"}
        or "archive_serial_number" in str(r.url.query)
    ]


def _detail(response: httpx.Response) -> dict[str, Any]:
    out: dict[str, Any] = response.json()["detail"]
    assert set(out) == {"error_code", "error_message", "error_detail"}, out
    return out


# ---------------------------------------------------------------------------- behaviour
async def test_use_up_sheet_with_40_free_cells_prints_40_consecutive_free_numbers_and_marks_full(
    router: Any,
) -> None:
    async with job_rig(router, range_to=29999) as env:
        code = await _asn_sheet(used=8)  # 48 cells: 40 are free
        sheet = await _sheet_id(code)

        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        assert previewed == list(range(20001, 20041))
        response = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert response.status_code == 202, response.text
        out = response.json()
        assert out["numbers"] == previewed
        (page,) = out["pages"]
        assert page["sheet_code"] == code and len(page["cells"]) == 40
        await env.rig.until_sheet(code, _used(*range(9, 49)))  # every cell is used: full
        await _until_states(dict.fromkeys(previewed, "printed"))


async def test_new_sheet_partly_50_prints_50_labels_and_the_id_cell_leaving_138_free_l4731rev(
    router: Any,
) -> None:
    async with job_rig(router, range_to=29999) as env:
        previewed = await env.preview_numbers(sheet_type=L4731, count=50)
        assert previewed == list(range(20001, 20051))

        response = await env.job(previewed, sheet_type=L4731, count=50)

        assert response.status_code == 202, response.text
        (page,) = response.json()["pages"]
        assert len(page["cells"]) == 50 and page["id_cell"] is not None
        rows = await _cells()
        assert len(rows) == 51  # the 50 labels and the ID cell: 189 - 51 = 138 cells stay free
        assert sorted(c.cell_no for c in await _asn_cells()) == sorted(page["cells"])


async def test_new_sheet_complete_prints_188_labels_and_the_id_cell(router: Any) -> None:
    async with job_rig(router, range_to=29999) as env:
        previewed = await env.preview_numbers(sheet_type=L4731, count=None, complete=True)
        assert previewed == list(range(20001, 20001 + 188))

        response = await env.job(previewed, sheet_type=L4731, count=None, complete=True)

        assert response.status_code == 202, response.text
        (page,) = response.json()["pages"]
        assert len(page["cells"]) == 188 and page["id_cell"] is not None
        assert len(await _cells()) == 189  # the sheet is full


async def test_asn_job_may_target_an_asn_sheet_while_every_other_route_is_refused(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        code = await _asn_sheet(used=40)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)

        other = await env.rig.print(_body(code, 2))
        assert other.status_code == 409 and _detail(other)["error_code"] == "sheet_reserved_for_asn"
        ours = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert ours.status_code == 202, ours.text


async def test_cells_carry_source_paperless_asn_and_the_number(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        assert (await env.job(previewed)).status_code == 202

        rows = sorted(await _asn_cells(), key=lambda c: c.cell_no)
        assert [c.ref for c in rows] == [str(n) for n in previewed]
        assert [c.purpose for c in rows] == [f"ASN-GEM-{n}" for n in previewed]
        assert all(c.source == "paperless-asn" for c in rows)
        assert rows[0].label is not None
        assert (
            rows[0].label["label_data"]["qr_payload"] == "ASN-GEM-20001"
        )  # prefix, marker, padded


async def test_new_sheet_is_created_with_asn_flag_and_its_id_cell(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        response = await env.job(previewed)
        assert response.status_code == 202, response.text

        (sheet,) = await _sheets()
        assert sheet.asn is True and sheet.id_placement == "cell"
        (page,) = response.json()["pages"]
        assert page["id_cell"] is not None
        assert any(c.source == "hub" and c.cell_no == page["id_cell"] for c in await _cells())


async def test_an_asn_sheet_counts_for_the_key_and_a_refusal_takes_no_number(router: Any) -> None:
    """#473: the share of one key holds on the ASN path too; the refused job reserves nothing."""
    async with job_rig(router) as env:
        await _caps(env.rig, hub=2)  # share: 1
        first = await env.preview_numbers(count=3)
        assert (await env.job(first)).status_code == 202
        await _until_states(dict.fromkeys(first, "printed"))

        second = await env.preview_numbers(count=3)
        refused = await env.job(second)

        assert refused.status_code == 409, refused.text
        assert code_of(refused) == "sheet_key_limit_reached"
        assert len(await _sheets()) == 1
        assert await env.preview_numbers(count=3) == second


async def test_the_page_carries_the_connection_and_the_series_for_its_retry(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        response = await env.job(previewed)
        (page,) = response.json()["pages"]

        detail = (await env.rig.job_payload(page["job_id"]))["detail"]

        assert detail["asn"] == {"connection": "archive", "series": env.series_id}


async def test_the_job_refuses_a_printer_that_is_no_page_printer(router: Any) -> None:
    from tests.integration.api.test_sheet_print_api import _printer

    async with job_rig(router) as env:
        tape = await _printer("tape-1", backend="brother_ql")
        previewed = await env.preview_numbers(count=3)

        response = await env.job(previewed, printer_id=str(tape))

        assert response.status_code == 409, response.text
        assert _detail(response)["error_code"] == "media_kind_mismatch"
        assert await _cells() == [] and await states_of("archive") == {}


@pytest.mark.parametrize("route", ["preview", "job"])
async def test_sheet_types_without_allow_qr_are_refused(router: Any, route: str) -> None:
    async with job_rig(router) as env:
        previewed = [20001, 20002, 20003]
        if route == "preview":
            response = await env.preview(sheet_type=NO_QR)
        else:
            response = await env.job(previewed, sheet_type=NO_QR)

        assert response.status_code == 422, response.text
        detail = _detail(response)
        assert detail["error_code"] == "content_type_data_mismatch"
        assert detail["error_detail"] == {"item_index": 0, "missing_fields": ["qr_payload"]}
        assert await _cells() == [] and await states_of("archive") == {}


async def test_use_up_of_an_unusable_sheet_is_asn_sheet_not_usable_before_any_reservation(
    router: Any,
) -> None:
    from tests.integration.api.test_sheet_print_api import _sheet

    async with job_rig(router) as env:
        untagged = await _sheet_id(await _sheet(used=4))
        discarded_code = await _asn_sheet(used=4)
        async with _factory()() as s:
            row = (
                await s.execute(select(Sheet).where(col(Sheet.code) == discarded_code))
            ).scalar_one()
            row.state = "discarded"
            await s.commit()
        foreign = await _sheet_id(await _asn_sheet(used=4))

        cases = [
            (untagged, KEY),
            (await _sheet_id(discarded_code), KEY),
            (foreign, L4731),  # the sheet's type is not the one chosen
            (str(UUID(int=7)), KEY),  # no such sheet
        ]
        for sheet_id, sheet_type in cases:
            response = await env.preview(
                mode="use_up", sheet_id=sheet_id, sheet_type=sheet_type, count=None
            )
            assert response.status_code == 409, response.text
            assert _detail(response)["error_code"] == "asn_sheet_not_usable"
            job = await env.job(
                [20001], mode="use_up", sheet_id=sheet_id, sheet_type=sheet_type, count=None
            )
            assert job.status_code == 409 and _detail(job)["error_code"] == "asn_sheet_not_usable"
        assert await states_of("archive") == {}
        assert await _asn_cells() == []


async def test_a_count_above_the_room_of_the_sheet_names_the_room_and_reads_nothing(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        for response in (
            await env.preview(count=49),  # a 48 cell sheet takes 47 with its ID cell
            await env.job([20001], count=49),
        ):
            assert response.status_code == 422, response.text
            detail = _detail(response)
            assert detail["error_code"] == "asn_count_above_room"
            assert detail["error_detail"] == {"field": "count", "room": 47}
        assert _asn_requests(env.archive) == []


async def test_the_request_shape_new_needs_a_count_or_complete_and_use_up_a_sheet(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        sheet = str(UUID(int=7))
        for over in (
            {"count": None, "complete": False},  # new without either
            {"count": 3, "complete": True},  # new with both
            {"mode": "use_up", "sheet_id": None, "count": None},  # use up without a sheet
            {"mode": "use_up", "sheet_id": sheet, "count": 3},  # use up with a count
            {"mode": "new", "sheet_id": sheet},  # new with a sheet
        ):
            response = await env.preview(**over)
            assert response.status_code == 422, (over, response.text)
        assert _asn_requests(env.archive) == []


# ---------------------------------------------------------------------------- numbers
async def test_preview_returns_typed_runs_count_and_open_tail(router: Any) -> None:
    taken = set(range(1, 107)) | set(range(108, 112)) | set(range(113, 118)) | set(range(122, 461))
    async with job_rig(router, numbers=taken, range_from=1, range_to=999, marker="") as env:
        response = await env.preview(count=10)

        assert response.status_code == 200, response.text
        out = response.json()
        assert out["numbers"] == [107, 112, 118, 119, 120, 121, 461, 462, 463, 464]
        assert out["count"] == 10
        assert out["free"]["runs"] == [
            {"first": 107, "last": 107},
            {"first": 112, "last": 112},
            {"first": 118, "last": 121},
        ]
        assert out["free"]["open_from"] == 461
        assert (out["head"], out["padding"], out["ends_at"]) == ("ASN", 5, 464)
        # typed fields only: the one text in the answer is the head, a label's start
        assert {k for k, v in out.items() if isinstance(v, str)} == {"head"}


async def test_continue_reads_only_the_highest_row_and_works_over_the_100000_cap(
    router: Any,
) -> None:
    async with job_rig(
        router, numbers=set(range(1, 150_001)), range_from=1, range_to=1_000_000, marker=""
    ) as env:
        response = await env.preview(number_mode="continue", count=3)

        assert response.status_code == 200, response.text
        assert response.json()["numbers"] == [150001, 150002, 150003]
        lists = env.archive.list_params()
        asn_lists = [p for p in lists if "archive_serial_number__isnull" in p]
        assert asn_lists and all(p["page_size"] == "2" for p in asn_lists)  # one descending row
        assert all(p["ordering"] == "-archive_serial_number" for p in asn_lists)


async def test_fill_gaps_over_the_cap_fails_with_too_many_documents_before_any_reservation(
    router: Any,
) -> None:
    async with job_rig(
        router, numbers=set(range(1, 150_001)), range_from=1, range_to=1_000_000, marker=""
    ) as env:
        preview = await env.preview(count=3)
        assert preview.status_code == 422 and code_of(preview) == "asn_too_many_documents"
        # a list too wide to check one by one is read as the whole range: the cap answers the same
        wide = [150_001 + 2_000 * i for i in range(17)]
        job = await env.job(wide, count=17)
        assert job.status_code == 422 and code_of(job) == "asn_too_many_documents"
        assert await _cells() == [] and await states_of("archive") == {}


async def test_the_fill_gaps_preview_reads_only_the_series_range(router: Any) -> None:
    async with job_rig(router, numbers={5, 20002, 99999}) as env:
        response = await env.preview(count=3)

        assert response.status_code == 200 and response.json()["numbers"] == [20001, 20003, 20004]
        assert set(env.archive.ranges()) == {("20001", "20100")}


async def test_job_takes_numbers_only_inside_the_series_range(router: Any) -> None:
    async with job_rig(router, numbers={5, 20000, 20101}) as env:
        previewed = await env.preview_numbers(count=3)
        assert previewed == [20001, 20002, 20003]
        for outside in ([20000, 20001, 20002], [20099, 20100, 20101]):
            response = await env.job(outside, count=3)
            assert response.status_code == 422 and code_of(response) == "asn_previewed_invalid"
        assert (await env.job(previewed, count=3)).status_code == 202
        assert set(env.archive.ranges()) <= {("20001", "20100"), ("20001", "20003")}


async def test_two_series_on_one_connection_do_not_share_a_number(router: Any) -> None:
    async with job_rig(router) as env:
        other = await env.new_series(name="Other", marker="ZZ", range_from=20201, range_to=20300)
        first = await env.preview_numbers(count=3)
        second = await env.preview_numbers(count=3, series=other)
        assert (first, second) == ([20001, 20002, 20003], [20201, 20202, 20203])

        assert (await env.job(first)).status_code == 202
        assert (await env.job(second, series=other)).status_code == 202
        # a number of the other series' range is not the first series' to take
        cross = await env.job([20201, 20202, 20203], series=env.series_id)
        assert cross.status_code == 422 and code_of(cross) == "asn_previewed_invalid"
        assert set(await states_of("archive")) == set(first) | set(second)


async def test_same_integer_in_two_connections_is_reserved_independently(router: Any) -> None:
    async with job_rig(router) as env:
        other_archive = JobArchive()
        serve(router, HOST_C, other_archive)
        await make_connection(env.rig, env.admin, "other", HOST_C)  # type: ignore[arg-type]
        other = await make_series(
            env.rig,  # type: ignore[arg-type]
            env.admin,
            "other",
            marker="GEM",
            range_from=20001,
            range_to=20100,
        )

        first = await env.job(await env.preview_numbers(count=3), count=3)
        second_body = {"connection": "other", "series": other["id"]}
        numbers = await env.preview_numbers(count=3, **second_body)
        second = await env.job(numbers, count=3, **second_body)

        assert first.status_code == 202 and second.status_code == 202, second.text
        assert (
            set(await states_of("archive"))
            == set(await states_of("other"))
            == {20001, 20002, 20003}
        )


# ---------------------------------------------------------------------------- previewed, stale
@pytest.mark.parametrize(
    "bad",
    [
        None,
        "20001",
        [],
        ["20001"],
        [20001.5],
        [True],
        [0],
        [20000],
        [30000],
        [4294967296],
        [20001, 20001, 20003],
        list(range(20001, 20001 + 1001)),
    ],
)
async def test_previewed_is_validated_before_any_paperless_request(router: Any, bad: Any) -> None:
    async with job_rig(router, range_to=29999) as env:
        response = await env.client.post(
            JOBS, json={**env.body(count=3), "previewed": bad}, headers=env.rig.key
        )

        assert response.status_code == 422, response.text
        assert code_of(response) == "asn_previewed_invalid"
        assert _asn_requests(env.archive) == []  # not one request to Paperless
        assert await _cells() == [] and await states_of("archive") == {}


async def test_job_with_stale_previewed_numbers_is_409_asn_preview_stale_with_a_fresh_preview(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.numbers.add(20002)  # a document got the number since the preview

        response = await env.job(previewed)

        assert response.status_code == 409, response.text
        detail = _detail(response)
        assert detail["error_code"] == "asn_preview_stale"
        fresh = detail["error_detail"]["preview"]
        assert fresh["numbers"] == [
            20001,
            20003,
            20004,
        ]  # made after the check, never a renumbering
        assert await _cells() == [] and await _sheets() == [] and await states_of("archive") == {}


async def test_job_with_matching_previewed_numbers_proceeds(router: Any) -> None:
    async with job_rig(router, numbers={20002}) as env:
        previewed = await env.preview_numbers(count=3)
        assert previewed == [20001, 20003, 20004]

        response = await env.job(previewed)

        assert response.status_code == 202, response.text
        assert set(await states_of("archive")) == set(previewed)


async def test_a_previewed_number_held_by_another_job_is_409_asn_preview_stale(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        await seed_reservation("archive", env.series_id, previewed[1], "printed")

        response = await env.job(previewed)

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert await _cells() == [] and await _sheets() == []
        assert await states_of("archive") == {previewed[1]: "printed"}  # untouched


async def test_a_previewed_list_whose_count_differs_from_the_cells_is_409_asn_preview_stale(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)

        shorter = await env.job(previewed[:2], count=3)

        assert shorter.status_code == 409 and code_of(shorter) == "asn_preview_stale"
        assert await _cells() == [] and await states_of("archive") == {}


async def test_use_up_is_stale_when_the_sheet_gained_a_free_cell_since_the_preview(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        async with _factory()() as s:  # a person un-marked a cell by hand meanwhile
            cell = (
                await s.execute(select(SheetCell).where(col(SheetCell.cell_no) == 8))
            ).scalar_one()
            await s.delete(cell)
            await s.commit()

        response = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert await states_of("archive") == {}


async def test_a_cell_marked_by_hand_since_the_preview_is_stale_with_a_fresh_list_not_invalid(
    router: Any,
) -> None:
    """M1 of the review of 28b1: a list longer than the room is not a forged list, it is the list
    of a sheet that changed; the person gets the new list, not "the list is not valid"."""
    async with job_rig(router) as env:
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        assert len(previewed) == 40
        await _mark_by_hand(code, [9])

        response = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert response.status_code == 409, response.text
        assert code_of(response) == "asn_preview_stale"
        assert _detail(response)["error_detail"]["preview"]["numbers"] == previewed[:39]
        assert await states_of("archive") == {}


async def test_a_list_longer_than_the_cells_to_fill_is_stale_with_a_fresh_list(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)

        response = await env.job([*previewed, 20004], count=3)

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert _detail(response)["error_detail"]["preview"]["numbers"] == previewed
        assert await _cells() == [] and await states_of("archive") == {}


async def test_a_sheet_that_got_full_since_the_preview_says_so_and_names_no_probe_number(
    router: Any,
) -> None:
    """M2: the planner is asked for 500 items to learn the room; its refusal carried that probe
    ("needed 500"). A full sheet is its own answer, in the preview and in the job."""
    async with job_rig(router) as env:
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        await _mark_by_hand(code, range(9, 49))  # every cell is taken now

        for response in (
            await env.preview(mode="use_up", sheet_id=sheet, count=None),
            await env.job(previewed, mode="use_up", sheet_id=sheet, count=None),
        ):
            assert response.status_code == 409, response.text
            assert code_of(response) == "asn_sheet_full"
            for probe in ("shortfall", "needed", "free_cells", "500"):
                assert probe not in response.text
        assert await states_of("archive") == {}


async def test_a_started_sheet_deleted_while_the_job_runs_is_not_usable_not_a_404(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N5: the sheet is there at the check and gone at the plan under the lock (the undo of
    another request deleted it): the person is told it cannot take labels, the answer of the
    job's own table, never the sheet machinery's ``sheet_not_found``. Nothing is reserved."""
    from app.repositories import sheets as sheets_repo
    from app.repositories.write_lock import write_transaction

    async with job_rig(router) as env:
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        real = service.require_prefix_confirmed

        async def check_then_delete(*args: Any, **kwargs: Any) -> Any:
            confirmed = await real(*args, **kwargs)
            async with _factory()() as session, write_transaction(session):
                await sheets_repo.delete_sheets(session, [UUID(str(sheet))])
                await session.commit()
            return confirmed

        monkeypatch.setattr(service, "require_prefix_confirmed", check_then_delete)

        response = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert response.status_code == 409, response.text
        assert code_of(response) == "asn_sheet_not_usable"
        assert await states_of("archive") == {}


@pytest.mark.parametrize("complete", [False, True], ids=["with_a_count", "whole_sheet"])
async def test_a_new_sheet_without_room_is_its_own_answer_and_names_no_probe_number(
    router: Any, monkeypatch: pytest.MonkeyPatch, complete: bool
) -> None:
    """M9: a sheet type that has no cell for a label (all taken by its own code) makes the planner
    refuse with its probe ("needed 500") in ``new`` mode too: the preview and the job answer
    ``asn_count_above_room`` with ``room`` 0, never the probe. Counter-test: take the mapping out
    of ``_target`` and the planner's ``insufficient_cells`` reaches the person."""
    from app.sheets.errors import InsufficientCellsError

    async with job_rig(router) as env:

        async def no_room(*_a: Any, **_k: Any) -> Any:
            raise InsufficientCellsError([], 500, 500)

        monkeypatch.setattr(print_service, "sheet_room", no_room)
        kwargs: dict[str, Any] = {"complete": True, "count": None} if complete else {}

        for response in (
            await env.preview(**kwargs),
            await env.job([20001], **kwargs),
        ):
            assert response.status_code == 422, response.text
            assert code_of(response) == "asn_count_above_room"
            assert _detail(response)["error_detail"]["room"] == 0
            for probe in ("shortfall", "needed", "free_cells", "insufficient_cells", "500"):
                assert probe not in response.text
        assert await states_of("archive") == {}


async def test_the_second_of_two_identical_use_up_requests_is_a_full_sheet_not_a_fault(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)

        first = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)
        second = await env.job(previewed, mode="use_up", sheet_id=sheet, count=None)

        assert first.status_code == 202, first.text
        assert second.status_code == 409 and code_of(second) == "asn_sheet_full"


async def test_two_identical_use_up_requests_at_once_one_prints_and_the_other_hears_it_is_full(
    router: Any,
) -> None:
    """M3: the second request passes every early check, then the plan under the lock fails
    (``insufficient_cells``, with the planner's probe numbers) before the callback runs. It must
    be answered like the sequential second request."""
    async with job_rig(router) as env:
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        previewed = await env.preview_numbers(mode="use_up", sheet_id=sheet, count=None)
        env.archive.on_list = _Meet(2)

        answers = await asyncio.gather(
            *(env.job(previewed, mode="use_up", sheet_id=sheet, count=None) for _ in range(2))
        )

        assert sorted(a.status_code for a in answers) == [202, 409], [a.text for a in answers]
        loser = next(a for a in answers if a.status_code == 409)
        assert code_of(loser) == "asn_sheet_full"
        for probe in ("shortfall", "needed", "free_cells", "insufficient_cells"):
            assert probe not in loser.text
        assert set(await states_of("archive")) == set(previewed)  # the winner's numbers only


async def test_two_identical_new_requests_at_once_the_loser_gets_a_fresh_preview(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.on_list = _Meet(2)

        answers = await asyncio.gather(*(env.job(previewed) for _ in range(2)))

        assert sorted(a.status_code for a in answers) == [202, 409], [a.text for a in answers]
        loser = next(a for a in answers if a.status_code == 409)
        assert code_of(loser) == "asn_preview_stale"
        assert _detail(loser)["error_detail"]["preview"]["numbers"] == [20004, 20005, 20006]


async def test_a_list_known_to_be_stale_never_reaches_the_sheet_print(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M6: Paperless already says a previewed number is taken, so the planner, the calibration
    snapshot, the new sheet and its counter step are not run to be rolled back."""
    calls: list[int] = []
    real = print_service.print_sheets

    async def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(print_service, "print_sheets", spy)
    async with job_rig(router, numbers={20005}) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.numbers.add(previewed[1])
        taken = await env.job(previewed)

        above = await env.preview_numbers(number_mode="continue", count=3)
        env.archive.numbers.add(above[-1] + 40)
        passed = await env.job(above, number_mode="continue")

        for response in (taken, passed):
            assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert calls == []
        assert await _cells() == [] and await _sheets() == []


async def test_a_continue_list_that_is_not_consecutive_is_stale_before_the_sheet_print(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = print_service.print_sheets

    async def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(print_service, "print_sheets", spy)
    async with job_rig(router, numbers={20005}) as env:
        response = await env.job([20006, 20008, 20009], number_mode="continue")

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert calls == []


async def test_a_forged_list_costs_no_planner_run(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N3: the shape of the list is checked before the sheet is planned."""
    planned: list[int] = []
    real = print_service.sheet_room

    async def spy(*args: Any, **kwargs: Any) -> Any:
        planned.append(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(print_service, "sheet_room", spy)
    async with job_rig(router) as env:
        response = await env.job(["20001"], count=3)

        assert response.status_code == 422 and code_of(response) == "asn_previewed_invalid"
        assert planned == []


async def test_continue_is_stale_when_a_higher_number_was_assigned_since_the_preview(
    router: Any,
) -> None:
    async with job_rig(router, numbers={20005}) as env:
        previewed = await env.preview_numbers(number_mode="continue", count=3)
        assert previewed == [20006, 20007, 20008]
        env.archive.numbers.add(20050)

        response = await env.job(previewed, number_mode="continue")

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert await _cells() == [] and await states_of("archive") == {}


async def test_continue_is_stale_when_the_hub_holds_a_higher_number_since_the_preview(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(number_mode="continue", count=3)
        await seed_reservation("archive", env.series_id, 20060, "lost")

        response = await env.job(previewed, number_mode="continue")

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"


async def test_continue_never_starts_below_next_asn_inside_the_range(router: Any) -> None:
    async with job_rig(router, numbers={20005}) as env:
        env.archive.numbers.add(20003)
        # the instance says its next number is 20050 (a number the list cannot see holds 20049)
        original = env.archive.handler

        async def with_next(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/documents/next_asn/":
                env.archive.requests.append(request)
                return httpx.Response(200, json=20050)
            return await original(request)

        env.router.route(host=HOST_B.removeprefix("https://")).mock(side_effect=with_next)

        previewed = await env.preview_numbers(number_mode="continue", count=3)
        assert previewed == [20050, 20051, 20052]
        # The numbers page says the same as the preview and the job.
        page = await env.rig.client.get(
            "/api/v1/asn/numbers",
            params={"connection": "archive", "series": env.series_id, "mode": "continue"},
            headers=env.admin,
        )
        assert page.status_code == 200, page.text
        assert page.json()["highest"] == 20049
        assert page.json()["free"]["open_from"] == 20050
        stale = await env.job([20006, 20007, 20008], number_mode="continue")
        assert stale.status_code == 409 and code_of(stale) == "asn_preview_stale"
        assert (await env.job(previewed, number_mode="continue")).status_code == 202


async def test_too_wide_to_check_falls_back_to_reading_the_series_range_once(router: Any) -> None:
    async with job_rig(router, range_from=1, range_to=100_000, marker="", numbers={4000}) as env:
        wide = [1 + 2_000 * i for i in range(17)]  # 17 spans more than 1000 apart

        response = await env.job(wide, count=17)

        assert response.status_code == 202, response.text
        assert env.archive.ranges().count(("1", "100000")) >= 1  # the series range, read anew
        assert set(await states_of("archive")) == set(wide)


async def test_a_job_over_a_running_range_read_answers_asn_reading(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "ASN_READ_WAIT_S", 0.2)
    async with job_rig(router, range_from=1, range_to=100_000, marker="") as env:
        release = asyncio.Event()

        async def hold(_request: httpx.Request) -> None:
            await release.wait()

        env.archive.on_list = hold
        wide = [1 + 2_000 * i for i in range(17)]
        try:
            response = await env.job(wide, count=17)
        finally:
            release.set()

        assert response.status_code == 409 and code_of(response) == "asn_reading"
        assert response.headers["retry-after"] == "5"
        assert await _cells() == [] and await states_of("archive") == {}


async def test_repeating_a_job_over_a_read_longer_than_the_wait_leads_forward_with_one_read(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """I1 of the review of 28b1: the too-wide fallback must join the read its first request
    started. A fallback that always starts its own read can never finish when the read takes
    longer than the wait: every repeat answers ``asn_reading`` again."""
    monkeypatch.setattr(service, "ASN_READ_WAIT_S", 0.2)
    async with job_rig(router, range_from=1, range_to=100_000, marker="") as env:
        release = asyncio.Event()

        async def hold(_request: httpx.Request) -> None:
            await release.wait()

        env.archive.on_list = hold
        wide = [1 + 2_000 * i for i in range(17)]

        first = await env.job(wide, count=17)  # the read is running, held: longer than the wait
        assert first.status_code == 409 and code_of(first) == "asn_reading"
        release.set()  # the read ends; the repeat comes after it, or while it ends
        second = await env.job(wide, count=17)

        assert second.status_code == 202, second.text
        assert env.archive.ranges().count(("1", "100000")) == 1  # one read, not one per request
        assert set(await states_of("archive")) == set(wide)


async def test_a_busy_client_answers_asn_busy_not_paperless_did_not_answer(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def busy(*_a: Any, **_k: Any) -> Any:
        raise TooManyRangesError("busy")

    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        monkeypatch.setattr(client_module.PaperlessClient, "taken_among", busy)

        response = await env.job(previewed)

        assert response.status_code == 409 and code_of(response) == "asn_busy"
        assert response.headers["retry-after"] == "5"


async def test_a_released_number_which_paperless_holds_is_asn_preview_stale(router: Any) -> None:
    """The release asked Paperless before its update, but the wait for the lock lies between: the
    job's own question about the previewed numbers is the guard for every number."""
    async with job_rig(router) as env:
        await seed_reservation("archive", env.series_id, 20001, "released")
        previewed = await env.preview_numbers(count=3)
        assert previewed == [20001, 20002, 20003]
        env.archive.numbers.add(20001)  # a document was scanned in that window

        response = await env.job(previewed)

        assert response.status_code == 409 and code_of(response) == "asn_preview_stale"
        assert (await reservation_of("archive", 20001)).state == "released"  # type: ignore[union-attr]


async def test_re_reserving_a_released_number_rewrites_the_series_id(router: Any) -> None:
    async with job_rig(router) as env:
        other = await env.new_series(name="Other", marker="ZZ", range_from=20201, range_to=20300)
        # a number a series released that does not lie in that series' range any more
        await seed_reservation("archive", other, 20001, "released")
        previewed = await env.preview_numbers(count=3)
        assert previewed[0] == 20001

        response = await env.job(previewed)

        assert response.status_code == 202, response.text
        row = await reservation_of("archive", 20001)
        assert row is not None and row.state == "pending" and str(row.series_id) == env.series_id
        assert row.sheet_code is not None and row.cell_no is not None and row.job_id is not None
        assert row.released_confirmed is False


async def test_the_stale_answer_of_an_exhausted_series_says_so(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.numbers.update(range(20001, 20101))  # everything is assigned now

        response = await env.job(previewed)

        assert response.status_code == 422 and code_of(response) == "asn_series_exhausted"
        assert await _cells() == [] and await states_of("archive") == {}


# ---------------------------------------------------------------------------- exhausted
async def test_job_in_exhausted_series_fails_before_any_reservation_with_fixed_text(
    router: Any,
) -> None:
    async with job_rig(router, numbers=set(range(20001, 20101))) as env:
        preview = await env.preview(count=3)

        assert preview.status_code == 422, preview.text
        detail = _detail(preview)
        assert detail["error_code"] == "asn_series_exhausted"
        assert detail["error_message"].startswith("This series has no free number left")
        assert detail["error_detail"]["fill"] == "count"
        assert detail["error_detail"]["exhausted"] is True
        job = await env.job([20001, 20002, 20003])
        assert job.status_code == 422 and code_of(job) == "asn_series_exhausted"
        assert await _cells() == [] and await _sheets() == [] and await states_of("archive") == {}


async def test_continue_in_a_series_with_gaps_but_nothing_above_the_highest_is_exhausted(
    router: Any,
) -> None:
    async with job_rig(router, numbers={20100}) as env:
        response = await env.preview(number_mode="continue", count=3)

        assert response.status_code == 422, response.text
        detail = _detail(response)
        assert detail["error_code"] == "asn_series_exhausted"
        assert (
            detail["error_detail"]["mode"] == "continue"
            and detail["error_detail"]["exhausted"] is True
            and detail["error_detail"]["fill"] == "count"
        )


async def test_fewer_free_numbers_than_the_job_needs_is_its_own_answer(router: Any) -> None:
    async with job_rig(router, numbers=set(range(20001, 20099))) as env:  # two numbers are left
        response = await env.preview(count=3)

        assert response.status_code == 422, response.text
        detail = _detail(response)
        assert detail["error_code"] == "asn_series_short"
        assert detail["error_detail"] == {
            "exhausted": False,
            "available": 2,
            "requested": 3,
            "mode": "fill_gaps",
            "fill": "count",
        }


async def test_a_short_series_says_which_kind_of_job_asked_so_each_gets_advice_it_can_follow(
    router: Any,
) -> None:
    """M5: "print fewer labels" is no advice for a job that has no count. The detail names what
    the job asked for: ``count`` (a new sheet, partly), ``complete`` (a new sheet, whole) or
    ``use_up`` (a started sheet)."""
    async with job_rig(router, numbers=set(range(20001, 20099))) as env:  # two numbers are left
        code = await _asn_sheet(used=8)
        sheet = await _sheet_id(code)
        asked: list[tuple[dict[str, Any], str]] = [
            ({}, "count"),
            ({"count": None, "complete": True, "sheet_type": L4731}, "complete"),
            ({"mode": "use_up", "sheet_id": sheet, "count": None}, "use_up"),
        ]
        for over, fill in asked:
            response = await env.preview(**over)
            assert response.status_code == 422 and code_of(response) == "asn_series_short"
            assert _detail(response)["error_detail"]["fill"] == fill, over
            assert _detail(response)["error_detail"]["available"] == 2


# ---------------------------------------------------------------------------- the prefix
def _named(env: JobRig) -> None:
    """Paperless names the variable and does not tell its prefix: the check cannot be made."""
    original = env.archive.handler

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/config/":
            env.archive.requests.append(request)
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 1,
                        "barcode_asn_prefix": None,
                        "externally_configured_variables": [
                            "PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX"
                        ],
                    }
                ],
            )
        return await original(request)

    env.router.route(host=HOST_B.removeprefix("https://")).mock(side_effect=handler)


async def test_job_refused_with_asn_prefix_unconfirmed_when_the_prefix_cannot_be_checked(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _named(env)
        previewed = await env.preview_numbers(count=3)

        response = await env.job(previewed)

        assert response.status_code == 409 and code_of(response) == "asn_prefix_unconfirmed"
        assert await _cells() == [] and await states_of("archive") == {}
        assert not [r for r in env.archive.lists() if "archive_serial_number__gte" in str(r.url)][
            1:
        ]


async def test_job_proceeds_after_the_prefix_was_confirmed(router: Any) -> None:
    async with job_rig(router) as env:
        _named(env)
        previewed = await env.preview_numbers(count=3)
        confirmed = await env.client.post(
            "/api/v1/asn/connections/archive/prefix-confirmation",
            json={"prefix": "ASN"},
            headers=env.rig.key,
        )
        assert confirmed.status_code == 200, confirmed.text

        response = await env.job(previewed)

        assert response.status_code == 202, response.text


async def test_job_refused_with_asn_prefix_mismatch(router: Any) -> None:
    async with job_rig(router) as env:
        env.archive.prefix = "PAP"
        previewed = await env.preview_numbers(count=3)

        response = await env.job(previewed)

        assert response.status_code == 422 and code_of(response) == "asn_prefix_mismatch"
        assert await _cells() == []


async def test_a_prefix_the_hub_cannot_write_refuses_the_job_with_asn_prefix_mismatch(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        env.archive.prefix = "é" * 5  # not 1 to 32 visible ASCII characters
        previewed = await env.preview_numbers(count=3)

        response = await env.job(previewed)

        assert response.status_code == 422 and code_of(response) == "asn_prefix_mismatch"


async def test_a_prefix_edit_between_the_check_and_the_reservation_is_refused(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)

        async def edit_at_the_check_of_the_numbers(_request: httpx.Request) -> None:
            env.archive.on_list = None  # once
            edited = await env.client.patch(
                "/api/v1/asn/connections/archive", json={"prefix": "ASX"}, headers=env.admin
            )
            assert edited.status_code == 200, edited.text

        env.archive.on_list = edit_at_the_check_of_the_numbers

        response = await env.job(previewed)

        assert response.status_code == 409 and code_of(response) == "asn_prefix_changed"
        assert await _cells() == [] and await states_of("archive") == {}


async def test_an_address_change_of_default_between_the_check_and_the_reservation_is_refused(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        from tests.integration.api.asn_support import configure_default

        await configure_default(env.rig, env.admin, HOST_B)  # type: ignore[arg-type]
        default_series = await make_series(
            env.rig,  # type: ignore[arg-type]
            env.admin,
            "default",
            range_from=30001,
            range_to=30100,
        )
        body = {"connection": "default", "series": default_series["id"]}
        previewed = await env.preview_numbers(count=3, **body)

        async def move(_request: httpx.Request) -> None:
            env.archive.on_list = None
            await configure_default(env.rig, env.admin, HOST_C)  # type: ignore[arg-type]

        env.archive.on_list = move

        response = await env.job(previewed, **body)

        assert response.status_code == 409 and code_of(response) == "asn_prefix_changed"
        assert await _cells() == [] and await states_of("default") == {}


async def test_the_label_text_is_built_from_the_prefix_of_the_check(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second read of the prefix after the check must not reach the label: the text is built from
    what the check confirmed (``ConfirmedPrefix.configured``)."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        holder = env.rig.app.state.paperless_connections
        real = service.require_prefix_confirmed

        async def check_then_drift(*args: Any, **kwargs: Any) -> Any:
            confirmed = await real(*args, **kwargs)
            monkeypatch.setattr(holder, "prefix", lambda _id: "DRIFTED")
            return confirmed

        monkeypatch.setattr(service, "require_prefix_confirmed", check_then_drift)
        monkeypatch.setattr(service, "ensure_prefix_unchanged", lambda *_a, **_k: None)

        response = await env.job(previewed)

        assert response.status_code == 202, response.text
        texts = [c.label["label_data"]["qr_payload"] for c in await _asn_cells() if c.label]
        assert texts and all(t.startswith("ASN-GEM-") for t in texts), texts


async def test_the_prefix_check_runs_before_the_job_writes_anything_in_its_session(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        order: list[str] = []
        real_check, real_taken = (
            service.require_prefix_confirmed,
            client_module.PaperlessClient.taken_among,
        )

        async def check(session: Any, *args: Any, **kwargs: Any) -> Any:
            order.append(f"check:{len(session.new) + len(session.dirty)}")
            return await real_check(session, *args, **kwargs)

        async def taken(self: Any, numbers: Any) -> Any:
            order.append("taken")
            return await real_taken(self, numbers)

        monkeypatch.setattr(service, "require_prefix_confirmed", check)
        monkeypatch.setattr(client_module.PaperlessClient, "taken_among", taken)

        assert (await env.job(previewed)).status_code == 202
        assert order == ["check:0", "taken"]  # nothing was added to the session before the check


# ---------------------------------------------------------------------------- safety
async def test_no_write_lock_is_held_during_the_paperless_read(router: Any) -> None:
    """A slow Paperless does not block a sheet write: the job reads before it takes the lock."""
    from app.sheets import sheet_service as ss

    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        wrote: list[str] = []

        async def write_a_sheet_meanwhile(_request: httpx.Request) -> None:
            env.archive.on_list = None
            async with asyncio.timeout(HANG_BOUND_S):  # blocked here means the job holds the lock
                async with _factory()() as s:
                    sheet = await ss.create_sheet(
                        s,
                        type_key=KEY,
                        version=None,
                        id_placement="manual",
                        used_cells=[],
                        note=None,
                        actor="t",
                    )
                    wrote.append(sheet.code)

        env.archive.on_list = write_a_sheet_meanwhile

        response = await env.job(previewed)

        assert response.status_code == 202, response.text
        assert len(wrote) == 1


async def test_the_job_does_not_read_again_under_the_lock_when_a_cache_ran_out(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        real = service.held_for_job
        seen: list[tuple[int, int]] = []

        async def watched(*args: Any, **kwargs: Any) -> Any:
            before = len(env.archive.requests)
            result = await real(*args, **kwargs)
            seen.append((before, len(env.archive.requests)))
            return result

        monkeypatch.setattr(service, "held_for_job", watched)

        assert (await env.job(previewed)).status_code == 202
        assert seen and all(a == b for a, b in seen)  # no request to Paperless under the lock


async def test_two_concurrent_jobs_never_share_a_number(router: Any) -> None:
    """Both previewed the same numbers and both reach the lock together (a barrier at their
    question to Paperless): one prints, the other is stale, no number is shared and nothing is a
    500. The primary key would otherwise turn the race into an ``IntegrityError``."""
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        barrier = asyncio.Barrier(2)

        async def meet(_request: httpx.Request) -> None:
            await barrier.wait()

        env.archive.on_list = meet

        first, second = await asyncio.gather(env.job(previewed), env.job(previewed))

        assert sorted([first.status_code, second.status_code]) == [202, 409], (
            first.text,
            second.text,
        )
        loser = first if first.status_code == 409 else second
        assert code_of(loser) == "asn_preview_stale"
        assert set(await states_of("archive")) == set(previewed)
        assert len(await _asn_cells()) == 3


async def test_two_concurrent_jobs_with_disjoint_numbers_both_succeed(router: Any) -> None:
    async with job_rig(router) as env:
        barrier = asyncio.Barrier(2)

        async def meet(_request: httpx.Request) -> None:
            await barrier.wait()

        env.archive.on_list = meet

        first, second = await asyncio.gather(
            env.job([20001, 20002, 20003]), env.job([20004, 20005, 20006])
        )

        assert (first.status_code, second.status_code) == (202, 202), (first.text, second.text)
        assert set(await states_of("archive")) == set(range(20001, 20007))
        assert len(await _asn_cells()) == 6
        assert len(await _sheets()) == 2


async def test_the_numbers_of_a_job_that_failed_before_any_page_are_free_again(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.rig.fake.print_status = REJECTED

        response = await env.job(previewed)
        assert response.status_code == 202, response.text
        (page,) = response.json()["pages"]
        await _until_job(page["job_id"], "failed")
        await env.rig.until_sheet(page["sheet_code"], lambda s: s["reserved"] == 0)

        await _until_states({})  # the settlement deleted the pending rows: the numbers are free
        assert await env.preview_numbers(count=3) == previewed


async def test_the_numbers_of_a_job_whose_page_was_never_queued_are_free_again(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure between the reservation and the queue (a database or printer error): the cells
    are released and the settlement frees the pending numbers with them."""

    async def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("the queue is gone")

    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        queue = env.rig.app.state.print_queue
        monkeypatch.setattr(queue, "submit_page_job", broken)

        with pytest.raises(RuntimeError, match="the queue is gone"):  # a 500 in a real server
            await env.job(previewed)

        await _until_states({})
        assert [c for c in await _cells() if c.state == "reserved"] == []


async def test_completed_job_records_numbers_with_sheet_and_cell(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        response = await env.job(previewed)
        (page,) = response.json()["pages"]
        await env.rig.until_sheet(page["sheet_code"], _used(*page["cells"]))

        await _until_states(dict.fromkeys(previewed, "printed"))
        for number, cell in zip(previewed, page["cells"], strict=True):
            row = await reservation_of("archive", number)
            assert row is not None and row.sheet_code == page["sheet_code"] and row.cell_no == cell
            assert str(row.job_id) == page["job_id"]


async def test_number_later_in_paperless_counts_as_assigned_and_closes_reservation_as_seen(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "CACHE_SECONDS", 0)  # the second read is a new one
    monkeypatch.setattr(client_module, "FALLBACK_ENDED_MAX_AGE_S", 0)  # with 0 every read is long
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        assert (await env.job(previewed)).status_code == 202
        await _until_states(dict.fromkeys(previewed, "printed"))
        env.archive.numbers.add(previewed[0])  # the label was scanned

        again = await env.preview_numbers(count=3)  # the preview reads the range and closes it
        assert again == [20004, 20005, 20006]
        assert (await states_of("archive"))[previewed[0]] == "seen"


async def test_no_qr_is_fetched_from_an_external_service(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        assert (await env.job(previewed)).status_code == 202
        hosts = {call.request.url.host for call in env.router.calls}
        assert hosts <= {HOST_B.removeprefix("https://")}, hosts


async def test_paperless_down_blocks_job_start_with_fixed_text(router: Any) -> None:
    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        env.archive.network_error = True

        response = await env.job(previewed)

        assert response.status_code == 502, response.text
        detail = _detail(response)
        assert detail["error_code"] == "integration_lookup_failed"
        assert detail["error_message"] == "Paperless did not answer."
        assert CANARY not in response.text
        assert await _cells() == [] and await states_of("archive") == {}


async def test_the_scope_the_connection_and_the_series_are_checked(router: Any) -> None:
    async with job_rig(router) as env:
        read_only = {"X-Label-Hub-Key": env.rig.reader["X-Label-Hub-Key"]}
        denied = await env.client.post(
            JOBS, json={**env.body(), "previewed": [20001]}, headers=read_only
        )
        assert denied.status_code == 403
        unknown = await env.job([20001], connection="nope")
        assert unknown.status_code == 404 and code_of(unknown) == "paperless_connection_not_found"
        missing = await env.job([20001], series=str(UUID(int=5)))
        assert missing.status_code == 404 and code_of(missing) == "asn_series_not_found"
        assert _asn_requests(env.archive) == []
