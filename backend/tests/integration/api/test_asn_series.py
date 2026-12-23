# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN series API (1.9.0 P4, #151, spec 10.7, ADR 0083). Hosts and tokens are invented."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from app.asn.series import MAX_SERIES_PER_CONNECTION
from app.models.asn import AsnReservation, AsnSeries
from app.repositories.write_lock import write_transaction
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.integration.api.asn_support import (
    CONNECTIONS,
    HOST_B,
    HOST_C,
    make_connection,
    make_series,
    reserve,
    series_body,
    series_rows,
)
from tests.integration.api.inbox_support import Hub, running_hub

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def hub() -> AsyncIterator[Hub]:
    async with running_hub() as running:
        yield running


def _code(response: httpx.Response) -> str:
    return str(response.json()["detail"]["error_code"])


def _url(connection: str = "default", series: str = "") -> str:
    return f"{CONNECTIONS}/{connection}/series" + (f"/{series}" if series else "")


async def _admin(hub: Hub) -> dict[str, str]:
    return await hub.make_key("admin")


async def _reservations() -> list[AsnReservation]:
    import app.db.engine as engine_module

    async with engine_module.async_session() as session:
        return list((await session.execute(select(AsnReservation))).scalars())


# ------------------------------------------------------------------------------------ rows
async def test_a_series_is_created_listed_changed_and_deleted(hub: Hub) -> None:
    admin = await _admin(hub)
    printer = await hub.make_key("print")
    created = await make_series(hub, admin)
    assert set(created) == {"id", "name", "marker", "range_from", "range_to", "padding", "example"}
    listed = (await hub.client.get(_url(), headers=printer)).json()
    assert listed == [created]
    patched = await hub.client.patch(
        _url(series=created["id"]), json={"name": "Business", "padding": 6}, headers=admin
    )
    assert patched.status_code == 200
    assert (patched.json()["name"], patched.json()["padding"]) == ("Business", 6)
    assert patched.json()["range_from"] == 20001  # what is not sent stays
    deleted = await hub.client.delete(_url(series=created["id"]), headers=admin)
    assert deleted.status_code == 204
    assert (await hub.client.get(_url(), headers=printer)).json() == []


async def test_series_row_carries_the_server_built_example_text(hub: Hub) -> None:
    admin = await _admin(hub)
    gem = await make_series(hub, admin)  # marker GEM from 20001: the 107th number is 20107
    assert gem["example"] == "ASN-GEM-20107"
    plain = await make_series(
        hub, admin, name="Plain", marker="", range_from=1, range_to=19999, padding=5
    )
    assert plain["example"] == "ASN00107"
    short = await make_series(
        hub, admin, name="Short", marker="X", range_from=30001, range_to=30020, padding=6
    )
    assert short["example"] == "ASN-X-030020"
    await hub.client.put(
        "/api/v1/settings",
        json={"values": {"integrations.paperless.asn_prefix": "DOC"}},
        headers=admin,
    )
    rows = (await hub.client.get(_url(), headers=admin)).json()
    assert {r["name"]: r["example"] for r in rows}["Private"] == "DOC-GEM-20107"


async def test_a_series_of_a_table_connection_uses_its_prefix(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B, prefix="ARC")
    row = await make_series(hub, admin, "archive")
    assert row["example"] == "ARC-GEM-20107"


