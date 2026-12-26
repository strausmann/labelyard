# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A fake Kept for the plugin tests: the read routes the hub uses, with invented data.

The shapes follow the public Kept API (``GET /api/v1/search``, ``/things``, ``/things/{id}``,
``/places/{id}``); every name, id, code and token below is made up. The fake is read-only by
construction: it refuses any request that is not a GET (the hub never writes to Kept, ADR 0081)
and records every request so a test can prove it.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:  # only the respx-routed path needs it; the e2e hub's server does not
    import respx

BASE = "https://kept.example.invalid"
TOKEN = "kpt_canary-token-0123456789abcdef"
OWNER = "Zed Canary"  # a person's name: it must never reach a label, a fact or a snapshot

LOCATION = "0199b0a2-0000-7000-8000-000000000001"
PLACE_GARAGE = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a30"
PLACE_SHELF = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31"
BOX = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10"
DRILL = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a20"
PENDING = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a21"  # a thing whose short ID is still pending
GARAGE_CODE = "5NPQ2R"
SHELF_CODE = "6TV3WX"
BOX_CODE = "7KQ4MZ"
DRILL_CODE = "3FHT9Z"
ATTACHMENT = "0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a40"

_GARAGE_STEP = {
    "id": PLACE_GARAGE,
    "name": "Garage",
    "kind": "place",
    "isUnplaced": False,
    "shortCode": GARAGE_CODE,
}
_SHELF_STEP = {
    "id": PLACE_SHELF,
    "name": "Shelf 2",
    "kind": "place",
    "isUnplaced": False,
    "shortCode": SHELF_CODE,
}


def _thing(
    thing_id: str,
    code: str | None,
    name: str | None,
    *,
    container: bool = False,
    brand: str | None = None,
    model: str | None = None,
    tags: tuple[str, ...] = (),
    thumb: str | None = None,
    contents: int = 0,
    lifecycle: str = "in_use",
) -> dict[str, Any]:
    return {
        "id": thing_id,
        "locationId": LOCATION,
        "shortCode": code,
        "labelPrinted": False,
        "name": name,
        "type": None,
        "quantity": 1,
        "lifecycle": lifecycle,
        "derivedState": [],
        "path": [_GARAGE_STEP, _SHELF_STEP],
        "containerThumbUrl": None,
        "thumbUrl": thumb,
        "lastSeenAt": None,
        "isContainer": container,
        "tags": [{"id": f"tag-{t}", "name": t, "colour": None} for t in tags],
        # The fields below are on the thing page only; a person among them is the canary.
        "brand": {"id": "b1", "name": brand, "hasLogo": False, "logoVersion": None}
        if brand
        else None,
        "model": model,
        "belongsTo": {"id": "p1", "displayName": OWNER},
        "loanLine": {"direction": "lent", "counterpartyName": OWNER},
        "contentsCount": contents,
        "notes": f"belongs to {OWNER}",
    }


THINGS: dict[str, dict[str, Any]] = {
    BOX: _thing(
        BOX,
        BOX_CODE,
        "Box Cables (14 \u00d7 18 \u00d7 10 cm)",
        container=True,
        brand="Acme",
        model="Stackbox 14",
        tags=("cables", "spare"),
        thumb="/f/signed-box-thumb",
        contents=7,
    ),
    DRILL: _thing(DRILL, DRILL_CODE, "Cordless Drill", brand="Acme", model="DR-18"),
    PENDING: _thing(PENDING, None, "Fresh Thing"),
}

PLACES: dict[str, dict[str, Any]] = {
    PLACE_SHELF: {
        "id": PLACE_SHELF,
        "locationId": LOCATION,
        "parentId": PLACE_GARAGE,
        "name": "Shelf 2",
        "kindKey": "shelf",
        "icon": None,
        "isUnplaced": False,
        "path": [_GARAGE_STEP, _SHELF_STEP],
        "shortCode": SHELF_CODE,
        "labelPrinted": False,
        "counts": {"places": 0, "things": 5},
        "attachments": [
            {
                "id": ATTACHMENT,
                "role": "photo",
                "file": {"thumbUrl": "/f/signed-shelf-thumb", "displayUrl": None},
                "createdBy": {"displayName": OWNER},
            }
        ],
        "coverId": ATTACHMENT,
        "templatePicture": None,
    },
    PLACE_GARAGE: {
        "id": PLACE_GARAGE,
        "locationId": LOCATION,
        "parentId": None,
        "name": "Garage",
        "kindKey": "room",
        "icon": None,
        "isUnplaced": False,
        "path": [_GARAGE_STEP],
        "shortCode": GARAGE_CODE,
        "labelPrinted": False,
        "counts": {"places": 1, "things": 0},
        "attachments": [],
        "coverId": None,
        "templatePicture": None,
    },
}


