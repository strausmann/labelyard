# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rigs for the webhook suites: the tape hub rig, the sheet page rig and the Kept rig (#489).

``Hub`` and ``hub`` (a tape printer behind a recording ``MockPrinterBackend`` and real key rows),
``Rig`` and ``running`` (an IPP page printer in front of ``FakeIppPrinter`` plus a tape printer)
were module-level helpers of ``test_grocy_label_webhook.py`` and ``test_grocy_sheet_label.py``;
they live here so the Grocy and Kept suites share one copy. The page rig's ``_until`` and
``_ends`` are ``page_until`` and ``page_ends`` here (the tape rig has helpers of the same names);
the Grocy suites import them under their old names. ``KeptRig`` composes both in one app.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import app.models  # noqa: F401
import bcrypt
import httpx
import pytest
from app.auth.verifier import _cache as verifier_cache
from app.config import get_settings
from app.inbox.legacy_grocy import seed_rules_from_legacy_settings
from app.models.api_key import ApiKey
from app.models.job import Job
from app.models.job import Job as DbJob
from app.models.printer import Printer
from app.models.sheet import Sheet, SheetCell
from app.printer_backends.mock_backend import MockPrinterBackend
from app.services.backend_router import BackendRouter
from app.services.event_bus import BusEvent
from app.services.page_job_runner import PageJobRunner
from app.services.rate_limiter import _rate_limiter
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlmodel import col

from tests.helpers.fake_ipp_printer import FakeIppPrinter
from tests.helpers.kept_sender import delivery_body, kept_headers
from tests.integration.api.test_sheet_print_api import _printer, _type
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

# --- the tape hub rig (from test_grocy_label_webhook) ------------------------------

URL = "/api/v1/webhook/grocy/label"
WAIT_S = 6.0
GATE_BOUND_S = 30.0
TERMINAL = frozenset({"done", "failed", "failed_restart", "cancelled"})
PRODUCT = {"product": "Oat milk", "grocycode": "grcy:p:12"}
STOCK_ENTRY = {
    "product": "Oat milk",
    "grocycode": "grcy:p:12:63a1b2c3d4e5f",
    "due_date": "DD: 2026-12-01",
}


def _key(word: str, fill: str) -> str:
    """A made-up key in the real format, built at runtime (no literal for secret scanners)."""
    return "lh_pat_" + word + fill * (43 - len(word))


PRINT_KEY = _key("grocyprint", "A")
ADMIN_KEY = _key("grocyadmin", "C")
RESTRICTED_KEY = _key("grocyrestricted", "R")
LIMITED_KEY = _key("grocylimited", "L")
UNKNOWN_KEY = _key("grocyunknown", "U")


def _key_row(plaintext: str, scopes: list[str], **extra: Any) -> ApiKey:
    return ApiKey(
        name=f"grocy-{scopes[0]}",
        key_hash=bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode(),
        key_prefix=plaintext[:16],
        scopes=scopes,
        enabled=True,
        **extra,
    )


