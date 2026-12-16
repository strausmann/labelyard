# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook, part one: the request gates, test deliveries, the guardrail entry and the
call log (1.9.0 P5a, #489, spec 6.1 steps 1 to 9 up to the test branch).

A real app and lifespan against a temp database with a tape, a roll and a page printer
(``KeptRig``). Every secret, signature, name and delivery id is an invented test value; the canary
strings of the leak test are made up for it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.api import webhook_call_log
from app.auth.dependencies import kept_webhook_context
from app.inbox import idempotency as idem
from app.integrations.kept import once
from app.integrations.kept.webhook_secret import KeptWebhookSecrets
from app.models.inbox import InboxIdempotency, InboxItem
from app.models.job import Job
from app.models.webhook_call import WebhookCall
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore
from app.settings_store.registry import KEPT_WEBHOOK_SECRET_KEY
from sqlalchemy import func, select
from sqlmodel import col

from tests.helpers.kept_rig import (  # noqa: F401  (autouse fixtures of the rigs)
    KEPT_SECRET,
    KEPT_URL,
    KeptRig,
    _page_polls_at_once,
    _tape_backend,
    kept_rig,
)
from tests.helpers.kept_sender import delivery_body, sign
from tests.helpers.routes import iter_api_routes
from tests.integration.api.test_sheet_types_api import _factory
from tests.unit.api.test_route_auth_coverage_guardrail import (
    _PUBLIC_BY_DESIGN,
    _RECOGNISED_AUTH_MARKERS,
    _collect_dependency_qualnames,
)

pytestmark = pytest.mark.asyncio

__all__ = ["_page_polls_at_once", "_tape_backend"]

TEST_BODY = delivery_body()  # the recorded test delivery: ``"test": true``
REAL_BODY = delivery_body(test=False)


async def _calls() -> list[WebhookCall]:
    async with _factory()() as s:
        rows = await s.execute(
            select(WebhookCall)
            .where(col(WebhookCall.route) == "kept/label")
            .order_by(col(WebhookCall.received_at), col(WebhookCall.id))
        )
        return list(rows.scalars())


async def _kept_scopes() -> list[str]:
    async with _factory()() as s:
        rows = await s.execute(
            select(col(InboxIdempotency.scope_key)).where(
                col(InboxIdempotency.scope_key).like("kept-webhook%")
            )
        )
        return sorted(rows.scalars())


async def _count(model: Any) -> int:
    async with _factory()() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


def _digest(body: bytes, t: int) -> str:
    return hashlib.sha256(f"{t}.".encode() + body).hexdigest()


def _code(resp: Any) -> str:
    return str(resp.json()["detail"]["error_code"])


# --- the order of the gates ------------------------------------------------------------------


async def test_disabled_answers_503_before_anything_else(_tape_backend) -> None:
    async with kept_rig(_tape_backend, enabled=False) as rig:
        # A form post with a forged signature: only the switch can have produced the answer.
        resp = await rig.send(content_type="text/plain", signature="t=1,v1=" + "0" * 64)
    assert resp.status_code == 503
    assert _code(resp) == "kept_label_disabled"


async def test_non_json_415_before_signature(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        forged = await rig.send(content_type="text/plain", signature="t=1,v1=" + "0" * 64)
        lookalike = await rig.send(content_type="application/jsonx")
        missing = await rig.send(content_type=None)
    for resp in (forged, lookalike, missing):
        assert resp.status_code == 415, resp.text
        assert _code(resp) == "json_required"


async def test_json_media_type_with_parameters_is_accepted(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(TEST_BODY, content_type="application/json; charset=utf-8")
    assert resp.status_code == 200, resp.text


async def test_body_over_64_kib_413_and_exactly_64_kib_is_accepted(_tape_backend) -> None:
    limit = 64 * 1024
    async with kept_rig(_tape_backend) as rig:
        at_limit = await rig.send(TEST_BODY + b" " * (limit - len(TEST_BODY)))
        over = await rig.send(TEST_BODY + b" " * (limit + 1 - len(TEST_BODY)))
    assert at_limit.status_code == 200, at_limit.text
    assert at_limit.json()["outcome"] == "test"
    assert over.status_code == 413
    assert _code(over) == "body_too_large"


async def test_every_signature_failure_is_one_401_text(_tape_backend) -> None:
    now = int(time.time())
    good = sign(TEST_BODY, KEPT_SECRET, t=now)
    async with kept_rig(_tape_backend) as rig:
        answers = [
            await rig.send(TEST_BODY, drop=("Kept-Signature",)),  # missing
            await rig.send(TEST_BODY, signature="garbage"),  # malformed
            await rig.send(TEST_BODY, secret="a-wrong-invented-secret-" + "x" * 20),  # wrong
            await rig.send(TEST_BODY, t=now - 3600),  # stale
            await rig.send(TEST_BODY, signature=good.replace("v1=", "v1=0")[:-1]),  # wrong MAC
        ]
        # No secret at all: the switch stays on, the stored secret is gone.
        async with _factory()() as s:
            await rig.app.state.settings_store.set_managed(s, {KEPT_WEBHOOK_SECRET_KEY: ""})
        answers.append(await rig.send(TEST_BODY))
    assert [a.status_code for a in answers] == [401] * 6
    first = answers[0]
    assert _code(first) == "invalid_signature"
    for other in answers[1:]:
        assert other.content == first.content
        assert dict(other.headers) == dict(first.headers)


async def test_signature_failure_reason_in_the_call_log(_tape_backend) -> None:
    now = int(time.time())
    async with kept_rig(_tape_backend) as rig:
        await rig.send(TEST_BODY, drop=("Kept-Signature",))
        await rig.send(TEST_BODY, signature="garbage")
        await rig.send(TEST_BODY, secret="a-wrong-invented-secret-" + "x" * 20)
        await rig.send(TEST_BODY, t=now - 3600)
        async with _factory()() as s:
            await rig.app.state.settings_store.set_managed(s, {KEPT_WEBHOOK_SECRET_KEY: ""})
        await rig.send(TEST_BODY)
    reasons = [c.reason for c in await _calls()]
    assert reasons == [
        "signature_missing",
        "signature_malformed",
        "signature_mismatch",
        "timestamp_stale",
        "secret_not_set",
    ]
    assert all(c.authenticated is False and c.http_status == 401 for c in await _calls())


async def test_an_undecryptable_secret_answers_secret_not_set(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        lost = SettingsStore(SecretBox(b"another-secret-key-0123456789abc"))
        async with _factory()() as s:
            await lost.load(s)
        secrets = KeptWebhookSecrets(lost)
        assert secrets.secret_state() == "undecryptable"
        assert secrets.enabled() is True
        rig.app.state.kept_webhook_secrets = secrets
        resp = await rig.send(TEST_BODY)
    assert resp.status_code == 401
    assert _code(resp) == "invalid_signature"
    assert [c.reason for c in await _calls()] == ["secret_not_set"]


async def test_valid_signature_marks_the_call_authenticated(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhook_call_log, "MAX_UNKEYED_ROWS", 3)
    async with kept_rig(_tape_backend) as rig:
        ok = await rig.send(TEST_BODY)
        for _ in range(6):  # an unauthenticated flood beyond the unauthenticated cap
            await rig.send(TEST_BODY, signature="garbage")
    assert ok.status_code == 200
    calls = await _calls()
    assert [c.authenticated for c in calls].count(True) == 1
    assert [c.authenticated for c in calls].count(False) == 3  # the flood is capped, not the log
    assert next(c for c in calls if c.authenticated).outcome == "test"


async def test_authorization_header_is_ignored_and_a_refused_call_with_it_is_still_recorded(
    _tape_backend,
) -> None:
    # The plan expected the call log to hide a refused call that carries ``Authorization`` (the
    # I8 rule). That rule only applies to ``POST /inbox/items``; on this route such a call is
    # recorded like any other unauthenticated one, which is what the operator needs to see.
    async with kept_rig(_tape_backend) as rig:
        auth = [("Authorization", "Bearer lh_pat_invented-not-a-key")]
        accepted = await rig.send(TEST_BODY, extra=auth)
        refused = await rig.send(TEST_BODY, signature="garbage", extra=auth)
    # The header takes no part in authentication, in either direction.
    assert accepted.status_code == 200
    assert refused.status_code == 401
    assert _code(refused) == "invalid_signature"
    calls = await _calls()
    assert [(c.http_status, c.authenticated, c.reason) for c in calls] == [
        (200, True, None),
        (401, False, "signature_malformed"),
    ]


# --- the delivery id and the repeat -----------------------------------------------------------


async def test_delivery_id_missing_or_invalid_400(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        answers = [
            await rig.send(TEST_BODY, delivery=None),
            await rig.send(TEST_BODY, delivery=""),
            await rig.send(TEST_BODY, delivery="d" * 129),
            await rig.send(
                TEST_BODY, delivery=None, extra=[("Kept-Delivery", "café".encode("latin-1"))]
            ),
            await rig.send(TEST_BODY, delivery="first", extra=[("Kept-Delivery", "second")]),
        ]
    for resp in answers:
        assert resp.status_code == 400, resp.text
        assert _code(resp) == "delivery_id_invalid"
    assert {c.reason for c in await _calls()} == {"delivery_id_invalid"}
    assert await _kept_scopes() == []


async def test_a_delivery_id_of_128_printable_characters_is_accepted(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(TEST_BODY, delivery=" " + "d" * 126 + "~")
    assert resp.status_code == 200


async def _seed_final_delivery(body: bytes, t: int, *, final: bool = True) -> tuple[str, str, str]:
    """A delivery handled earlier (one parked line, one job), keyed by the digest of ``body``."""
    digest = _digest(body, t)
    item, job = str(uuid4()), str(uuid4())
    expected = once.ExpectedUnits(park=True, print_copies=(1,), fingerprint="0" * 16)
    async with _factory()() as s:
        created = await once.reserve(
            s,
            delivery_id="seeded-1",
            binding="b" * 64,
            digest=digest,
            rules_version="1",
            expected=expected,
        )
        assert isinstance(created, once.Created)
        if final:
            for unit, items, jobs in (("park", [UUID(item)], []), ("print:0:0", [], [UUID(job)])):
                assert isinstance(await once.claim_unit(s, d0=digest, unit=unit), once.Claimed)
                await once.finalize_unit(s, d0=digest, unit=unit, item_ids=items, job_ids=jobs)
            assert await once.finalize_delivery(s, d0=digest, outcome="mixed")
    return digest, item, job


async def test_duplicate_answers_200_with_the_first_ids(_tape_backend) -> None:
    t = int(time.time())
    _d0, item, job = await _seed_final_delivery(REAL_BODY, t)
    async with kept_rig(_tape_backend) as rig:
        # The delivery id is irrelevant: the signed message is the identity.
        resp = await rig.send(REAL_BODY, t=t, delivery="a-completely-different-id")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"outcome": "duplicate", "item_ids": [item], "job_ids": [job]}
    call = (await _calls())[-1]
    assert (call.outcome, call.http_status) == ("duplicate", 200)
    assert call.inbox_item_ids == [item] and call.job_ids == [job]


async def test_an_open_delivery_is_not_a_fast_path_duplicate(_tape_backend) -> None:
    t = int(time.time())
    await _seed_final_delivery(REAL_BODY, t, final=False)
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(REAL_BODY, t=t)
    # No unit row exists, so the locked path rewrites the plan and resumes: the preset default
    # parks the label (an open delivery is decided by the locked path, never by the peek).
    assert resp.status_code == 202, resp.text
    assert resp.json()["outcome"] == "parked"


# --- the body --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"kind": "gadget"}, "kept_label_invalid"),
        ({"event": "label.other"}, "kept_label_invalid"),
        ({"name": ""}, "kept_label_invalid"),
        ({"short_code": "NOPE"}, "kept_label_invalid"),
        ({"copies": 0}, "kept_label_invalid"),
        ({"copies": 100}, "kept_label_invalid"),
        ({"copies": "3"}, "kept_label_invalid"),
        ({"test": "true"}, "kept_label_invalid"),
        ({"copies": 11}, "kept_copies_too_many"),
        ({"copies": 99}, "kept_copies_too_many"),
    ],
)
async def test_payload_invalid_and_copies_refused_with_fixed_texts(
    _tape_backend, overrides: dict[str, Any], code: str
) -> None:
    body = delivery_body(**{"test": False, **overrides})
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(body)
    assert resp.status_code == 422, resp.text
    assert _code(resp) == code
    assert set(resp.json()["detail"]) == {"error_code", "error_message"}
    assert "Cordless drill" not in resp.text
    assert (await _calls())[-1].reason == (
        "payload_invalid" if code == "kept_label_invalid" else "copies_too_many"
    )
    assert await _kept_scopes() == []


@pytest.mark.parametrize("raw", [b"not json", b"[]", b"7", b'{"event": "label.print"', b"[" * 5000])
async def test_a_body_that_is_not_a_label_object_422(_tape_backend, raw: bytes) -> None:
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(raw)
    assert resp.status_code == 422
    assert _code(resp) == "kept_label_invalid"


async def test_a_test_delivery_is_checked_like_any_other_before_it_answers(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        invalid = await rig.send(delivery_body(test=True, kind="gadget"))
        too_many = await rig.send(delivery_body(test=True, copies=11), delivery="d-2")
    assert (invalid.status_code, _code(invalid)) == (422, "kept_label_invalid")
    assert (too_many.status_code, _code(too_many)) == (422, "kept_copies_too_many")
    assert await _kept_scopes() == []


# --- test deliveries -------------------------------------------------------------------------


async def test_test_delivery_answers_200_and_stores_nothing(_tape_backend) -> None:
    t = int(time.time())
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(TEST_BODY, t=t, test_header=True)
    assert resp.status_code == 200, resp.text
    assert resp.json()["outcome"] == "test"
    assert resp.json()["item_ids"] == [] and resp.json()["job_ids"] == []
    assert await _count(InboxItem) == 0
    assert await _count(Job) == 0
    digest = _digest(TEST_BODY, t)
    # One final state row and its signed-message alias; no delivery-id alias, no unit row.
    assert await _kept_scopes() == [f"kept-webhook-sig:{digest}", f"kept-webhook-state:{digest}"]
    async with _factory()() as s:
        state = await idem.fetch(s, f"kept-webhook-state:{digest}")
        assert state is not None and state.job_ids == []
    calls = await _calls()
    assert [(c.outcome, c.http_status, c.authenticated) for c in calls] == [("test", 200, True)]


async def test_a_repeated_test_delivery_is_a_duplicate_and_adds_nothing(_tape_backend) -> None:
    t = int(time.time())
    async with kept_rig(_tape_backend) as rig:
        first = await rig.send(TEST_BODY, t=t)
        again = await rig.send(TEST_BODY, t=t, delivery="another-id")
    assert first.json()["outcome"] == "test"
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert len(await _kept_scopes()) == 2


async def test_body_decides_not_the_header(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        real_with_header = await rig.send(REAL_BODY, test_header=True, delivery="d-real")
        test_without_header = await rig.send(TEST_BODY, test_header=False, delivery="d-test")
    # ``false`` in the signed body is a real delivery whatever the header says: it is not
    # answered as a test (the preset default parks it).
    assert real_with_header.status_code == 202, real_with_header.text
    assert real_with_header.json()["outcome"] == "parked"
    assert test_without_header.status_code == 200
    assert test_without_header.json()["outcome"] == "test"
    assert [c.outcome for c in await _calls()].count("test") == 1
    # the test delivery's two rows, plus the real one's state row, two aliases and park unit
    assert len(await _kept_scopes()) == 2 + 4


async def test_a_hostile_label_url_in_a_test_delivery_is_ignored(_tape_backend) -> None:
    body = delivery_body(test=True, label_url="http://169.254.169.254/latest/meta-data/")
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(body)
    assert resp.status_code == 200
    call = (await _calls())[-1]
    assert "label_url" not in json.dumps(call.payload)
    assert "169.254" not in json.dumps(call.model_dump(mode="json"))


async def test_test_delivery_with_a_bad_signature_401(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(TEST_BODY, secret="a-wrong-invented-secret-" + "x" * 20)
    assert resp.status_code == 401
    assert await _kept_scopes() == []


async def test_a_storage_error_while_remembering_a_test_answers_a_fixed_500(
    _tape_backend, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("canary-storage-message " + KEPT_SECRET)

    monkeypatch.setattr(once, "record_test", broken)
    caplog.set_level(logging.DEBUG)
    async with kept_rig(_tape_backend) as rig:
        resp = await rig.send(TEST_BODY)
    assert resp.status_code == 500
    assert _code(resp) == "kept_label_failed"
    assert "canary-storage-message" not in resp.text + caplog.text
    assert KEPT_SECRET not in resp.text + caplog.text
    assert await _kept_scopes() == []


# --- the guardrail entry and the principal ---------------------------------------------------


async def test_route_is_registered_as_signature_authenticated(_tape_backend) -> None:
    async with kept_rig(_tape_backend) as rig:
        routes = [
            r
            for r in iter_api_routes(rig.app.routes)
            if r.path == KEPT_URL and "POST" in (r.methods or ())
        ]
    assert len(routes) == 1
    names = _collect_dependency_qualnames(routes[0].dependant)
    assert any("require_kept_signature" in n for n in names)
    assert "require_kept_signature" in _RECOGNISED_AUTH_MARKERS
    assert ("POST", KEPT_URL) not in _PUBLIC_BY_DESIGN


async def test_the_webhook_principal_has_print_scope_and_no_key_or_restriction() -> None:
    context = kept_webhook_context("198.51.100.7")
    assert (context.source, context.scope, context.api_key_id) == ("kept-webhook", "print", None)
    assert context.allowed_printer_ids == [] and context.ip == "198.51.100.7"


# --- nothing of the request is echoed ---------------------------------------------------------

CANARY_SECRET = "CANARYSECRET" + "q" * 28
CANARY_SIGNATURE = "CANARYSIGNATURE"
CANARY_NAME = "Zed Canary"
CANARY_DELIVERY = "CANARYDELIVERY"


def _dump(call: WebhookCall) -> str:
    return json.dumps(call.model_dump(mode="json"), default=str)


async def test_canaries_never_reach_logs_answers_or_the_call_log(
    _tape_backend, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    now = int(time.time())
    named = delivery_body(test=True, name=CANARY_NAME)
    real_named = delivery_body(test=False, name=CANARY_NAME, kind="gadget")
    mac = sign(named, CANARY_SECRET, t=now)
    answers = []
    async with kept_rig(_tape_backend, secret=CANARY_SECRET) as rig:
        answers += [
            await rig.send(named, signature=CANARY_SIGNATURE, delivery=CANARY_DELIVERY),  # 401
            await rig.send(named, secret="w" * 40, delivery=CANARY_DELIVERY),  # 401 mismatch
            await rig.send(named, content_type="text/plain", delivery=CANARY_DELIVERY),  # 415
            await rig.send(b" " * (64 * 1024 + 1), delivery=CANARY_DELIVERY),  # 413
            await rig.send(named, delivery=CANARY_DELIVERY + "x" * 120),  # 400
            await rig.send(real_named, delivery=CANARY_DELIVERY),  # 422
            await rig.send(delivery_body(test=False, name=CANARY_NAME, copies=11)),  # 422
            await rig.send(named, signature=mac, t=now, delivery=CANARY_DELIVERY),  # 200 test
        ]
        async with _factory()() as s:
            await rig.app.state.kept_webhook_secrets.set_enabled(s, False)
        answers.append(await rig.send(named, delivery=CANARY_DELIVERY))  # 503
    statuses = [a.status_code for a in answers]
    assert statuses == [401, 401, 415, 413, 400, 422, 422, 200, 503], statuses
    surfaces = "\n".join(
        [caplog.text]
        + [a.text + json.dumps(dict(a.headers)) for a in answers]
        + [_dump(c) for c in await _calls()]
    )
    for canary in (CANARY_SECRET, CANARY_SIGNATURE, CANARY_DELIVERY, mac, mac.split("v1=")[1]):
        assert canary not in surfaces, canary
    # The name is a declared field: the call log keeps the declared-field projection of a body
    # (admin only, spec 10; the rule tester reads the sample from it), but it never shows in an
    # answer or an application log.
    assert CANARY_NAME not in caplog.text + "".join(a.text for a in answers)