def place_row(place: dict[str, Any]) -> dict[str, Any]:
    """The place as ``/search`` answers it: no short code, a thumbnail address."""
    attachments = place["attachments"] if isinstance(place["attachments"], list) else []
    cover = next((a for a in attachments if a["id"] == place["coverId"]), None)
    return {
        "id": place["id"],
        "locationId": LOCATION,
        "name": place["name"],
        "kindKey": place["kindKey"],
        "icon": None,
        "path": place["path"],
        "thumbUrl": cover["file"]["thumbUrl"] if cover else None,
        **ROW_PEOPLE,
    }


class FakeKept:
    """Routes ``BASE`` requests; ``requests`` lists ``(method, path-with-query)`` in order."""

    def __init__(self, router: respx.MockRouter | None = None, *, token: str = TOKEN) -> None:
        self.requests: list[tuple[str, str]] = []
        self.token = token
        self.things = copy.deepcopy(THINGS)
        self.places = copy.deepcopy(PLACES)
        #: ``path-prefix -> status``: answers that status instead of the data.
        self.fail: dict[str, int] = {}
        #: ``path-prefix -> exception``: raised instead of answering (a network error).
        self.raise_on: dict[str, Exception] = {}
        #: Called with the path of each authorised request before it is answered (a test changes the
        #: settings from inside a request with it).
        self.on_request: Callable[[str], None] | None = None
        if router is not None:  # without one the e2e hub serves it over HTTP (``answer``)
            router.route(host="kept.example.invalid").mock(side_effect=self._handle)

    # -- helpers for tests --------------------------------------------------------------

    @property
    def methods(self) -> set[str]:
        return {m for m, _ in self.requests}

    def paths(self) -> list[str]:
        return [p for _, p in self.requests]

    def add_places_named(self, text: str, count: int) -> None:
        """``count`` places whose name contains ``text`` (they match a search for it by name)."""
        for i in range(count):
            place_id = f"0199b0a2-6c1e-7a4b-9f00-{i + 5000:012d}"
            place = copy.deepcopy(PLACES[PLACE_GARAGE])
            place.update({"id": place_id, "name": f"{text} spare {i}", "shortCode": f"{i:06d}"})
            self.places[place_id] = place

    def add_things(self, count: int) -> None:
        """``count`` more things named ``Bulk NNN`` (newest first in the list answer)."""
        for i in range(count):
            thing_id = f"0199b0a2-6c1e-7a4b-9f00-{i:012d}"
            self.things[thing_id] = _thing(thing_id, None, f"Bulk {i:03d}")

    def answer(
        self, method: str, target: str, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        """The answer to one request that did not come through ``respx`` (the e2e hub's Kept).

        ``target`` is the path with its query. A request that is not a GET is refused with 405
        instead of failing the fake: over HTTP the refusal is what a test can observe.
        """
        if method != "GET":
            self.requests.append((method, target))
            return 405, {}, b""
        request = httpx.Request(method, f"{BASE}{target}", headers=headers)
        response = self._handle(request)
        return response.status_code, dict(response.headers), response.content

    # -- the routes ---------------------------------------------------------------------

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, f"{path}?{request.url.query.decode()}"))
        if request.method != "GET":  # the hub reads Kept, it never writes
            raise AssertionError(f"Kept received a {request.method} request")
        for prefix, error in self.raise_on.items():
            if path.startswith(prefix):
                raise error
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": "No.", "code": "unauthenticated"})
        if self.on_request is not None:  # the request is authorised; the answer is not sent yet
            self.on_request(path)
        for prefix, status in self.fail.items():
            if path.startswith(prefix):
                return httpx.Response(status, json={"error": "No.", "code": "x"})
        params = request.url.params
        if path == "/api/v1/search":
            return self._search(params)
        if path == "/api/v1/things":
            return self._things(params)
        if m := re.fullmatch(r"/api/v1/things/([0-9a-f-]+)", path):
            found = self.things.get(m.group(1))
            return _json(found) if found else _missing()
        if m := re.fullmatch(r"/api/v1/places/([0-9a-f-]+)", path):
            place = self.places.get(m.group(1))
            return _json(place) if place else _missing()
        if path == "/api/v1/locations":
            return _json([{"id": LOCATION, "name": "Home"}])
        return _missing()

    def _matching(self, text: str) -> list[dict[str, Any]]:
        needle = text.casefold()
        return [
            t
            for t in self.things.values()
            if not needle
            or needle in (t["name"] or "").casefold()
            or needle in (t["model"] or "").casefold()
            or needle == (t["shortCode"] or "").casefold()
        ]

    def _page(self, rows: list[dict[str, Any]], params: httpx.QueryParams) -> dict[str, Any]:
        limit = int(params.get("limit", 20))
        start = int(params.get("cursor", 0))
        page = rows[start : start + limit]
        more = start + limit < len(rows)
        return {
            "items": [_row(t) for t in page],
            "next_cursor": str(start + limit) if more else None,
        }

    def _search(self, params: httpx.QueryParams) -> httpx.Response:
        text = params.get("q", "")
        kind = params.get("kind")
        things = self._matching(text)
        # An exact code ranks first, as Kept does.
        things.sort(key=lambda t: (t["shortCode"] or "").casefold() != text.casefold())
        places = [
            place_row(p)
            for p in self.places.values()
            if text.casefold() in p["name"].casefold()
            or text.casefold() == p["shortCode"].casefold()
        ]
        # An exact code ranks first, as Kept does (a place code hit scores highest).
        places.sort(key=lambda r: self.places[r["id"]]["shortCode"].casefold() != text.casefold())
        body: dict[str, Any] = {
            "things": self._page(things, params) if kind in (None, "things") else _empty_page(),
            "places": places[: int(params.get("limit", 5))] if kind in (None, "places") else [],
            # Kept answers people (display names) to a search without a kind: never read.
            "people": [] if kind else [{"id": "p1", "displayName": OWNER, "ownerAccountId": "a1"}],
            "vendors": [],
            "documents": {"items": []},
            "didYouMean": [],
            "asOf": "2026-12-15T10:00:00.000Z",
        }
        return _json(body)

    def _things(self, params: httpx.QueryParams) -> httpx.Response:
        rows = list(self.things.values())
        rows.reverse()  # newest first
        return _json(self._page(rows, params))


