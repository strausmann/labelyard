# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The retry of a failed ASN page over HTTP (1.9.0 P4, #151, Task 28b2, spec 10.2).

``POST /api/v1/jobs/{id}/retry`` recognises a page by the source of its cells and hands it to
``retry_asn_page``: the cheap refusals first (nothing is asked of Paperless for them), then
Paperless about the page's own numbers (outside every lock), then the cells and the ``pending``
reservations together, under the write lock. The real app, queue and fake IPP printer of the job
tests; Paperless is a fake that holds a set of numbers. Every host, number and code is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import app.asn.job as asn_job
import app.integrations.paperless.client as client_module
import httpx
import pytest
import respx
from app.asn.errors import AsnApiError
from app.integrations.paperless.client import PaperlessClient, TooWideToCheckError
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell
from sqlalchemy import delete, select, update
from sqlmodel import col

from tests.integration.api.asn_job_support import JobRig, code_of, job_rig
from tests.integration.api.asn_support import reservation_of, seed_reservation, states_of
from tests.integration.api.test_asn_job import (
    _asn_cells,
    _asn_requests,
    _named,
    _sheets,
    _until_states,
)
from tests.integration.api.test_page_job_retry import ABORTED_AFTER_START, REJECTED, _until_job
from tests.integration.api.test_sheet_print_api import _cells, _used
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


# ---------------------------------------------------------------------------- helpers
async def _failed_page(env: JobRig, **over: Any) -> tuple[list[int], dict[str, Any]]:
    """An ASN page the printer refused before any byte: the cells and the numbers are free again."""
    over.setdefault("count", 3)
    previewed = await env.preview_numbers(**over)
    env.rig.fake.print_status = REJECTED
    response = await env.job(previewed, **over)
    assert response.status_code == 202, response.text
    (page,) = response.json()["pages"]
    await _until_job(page["job_id"], "failed")
    await env.rig.until_sheet(
        page["sheet_code"], lambda s: s["reserved"] == 0 and s["unconfirmed"] == 0
    )
    await _until_states({})
    env.rig.fake.print_status = 0
    return previewed, page


async def _retry(env: JobRig, job_id: str) -> httpx.Response:
    return await env.client.post(f"/api/v1/jobs/{job_id}/retry", headers=env.rig.key)


def _error(response: httpx.Response) -> dict[str, Any]:
    out: dict[str, Any] = response.json()["detail"]
    return out


async def _job_count() -> int:
    async with _factory()() as s:
        return len((await s.execute(select(Job))).scalars().all())


async def _nothing_was_written(jobs_before: int) -> None:
    """The retry reserved nothing: no cell of a new job, no reservation, no new job row."""
    assert [c for c in await _cells() if c.state == "reserved"] == []
    assert await _job_count() == jobs_before


async def _edit_stored_payload(job_id: str, edit: Any) -> None:
    async with _factory()() as s:
        row = await s.get(Job, UUID(job_id))
        assert row is not None
        payload = {**row.payload}
        edit(payload)
        await s.execute(update(Job).where(col(Job.id) == row.id).values(payload=payload))
        await s.commit()


# ---------------------------------------------------------------------------- the happy path
async def test_the_jobs_page_retry_of_a_failed_asn_page_is_not_refused_with_sheet_reserved_for_asn(
    router: Any,
) -> None:
    """The retry goes through ``retry_asn_page``. Counter-test: the route calls
    ``retry_sheet_page`` and this answers 409 ``sheet_reserved_for_asn``."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        new_id = response.json()["id"]
        assert new_id != page["job_id"]
        sheet = await env.rig.until_sheet(page["sheet_code"], _used(*page["cells"]))
        assert sheet["asn"] is True
        await _until_states(dict.fromkeys(previewed, "printed"))
        for number, cell in zip(previewed, page["cells"], strict=True):
            row = await reservation_of("archive", number)
            assert row is not None and str(row.job_id) == new_id
            assert (row.sheet_code, row.cell_no) == (page["sheet_code"], cell)
        assert len(await _sheets()) == 1  # the same sheet, no second one


async def test_the_retry_prints_the_stored_text_and_keeps_the_page_reference(router: Any) -> None:
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        detail = (await env.rig.job_payload(response.json()["id"]))["detail"]
        assert detail["asn"] == {"connection": "archive", "series": env.series_id}
        assert [c["ref"] for c in detail["cells"]] == [str(n) for n in previewed]
        assert [c["label_data"]["qr_payload"] for c in detail["cells"]] == [
            f"ASN-GEM-{n}" for n in previewed
        ]
        assert all(c["source"] == "paperless-asn" for c in detail["cells"])


async def test_the_new_job_can_be_retried_again_after_it_failed(router: Any) -> None:
    """The reference travels with the page, so a second failure is retryable the same way."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        env.rig.fake.print_status = REJECTED
        first = await _retry(env, page["job_id"])
        assert first.status_code == 201, first.text
        await _until_job(first.json()["id"], "failed")
        await env.rig.until_sheet(page["sheet_code"], lambda s: s["reserved"] == 0)
        await _until_states({})
        env.rig.fake.print_status = 0

        second = await _retry(env, first.json()["id"])

        assert second.status_code == 201, second.text
        await _until_states(dict.fromkeys(previewed, "printed"))