@dataclass
class Hub:
    backend: MockPrinterBackend
    printer_id: UUID
    keys: dict[str, UUID]
    events: list[BusEvent] = field(default_factory=list)

    @asynccontextmanager
    async def running(
        self, settings: dict[str, Any] | None = None, *, enabled: bool = True
    ) -> AsyncIterator[tuple[AsyncClient, Any]]:
        import app.db.engine as eng
        from app.main import create_app

        app = create_app()
        inner = app._app
        async with (
            inner.router.lifespan_context(inner),
            AsyncClient(transport=ASGITransport(app=inner), base_url="http://t") as client,
        ):
            values = {"integrations.grocy.label.enabled": enabled, **(settings or {})}
            async with eng.async_session() as s:
                await inner.state.settings_store.set_many(s, values)
                # The route reads the rule set; the old-style keys above are the 1.8.x
                # installation the shared migration helper turns into default + rules.
                await seed_rules_from_legacy_settings(s, inner.state.settings_store)
            channel = f"printer:{self.printer_id}:queue"
            queue = inner.state.event_bus.subscribe(channel, "t8-events")

            async def _drain() -> None:
                while True:
                    event = await queue.get()
                    if event is not None:
                        self.events.append(event)

            drain = asyncio.create_task(_drain())
            try:
                yield client, inner
            finally:
                drain.cancel()
                inner.state.event_bus.unsubscribe(channel, "t8-events")

    def slow_preflight(self, seconds: float, *, error: Exception | None = None) -> None:
        original = self.backend.preflight_check

        async def slow() -> Any:
            await asyncio.sleep(seconds)
            if error is not None:
                raise error
            return await original()

        self.backend.preflight_check = slow  # type: ignore[method-assign]

    def gated_preflight(self, *, error: Exception | None = None) -> asyncio.Event:
        """A preflight that returns only when the test sets the returned event.

        For "the answer does not wait for the preflight": the proof is the order of events (the
        answer arrived while the gate was still shut), not a stopwatch, so a slow runner or
        coverage tracing cannot flake it (#509).
        """
        release = asyncio.Event()
        original = self.backend.preflight_check

        async def gated() -> Any:
            await release.wait()
            if error is not None:
                raise error
            return await original()

        self.backend.preflight_check = gated  # type: ignore[method-assign]
        return release


def gate_preflight(backend: MockPrinterBackend) -> asyncio.Event:
    """Make ``backend``'s status query wait until the returned event is set (a silent printer)."""
    release = asyncio.Event()
    original = backend.preflight_check

    async def gated() -> Any:
        await release.wait()
        return await original()

    backend.preflight_check = gated  # type: ignore[method-assign]
    return release


@pytest.fixture
async def hub(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Hub]:
    import app.db.engine as eng
    from app.integrations import (  # type: ignore[attr-defined]
        IntegrationRegistry,
        _discover_plugins,
    )

    if not IntegrationRegistry.names():
        _discover_plugins()
    get_settings.cache_clear()
    _rate_limiter.clear()
    verifier_cache.clear()
    backend = MockPrinterBackend()
    monkeypatch.setattr(BackendRouter, "_build_one", staticmethod(lambda _cfg: backend))
    monkeypatch.setattr(
        "app.services.printer_runtime._resolve_model_id_from_config",
        AsyncMock(return_value="PT-P750W"),
    )
    async with eng.async_session() as s:
        printer = Printer(
            name="Tape",
            slug="tape-1",
            model="PT-P750W",
            backend="ptouch",
            connection={"host": "198.51.100.10", "port": 9100},
            enabled=True,
        )
        off = Printer(
            name="Tape off",
            slug="tape-off",
            model="PT-P750W",
            backend="ptouch",
            connection={"host": "198.51.100.11", "port": 9100},
            enabled=False,
        )
        rows = {
            "print": _key_row(PRINT_KEY, ["print"]),
            "admin": _key_row(ADMIN_KEY, ["admin"]),
            # Restricted to a printer that is not the label printer.
            "restricted": _key_row(RESTRICTED_KEY, ["print"], allowed_printer_ids=[str(uuid4())]),
            "limited": _key_row(LIMITED_KEY, ["print"], rate_limit_per_minute=1),
        }
        s.add_all([printer, off, *rows.values()])
        await s.commit()
        keys = {name: row.id for name, row in rows.items()}
        printer_id = printer.id
    yield Hub(backend=backend, printer_id=printer_id, keys=keys)
    _rate_limiter.clear()
    verifier_cache.clear()
    get_settings.cache_clear()


async def _post(
    client: AsyncClient, body: Any = PRODUCT, *, token: str = PRINT_KEY, **kwargs: Any
) -> Any:
    if "content" not in kwargs and "data" not in kwargs:
        kwargs["json"] = body
    return await client.post(f"{URL}?token={token}", **kwargs)


async def _until(predicate: Callable[[], Awaitable[bool]], timeout: float = WAIT_S) -> None:
    async with asyncio.timeout(timeout):
        while not await predicate():
            await asyncio.sleep(0.02)


