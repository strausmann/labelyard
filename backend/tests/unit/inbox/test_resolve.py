# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Freshness resolution of a claimed inbox line (P3 spec 10.1, Task 9)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.inbox.claims import ClaimedLine
from app.inbox.resolve import LinePreviewCache, resolve_line
from app.schemas.label_data import LabelData
from app.services.errors import (
    AmbiguousLookupError,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
    LookupFailedError,
    LookupTooBroadError,
    WebAddressRequiredError,
)
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService

LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}


class FakeLookup(AppLookupService):
    """Stands in for ``AppLookupService``; ``behaviour`` is a label factory or an exception."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.behaviour: Exception | None = None
        self.title = "Fresh title"

    async def lookup(self, app: str, identifier: str) -> LabelData:
        self.calls.append((app, identifier))
        if self.behaviour is not None:
            raise self.behaviour
        return LabelData(source_app=app, title=self.title, primary_id="NEW")


def _line(**kw: Any) -> ClaimedLine:
    base: dict[str, Any] = {
        "id": uuid4(),
        "version": 2,
        "kind": "label",
        "source_app": "grocy",
        "item_ref": "grcy:p:12",
        "layout": LAYOUT,
        "copies": 1,
        "snapshot": {"title": "Stored title", "primary_id": "OLD"},
        "refreshable": True,
        "snapshot_complete": True,
        "image_id": None,
        "medium_key": None,
    }
    base.update(kw)
    return ClaimedLine(**base)


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_snapshot_mode_makes_zero_client_calls() -> None:
    lookup = FakeLookup()
    resolved = await resolve_line(
        _line(),
        freshness="snapshot",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert len(lookup.calls) == 0
    assert resolved.data_source == "snapshot"
    assert resolved.label is not None and resolved.label.title == "Stored title"


async def test_fresh_mode_prints_the_looked_up_data() -> None:
    lookup = FakeLookup()
    resolved = await resolve_line(
        _line(),
        freshness="fresh",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert lookup.calls == [("grocy", "grcy:p:12")]
    assert resolved.data_source == "fresh"
    assert resolved.label is not None and resolved.label.title == "Fresh title"


@pytest.mark.parametrize(
    "error",
    [
        LookupFailedError("down"),
        IntegrationNotConfiguredError("grocy"),
        AppLookupNotFoundError("gone"),
        LookupDeadlineError(),
    ],
)
async def test_fresh_mode_refuses_on_failure_with_the_integration_error(error: Exception) -> None:
    lookup = FakeLookup()
    lookup.behaviour = error
    with pytest.raises(type(error)):
        await resolve_line(
            _line(),
            freshness="fresh",
            lookup=lookup,
            deadline=BatchDeadline(30),
        )


@pytest.mark.parametrize(
    "error",
    [
        LookupFailedError("down"),
        IntegrationNotConfiguredError("grocy"),
        AppLookupNotFoundError("gone"),
        LookupDeadlineError(),
    ],
)
async def test_fallback_prints_the_snapshot_after_a_call_was_made_and_flags_it(
    error: Exception,
) -> None:
    lookup = FakeLookup()
    lookup.behaviour = error
    resolved = await resolve_line(
        _line(),
        freshness="fresh_with_fallback",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert len(lookup.calls) == 1
    assert resolved.data_source == "snapshot_fallback"
    assert resolved.label is not None and resolved.label.title == "Stored title"


@pytest.mark.parametrize("error", [AmbiguousLookupError("two"), LookupTooBroadError("many")])
async def test_fallback_never_hides_an_ambiguous_or_too_broad_reference(error: Exception) -> None:
    """Not transient: the stored snapshot must not print for a code the person has to fix."""
    lookup = FakeLookup()
    lookup.behaviour = error
    with pytest.raises(type(error)):
        await resolve_line(
            _line(),
            freshness="fresh_with_fallback",
            lookup=lookup,
            deadline=BatchDeadline(30),
        )
    assert len(lookup.calls) == 1


async def test_fallback_mode_reports_fresh_when_the_lookup_works() -> None:
    lookup = FakeLookup()
    resolved = await resolve_line(
        _line(),
        freshness="fresh_with_fallback",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert resolved.data_source == "fresh"


async def test_an_unexpected_error_is_not_swallowed_by_the_fallback() -> None:
    lookup = FakeLookup()
    lookup.behaviour = RuntimeError("bug")
    with pytest.raises(RuntimeError):
        await resolve_line(
            _line(),
            freshness="fresh_with_fallback",
            lookup=lookup,
            deadline=BatchDeadline(30),
        )


@pytest.mark.parametrize("freshness", ["snapshot", "fresh", "fresh_with_fallback"])
async def test_lines_without_a_source_report_stored_under_every_setting(freshness: str) -> None:
    lookup = FakeLookup()
    for line in (
        _line(refreshable=False),
        _line(item_ref=None),
        _line(source_app="manual", refreshable=False, item_ref=None),
    ):
        resolved = await resolve_line(
            line,
            freshness=freshness,
            lookup=lookup,
            deadline=BatchDeadline(30),
        )
        assert resolved.data_source == "stored"
        assert resolved.label is not None and resolved.label.title == "Stored title"
    assert lookup.calls == []


async def test_image_line_reports_stored_without_a_label() -> None:
    lookup = FakeLookup()
    line = _line(kind="image", snapshot=None, refreshable=False, item_ref=None, layout=None)
    resolved = await resolve_line(
        line,
        freshness="fresh",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert resolved.data_source == "stored"
    assert resolved.label is None
    assert lookup.calls == []


async def test_lookup_does_not_overwrite_the_snapshot() -> None:
    lookup = FakeLookup()
    line = _line()
    before = dict(line.snapshot or {})
    resolved = await resolve_line(
        line,
        freshness="fresh",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert resolved.line.snapshot == before
    assert line.snapshot == before


async def test_incomplete_snapshot_prints_name_only() -> None:
    lookup = FakeLookup()
    line = _line(snapshot={"title": "Name only"}, snapshot_complete=False)
    for freshness in ("snapshot", "fresh_with_fallback"):
        lookup.behaviour = LookupFailedError("down")
        resolved = await resolve_line(
            line,
            freshness=freshness,
            lookup=lookup,
            deadline=BatchDeadline(30),
        )
        label = resolved.label
        assert label is not None
        assert label.title == "Name only"
        assert (label.primary_id, label.qr_payload, label.secondary, label.items) == (
            None,
            None,
            (),
            (),
        )


async def test_over_long_upstream_value_is_clipped_on_resolve() -> None:
    lookup = FakeLookup()
    lookup.title = "x" * 5000
    resolved = await resolve_line(
        _line(),
        freshness="fresh",
        lookup=lookup,
        deadline=BatchDeadline(30),
    )
    assert resolved.label is not None
    assert resolved.label.title is not None and len(resolved.label.title) == 512


async def test_preview_cache_holds_failures_for_60_seconds() -> None:
    clock = _Clock()
    cache = LinePreviewCache(ttl_s=60, clock=clock)
    lookup = FakeLookup()
    lookup.behaviour = LookupFailedError("down")

    async def preview(freshness: str = "fresh_with_fallback", **kw: Any) -> str:
        resolved = await resolve_line(
            _line(),
            freshness=freshness,
            lookup=lookup,
            deadline=BatchDeadline(30),
            **kw,
        )
        return resolved.data_source

    assert await preview(cache=cache) == "snapshot_fallback"
    assert await preview(cache=cache) == "snapshot_fallback"
    assert len(lookup.calls) == 1  # the failure was cached
    clock.now += 59.0
    await preview(cache=cache)
    assert len(lookup.calls) == 1
    clock.now += 2.0  # 61 s after the entry
    await preview(cache=cache)
    assert len(lookup.calls) == 2
    # The print path passes no cache and looks up every time.
    await preview()
    await preview()
    assert len(lookup.calls) == 4


async def test_preview_cache_replays_a_failure_under_fresh() -> None:
    clock = _Clock()
    cache = LinePreviewCache(ttl_s=60, clock=clock)
    lookup = FakeLookup()
    lookup.behaviour = LookupFailedError("down")
    for _ in range(2):
        with pytest.raises(LookupFailedError):
            await resolve_line(
                _line(),
                freshness="fresh",
                lookup=lookup,
                deadline=BatchDeadline(30),
                cache=cache,
            )
    assert len(lookup.calls) == 1


async def test_preview_cache_serves_a_success_and_keys_by_app_and_ref() -> None:
    cache = LinePreviewCache(ttl_s=60, clock=_Clock())
    lookup = FakeLookup()
    for ref in ("a", "a", "b"):
        await resolve_line(
            _line(item_ref=ref),
            freshness="fresh",
            lookup=lookup,
            deadline=BatchDeadline(30),
            cache=cache,
        )
    assert [c[1] for c in lookup.calls] == ["a", "b"]


async def test_preview_cache_is_bounded_and_drops_the_oldest() -> None:
    cache = LinePreviewCache(ttl_s=60, clock=_Clock(), max_entries=3)
    for i in range(5):
        cache.put(("grocy", f"r{i}"), LabelData(source_app="grocy", title=str(i)))
    assert len(cache) == 3
    assert cache.get(("grocy", "r0")) is None and cache.get(("grocy", "r1")) is None
    assert cache.get(("grocy", "r4")) is not None
    with pytest.raises(ValueError, match="max_entries"):
        LinePreviewCache(max_entries=0)


async def test_a_cached_failure_does_not_grow_its_traceback_on_every_hit() -> None:
    cache = LinePreviewCache(ttl_s=60, clock=_Clock())
    lookup = FakeLookup()
    lookup.behaviour = LookupFailedError("down")
    depths: list[int] = []
    for _ in range(6):
        with pytest.raises(LookupFailedError) as caught:
            await resolve_line(
                _line(),
                freshness="fresh",
                lookup=lookup,
                deadline=BatchDeadline(30),
                cache=cache,
            )
        depth, tb = 0, caught.value.__traceback__
        while tb is not None:
            depth, tb = depth + 1, tb.tb_next
        depths.append(depth)
    assert len(lookup.calls) == 1
    assert depths[-1] == depths[1]  # the hits after the first do not pile frames up


@pytest.mark.parametrize("refreshable", [True, False])
async def test_an_unknown_freshness_setting_is_refused_for_every_line(refreshable: bool) -> None:
    lookup = FakeLookup()
    for line in (_line(refreshable=refreshable), _line(kind="image", refreshable=False)):
        with pytest.raises(ValueError, match="freshness"):
            await resolve_line(
                line,
                freshness="fresh-ish",
                lookup=lookup,
                deadline=BatchDeadline(30),
            )
    assert lookup.calls == []


async def test_fetch_without_an_item_reference_is_a_value_error_not_an_assert() -> None:
    from app.inbox.resolve import _fetch

    with pytest.raises(ValueError, match="item reference"):
        await _fetch(
            _line(item_ref=None),
            lookup=FakeLookup(),
            deadline=BatchDeadline(30),
            cache=None,
        )


# -- Kept: the code is the web address (1.9.0 P4) ---------------------------------------------

KEPT_SNAPSHOT = {"primary_id": "BOX-1", "title": "Acme Stackbox", "secondary": ["Kept 7KQ-4MZ"]}


@pytest.mark.parametrize("freshness", ["snapshot", "fresh", "fresh_with_fallback"])
async def test_a_kept_line_without_a_code_answers_web_address_required(freshness: str) -> None:
    """Whether the snapshot is printed or a fresh lookup ran (no web address bound here), the
    line has no QR payload: the fixed refusal, not a renderer's missing-field error."""
    lookup = FakeLookup()
    with pytest.raises(WebAddressRequiredError) as caught:
        await resolve_line(
            _line(source_app="kept", item_ref="7KQ4MZ", snapshot=KEPT_SNAPSHOT),
            freshness=freshness,
            lookup=lookup,
            deadline=BatchDeadline(30),
        )
    assert (caught.value.status, caught.value.code) == (422, "web_address_required")