def _empty_page() -> dict[str, Any]:
    return {"items": [], "next_cursor": None}


#: The person fields every list, search and place row of the fake carries: the worst case,
#: whatever Kept really sends in a row, so a leak through a row is visible (P4 Task 8b, I2).
ROW_PEOPLE: dict[str, Any] = {
    "belongsTo": {"id": "p1", "displayName": OWNER},
    "loanLine": {"direction": "lent", "counterpartyName": OWNER},
    "createdBy": {"displayName": OWNER},
    "owner": OWNER,
}


def _row(thing: dict[str, Any]) -> dict[str, Any]:
    """The thing as a list or search row: without the thing page's own fields, but with every
    person field (:data:`ROW_PEOPLE`)."""
    keys = [
        "id",
        "locationId",
        "shortCode",
        "labelPrinted",
        "name",
        "type",
        "quantity",
        "lifecycle",
        "derivedState",
        "path",
        "containerThumbUrl",
        "thumbUrl",
        "lastSeenAt",
        "isContainer",
        "tags",
    ]
    return {**{k: thing[k] for k in keys}, **ROW_PEOPLE}


def _json(body: object) -> httpx.Response:
    return httpx.Response(200, json=body)


def _missing() -> httpx.Response:
    return httpx.Response(404, json={"error": "Not found.", "code": "not_found"})
