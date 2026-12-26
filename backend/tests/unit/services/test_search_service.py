# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The search across integrations: fan-out, partial results, exact match, Kept rules (#343).

Fake plugins stand in for the integrations; the Kept rules run against the real ``KeptPlugin``
and its fake upstream. No wall-clock threshold anywhere: parallelism is proved with a barrier
that only opens when every plugin has started, and slowness with the injected deadlines.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings
from app.integrations.base import SearchHits
from app.integrations.kept.plugin import KeptPlugin
from app.integrations.registry import IntegrationRegistry
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.lookup import Fact, LookupHit
from app.services import search_service
from app.services.errors import AppLookupNotFoundError
from app.services.lookup_service import LookupFailedError, UnknownAppError
from app.services.search_service import SearchDeadlines, search_all

from tests.helpers.fake_kept import (
    BASE,
    BOX,
    BOX_CODE,
    DRILL_CODE,
    GARAGE_CODE,
    PLACE_GARAGE,
    TOKEN,
    FakeKept,
)
from tests.unit.integrations._bound import NoopLive, bound

QUICK = SearchDeadlines(overall=3.0, per_integration=2.0)


def _digits(text: str) -> str | None:
    """Spoolman's way: ``12`` and ``#12`` name item 12."""
    plain = text.strip().removeprefix("#")
    return str(int(plain)) if plain.isdigit() else None


def _with_location(text: str) -> str | None:
    """Snipe-IT's way for ids: ``12`` is an asset, ``loc:12`` a location."""
    plain = text.strip()
    if plain.startswith("loc:") and plain[4:].isdigit():
        return plain
    return _digits(plain)


class _Fake(NoopLive):
    """A searchable plugin; with ``canonical`` it also recognises ids (``_Recognising``)."""

    def __new__(
        cls, *args: Any, canonical: Any = None, word_like: Any = None, **kwargs: Any
    ) -> _Fake:
        if cls is not _Fake or canonical is None:
            return super().__new__(cls)
        return super().__new__(_WordLike if word_like is not None else _Recognising)

    def __init__(
        self,
        name: str,
        *,
        hits: tuple[LookupHit, ...] = (),
        total: int | None = None,
        canonical: Callable[[str], str | None] | None = None,
        word_like: Callable[[str], bool] | None = None,
        label: LabelData | None = None,
        search_error: BaseException | None = None,
        lookup_error: BaseException | None = None,
        search_delay: float = 0.0,
        configured: bool = True,
        barrier: asyncio.Barrier | None = None,
        more: bool = False,
        truncated: bool = False,
    ) -> None:
        self.more = more
        self.truncated = truncated
        self.name = name
        self.display_name = name.title()
        self.hits = hits
        self.total = len(hits) if total is None else total
        self._canonical = canonical
        self._word_like = word_like
        self.label = label
        self.search_error = search_error
        self.lookup_error = lookup_error
        self.search_delay = search_delay
        self.configured = configured
        self.barrier = barrier
        self.searches: list[tuple[str, int, int]] = []
        self.lookups: list[str] = []

    def is_configured(self) -> bool:
        return self.configured

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        self.searches.append((query, offset, limit))
        if self.barrier is not None:
            await self.barrier.wait()
        if self.search_delay:
            await asyncio.sleep(self.search_delay)
        if self.search_error is not None:
            raise self.search_error
        return SearchHits(
            hits=self.hits[offset : offset + limit],
            total=self.total,
            truncated=self.truncated,
            more=self.more,
        )

    async def lookup(self, identifier: str) -> LabelData:
        self.lookups.append(identifier)
        if self.lookup_error is not None:
            raise self.lookup_error
        assert self.label is not None, "lookup was not expected"
        return self.label


class _Recognising(_Fake):
    def canonical_id(self, identifier: str) -> str | None:
        assert self._canonical is not None
        return self._canonical(identifier)

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None


class _WordLike(_Recognising):
    """A plugin that says an id form can also be an ordinary word (``could_be_a_word``)."""

    def could_be_a_word(self, identifier: str) -> bool:
        assert self._word_like is not None
        return self._word_like(identifier)


def _label(name: str, payload: str = "https://internal.example.invalid/x") -> LabelData:
    return LabelData(
        source_app="x", title=name, item_name=name, primary_id=name, qr_payload=payload
    )


def _hit(item_id: str, name: str | None = None, **extra: Any) -> LookupHit:
    return LookupHit(id=item_id, name=name or f"Item {item_id}", **extra)


@pytest.fixture(autouse=True)
def _registry() -> Iterator[None]:
    saved = dict(IntegrationRegistry._plugins)
    IntegrationRegistry._plugins.clear()
    yield
    IntegrationRegistry._plugins.clear()
    IntegrationRegistry._plugins.update(saved)


def _register(*plugins: Any) -> None:
    for plugin in plugins:
        IntegrationRegistry.register(plugin)


# -- fan-out ------------------------------------------------------------------------------


