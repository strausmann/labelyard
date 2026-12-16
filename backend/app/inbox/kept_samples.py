# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Invented Kept label deliveries for the rule tester's sample picker (1.9.0 P5a, #489, spec 9.3).

Every body is made up (host ``kept.example.invalid``, codes and ids that belong to nothing) and has
the shape of Kept's recorded test delivery. The tester only reads them: it runs a sample through
the source's property extraction and the rules, and prints, parks and records nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

_HOST = "https://kept.example.invalid"
_LOCATION = {"id": "0190f3a2-0000-7000-8000-000000000001", "name": "Home"}


def _body(kind: str, code: str, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "event": "label.print",
        "kind": kind,
        "id": "0190f3a2-5b7c-7d10-9e21-3c4d5e6f7a8b",
        "short_code": code,
        "label_url": f"{_HOST}/l/{code}",
        "url": f"{_HOST}/t/{code}",
        "location": dict(_LOCATION),
        "quantity": 1,
        "copies": 1,
        "params": {},
        "sent_at": "2026-11-26T12:00:00.000Z",
        "test": True,
    }
    body.update(over)
    return body


KEPT_SAMPLES: Mapping[Literal["thing", "container", "place"], dict[str, Any]] = {
    "thing": _body(
        "thing",
        "K7D2QX",
        name="Cordless drill",
        path=["Home", "Garage", "Shelf 2"],
        details={
            "type": "Power tool",
            "brand": "ExampleBrand",
            "model": "X200",
            "lifecycle": "in_use",
            "container": False,
            "tags": ["tools"],
        },
    ),
    "container": _body(
        "container",
        "C4F8WM",
        name="Storage box",
        path=["Home", "Garage", "Shelf 2"],
        details={
            "type": "Box",
            "brand": "ExampleBrand",
            "model": "B10",
            "container": True,
            "tags": [],
        },
    ),
    "place": _body(
        "place",
        "P3H9ZT",
        name="Shelf 2",
        path=["Home", "Garage", "Shelf 2"],
        details={"place_kind": "shelf", "tags": []},
    ),
}

SAMPLES_BY_SOURCE: Mapping[str, Mapping[Literal["thing", "container", "place"], dict[str, Any]]] = {
    "kept": KEPT_SAMPLES,
}
