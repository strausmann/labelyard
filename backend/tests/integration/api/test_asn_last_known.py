# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The numbers page while Paperless is down: the last known numbers (1.9.0 P4, #151, Task 28a).

Mockup p4-07b (``down``) shows the numbers of the last check with their time. ``GET /asn/numbers``
still answers 502 ``integration_lookup_failed`` with the fixed text; its ``error_detail`` carries
``last_known`` (the numbers answer and ``read_at``), or ``null`` when there is none. The hub's own
held numbers are read from the database each time, so a number the hub holds by now is never shown
as free, and nothing but the numbers page reads the memory (``unit/api/test_asn_last_known_guard``).
Every host, token and number is invented.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from app.asn.errors import ERRORS

from tests.integration.api.asn_support import (
    CANARY,
    CONNECTIONS,
    HOST_B,
    HOST_C,
    OTHER,
    Archive,
    make_connection,
    make_series,
    seed_reservation,
    serve,
    states_of,
)
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio

NUMBERS = "/api/v1/asn/numbers"
LOW, HIGH = 20001, 20100


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


class Setup:
    def __init__(self, hub: Hub, admin: dict[str, str], printer: dict[str, str]) -> None:
        self.hub, self.admin, self.printer = hub, admin, printer
        self.series_id = ""
        self.archive = Archive()

    async def numbers(self, mode: str = "fill_gaps", count: int = 20) -> httpx.Response:
        query = {"connection": "archive", "series": self.series_id, "mode": mode}
        query["count"] = str(count)
        return await self.hub.client.get(NUMBERS, params=query, headers=self.printer)

    def go_down(self) -> None:
        """Paperless stops answering after the 30 s cache of the client ran out."""
        self.archive.network_error = True
        self.hub.app.state.paperless_connections.client("archive")._cached.clear()

    async def read_once(self) -> dict[str, Any]:
        """One complete read while Paperless answers; the body of the live answer."""
        response = await self.numbers()
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body


async def _setup(hub: Hub, router: respx.MockRouter) -> Setup:
    admin = await hub.make_key("admin")
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B)
    setup = Setup(hub, admin, printer)
    series = await make_series(
        hub, admin, "archive", marker="GEM", range_from=LOW, range_to=HIGH, padding=5
    )
    setup.series_id = series["id"]
    setup.archive.numbers = set(range(LOW, LOW + 8)) - {LOW + 4}
    serve(router, HOST_B, setup.archive)
    return setup


def _detail(response: httpx.Response) -> dict[str, Any]:
    detail: dict[str, Any] = response.json()["detail"]
    return detail


