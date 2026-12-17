# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook end to end, with a signing sender (1.9.0 P5a, #489, spec 6 and 8).

A real app and lifespan (``KeptRig``: a tape, a roll and a sheet printer with fakes) receive
deliveries signed the way Kept signs them: by the Python sender of
``tests/helpers/kept_sender.py`` and by its Node twin ``frontend/e2e/helpers/keptSender.ts`` (run
as a child process). Every name, code and secret is invented.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from app.models.inbox import InboxItem
from app.models.job import Job
from app.models.rules import IntegrationPrintDefault, PrintRule
from httpx import ASGITransport
from sqlalchemy import delete, select
from sqlmodel import col

from tests.helpers.kept_rig import (
    KEPT_SECRET,
    KEPT_URL,
    KeptRig,
    _cells,
    _page_polls_at_once,
    _tape_backend,
    kept_rig,
)
from tests.helpers.kept_sender import delivery_body, kept_headers, sign
from tests.integration.api.test_sheet_print_api import _sheet as new_sheet
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = [pytest.mark.asyncio, pytest.mark.repo_guard]  # reads frontend/e2e (the Node sender)

__all__ = ["_page_polls_at_once", "_tape_backend"]

NODE_MIN = (22, 18)  # type stripping is on by default from here
NODE_SENDER = Path(__file__).resolve().parents[3] / "frontend" / "e2e" / "helpers" / "keptSender.ts"
WEB = {"integrations.kept.web_url": "https://kept.example.invalid"}
L3 = {"kind": "content_type", "content_type": "qr_three_lines"}
INBOX = {"target": "inbox", "layout": L3}
SHEET_TYPE = "acme-t1"
NAME_MAX = 512  # spec 8.1: ``name`` is 1 to 512 characters
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
CLOCK: set[int] = set()


@pytest.fixture(autouse=True)
def _fresh_clock() -> None:
    CLOCK.clear()


def fresh_t() -> int:
    """A signed time never handed out before (so each body differs), the nearest to now."""
    t = int(time.time())
    while t in CLOCK:
        t -= 1
    CLOCK.add(t)
    return t


def body(kind: str = "thing", **over: Any) -> bytes:
    over.setdefault("test", False)
    return delivery_body(kind, **over)


def print_now(printer: str, **over: Any) -> dict[str, Any]:
    return {"target": "print_now", "printer": printer, "layout": L3, **over}


async def set_rules(
    default: dict[str, Any],
    rules: list[tuple[list[dict[str, Any]], dict[str, Any]]] = (),  # type: ignore[assignment]
) -> None:
    async with _factory()() as s:
        await s.execute(delete(PrintRule).where(col(PrintRule.integration) == "kept"))
        await s.execute(
            delete(IntegrationPrintDefault).where(
                col(IntegrationPrintDefault.integration) == "kept"
            )
        )
        s.add(IntegrationPrintDefault(integration="kept", decision=default, version=1))
        for position, (conditions, outcome) in enumerate(rules):
            s.add(
                PrintRule(
                    id=uuid4(),
                    integration="kept",
                    position=position,
                    name=f"rule {position}",
                    conditions=conditions,
                    outcome={"kind": "print", "decisions": [outcome]},
                )
            )
        await s.commit()


def is_kind(kind: str) -> list[dict[str, Any]]:
    return [{"property": "kind", "op": "is", "value": kind}]


async def until(predicate: Callable[[], Awaitable[bool]], timeout: float = 8.0) -> None:
    async with asyncio.timeout(timeout):
        while not await predicate():
            await asyncio.sleep(0.02)


async def jobs() -> list[Job]:
    async with _factory()() as s:
        return list((await s.execute(select(Job).order_by(col(Job.created_at)))).scalars())


async def lines() -> list[InboxItem]:
    async with _factory()() as s:
        rows = await s.execute(select(InboxItem).order_by(col(InboxItem.created_at)))
        return list(rows.scalars())


def require_node() -> None:
    """Node 22.18 or newer runs the TypeScript sender unbuilt. Locally a missing or old Node skips
    the test; under CI (``CI`` is set, where the job installs Node from ``frontend/.nvmrc``) it
    fails, so the agreement gate cannot go quiet."""
    problem = ""
    found = shutil.which("node")
    if found is None:
        problem = "node is not installed"
    else:
        out = subprocess.run([found, "--version"], capture_output=True, text=True, timeout=30)
        match = re.match(r"v(\d+)\.(\d+)", out.stdout)
        if match is None or (int(match[1]), int(match[2])) < NODE_MIN:
            problem = f"node {out.stdout.strip()!r} is older than {NODE_MIN[0]}.{NODE_MIN[1]}"
    if problem:
        if os.environ.get("CI"):
            pytest.fail(problem)
        pytest.skip(problem)