async def test_a_kept_line_with_its_code_is_resolved() -> None:
    snapshot = {**KEPT_SNAPSHOT, "qr_payload": "https://kept.example.invalid/l/7KQ4MZ"}
    resolved = await resolve_line(
        _line(source_app="kept", item_ref="7KQ4MZ", snapshot=snapshot),
        freshness="snapshot",
        lookup=FakeLookup(),
        deadline=BatchDeadline(30),
    )
    assert resolved.label is not None
    assert resolved.label.qr_payload == "https://kept.example.invalid/l/7KQ4MZ"


async def test_a_line_of_another_app_without_a_code_is_unchanged() -> None:
    resolved = await resolve_line(
        _line(), freshness="snapshot", lookup=FakeLookup(), deadline=BatchDeadline(30)
    )
    assert resolved.label is not None and resolved.label.qr_payload is None


# -- a snapshot stored before the web address was set ---------------------------------------

WEB = "https://kept-public.example.invalid/k"


class _Settings:
    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def get(self, key: str) -> Any:
        return self._values.get(key, "")


@pytest.fixture
def web_address() -> Any:
    from app.integrations import links

    previous = links.bound_settings()

    def bind(web: str) -> None:
        links.bind_settings(
            _Settings(
                {
                    "integrations.kept.url": "http://kept.internal.example.invalid",
                    "integrations.kept.web_url": web,
                }
            )
        )

    yield bind
    links.bind_settings(previous)