async def _row(job_id: str | UUID) -> DbJob:
    import app.db.engine as eng

    async with eng.async_session() as s:
        row = await s.get(DbJob, UUID(str(job_id)))
        assert row is not None
        return row


async def _row_count() -> int:
    import app.db.engine as eng

    async with eng.async_session() as s:
        return int((await s.execute(select(func.count()).select_from(DbJob))).scalar_one())


async def _ends(job_id: str, state: str, timeout: float = WAIT_S) -> DbJob:
    """Wait for ``state``; another terminal state fails at once and names its error."""

    async def _in_state() -> bool:
        row = await _row(job_id)
        if row.state != state and row.state in TERMINAL:
            raise AssertionError(f"job ended {row.state} ({row.error}), expected {state}")
        return row.state == state

    await _until(_in_state, timeout)
    return await _row(job_id)


def _error_code(body: Any) -> str:
    return str(body["detail"]["error_code"])


# --- the sheet page rig (from test_grocy_sheet_label) ------------------------------

PAGE_WAIT_S = 5.0
TYPE = "acme-t1"
BATTERY = {"battery": "Smoke detector", "grocycode": "grcy:b:4"}
MAPPING = {
    "integrations.grocy.label.enabled": True,
    "integrations.grocy.label.battery.printer": "page-1",
    "integrations.grocy.label.battery.sheet_type": TYPE,
}


class AnswerClock:
    """Notes when the app hands the last byte of each answer to the server.

    ``httpx.ASGITransport`` returns a response only after the whole ASGI call has finished, so
    the time ``client.post`` takes also contains what runs after the answer (the call log write
    of the middleware). Grocy, behind a real server, has its answer when the last body message
    is sent: that moment, not the end of the call, is what its 2 s timeout and the route's
    ``GROCY_LABEL_BUDGET_S`` are about.
    """

    def __init__(self, app: Any) -> None:
        self._app = app
        self.answered_at: list[float] = []

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        async def timed_send(message: Any) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                self.answered_at.append(time.monotonic())

        await self._app(scope, receive, timed_send)


@dataclass
class Rig:
    client: httpx.AsyncClient
    app: Any
    fake: FakeIppPrinter
    tape: MockPrinterBackend
    page_id: UUID
    token: str
    restricted: str
    key: dict[str, str]
    clock: AnswerClock
    events: list[BusEvent] = field(default_factory=list)

    async def post(self, body: Any = BATTERY, *, token: str | None = None, **kw: Any) -> Any:
        if "content" not in kw:
            kw["json"] = body
        return await self.client.post(f"{URL}?token={token or self.token}", **kw)

    def print_jobs(self) -> int:
        return sum(1 for r in self.fake.received if r.operation == "Print-Job")

    async def wait_job_event(self, job_id: str, change: tuple[str, str]) -> None:
        """Until the drain task has taken ``change`` of this job off the bus: the job's row can
        show the new state before that."""

        async def _seen() -> bool:
            return change in self.job_events(job_id)

        await page_until(_seen)

    def job_events(self, job_id: str) -> list[tuple[str, str]]:
        return [
            (str(e.data["from_state"]), str(e.data["to_state"]))
            for e in self.events
            if e.event_type == "job.state_changed" and e.data.get("job_id") == job_id
        ]