async def test_series_are_listed_by_range_start(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_series(hub, admin, name="High", marker="", range_from=500, range_to=600)
    await make_series(hub, admin, name="Low", marker="", range_from=1, range_to=100)
    names = [r["name"] for r in (await hub.client.get(_url(), headers=admin)).json()]
    assert names == ["Low", "High"]


async def test_unknown_series_id_is_404_asn_series_not_found(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    mine = await make_series(hub, admin, "default")
    changes: list[tuple[str, dict[str, Any]]] = [("PATCH", {"json": {"name": "x"}}), ("DELETE", {})]
    for method, kw in changes:
        for connection, ident in (
            ("default", str(uuid4())),
            ("archive", mine["id"]),  # a series of another connection is not found either
        ):
            response = await hub.client.request(
                method, _url(connection, ident), headers=admin, **kw
            )
            assert (response.status_code, _code(response)) == (404, "asn_series_not_found")
    assert len(await series_rows()) == 1


async def test_a_series_of_an_unknown_connection_is_404(hub: Hub) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(_url("nothing"), json=series_body(), headers=admin)
    assert (response.status_code, _code(response)) == (404, "paperless_connection_not_found")


# ----------------------------------------------------------------------------------- rules
async def test_first_series_has_nothing_to_overlap_with(hub: Hub) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin, range_from=1, range_to=4294967295)
    assert row["range_to"] == 4294967295


async def test_overlap_is_refused_on_create_and_on_edit(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_series(hub, admin, name="A", marker="", range_from=1, range_to=100)
    other = await make_series(hub, admin, name="B", marker="", range_from=200, range_to=300)
    for low, high in ((50, 150), (100, 200), (1, 1), (250, 260)):
        created = await hub.client.post(
            _url(), json=series_body(range_from=low, range_to=high), headers=admin
        )
        assert (created.status_code, _code(created)) == (422, "asn_series_overlap"), (low, high)
    edited = await hub.client.patch(
        _url(series=other["id"]), json={"range_from": 100}, headers=admin
    )
    assert (edited.status_code, _code(edited)) == (422, "asn_series_overlap")
    ok = await hub.client.patch(_url(series=other["id"]), json={"range_from": 101}, headers=admin)
    assert ok.status_code == 200
    assert len(await series_rows()) == 2


async def test_same_range_on_different_connections_accepted(hub: Hub) -> None:
    admin = await _admin(hub)
    await make_connection(hub, admin, "archive", HOST_B)
    await make_connection(hub, admin, "business", HOST_C)
    for connection in ("default", "archive", "business"):
        await make_series(hub, admin, connection, range_from=1, range_to=1000)
    assert len(await series_rows()) == 3


async def test_editing_a_series_does_not_overlap_itself(hub: Hub) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin, range_from=100, range_to=200)
    grown = await hub.client.patch(
        _url(series=row["id"]), json={"range_from": 50, "range_to": 300}, headers=admin
    )
    assert grown.status_code == 200


@pytest.mark.parametrize(
    ("marker", "code"),
    [
        ("G3M", "asn_marker_has_digits"),
        ("3", "asn_marker_has_digits"),
        ("ABCDEFGHI", "asn_marker_invalid"),
        ("GE M", "asn_marker_invalid"),
        ("GÉM", "asn_marker_invalid"),
    ],
)
async def test_a_bad_marker_is_refused_with_its_code(hub: Hub, marker: str, code: str) -> None:
    admin = await _admin(hub)
    created = await hub.client.post(_url(), json=series_body(marker=marker), headers=admin)
    assert (created.status_code, _code(created)) == (422, code)
    row = await make_series(hub, admin, marker="")
    patched = await hub.client.patch(_url(series=row["id"]), json={"marker": marker}, headers=admin)
    assert (patched.status_code, _code(patched)) == (422, code)
    assert marker not in created.text


@pytest.mark.parametrize("typed", ["gem", "Gem", "gEM", "GEM"])
async def test_a_marker_in_any_case_is_stored_in_upper_case(hub: Hub, typed: str) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin, marker=typed)
    assert row["marker"] == "GEM"
    assert row["example"] == "ASN-GEM-20107"
    (stored,) = await series_rows()
    assert stored.marker == "GEM"
    patched = await hub.client.patch(_url(series=row["id"]), json={"marker": "abc"}, headers=admin)
    assert patched.json()["marker"] == "ABC"
    assert (await series_rows())[0].marker == "ABC"


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"range_from": 0}, "asn_series_range_invalid"),
        ({"range_from": 10, "range_to": 9}, "asn_series_range_invalid"),
        ({"range_to": 4294967296}, "asn_series_range_invalid"),
        ({"range_to": 10**30}, "asn_series_range_invalid"),
        ({"range_from": 20001, "range_to": 20001, "padding": 2}, "asn_series_padding_invalid"),
        ({"padding": 11}, "asn_series_padding_invalid"),
    ],
)
async def test_a_range_or_padding_outside_the_rules_is_refused(
    hub: Hub, over: dict[str, Any], code: str
) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(_url(), json=series_body(**over), headers=admin)
    assert (response.status_code, _code(response)) == (422, code)
    assert await series_rows() == []