@pytest.mark.parametrize("freshness", ["snapshot", "fresh_with_fallback"])
@pytest.mark.parametrize(
    ("item_ref", "path"),
    [
        ("7KQ4MZ", "/l/7KQ4MZ"),
        ("0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10", "/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10"),
        ("place:0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31", "/p/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a31"),
    ],
)
async def test_a_snapshot_stored_without_the_address_prints_once_it_is_set(
    web_address: Any, freshness: str, item_ref: str, path: str
) -> None:
    line = _line(source_app="kept", item_ref=item_ref, snapshot=KEPT_SNAPSHOT)
    lookup = FakeLookup()
    lookup.behaviour = LookupFailedError("down")  # the stored snapshot is what prints
    web_address("")
    with pytest.raises(WebAddressRequiredError):  # the address is still unset
        await resolve_line(line, freshness="snapshot", lookup=lookup, deadline=BatchDeadline(30))
    web_address(WEB + "/")  # the operator sets it: the same stored line now prints
    resolved = await resolve_line(
        line, freshness=freshness, lookup=lookup, deadline=BatchDeadline(30)
    )
    assert resolved.label is not None
    assert resolved.label.qr_payload == WEB + path
    assert resolved.label.primary_id == "BOX-1"  # the stored lines are untouched


async def test_a_line_that_names_no_item_is_still_refused(web_address: Any) -> None:
    web_address(WEB)
    with pytest.raises(WebAddressRequiredError):
        await resolve_line(
            _line(source_app="kept", item_ref="not a kept id", snapshot=KEPT_SNAPSHOT),
            freshness="snapshot",
            lookup=FakeLookup(),
            deadline=BatchDeadline(30),
        )


