# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The windows of the ASN retry: what happens while Paperless is asked (1.9.0 P4, #151; review of
Task 28b2, M1, M2 and the parallel test).

* The prefix is checked again inside ``require_prefix_confirmed`` (up to 20 s for Paperless). An
  edit inside that wait makes ``confirmed.configured`` the new prefix, and the callback's own
  check then compares the new prefix with itself. Only the **second text check** stops the stored
  old text from printing under the new prefix (M1).
* The stop signal inside the wait for Paperless: the retry asks the queue once more before it
  reserves anything, so nothing is reserved and released again (M2).
* Several retries of one failed page at once: exactly one wins, the numbers belong to it (the
  reviewer's parallel test, in a form that waits for nothing but a barrier).

Every host, token and number is invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import app.asn.job as asn_job
import app.asn.service as asn_service
import httpx
import pytest
import respx
from app.sheets import print_service

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_job_support import code_of, job_rig
from tests.integration.api.asn_support import reservation_of, states_of
from tests.integration.api.test_asn_job_stopping import _code
from tests.integration.api.test_asn_retry import (
    _failed_page,
    _job_count,
    _nothing_was_written,
    _retry,
)
from tests.integration.api.test_sheet_print_api import _cells

pytestmark = pytest.mark.asyncio


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


async def test_a_prefix_edit_inside_the_prefix_check_is_stopped_by_the_second_text_check(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The edit lands while ``require_prefix_confirmed`` runs: it then reads, and confirms, the
    new prefix (Paperless and the hub agree on it), so every check that compares the prefix with
    the one that was checked passes. The stored text still starts with the old prefix and
    Paperless would not read it. Counter-test: take the second ``_ensure_text_current`` out and
    this answers 201 with the old text."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        jobs = await _job_count()
        real = asn_service.require_prefix_confirmed

        async def edit_then_check(*args: Any, **kwargs: Any) -> Any:
            env.archive.prefix = "LAB"
            edited = await env.client.patch(
                "/api/v1/asn/connections/archive", json={"prefix": "LAB"}, headers=env.admin
            )
            assert edited.status_code == 200, edited.text
            return await real(*args, **kwargs)

        monkeypatch.setattr(asn_service, "require_prefix_confirmed", edit_then_check)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409 and code_of(response) == "asn_series_changed"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {}


async def test_a_stop_inside_the_wait_for_paperless_reserves_nothing(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route asked the queue before the wait; the signal comes during it. The retry asks
    again and answers 503 before ``execute_retry_page``: no cell was reserved and no number held,
    so there is nothing to release (a process that died in that undo would have left held
    numbers). Counter-test: take the ask out and ``execute_retry_page`` is entered."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        jobs = await _job_count()
        entered: list[str] = []
        real = print_service.execute_retry_page

        async def watched(*args: Any, **kwargs: Any) -> Any:
            entered.append("execute_retry_page")
            return await real(*args, **kwargs)

        monkeypatch.setattr(print_service, "execute_retry_page", watched)

        async def stop(_request: httpx.Request) -> None:
            env.archive.on_list = None
            env.rig.app.state.print_queue.begin_drain()

        env.archive.on_list = stop

        response = await _retry(env, page["job_id"])

        assert response.status_code == 503, response.text
        assert _code(response) == "hub_stopping"
        assert entered == [], "the retry went on to reserve after the signal"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {}


async def test_a_changed_resolution_is_refused_before_paperless_is_asked(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fit of the stored labels at the printer's dpi now is a cheap refusal that needs no
    request (review of Task 28b2, N5): it comes with the other cheap ones, before Paperless."""
    from app.asn.labels import AsnLabelDoesNotFitError

    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        jobs = await _job_count()
        before = len(env.archive.requests)

        def refuse(*_args: Any, **_kwargs: Any) -> None:
            raise AsnLabelDoesNotFitError("qr", "ASN00107")

        monkeypatch.setattr(print_service, "_check_retry_fits", refuse)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 422 and code_of(response) == "asn_label_qr_too_small"
        assert len(env.archive.requests) == before, "Paperless was asked before the cheap refusal"
        await _nothing_was_written(jobs)


async def test_cells_that_are_not_the_pages_own_are_refused_and_leave_nothing(
    router: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``asn_cells_differ`` is a defence that should never be reached (the reservation takes
    exactly the page's cells): here the callback is shown cells with other numbers, and the
    whole reservation is rolled back (review of Task 28b2, N4)."""
    async with job_rig(router) as env:
        _previewed, page = await _failed_page(env)
        jobs = await _job_count()
        real = asn_job._asn_cells

        def other_numbers(pages: Any) -> Any:
            return [(p, number + 1, cell) for p, number, cell in real(pages)]

        monkeypatch.setattr(asn_job, "_asn_cells", other_numbers)

        response = await _retry(env, page["job_id"])

        assert response.status_code == 409, response.text
        assert response.json()["detail"]["error_detail"]["reason"] == "asn_cells_differ"
        await _nothing_was_written(jobs)
        assert await states_of("archive") == {}


@pytest.mark.parametrize("n", [2, 4])
async def test_parallel_retries_of_one_failed_page_have_one_winner_that_owns_the_numbers(
    router: Any, n: int
) -> None:
    """All ``n`` retries have asked Paperless before any reserves (a barrier on the list request):
    exactly one is created, the others are ``cells_taken`` or ``asn_number_taken``, one
    reservation row per number belongs to the winner, and each ASN cell exists once."""
    async with job_rig(router) as env:
        previewed, page = await _failed_page(env)
        barrier = asyncio.Barrier(n)

        async def meet(request: httpx.Request) -> None:
            if "archive_serial_number__gte" in str(request.url):
                async with asyncio.timeout(HANG_BOUND_S):
                    await barrier.wait()

        env.archive.on_list = meet

        responses = await asyncio.gather(*(_retry(env, page["job_id"]) for _ in range(n)))

        assert sorted(r.status_code for r in responses) == [201] + [409] * (n - 1), [
            r.text for r in responses
        ]
        losers = [r for r in responses if r.status_code == 409]
        assert {code_of(r) for r in losers} <= {"cells_taken", "asn_number_taken"}
        winner = next(r for r in responses if r.status_code == 201).json()["id"]
        for number in previewed:
            row = await reservation_of("archive", number)
            assert row is not None and str(row.job_id) == winner
        states = await states_of("archive")
        assert sorted(states) == sorted(previewed), "one row per number"
        assert set(states.values()) <= {"pending", "printed"}
        asn_cells = [c for c in await _cells() if c.source == "paperless-asn"]
        assert sorted(c.cell_no for c in asn_cells) == sorted(page["cells"])