@pytest.mark.parametrize(
    "over",
    [
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 65},
        {"range_from": "5"},
        {"range_from": 1.5},
        {"range_from": True},
        {"padding": None},
        {"extra": 1},
    ],
)
async def test_a_malformed_body_is_a_422_with_field_paths_only(
    hub: Hub, over: dict[str, Any]
) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(_url(), json=series_body(**over), headers=admin)
    assert response.status_code == 422
    assert await series_rows() == []
    assert "x" * 65 not in response.text


async def test_the_number_of_series_of_a_connection_is_limited(hub: Hub) -> None:
    admin = await _admin(hub)
    for n in range(MAX_SERIES_PER_CONNECTION):
        await make_series(
            hub, admin, name=f"S{n}", marker="", range_from=n * 100 + 1, range_to=n * 100 + 99
        )
    over = await hub.client.post(
        _url(), json=series_body(marker="", range_from=10_000, range_to=10_100), headers=admin
    )
    assert (over.status_code, _code(over)) == (422, "asn_series_limit")
    await make_connection(hub, admin, "archive", HOST_B)
    await make_series(hub, admin, "archive")  # the limit is per connection


# ------------------------------------------------------------------------------ reservations
async def test_series_with_reservations_cannot_be_deleted(hub: Hub) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin)
    await reserve("default", row["id"], 20105)
    refused = await hub.client.delete(_url(series=row["id"]), headers=admin)
    assert (refused.status_code, _code(refused)) == (422, "asn_series_in_use")  # not a 500
    assert len(await series_rows()) == 1
    assert len(await _reservations()) == 1


async def test_range_edit_excluding_a_reservation_is_refused(hub: Hub) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin, range_from=20001, range_to=29999)
    await reserve("default", row["id"], 20105)
    for change in (
        {"range_from": 20106},
        {"range_to": 20104},
        {"range_from": 30000, "range_to": 40000},
    ):
        refused = await hub.client.patch(_url(series=row["id"]), json=change, headers=admin)
        assert (refused.status_code, _code(refused)) == (
            422,
            "asn_series_range_excludes_reservations",
        ), change
    assert (await series_rows())[0].range_from == 20001
    wider = await hub.client.patch(
        _url(series=row["id"]), json={"range_from": 20000, "range_to": 30000}, headers=admin
    )
    assert wider.status_code == 200
    tighter = await hub.client.patch(
        _url(series=row["id"]), json={"range_from": 20105, "range_to": 20105}, headers=admin
    )
    assert tighter.status_code == 200  # the reservation lies on the edge: still inside


async def test_a_released_number_outside_the_new_range_does_not_block_the_edit(hub: Hub) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin)
    await reserve("default", row["id"], 20105, state="released")
    ok = await hub.client.patch(_url(series=row["id"]), json={"range_from": 25000}, headers=admin)
    assert ok.status_code == 200


async def test_marker_edit_keeps_reservations(hub: Hub) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin)
    await reserve("default", row["id"], 20105)
    await reserve("default", row["id"], 20106, state="lost")
    patched = await hub.client.patch(_url(series=row["id"]), json={"marker": "NEW"}, headers=admin)
    assert patched.status_code == 200 and patched.json()["marker"] == "NEW"
    kept = await _reservations()
    assert sorted((r.number, r.state) for r in kept) == [(20105, "printed"), (20106, "lost")]


# ---------------------------------------------------------------------------------- at once
async def test_two_overlapping_series_at_once_make_one(hub: Hub) -> None:
    admin = await _admin(hub)
    results = await asyncio.gather(
        *(
            hub.client.post(
                _url(),
                json=series_body(name=f"S{n}", marker="", range_from=1 + n, range_to=500),
                headers=admin,
            )
            for n in range(6)
        )
    )
    assert sorted(r.status_code for r in results) == [201, 422, 422, 422, 422, 422], [
        r.text for r in results
    ]
    assert all(_code(r) == "asn_series_overlap" for r in results if r.status_code == 422)
    assert len(await series_rows()) == 1


