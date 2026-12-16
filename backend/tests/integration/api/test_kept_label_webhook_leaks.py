# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook, part four: nothing leaks and the call log stays small (1.9.0 P5a, #489).

The canary strings below are made up for these tests. The call log may hold the declared
projection of the body (``name``, ``path``) and nothing else of it: not the secret, not the
signature, not the delivery id, not an undeclared field such as ``serial`` or ``params``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from app.api import webhook_call_log
from app.inbox import kept_execute
from app.models.webhook_call import WebhookCall

from tests.helpers.kept_rig import _page_polls_at_once, _tape_backend, kept_rig
from tests.helpers.kept_sender import sign
from tests.integration.api.test_kept_label_webhook_routing import (
    CARRIER,
    COPIES5,
    INBOX,
    WEB_SETTING,
    body,
    calls,
    cond,
    now_t,
    outcome,
    print_now,
    set_printer_enabled,
    set_rules,
    set_store,
)
from tests.integration.api.test_sheet_types_api import _insert_key

pytestmark = pytest.mark.asyncio

__all__ = ["_page_polls_at_once", "_tape_backend"]

SECRET_C = "CanarySecretZq80-" + "k" * 24
DELIVERY_C = "CanaryDeliveryZq81"
NAME_C = "CanaryNameZq82"
PATH_C = "CanaryPathZq83"
SERIAL_C = "CanarySerialZq84"
PARAM_C = "CanaryParamZq85"
ROTATED_C = "CanaryRotatedZq87-" + "r" * 24
SHORT_C = "CanaryShortZq88"
FORGED_C = "CanaryForgedSecretZq86-" + "f" * 16
HUB_URL = "/api/v1/integrations/kept/label-webhook"
CALLS_URL = "/api/v1/admin/webhook-calls"


@pytest.fixture(autouse=True)
def _fresh_cap() -> Iterator[None]:
    kept_execute.cap_limiter.clear()
    CARRIER.clear()  # signed times stay within minutes of now however many tests ran before
    yield
    kept_execute.cap_limiter.clear()


@pytest.fixture
def frozen_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """The limiter reads a clock that does not move: an emptied bucket stays empty."""
    monkeypatch.setattr("app.services.rate_limiter.time", SimpleNamespace(monotonic=lambda: 1000.0))


def canary_body(*, code: str = "K7D2QX", **over: Any) -> bytes:
    return body(
        code=code,
        name=f"{NAME_C} drill",
        path=["Home", PATH_C],
        details={"serial": SERIAL_C, "brand": "Acme"},
        params={"note": PARAM_C},
        **over,
    )


def row_text(row: WebhookCall, *, without_payload_fields: tuple[str, ...] = ()) -> str:
    """The whole stored row as text; ``without_payload_fields`` leaves out declared fields."""
    data = row.model_dump(mode="json")
    payload = data.get("payload")
    if isinstance(payload, dict):
        data["payload"] = {k: v for k, v in payload.items() if k not in without_payload_fields}
    return json.dumps(data, sort_keys=True, default=str)


# --- the leak scan ------------------------------------------------------------------------------