@pytest.mark.parametrize(
    ("item_ref", "path"),
    [
        ("https://evil.example.invalid/l/7KQ4MZ", "/l/7KQ4MZ"),
        (
            "http://evil.example.invalid/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10",
            "/t/0199b0a2-6c1e-7a4b-9f00-2b6d8e1c4a10",
        ),
        ("https://evil.example.invalid/prefix/l/7KQ4MZ/?x=1#y", "/l/7KQ4MZ"),
        ("/l/7KQ4MZ?next=https://evil.example.invalid#frag", "/l/7KQ4MZ"),
    ],
)
async def test_the_stored_reference_never_brings_a_host_query_or_fragment(
    web_address: Any, item_ref: str, path: str
) -> None:
    web_address(WEB)
    resolved = await resolve_line(
        _line(source_app="kept", item_ref=item_ref, snapshot=KEPT_SNAPSHOT),
        freshness="snapshot",
        lookup=FakeLookup(),
        deadline=BatchDeadline(30),
    )
    assert resolved.label is not None
    assert resolved.label.qr_payload == WEB + path
    assert "evil" not in resolved.label.qr_payload


async def test_a_text_layout_line_prints_without_the_web_address(web_address: Any) -> None:
    web_address("")
    text = {"kind": "content_type", "content_type": "text_two_lines"}
    resolved = await resolve_line(
        _line(source_app="kept", item_ref="7KQ4MZ", snapshot=KEPT_SNAPSHOT, layout=text),
        freshness="snapshot",
        lookup=FakeLookup(),
        deadline=BatchDeadline(30),
    )
    assert resolved.label is not None and resolved.label.qr_payload is None
    with pytest.raises(WebAddressRequiredError):  # a QR layout of the same line is refused
        await resolve_line(
            _line(source_app="kept", item_ref="7KQ4MZ", snapshot=KEPT_SNAPSHOT),
            freshness="snapshot",
            lookup=FakeLookup(),
            deadline=BatchDeadline(30),
        )