def node_sign(raw: bytes, secret: str, t: int) -> str:
    """The header value the Node sender computes for the exact ``raw`` bytes."""
    done = subprocess.run(
        ["node", str(NODE_SENDER), secret, str(t)],
        input=raw,
        capture_output=True,
        check=True,
        timeout=30,
    )
    return done.stdout.decode()


async def admin_headers() -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key(["admin"])}


async def second_device(rig: KeptRig) -> httpx.AsyncClient:
    """A second client of the same app: its own connection; app, database and key are shared."""
    transport = ASGITransport(app=rig.app)
    return httpx.AsyncClient(transport=transport, base_url="http://other")


# --- the happy paths --------------------------------------------------------------------------


async def test_signed_thing_delivery_prints_on_the_roll_and_a_second_device_sees_a_parked_container(
    _tape_backend,
) -> None:
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(INBOX, [(is_kind("thing"), print_now("ql-1"))])
        thing = await rig.send(body("thing"), t=fresh_t(), delivery="d-thing")
        box = await rig.send(
            body("container", short_code="C2D2QX", name="Storage box"),
            t=fresh_t(),
            delivery="d-box",
        )
        assert (thing.status_code, thing.json()["outcome"]) == (202, "printed"), thing.text
        assert (box.status_code, box.json()["outcome"]) == (202, "parked"), box.text
        (job,) = await jobs()
        assert job.printer_id == rig.ql_id
        assert job.payload["label_data"]["primary_id"] == "Cordless drill"
        assert job.payload["label_data"]["qr_payload"] == "https://kept.example.invalid/l/K7D2QX"
        headers = await admin_headers()
        async with await second_device(rig) as other:
            listed = await other.get("/api/v1/inbox", headers=headers)
    assert listed.status_code == 200, listed.text
    (parked,) = listed.json()["items"]
    assert parked["title"] == "Storage box"
    assert parked["source_app"] == "kept" and parked["item_ref"] == "C2D2QX"


async def test_three_container_deliveries_then_one_sheet_run_from_the_cart(_tape_backend) -> None:
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(INBOX)
        names = ["Box one", "Box two", "Box three"]
        for n, name in enumerate(names):
            sent = await rig.send(
                body("container", short_code=f"B{n}D2QX", name=name),
                t=fresh_t(),
                delivery=f"d-box-{n}",
            )
            assert sent.json()["outcome"] == "parked", sent.text
        headers = await admin_headers()
        listed = await rig.client.get("/api/v1/inbox", headers=headers)
        cart = listed.json()["items"]
        assert [line["title"] for line in cart] == names
        sheet = await new_sheet(key=SHEET_TYPE)
        printed = await rig.client.post(
            "/api/v1/inbox/sheet/print/page-1",
            json={
                "items": [{"id": line["id"], "version": line["version"]} for line in cart],
                "placements": [{"sheet": sheet}],
            },
            headers=headers,
        )
        assert printed.status_code == 202, printed.text

        async def settled() -> bool:
            used = [c for _code, c in await _cells() if c.state == "used"]
            emptied = (await rig.client.get("/api/v1/inbox", headers=headers)).json()["items"]
            return len(used) == 3 and emptied == []

        await until(settled)
        cells = [c for _code, c in await _cells() if c.state == "used"]
        assert sorted(c.purpose or "" for c in cells) == sorted(names)
        assert len(await jobs()) == 1  # one sheet run, one job, three cells
        assert rig.page.print_jobs() == 1  # one page for the three cells


# --- rotation ---------------------------------------------------------------------------------


async def test_rotation_keeps_the_old_secret_valid_for_an_hour_then_refuses_it(
    _tape_backend,
) -> None:
    new_secret = "rotated-invented-secret-" + "fedcba9876543210" * 2
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(INBOX)
        secrets = rig.app.state.kept_webhook_secrets
        start = time.time()
        clock = {"now": start}
        # ``_clock`` is the private seam of ``KeptWebhookSecrets(store, clock=time.time)``: main.py
        # builds the object without a parameter, so the test replaces the attribute (no sleeping).
        secrets._clock = lambda: clock["now"]
        async with _factory()() as s:
            await secrets.rotate(s, new_secret)
        before = await rig.send(body(), t=fresh_t(), delivery="d-old-1", secret=KEPT_SECRET)
        fresh = await rig.send(
            body("container", short_code="C1D2QX"),
            t=fresh_t(),
            delivery="d-new-1",
            secret=new_secret,
        )
        clock["now"] = start + 3599
        just_in = await rig.send(
            body("place", short_code="P1D2QX"),
            t=fresh_t(),
            delivery="d-old-2",
            secret=KEPT_SECRET,
        )
        clock["now"] = start + 3601
        too_late = await rig.send(
            body("container", short_code="C2D2QX"),
            t=fresh_t(),
            delivery="d-old-3",
            secret=KEPT_SECRET,
        )
        still_new = await rig.send(
            body("container", short_code="C3D2QX"),
            t=fresh_t(),
            delivery="d-new-2",
            secret=new_secret,
        )
        stored = await lines()
    assert [r.status_code for r in (before, fresh, just_in)] == [202, 202, 202]
    assert before.json()["outcome"] == "parked" and fresh.json()["outcome"] == "parked"
    assert (too_late.status_code, still_new.status_code) == (401, 202)
    assert too_late.json()["detail"]["error_code"] == "invalid_signature"
    # thing, two containers, place: the refused container stored nothing. Each has its own short
    # code: one short code is one entity, and a line with the same code and the same lines merges.
    assert len(stored) == 4