async def test_retry_reinserts_pending_reservations_before_reserving_cells(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The re-insert runs inside the transaction that reserves the cells: after the cell flush,
    before the commit. A second session sees neither the rows nor the cells while it runs."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        real = asn_job.insert_or_reuse
        seen: list[tuple[dict[int, str], list[str]]] = []

        async def watched(session: Any, **kwargs: Any) -> None:
            await real(session, **kwargs)
            reserved = [c.state for c in await _cells() if c.state == "reserved"]
            seen.append((await states_of("archive"), reserved))  # what another session sees now

        monkeypatch.setattr(asn_job, "insert_or_reuse", watched)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        assert seen == [({}, [])]  # nothing was committed yet, rows and cells go together
        await _until_states(dict.fromkeys(previewed, "printed"))


# ---------------------------------------------------------------------------- Paperless
async def test_retry_rereads_paperless_and_refuses_a_number_assigned_meanwhile(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never a cached range set: a preview that just read the range cached the set in which every
    number is free, and the number is assigned after it. The retry asks Paperless about exactly
    the page's numbers, outside every lock."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        assert await env.preview_numbers(count=3) == previewed  # the range set is cached now
        env.archive.numbers.add(previewed[1])  # a document got the number meanwhile
        env.archive.requests.clear()
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_number_taken"
        spans = [r for r in env.archive.lists() if "archive_serial_number__gte" in str(r.url)]
        assert spans, "the retry asked Paperless nothing"
        assert (
            spans[0].url.params["archive_serial_number__gte"],
            spans[0].url.params["archive_serial_number__lte"],
        ) == (str(previewed[0]), str(previewed[-1]))
        assert await states_of("archive") == {}
        await _nothing_was_written(jobs)


async def test_the_jobs_page_retry_of_an_asn_page_rechecks_the_numbers_with_paperless(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        env.archive.numbers.add(previewed[0])
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_number_taken"
        assert _error(response)["error_message"] == (
            "A number of this page is held or assigned now: nothing was reserved."
        )
        await _nothing_was_written(jobs)
        assert await _asn_cells() == []  # the failed page's cells are free


async def test_a_number_that_is_too_wide_to_check_is_looked_up_in_a_read_of_the_range(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def too_wide(self: PaperlessClient, numbers: Any) -> Any:
        raise TooWideToCheckError()

    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        monkeypatch.setattr(PaperlessClient, "taken_among", too_wide)
        # no read of the range is recent enough for the fallback: it reads the range itself
        monkeypatch.setattr(client_module, "FALLBACK_ENDED_MAX_AGE_S", 1e-9)
        env.archive.numbers.add(previewed[2])
        env.archive.requests.clear()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_number_taken"
        assert env.archive.ranges()[0] == ("20001", "20100")  # the series range, read anew


async def test_a_too_wide_number_may_use_the_read_of_the_range_that_ended_in_the_last_minute(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The weaker fallback is as documented: the read the preview made (it ended a moment ago) is
    used, so a number a document got meanwhile is not seen by it. Paperless itself is the last
    guard (spec 10.2)."""

    async def too_wide(self: PaperlessClient, numbers: Any) -> Any:
        raise TooWideToCheckError()

    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        monkeypatch.setattr(PaperlessClient, "taken_among", too_wide)
        env.archive.numbers.add(previewed[2])
        env.archive.requests.clear()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        assert env.archive.ranges() == []  # no second read of the range


async def test_paperless_down_blocks_the_retry_with_the_fixed_text_and_reserves_nothing(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        env.archive.network_error = True
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 502, response.text
        assert _error(response)["error_code"] == "integration_lookup_failed"
        await _nothing_was_written(jobs)


async def test_a_retry_refused_for_its_own_reason_never_asks_paperless(router: Any) -> None:
    """A discarded sheet is named first, also while Paperless is down: never "Paperless did not
    answer" instead of the real reason (the check part runs before the first request)."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        async with _factory()() as s:
            await s.execute(
                update(Sheet).where(col(Sheet.code) == page["sheet_code"]).values(state="discarded")
            )
            await s.commit()
        env.archive.network_error = True
        env.archive.requests.clear()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "sheet_discarded"
        assert _asn_requests(env.archive) == [] and env.archive.requests == []


async def test_a_retry_while_cells_wait_for_confirmation_never_asks_paperless(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        env.rig.fake.job_script = ABORTED_AFTER_START
        previewed = await env.preview_numbers(count=3)
        response = await env.job(previewed, count=3)
        (page,) = response.json()["pages"]
        await _until_job(page["job_id"], "failed")
        await env.rig.until_sheet(page["sheet_code"], lambda s: s["unconfirmed"] == 4)  # + ID cell
        env.archive.requests.clear()

        refused = await _retry(env, page["job_id"])

        assert refused.status_code == 409 and code_of(refused) == "cells_unconfirmed"
        assert env.archive.requests == []
        assert set((await states_of("archive")).values()) == {
            "printed"
        }  # kept: it may have printed


# ---------------------------------------------------------------------------- the prefix
async def test_a_retry_with_a_prefix_paperless_does_not_expect_is_asn_prefix_mismatch(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        env.archive.prefix = "PAP"
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 422 and code_of(response) == "asn_prefix_mismatch"
        await _nothing_was_written(jobs)


async def test_a_retry_when_the_prefix_cannot_be_checked_needs_the_confirmation(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        _named(env)
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_prefix_unconfirmed"
        await _nothing_was_written(jobs)


async def test_a_prefix_edit_between_the_check_and_the_reservation_refuses_the_retry(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        jobs = await _job_count()

        async def edit(_request: httpx.Request) -> None:
            env.archive.on_list = None
            edited = await env.client.patch(
                "/api/v1/asn/connections/archive", json={"prefix": "ASX"}, headers=env.admin
            )
            assert edited.status_code == 200, edited.text

        env.archive.on_list = edit

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_prefix_changed"
        await _nothing_was_written(jobs)


# ---------------------------------------------------------------------------- text and number
async def _change_series(env: JobRig, **fields: Any) -> None:
    edited = await env.client.patch(
        f"/api/v1/asn/connections/archive/series/{env.series_id}", json=fields, headers=env.admin
    )
    assert edited.status_code == 200, edited.text


@pytest.mark.parametrize(
    "fields",
    [{"marker": "ABC"}, {"marker": ""}, {"padding": 6}],
    ids=["marker", "marker_removed", "padding_wider"],
)
async def test_a_retry_after_the_marker_or_the_padding_changed_is_refused_not_printed_differently(
    router: Any, fields: dict[str, Any]
) -> None:
    """The stored text and the number belong together: the paper never carries a text the number
    does not have now. Counter-test: compare nothing and this answers 201 with the old text."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        await _change_series(env, **fields)
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_series_changed"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {}


async def test_a_padding_that_leaves_the_text_as_it_is_does_not_stop_the_retry(router: Any) -> None:
    """Five digit numbers: padding 3 writes the same text, so the stored one is still current."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        await _change_series(env, padding=3)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text


async def test_a_retry_after_the_prefix_changed_in_both_places_is_refused(router: Any) -> None:
    """The prefix of the instance changed (Paperless and the hub agree on the new one): the stored
    text starts with the old prefix and Paperless would not read it at all."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        env.archive.prefix = "LAB"
        edited = await env.client.patch(
            "/api/v1/asn/connections/archive", json={"prefix": "LAB"}, headers=env.admin
        )
        assert edited.status_code == 200, edited.text
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_series_changed"
        await _nothing_was_written(jobs)


async def test_a_retry_after_the_range_no_longer_holds_a_number_is_refused(router: Any) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        await _change_series(env, range_from=20002)  # 20001 is outside now
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_series_changed"
        await _nothing_was_written(jobs)


async def test_a_retry_after_the_series_was_deleted_is_refused(router: Any) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        deleted = await env.client.delete(
            f"/api/v1/asn/connections/archive/series/{env.series_id}", headers=env.admin
        )
        assert deleted.status_code == 204, deleted.text
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_series_changed"
        await _nothing_was_written(jobs)


async def test_a_series_edit_between_the_check_and_the_reservation_refuses_the_retry(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        jobs = await _job_count()

        async def edit(_request: httpx.Request) -> None:
            env.archive.on_list = None
            await _change_series(env, padding=6)

        env.archive.on_list = edit

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_series_changed"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {}


async def test_the_retry_of_an_asn_page_without_connection_and_series_in_its_payload_is_job_not_retryable(  # noqa: E501
    router: Any,
) -> None:
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        await _edit_stored_payload(page["job_id"], lambda p: p["detail"].pop("asn"))
        env.archive.requests.clear()
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "job_not_retryable"
        assert env.archive.requests == []
        await _nothing_was_written(jobs)


async def test_the_retry_of_an_asn_page_with_a_malformed_reference_is_the_unusable_payload_422(
    router: Any,
) -> None:
    """A reference that is not a connection and a series is an unusable stored payload: the same
    fixed 422 as any page whose payload cannot be read (``job-not-retryable``), never a 500."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        await _edit_stored_payload(
            page["job_id"], lambda p: p["detail"].update(asn={"connection": 5, "series": "no"})
        )
        env.archive.requests.clear()
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 422, response.text
        assert response.json()["detail"]["type"] == "job-not-retryable"
        assert env.archive.requests == []
        await _nothing_was_written(jobs)


# ---------------------------------------------------------------------------- the reservations
async def test_retry_fails_with_asn_number_taken_when_another_job_took_a_number_meanwhile(
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        other = uuid4()
        await seed_reservation("archive", env.series_id, previewed[1], "pending", job_id=other)
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_number_taken"
        await _nothing_was_written(jobs)
        row = await reservation_of("archive", previewed[1])
        assert row is not None and row.state == "pending" and row.job_id == other
        assert set(await states_of("archive")) == {previewed[1]}


@pytest.mark.parametrize("state", ["pending", "printed", "seen", "lost"])
async def test_the_retry_reinsert_never_lifts_printed_seen_or_lost_to_pending(
    router: Any, state: str
) -> None:
    """Counter-test: a plain insert, or a reuse of any row, and this goes red (an IntegrityError,
    or the row is ``pending`` afterwards and a clean failure of the retry would free it)."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        await seed_reservation(
            "archive",
            env.series_id,
            previewed[0],
            state,
            job_id=UUID(page["job_id"]),  # also a row of the failed job's own id is refused
        )
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_number_taken"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {previewed[0]: state}


async def test_the_retry_reinsert_reuses_a_released_row_with_its_fields_reset(router: Any) -> None:
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        elsewhere = await env.new_series(range_from=30001, range_to=30050, marker="OLD")
        await seed_reservation(
            "archive",
            elsewhere,
            previewed[0],
            "released",
            sheet_code="A-OLD",
            cell_no=99,
            job_id=uuid4(),
            released_confirmed=True,
        )

        response = await _retry(env, page["job_id"])

        assert response.status_code == 201, response.text
        row = await reservation_of("archive", previewed[0])
        assert row is not None
        assert str(row.series_id) == env.series_id  # rewritten to the series of the retry
        assert str(row.job_id) == response.json()["id"] and row.released_confirmed is False
        assert (row.sheet_code, row.cell_no) == (page["sheet_code"], page["cells"][0])
        assert row.state in {"pending", "printed"}  # the retry may have finished by now
        assert set(await states_of("archive")) == set(previewed)  # one row per number, no copy


async def test_a_retry_after_a_hand_resolve_not_printed_is_refused_with_asn_number_taken_and_the_number_stays_printed(  # noqa: E501
    router: Any,
) -> None:
    """The person's word is no proof that no label exists: the number is not handed out again by a
    retry. The way on is the stale list (confirm that the old label is destroyed, release it)."""
    async with job_rig(router) as env:
        env.rig.fake.job_script = ABORTED_AFTER_START
        previewed = await env.preview_numbers(count=3)
        response = await env.job(previewed, count=3)
        (page,) = response.json()["pages"]
        await _until_job(page["job_id"], "failed")
        await env.rig.until_sheet(page["sheet_code"], lambda s: s["unconfirmed"] == 4)  # + ID cell
        resolved = await env.client.post(
            f"/api/v1/sheets/{page['sheet_code']}/cells/resolve",
            json={"cells": sorted([*page["cells"], page["id_cell"]]), "outcome": "not_printed"},
            headers=env.rig.key,
        )
        assert resolved.status_code == 200, resolved.text
        env.rig.fake.job_script = [3, 5, 9]
        jobs = await _job_count()

        refused = await _retry(env, page["job_id"])

        assert refused.status_code == 409 and code_of(refused) == "asn_number_taken"
        assert await states_of("archive") == dict.fromkeys(previewed, "printed")
        await _nothing_was_written(jobs)


async def test_a_second_retry_of_the_same_failed_page_is_refused_while_the_first_retry_holds_the_numbers(  # noqa: E501
    router: Any,
) -> None:
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        first = await _retry(env, page["job_id"])
        assert first.status_code == 201, first.text
        await _until_states(dict.fromkeys(previewed, "printed"))
        await env.rig.until_sheet(page["sheet_code"], _used(*page["cells"]))
        jobs = await _job_count()

        second = await _retry(env, page["job_id"])

        assert second.status_code == 409, second.text  # its cells are the first retry's now
        assert code_of(second) in {"cells_taken", "asn_number_taken"}
        assert await _job_count() == jobs
        rows = {n: (await reservation_of("archive", n)) for n in previewed}
        assert all(r is not None and str(r.job_id) == first.json()["id"] for r in rows.values())


async def test_a_failing_reinsert_leaves_neither_cell_nor_reservation_nor_job(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The insert ran and then something failed in the same transaction: nothing is left."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        real = asn_job.insert_or_reuse

        async def insert_then_fail(session: Any, **kwargs: Any) -> None:
            await real(session, **kwargs)
            raise AsnApiError("asn_number_taken")

        monkeypatch.setattr(asn_job, "insert_or_reuse", insert_then_fail)
        jobs = await _job_count()

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_number_taken"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {}
        assert previewed  # the numbers are still free for the next job


async def test_concurrent_job_cannot_take_the_numbers_between_retry_reinsert_and_cell_reservation(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second job for the same numbers is started while the retry is between its re-insert and
    its commit (the write lock is held, nothing is visible to another session). It must not end up
    with them: the retry wins, the job is ``asn_preview_stale`` and its new sheet is rolled back."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        real = asn_job.insert_or_reuse
        inside, go, rival_asked = asyncio.Event(), asyncio.Event(), asyncio.Event()
        seen: list[dict[int, str]] = []

        async def paused(session: Any, **kwargs: Any) -> None:
            await real(session, **kwargs)
            seen.append(await states_of("archive"))  # another session: nothing is committed
            inside.set()
            await go.wait()

        monkeypatch.setattr(asn_job, "insert_or_reuse", paused)
        retry = asyncio.create_task(_retry(env, page["job_id"]))
        async with asyncio.timeout(20):
            await inside.wait()

        async def rival_reached_paperless(_request: httpx.Request) -> None:
            rival_asked.set()

        env.archive.on_list = rival_reached_paperless
        rival = asyncio.create_task(env.job(previewed, count=3))
        async with asyncio.timeout(20):
            await rival_asked.wait()
        go.set()
        retried, rejected = await asyncio.wait_for(asyncio.gather(retry, rival), 30)

        assert seen == [{}]
        assert retried.status_code == 201, retried.text
        assert rejected.status_code == 409 and code_of(rejected) == "asn_preview_stale"
        assert set(await states_of("archive")) == set(previewed)
        assert len(await _asn_cells()) == 3  # the retry's cells only
        assert len(await _sheets()) == 1  # the rival's new sheet was rolled back with it


# ---------------------------------------------------------------------------- not an ASN page
async def test_the_jobs_page_retry_of_a_page_that_is_not_an_asn_page_onto_a_tagged_sheet_is_still_refused(  # noqa: E501
    router: Any,
) -> None:
    """Only the ASN job's own page prints onto a tagged sheet: the route does not give every page
    the flag. A page of another source on a sheet tagged ASN since is 409
    ``sheet_reserved_for_asn``."""
    from tests.integration.api.test_page_job_retry import _fail_cleanly
    from tests.integration.api.test_sheet_print_api import _body, _sheet

    async with job_rig(router) as env:
        code = await _sheet(used=4)
        failed_id, _ = await _fail_cleanly(env.rig, _body(code, 3))
        async with _factory()() as s:
            await s.execute(update(Sheet).where(col(Sheet.code) == code).values(asn=True))
            await s.commit()
        env.archive.requests.clear()

        response = await _retry(env, failed_id)

        assert response.status_code == 409 and code_of(response) == "sheet_reserved_for_asn"
        assert env.archive.requests == []  # never Paperless: this is no ASN page
        assert [c for c in await _cells() if c.state == "reserved"] == []


async def test_a_page_whose_label_only_names_the_asn_source_is_an_ordinary_page(
    router: Any,
) -> None:
    from tests.integration.api.test_page_job_retry import _fail_cleanly
    from tests.integration.api.test_sheet_print_api import _body, _sheet

    async with job_rig(router) as env:
        code = await _sheet(used=4)
        failed_id, _ = await _fail_cleanly(env.rig, _body(code, 2))

        def rename(payload: dict[str, Any]) -> None:
            for cell in payload["detail"]["cells"]:
                cell["label_data"]["source_app"] = "paperless-asn"  # the name, not the source

        await _edit_stored_payload(failed_id, rename)
        env.archive.requests.clear()

        response = await _retry(env, failed_id)

        assert response.status_code == 201, response.text  # an untagged sheet: an ordinary retry
        assert env.archive.requests == []


# ---------------------------------------------------------------------------- the other ways
async def test_restart_recovery_never_reserves_an_asn_page_again_it_prints_the_same_job_or_none(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page that waits in the queue when the hub restarts is printed after the restart under its
    own job id, and only while its cells are still held for it (``may_recover``). The check reads
    and decides; it reserves nothing, so the numbers of the page stay the ones it holds, and a
    page whose cells were freed meanwhile is refused and never prints (its numbers are settled
    with the page by the outcome handler)."""
    from app.services.page_jobs import PagePayload
    from app.sheets.outcome import SheetCellsOutcome

    submitted: list[tuple[UUID, PagePayload]] = []

    async def hold(_printer: UUID, payload: PagePayload, **kwargs: Any) -> UUID:
        submitted.append((kwargs["job_id"], payload))  # the page waits: nothing prints
        return kwargs["job_id"]

    async with job_rig(router) as env:
        previewed = await env.preview_numbers(count=3)
        monkeypatch.setattr(env.rig.app.state.print_queue, "submit_page_job", hold)
        response = await env.job(previewed, count=3)
        assert response.status_code == 202, response.text
        ((job_id, payload),) = submitted
        outcome = SheetCellsOutcome(_factory(), None)
        before = (await states_of("archive"), len(await _cells()))

        assert await outcome.may_recover(job_id, payload) is True  # the same job prints
        assert await outcome.may_recover(job_id, payload) is True  # and asking changes nothing
        assert (await states_of("archive"), len(await _cells())) == before
        assert before[0] == dict.fromkeys(previewed, "pending")
        rows = [await reservation_of("archive", n) for n in previewed]
        assert [r.job_id for r in rows if r is not None] == [job_id] * 3

        async with _factory()() as s:  # the cells were freed meanwhile (a free cell has no row)
            await s.execute(delete(SheetCell).where(col(SheetCell.job_id) == job_id))
            await s.commit()

        assert await outcome.may_recover(job_id, payload) is False  # refused: it never prints
        assert set(await states_of("archive")) == set(previewed)  # nothing was reserved again
