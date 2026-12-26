# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN numbers API (1.9.0 P4, #151, Task 27, spec 10.2, 10.3, 10.5, 10.7; ADR 0082).

``GET /numbers`` (counts, the free list of a mode, the stale list), the series summary, and the
two actions on one number, mark lost and the confirmed release. Paperless is a fake that holds a
set of numbers and answers the filters of the read client; every host, token and number is
invented. What lost and release answer for each of the five states is one table
(``STATE_TABLE``); the same table is in ADR 0082's neighbour page ``using/asn-labels.mdx``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import app.asn.service as service
import app.integrations.paperless.client as client_module
import httpx
import pytest
import pytest_asyncio
import respx
from app.asn.errors import ERRORS
from app.integrations.paperless.client import TooManyRangesError
from app.models.asn import AsnReservation
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.helpers.bounds import HANG_BOUND_S
from tests.integration.api.asn_support import (
    CANARY,
    CONNECTIONS,
    HOST_A,
    HOST_B,
    Archive,
    configure_default,
    make_connection,
    make_series,
    reservation_of,
    seed_reservation,
    serve,
    states_of,
)
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio

NUMBERS = "/api/v1/asn/numbers"
LOW, HIGH = 20001, 20100  # the range of the series most tests use: 100 numbers


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


@pytest.fixture
def router() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def _code(response: httpx.Response) -> str:
    return str(response.json()["detail"]["error_code"])


class Setup:
    """A hub with the connection ``archive`` (a fake Paperless) and one series of 100 numbers."""

    def __init__(self, hub: Hub, admin: dict[str, str], printer: dict[str, str]) -> None:
        self.hub, self.admin, self.printer = hub, admin, printer
        self.series_id = ""
        self.archive = Archive()

    async def numbers(
        self,
        *,
        mode: str = "fill_gaps",
        count: int | None = None,
        key: dict[str, str] | None = None,
    ) -> httpx.Response:
        query = {"connection": "archive", "series": self.series_id, "mode": mode}
        if count is not None:
            query["count"] = str(count)
        return await self.hub.client.get(NUMBERS, params=query, headers=key or self.printer)

    def url(self, number: int, action: str, connection: str = "archive") -> str:
        return f"{CONNECTIONS}/{connection}/numbers/{number}/{action}"

    async def lost(self, number: int) -> httpx.Response:
        return await self.hub.client.post(self.url(number, "lost"), headers=self.printer)

    async def release(self, number: int, body: dict[str, Any] | None = None) -> httpx.Response:
        sent = {"confirm_label_destroyed": True} if body is None else body
        return await self.hub.client.post(
            self.url(number, "release"), json=sent, headers=self.printer
        )

    async def reserve(self, number: int, state: str = "printed", **extra: Any) -> None:
        await seed_reservation("archive", self.series_id, number, state, **extra)


async def _setup(hub: Hub, router: respx.MockRouter, **connection: Any) -> Setup:
    admin = await hub.make_key("admin")
    printer = await hub.make_key("print")
    await make_connection(hub, admin, "archive", HOST_B, **connection)
    setup = Setup(hub, admin, printer)
    series = await make_series(
        hub, admin, "archive", marker="GEM", range_from=LOW, range_to=HIGH, padding=5
    )
    setup.series_id = series["id"]
    serve(router, HOST_B, setup.archive)
    return setup


# ------------------------------------------------------------------------------- the counts
async def test_counts_of_four_sets_for_one_series_range(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, LOW + 10)) - {LOW + 4} | {5}  # 5 lies outside the range
    for number in (LOW + 10, LOW + 11, LOW + 12):
        await s.reserve(number, "printed")
    await s.reserve(LOW + 13, "pending")
    await s.reserve(LOW + 14, "lost")
    await s.reserve(LOW + 15, "lost")
    await s.reserve(LOW + 16, "seen")  # its document is gone from Paperless
    await s.reserve(LOW + 17, "released")  # free again
    response = await s.numbers()
    assert response.status_code == 200
    body = response.json()
    assert body["counts"] == {
        "assigned": 10,
        "printed": 4,
        "lost": 2,
        "free": 84,
        "gaps": 1,  # LOW + 4: the free numbers below the highest taken one (LOW + 16)
        "printed_sheets": 0,  # none of the four rows names a sheet
    }
    assert (body["state"], body["head"], body["padding"]) == ("ready", "ASN-GEM-", 5)
    assert body["free"] == {"runs": [{"first": LOW + 4, "last": LOW + 4}], "open_from": LOW + 17}
    counts = body["counts"]
    four = (counts["assigned"], counts["printed"], counts["lost"], counts["free"])
    assert sum(four) == HIGH - LOW + 1  # four sets, no overlap, nothing missing