async def test_fan_out_runs_in_parallel() -> None:
    barrier = asyncio.Barrier(3)  # opens only when all three searches have started
    _register(*(_Fake(n, hits=(_hit("1"),), barrier=barrier) for n in ("a", "b", "c")))
    found = await search_all("pla", 5, deadlines=SearchDeadlines(overall=3.0, per_integration=1.0))
    assert [g.status for g in found.groups] == ["ok", "ok", "ok"]


async def test_apps_filter_limits_the_fan_out() -> None:
    a, b, c = (_Fake(n, hits=(_hit("1"),)) for n in ("a", "b", "c"))
    _register(a, b, c)
    found = await search_all("pla", 5, frozenset({"b"}), deadlines=QUICK)
    assert [g.app for g in found.groups] == ["b"]
    assert a.searches == [] and c.searches == []


async def test_unknown_app_in_the_filter_is_refused() -> None:
    _register(_Fake("a"))
    with pytest.raises(UnknownAppError):
        await search_all("pla", 5, frozenset({"a", "nope"}), deadlines=QUICK)


async def test_each_plugin_call_takes_a_gate_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    entered: list[int] = []

    class _Gate:
        async def __aenter__(self) -> None:
            entered.append(1)

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(search_service, "lookup_gate", lambda: _Gate())
    a = _Fake("a", hits=(_hit("12"),), canonical=_digits, label=_label("Item 12"))
    _register(a, _Fake("b"), _Fake("c"))
    await search_all("12", 5, deadlines=QUICK)
    assert len(entered) == 4  # three searches and one lookup of the recognised id


async def test_the_gate_bounds_how_many_plugin_calls_run_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate = asyncio.Semaphore(1)
    running = peak = 0

    class _Counting(_Fake):
        async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0)
            running -= 1
            return SearchHits(hits=(), total=0)

    monkeypatch.setattr(search_service, "lookup_gate", lambda: gate)
    _register(*(_Counting(n) for n in ("a", "b", "c")))
    found = await search_all("pla", 5, deadlines=QUICK)
    assert peak == 1 and [g.status for g in found.groups] == ["ok"] * 3


async def test_an_unconfigured_integration_is_absent() -> None:
    off = _Fake("off", configured=False, hits=(_hit("1"),))
    _register(off, _Fake("on", hits=(_hit("1"),)))
    found = await search_all("pla", 5, deadlines=QUICK)
    assert [g.app for g in found.groups] == ["on"]
    assert off.searches == []


async def test_an_integration_without_search_is_absent() -> None:
    class _LookupOnly(NoopLive):
        name = "plain"
        display_name = "Plain"

        async def lookup(self, identifier: str) -> LabelData:
            raise AssertionError("not called")

    _register(_LookupOnly(), _Fake("on"))
    found = await search_all("pla", 5, deadlines=QUICK)
    assert [g.app for g in found.groups] == ["on"]


async def test_hits_are_cut_to_the_limit_and_their_texts_like_label_text() -> None:
    _register(_Fake("a", hits=tuple(_hit(str(i), "N" * 5000) for i in range(30)), total=30))
    found = await search_all("pla", 4, deadlines=QUICK)
    group = found.groups[0]
    assert len(group.hits) == 4
    assert all(len(h.name) < 1000 for h in group.hits)


# -- failures are data --------------------------------------------------------------------


async def test_slow_integration_is_timeout_group_others_still_answer() -> None:
    slow = _Fake("slow", search_delay=60.0)
    _register(slow, _Fake("fast", hits=(_hit("1"),)))
    started = asyncio.get_running_loop().time()
    found = await search_all("pla", 5, deadlines=SearchDeadlines(overall=4.0, per_integration=0.2))
    # Cut by its own deadline, not by the overall one (relative to the injected numbers).
    assert asyncio.get_running_loop().time() - started < 2.0
    by_app = {g.app: g for g in found.groups}
    assert by_app["slow"].status == "timeout" and by_app["slow"].hits == []
    assert by_app["fast"].status == "ok" and [h.id for h in by_app["fast"].hits] == ["1"]


async def test_failing_integration_is_group_with_fixed_status() -> None:
    _register(
        _Fake("down", search_error=httpx.ConnectError("boom at http://192.0.2.5/secret-path")),
        _Fake("late", search_error=httpx.ReadTimeout("slow")),
        _Fake("odd", search_error=RuntimeError("password=hunter2")),
        _Fake("refused", search_error=LookupFailedError("upstream text")),
        _Fake("fine", hits=(_hit("1"),)),
    )
    found = await search_all("pla", 5, deadlines=QUICK)
    assert {g.app: g.status for g in found.groups} == {
        "down": "unreachable",
        "late": "timeout",
        "odd": "error",
        "refused": "error",
        "fine": "ok",
    }
    assert "hunter2" not in found.model_dump_json()
    assert "192.0.2.5" not in found.model_dump_json()


async def test_all_failing_is_still_an_answer_with_all_groups_failed() -> None:
    _register(*(_Fake(n, search_error=RuntimeError("x")) for n in ("a", "b", "c")))
    found = await search_all("pla", 5, deadlines=QUICK)
    assert [g.status for g in found.groups] == ["error"] * 3
    assert found.exact == [] and found.query_is_exact_id is False