def _kept_style_line(style: str = "kept") -> ClaimedLine:
    from app.schemas.kept_style import KeptStyle
    from app.schemas.label_data import KeptFacts

    facts = KeptFacts(
        kind="thing",
        code="K7D2QX",
        name="Cordless drill",
        place_path=("Basement", "Shelf 2"),
        style=KeptStyle.KEPT,
        orientation=None,
    )
    return _line(
        source_app="kept",
        item_ref="K7D2QX",
        layout={"kind": "kept_style", "style": style},
        snapshot={"kept": facts.model_dump(mode="json")},
        refreshable=False,
    )


@pytest.mark.parametrize(("tape_mm", "refused"), [(9, False), (6, False), (12, True), (24, True)])
async def test_a_kept_style_line_needs_the_address_only_where_the_printers_tape_draws_it(
    tape_mm: int, refused: bool
) -> None:
    """No web address is set: the variant on the printer's tape decides (ADR 0090)."""
    call = resolve_line(
        _kept_style_line(),
        freshness="snapshot",
        lookup=FakeLookup(),
        deadline=BatchDeadline(30),
        tape_mm=tape_mm,
    )
    if refused:
        with pytest.raises(WebAddressRequiredError):
            await call
    else:
        assert (await call).label is not None


async def test_a_kept_style_line_without_a_known_tape_asks_any_tape() -> None:
    with pytest.raises(WebAddressRequiredError):
        await resolve_line(
            _kept_style_line(),
            freshness="snapshot",
            lookup=FakeLookup(),
            deadline=BatchDeadline(30),
        )


async def test_the_tape_is_read_only_for_a_line_that_has_no_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With a web address the printer is never asked; without one a 9 mm tape prints."""
    reads: list[int] = []

    async def read_tape() -> int | None:
        reads.append(1)
        return 9

    async def call() -> Any:
        return await resolve_line(
            _kept_style_line(),
            freshness="snapshot",
            lookup=FakeLookup(),
            deadline=BatchDeadline(30),
            read_tape=read_tape,
        )

    assert (await call()).label is not None  # no address, 9 mm: prints
    assert reads == [1]
    monkeypatch.setattr(
        "app.inbox.resolve.stored_code_link", lambda *_a: "https://kept.example.invalid/l/K7D2QX"
    )
    reads.clear()
    resolved = await call()
    assert resolved.label is not None and resolved.label.qr_payload is not None
    assert reads == []  # an address is set: no preflight


async def test_two_concurrent_address_less_lines_read_the_tape_once() -> None:
    import asyncio

    from app.inbox.resolve import read_once

    reads: list[int] = []

    async def slow_read() -> int | None:
        reads.append(1)
        await asyncio.sleep(0.05)  # the other line asks while this one is still reading
        return 9

    read_tape = read_once(slow_read)
    deadline = BatchDeadline(30)
    results = await asyncio.gather(
        *(
            resolve_line(
                _kept_style_line(),
                freshness="snapshot",
                lookup=FakeLookup(),
                deadline=deadline,
                read_tape=read_tape,
            )
            for _ in range(2)
        )
    )
    assert all(r.label is not None for r in results)
    assert reads == [1]
