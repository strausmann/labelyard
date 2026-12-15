# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tape print from the inbox (P3 Task 10, spec 8.4): ``POST /api/v1/inbox/print/{printer_key}``.

The hub is real; the printer is a fake backend behind a real ``PrintService`` (real layout
engine, in-memory job store) and the print queue is a mock, so no hardware is needed and the
stored job rows can be read back. Keys, names and addresses are invented.
"""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.api.routes import inbox_print as route_module
from app.auth.dependencies import charge_lookup_fan_out as dependencies_charge_lookup_fan_out
from app.inbox.claims import LineRef, claim_lines
from app.inbox.claims import finish_print as claims_finish_print
from app.inbox.images import check_image
from app.inbox.service import (
    InboxLimits,
    NewImageLine,
    NewLabelLine,
    add_image_line,
    add_label_line,
)
from app.inbox.snapshot import to_snapshot
from app.models.inbox import InboxItem
from app.models.job import Job
from app.models.print_batch import PrintBatch
from app.models.printer import Printer
from app.printer_backends.exceptions import PrinterOfflineError, SnmpQueryError
from app.printer_backends.snmp_helper import PreflightStatus
from app.repositories.write_lock import write_transaction
from app.schemas.label_data import LabelData
from app.services.errors import AmbiguousLookupError, LookupFailedError, LookupTooBroadError
from app.services.job_store import MemoryJobStore
from app.services.layout_engine import LayoutEngine
from app.services.print_queue import TooManyQueuedRunsError
from app.services.print_service import PrintService
from fastapi import HTTPException
from PIL import Image
from sqlmodel import col

from tests.integration.api.inbox_support import (
    FAKE_APP,
    LAYOUT,
    LIMITS,
    Hub,
    all_items,
    count,
    running_hub,
    seed_line,
)

pytestmark = pytest.mark.asyncio

SLUG = "tape-1"
UPSTREAM_SECRET = "upstream-secret-host.example.invalid"


class _Bus:
    def __init__(self) -> None:
        self.events: list[Any] = []
        self._n = 0

    def next_event_id(self, _channel: str) -> int:
        self._n += 1
        return self._n

    def publish(self, _channel: str, event: Any) -> None:
        self.events.append(event)


class _Router:
    def __init__(self, backend: Any, service: PrintService) -> None:
        self._backend = backend
        self._service = service

    def get(self, _slug: str) -> Any:
        return self._backend

    def service_for(self, _slug: str) -> PrintService:
        return self._service


@dataclass
class Rig:
    hub: Hub
    printer: Printer
    backend: AsyncMock
    queue: MagicMock
    store: MemoryJobStore
    bus: _Bus
    headers: dict[str, str]

    async def print(self, lines: list[tuple[UUID, int]], *, key: str = SLUG, **extra: Any) -> Any:
        body = {"items": [{"id": str(i), "version": v} for i, v in lines], **extra}
        return await self.hub.client.post(
            f"/api/v1/inbox/print/{key}", json=body, headers=self.headers
        )

    @property
    def jobs(self) -> list[Job]:
        return list(self.store._jobs.values())

    def queued(self) -> bool:
        return bool(self.queue.enqueue_batch.await_count)


async def _set_freshness(hub: Hub, value: str) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"inbox.freshness": value})


async def _make_printer(*, backend: str = "ptouch", half_cut: bool = False) -> Printer:
    import app.db.engine as engine_module

    printer = Printer(
        name=f"P {uuid4().hex[:4]}",
        slug=SLUG if backend == "ptouch" else f"page-{uuid4().hex[:4]}",
        model="PT-P750W",
        backend=backend,
        connection={},
        cut_defaults_half_cut=half_cut,
    )
    async with engine_module.async_session() as s:
        s.add(printer)
        await s.commit()
    return printer


@pytest_asyncio.fixture
async def rig() -> AsyncIterator[Rig]:
    async with running_hub() as hub:
        printer = await _make_printer()
        backend = AsyncMock()
        backend.half_cut_supported = True
        backend.preflight_check = AsyncMock(
            return_value=PreflightStatus(
                hr_printer_status="idle", loaded_tape_mm=12, error_flags=[]
            )
        )
        queue = MagicMock()
        queue.claim_run_slot = MagicMock(return_value=uuid4())
        queue.release_run_slot = MagicMock()
        queue.enqueue_batch = AsyncMock()
        store = MemoryJobStore()
        service = PrintService(
            printer_id=printer.id,
            printer_slug=printer.slug,
            backend=backend,
            queue=queue,
            store=store,
            engine=LayoutEngine(),
        )
        bus = _Bus()
        state = hub.app.state
        saved = (
            getattr(state, "backend_router", None),
            getattr(state, "print_queue", None),
            state.event_bus,
        )
        state.backend_router = _Router(backend, service)
        state.print_queue = queue
        state.event_bus = bus
        try:
            headers = await hub.make_key("print")
            yield Rig(hub, printer, backend, queue, store, bus, headers)
        finally:
            state.backend_router, state.print_queue, state.event_bus = saved


async def _park(
    title: str = "Milk", *, copies: int = 1, source_app: str = "manual", ref: str | None = None
) -> tuple[UUID, int]:
    item_id = await seed_line(
        title,
        copies=copies,
        source_app=source_app,
        item_ref=ref,
        refreshable=ref is not None,
        extra={"qr_payload": "https://qr.example.invalid/stored"},
    )
    return item_id, 1


def _code(response: Any) -> str:
    return str(response.json()["detail"]["error_code"])


async def _park_past_the_limit(title: str) -> tuple[UUID, int]:
    import app.db.engine as engine_module

    roomy = InboxLimits(max_items=10_000, expiry_days=30, max_image_bytes=1024)
    async with engine_module.async_session() as s:
        async with write_transaction(s):
            added = await add_label_line(
                s,
                NewLabelLine(
                    source_app="manual",
                    item_ref=None,
                    layout=LAYOUT,
                    snapshot=to_snapshot(
                        {"title": title, "qr_payload": "https://qr.example.invalid/x"}
                    ),
                    copies=10,
                    refreshable=False,
                    origin="ui",
                    origin_detail=None,
                ),
                limits=roomy,
            )
        await s.commit()
    return added.item_id, 1


async def _by_id(item_id: UUID) -> InboxItem | None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        return await s.get(InboxItem, item_id, populate_existing=True)


async def _assert_kept_and_free(*ids: UUID) -> None:
    for item_id in ids:
        row = await _by_id(item_id)
        assert row is not None, "an unprinted line must stay in the inbox"
        assert row.claim_id is None and row.claimed_until is None


# ------------------------------------------------------------------ happy path and refusals


async def test_print_sends_one_batch_and_removes_printed_lines(rig: Rig) -> None:
    a = await _park("Milk", copies=3)
    b = await _park("Bread")
    response = await rig.print([a, b])
    assert response.status_code == 202, response.text
    body = response.json()
    assert len(body["job_ids"]) == 2 and len(body["label_job_ids"]) == 4
    assert rig.queue.enqueue_batch.await_count == 1  # one batch for the whole selection
    assert await all_items() == []  # printed lines left the inbox
    assert await count(PrintBatch) == 1
    assert body["kept_changed"] == []
    assert {d["item_id"] for d in body["data_sources"]} == {str(a[0]), str(b[0])}
    reasons = [e.data["reason"] for e in rig.bus.events]
    assert "printed" in reasons  # F8: published after the commit


async def test_stale_version_is_409_and_nothing_is_queued(rig: Rig) -> None:
    item_id, _ = await _park()
    response = await rig.print([(item_id, 7)])
    assert response.status_code == 409 and _code(response) == "inbox_item_changed"
    assert not rig.queued() and rig.jobs == []
    await _assert_kept_and_free(item_id)


async def test_claimed_lines_are_409_inbox_item_printing(rig: Rig) -> None:
    import app.db.engine as engine_module

    item_id, _ = await _park()
    async with engine_module.async_session() as s:
        _, (line,) = await claim_lines(s, [LineRef(item_id, 1)], bus=None)
    response = await rig.print([(item_id, line.version)])
    assert response.status_code == 409 and _code(response) == "inbox_item_printing"
    assert response.json()["detail"]["error_detail"] == {"item_ids": [str(item_id)]}
    assert not rig.queued()
    row = await _by_id(item_id)
    assert row is not None and row.claim_id is not None  # the other print keeps its claim


async def test_selection_over_500_labels_counts_copies(rig: Rig) -> None:
    # The inbox itself holds at most 500 labels, so rows are written past that limit directly.
    lines = [await _park_past_the_limit(f"L{i}") for i in range(51)]  # 510 labels, 51 lines
    response = await rig.print(lines)
    assert response.status_code == 422 and _code(response) == "selection_too_large"
    assert response.json()["detail"]["error_detail"] == {"labels": 510, "max": 500}
    assert not rig.queued()
    await _assert_kept_and_free(*(i for i, _ in lines))


async def test_image_line_is_422_until_p5(rig: Rig) -> None:
    import app.db.engine as engine_module

    buf = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(buf, format="PNG")
    data = buf.getvalue()
    checked = check_image(data, max_bytes=LIMITS.max_image_bytes)
    async with engine_module.async_session() as s:
        async with write_transaction(s):
            added = await add_image_line(
                s,
                NewImageLine(
                    source_app="manual",
                    origin="ui",
                    origin_detail=None,
                    image=checked,
                    data=data,
                    medium_key="m",
                ),
                limits=LIMITS,
            )
        await s.commit()
    text = await _park("Text")
    response = await rig.print([(added.item_id, 1), text])
    assert response.status_code == 422 and _code(response) == "image_lines_not_printable"
    assert not rig.queued()
    await _assert_kept_and_free(added.item_id, text[0])


@pytest.mark.parametrize("layout", [None, {"kind": "content_type"}, {"content_type": "nonsense"}])
async def test_a_label_line_without_a_usable_content_type_is_422_not_a_500(
    rig: Rig, layout: dict[str, str] | None
) -> None:
    import app.db.engine as engine_module
    from sqlalchemy import update

    item_id, version = await _park()
    async with engine_module.async_session() as s:  # a row no writer would produce
        await s.execute(update(InboxItem).where(col(InboxItem.id) == item_id).values(layout=layout))
        await s.commit()
    response = await rig.print([(item_id, version)])
    assert response.status_code == 422 and _code(response) == "invalid_request"
    assert not rig.queued()
    await _assert_kept_and_free(item_id)  # the claim was released


async def test_page_printer_is_409_media_kind_mismatch(rig: Rig) -> None:
    page = await _make_printer(backend="ipp")
    item_id, _ = await _park()
    response = await rig.print([(item_id, 1)], key=page.slug)
    assert response.status_code == 409 and _code(response) == "media_kind_mismatch"
    row = await _by_id(item_id)
    assert row is not None and row.version == 1  # refused before the claim


async def test_printer_not_allowed_is_403(rig: Rig) -> None:
    headers = await rig.hub.make_key("print", allowed_printer_ids=[str(uuid4())])
    item_id, _ = await _park()
    response = await rig.hub.client.post(
        f"/api/v1/inbox/print/{SLUG}",
        json={"items": [{"id": str(item_id), "version": 1}]},
        headers=headers,
    )
    assert response.status_code == 403
    row = await _by_id(item_id)
    assert row is not None and row.version == 1 and not rig.queued()


@pytest.mark.parametrize("scope", ["read", "inbox"])
async def test_read_and_inbox_keys_cannot_print(rig: Rig, scope: str) -> None:
    """M15: read-only access may add and select, never print."""
    headers = await rig.hub.make_key(scope)
    item_id, _ = await _park()
    response = await rig.hub.client.post(
        f"/api/v1/inbox/print/{SLUG}",
        json={"items": [{"id": str(item_id), "version": 1}]},
        headers=headers,
    )
    assert response.status_code == 403
    row = await _by_id(item_id)
    assert row is not None and row.version == 1 and not rig.queued()


# ------------------------------------------------------------------ what the job carries


async def test_job_payload_keeps_source_app_and_item_ref_not_manual(rig: Rig) -> None:
    await _set_freshness(rig.hub, "snapshot")
    line = await _park("Drill", copies=2, source_app="grocy", ref="grcy:p:7")
    manual = await _park("Shelf")
    response = await rig.print([line, manual])
    assert response.status_code == 202, response.text
    by_title = {j.payload["label_data"]["title"]: j for j in rig.jobs}
    drill = [j for j in rig.jobs if j.payload["label_data"]["title"] == "Drill"]
    assert len(drill) == 2  # both copies carry it
    for job in drill:
        assert job.payload["label_data"]["source_app"] == "grocy"
        assert job.payload["item_ref"] == "grcy:p:7"
    shelf = by_title["Shelf"]
    assert shelf.payload["label_data"]["source_app"] == "manual"
    assert "item_ref" not in shelf.payload  # a line without a source writes no key


async def test_data_source_is_on_the_job_and_flags_printed_from_snapshot(rig: Rig) -> None:
    from app.schemas.job import JobRead

    await _set_freshness(rig.hub, "snapshot")
    line = await _park("Drill", copies=2, source_app=FAKE_APP, ref="17")
    response = await rig.print([line])
    assert response.status_code == 202, response.text
    assert [(d["item_id"], d["data_source"]) for d in response.json()["data_sources"]] == [
        (str(line[0]), "snapshot")
    ]
    assert {j.data_source for j in rig.jobs} == {"snapshot"} and len(rig.jobs) == 2
    assert all(JobRead.model_validate(j).printed_from_snapshot for j in rig.jobs)


async def test_fresh_with_fallback_prints_snapshot_and_flags_it(rig: Rig) -> None:
    from app.schemas.job import JobRead

    await _set_freshness(rig.hub, "fresh_with_fallback")
    rig.hub.plugin.behaviour = LookupFailedError(UPSTREAM_SECRET)
    line = await _park("Drill", source_app=FAKE_APP, ref="17")
    response = await rig.print([line])
    assert response.status_code == 202, response.text
    assert response.json()["data_sources"][0]["data_source"] == "snapshot_fallback"
    (job,) = rig.jobs
    assert job.data_source == "snapshot_fallback"
    assert job.payload["label_data"]["title"] == "Drill"  # the stored snapshot printed
    assert JobRead.model_validate(job).printed_from_snapshot is True
    assert UPSTREAM_SECRET not in response.text


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (AmbiguousLookupError(UPSTREAM_SECRET), 409, "app-lookup-ambiguous"),
        (LookupTooBroadError(UPSTREAM_SECRET), 422, "app-lookup-too-broad"),
    ],
)
async def test_fresh_with_fallback_refuses_an_ambiguous_or_too_broad_reference(
    rig: Rig, failure: Exception, status: int, code: str
) -> None:
    await _set_freshness(rig.hub, "fresh_with_fallback")
    rig.hub.plugin.behaviour = failure
    line = await _park("Drill", source_app=FAKE_APP, ref="17")
    response = await rig.print([line])
    assert response.status_code == status and _code(response) == code, response.text
    assert UPSTREAM_SECRET not in response.text
    assert rig.jobs == []  # nothing printed from the stored snapshot


async def test_snapshot_mode_calls_no_integration(rig: Rig) -> None:
    await _set_freshness(rig.hub, "snapshot")
    line = await _park("Drill", source_app=FAKE_APP, ref="17")
    response = await rig.print([line])
    assert response.status_code == 202, response.text
    assert rig.hub.plugin.calls == []


async def test_lines_without_a_source_report_stored_and_no_warning(rig: Rig) -> None:
    from app.schemas.job import JobRead

    for mode in ("snapshot", "fresh", "fresh_with_fallback"):
        await _set_freshness(rig.hub, mode)
        line = await _park("Shelf label")
        response = await rig.print([line])
        assert response.status_code == 202, response.text
        assert response.json()["data_sources"][0]["data_source"] == "stored"
    assert rig.hub.plugin.calls == []
    assert {j.data_source for j in rig.jobs} == {"stored"}
    assert not any(JobRead.model_validate(j).printed_from_snapshot for j in rig.jobs)


async def test_fresh_lookup_prints_what_the_source_says_now(rig: Rig) -> None:
    await _set_freshness(rig.hub, "fresh")
    line = await _park("Old name", source_app=FAKE_APP, ref="17")
    response = await rig.print([line])
    assert response.status_code == 202, response.text
    (job,) = rig.jobs
    assert job.payload["label_data"]["title"] == "Item 17"  # looked up, not the snapshot
    assert job.data_source == "fresh"


# ------------------------------------------------------------------ lookups and their budget


async def test_fresh_mode_lookups_are_charged_to_the_key(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F11: lookups made under a fresh mode count against the caller's fan-out budget, and the
    charge comes before the first lookup."""
    await _set_freshness(rig.hub, "fresh")
    charges: list[tuple[int, int]] = []
    real = dependencies_charge_lookup_fan_out

    def spy(auth: Any, lookups: int) -> int:
        charges.append((lookups, len(rig.hub.plugin.calls)))
        return real(auth, lookups)

    monkeypatch.setattr(route_module, "charge_lookup_fan_out", spy)
    lines = [await _park(f"L{i}", source_app=FAKE_APP, ref=str(i)) for i in range(3)]
    manual = await _park("Shelf")
    response = await rig.print([*lines, manual])
    assert response.status_code == 202, response.text
    assert charges == [(3, 0)]  # three refreshable lines, none looked up yet
    assert len(rig.hub.plugin.calls) == 3