async def test_canaries_never_appear_outside_the_declared_projection(
    _tape_backend, frozen_cap, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    seen: list[str] = []  # every response body and header, every captured log line
    signatures: list[str] = []  # the signature values that went over the wire
    statuses: list[int] = []

    async def send(
        raw: bytes, *, t: int | None = None, secret: str | None = None, **kw: Any
    ) -> Any:
        stamp = now_t() if t is None else t
        if "signature" not in kw:
            signatures.append(sign(raw, secret or SECRET_C, t=stamp))
        resp = await rig.send(raw, t=stamp, secret=secret, **kw)
        statuses.append(resp.status_code)
        seen.append(resp.text + json.dumps(resp.headers.multi_items()))
        return resp

    async with kept_rig(_tape_backend, secret=SECRET_C, settings=WEB_SETTING) as rig:
        admin = {"X-Label-Hub-Key": await _insert_key(["admin"])}
        await set_rules(
            INBOX,
            [([cond("kind", "is", "place")], outcome(print_now("tape-1")))],
        )
        # 200 test delivery, 202 parked, 415, 413, 400, 401, 422, 409, 503, then 429.
        await send(canary_body(test=True), delivery=DELIVERY_C + "-test")
        await send(canary_body(), delivery=DELIVERY_C + "-real")
        await send(canary_body(), delivery=DELIVERY_C + "-415", content_type="text/plain")
        await send(
            canary_body() + b" " * (64 * 1024), delivery=DELIVERY_C + "-413"
        )  # over the limit
        await send(canary_body(), delivery=DELIVERY_C + "-" + "d" * 130)  # 400, id too long
        forged = sign(canary_body(), FORGED_C, t=now_t())
        signatures.append(forged)
        await send(canary_body(), delivery=DELIVERY_C + "-401", signature=forged)
        await send(canary_body(copies=0), delivery=DELIVERY_C + "-422")
        await set_store(rig, {"inbox.max_items": 1})
        await send(canary_body(code="K7D2QY", target_id="second"), delivery=DELIVERY_C + "-409")
        await set_printer_enabled("tape-1", False)
        await send(canary_body(kind="place", code="P7D2QX"), delivery=DELIVERY_C + "-503")
        while kept_execute.cap_limiter.check_and_consume_with_retry_after(
            kept_execute.CAP_KEY, limit_per_minute=kept_execute.CAP_PER_MINUTE
        )[0]:
            pass  # the bucket is empty and, on the frozen clock, stays empty
        await send(canary_body(code="K7D2QZ", target_id="third"), delivery=DELIVERY_C + "-429")

        assert statuses == [200, 202, 415, 413, 400, 401, 422, 409, 503, 429]

        rotated = await rig.client.put(
            f"{HUB_URL}/secret", json={"secret": ROTATED_C}, headers=admin
        )
        assert rotated.status_code == 200, rotated.text
        short = await rig.client.put(f"{HUB_URL}/secret", json={"secret": SHORT_C}, headers=admin)
        assert short.status_code == 422 and short.json()["detail"]["error_code"] == "secret_invalid"
        seen.extend([rotated.text + str(rotated.headers.multi_items()), short.text])
        for url in (HUB_URL, "/api/v1/settings", "/api/v1/settings/export"):
            resp = await rig.client.get(url, headers=admin)
            assert resp.status_code == 200, (url, resp.text)
            seen.append(resp.text)
        listed_resp = await rig.client.get(CALLS_URL, headers=admin)
        assert listed_resp.status_code == 200, listed_resp.text
        call_log_views = [listed_resp.text]  # the call log's own views may show name and path
        listed = listed_resp.json()
        details = []
        for entry in listed["items"] if isinstance(listed, dict) else listed:
            one = await rig.client.get(f"{CALLS_URL}/{entry['id']}", headers=admin)
            assert one.status_code == 200, one.text
            details.append(one.text)
        call_log_views.extend(details)
        rows = await calls()

    assert len(rows) == len(statuses)  # the scan is not vacuous: every call was recorded
    assert details
    outside = "\n".join(seen) + caplog.text
    secret_like = [
        SECRET_C,
        ROTATED_C,
        SHORT_C,
        FORGED_C,
        DELIVERY_C,
        SERIAL_C,
        PARAM_C,
        NAME_C,
        PATH_C,
    ]
    secret_like += [s.split("v1=")[1] for s in signatures] + signatures
    for canary in secret_like:
        assert canary not in outside, canary
    for view in call_log_views:
        for canary in [c for c in secret_like if c not in (NAME_C, PATH_C)]:
            assert canary not in view, canary
    # The call log: the declared projection may carry name and path, nothing else carries any.
    for row in rows:
        text = row_text(row, without_payload_fields=("name", "path"))
        for canary in secret_like:
            assert canary not in text, (row.http_status, canary)
    # ... and the projection is real: the accepted, authenticated row holds name and path.
    accepted = next(r for r in rows if r.http_status == 202)
    assert isinstance(accepted.payload, dict)
    assert NAME_C in accepted.payload["name"] and PATH_C in json.dumps(accepted.payload["path"])
    assert accepted.dropped_fields >= 2  # params and details.serial: dropped, counted
    assert accepted.payload["params"] == {}  # the values are gone, the key stays
    assert SERIAL_C not in json.dumps(accepted.payload)


async def test_call_log_row_has_no_signature_or_secret_header(_tape_backend) -> None:
    async with kept_rig(_tape_backend, secret=SECRET_C, settings=WEB_SETTING) as rig:
        await set_rules(INBOX, COPIES5)
        raw, t = canary_body(), now_t()
        ok = await rig.send(
            raw,
            t=t,
            delivery=DELIVERY_C,
            extra=[
                ("Authorization", "Bearer lh_pat_invented-not-a-key"),
                ("Cookie", "session=invented-cookie-value"),
                ("User-Agent", "kept-test/1"),
            ],
        )
        bad = await rig.send(raw, t=t, signature="t=1,v1=" + "0" * 64, delivery=DELIVERY_C)
        assert (ok.status_code, bad.status_code) == (202, 401)
        rows = await calls()
    assert len(rows) == 2
    columns = set(WebhookCall.model_fields)
    assert not any("header" in name for name in columns)  # no column could hold request headers
    for row in rows:
        text = row_text(row)
        for forbidden in (
            SECRET_C,
            DELIVERY_C,
            sign(raw, SECRET_C, t=t),
            "Kept-Signature",
            "Kept-Delivery",
            "Authorization",
            "invented-cookie-value",
            "lh_pat_invented",
        ):
            assert forbidden not in text, forbidden


async def test_authenticated_kept_rows_have_their_own_cap(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhook_call_log, "MAX_KEYED_ROWS", 5)
    monkeypatch.setattr(webhook_call_log, "MAX_UNKEYED_ROWS", 3)
    async with kept_rig(_tape_backend, secret=SECRET_C, settings=WEB_SETTING) as rig:
        for i in range(8):
            resp = await rig.send(
                body(name=f"Keyed {i}", test=True), delivery=f"keyed-{i}", t=now_t()
            )
            assert resp.status_code == 200
        keyed = [c for c in await calls() if c.authenticated]
        assert len(keyed) == 5
        assert [c.payload["name"] for c in keyed] == [f"Keyed {i}" for i in range(3, 8)]  # newest
        for i in range(10):  # an anonymous flood beyond its own cap
            assert (
                await rig.send(canary_body(), signature="garbage", delivery=f"x{i}")
            ).status_code == 401
        rows = await calls()
    assert [c.authenticated for c in rows].count(True) == 5  # the flood evicted none of them
    assert [c.authenticated for c in rows].count(False) <= 3


async def test_kept_calls_are_not_replayable(_tape_backend) -> None:
    async with kept_rig(_tape_backend, secret=SECRET_C, settings=WEB_SETTING) as rig:
        admin = {"X-Label-Hub-Key": await _insert_key(["admin"])}
        await set_rules(INBOX, [([], outcome(print_now("tape-1")))])
        await set_printer_enabled("tape-1", False)
        refused = await rig.send(canary_body(), delivery=DELIVERY_C, t=now_t())
        assert refused.status_code == 503  # the configuration refusal P3 replays for Grocy
        (row,) = await calls()
        assert row.authenticated and row.reason == "kept_label_printer_unavailable"
        replay = await rig.client.post(f"{CALLS_URL}/{row.id}/replay", headers=admin)
    assert replay.status_code == 409, replay.text
    assert replay.json()["detail"]["error_code"] == "replay_not_allowed"
