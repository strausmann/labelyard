# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the Grocy label handler adds to its call record (P3 Task 16a fix round 1, review I2).

Same hub (one tape printer, recording mock backend) and rule helpers as the Grocy suites.
"""

from __future__ import annotations

import pytest
from app.models.webhook_call import WebhookCall
from sqlalchemy import select

from tests.integration.test_grocy_label_rules import (
    INBOX,
    QR2,
    _outcome,
    _print_now,
    _set_rules,
)
from tests.integration.test_grocy_label_webhook import _ends, _post, hub  # noqa: F401

pytestmark = pytest.mark.asyncio
# ruff: noqa: F811  (the ``hub`` fixture is imported by name)


async def _call() -> WebhookCall:
    import app.db.engine as eng

    async with eng.async_session() as s:
        rows = list((await s.execute(select(WebhookCall))).scalars())
    assert len(rows) == 1, [(r.route, r.http_status) for r in rows]
    return rows[0]


async def test_a_skip_rule_records_the_rule_and_the_skipped_outcome(hub) -> None:
    async with hub.running() as (client, _app):
        ids = await _set_rules(INBOX, [([], {"kind": "skip"})])
        assert (await _post(client)).status_code == 202
    call = await _call()
    assert call.route == "grocy/label"
    assert call.integration == "grocy"
    assert call.rule_id == ids[0]
    assert call.outcome == "skipped"
    assert call.inbox_item_ids == []
    assert call.job_ids == []
    assert call.authenticated is True
    assert call.key_id == hub.keys["print"]


async def test_a_rejected_label_records_reason_outcome_and_the_failed_job(hub) -> None:
    async with hub.running() as (client, _app):
        ids = await _set_rules(INBOX, [([], _outcome(_print_now()))])
        r = await _post(client, body={"product": "Oat", "grocycode": "grcy:x:1"})
        assert r.status_code == 202, r.text
        job_id = r.json()["job_id"]
    call = await _call()
    assert call.outcome == "rejected"
    assert call.reason == "grocy_label_invalid"
    assert call.job_ids == [job_id]
    assert call.rule_id == ids[0]


async def test_a_parked_label_records_its_inbox_line(hub) -> None:
    async with hub.running() as (client, _app):
        await _set_rules(INBOX)
        r = await _post(client)
        body = r.json()
    call = await _call()
    assert call.outcome == "parked"
    assert call.inbox_item_ids == body["item_ids"]
    assert len(call.inbox_item_ids) == 1
    assert call.job_ids == []
    assert call.rule_id is None  # the default decided


async def test_print_and_park_records_the_rule_the_job_and_the_line(hub) -> None:
    async with hub.running() as (client, _app):
        ids = await _set_rules(
            INBOX, [([], _outcome(_print_now(), {"target": "inbox", "layout": QR2}))]
        )
        r = await _post(client)
        body = r.json()
        await _ends(body["job_id"], "done")
    call = await _call()
    assert call.outcome == "mixed"
    assert call.rule_id == ids[0]
    assert call.job_ids == body["job_ids"]
    assert call.inbox_item_ids == body["item_ids"]
    assert len(call.job_ids) == 1
    assert len(call.inbox_item_ids) == 1
