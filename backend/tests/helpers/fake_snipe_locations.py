# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An invented Snipe-IT that lists locations and the assets at a location (1.9.0 P4 Task 10).

It answers like Snipe-IT's list routes (``total`` and a slice of ``rows``), filters ``hardware``
by ``location_id`` and ``locations`` by a substring of the name (``search``), and records every
request. GET only: any other method fails the test.
"""

from __future__ import annotations

from typing import Any

import httpx
import respx


def place(i: int, name: str, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"id": i, "name": name, "assets_count": 1, "image": ""}
    row.update(over)
    return row


def asset(i: int, at: dict[str, Any], **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": i,
        "name": f"Laptop {i}",
        "asset_tag": f"AT-{i:04d}",
        "serial": f"SN{i}",
        "model": {"id": 1, "name": "ThinkPad X1"},
        "status_label": {"id": 2, "name": "Ready to deploy", "status_meta": "deployable"},
        "location": {"id": at["id"], "name": at["name"]},
        "assigned_to": {"id": 9, "name": "Zed Canary", "type": "user"},
        "image": "",
    }
    row.update(over)
    return row


class FakeSnipeLocations:
    def __init__(
        self,
        locations: list[dict[str, Any]],
        assets: list[dict[str, Any]],
        *,
        loose_search: bool = False,
        clamp: int | None = None,
    ) -> None:
        self.locations = locations
        self.assets = assets
        #: Answer every location search with all rows (a Snipe-IT that matches more loosely).
        self.loose_search = loose_search
        #: A Snipe-IT whose ``MAX_RESULTS`` is lower than the page asked for.
        self.clamp = clamp
        self.calls: list[httpx.Request] = []

    def _slice(self, request: httpx.Request, rows: list[Any]) -> httpx.Response:
        params = request.url.params
        limit, offset = int(params.get("limit", "50")), int(params.get("offset", "0"))
        if self.clamp is not None:
            limit = min(limit, self.clamp)
        return httpx.Response(200, json={"total": len(rows), "rows": rows[offset : offset + limit]})

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        assert request.method == "GET", f"{request.method} {request.url.path}"
        params = request.url.params
        path = request.url.path
        if path.endswith("/hardware"):
            rows = self.assets
            if "location_id" in params:
                rows = [r for r in rows if str(r["location"]["id"]) == params["location_id"]]
            return self._slice(request, rows)
        tail = path.rsplit("/", 1)[1]
        if tail.isdigit():
            found = [r for r in self.locations if str(r["id"]) == tail]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404, json={})
        rows = self.locations
        if "search" in params and not self.loose_search:
            needle = params["search"].casefold()
            rows = [r for r in rows if needle in r["name"].casefold()]
        return self._slice(request, rows)

    def reads(self, kind: str, **match: str) -> list[httpx.QueryParams]:
        found = [c.url.params for c in self.calls if c.url.path.endswith(f"/{kind}")]
        return [p for p in found if all(p.get(k) == v for k, v in match.items())]

    def mount(self, base: str, router: respx.MockRouter | None = None) -> None:
        target: Any = router if router is not None else respx
        target.get(f"{base}/api/v1/locations").mock(side_effect=self.handle)
        target.get(url__regex=rf"{base}/api/v1/locations/\d+").mock(side_effect=self.handle)
        target.get(f"{base}/api/v1/hardware").mock(side_effect=self.handle)