# ------------------------------------------------------------------- what the page is given
async def test_a_down_paperless_answers_the_last_known_numbers_with_the_time_of_the_read(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    before = datetime.now(UTC)
    live = await s.read_once()
    after = datetime.now(UTC)
    s.go_down()
    response = await s.numbers()
    assert response.status_code == 502
    detail = _detail(response)
    assert detail["error_code"] == "integration_lookup_failed"
    assert detail["error_message"] == ERRORS["integration_lookup_failed"][1]  # the fixed text
    known = detail["error_detail"]["last_known"]
    read_at = datetime.fromisoformat(known["read_at"])
    assert before <= read_at <= after  # when the hub got the read, in UTC
    assert known["numbers"] == live  # the same answer, with its own typed fields
    assert HOST_B not in response.text and CANARY not in response.text


async def test_without_a_complete_read_last_known_is_null_and_the_text_stays_fixed(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.go_down()
    response = await s.numbers()
    assert response.status_code == 502
    assert _detail(response)["error_detail"] == {"last_known": None}
    assert _detail(response)["error_message"] == ERRORS["integration_lookup_failed"][1]


async def test_the_count_of_the_request_shapes_the_last_known_free_list(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    s.go_down()
    known = _detail(await s.numbers(count=3))["error_detail"]["last_known"]["numbers"]
    assert known["free"] == {"runs": [{"first": LOW + 4, "last": LOW + 4}], "open_from": LOW + 8}
    known_one = _detail(await s.numbers(count=1))["error_detail"]["last_known"]["numbers"]
    assert known_one["free"] == {"runs": [{"first": LOW + 4, "last": LOW + 4}], "open_from": None}


async def test_continue_has_no_last_known_because_it_reads_only_one_row(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    s.go_down()
    response = await s.numbers(mode="continue")
    assert response.status_code == 502
    assert _detail(response)["error_detail"] == {"last_known": None}


# ------------------------------------------------- what the hub holds is never read from memory
async def test_a_number_the_hub_holds_by_now_is_never_shown_as_free(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    live = await s.read_once()
    assert live["free"]["runs"] == [{"first": LOW + 4, "last": LOW + 4}]
    await seed_reservation("archive", s.series_id, LOW + 4, "printed")  # a job took the gap since
    await seed_reservation("archive", s.series_id, LOW + 8, "pending")  # and the first free one
    s.go_down()
    known = _detail(await s.numbers())["error_detail"]["last_known"]["numbers"]
    assert known["free"]["runs"] == []  # the gap is held now
    assert known["free"]["open_from"] == LOW + 9  # the open end starts after the held ones
    assert known["counts"]["printed"] == 2
    assert known["counts"]["assigned"] == live["counts"]["assigned"]  # Paperless side: as read


async def test_showing_the_last_known_numbers_writes_nothing(
    hub: Hub, router: respx.MockRouter
) -> None:
    """A live read closes a printed number that Paperless holds as ``seen``; a memory is not
    Paperless and closes nothing, so the page never changes a row on its word."""
    s = await _setup(hub, router)
    await s.read_once()
    await seed_reservation("archive", s.series_id, LOW + 1, "printed")  # LOW + 1 is in the read
    s.go_down()
    response = await s.numbers()
    assert response.status_code == 502
    assert await states_of("archive") == {LOW + 1: "printed"}  # not "seen"


async def test_a_number_released_since_is_free_again_in_the_last_known_numbers(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await seed_reservation("archive", s.series_id, LOW + 4, "printed")
    live = await s.read_once()
    assert live["free"]["runs"] == []
    released = await hub.client.post(
        f"{CONNECTIONS}/archive/numbers/{LOW + 4}/release",
        json={"confirm_label_destroyed": True},
        headers=s.printer,
    )
    assert released.status_code == 200, released.text
    s.go_down()
    known = _detail(await s.numbers())["error_detail"]["last_known"]["numbers"]
    assert known["free"]["runs"] == [{"first": LOW + 4, "last": LOW + 4}]  # the database says so


# ---------------------------------------------------------------- what drops the memory
async def test_a_changed_address_drops_the_last_known_numbers(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    moved = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"url": HOST_C, "token": OTHER}, headers=s.admin
    )
    assert moved.status_code == 200, moved.text
    router.route(host=HOST_C.removeprefix("https://")).mock(side_effect=httpx.ConnectError("down"))
    response = await s.numbers()
    assert response.status_code == 502
    assert _detail(response)["error_detail"] == {"last_known": None}


async def test_a_changed_token_drops_the_last_known_numbers(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    changed = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"token": OTHER}, headers=s.admin
    )
    assert changed.status_code == 200, changed.text
    s.go_down()
    assert _detail(await s.numbers())["error_detail"] == {"last_known": None}


async def test_a_changed_range_drops_the_last_known_numbers(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    changed = await hub.client.patch(
        f"{CONNECTIONS}/archive/series/{s.series_id}",
        json={"range_to": HIGH + 50},
        headers=s.admin,
    )
    assert changed.status_code == 200, changed.text
    s.go_down()
    assert _detail(await s.numbers())["error_detail"] == {"last_known": None}


async def test_a_rename_and_a_marker_edit_keep_the_numbers_and_show_the_new_text(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    one = await hub.client.patch(
        f"{CONNECTIONS}/archive", json={"name": "Renamed", "prefix": "AS"}, headers=s.admin
    )
    two = await hub.client.patch(
        f"{CONNECTIONS}/archive/series/{s.series_id}", json={"marker": "ABC"}, headers=s.admin
    )
    assert one.status_code == two.status_code == 200
    s.go_down()
    known = _detail(await s.numbers())["error_detail"]["last_known"]["numbers"]
    assert known["head"] == "AS-ABC-"  # the text follows the series now, the numbers are the read
    assert known["counts"]["assigned"] == 7


async def test_a_deleted_series_and_a_deleted_connection_leave_nothing_behind(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    holder = hub.app.state.paperless_connections
    assert len(holder.last_known) == 1
    gone = await hub.client.delete(f"{CONNECTIONS}/archive/series/{s.series_id}", headers=s.admin)
    assert gone.status_code == 204
    assert len(holder.last_known) == 0  # freed, not only unreachable
    again = await make_series(
        hub, s.admin, "archive", marker="GEM", range_from=LOW, range_to=HIGH, padding=5
    )
    s.series_id = again["id"]
    await s.read_once()
    series = await hub.client.get(f"{CONNECTIONS}/archive/series", headers=s.admin)
    for row in series.json():
        await hub.client.delete(f"{CONNECTIONS}/archive/series/{row['id']}", headers=s.admin)
    removed = await hub.client.delete(f"{CONNECTIONS}/archive", headers=s.admin)
    assert removed.status_code == 204, removed.text
    assert len(holder.last_known) == 0


# ---------------------------------------------- display only: nothing else reads it, nothing writes
async def test_the_other_routes_stay_at_502_with_no_numbers_and_change_nothing(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await seed_reservation(
        "archive", s.series_id, LOW + 20, "printed", age=timedelta(days=60), sheet_code="S-1"
    )
    await s.read_once()
    s.go_down()
    summary = await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    lost = await hub.client.post(
        f"{CONNECTIONS}/archive/numbers/{LOW + 20}/lost", headers=s.printer
    )
    release = await hub.client.post(
        f"{CONNECTIONS}/archive/numbers/{LOW + 20}/release",
        json={"confirm_label_destroyed": True},
        headers=s.printer,
    )
    for response in (summary, lost, release):
        assert response.status_code == 502
        assert _detail(response)["error_detail"] is None  # no `last_known` anywhere else
    assert await states_of("archive") == {LOW + 20: "printed"}


async def test_a_read_that_works_never_answers_from_the_memory(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.read_once()
    s.archive.numbers |= {LOW + 4}  # a document took the gap since
    hub.app.state.paperless_connections.client("archive")._cached.clear()  # not the memory
    live = await s.read_once()
    assert live["free"]["runs"] == []
    assert live["counts"]["assigned"] == 8