async def test_a_refused_fan_out_charge_looks_nothing_up_and_keeps_the_lines(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_freshness(rig.hub, "fresh")

    def refuse(_auth: Any, _lookups: int) -> int:
        raise HTTPException(429, detail={"error_code": "rate_limit_exceeded"})

    monkeypatch.setattr(route_module, "charge_lookup_fan_out", refuse)
    line = await _park("Drill", source_app=FAKE_APP, ref="17")
    response = await rig.print([line])
    assert response.status_code == 429 and _code(response) == "rate_limit_exceeded"
    assert rig.hub.plugin.calls == [] and not rig.queued()
    await _assert_kept_and_free(line[0])


async def test_lookup_network_error_under_fresh_keeps_lines(rig: Rig) -> None:
    await _set_freshness(rig.hub, "fresh")
    rig.hub.plugin.behaviour = LookupFailedError(UPSTREAM_SECRET)
    line = await _park("Drill", source_app=FAKE_APP, ref="17")
    other = await _park("Shelf")
    response = await rig.print([line, other])
    assert response.status_code == 503 and _code(response) == "integration_unavailable"
    assert UPSTREAM_SECRET not in response.text
    assert not rig.queued() and rig.jobs == []
    await _assert_kept_and_free(line[0], other[0])


async def test_resolved_label_is_clipped_into_the_print_request(rig: Rig) -> None:
    await _set_freshness(rig.hub, "fresh")
    # The lookup service shortens some fields itself; patch the lookup below it so the label
    # reaches the print path as an upstream could hand it over: far over the print bounds.
    big = LabelData(
        source_app=FAKE_APP,
        title="T" * 5000,
        primary_id="17",
        qr_payload="https://qr.example.invalid/x",
        secondary=tuple(f"line {n}" for n in range(40)),
    )

    async def over_the_bounds(*_a: Any, **_kw: Any) -> LabelData:
        return big

    line = await _park("Drill", source_app=FAKE_APP, ref="17")
    with patch("app.inbox.resolve.lookup_snapshot", over_the_bounds):
        response = await rig.print([line])
    assert response.status_code == 202, response.text  # clipped, never a 500
    (job,) = rig.jobs
    assert len(job.payload["label_data"]["title"]) <= 512
    assert len(job.payload["label_data"]["secondary"]) <= 10


# ------------------------------------------------------------------ the queue says no


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param("offline", id="printer-offline"),
        pytest.param("queue_cap", id="queued-run-cap"),
        pytest.param("upstream", id="upstream-error"),
    ],
)
async def test_queue_refusal_releases_the_claim_and_keeps_the_lines(rig: Rig, failure: str) -> None:
    if failure == "offline":
        rig.backend.preflight_check = AsyncMock(side_effect=PrinterOfflineError())
    elif failure == "queue_cap":
        rig.queue.claim_run_slot = MagicMock(side_effect=TooManyQueuedRunsError("printer", 5))
    else:
        rig.backend.preflight_check = AsyncMock(side_effect=SnmpQueryError(UPSTREAM_SECRET))
    a = await _park("Milk", copies=2)
    b = await _park("Bread")
    response = await rig.print([a, b])
    assert response.status_code in {429, 503, 409}, response.text
    assert UPSTREAM_SECRET not in response.text
    assert not rig.queued()
    await _assert_kept_and_free(a[0], b[0])
    assert await count(PrintBatch) == 0
    assert "printed" not in [e.data["reason"] for e in rig.bus.events]