@pytest.fixture(autouse=True)
def _page_polls_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The page runner asks the printer how a job is doing every 2 s (production). The worker takes
    one page job at a time, so two labels posted together end 2 x 2 s plus the 0.5 s meeting point
    apart; the label whose job runs second is not necessarily the one whose response came first,
    so the first ``page_ends`` could need ~4.5 of its 5 s and failed once in ~20 runs under load
    (#299). Polling at once makes the job end when the printer says so, not when a timer does."""
    monkeypatch.setattr(
        "app.services.print_queue.PageJobRunner",
        lambda **kw: PageJobRunner(**kw, poll_interval_s=0.01, max_backoff_s=0),
    )


@pytest.fixture(autouse=True)
def _tape_backend(monkeypatch: pytest.MonkeyPatch) -> MockPrinterBackend:
    backend = MockPrinterBackend()
    monkeypatch.setattr(BackendRouter, "_build_one", staticmethod(lambda _cfg: backend))
    monkeypatch.setattr(
        "app.services.printer_runtime._resolve_model_id_from_config",
        AsyncMock(return_value="PT-P750W"),
    )
    get_settings.cache_clear()
    _rate_limiter.clear()
    verifier_cache.clear()
    return backend


async def _seed_base() -> tuple[UUID, str, str, dict[str, str]]:
    await _type()
    page_id = await _printer("page-1")
    async with _factory()() as s:
        s.add(
            Printer(
                name="Tape",
                slug="tape-1",
                model="PT-P750W",
                backend="ptouch",
                connection={"host": "198.51.100.10", "port": 9100},
                enabled=True,
            )
        )
        await s.commit()
    token = await _insert_key(["print"])
    restricted = await _insert_key(["print"], allowed_printer_ids=[str(uuid4())])
    key = {"X-Label-Hub-Key": token}
    return page_id, token, restricted, key


@asynccontextmanager
async def running(
    tape: MockPrinterBackend,
    settings: dict[str, Any] | None = None,
    *,
    fake: FakeIppPrinter | None = None,
    seeded: tuple[UUID, str, str, dict[str, str]] | None = None,
) -> AsyncIterator[Rig]:
    from app.main import create_app

    fake = fake or FakeIppPrinter(job_script=[9])  # done at the first poll
    page_id, token, restricted, key = seeded or await _seed_base()
    app = create_app()._app
    clock = AnswerClock(app)
    app.state.ipp_transport_factory = lambda _uri: ASGITransport(app=fake)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=ASGITransport(app=clock), base_url="http://t") as client,
    ):
        async with _factory()() as s:
            await app.state.settings_store.set_many(s, {**MAPPING, **(settings or {})})
            await seed_rules_from_legacy_settings(s, app.state.settings_store)
        rig = Rig(client, app, fake, tape, page_id, token, restricted, key, clock)
        channel = f"printer:{page_id}:queue"
        queue = app.state.event_bus.subscribe(channel, "t8b-events")

        async def _drain() -> None:
            while True:
                event = await queue.get()
                if event is not None:
                    rig.events.append(event)

        drain = asyncio.create_task(_drain())
        try:
            yield rig
        finally:
            drain.cancel()
            app.state.event_bus.unsubscribe(channel, "t8b-events")


async def page_until(
    predicate: Callable[[], Awaitable[bool]], timeout: float = PAGE_WAIT_S
) -> None:
    async with asyncio.timeout(timeout):
        while not await predicate():
            await asyncio.sleep(0.02)


async def _job(job_id: str | UUID) -> Job:
    async with _factory()() as s:
        row = await s.get(Job, UUID(str(job_id)), populate_existing=True)
    assert row is not None
    return row


async def page_ends(job_id: str, state: str) -> Job:
    async def _in_state() -> bool:
        row = await _job(job_id)
        if row.state != state and row.state in ("done", "failed", "failed_restart", "cancelled"):
            raise AssertionError(f"job ended {row.state} ({row.error}), expected {state}")
        return row.state == state

    await page_until(_in_state)
    return await _job(job_id)


async def _cells() -> list[tuple[str, SheetCell]]:
    async with _factory()() as s:
        rows = await s.execute(
            select(col(Sheet.code), SheetCell)
            .join(Sheet, col(Sheet.id) == SheetCell.sheet_id)
            .order_by(col(Sheet.code), col(SheetCell.cell_no))
        )
        return [(code, cell) for code, cell in rows.all()]


async def _grocy_cells() -> list[tuple[str, int, str]]:
    return [(code, c.cell_no, c.state) for code, c in await _cells() if c.source == "grocy"]


async def _sheet_codes() -> list[str]:
    async with _factory()() as s:
        return list((await s.execute(select(col(Sheet.code)).order_by(Sheet.code))).scalars())