async def test_counts_are_per_connection(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    await configure_default(hub, s.admin, HOST_A)
    default = serve(router, HOST_A, Archive(numbers=set(range(1, 6))))
    other = await make_series(hub, s.admin, "default", range_from=1, range_to=50, padding=5)
    mine = await make_series(hub, s.admin, "archive", name="Low", range_from=1, range_to=50)
    s.archive.numbers = set(range(1, 11))
    await seed_reservation("default", other["id"], 20, "printed")
    await seed_reservation("archive", mine["id"], 21, "lost")  # the same integers, two spaces

    def query(connection: str, series: str) -> dict[str, str]:
        return {"connection": connection, "series": series}

    a = (
        await hub.client.get(NUMBERS, params=query("default", other["id"]), headers=s.printer)
    ).json()
    b = (
        await hub.client.get(NUMBERS, params=query("archive", mine["id"]), headers=s.printer)
    ).json()
    four = ("assigned", "printed", "lost", "free")
    assert {k: a["counts"][k] for k in four} == {
        "assigned": 5,
        "printed": 1,
        "lost": 0,
        "free": 44,
    }
    assert {k: b["counts"][k] for k in four} == {
        "assigned": 10,
        "printed": 0,
        "lost": 1,
        "free": 39,
    }
    assert (a["highest"], b["highest"]) == (20, 21)  # the same integers, two spaces
    assert default.lists() and s.archive.lists()  # each read its own Paperless


async def test_a_series_of_another_connection_is_not_found(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await configure_default(hub, s.admin, HOST_A)
    response = await hub.client.get(
        NUMBERS, params={"connection": "default", "series": s.series_id}, headers=s.printer
    )
    assert (response.status_code, _code(response)) == (404, "asn_series_not_found")
    unknown = await hub.client.get(
        NUMBERS, params={"connection": "nowhere", "series": s.series_id}, headers=s.printer
    )
    assert (unknown.status_code, _code(unknown)) == (404, "paperless_connection_not_found")


# ---------------------------------------------------------------------------- printed -> seen
async def test_printed_number_found_in_paperless_becomes_seen_on_the_numbers_read(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW + 1}
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60), sheet_code="S-1", cell_no=3)
    await s.reserve(LOW + 2, "printed", age=timedelta(days=60), sheet_code="S-1", cell_no=4)
    body = (await s.numbers()).json()
    assert (await states_of("archive")) == {LOW + 1: "seen", LOW + 2: "printed"}
    assert body["counts"]["assigned"] == 1 and body["counts"]["printed"] == 1
    assert [row["number"] for row in body["stale"]] == [LOW + 2]  # the scanned one is not stale
    assert body["reconciled"] is True


async def test_the_numbers_read_twice_writes_the_seen_state_once(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW + 1}
    await s.reserve(LOW + 1, "printed")
    await s.numbers()
    first = await reservation_of("archive", LOW + 1)
    assert first is not None and first.state == "seen"
    await s.numbers()
    again = await reservation_of("archive", LOW + 1)
    assert again is not None
    assert (again.state, again.state_changed_at) == ("seen", first.state_changed_at)


async def test_seen_number_whose_document_was_deleted_stays_held(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set()  # the document was deleted in Paperless
    await s.reserve(LOW + 3, "seen")
    fill = (await s.numbers(count=5)).json()
    assert fill["free"]["runs"] == [{"first": LOW, "last": LOW + 2}]  # LOW + 3 is held, not free
    assert fill["free"]["open_from"] == LOW + 4
    assert fill["counts"]["assigned"] == 1  # a seen number counts as assigned
    cont = (await s.numbers(mode="continue", count=3)).json()
    assert cont["free"]["open_from"] == LOW + 4  # and it is the highest, so continue starts above
    assert (await states_of("archive")) == {LOW + 3: "seen"}


async def test_the_continue_read_does_not_close_numbers_and_says_so(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW + 1}
    await s.reserve(LOW + 1, "printed")
    body = (await s.numbers(mode="continue")).json()
    assert body["reconciled"] is False  # only the highest row was read: nothing to compare with
    assert (await states_of("archive")) == {LOW + 1: "printed"}
    assert (body["counts"]["assigned"], body["counts"]["free"]) == (None, None)


# ------------------------------------------------------------------------------- the free list
async def test_free_list_for_each_mode(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, LOW + 10)) - {LOW + 3, LOW + 4}
    await s.reserve(LOW + 10, "lost")
    fill = (await s.numbers(mode="fill_gaps", count=6)).json()
    cont = (await s.numbers(mode="continue", count=6)).json()
    assert fill["free"] == {"runs": [{"first": LOW + 3, "last": LOW + 4}], "open_from": LOW + 11}
    assert cont["free"] == {"runs": [], "open_from": LOW + 11}  # gaps are not looked at
    for body in (fill, cont):
        assert set(body) == {
            "state",
            "mode",
            "reconciled",
            "exhausted",
            "counts",
            "highest",
            "lost_numbers",
            "free",
            "head",
            "padding",
            "stale",
            "stale_total",
            "stale_days",
            "checked_at",
        }  # typed fields: no sentence for the frontend to parse
    assert (fill["mode"], cont["mode"]) == ("fill_gaps", "continue")
    # N8: when the read of the assigned numbers began; `continue` reads none, so it has no time
    assert cont["checked_at"] is None
    started = datetime.fromisoformat(fill["checked_at"])
    assert started.tzinfo is not None and abs(datetime.now(UTC) - started) < timedelta(minutes=5)


async def test_a_count_that_stays_inside_the_gaps_has_no_open_tail(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, LOW + 20)) - {LOW + 3, LOW + 9, LOW + 15}
    body = (await s.numbers(count=2)).json()
    assert body["free"] == {
        "runs": [{"first": LOW + 3, "last": LOW + 3}, {"first": LOW + 9, "last": LOW + 9}],
        "open_from": None,
    }


async def test_exhausted_is_computed_per_mode(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, HIGH + 1)) - {LOW + 2}  # one gap, nothing above the highest
    fill = (await s.numbers(mode="fill_gaps", count=5)).json()
    cont = (await s.numbers(mode="continue", count=5)).json()
    assert fill["exhausted"] is False
    assert fill["free"] == {"runs": [{"first": LOW + 2, "last": LOW + 2}], "open_from": None}
    assert cont["exhausted"] is True  # used up for continue, though fill gaps still finds a gap
    assert cont["free"] == {"runs": [], "open_from": None}


async def test_a_range_without_a_free_number_is_exhausted_in_both_modes(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, HIGH + 1))
    for mode in ("fill_gaps", "continue"):
        body = (await s.numbers(mode=mode)).json()
        assert body["exhausted"] is True and body["free"]["runs"] == []


async def test_lost_number_never_in_later_free_list(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, LOW + 5)) | {LOW + 7}
    await s.reserve(LOW + 5, "printed")
    await s.reserve(LOW + 6, "printed")
    assert (await s.lost(LOW + 5)).status_code == 200
    for mode in ("fill_gaps", "continue"):
        body = (await s.numbers(mode=mode, count=50)).json()
        runs = [(r["first"], r["last"]) for r in body["free"]["runs"]]
        assert all(not first <= LOW + 5 <= last for first, last in runs)
    cont = (await s.numbers(mode="continue", count=3)).json()
    assert cont["free"]["open_from"] == LOW + 8  # starts above the highest, the lost one counts