async def test_the_limit_holds_under_concurrent_creates(hub: Hub) -> None:
    admin = await _admin(hub)
    results = await asyncio.gather(
        *(
            hub.client.post(
                _url(),
                json=series_body(
                    name=f"S{n}", marker="", range_from=n * 10 + 1, range_to=n * 10 + 9
                ),
                headers=admin,
            )
            for n in range(MAX_SERIES_PER_CONNECTION + 4)
        )
    )
    assert sorted(r.status_code for r in results).count(201) == MAX_SERIES_PER_CONNECTION
    assert {_code(r) for r in results if r.status_code != 201} == {"asn_series_limit"}
    assert len(await series_rows()) == MAX_SERIES_PER_CONNECTION


async def test_deleting_a_connection_while_a_series_is_created_never_orphans_the_series(
    hub: Hub,
) -> None:
    admin = await _admin(hub)
    for round_ in range(4):
        slug = f"c{round_}"
        await make_connection(hub, admin, slug, f"https://r{round_}.example.invalid")
        deleted, created = await asyncio.gather(
            hub.client.delete(f"{CONNECTIONS}/{slug}", headers=admin),
            hub.client.post(_url(slug), json=series_body(), headers=admin),
        )
        outcomes = (deleted.status_code, created.status_code)
        assert outcomes in {(204, 404), (422, 201)}, (outcomes, deleted.text, created.text)
        rows = [r for r in await series_rows() if r.connection_id == slug]
        connection = await hub.client.get(f"{CONNECTIONS}/{slug}", headers=admin)
        assert bool(rows) == (connection.status_code == 200)  # a series always has its connection


async def test_deleting_a_series_while_a_number_of_it_is_reserved_leaves_no_orphan(
    hub: Hub,
) -> None:
    import app.db.engine as engine_module

    admin = await _admin(hub)
    for round_ in range(4):
        row = await make_series(
            hub,
            admin,
            name=f"R{round_}",
            marker="",
            range_from=round_ * 100 + 1,
            range_to=round_ * 100 + 99,
        )

        async def reserve_one(series_id: str = row["id"], number: int = round_ * 100 + 5) -> str:
            from uuid import UUID

            async with engine_module.async_session() as session:
                try:
                    async with write_transaction(session):
                        session.add(
                            AsnReservation(
                                connection_id="default", number=number, series_id=UUID(series_id)
                            )
                        )
                        await session.commit()
                except IntegrityError:
                    return "refused"
            return "reserved"

        deleted, reserved = await asyncio.gather(
            hub.client.delete(_url(series=row["id"]), headers=admin), reserve_one()
        )
        assert (deleted.status_code, reserved) in {(204, "refused"), (422, "reserved")}
        series_ids = {str(r.id) for r in await series_rows()}
        assert {str(r.series_id) for r in await _reservations()} <= series_ids


# ------------------------------------------------------------------- what an error tells the form
async def test_an_overlap_names_the_other_series_and_its_range(hub: Hub) -> None:
    """The form builds the sentence ("overlaps the series Mine, 1 to 9999") from these fields."""
    admin = await _admin(hub)
    mine = await make_series(hub, admin, name="Mine", marker="", range_from=1, range_to=9999)
    await make_series(hub, admin, name="Other", marker="", range_from=20000, range_to=20999)
    created = await hub.client.post(
        _url(),
        json=series_body(name="New", marker="", range_from=9999, range_to=12000),
        headers=admin,
    )
    assert (created.status_code, _code(created)) == (422, "asn_series_overlap")
    assert created.json()["detail"]["error_detail"] == {
        "field": "range_from",
        "overlaps": {"series_id": mine["id"], "name": "Mine", "range_from": 1, "range_to": 9999},
    }
    third = await make_series(hub, admin, name="Third", marker="", range_from=30000, range_to=30100)
    edited = await hub.client.patch(
        _url(series=third["id"]), json={"range_from": 500, "range_to": 40000}, headers=admin
    )
    assert (edited.status_code, _code(edited)) == (422, "asn_series_overlap")
    other = edited.json()["detail"]["error_detail"]["overlaps"]
    assert other["name"] in {"Mine", "Other"}  # the first one the range runs into
    assert (other["range_from"], other["range_to"]) in {(1, 9999), (20000, 20999)}