async def test_overall_deadline_returns_partial_groups() -> None:
    _register(_Fake("fast", hits=(_hit("1"),)), _Fake("slow", search_delay=30.0))
    found = await search_all("pla", 5, deadlines=SearchDeadlines(overall=0.3, per_integration=30.0))
    by_app = {g.app: g.status for g in found.groups}
    assert by_app == {"fast": "ok", "slow": "timeout"}


async def test_a_failure_is_logged_with_the_query_length_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    _register(_Fake("odd", search_error=RuntimeError("detail-from-upstream")))
    with caplog.at_level(logging.DEBUG):
        await search_all("canary query", 5, deadlines=QUICK)
    assert "canary query" not in caplog.text
    assert "detail-from-upstream" not in caplog.text


# -- exact match --------------------------------------------------------------------------


async def test_exact_id_is_exact_and_removed_from_group() -> None:
    a = _Fake(
        "a", hits=(_hit("12"), _hit("13")), canonical=_digits, label=_label("Item 12"), total=2
    )
    _register(a)
    found = await search_all("#12", 5, deadlines=QUICK)
    assert found.query_is_exact_id is True
    assert [h.id for h in found.exact] == ["12"]
    assert [h.id for h in found.groups[0].hits] == ["13"]


async def test_exact_hit_prefers_the_search_row_for_that_id() -> None:
    row = _hit("12", "Row twelve", facts=[Fact(key="k", label="K", value="v", kind="text")])
    _register(_Fake("a", hits=(row,), canonical=_digits, label=_label("Label twelve")))
    found = await search_all("12", 5, deadlines=QUICK)
    assert [e.model_dump(exclude={"app"}) for e in found.exact] == [row.model_dump()]
    assert found.exact[0].app == "a"


async def test_exact_hit_built_from_lookup_when_search_lacks_it() -> None:
    a = _Fake("a", hits=(_hit("13"),), canonical=_digits, label=_label("Label twelve"))
    _register(a)
    found = await search_all("12", 5, deadlines=QUICK)
    (hit,) = found.exact
    assert (hit.id, hit.name, hit.facts, hit.image) == ("12", "Label twelve", [], False)
    assert hit.url == "https://internal.example.invalid/x"  # the route moves it to the web address
    assert [h.id for h in found.groups[0].hits] == ["13"]


async def test_two_recognising_plugins_give_two_exact_hits() -> None:
    _register(
        _Fake("a", canonical=_digits, label=_label("A twelve")),
        _Fake("b", canonical=_digits, label=_label("B twelve")),
    )
    found = await search_all("12", 5, deadlines=QUICK)
    assert [h.name for h in found.exact] == ["A twelve", "B twelve"]


async def test_recognised_but_not_found_gives_no_exact_hit_and_keeps_group_rows() -> None:
    a = _Fake(
        "a",
        hits=(_hit("12"),),
        canonical=_digits,
        lookup_error=AppLookupNotFoundError("gone"),
    )
    _register(a)
    found = await search_all("12", 5, deadlines=QUICK)
    assert found.exact == []
    assert found.groups[0].status == "ok"
    assert [h.id for h in found.groups[0].hits] == ["12"]


@pytest.mark.parametrize(
    "error", [LookupFailedError("x"), RuntimeError("y"), httpx.ConnectError("z")]
)
async def test_recognised_lookup_failure_gives_no_exact_hit_and_the_normal_group_state(
    error: BaseException,
) -> None:
    _register(_Fake("a", hits=(_hit("12"),), canonical=_digits, lookup_error=error))
    found = await search_all("12", 5, deadlines=QUICK)
    assert found.exact == []
    assert (found.groups[0].status, [h.id for h in found.groups[0].hits]) == ("ok", ["12"])


async def test_a_failing_group_with_a_resolving_id_still_answers_the_exact_hit() -> None:
    _register(
        _Fake(
            "a",
            canonical=_digits,
            label=_label("Item 12"),
            search_error=httpx.ConnectError("down"),
        )
    )
    found = await search_all("12", 5, deadlines=QUICK)
    assert [h.id for h in found.exact] == ["12"]
    assert found.groups[0].status == "unreachable"


async def test_query_is_exact_id_true_when_recognised_even_without_resolution() -> None:
    _register(_Fake("a", canonical=_digits, lookup_error=AppLookupNotFoundError("gone")))
    assert (await search_all("12", 5, deadlines=QUICK)).query_is_exact_id is True


async def test_query_is_exact_id_false_for_plain_words() -> None:
    a = _Fake("a", hits=(_hit("1"),), canonical=_digits)
    _register(a)
    found = await search_all("red filament", 5, deadlines=QUICK)
    assert found.query_is_exact_id is False and found.exact == []
    assert a.lookups == []  # nothing was looked up for a text no plugin recognises


async def test_location_exact_hit_removes_only_the_location_row_not_asset_12() -> None:
    a = _Fake(
        "a",
        hits=(_hit("loc:12", "Shelf", kind="location"), _hit("12", "Asset", kind="asset")),
        canonical=_with_location,
        label=_label("Shelf"),
    )
    _register(a)
    found = await search_all("loc:12", 5, deadlines=QUICK)
    assert [h.id for h in found.exact] == ["loc:12"]
    assert [h.id for h in found.groups[0].hits] == ["12"]


