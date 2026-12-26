# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Retrying a deferred sheet job that does not come from Grocy (P5a Task 1, #489).

A Kept sheet label that failed before its hand-off has no Grocycode to rebuild the reference
from: the retry answers a fixed ``job-not-retryable`` instead of failing on it. A Grocy job
keeps retrying (``test_grocy_sheet_label`` covers that path in depth).
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.models.api_key import ApiKey
from app.models.job import Job, JobState
from app.models.printer import Printer
from app.printer_backends.mock_backend import MockPrinterBackend
from sqlalchemy import select
from sqlmodel import col

from tests.integration.api.test_sheet_print_api import _sheet
from tests.integration.api.test_sheet_types_api import _factory
from tests.integration.test_grocy_sheet_label import (  # noqa: F401  (autouse fixtures)
    TYPE,
    _page_polls_at_once,
    _seed_base,
    _tape_backend,
    _until,
    _used,
    running,
)

pytestmark = pytest.mark.asyncio


async def _failed_sheet_job(
    page_id: Any, token: str, *, source: str | None, qr_payload: str, app_source: str
) -> Job:
    """A failed deferred sheet job owned by the key of ``token`` (a retry sees only its own)."""
    async with _factory()() as s:
        owner = (
            await s.execute(select(col(ApiKey.id)).where(col(ApiKey.key_prefix) == token[:16]))
        ).scalar_one()
    payload: dict[str, Any] = {
        "deferred": True,
        "deferred_kind": "sheet_page",
        "label_data": {
            "source_app": app_source,
            "title": "T",
            "primary_id": "1",
            "qr_payload": qr_payload,
        },
        "content_type": "qr_two_lines",
        "sheet_type": TYPE,
    }
    if source is not None:
        payload["source"] = source
    job = Job(
        id=uuid4(),
        printer_id=page_id,
        template_key=None,
        state=JobState.FAILED.value,
        payload=payload,
        error="deferred_interrupted: stopped",
        api_key_id=owner,
    )
    async with _factory()() as s:
        s.add(job)
        await s.commit()
    return job


@pytest.mark.parametrize(
    "qr_payload",
    [
        "https://kept.example.invalid/t/ABC",
        # The guard itself: a payload the Grocycode check alone would let through (a retry that
        # reached ``accept`` would print it as a Grocy label), so only the source can refuse it.
        "grcy:b:4",
    ],
)
async def test_a_failed_kept_sheet_job_is_not_retryable_with_a_fixed_error(
    _tape_backend: MockPrinterBackend,  # noqa: F811
    qr_payload: str,
) -> None:
    seeded = await _seed_base()
    async with running(_tape_backend, seeded=seeded) as rig:
        job = await _failed_sheet_job(
            rig.page_id,
            rig.token,
            source="kept",
            qr_payload=qr_payload,
            app_source="kept",
        )
        resp = await rig.client.post(f"/api/v1/jobs/{job.id}/retry", headers=rig.key)
    assert resp.status_code == 422, resp.text  # a refusal, never a 500
    detail = resp.json()["detail"]
    assert detail["type"] == "job-not-retryable"
    assert detail["detail"] == "A label from another integration is sent again from there"
    assert qr_payload not in resp.text  # a fixed sentence, no label content


async def test_a_deferred_job_that_names_the_asn_source_is_not_retryable_either(
    _tape_backend: MockPrinterBackend,  # noqa: F811
) -> None:
    """Task 28b2: the deferred path accepts a Grocy label only. A stored deferred job that names
    the Paperless ASN source (the hub never writes one: an ASN page is a page job, retried through
    ``retry_asn_page``) is refused with the same fixed sentence, never accepted onto a sheet."""
    seeded = await _seed_base()
    async with running(_tape_backend, seeded=seeded) as rig:
        job = await _failed_sheet_job(
            rig.page_id,
            rig.token,
            source="paperless-asn",
            qr_payload="ASN-GEM-20001",
            app_source="paperless-asn",
        )
        resp = await rig.client.post(f"/api/v1/jobs/{job.id}/retry", headers=rig.key)
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["type"] == "job-not-retryable"
    assert detail["detail"] == "A label from another integration is sent again from there"


async def test_a_failed_grocy_sheet_job_still_retries(
    _tape_backend: MockPrinterBackend,  # noqa: F811
) -> None:
    seeded = await _seed_base()
    code = await _sheet(used=5)
    async with running(_tape_backend, seeded=seeded) as rig:
        # A job stored before the payload carried a source: the absent key reads as Grocy.
        job = await _failed_sheet_job(
            rig.page_id, rig.token, source=None, qr_payload="grcy:b:4", app_source="grocy"
        )
        resp = await rig.client.post(f"/api/v1/jobs/{job.id}/retry", headers=rig.key)
        assert resp.status_code == 201, resp.text
        await _until(lambda: _used(code, 6))


async def test_the_guard_answers_before_the_printer_and_sheet_type_checks(
    _tape_backend: MockPrinterBackend,  # noqa: F811
) -> None:
    """A Kept job whose printer is now disabled still gets the guard's sentence, not the
    printer's refusal: the source is read first."""
    seeded = await _seed_base()
    async with running(_tape_backend, seeded=seeded) as rig:
        job = await _failed_sheet_job(
            rig.page_id,
            rig.token,
            source="kept",
            qr_payload="https://kept.example.invalid/t/ABC",
            app_source="kept",
        )
        async with _factory()() as s:
            printer = await s.get(Printer, rig.page_id)
            assert printer is not None
            printer.enabled = False
            await s.commit()
        resp = await rig.client.post(f"/api/v1/jobs/{job.id}/retry", headers=rig.key)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["detail"] == (
        "A label from another integration is sent again from there"
    )
