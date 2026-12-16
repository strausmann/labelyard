# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The e2e control route signs a Kept delivery the way the hub verifies it (1.9.0 P5a, #489)."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import pytest
from app.integrations.kept.signature import SignatureRefused, verify
from app.schemas.kept_label import KeptLabelPayload
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tests.e2e_app import E2EApp, _KeptDelivery, _signed_kept_delivery

SECRET = b"a" * 64
NOW = 1_765_800_000


def test_a_signed_delivery_passes_the_hubs_own_verification() -> None:
    raw, headers = _signed_kept_delivery(SECRET, _KeptDelivery(), NOW)
    verified = verify(headers["Kept-Signature"], raw, [SECRET], now=NOW)
    assert verified.timestamp == NOW
    payload = KeptLabelPayload.model_validate(json.loads(raw))
    assert (payload.kind, payload.name, payload.copies, payload.test) == (
        "thing",
        "Cordless drill",
        1,
        False,
    )
    assert 1 <= len(headers["Kept-Delivery"]) <= 128


def test_the_signature_belongs_to_the_secret_and_the_moment() -> None:
    raw, headers = _signed_kept_delivery(SECRET, _KeptDelivery(), NOW)
    with pytest.raises(SignatureRefused) as wrong:
        verify(headers["Kept-Signature"], raw, [b"b" * 64], now=NOW)
    assert wrong.value.reason == "signature_mismatch"
    with pytest.raises(SignatureRefused) as stale:
        verify(headers["Kept-Signature"], raw, [SECRET], now=NOW + 301)
    assert stale.value.reason == "timestamp_stale"
    with pytest.raises(SignatureRefused):
        verify(headers["Kept-Signature"], raw + b" ", [SECRET], now=NOW)


def test_a_test_delivery_carries_the_flag_in_the_signed_body() -> None:
    raw, _ = _signed_kept_delivery(SECRET, _KeptDelivery(test=True, copies=2), NOW)
    assert json.loads(raw)["test"] is True
    assert json.loads(raw)["copies"] == 2


def test_the_body_refuses_unknown_fields_and_bad_values() -> None:
    for bad in (
        {"secret": "x"},
        {"kind": "room"},
        {"short_code": "abc"},
        {"copies": 11},
        {"name": ""},
    ):
        with pytest.raises(ValidationError):
            _KeptDelivery.model_validate(bad)


class _Secrets:
    def __init__(self, candidates: list[bytes]) -> None:
        self._candidates = candidates

    def candidates(self) -> list[bytes]:
        return self._candidates


def _wrapper(candidates: list[bytes], seen: list[dict[str, Any]]) -> E2EApp:
    """The e2e wrapper around a stand-in hub that records what the control route posts."""

    async def webhook(request: Request) -> JSONResponse:
        seen.append({"headers": dict(request.headers), "raw": await request.body()})
        return JSONResponse({"outcome": "parked", "item_ids": [], "job_ids": []}, status_code=202)

    inner = Starlette(routes=[Route("/api/v1/webhook/kept/label", webhook, methods=["POST"])])
    inner.state.kept_webhook_secrets = _Secrets(candidates)
    return E2EApp(inner)


async def _post(app: E2EApp, body: object) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        return await client.post("/__e2e/kept-delivery", json=body)


async def test_without_a_secret_the_route_answers_409_and_posts_nothing() -> None:
    seen: list[dict[str, Any]] = []
    answer = await _post(_wrapper([], seen), {})
    assert answer.status_code == 409
    assert seen == []


async def test_a_bad_body_answers_422_and_posts_nothing() -> None:
    seen: list[dict[str, Any]] = []
    for bad in ({"secret": "x"}, {"copies": 99}, {"kind": "room"}):
        answer = await _post(_wrapper([SECRET], seen), bad)
        assert answer.status_code == 422
    assert seen == []


async def test_a_delivery_is_signed_with_the_current_secret_and_the_answer_has_none() -> None:
    seen: list[dict[str, Any]] = []
    answer = await _post(_wrapper([SECRET, b"p" * 64], seen), {"name": "Cordless drill"})
    assert answer.status_code == 200
    assert answer.json() == {"status": 202, "outcome": "parked"}
    assert SECRET.decode() not in answer.text
    assert len(seen) == 1
    header = seen[0]["headers"]["kept-signature"]
    # The hub's own check accepts it with the current secret, not with the previous one.
    verify(header, seen[0]["raw"], [SECRET], now=int(time.time()))
    with pytest.raises(SignatureRefused):
        verify(header, seen[0]["raw"], [b"p" * 64], now=int(time.time()))
    assert SECRET.decode() not in json.dumps(seen[0]["headers"])
