# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What a lifespan binds into modules is put back on every way out (1.9.0 P4, #151).

The lifespan points module level sources (settings readers, the image purge, the page job
handlers, the integration plugins) at its own objects. Left behind, they keep a dead app's state
alive and the next reader silently reads it. Put back means: the value that was there before, on a
clean stop, on a start that fails half way, and with two apps in one process without one app
taking the source of the other.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from typing import Any

import pytest
from app.calibration.runs import RUN_PAGE_KINDS
from app.inbox import events as inbox_events
from app.integrations import links, live_config
from app.integrations.registry import IntegrationRegistry
from app.main import create_app
from app.services import lookup_gate, page_jobs, render_slots
from app.sheets import limits as sheet_limits
from fastapi import FastAPI

pytestmark = pytest.mark.asyncio


def _swap_and_back(swap: Callable[[Any], Any]) -> Any:
    current = swap(None)
    swap(current)
    return current


def _bound_now() -> dict[str, Any]:
    """Every module level source the lifespan binds, as it is right now."""
    return {
        "image purge": _swap_and_back(live_config.bind_image_purge),
        "link settings": links.bound_settings(),
        "batch deadline": _swap_and_back(lookup_gate.bind_batch_deadline),
        "warning days": _swap_and_back(inbox_events.bind_warning_days),
        "render slots": _swap_and_back(render_slots.bind_max_concurrent),
        "sheet caps": _swap_and_back(sheet_limits.bind_caps),
        "outcome handler": page_jobs._HANDLERS.get("sheet_page"),
        "recovery check": page_jobs._RECOVERY_CHECKS.get("sheet_page"),
        **{f"media source {k}": page_jobs.media_source_listener(k) for k in RUN_PAGE_KINDS},
    }


def _differences(expected: dict[str, Any]) -> list[str]:
    now = _bound_now()
    return [name for name, value in expected.items() if now[name] is not value]


@pytest.fixture
def before() -> Iterator[dict[str, Any]]:
    """A source of its own in every slot, so "put back" cannot be confused with "set to None"."""
    old = _bound_now()

    async def purge(_name: str) -> None:
        return None

    live_config.bind_image_purge(purge)
    links.bind_settings(object())  # type: ignore[arg-type]
    lookup_gate.bind_batch_deadline(lambda: 7.0)
    inbox_events.bind_warning_days(lambda: 7)
    render_slots.bind_max_concurrent(lambda: 7)
    sheet_limits.bind_caps(lambda: sheet_limits.SheetCaps(7, 7))
    page_jobs._HANDLERS["sheet_page"] = object()  # type: ignore[assignment]
    page_jobs._RECOVERY_CHECKS["sheet_page"] = object()  # type: ignore[assignment]
    for kind in RUN_PAGE_KINDS:
        page_jobs._MEDIA_SOURCE_LISTENERS[kind] = object()  # type: ignore[assignment]

    yield _bound_now()

    live_config.bind_image_purge(old["image purge"])
    links.bind_settings(old["link settings"])
    lookup_gate.bind_batch_deadline(old["batch deadline"])
    inbox_events.bind_warning_days(old["warning days"])
    render_slots.bind_max_concurrent(old["render slots"])
    sheet_limits.bind_caps(old["sheet caps"])
    page_jobs._HANDLERS.pop("sheet_page", None)
    page_jobs._RECOVERY_CHECKS.pop("sheet_page", None)
    for kind in RUN_PAGE_KINDS:
        page_jobs._MEDIA_SOURCE_LISTENERS.pop(kind, None)


async def _start() -> tuple[FastAPI, AbstractAsyncContextManager[Any]]:
    app = create_app()._app
    running = app.router.lifespan_context(app)
    await running.__aenter__()
    return app, running


async def _stop(running: AbstractAsyncContextManager[Any]) -> None:
    await running.__aexit__(None, None, None)


async def test_a_clean_stop_puts_back_the_previous_sources(before: dict[str, Any]) -> None:
    _, running = await _start()
    assert sorted(_differences(before)) == sorted(before), "the app did not bind every source"

    await _stop(running)

    assert _differences(before) == []


@pytest.mark.parametrize(
    "failing",
    [
        "app.main.ImageCache",  # after the plugins
        "app.main.SQLiteJobStore",  # after the settings sources
        "app.main.load_manual_pauses",  # after the page job handlers
    ],
)
async def test_a_start_that_fails_half_way_puts_back_what_it_bound(
    before: dict[str, Any], monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("start fails here")

    monkeypatch.setattr(failing, fail)

    with pytest.raises(RuntimeError, match="start fails here"):
        await _start()

    assert _differences(before) == []
    assert IntegrationRegistry.names() == [], "the plugins stay bound to the dead app's store"


def _plugin_stores() -> list[Any]:
    plugins = IntegrationRegistry.all().values()
    return [p._store for p in plugins if hasattr(p, "_store")]


async def test_a_second_app_that_fails_to_start_leaves_the_first_one_its_sources(
    before: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    first, running = await _start()
    bound_by_first = _bound_now()

    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("start fails here")

    with monkeypatch.context() as patched:
        patched.setattr("app.main.load_manual_pauses", fail)
        with pytest.raises(RuntimeError, match="start fails here"):
            await _start()

    assert _differences(bound_by_first) == []
    stores = _plugin_stores()
    assert stores and all(s is first.state.settings_store for s in stores)
    await _stop(running)
    assert _differences(before) == []


@pytest.mark.parametrize("first_to_stop", ["older", "newer"])
async def test_two_overlapping_apps_each_keep_their_sources_while_alive(
    before: dict[str, Any], first_to_stop: str
) -> None:
    _, older = await _start()
    bound_by_older = _bound_now()
    _, newer = await _start()
    bound_by_newer = _bound_now()

    ends_first, lives_on, expected = (
        (older, newer, bound_by_newer)
        if first_to_stop == "older"
        else (newer, older, bound_by_older)
    )
    await _stop(ends_first)
    assert _differences(expected) == [], "the app still alive lost a source"

    await _stop(lives_on)
    assert _differences(before) == []