@pytest.mark.parametrize(
    ("over", "wrong"),
    [
        ({"range_from": 0}, "range_from"),
        ({"range_from": 4294967296, "range_to": 4294967296}, "range_from"),
        ({"range_to": 4294967296}, "range_to"),  # only the end is too large
        ({"range_to": 0}, "range_to"),
        ({"range_from": 10, "range_to": 9}, "range_to"),  # an end below the start
        ({"padding": 2}, "padding"),
    ],
)
async def test_a_range_error_names_the_field_that_is_wrong(
    hub: Hub, over: dict[str, Any], wrong: str
) -> None:
    admin = await _admin(hub)
    response = await hub.client.post(_url(), json=series_body(**over), headers=admin)
    assert response.status_code == 422
    assert response.json()["detail"]["error_detail"] == {"field": wrong}


# ----------------------------------------------------- released numbers go with their series
@pytest.mark.parametrize("states", [["released"], ["released", "released", "released"]])
async def test_a_series_whose_reservations_are_all_released_can_be_deleted(
    hub: Hub, states: list[str]
) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin)
    keep = await make_series(
        hub, admin, name="Keep", marker="", range_from=1, range_to=100
    )  # another series with a held number: untouched
    await reserve("default", keep["id"], 5)
    for n, state in enumerate(states):
        await reserve("default", row["id"], 20105 + n, state=state)
    deleted = await hub.client.delete(_url(series=row["id"]), headers=admin)
    assert deleted.status_code == 204, deleted.text
    assert [str(s.id) for s in await series_rows()] == [keep["id"]]
    assert [(r.number, r.state) for r in await _reservations()] == [(5, "printed")]


@pytest.mark.parametrize("held", ["pending", "printed", "seen", "lost"])
async def test_one_held_number_keeps_the_series_and_all_its_rows(hub: Hub, held: str) -> None:
    admin = await _admin(hub)
    row = await make_series(hub, admin)
    await reserve("default", row["id"], 20105, state="released")
    await reserve("default", row["id"], 20106, state=held)
    refused = await hub.client.delete(_url(series=row["id"]), headers=admin)
    assert (refused.status_code, _code(refused)) == (422, "asn_series_in_use")
    assert len(await series_rows()) == 1
    assert sorted(r.number for r in await _reservations()) == [20105, 20106]  # nothing removed


async def test_the_released_rows_leave_in_the_same_transaction_as_the_series(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure of the series delete must not leave the released rows deleted without it."""
    from sqlalchemy.ext.asyncio import AsyncSession

    admin = await _admin(hub)
    row = await make_series(hub, admin)
    await reserve("default", row["id"], 20105, state="released")
    real_delete = AsyncSession.delete

    async def failing_delete(self: Any, instance: Any) -> None:
        if isinstance(instance, AsnSeries):
            raise IntegrityError("statement", {}, Exception("constraint"))
        await real_delete(self, instance)

    monkeypatch.setattr(AsyncSession, "delete", failing_delete)
    refused = await hub.client.delete(_url(series=row["id"]), headers=admin)
    assert refused.status_code == 409  # asn_write_conflict, never a 500
    monkeypatch.setattr(AsyncSession, "delete", real_delete)
    assert len(await series_rows()) == 1
    assert [(r.number, r.state) for r in await _reservations()] == [(20105, "released")]


# --------------------------------------------------------------------- what the OpenAPI promises
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("patch", "/api/v1/asn/connections/{connection}"),
        ("post", "/api/v1/asn/connections/{connection}/series"),
        ("patch", "/api/v1/asn/connections/{connection}/series/{series_id}"),
        ("delete", "/api/v1/asn/connections/{connection}/series/{series_id}"),
    ],
)
async def test_a_write_conflict_is_part_of_the_contract_of_every_write_that_can_raise_it(
    hub: Hub, method: str, path: str
) -> None:
    schema = (await hub.client.get("/openapi.json")).json()
    responses = schema["paths"][path][method]["responses"]
    assert "409" in responses, sorted(responses)
    assert "asn_write_conflict" in responses["409"]["description"]


async def test_the_overlap_response_documents_the_structured_detail(hub: Hub) -> None:
    schema = (await hub.client.get("/openapi.json")).json()
    text = schema["paths"]["/api/v1/asn/connections/{connection}/series"]["post"]["responses"][
        "422"
    ]["description"]
    assert "asn_series_overlap" in text and "overlaps" in text