async def test_exact_integration_group_listed_first_then_registry_order() -> None:
    _register(
        _Fake("a", hits=(_hit("1"),)),
        _Fake("b", hits=(_hit("2"),)),
        _Fake("c", hits=(_hit("12"),), canonical=_digits, label=_label("Item 12")),
    )
    found = await search_all("12", 5, deadlines=QUICK)
    assert [g.app for g in found.groups] == ["c", "a", "b"]


async def test_total_is_upstream_total_not_slice() -> None:
    _register(*(_Fake(n, hits=tuple(_hit(str(i)) for i in range(20)), total=31) for n in "abc"))
    found = await search_all("pla", 5, deadlines=QUICK)
    assert [(g.total, len(g.hits), g.more) for g in found.groups] == [(31, 5, False)] * 3


# -- Snipe-IT: a plain word is not an id ---------------------------------------------------


def _snipeit_canonical(text: str) -> str | None:
    """Snipe-IT's way: any word of the asset-tag characters names an asset."""
    plain = text.strip()
    if plain.startswith("loc:"):
        return plain if plain[4:].isalnum() else None
    return plain if plain and all(c.isalnum() or c in "._-" for c in plain) else None


def _snipeit_word(text: str) -> bool:
    """Snipe-IT's way: digits and ``loc:<id>`` are ids, any other tag-shaped text may be a word."""
    plain = text.strip()
    return not plain.isdigit() and not plain.startswith("loc:")


async def test_snipeit_plain_word_is_not_an_exact_id_unless_it_resolves() -> None:
    a = _Fake(
        "snipeit",
        hits=(_hit("T-100", "Laptop"),),
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        lookup_error=AppLookupNotFoundError("no tag"),
    )
    _register(a)
    found = await search_all("laptop", 5, deadlines=QUICK)
    assert found.query_is_exact_id is False and found.exact == []
    assert [h.id for h in found.groups[0].hits] == ["T-100"]


async def test_snipeit_tag_that_resolves_is_an_exact_id() -> None:
    a = _Fake(
        "snipeit",
        hits=(_hit("ASSET-7", "Laptop"),),
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        label=_label("Laptop"),
    )
    _register(a)
    found = await search_all("ASSET-7", 5, deadlines=QUICK)
    assert found.query_is_exact_id is True
    assert [h.id for h in found.exact] == ["ASSET-7"] and found.groups[0].hits == []


@pytest.mark.parametrize("text", ["12", "loc:12"])
async def test_snipeit_numeric_and_location_ids_count_even_when_they_do_not_resolve(
    text: str,
) -> None:
    a = _Fake(
        "snipeit",
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        lookup_error=AppLookupNotFoundError("gone"),
    )
    _register(a)
    assert (await search_all(text, 5, deadlines=QUICK)).query_is_exact_id is True


# -- Kept ---------------------------------------------------------------------------------


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeKept]:
    monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    monkeypatch.setenv("LABELYARD_KEPT_TIMEOUT", "5.0")
    get_settings.cache_clear()
    with respx.mock(assert_all_called=False) as router:
        yield FakeKept(router)
    get_settings.cache_clear()


@pytest.mark.parametrize("word", ["garage", "bakery"])
async def test_bare_kept_word_is_not_an_exact_id(kept: FakeKept, word: str) -> None:
    plugin = bound(KeptPlugin)
    assert plugin.canonical_id(word) is not None  # the trap: Kept's alphabet recognises it
    _register(plugin)
    found = await search_all(word, 5, deadlines=QUICK)
    assert found.query_is_exact_id is False
    assert found.exact == []
    if word == "garage":
        assert [h.id for h in found.groups[0].hits] != []  # the place rows stay


async def test_bare_kept_code_that_resolves_is_an_exact_id(kept: FakeKept) -> None:
    _register(bound(KeptPlugin))
    found = await search_all(BOX_CODE, 5, deadlines=QUICK)
    assert found.query_is_exact_id is True
    assert [h.id for h in found.exact] == [BOX_CODE]
    assert BOX_CODE not in [h.id for h in found.groups[0].hits]


async def test_bare_kept_code_is_ignored_when_kept_is_not_a_participating_source(
    kept: FakeKept,
) -> None:
    other = _Fake("other", hits=(_hit("1"),))
    _register(bound(KeptPlugin), other)
    found = await search_all(BOX_CODE, 5, frozenset({"other"}), deadlines=QUICK)
    assert found.query_is_exact_id is False and found.exact == []
    assert kept.requests == []  # Kept was not asked at all


async def test_a_kept_link_is_an_exact_id_even_when_it_does_not_resolve(kept: FakeKept) -> None:
    _register(bound(KeptPlugin))
    gone = "0199b0a2-0000-7000-8000-00000000dead"
    found = await search_all(f"/t/{gone}", 5, deadlines=QUICK)
    assert found.query_is_exact_id is True and found.exact == []


