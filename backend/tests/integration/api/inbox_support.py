# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared helpers of the inbox API tests (P3 Task 6): a running hub, keys, a fake integration.

All keys, names and addresses are invented; keys are built at runtime from a fake pattern.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
import bcrypt
from app.inbox.service import InboxLimits, NewLabelLine, add_label_line
from app.inbox.snapshot import to_snapshot
from app.integrations.registry import IntegrationRegistry
from app.models.api_key import ApiKey
from app.models.inbox import InboxIdempotency, InboxItem, InboxState
from app.repositories.write_lock import write_transaction
from app.schemas.label_data import LabelData
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from tests.helpers.modules import rebind

LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}
LIMITS = InboxLimits(max_items=500, expiry_days=30, max_image_bytes=64 * 1024 * 1024)
FAKE_APP = "fakeapp"


def item(identifier: str = "17", **extra: Any) -> dict[str, Any]:
    """One request item that looks ``identifier`` up in the fake integration."""
    return {
        "layout": LAYOUT,
        "lookup": {"app": FAKE_APP, "identifier": identifier},
        **extra,
    }


def manual(title: str = "Shelf label", **extra: Any) -> dict[str, Any]:
    """One request item with display data only (a ``manual`` line)."""
    return {"layout": LAYOUT, "data": {"title": title}, **extra}


class FakePlugin:
    """Stands in for an integration; ``behaviour`` is a label factory, an exception, or None."""

    display_name = "Fake"

    def __init__(self, name: str = FAKE_APP) -> None:
        self.name = name
        self.calls: list[str] = []
        self.behaviour: Exception | Callable[[str], LabelData] | None = None

    async def lookup(self, identifier: str) -> LabelData:
        self.calls.append(identifier)
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        if callable(self.behaviour):
            return self.behaviour(identifier)
        return LabelData(
            source_app=self.name,
            title=f"Item {identifier}",
            primary_id=f"ID-{identifier}",
            qr_payload=f"https://qr.example.invalid/{identifier}",
            secondary=("Looked up",),
        )

    def bind(self, store: Any) -> None:
        return None

    async def reconfigure(self) -> None:
        return None

    def is_configured(self) -> bool:
        return True


@dataclass
class Hub:
    client: AsyncClient
    app: Any
    plugin: FakePlugin
    keys: dict[str, str] = field(default_factory=dict)

    async def make_key(
        self,
        scope: str,
        *,
        name: str | None = None,
        rate_limit: int = 600,
        allowed_printer_ids: list[str] | None = None,
    ) -> dict[str, str]:
        """A fresh key of ``scope`` as a header dict."""
        import app.db.engine as engine_module

        plaintext = "lh_pat_" + uuid4().hex + "x" * 8
        async with engine_module.async_session() as s:
            s.add(
                ApiKey(
                    name=name or f"{scope}-key-{uuid4().hex[:6]}",
                    key_hash=bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode(),
                    key_prefix=plaintext[:16],
                    scopes=[scope],
                    allowed_printer_ids=allowed_printer_ids or [],
                    enabled=True,
                    rate_limit_per_minute=rate_limit,
                )
            )
            await s.commit()
        return {"X-Label-Hub-Key": plaintext}

    async def post(self, items: list[dict[str, Any]], headers: dict[str, str], **kw: Any) -> Any:
        return await self.client.post(
            "/api/v1/inbox/items", json={"items": items}, headers=headers, **kw
        )


@asynccontextmanager
async def running_hub(*, raise_app_exceptions: bool = True) -> AsyncIterator[Hub]:
    """The real app and lifespan against the per-test database, with a fake integration."""
    import app.db.engine as engine_module
    import app.db.session as session_module
    from app.integrations import _discover_plugins
    from app.main import create_app

    rebind(session_module, "async_session", engine_module.async_session)
    if not IntegrationRegistry.names():
        _discover_plugins()
    plugin = FakePlugin()
    IntegrationRegistry.register(plugin)
    app = create_app()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions),
            base_url="http://t",
        ) as client:
            await client.get("/healthz")  # runs the lifespan: settings store, event bus
            # The cleanup task's run at start takes the database write lock for several short
            # transactions in a row. A test that writes meanwhile competes with it for that
            # lock, and SQLite does not queue the waiters, so one of them can wait out the 5 s
            # busy timeout on a loaded runner ("database is locked"). Start after it ended.
            async with asyncio.timeout(30):  # a hang guard, not a speed claim
                await app._app.state.cleanup_task.first_run_done.wait()
            yield Hub(client, app._app, plugin)
    finally:
        IntegrationRegistry._plugins.pop(FAKE_APP, None)


async def seed_line(
    title: str = "Seeded",
    *,
    copies: int = 1,
    source_app: str = "manual",
    item_ref: str | None = None,
    extra: dict[str, Any] | None = None,
    when: datetime | None = None,
    refreshable: bool = False,
    layout: dict[str, Any] | None = None,
) -> UUID:
    """Park one label line through the service, as the routes do."""
    import app.db.engine as engine_module

    snapshot = to_snapshot({"title": title, "primary_id": "P-1", **(extra or {})})
    async with engine_module.async_session() as s:
        async with write_transaction(s):
            result = await add_label_line(
                s,
                NewLabelLine(
                    source_app=source_app,
                    item_ref=item_ref,
                    layout=layout or LAYOUT,
                    snapshot=snapshot,
                    copies=copies,
                    refreshable=refreshable,
                    origin="ui",
                    origin_detail=None,
                ),
                limits=LIMITS,
                now=when or datetime.now(UTC),
            )
        await s.commit()
    return result.item_id


async def all_items() -> list[InboxItem]:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        return list((await s.execute(select(InboxItem).order_by(InboxItem.created_at))).scalars())  # type: ignore[arg-type]


async def count(model: type[Any]) -> int:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


async def revision() -> int:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        state = await s.get(InboxState, 1)
        return state.revision if state is not None else 0


__all__ = [
    "FAKE_APP",
    "LAYOUT",
    "FakePlugin",
    "Hub",
    "InboxIdempotency",
    "InboxItem",
    "all_items",
    "count",
    "item",
    "manual",
    "revision",
    "running_hub",
    "seed_line",
]