async def test_crash_after_the_queue_accepted_keeps_the_printed_line_and_never_loses_an_unprinted_one(  # noqa: E501
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    printed = await _park("Printed")
    real_finish = claims_finish_print
    finish = AsyncMock(side_effect=RuntimeError("db went away"))
    monkeypatch.setattr(route_module, "finish_print", finish)
    response = await rig.print([printed])
    # The queue took the batch: the answer is the batch, never an error that invites a retry.
    assert response.status_code == 202, response.text
    assert rig.queued() and len(rig.jobs) == 1
    assert finish.await_count == 2  # one retry
    body = response.json()
    assert [UUID(i) for i in body["unsettled"]] == [printed[0]]
    assert body["kept_changed"] == []  # not "changed meanwhile": it was printed
    row = await _by_id(printed[0])
    assert row is not None  # the printed line stays: a duplicate, never a loss
    assert row.claim_id is not None  # the claim is still held
    again = await rig.print([(printed[0], row.version)])
    assert again.status_code == 409 and _code(again) == "inbox_item_printing"
    assert len(rig.jobs) == 1  # no second print
    # And a print the queue refused loses nothing either (the crash order, line removed first,
    # would lose exactly this line).
    monkeypatch.setattr(route_module, "finish_print", real_finish)
    rig.queue.claim_run_slot = MagicMock(side_effect=TooManyQueuedRunsError("printer", 5))
    unprinted = await _park("Unprinted")
    refused = await rig.print([unprinted])
    assert refused.status_code == 429
    await _assert_kept_and_free(unprinted[0])


async def test_a_failing_batch_record_after_the_queue_accepted_still_settles_the_lines(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    printed = await _park("Printed")
    record = AsyncMock(side_effect=RuntimeError("db went away"))
    monkeypatch.setattr(route_module, "record_batch", record)
    response = await rig.print([printed])
    assert response.status_code == 202, response.text  # never an answer that invites a retry
    assert rig.queued() and len(rig.jobs) == 1
    body = response.json()
    assert body["unsettled"] == [] and body["kept_changed"] == []
    assert await _by_id(printed[0]) is None  # settled: it cannot be printed a second time
    assert await count(PrintBatch) == 0  # only the tracking row is missing


# ------------------------------------------------------------------ cut and contract


@pytest.mark.parametrize(
    ("printer_default", "supported", "override", "expected"),
    [
        (False, True, None, False),
        (True, True, None, True),
        (True, False, None, False),
        (False, True, True, True),
        (True, True, False, False),
        (False, False, True, False),
    ],
)
async def test_half_cut_override_follows_resolve_half_cut(
    rig: Rig, printer_default: bool, supported: bool, override: bool | None, expected: bool
) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        row = await s.get(Printer, rig.printer.id)
        assert row is not None
        row.cut_defaults_half_cut = printer_default
        s.add(row)
        await s.commit()
    rig.backend.half_cut_supported = supported
    lines = [await _park("A"), await _park("B")]
    extra: dict[str, Any] = {} if override is None else {"half_cut_override": override}
    response = await rig.print(lines, **extra)
    assert response.status_code == 202, response.text
    assert rig.queue.enqueue_batch.await_args.kwargs["options"]["half_cut"] is expected


async def test_public_batch_schema_is_unchanged(rig: Rig) -> None:
    """B42: the internal keyword parameters add nothing to the public ``/batch`` contract."""
    import inspect

    from app.services.batch_dispatch import dispatch_batch

    schemas = rig.hub.app.openapi()["components"]["schemas"]
    assert set(schemas["BatchRequest"]["properties"]) == {
        "items",
        "printer_slug",
        "half_cut_override",
    }
    assert set(schemas["BatchResponse"]["properties"]) == {
        "batch_id",
        "printer_id",
        "queued_at",
        "job_ids",
        "label_job_ids",
        "sub_job_size",
    }
    item = schemas["PrintRequest"]["properties"]
    assert not {"item_meta", "source_app", "item_ref", "data_source"} & set(item)
    param = inspect.signature(dispatch_batch).parameters["item_meta"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is None


async def test_the_answer_never_carries_a_qr_payload(rig: Rig) -> None:
    await _set_freshness(rig.hub, "snapshot")
    item_id = await seed_line("Drill", extra={"qr_payload": "https://qr.example.invalid/secret"})
    response = await rig.print([(item_id, 1)])
    assert response.status_code == 202, response.text
    assert "qr.example.invalid" not in response.text


# ------------------------------------------------------------------ spool fallback (#503)

SPOOL_LAYOUT = {"kind": "content_type", "content_type": "spool_classic"}


async def test_a_looked_up_spool_without_swatch_falls_back_to_spool_basic_like_batch(
    rig: Rig,
) -> None:
    await _set_freshness(rig.hub, "snapshot")
    item_id = await seed_line(
        "Spool",
        source_app=FAKE_APP,
        item_ref="12",
        refreshable=True,
        layout=SPOOL_LAYOUT,
        extra={"qr_payload": "https://qr.example.invalid/s/12"},
    )
    other = await _park("Bread")
    response = await rig.print([(item_id, 1), other])
    assert response.status_code == 202, response.text  # one spool must not block the rest
    spool = next(j for j in rig.jobs if j.payload["label_data"]["title"] == "Spool")
    assert spool.payload["content_type"] == "spool_basic"
    assert spool.payload["content_type_fallback"] == {
        "requested": "spool_classic",
        "reason": "no_spool_data",
    }


async def test_a_manual_spool_line_without_swatch_stays_a_422(rig: Rig) -> None:
    """Data the client sent itself is never replaced (as on /batch)."""
    item_id = await seed_line(
        "Spool",
        layout=SPOOL_LAYOUT,
        extra={"qr_payload": "https://qr.example.invalid/s/12"},
    )
    response = await rig.print([(item_id, 1)])
    assert response.status_code == 422 and _code(response) == "content_type_data_mismatch"
    await _assert_kept_and_free(item_id)


async def test_a_chosen_direction_and_preset_reach_the_job_like_the_batch_route(rig: Rig) -> None:
    rig.backend.preflight_check.return_value = PreflightStatus(
        hr_printer_status="idle", loaded_tape_mm=62, error_flags=[]
    )
    line = await _park("Milk")
    response = await rig.print([line], orientation="across", layout_preset="standard")
    assert response.status_code == 202, response.text
    (job,) = rig.jobs
    assert job.payload["options"]["orientation"] == "across"
    assert job.payload["options"]["layout_preset"] == "standard"


async def test_without_a_choice_the_printer_default_applies(rig: Rig) -> None:
    rig.backend.preflight_check.return_value = PreflightStatus(
        hr_printer_status="idle", loaded_tape_mm=62, error_flags=[]
    )
    line = await _park("Milk")
    response = await rig.print([line])
    assert response.status_code == 202, response.text
    (job,) = rig.jobs
    assert job.payload["options"]["orientation"] == "across"  # the 62 mm tape default
    assert job.payload["options"]["layout_preset"] == "compact"


async def test_across_on_a_tape_without_an_across_layout_is_refused_and_keeps_the_line(
    rig: Rig,
) -> None:
    line = await _park("Milk")  # the rig's tape is 12 mm
    response = await rig.print([line], orientation="across")
    assert response.status_code == 409 and _code(response) == "unsupported_tape"
    assert not rig.queued()
    await _assert_kept_and_free(line[0])


@pytest.mark.parametrize("body", [{"orientation": "sideways"}, {"layout_preset": "huge"}])
async def test_an_invalid_direction_or_preset_is_422(rig: Rig, body: dict[str, str]) -> None:
    line = await _park("Milk")
    response = await rig.print([line], **body)
    assert response.status_code == 422
    assert not rig.queued()