async def test_continue_free_list_reads_only_the_highest_row_even_over_the_cap(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "ASSIGNED_CAP", 20)
    s.archive.numbers = set(range(LOW, LOW + 60))  # three times the cap
    body = await s.numbers(mode="continue", count=3)
    assert body.status_code == 200
    assert body.json()["free"]["open_from"] == LOW + 60
    lists = s.archive.lists()
    assert len(lists) == 1  # one request, not the whole set
    params = lists[0].url.params
    assert (params["ordering"], params["page_size"]) == ("-archive_serial_number", "2")
    over = await s.numbers(mode="fill_gaps")  # the full read refuses what it must not truncate
    assert (over.status_code, _code(over)) == (422, "asn_too_many_documents")


async def test_paperless_over_cap_is_422(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "ASSIGNED_CAP", 20)
    s.archive.numbers = set(range(LOW, LOW + 21))
    response = await s.numbers()
    assert (response.status_code, _code(response)) == (422, "asn_too_many_documents")
    assert response.json()["detail"]["error_message"] == ERRORS["asn_too_many_documents"][1]
    summary = await s.hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    assert (summary.status_code, _code(summary)) == (422, "asn_too_many_documents")


# ------------------------------------------------------------------------------- stale list
async def test_stale_list_shows_sheet_and_cell_after_days(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(
        LOW + 1,
        "printed",
        age=timedelta(days=45),
        sheet_code="L4731REV-0007",
        cell_no=12,
        sheet_id=uuid4(),
    )
    await s.reserve(
        LOW + 2, "printed", age=timedelta(days=12), sheet_code="L4731REV-0007", cell_no=13
    )
    body = (await s.numbers()).json()
    assert body["stale_days"] == 30 and body["stale_total"] == 1
    row = await reservation_of("archive", LOW + 1)
    assert row is not None
    printed_at = body["stale"][0].pop("printed_at")  # the calendar date the mockup draws
    assert body["stale"] == [
        {
            "number": LOW + 1,
            "sheet_code": "L4731REV-0007",
            "cell": 12,
            "days": 45,
            "reason": "not_scanned",  # its sheet is gone: the cells say nothing, the days decide
        }
    ]
    assert printed_at == row.state_changed_at.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


async def test_the_stale_days_are_those_of_the_connection(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router, stale_days=10)
    await s.reserve(LOW + 2, "printed", age=timedelta(days=12), sheet_code="S-9", cell_no=1)
    body = (await s.numbers()).json()
    assert body["stale_days"] == 10
    assert [row["number"] for row in body["stale"]] == [LOW + 2]


async def test_a_purged_sheet_is_still_named_in_the_stale_list(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(
        LOW + 1,
        "printed",
        age=timedelta(days=50),
        sheet_code="L4731REV-0003",
        cell_no=8,
        sheet_id=None,
    )
    body = (await s.numbers()).json()
    assert body["stale"][0]["sheet_code"] == "L4731REV-0003" and body["stale"][0]["cell"] == 8


# ------------------------------------------------------------------------- the series summary
async def test_series_summary_has_typed_next_free_and_exhausted(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    full = await make_series(
        hub, s.admin, "archive", name="Full", marker="F", range_from=300, range_to=302, padding=4
    )
    one_gap = await make_series(
        hub, s.admin, "archive", name="Gap", marker="G", range_from=500, range_to=509, padding=4
    )
    s.archive.numbers = {300, 301, 302} | (set(range(500, 510)) - {502})
    response = await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    assert response.status_code == 200
    by_id = {row["series_id"]: row for row in response.json()}
    assert by_id[full["id"]] == {
        "series_id": full["id"],
        "state": "ready",
        "next_free": None,
        "exhausted": True,
        "continue_exhausted": True,
        "free_count": 0,
        "gaps": 0,
        "highest": 302,
    }
    assert by_id[one_gap["id"]] == {
        "series_id": one_gap["id"],
        "state": "ready",
        "next_free": 502,
        "exhausted": False,
        "continue_exhausted": True,
        "free_count": 1,
        "gaps": 1,  # the picker line "1 free gap below the highest number" (p4-07d)
        "highest": 509,
    }  # nothing above the highest, but a gap below it
    assert by_id[s.series_id] == {
        "series_id": s.series_id,
        "state": "ready",
        "next_free": LOW,
        "exhausted": False,
        "continue_exhausted": False,
        "free_count": 100,
        "gaps": 0,
        "highest": None,  # nothing taken: the whole range is the open tail
    }
    assert [row["series_id"] for row in response.json()] == [full["id"], one_gap["id"], s.series_id]


async def test_series_summary_closes_printed_numbers_too(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW}
    await s.reserve(LOW, "printed")
    await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    assert await states_of("archive") == {LOW: "seen"}


async def test_series_summary_of_a_connection_without_series_is_empty(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await make_connection(hub, s.admin, "second", "https://paperless-c.example.invalid")
    empty = await hub.client.get(f"{CONNECTIONS}/second/series/summary", headers=s.printer)
    assert (empty.status_code, empty.json()) == (200, [])
    missing = await hub.client.get(f"{CONNECTIONS}/nowhere/series/summary", headers=s.printer)
    assert (missing.status_code, _code(missing)) == (404, "paperless_connection_not_found")


# ------------------------------------------------------------------- the reading rules (22)
class _Gate:
    """Counts the gate slots taken, and the most taken at once."""

    def __init__(self) -> None:
        self.entered = 0
        self.now = 0
        self.most = 0

    async def __aenter__(self) -> None:
        self.entered += 1
        self.now += 1
        self.most = max(self.most, self.now)

    async def __aexit__(self, *_exc: object) -> None:
        self.now -= 1


async def test_every_paperless_read_takes_a_gate_slot_and_one_deadline(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    gate = _Gate()
    monkeypatch.setattr(client_module, "lookup_gate", lambda: gate)
    s.archive.numbers = set(range(LOW, LOW + 40))
    await s.reserve(LOW + 50, "printed")
    assert (await s.numbers()).status_code == 200  # the range read
    assert (await s.numbers(mode="continue")).status_code == 200  # the highest row
    assert (await s.lost(LOW + 50)).status_code == 200  # the check of exactly that number
    paperless = [r for r in s.archive.requests if r.url.path.startswith("/api/documents/")]
    assert len(paperless) == len(s.archive.lists()) + 1  # `continue` also asks next_asn
    assert gate.entered == len(paperless)  # one slot per request, none without one
    assert gate.entered >= 3 and gate.most == 1


async def test_a_numbers_request_over_a_slow_read_answers_reading_and_the_repeat_gets_the_result(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "ASN_READ_WAIT_S", 0.2)
    release = asyncio.Event()

    async def hold(_request: httpx.Request) -> None:
        await release.wait()

    s.archive.numbers = {LOW}
    s.archive.on_list = hold
    first = await s.numbers()
    assert (first.status_code, first.json()) == (202, {"state": "reading"})
    assert first.headers["retry-after"] == "5"  # the client does not hard-code a polling interval
    release.set()
    second = await s.numbers()
    assert second.status_code == 200 and second.json()["counts"]["assigned"] == 1
    assert len(s.archive.lists()) == 1  # the repeat joined the running read or took its result


async def test_the_summary_answers_reading_too(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    other = await make_series(
        hub, s.admin, "archive", name="B", marker="B", range_from=500, range_to=600, padding=4
    )
    monkeypatch.setattr(service, "ASN_READ_WAIT_S", 0.2)
    release = asyncio.Event()

    async def hold(_request: httpx.Request) -> None:
        await release.wait()

    s.archive.on_list = hold
    first = await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    assert first.status_code == 202
    assert first.headers["retry-after"] == "5"
    rows = first.json()
    assert {row["state"] for row in rows} == {"reading"}  # the ones it did not reach, too
    assert {row["series_id"] for row in rows} == {s.series_id, other["id"]}
    assert all(row["next_free"] is None and row["free_count"] is None for row in rows)
    # a series nobody has read says nothing: not "not exhausted", which a picker would believe
    for field in ("exhausted", "continue_exhausted", "gaps", "highest"):
        assert all(row[field] is None for row in rows), field
    release.set()
    again = await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    assert again.status_code == 200 and {row["state"] for row in again.json()} == {"ready"}


async def test_a_cancelled_numbers_request_does_not_stop_the_read(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    release = asyncio.Event()
    started = asyncio.Event()

    async def hold(_request: httpx.Request) -> None:
        started.set()
        await release.wait()

    s.archive.numbers = {LOW, LOW + 1}
    s.archive.on_list = hold
    request = asyncio.create_task(s.numbers())
    async with asyncio.timeout(HANG_BOUND_S):
        await started.wait()
    request.cancel()  # a closed browser tab, a proxy timeout
    with contextlib.suppress(asyncio.CancelledError):
        await request
    release.set()
    again = await s.numbers()
    assert again.status_code == 200 and again.json()["counts"]["assigned"] == 2
    assert len(s.archive.lists()) == 1  # no second read: the first went on and filled the cache


async def test_the_batch_deadline_does_not_cancel_the_read(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.services.lookup_gate as gate_module

    s = await _setup(hub, router)
    monkeypatch.setattr(gate_module, "batch_deadline_s", lambda: 0.05)

    async def slow(_request: httpx.Request) -> None:
        await asyncio.sleep(0.4)  # eight times the batch deadline

    s.archive.numbers = {LOW}
    s.archive.on_list = slow
    response = await s.numbers()
    assert response.status_code == 200 and response.json()["counts"]["assigned"] == 1


async def test_series_summary_reads_connections_one_after_the_other(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await configure_default(hub, s.admin, HOST_A)
    await make_series(hub, s.admin, "default", range_from=1, range_to=50, padding=5)
    await make_series(hub, s.admin, "archive", name="B", marker="B", range_from=500, range_to=600)
    default = serve(router, HOST_A, Archive(numbers={1, 2}))
    inflight = {"now": 0, "most": 0}

    async def slow(_request: httpx.Request) -> None:
        inflight["now"] += 1
        inflight["most"] = max(inflight["most"], inflight["now"])
        await asyncio.sleep(0.05)
        inflight["now"] -= 1

    s.archive.on_list = default.on_list = slow
    answers = await asyncio.gather(
        hub.client.get(f"{CONNECTIONS}/default/series/summary", headers=s.printer),
        hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer),
    )
    assert [a.status_code for a in answers] == [200, 200]
    assert len(default.lists()) == 1 and len(s.archive.lists()) == 2  # one range read per series
    assert inflight["most"] == 1  # never two reads at once, within or across connections


async def test_a_busy_client_answers_asn_busy_not_paperless_did_not_answer(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)

    async def busy(self: Any, **_kw: Any) -> frozenset[int]:
        raise TooManyRangesError("too many")

    monkeypatch.setattr(client_module.PaperlessClient, "assigned_asns", busy)
    response = await s.numbers()
    assert (response.status_code, _code(response)) == (409, "asn_busy")
    assert response.headers["retry-after"] == "5"
    assert "did not answer" not in response.text


async def test_no_transaction_and_no_write_lock_is_held_while_paperless_is_read(
    hub: Hub, router: respx.MockRouter
) -> None:
    import app.db.engine as engine_module
    from app.repositories.write_lock import write_transaction

    s = await _setup(hub, router)
    seen: list[tuple[int, bool]] = []

    async def probe(_request: httpx.Request) -> None:
        pool: Any = engine_module.engine.sync_engine.pool
        free = True
        try:
            # A held lock would stay held until this probe returns (the read is held by it), so the
            # bound only has to be finite; it is no claim about how fast the lock is taken.
            async with asyncio.timeout(HANG_BOUND_S):
                async with engine_module.async_session() as other, write_transaction(other):
                    await other.rollback()
        except TimeoutError:
            free = False
        seen.append((int(pool.checkedout()), free))

    await make_series(hub, s.admin, "archive", name="B", marker="B", range_from=500, range_to=600)
    s.archive.numbers = {LOW}
    s.archive.on_list = probe
    await s.reserve(LOW + 5, "printed")
    await s.numbers()  # the range read of the first series
    await s.numbers(mode="continue")  # the highest row
    await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)  # series B
    await s.lost(LOW + 5)  # the check of exactly that number
    assert len(seen) == 4  # each of them asked Paperless once (the first series is cached)
    assert all(checked_out == 0 and lock_free for checked_out, lock_free in seen), seen


# ----------------------------------------------------------------- Paperless unavailable (502)
@pytest.mark.parametrize("failure", ["status", "network"])
async def test_paperless_down_is_502_fixed_text_and_nothing_changes(
    hub: Hub, router: respx.MockRouter, failure: str
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    if failure == "status":
        s.archive.status = 500
    else:
        s.archive.network_error = True
    for response in (
        await s.numbers(),
        await s.numbers(mode="continue"),
        await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer),
    ):
        assert response.status_code == 502
        assert _code(response) == "integration_lookup_failed"
        assert response.json()["detail"]["error_message"] == ERRORS["integration_lookup_failed"][1]
        assert HOST_B not in response.text and CANARY not in response.text
    assert await states_of("archive") == {LOW + 1: "printed"}


# ---------------------------------------------------------------------- the two actions
#: (state, action) -> (status, error code or "", state afterwards). One row for each of the five
#: states and each action; the page ``using/asn-labels.mdx`` and ADR 0082 give the reasons.
STATE_TABLE = {
    ("pending", "lost"): (409, "asn_number_state_conflict", "pending"),
    ("pending", "release"): (409, "asn_number_state_conflict", "pending"),
    ("printed", "lost"): (200, "", "lost"),
    ("printed", "release"): (200, "", "released"),
    ("seen", "lost"): (409, "asn_number_state_conflict", "seen"),
    ("seen", "release"): (409, "asn_number_state_conflict", "seen"),
    ("lost", "lost"): (200, "", "lost"),  # the same action again: safe, nothing changes
    ("lost", "release"): (409, "asn_number_state_conflict", "lost"),
    ("released", "lost"): (409, "asn_number_state_conflict", "released"),
    ("released", "release"): (200, "", "released"),  # the same action again: safe
}


@pytest.mark.parametrize(("state", "action"), sorted(STATE_TABLE))
async def test_lost_and_release_answer_for_every_state(
    hub: Hub, router: respx.MockRouter, state: str, action: str
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, state, age=timedelta(days=60))
    response = await (s.lost(LOW + 1) if action == "lost" else s.release(LOW + 1))
    status, code, after = STATE_TABLE[(state, action)]
    assert response.status_code == status, response.text
    if code:
        assert _code(response) == code
        assert response.json()["detail"]["error_detail"] == {"state": state}
    else:
        assert response.json() == {
            "number": LOW + 1,
            "state": after,
            "changed": state != after,
            "sheet_code": None,
            "cell": None,
        }
    assert await states_of("archive") == {LOW + 1: after}


async def test_every_state_and_action_has_a_row_in_the_table() -> None:
    from app.models.asn import ASN_RESERVATION_STATES

    assert set(STATE_TABLE) == {
        (state, action) for state in ASN_RESERVATION_STATES for action in ("lost", "release")
    }


async def test_mark_lost_removes_number_for_good(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW, LOW + 2}  # the number between them is the one the hub printed
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    response = await s.lost(LOW + 1)
    assert response.json() == {
        "number": LOW + 1,
        "state": "lost",
        "changed": True,
        "sheet_code": None,
        "cell": None,
    }
    row = await reservation_of("archive", LOW + 1)
    assert row is not None and (row.state, row.released_confirmed) == ("lost", False)
    body = (await s.numbers()).json()
    assert body["counts"]["lost"] == 1 and body["stale"] == []  # no stale reservation any more
    assert body["free"]["runs"] == []  # it is no gap, whatever lies below the highest
    again = await s.release(LOW + 1)  # nothing frees it: not a release, not a later read
    assert (again.status_code, _code(again)) == (409, "asn_number_state_conflict")
    assert (await states_of("archive")) == {LOW + 1: "lost"}


async def test_release_without_confirmation_is_422_asn_release_needs_confirmation(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    url = s.url(LOW + 1, "release")
    refused = [
        await hub.client.post(url, json={"confirm_label_destroyed": False}, headers=s.printer),
        await hub.client.post(url, json={}, headers=s.printer),
        await hub.client.post(url, headers=s.printer),  # no body at all
    ]
    for response in refused:
        assert (response.status_code, _code(response)) == (422, "asn_release_needs_confirmation")
        assert (
            response.json()["detail"]["error_message"]
            == (ERRORS["asn_release_needs_confirmation"][1])
        )
    assert not s.archive.requests  # refused before anything else happened
    row = await reservation_of("archive", LOW + 1)
    assert row is not None and (row.state, row.released_confirmed) == ("printed", False)


async def test_a_confirmation_that_is_not_a_boolean_is_refused(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed")
    response = await hub.client.post(
        s.url(LOW + 1, "release"), json={"confirm_label_destroyed": "true"}, headers=s.printer
    )
    assert response.status_code == 422
    assert (await states_of("archive")) == {LOW + 1: "printed"}


async def test_release_with_confirmation_frees_number_and_sets_released_confirmed(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, LOW + 3)) | {LOW + 5}
    await s.reserve(LOW + 3, "printed", age=timedelta(days=60))
    response = await s.release(LOW + 3)
    assert response.json() == {
        "number": LOW + 3,
        "state": "released",
        "changed": True,
        "sheet_code": None,
        "cell": None,
    }
    row = await reservation_of("archive", LOW + 3)
    assert row is not None and (row.state, row.released_confirmed) == ("released", True)
    free = (await s.numbers(count=2)).json()["free"]
    assert free["runs"] == [{"first": LOW + 3, "last": LOW + 4}]  # free again, in its gap


async def test_a_number_of_a_purged_sheet_can_be_released(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(
        LOW + 1, "printed", age=timedelta(days=60), sheet_code="S-OLD", cell_no=4, sheet_id=None
    )
    assert (await s.release(LOW + 1)).status_code == 200
    assert await states_of("archive") == {LOW + 1: "released"}


async def test_an_unknown_number_or_connection_is_404(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    for action in ("lost", "release"):
        response = await hub.client.post(
            s.url(LOW + 9, action), json={"confirm_label_destroyed": True}, headers=s.printer
        )
        assert (response.status_code, _code(response)) == (404, "asn_number_not_found")
        gone = await hub.client.post(
            s.url(LOW + 9, action, "nowhere"),
            json={"confirm_label_destroyed": True},
            headers=s.printer,
        )
        assert (gone.status_code, _code(gone)) == (404, "paperless_connection_not_found")
    assert not s.archive.requests  # nothing to check: no row, no question for Paperless


async def test_a_number_the_hub_cannot_print_is_refused(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    for number in (0, 4294967296):
        response = await hub.client.post(s.url(number, "lost"), headers=s.printer)
        assert response.status_code == 422


async def test_a_printed_number_paperless_already_holds_is_closed_as_seen_not_freed(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW + 1}  # the label was scanned, nobody has read the numbers since
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    for response in (await s.release(LOW + 1), await s.lost(LOW + 1)):
        assert (response.status_code, _code(response)) == (409, "asn_number_state_conflict")
        assert response.json()["detail"]["error_detail"] == {"state": "seen"}
    assert await states_of("archive") == {LOW + 1: "seen"}  # the read closed it, never freed it


async def test_lost_and_release_write_audit_entries(
    hub: Hub, router: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed")
    await s.reserve(LOW + 2, "printed")
    caplog.set_level(logging.INFO, logger="app.asn.audit")
    await s.lost(LOW + 1)
    await s.release(LOW + 2)
    await s.lost(LOW + 1)  # again: nothing changed, nothing to audit
    await s.release(LOW + 2)
    lines = [r.getMessage() for r in caplog.records if r.name == "app.asn.audit"]
    assert len(lines) == 2
    assert lines[0].startswith("ASN admin: number marked lost")
    assert lines[1].startswith("ASN admin: number released")
    assert f"number={LOW + 1}" in lines[0] and f"number={LOW + 2}" in lines[1]
    assert all("connection=archive" in line and "by=" in line for line in lines)
    assert CANARY not in caplog.text and HOST_B not in caplog.text


async def test_repeating_an_action_changes_and_audits_nothing_more(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed")
    first = await s.lost(LOW + 1)
    row = await reservation_of("archive", LOW + 1)
    again = await s.lost(LOW + 1)
    after = await reservation_of("archive", LOW + 1)
    assert first.json()["changed"] is True and again.json()["changed"] is False
    assert row is not None and after is not None
    assert after.state_changed_at == row.state_changed_at


async def test_read_and_inbox_scopes_refused(hub: Hub, router: respx.MockRouter) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed")
    for scope in ("read", "inbox"):
        key = await hub.make_key(scope)
        responses = [
            await s.numbers(key=key),
            await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=key),
            await hub.client.post(s.url(LOW + 1, "lost"), headers=key),
            await hub.client.post(
                s.url(LOW + 1, "release"), json={"confirm_label_destroyed": True}, headers=key
            ),
        ]
        assert [r.status_code for r in responses] == [403, 403, 403, 403], scope
    anonymous = await hub.client.get(
        NUMBERS, params={"connection": "archive", "series": s.series_id}
    )
    assert anonymous.status_code == 401
    assert await states_of("archive") == {LOW + 1: "printed"}
    assert not s.archive.requests


# ----------------------------------------------------------- errors leave the state unchanged
@pytest.mark.parametrize("action", ["lost", "release"])
@pytest.mark.parametrize("failure", ["status", "network"])
async def test_lost_and_release_network_error_leaves_state_unchanged(
    hub: Hub, router: respx.MockRouter, action: str, failure: str
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    if failure == "status":
        s.archive.status = 503
    else:
        s.archive.network_error = True
    response = await (s.lost(LOW + 1) if action == "lost" else s.release(LOW + 1))
    assert response.status_code == 502 and _code(response) == "integration_lookup_failed"
    row = await reservation_of("archive", LOW + 1)
    assert row is not None and (row.state, row.released_confirmed) == ("printed", False)
    s.archive.status, s.archive.network_error = None, False  # and the next try goes through
    retry = await (s.lost(LOW + 1) if action == "lost" else s.release(LOW + 1))
    assert retry.status_code == 200


@pytest.mark.parametrize("action", ["lost", "release"])
async def test_lost_and_release_db_error_leaves_state_unchanged(
    router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    async with running_hub(raise_app_exceptions=False) as hub:
        s = await _setup(hub, router)
        await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
        real_commit = AsyncSession.commit
        fail = {"on": False}

        async def after_the_read(_request: httpx.Request) -> None:
            fail["on"] = True  # from here on every commit of a write fails

        async def broken(self: AsyncSession) -> None:
            if fail["on"] and self.in_transaction():
                raise OperationalError("statement", {}, Exception("disk full"))
            await real_commit(self)

        s.archive.on_list = after_the_read
        monkeypatch.setattr(AsyncSession, "commit", broken)
        response = await (s.lost(LOW + 1) if action == "lost" else s.release(LOW + 1))
        fail["on"] = False
        assert response.status_code == 500
        assert "disk full" not in response.text
        row = await reservation_of("archive", LOW + 1)
        assert row is not None and (row.state, row.released_confirmed) == ("printed", False)
        s.archive.on_list = None
        assert (
            await (s.lost(LOW + 1) if action == "lost" else s.release(LOW + 1))
        ).status_code == 200


# --------------------------------------------------------------------------- two at once
async def test_lost_against_release_on_one_number_has_one_winner(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    for round_ in range(6):
        number = LOW + 10 + round_
        await s.reserve(number, "printed", age=timedelta(days=60))
        answers = await asyncio.gather(s.lost(number), s.release(number))
        codes = sorted(a.status_code for a in answers)
        assert codes == [200, 409], (round_, [a.text for a in answers])
        winner = "lost" if answers[0].status_code == 200 else "released"
        row = await reservation_of("archive", number)
        assert row is not None and row.state == winner
        assert row.released_confirmed is (winner == "released")  # the loser wrote nothing


async def test_release_does_not_undo_a_job_that_took_the_number_meanwhile(
    hub: Hub, router: respx.MockRouter
) -> None:
    """The release asks Paperless first, outside every lock. While that answer is on its way the
    number is released by another request and taken by a new job (a ``pending`` row of another
    job). The first release then finds a state it did not read: it must refuse, not release."""
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    job = uuid4()

    async def meanwhile(_request: httpx.Request) -> None:
        s.archive.on_list = None  # the other release asks Paperless too: only the first is held
        assert (await s.release(LOW + 1)).status_code == 200  # another request frees it
        await _take_for_a_job(LOW + 1, job)  # and a new job reserves it again

    s.archive.on_list = meanwhile
    response = await s.release(LOW + 1)
    assert (response.status_code, _code(response)) == (409, "asn_number_state_conflict")
    assert response.json()["detail"]["error_detail"] == {"state": "pending"}
    row = await reservation_of("archive", LOW + 1)
    assert row is not None and (row.state, row.job_id) == ("pending", job)


async def test_a_second_release_after_a_new_job_took_the_number_is_refused(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60))
    assert (await s.release(LOW + 1)).status_code == 200
    job = uuid4()
    await _take_for_a_job(LOW + 1, job)
    again = await s.release(LOW + 1)  # "the same action again" must not free a running job's number
    assert (again.status_code, _code(again)) == (409, "asn_number_state_conflict")
    row = await reservation_of("archive", LOW + 1)
    assert row is not None and (row.state, row.job_id) == ("pending", job)


async def _take_for_a_job(number: int, job: UUID) -> None:
    """What Task 28's job does to a released number: reuse the row as ``pending`` of its job."""
    import app.db.engine as engine_module
    from app.repositories.write_lock import write_transaction

    async with engine_module.async_session() as session, write_transaction(session):
        row = await session.get(AsnReservation, ("archive", number))
        assert row is not None
        row.state, row.job_id, row.released_confirmed = "pending", job, False
        session.add(row)
        await session.commit()


# ----------------------------- what the approved mockups p4-07b and p4-07d draw (review I2, M1)
async def test_lost_numbers_are_listed_ascending_and_capped_with_the_total_in_the_counts(
    hub: Hub, router: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = await _setup(hub, router)
    monkeypatch.setattr(service, "LOST_LIST_MAX", 3)
    s.archive.numbers = {LOW + 6}  # the one lost number that Paperless now holds is assigned
    for number in (LOW + 9, LOW + 2, LOW + 7, LOW + 4, LOW + 5, LOW + 6):
        await s.reserve(number, "lost")
    body = (await s.numbers()).json()
    assert body["counts"]["lost"] == 5  # all of them, whatever the list shows
    assert body["lost_numbers"] == [LOW + 2, LOW + 4, LOW + 5]  # ascending, the first three
    assert (await s.numbers(mode="continue")).json()["lost_numbers"] == [LOW + 2, LOW + 4, LOW + 5]


async def test_highest_is_the_highest_number_taken_inside_the_range(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {5, LOW, LOW + 3, HIGH + 5}  # two of them lie outside the series range
    await s.reserve(LOW + 8, "lost")
    for mode in ("fill_gaps", "continue"):
        assert (await s.numbers(mode=mode)).json()["highest"] == LOW + 8, mode


async def test_highest_is_null_when_nothing_in_the_range_is_taken(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {5, HIGH + 5}  # both outside the series range
    for mode in ("fill_gaps", "continue"):
        assert (await s.numbers(mode=mode)).json()["highest"] is None, mode  # all open tail


async def test_gaps_are_the_free_numbers_below_the_highest_taken_one(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = set(range(LOW, LOW + 10)) - {LOW + 3, LOW + 4}
    fill = (await s.numbers()).json()
    assert fill["counts"]["gaps"] == 2 and fill["counts"]["free"] == 92
    assert fill["highest"] == LOW + 9
    cont = (await s.numbers(mode="continue")).json()
    assert cont["counts"]["gaps"] is None  # the gaps are not read in this mode


async def test_printed_sheets_counts_the_distinct_sheets_of_the_printed_numbers(
    hub: Hub, router: respx.MockRouter
) -> None:
    """One sheet is one code: a purged sheet keeps its code on the row and still counts (its
    labels may still exist); a row without a code counts for no sheet; a number that Paperless
    holds is ``seen``, a lost or released one is not printed any more."""
    s = await _setup(hub, router)
    s.archive.numbers = {LOW + 6}
    await s.reserve(LOW + 1, "printed", sheet_code="S-1", cell_no=1, sheet_id=uuid4())
    await s.reserve(LOW + 2, "printed", sheet_code="S-1", cell_no=2, sheet_id=uuid4())
    await s.reserve(LOW + 3, "printed", sheet_code="S-2", cell_no=3, sheet_id=None)  # purged
    await s.reserve(LOW + 4, "pending", sheet_code="S-3", cell_no=4, job_id=uuid4())
    await s.reserve(LOW + 5, "printed")  # no sheet named
    await s.reserve(LOW + 6, "printed", sheet_code="S-5", cell_no=6)  # Paperless has it: seen
    await s.reserve(LOW + 7, "lost", sheet_code="S-4", cell_no=7)
    await s.reserve(LOW + 8, "released", sheet_code="S-6", cell_no=8)
    counts = (await s.numbers()).json()["counts"]
    assert (counts["printed"], counts["printed_sheets"]) == (5, 3)


async def test_continue_has_no_stale_list_because_it_compares_nothing(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    s.archive.numbers = {LOW + 1}  # the label was scanned long ago; continue does not look
    await s.reserve(LOW + 1, "printed", age=timedelta(days=60), sheet_code="S-1", cell_no=3)
    await s.reserve(LOW + 2, "printed", age=timedelta(days=60), sheet_code="S-1", cell_no=4)
    cont = (await s.numbers(mode="continue")).json()
    assert (cont["stale"], cont["stale_total"]) == (None, None)  # never a list that may be wrong
    assert cont["stale_days"] == 30
    fill = (await s.numbers()).json()
    assert [row["number"] for row in fill["stale"]] == [LOW + 2] and fill["stale_total"] == 1


async def test_lost_and_release_name_the_sheet_and_the_cell(
    hub: Hub, router: respx.MockRouter
) -> None:
    s = await _setup(hub, router)
    await s.reserve(LOW + 1, "printed", sheet_code="L4731REV-0003", cell_no=1)
    await s.reserve(LOW + 2, "printed", sheet_code="L4731REV-0003", cell_no=2)
    first, repeat = await s.lost(LOW + 1), await s.lost(LOW + 1)
    for answer, changed in ((first, True), (repeat, False)):  # the repeat names them too
        assert answer.json() == {
            "number": LOW + 1,
            "state": "lost",
            "changed": changed,
            "sheet_code": "L4731REV-0003",
            "cell": 1,
        }
    freed = await s.release(LOW + 2)
    assert (freed.json()["sheet_code"], freed.json()["cell"]) == ("L4731REV-0003", 2)


# ------------------------------ no pooled connection waits for Paperless, on any path (review I1)
@pytest.mark.parametrize("path", ["summary", "numbers", "continue", "lost", "release"])
async def test_no_pooled_connection_is_held_at_any_paperless_request(
    hub: Hub, router: respx.MockRouter, path: str
) -> None:
    """The summary reads three uncached ranges one after the other: the second and the third
    must not wait for Paperless inside the read transaction the first one's bookkeeping began."""
    import app.db.engine as engine_module

    s = await _setup(hub, router)
    await make_series(hub, s.admin, "archive", name="B", marker="B", range_from=500, range_to=600)
    await make_series(hub, s.admin, "archive", name="C", marker="C", range_from=700, range_to=800)
    s.archive.numbers = {LOW, 505, 705}
    await s.reserve(LOW + 5, "printed")
    seen: list[int] = []

    async def probe(_request: httpx.Request) -> None:
        pool: Any = engine_module.engine.sync_engine.pool
        seen.append(int(pool.checkedout()))

    s.archive.on_list = probe
    if path == "summary":
        answer = await hub.client.get(f"{CONNECTIONS}/archive/series/summary", headers=s.printer)
    elif path in ("numbers", "continue"):
        answer = await s.numbers(mode="fill_gaps" if path == "numbers" else "continue")
    else:
        answer = await (s.lost(LOW + 5) if path == "lost" else s.release(LOW + 5))
    assert answer.status_code == 200, answer.text
    assert len(seen) == (3 if path == "summary" else 1)  # every range asked Paperless once
    assert seen == [0] * len(seen), seen


# --------------------------------------------------------------------------- the documents
async def test_every_error_code_of_the_routes_is_in_the_openapi_document(hub: Hub) -> None:
    paths = hub.app.openapi()["paths"]
    wanted = {
        "/api/v1/asn/numbers": (
            "get",
            [
                "asn_series_not_found",
                "paperless_connection_not_found",
                "asn_too_many_documents",
                "integration_lookup_failed",
                "asn_busy",
            ],
        ),
        "/api/v1/asn/connections/{connection}/series/summary": (
            "get",
            [
                "paperless_connection_not_found",
                "asn_too_many_documents",
                "integration_lookup_failed",
                "asn_busy",
            ],
        ),
        "/api/v1/asn/connections/{connection}/numbers/{number}/lost": (
            "post",
            ["asn_number_not_found", "asn_number_state_conflict", "integration_lookup_failed"],
        ),
        "/api/v1/asn/connections/{connection}/numbers/{number}/release": (
            "post",
            [
                "asn_release_needs_confirmation",
                "asn_number_not_found",
                "asn_number_state_conflict",
                "integration_lookup_failed",
            ],
        ),
    }
    for path, (method, codes) in wanted.items():
        operation = paths[path][method]
        text = " ".join(r.get("description", "") for r in operation["responses"].values())
        for code in codes:
            assert code in ERRORS
            assert f"`{code}`" in text, (path, code)
    summary = "/api/v1/asn/connections/{connection}/series/summary"
    for path in (NUMBERS, summary):
        responses = paths[path]["get"]["responses"]
        assert "Retry-After" in responses["202"]["headers"], path  # polling interval, M4
        assert "Retry-After" in responses["409"]["headers"], path  # asn_busy
    stale = hub.app.openapi()["components"]["schemas"]["AsnNumbers"]["properties"]["stale"]
    assert "`fill_gaps`" in stale["description"]  # M1: where to read the list in `continue` mode
    release = paths["/api/v1/asn/connections/{connection}/numbers/{number}/release"]["post"]
    assert "before the connection or the number is looked up" in release["description"]  # N3
    schemas = hub.app.openapi()["components"]["schemas"]
    lost = schemas["AsnNumbers"]["properties"]["lost_numbers"]["description"]
    assert "`continue`" in lost and "Paperless holds" in lost  # re-review N5
    printed_at = schemas["StaleNumber"]["properties"]["printed_at"]["description"]
    assert "hub recorded the number as printed" in printed_at  # re-review M1
    assert schemas["StaleNumber"]["properties"]["reason"]["enum"] == [
        "not_scanned",
        "reported_not_printed",
    ]
    assert "began" in schemas["AsnNumbers"]["properties"]["checked_at"]["description"]  # N8