async def test_short_code_hit_and_thing_link_hit_of_the_same_item_collapse_into_one() -> None:
    """The Kept shape: the search row carries the short code, the link names the uuid."""

    def canonical(text: str) -> str | None:
        plain = text.strip()
        if plain.startswith("/t/"):
            return plain[3:]
        if plain.startswith("https://kept.example.invalid/l/"):
            return plain.rsplit("/", 1)[1]
        return None

    a = _Fake(
        "kept",
        hits=(_hit("7KQ4MZ", "Box"), _hit("3FHT9Z", "Drill")),
        canonical=canonical,
        label=_label("Box", "https://kept.example.invalid/l/7KQ4MZ"),
    )
    _register(a)
    found = await search_all(f"/t/{BOX}", 5, deadlines=QUICK)
    assert [h.id for h in found.exact] == ["7KQ4MZ"]  # one row, the search row
    assert [h.id for h in found.groups[0].hits] == ["3FHT9Z"]


async def test_kept_total_is_a_lower_bound_and_answers_the_more_flag(kept: FakeKept) -> None:
    kept.add_things(450)
    _register(bound(KeptPlugin))
    found = await search_all("Bulk", 5, deadlines=QUICK)
    (group,) = found.groups
    assert group.more is True
    assert len(group.hits) == 5 and group.total == 6  # one more than the slice, not 450


async def test_kept_total_is_exact_when_kept_has_no_more(kept: FakeKept) -> None:
    _register(bound(KeptPlugin))
    found = await search_all("drill", 5, deadlines=QUICK)
    assert found.groups[0].more is False


async def test_kept_multi_page_search_stops_at_the_deadline_and_answers_partial_with_more(
    kept: FakeKept,
) -> None:
    kept.add_things(450)
    plugin = bound(KeptPlugin)
    real_read = plugin._read
    calls = 0

    async def slow_second_page(path: str, *, page: bool = False) -> Any:
        nonlocal calls
        calls += 1
        if calls >= 3:  # the places, the first page of things, then the second
            await asyncio.sleep(30)
        return await real_read(path, page=page)

    plugin._read = slow_second_page  # type: ignore[method-assign]
    _register(plugin)
    found = await search_all(
        "Bulk", 450, deadlines=SearchDeadlines(overall=5.0, per_integration=0.3)
    )
    (group,) = found.groups
    assert group.status == "timeout"
    assert group.more is True
    assert 0 < len(group.hits) <= 200  # what the first page gave, nothing invented
    assert calls == 3


# -- the query never leaves ---------------------------------------------------------------


async def test_the_query_is_not_in_the_answer_or_the_log(caplog: pytest.LogCaptureFixture) -> None:
    _register(
        _Fake("a", search_error=RuntimeError("canary-query-text")),
        _Fake("b", canonical=_digits, lookup_error=RuntimeError("canary-query-text")),
    )
    with caplog.at_level(logging.DEBUG):
        found = await search_all("canary-query-text", 5, deadlines=QUICK)
    assert "canary-query-text" not in found.model_dump_json()
    assert "canary-query-text" not in caplog.text


# -- review round 1 -------------------------------------------------------------------------


async def test_the_lookup_gets_the_recognised_id_not_the_typed_text() -> None:
    a = _Fake("a", canonical=_digits, label=_label("Item 12"))
    _register(a)
    await search_all("#12", 5, deadlines=QUICK)
    assert a.lookups == ["12"]


async def test_hash_id_resolves_through_the_real_spoolman_plugin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.integrations.spoolman.plugin import SpoolmanPlugin

    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", "https://spoolman.example")
    get_settings.cache_clear()
    with respx.mock(assert_all_called=False) as router:
        router.get("https://spoolman.example/api/v1/spool").mock(
            return_value=httpx.Response(200, json=[], headers={"x-total-count": "0"})
        )
        spool = router.get("https://spoolman.example/api/v1/spool/12").mock(
            return_value=httpx.Response(
                200, json={"id": 12, "filament": {"vendor": {"name": "V"}, "name": "PLA"}}
            )
        )
        _register(bound(SpoolmanPlugin))
        found = await search_all("#12", 5, deadlines=QUICK)
    get_settings.cache_clear()
    assert spool.called
    assert [h.id for h in found.exact] == ["12"]