# --- test webhook -----------------------------------------------------------------------------


async def test_test_webhook_sample_prints_nothing_and_appears_in_the_call_log(
    _tape_backend,
) -> None:
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(print_now("ql-1"))  # a naive receiver would print this
        resp = await rig.send(
            delivery_body("thing"), t=fresh_t(), delivery="d-test", test_header=True
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["outcome"] == "test"
        assert await jobs() == [] and await lines() == []
        headers = await admin_headers()
        listed = await rig.client.get(
            "/api/v1/admin/webhook-calls", params={"integration": "kept"}, headers=headers
        )
        assert listed.status_code == 200, listed.text
        (call,) = listed.json()
        assert (call["route"], call["outcome"], call["http_status"]) == ("kept/label", "test", 200)
        detail = await rig.client.get(f"/api/v1/admin/webhook-calls/{call['id']}", headers=headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()["payload"]["name"] == "Cordless drill"
        # the sample is usable as the rule tester's input, and the tester prints nothing either
        tested = await rig.client.post(
            "/api/v1/print-rules/test",
            json={"integration": "kept", "payload": detail.json()["payload"]},
            headers=headers,
        )
        assert tested.status_code == 200, tested.text
        assert await jobs() == [] and await lines() == []


# --- hostile text -----------------------------------------------------------------------------

HOSTILE = (
    '<img src=x onerror=alert(1)><script>alert("x")</script>'
    '\x00\x07\x1b[31m&amp;\u202e "' + "'" + " {{7*7}} `$(id)`"
)


def only_bounded_text(
    value: Any, *, limit: int = NAME_MAX, where: str = "$", controls: bool = True
) -> None:
    """Every string in ``value`` is at most ``limit`` long and holds no control character."""
    if isinstance(value, str):
        assert not controls or CONTROLS.search(value) is None, f"{where}: {value[:60]!r}"
        assert len(value) <= limit, f"{where}: {len(value)} characters"
    elif isinstance(value, dict):
        for key, item in value.items():
            only_bounded_text(item, limit=limit, where=f"{where}.{key}", controls=controls)
    elif isinstance(value, list):
        for n, item in enumerate(value):
            only_bounded_text(item, limit=limit, where=f"{where}[{n}]", controls=controls)


async def test_hostile_text_is_inert(_tape_backend) -> None:
    # Spec 8.1 bounds ``name`` to 512: 10 000 characters are REFUSED (422 kept_label_invalid) and
    # nothing is stored. The "reaches every surface" half therefore uses the longest name the
    # schema allows.
    longest = (HOSTILE * 20)[:NAME_MAX]
    assert len(longest) == NAME_MAX
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(INBOX, [(is_kind("thing"), print_now("ql-1"))])
        huge = await rig.send(body("place", name="A" * 10_000), t=fresh_t(), delivery="d-huge")
        assert huge.status_code == 422, huge.text
        assert huge.json()["detail"]["error_code"] == "kept_label_invalid"
        assert "A" * 100 not in huge.text
        assert await jobs() == [] and await lines() == []

        parked = await rig.send(
            body("place", name=longest, short_code="P2D2QX"), t=fresh_t(), delivery="d-park"
        )
        printed = await rig.send(body("thing", name=longest), t=fresh_t(), delivery="d-print")
        assert (parked.status_code, printed.status_code) == (202, 202), (parked.text, printed.text)
        headers = await admin_headers()

        # the cart: markup stays text, controls are gone, the name is bounded
        cart = (await rig.client.get("/api/v1/inbox", headers=headers)).json()
        only_bounded_text(cart)
        assert "<script>" in str(cart)
        # the label that went to the printer
        (job,) = await jobs()
        only_bounded_text(job.payload["label_data"])
        assert "<script>" in str(job.payload["label_data"])

        # the call log: the list, the details; exactly one refused call, which kept no payload
        listed = await rig.client.get(
            "/api/v1/admin/webhook-calls", params={"integration": "kept"}, headers=headers
        )
        only_bounded_text(listed.json())
        details = {}
        for call in listed.json():
            got = await rig.client.get(f"/api/v1/admin/webhook-calls/{call['id']}", headers=headers)
            assert got.status_code == 200, got.text
            details[call["id"]] = (call, got.json())
        rejected = [d for c, d in details.values() if c["outcome"] == "rejected"]
        assert len(rejected) == 1
        assert rejected[0]["payload"] is None  # the refused 10 000 character name is not kept
        # The log keeps the sender's projected text as it came, so its bound is the raw one
        # (4 x the cleaned limit, spec 8.1), not 512; the viewer escapes what it holds.
        for _call, got in details.values():
            only_bounded_text(got, limit=4 * NAME_MAX, where="call-log", controls=False)

        # the tester, run on the sample the call log holds of the parked delivery
        sample = next(
            d["payload"]
            for c, d in details.values()
            if c["outcome"] == "parked" and d["payload"] is not None
        )
        assert sample["name"] and "<script>" in sample["name"]
        tested = await rig.client.post(
            "/api/v1/print-rules/test",
            json={"integration": "kept", "payload": sample},
            headers=headers,
        )
        assert tested.status_code == 200, tested.text
        only_bounded_text(tested.json())
        assert tested.json()["label"] is not None
        assert "<script>" in str(tested.json()["label"])
        # an unreadable (10 000 character) sample gives no label and no echo
        tested = await rig.client.post(
            "/api/v1/print-rules/test",
            json={
                "integration": "kept",
                "payload": {
                    "event": "label.print",
                    "kind": "thing",
                    "short_code": "K7D2QX",
                    "name": "A" * 10_000,
                },
            },
            headers=headers,
        )
        assert tested.status_code == 200, tested.text
        assert tested.json()["label"] is None
        assert "A" * 600 not in tested.text


async def test_the_call_log_keeps_the_raw_name_up_to_four_times_the_limit(_tape_backend) -> None:
    """2048 characters (4 x 512) that clean to ``ok`` are accepted, 2049 are refused (spec 8.1)."""
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(INBOX)
        fits = "\x00\x07\x1b\u202e" * 511 + "\x00\x07" + "ok"
        assert len(fits) == 4 * NAME_MAX
        over = fits + "\x00"
        ok = await rig.send(
            body("place", name=fits, short_code="P2D2QX"), t=fresh_t(), delivery="d-fits"
        )
        refused = await rig.send(
            body("place", name=over, short_code="P3D2QX"), t=fresh_t(), delivery="d-over"
        )
        headers = await admin_headers()
        cart = (await rig.client.get("/api/v1/inbox", headers=headers)).json()["items"]
        listed = (
            await rig.client.get(
                "/api/v1/admin/webhook-calls", params={"outcome": "parked"}, headers=headers
            )
        ).json()
        got = await rig.client.get(
            f"/api/v1/admin/webhook-calls/{listed[0]['id']}", headers=headers
        )
    assert (ok.status_code, refused.status_code) == (202, 422), (ok.text, refused.text)
    assert refused.json()["detail"]["error_code"] == "kept_label_invalid"
    assert [line["title"] for line in cart] == ["ok"]  # the cart holds the cleaned name
    stored = got.json()["payload"]["name"]
    assert len(stored) == 4 * NAME_MAX  # the log holds it as sent, at the raw bound
    assert CONTROLS.search(stored) is not None


# --- the two senders agree --------------------------------------------------------------------


async def test_the_node_and_python_senders_agree(_tape_backend) -> None:
    require_node()
    secret = KEPT_SECRET
    t = 1_765_000_000
    # Spacing and an escaped non-ASCII character: a signer that re-serialises signs other bytes.
    spaced = (
        b'{ "event": "label.print",  "kind": "place", "short_code": "P2D2QX", '
        b'"name": "Caf\\u00e9 shelf", "copies": 1, "test": false }'
    )
    for raw in (body("thing"), spaced):
        assert node_sign(raw, secret, t) == sign(raw, secret, t=t)
    # and the hub accepts the Node signature over exactly those bytes
    async with kept_rig(_tape_backend, settings=WEB) as rig:
        await set_rules(INBOX)
        now = int(time.time())
        signed = node_sign(spaced, secret, now)
        headers = kept_headers(spaced, secret, t=now, delivery="d-node")
        headers["Kept-Signature"] = signed
        resp = await rig.client.post(KEPT_URL, content=spaced, headers=headers)
        assert resp.status_code == 202, resp.text
        assert resp.json()["outcome"] == "parked"
