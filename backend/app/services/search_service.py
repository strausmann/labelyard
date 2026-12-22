# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One search across all integrations, answering partial results as data (#343, ADR 0079).

Every configured integration with a search is asked at once. An integration that is slow,
unreachable or broken becomes a group with a status; it never fails the answer. When the text is
an id of an integration (an asset tag, ``#12``, a label link) that integration's item comes
first as an exact hit and leaves its group.

Bounds: each plugin call takes a slot of the process-wide lookup gate (ADR 0069), each
integration has its own deadline and the whole search one more. The caller counts the search as
one request. The query is never logged or put in an answer.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import Any, Final

import httpx

from app.integrations.base import (
    DeadlineSearchPlugin,
    IntegrationPlugin,
    RecognisingPlugin,
    SearchablePlugin,
    SearchHits,
)
from app.integrations.capabilities import CAPABILITIES
from app.integrations.kept.codes import fold_short_code
from app.integrations.registry import IntegrationRegistry
from app.schemas.label_data import LabelData
from app.schemas.lookup import AggregateSearch, ExactHit, LookupHit, SearchGroup, SearchStatus
from app.services.errors import IntegrationNotConfiguredError
from app.services.lookup_gate import lookup_gate
from app.services.lookup_service import AppLookupService, UnknownAppError, cap_hit_text

__all__ = ["SearchDeadlines", "hit_from_label", "search_all"]

_log = logging.getLogger(__name__)

#: How long an integration may exceed its own deadline before it is cut off: a plugin that
#: knows its deadline (``DeadlineSearchPlugin``) answers what it has just before this ends.
_GRACE_S: Final = 0.5
#: A bare six-character token; with Kept's alphabet it may be a short code or an ordinary word.
_BARE_TOKEN: Final = re.compile(r"[A-Za-z0-9]{6}")
_DIGITS: Final = re.compile(r"[0-9]+")


@dataclass(frozen=True)
class SearchDeadlines:
    """Seconds: the whole search, and one integration's part of it."""

    overall: float = 8.0
    per_integration: float = 5.0


@dataclass
class _Part:
    """What one integration contributed."""

    plugin: IntegrationPlugin
    #: The id form the plugin gave the text, ``None`` when it does not recognise it.
    recognised: str | None = None
    #: The recognition may be an ordinary word: only a resolving lookup makes it an id.
    tentative: bool = False
    search_status: SearchStatus = "timeout"
    found: SearchHits | None = None
    label: LabelData | None = None
    #: Not configured after all: no group.
    absent: bool = False
    exact: LookupHit | None = None
    ids: set[str] = field(default_factory=set)

    @property
    def is_exact_id(self) -> bool:
        if self.recognised is None:
            return False
        return not self.tentative or self.label is not None


def hit_from_label(app: str, canonical_id: str, label: LabelData) -> LookupHit:
    """A hit for an item that was looked up and not found by the search: name and link only."""
    del app  # the hit belongs to its group's app; kept so the call reads like the others
    name = label.item_name or label.title or canonical_id
    return cap_hit_text(LookupHit(id=canonical_id, name=name, url=label.qr_payload, image=False))


def _status_of(exc: BaseException) -> SearchStatus:
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(exc, httpx.TransportError):
        return "unreachable"
    return "error"


def _recognise(plugin: IntegrationPlugin, text: str) -> tuple[str | None, bool]:
    """The id form of ``text`` for ``plugin`` and whether it may be an ordinary word.

    Kept recognises any six characters of its code alphabet and Snipe-IT any word of the
    asset-tag characters: an id only when the item exists. Ids of a form that no word has
    (digits, ``loc:``, a link) are ids whether or not the item exists.
    """
    if not isinstance(plugin, RecognisingPlugin):
        return None, False
    canonical = plugin.canonical_id(text)
    if canonical is None:
        return None, False
    if plugin.name == "kept":
        return canonical, bool(_BARE_TOKEN.fullmatch(text)) and fold_short_code(text) is not None
    if plugin.name == "snipeit":
        plain = _DIGITS.fullmatch(text) is None and not text.startswith("loc:")
        return canonical, plain and canonical == text
    return canonical, False


async def _search(
    plugin: IntegrationPlugin, query: str, limit: int, deadline_at: float, part: _Part
) -> None:
    """The plugin's search under the lookup gate; the outcome goes into ``part``."""
    assert isinstance(plugin, SearchablePlugin)
    try:
        async with asyncio.timeout_at(deadline_at + _GRACE_S), lookup_gate():
            if isinstance(plugin, DeadlineSearchPlugin):
                found = await plugin.search_until(
                    query, offset=0, limit=limit, deadline=deadline_at
                )
            else:
                found = await plugin.search(query, offset=0, limit=limit)
    except IntegrationNotConfiguredError:
        part.absent = True
        return
    except Exception as exc:
        # The class name only: a message can hold the upstream's address or the query.
        part.search_status = _status_of(exc)
        _log.info(
            "search of %s failed: %s (query of %d characters)",
            plugin.name,
            type(exc).__name__,
            len(query),
        )
        return
    hits = tuple(cap_hit_text(h) for h in found.hits[:limit])
    part.found = SearchHits(
        hits=hits,
        total=found.total,
        truncated=found.truncated,
        more=found.more or found.truncated,
        partial=found.partial,
    )
    part.search_status = "timeout" if found.partial else "ok"


async def _lookup(plugin: IntegrationPlugin, text: str, deadline_at: float, part: _Part) -> None:
    """Resolve the recognised id; a miss or a failure is no exact hit and no error."""
    try:
        async with asyncio.timeout_at(deadline_at + _GRACE_S), lookup_gate():
            part.label = await AppLookupService().lookup(plugin.name, text)
    except Exception as exc:
        _log.debug("exact lookup in %s gave nothing: %s", plugin.name, type(exc).__name__)


def _settle(part: _Part, label_ids: set[str]) -> None:
    """Pick the exact hit and take its row out of the group."""
    assert part.recognised is not None
    plugin = part.plugin
    ids = {part.recognised, *label_ids}
    part.ids = ids
    if part.label is None:
        return
    rows = part.found.hits if part.found else ()
    row = next((h for h in rows if h.id in ids), None)
    part.exact = row or hit_from_label(plugin.name, part.recognised, part.label)


def _resolved_ids(part: _Part) -> set[str]:
    """The id form of the item the lookup resolved, from the address its label carries."""
    plugin = part.plugin
    if (
        part.label is None
        or part.label.qr_payload is None
        or not isinstance(plugin, RecognisingPlugin)
    ):
        return set()
    canonical = plugin.canonical_id(part.label.qr_payload)
    return {canonical} if canonical else set()


async def _run_part(part: _Part, query: str, limit: int, deadlines: SearchDeadlines) -> None:
    loop = asyncio.get_running_loop()
    deadline_at = loop.time() + deadlines.per_integration
    jobs: list[Coroutine[Any, Any, None]] = [_search(part.plugin, query, limit, deadline_at, part)]
    if part.recognised is not None:
        jobs.append(_lookup(part.plugin, query, deadline_at, part))
    await asyncio.gather(*jobs)
    if part.recognised is not None:
        _settle(part, _resolved_ids(part))


def _participants(apps: frozenset[str] | None) -> list[IntegrationPlugin]:
    registered = IntegrationRegistry.all()
    if apps is not None and (unknown := apps - registered.keys()):
        raise UnknownAppError(f"unknown integration {sorted(unknown)[0]!r}")
    order = list(CAPABILITIES)
    plugins = [
        p
        for name, p in registered.items()
        if (apps is None or name in apps) and isinstance(p, SearchablePlugin) and p.is_configured()
    ]
    return sorted(
        plugins, key=lambda p: order.index(p.name) if p.name in order else len(order)
    )  # stable: unknown names keep the registry order


async def search_all(
    query: str,
    limit: int,
    apps: frozenset[str] | None = None,
    *,
    deadlines: SearchDeadlines = SearchDeadlines(),
) -> AggregateSearch:
    """Search every configured integration (or ``apps``) at once.

    Raises:
        UnknownAppError: ``apps`` names an integration that is not registered.
    """
    text = query.strip()
    parts = [_Part(plugin=p) for p in _participants(apps)]
    for part in parts:
        part.recognised, part.tentative = _recognise(part.plugin, text)
    try:
        async with asyncio.timeout(deadlines.overall), asyncio.TaskGroup() as group:
            for part in parts:
                group.create_task(_run_part(part, text, limit, deadlines))
    except TimeoutError:
        # What did not finish stays "timeout"; what finished is kept (partial groups). A part cut
        # after its lookup answered still gets its exact hit.
        for part in parts:
            if part.recognised is not None:
                _settle(part, _resolved_ids(part))
    live = [p for p in parts if not p.absent]
    live.sort(key=lambda p: p.exact is None)  # the integration with an exact match first
    groups = [_group(p) for p in live]
    return AggregateSearch(
        query_is_exact_id=any(p.is_exact_id for p in live),
        exact=[
            ExactHit.model_validate({**p.exact.model_dump(), "app": p.plugin.name})
            for p in live
            if p.exact is not None
        ],
        groups=groups,
    )


def _group(part: _Part) -> SearchGroup:
    found = part.found
    hits = [h for h in (found.hits if found else ()) if h.id not in part.ids or part.exact is None]
    return SearchGroup(
        app=part.plugin.name,
        display_name=part.plugin.display_name,
        total=found.total if found else 0,
        hits=hits,
        status=part.search_status,
        more=(found.more or found.partial) if found else False,
    )