async def test_snipeit_numeric_id_does_not_give_an_exact_hit_and_its_own_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asset 12 has the tag AT-0012: the row's address is the label's address, not its id."""
    from app.integrations.snipeit.plugin import SnipeITPlugin

    base, web = "https://snipe-it.example", "https://snipe.public.example"
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", base)
    monkeypatch.setenv("LABELYARD_SNIPEIT_WEB_URL", web)
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "canary-key")
    get_settings.cache_clear()
    asset = {
        "id": 12,
        "name": "Laptop 12",
        "asset_tag": "AT-0012",
        "model": {"id": 1, "name": "X1"},
        "status_label": {"id": 2, "name": "Ready", "status_meta": "deployable"},
        "image": "",
    }
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{base}/api/v1/locations").mock(
            return_value=httpx.Response(200, json={"total": 0, "rows": []})
        )
        router.get(f"{base}/api/v1/hardware").mock(
            return_value=httpx.Response(200, json={"total": 1, "rows": [asset]})
        )
        router.get(f"{base}/api/v1/hardware/bytag/12").mock(return_value=httpx.Response(404))
        router.get(f"{base}/api/v1/hardware/12").mock(return_value=httpx.Response(200, json=asset))
        _register(bound(SnipeITPlugin))
        found = await search_all("12", 5, deadlines=QUICK)
    get_settings.cache_clear()
    assert [h.id for h in found.exact] == ["AT-0012"]  # the search row, once
    (group,) = found.groups
    assert group.hits == []
    assert group.total == 0


async def test_a_row_with_the_address_of_the_label_is_the_exact_item_whatever_its_id() -> None:
    """The generic rule behind the Snipe-IT case, for any plugin (Grocy, Spoolman, a new one)."""
    url = "https://internal.example.invalid/item/7"
    a = _Fake(
        "a",
        hits=(_hit("TAG-7", "Seven", url=url), _hit("TAG-8", "Eight", url="https://x/8")),
        canonical=_digits,
        label=_label("Seven", url),
    )
    _register(a)
    found = await search_all("7", 5, deadlines=QUICK)
    assert [h.id for h in found.exact] == ["TAG-7"]
    assert [h.id for h in found.groups[0].hits] == ["TAG-8"]


async def test_a_row_with_another_address_stays_in_the_group() -> None:
    a = _Fake(
        "a",
        hits=(_hit("TAG-7", "Seven", url="https://internal.example.invalid/item/8"),),
        canonical=_digits,
        label=_label("Seven", "https://internal.example.invalid/item/7"),
    )
    _register(a)
    found = await search_all("7", 5, deadlines=QUICK)
    assert [h.id for h in found.exact] == ["7"]  # built from the lookup
    assert [h.id for h in found.groups[0].hits] == ["TAG-7"]


async def test_group_total_does_not_count_the_row_that_moved_to_exact() -> None:
    a = _Fake(
        "a", hits=(_hit("12"), _hit("13")), total=2, canonical=_digits, label=_label("Item 12")
    )
    _register(a)
    group = (await search_all("12", 5, deadlines=QUICK)).groups[0]
    assert ([h.id for h in group.hits], group.total) == (["13"], 1)


async def test_group_total_is_kept_when_the_exact_hit_came_from_the_lookup_only() -> None:
    a = _Fake("a", hits=(_hit("13"),), total=1, canonical=_digits, label=_label("Item 12"))
    _register(a)
    group = (await search_all("12", 5, deadlines=QUICK)).groups[0]
    assert ([h.id for h in group.hits], group.total) == (["13"], 1)


async def test_group_total_is_kept_when_there_is_no_exact_hit() -> None:
    a = _Fake(
        "a",
        hits=(_hit("12"), _hit("13")),
        total=2,
        canonical=_digits,
        lookup_error=AppLookupNotFoundError("gone"),
    )
    _register(a)
    group = (await search_all("12", 5, deadlines=QUICK)).groups[0]
    assert ([h.id for h in group.hits], group.total) == (["12", "13"], 2)


async def test_group_total_never_goes_below_zero() -> None:
    a = _Fake("a", hits=(_hit("12"),), total=0, canonical=_digits, label=_label("Item 12"))
    _register(a)
    assert (await search_all("12", 5, deadlines=QUICK)).groups[0].total == 0


# -- a plugin says itself that an id form can be a word (M4) and the lookup of such a text (M3)


def _hyphen_code(text: str) -> str | None:
    folded = text.replace("-", "").upper()
    return folded if len(folded) == 6 and folded.isalnum() else None


def _any_text(text: str) -> bool:
    return True


async def test_a_plugin_that_could_be_a_word_is_tentative_without_any_name_check() -> None:
    a = _Fake(
        "someother",
        canonical=_hyphen_code,
        word_like=_any_text,
        lookup_error=AppLookupNotFoundError("gone"),
    )
    _register(a)
    found = await search_all("hotdog", 5, deadlines=QUICK)
    assert found.query_is_exact_id is False


async def test_a_plugin_that_does_not_say_so_recognises_definitively_whatever_its_name() -> None:
    a = _Fake(
        "kept", canonical=_hyphen_code, lookup_error=AppLookupNotFoundError("gone")
    )  # the name of a plugin that is word-like elsewhere: no effect
    _register(a)
    assert (await search_all("hotdog", 5, deadlines=QUICK)).query_is_exact_id is True


async def test_a_word_costs_no_lookup_when_the_search_answered_without_the_id() -> None:
    a = _Fake(
        "a",
        hits=(_hit("T-100", "Laptop"),),
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        label=_label("Laptop"),
    )
    _register(a)
    found = await search_all("laptop", 5, deadlines=QUICK)
    assert a.lookups == []
    assert found.query_is_exact_id is False and found.exact == []


async def test_a_code_found_by_the_search_is_the_row_and_costs_no_lookup() -> None:
    a = _Fake(
        "a",
        hits=(_hit("ASSET-7", "Laptop"),),
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        label=_label("Laptop"),
    )
    _register(a)
    found = await search_all("ASSET-7", 5, deadlines=QUICK)
    assert a.lookups == []
    assert [h.id for h in found.exact] == ["ASSET-7"] and found.query_is_exact_id is True
    assert found.groups[0].hits == []


async def test_an_exact_asset_outside_the_slice_is_found_through_the_lookup() -> None:
    """Snipe-IT orders by change time: the tag itself may come after five other matches."""
    others = tuple(_hit(f"ASSET-7{i}", "Other") for i in range(5))
    a = _Fake(
        "a",
        hits=(*others, _hit("ASSET-7", "Laptop")),
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        label=_label("Laptop"),
    )
    _register(a)
    found = await search_all("ASSET-7", 5, deadlines=QUICK)
    assert a.lookups == ["ASSET-7"]
    assert [h.id for h in found.exact] == ["ASSET-7"] and found.query_is_exact_id is True


@pytest.mark.parametrize("flag", ["more", "truncated"])
async def test_an_answer_with_an_unknown_total_is_no_evidence(flag: str) -> None:
    a = _Fake(
        "a",
        hits=(_hit("T-100", "Laptop"),),
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        lookup_error=AppLookupNotFoundError("gone"),
        more=flag == "more",
        truncated=flag == "truncated",
    )
    _register(a)
    await search_all("laptop", 5, deadlines=QUICK)
    assert a.lookups == ["laptop"]


async def test_a_failed_search_still_looks_up_a_tentative_text() -> None:
    a = _Fake(
        "a",
        canonical=_snipeit_canonical,
        word_like=_snipeit_word,
        label=_label("Laptop"),
        search_error=httpx.ConnectError("down"),
    )
    _register(a)
    found = await search_all("ASSET-7", 5, deadlines=QUICK)
    assert a.lookups == ["ASSET-7"]
    assert [h.id for h in found.exact] == ["ASSET-7"]
    assert found.groups[0].status == "unreachable"


async def test_a_typed_form_the_search_may_not_understand_is_still_looked_up() -> None:
    """``hot-dog`` reaches the search as typed, so its silence says nothing about ``HOTDOG``."""
    a = _Fake(
        "a",
        canonical=_hyphen_code,
        word_like=_any_text,
        lookup_error=AppLookupNotFoundError("gone"),
    )
    _register(a)
    await search_all("hot-dog", 5, deadlines=QUICK)
    assert a.lookups == ["HOTDOG"]


@pytest.mark.parametrize("word", ["hot-dog", "pan-fry", "kit-kat"])
async def test_a_hyphenated_kept_word_is_not_an_exact_id(kept: FakeKept, word: str) -> None:
    _register(bound(KeptPlugin))
    found = await search_all(word, 5, deadlines=QUICK)
    assert found.query_is_exact_id is False and found.exact == []


async def test_a_typed_kept_code_with_a_hyphen_resolves_and_is_an_exact_id(
    kept: FakeKept,
) -> None:
    _register(bound(KeptPlugin))
    found = await search_all("7KQ-4MZ", 5, deadlines=QUICK)
    assert found.query_is_exact_id is True
    assert [h.id for h in found.exact] == [BOX_CODE]


async def _kept_requests_of(text: str, kept: FakeKept) -> int:
    plugin = bound(KeptPlugin)
    kept.requests.clear()
    await plugin.search(text, offset=0, limit=5)
    return len(kept.requests)


@pytest.mark.parametrize("text", ["bakery", BOX_CODE])
async def test_kept_costs_no_read_beyond_its_search_for_a_word_or_a_code_it_found(
    kept: FakeKept, text: str
) -> None:
    alone = await _kept_requests_of(text, kept)
    _register(bound(KeptPlugin))
    kept.requests.clear()
    await search_all(text, 5, deadlines=QUICK)
    assert len(kept.requests) == alone


async def test_kept_link_still_costs_its_lookup(kept: FakeKept) -> None:
    """Counter-test: a definitive form is looked up, so the saving is not a blanket skip."""
    _register(bound(KeptPlugin))
    await search_all(f"/t/{BOX}", 5, deadlines=QUICK)
    assert any(f"/api/v1/things/{BOX}" in path for path in kept.paths())


def test_the_plugins_say_which_of_their_ids_could_be_words() -> None:
    from app.integrations.snipeit.plugin import SnipeITPlugin
    from app.integrations.spoolman.plugin import SpoolmanPlugin

    kept_plugin, snipe, spool = bound(KeptPlugin), bound(SnipeITPlugin), bound(SpoolmanPlugin)
    assert [kept_plugin.could_be_a_word(t) for t in ("garage", "7KQ-4MZ", "hot-dog")] == [True] * 3
    assert not any(
        kept_plugin.could_be_a_word(t)
        for t in (f"/t/{BOX}", BOX, f"place:{PLACE_GARAGE}", f"{BASE}/l/{BOX_CODE}", "plain text")
    )
    assert [snipe.could_be_a_word(t) for t in ("laptop", "AT-0012")] == [True, True]
    assert not any(snipe.could_be_a_word(t) for t in ("12", "loc:5"))
    assert not hasattr(spool, "could_be_a_word")  # the default: a recognised form is an id


async def test_kept_group_total_does_not_count_the_row_that_moved_to_exact(kept: FakeKept) -> None:
    _register(bound(KeptPlugin))
    group = (await search_all(BOX_CODE, 5, deadlines=QUICK)).groups[0]
    assert (group.hits, group.total) == ([], 0)


# -- re-review R1: a row of another id form is no evidence about a code ---------------------


@pytest.mark.parametrize(
    ("code", "name"),
    [(GARAGE_CODE, "Garage"), (BOX_CODE, "Box Cables"), (DRILL_CODE, "Cordless Drill")],
)
async def test_a_kept_place_thing_or_container_code_is_an_exact_hit(
    kept: FakeKept, code: str, name: str
) -> None:
    _register(bound(KeptPlugin))
    found = await search_all(code, 5, deadlines=QUICK)
    assert found.query_is_exact_id is True
    (hit,) = found.exact
    assert hit.name.startswith(name)
    group = found.groups[0]
    assert all(not h.name.startswith(name) for h in group.hits)
    assert group.total == len(group.hits)


async def test_a_place_row_does_not_decide_a_code_the_search_found_no_row_for() -> None:
    """The generic rule: a row whose id has another form (``place:<uuid>``) says nothing."""
    a = _Fake(
        "a",
        hits=(_hit("place:0199b0a2-0000-7000-8000-000000000009", "Garage"),),
        canonical=_hyphen_code,
        word_like=_any_text,
        label=_label("Garage"),
    )
    _register(a)
    found = await search_all("5NPQ2R", 5, deadlines=QUICK)
    assert a.lookups == ["5NPQ2R"]
    assert [h.name for h in found.exact] == ["Garage"]


async def test_a_word_without_any_place_row_still_costs_no_lookup(kept: FakeKept) -> None:
    alone = await _kept_requests_of("bakery", kept)
    _register(bound(KeptPlugin))
    kept.requests.clear()
    found = await search_all("bakery", 5, deadlines=QUICK)
    assert len(kept.requests) == alone == 2 and found.query_is_exact_id is False


# -- re-review R4: the row of a resolved place leaves the group --------------------------------


async def test_a_resolved_place_code_leaves_no_group_row_and_total_zero(kept: FakeKept) -> None:
    _register(bound(KeptPlugin))
    found = await search_all(GARAGE_CODE, 5, deadlines=QUICK)
    group = found.groups[0]
    assert [h.id for h in found.exact] == [f"place:{PLACE_GARAGE}"]  # the place's own row
    assert group.hits == []
    assert group.total == 0


async def test_a_place_found_by_name_keeps_its_row(kept: FakeKept) -> None:
    """Counter-test: no code was resolved, so nothing is dropped."""
    _register(bound(KeptPlugin))
    group = (await search_all("Garage", 5, deadlines=QUICK)).groups[0]
    assert f"place:{PLACE_GARAGE}" in [h.id for h in group.hits]


async def test_a_code_whose_memo_entry_is_gone_keeps_the_row_without_a_crash(
    kept: FakeKept,
) -> None:
    plugin = bound(KeptPlugin)
    real = plugin.lookup

    async def forgetting(identifier: str) -> Any:
        label = await real(identifier)
        plugin._codes.clear()  # evicted between the lookup and the answer
        return label

    plugin.lookup = forgetting  # type: ignore[method-assign]
    _register(plugin)
    found = await search_all(GARAGE_CODE, 5, deadlines=QUICK)
    assert [h.id for h in found.exact] == [GARAGE_CODE]  # built from the lookup
    assert f"place:{PLACE_GARAGE}" in [h.id for h in found.groups[0].hits]


async def test_a_plugin_names_the_row_ids_of_the_item_it_resolved() -> None:
    class _Identity(_WordLike):
        def row_ids(self, label: LabelData) -> set[str]:
            return {f"place:{label.primary_id}"}

    a = _Identity(
        "a",
        hits=(_hit("place:Garage", "Garage"), _hit("other", "Other")),
        total=2,
        canonical=_hyphen_code,
        word_like=_any_text,
        label=_label("Garage"),
    )
    a.label = LabelData(
        source_app="x", title="G", item_name="G", primary_id="Garage", qr_payload="https://x/l/G"
    )
    _register(a)
    group = (await search_all("5NPQ2R", 5, deadlines=QUICK)).groups[0]
    assert [h.id for h in group.hits] == ["other"] and group.total == 1


def _facts(code: str) -> KeptFacts:
    from app.schemas.kept_style import KeptStyle

    return KeptFacts(kind="place", code=code, name="x", style=KeptStyle.CLASSIC)


def test_kept_names_the_row_id_of_a_place_only() -> None:
    plugin = bound(KeptPlugin)
    plugin._remember(GARAGE_CODE, "place", PLACE_GARAGE, plugin._memo_scope)
    plugin._remember(BOX_CODE, "thing", BOX, plugin._memo_scope)
    label = LabelData(
        source_app="kept",
        title="x",
        item_name="x",
        primary_id="x",
        kept=_facts(GARAGE_CODE),
    )
    assert plugin.row_ids(label) == {f"place:{PLACE_GARAGE}"}
    assert plugin.row_ids(label.model_copy(update={"kept": _facts(BOX_CODE)})) == set()
    assert plugin.row_ids(label.model_copy(update={"kept": None})) == set()