async def _sheet_row(code: str) -> Sheet:
    async with _factory()() as s:
        return (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()


async def _job_count() -> int:
    async with _factory()() as s:
        return int((await s.execute(select(func.count()).select_from(Job))).scalar_one())


def _code(resp: Any) -> str:
    return str(resp.json()["detail"]["error_code"])


async def _settled(n: int) -> bool:
    """``n`` Grocy cells, all ``used`` (the outcome handler runs after the job ends, C15)."""
    cells = await _grocy_cells()
    return len(cells) == n and all(state == "used" for _c, _n, state in cells)


async def _used(code: str, cell: int) -> bool:
    return any(c == code and n == cell and st == "used" for c, n, st in await _grocy_cells())


# --- the Kept rig: both of the above in one app, signed deliveries ------------------------------

KEPT_URL = "/api/v1/webhook/kept/label"
KEPT_SECRET = "invented-kept-secret-" + "0123456789abcdef" * 2


@dataclass
class KeptRig:
    """One app with a PT tape printer, a QL roll printer and an IPP sheet printer (the page rig's
    ``tape-1`` and ``page-1``, plus ``ql-1``), the Kept webhook switched on with ``secret``.

    ``send`` signs like Kept does and posts to the route; every argument that deviates from a
    valid delivery is a keyword.
    """

    page: Rig
    secret: str
    ql_id: UUID

    @property
    def client(self) -> httpx.AsyncClient:
        return self.page.client

    @property
    def app(self) -> Any:
        return self.page.app

    async def send(
        self,
        body: bytes | None = None,
        *,
        delivery: str | None = "delivery-1",
        test_header: bool = False,
        t: int | None = None,
        secret: str | None = None,
        content_type: str | None = "application/json",
        signature: str | None = None,
        drop: tuple[str, ...] = (),
        extra: Sequence[tuple[str, str | bytes]] = (),
    ) -> httpx.Response:
        """POST one delivery. ``signature`` replaces the header value (``""`` sends it empty);
        ``drop`` removes headers by name; ``extra`` adds raw header pairs (duplicates allowed)."""
        raw = delivery_body(test=False) if body is None else body
        headers = kept_headers(
            raw,
            secret if secret is not None else self.secret,
            t=int(time.time()) if t is None else t,
            delivery="unused" if delivery is None else delivery,
            test=test_header,
        )
        if delivery is None:
            del headers["Kept-Delivery"]
        if signature is not None:
            headers["Kept-Signature"] = signature
        if content_type is None:
            del headers["Content-Type"]
        else:
            headers["Content-Type"] = content_type
        for name in drop:
            headers.pop(name, None)
        pairs = [
            (name.encode("latin-1"), value if isinstance(value, bytes) else value.encode("latin-1"))
            for name, value in [*headers.items(), *extra]
        ]
        return await self.client.post(KEPT_URL, content=raw, headers=pairs)


@asynccontextmanager
async def kept_rig(
    tape: MockPrinterBackend,
    *,
    enabled: bool = True,
    secret: str = KEPT_SECRET,
    settings: dict[str, Any] | None = None,
) -> AsyncIterator[KeptRig]:
    """The Kept rig; ``enabled=False`` leaves the secret set and the switch off."""
    seeded = await _seed_base()
    async with _factory()() as s:
        roll = Printer(
            name="Roll",
            slug="ql-1",
            model="QL-820NWB",
            backend="brother_ql",
            connection={"host": "198.51.100.12", "port": 9100},
            enabled=True,
        )
        s.add(roll)
        await s.commit()
        ql_id = roll.id
    async with running(tape, settings, seeded=seeded) as page:
        store_secrets = page.app.state.kept_webhook_secrets
        async with _factory()() as s:
            await store_secrets.rotate(s, secret)
            if enabled:
                await store_secrets.set_enabled(s, True)
        yield KeptRig(page, secret, ql_id)


@pytest.fixture
def frozen_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap limiter reads a clock that does not move: no refill, so an emptied bucket stays
    empty and token counts are exact (a refilling clock hides a missing refund)."""
    from types import SimpleNamespace

    monkeypatch.setattr("app.services.rate_limiter.time", SimpleNamespace(monotonic=lambda: 1000.0))
