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
from dataclasses import dataclass, field
from typing import Final

import httpx

from app.integrations.base import (
    DeadlineSearchPlugin,
    IntegrationPlugin,
    RecognisingPlugin,
    RowIdentityPlugin,
    SearchablePlugin,
    SearchHits,
    WordLikePlugin,
)
from app.integrations.capabilities import CAPABILITIES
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
    #: The recognition may be an ordinary word: only the item itself makes it an id.
    tentative: bool = False
    search_status: SearchStatus = "timeout"
    found: SearchHits | None = None
    label: LabelData | None = None
    #: Not configured after all: no group.
    absent: bool = False
    exact: LookupHit | None = None
    ids: set[str] = field(default_factory=set)
    #: The search rows that are the exact item (same id, or the address of the resolved label).
    matched: tuple[LookupHit, ...] = ()

    @property
    def is_exact_id(self) -> bool:
        if self.recognised is None:
            return False
        return not self.tentative or self.exact is not None


def hit_from_label(canonical_id: str, label: LabelData) -> LookupHit:
    """A hit for an item that was looked up and not found by the search: name and link only."""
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

    The plugin says it itself: ``canonical_id`` for the form and, for a plugin whose forms an
    ordinary word can have too (Kept, Snipe-IT), ``could_be_a_word``. Such a text is an id only
    when the item exists; every other recognised form is an id whether or not it exists.
    """
    if not isinstance(plugin, RecognisingPlugin):
        return None, False
    canonical = plugin.canonical_id(text)
    if canonical is None:
        return None, False
    tentative = isinstance(plugin, WordLikePlugin) and plugin.could_be_a_word(text)
    return canonical, tentative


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


async def _lookup(
    plugin: IntegrationPlugin, identifier: str, deadline_at: float, part: _Part
) -> None:
    """Resolve the recognised id; a miss or a failure is no exact hit and no error."""
    try:
        async with asyncio.timeout_at(deadline_at + _GRACE_S), lookup_gate():
            part.label = await AppLookupService().lookup(plugin.name, identifier)
    except Exception as exc:
        _log.debug("exact lookup in %s gave nothing: %s", plugin.name, type(exc).__name__)


def _settle(part: _Part, label_ids: set[str]) -> None:
    """Pick the exact hit and note which rows of the group are that item."""
    assert part.recognised is not None
    ids = {part.recognised, *label_ids}
    part.ids = ids
    payload = part.label.qr_payload if part.label is not None else None
    rows = part.found.hits if part.found else ()
    # The same item by its id, or by the address its label carries (Snipe-IT's row id is the
    # asset tag, its label's id the number the text named; both name one address).
    part.matched = tuple(h for h in rows if h.id in ids or (payload and h.url == payload))
    if part.matched and (part.label is not None or part.tentative):
        part.exact = part.matched[0]
    elif part.label is not None:
        part.exact = hit_from_label(part.recognised, part.label)
    # else: an id that did not resolve gives no exact hit, and a word needs the item itself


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
    ids = {canonical} if canonical else set()
    if isinstance(plugin, RowIdentityPlugin):
        ids |= plugin.row_ids(part.label)
    return ids


def _search_decided(part: _Part, text: str) -> bool:
    """Whether the search itself settled a tentative text, so that no lookup is needed.

    A row with the id is the item. No row means the text is a word only when the answer is known
    to hold every match: neither cut (``truncated``) nor of unknown total (``more``) nor longer
    than the slice (``total``). Snipe-IT orders by change time, not by how well a tag matches, so
    the item can lie behind the slice. Only the text the search saw is evidence: a form typed
    differently from its canonical form (``hot-dog`` against ``HOTDOG``) may be one the search
    does not understand, and a failed or cut search says nothing.
    """
    found = part.found
    if part.search_status != "ok" or found is None or part.recognised is None:
        return False
    rows = found.hits
    if any(h.id == part.recognised for h in rows):
        return True
    if found.truncated or found.more or found.total > len(rows):
        return False
    # A row of another id form (Kept's ``place:<uuid>``) can be the item the code names without
    # carrying the code: its silence is no evidence, the lookup decides.
    if any(_form(h.id) != _form(part.recognised) for h in rows):
        return False
    return text.casefold() == part.recognised.casefold()


def _form(identifier: str) -> str:
    """The kind prefix of an id (``place`` of ``place:<uuid>``), empty for a plain id."""
    return identifier.partition(":")[0] if ":" in identifier else ""


async def _run_part(part: _Part, query: str, limit: int, deadlines: SearchDeadlines) -> None:
    loop = asyncio.get_running_loop()
    deadline_at = loop.time() + deadlines.per_integration
    search = _search(part.plugin, query, limit, deadline_at, part)
    recognised = part.recognised
    if recognised is None:
        await search
        return
    if part.tentative:
        # The search may answer the question for free (Kept reads are limited): look up only
        # when it did not decide it.
        await search
        if not part.absent and not _search_decided(part, query):
            await _lookup(part.plugin, recognised, deadline_at, part)
    else:
        await asyncio.gather(search, _lookup(part.plugin, recognised, deadline_at, part))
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
    rows = list(found.hits) if found else []
    # The rows of the exact item left the group: the count says so too, but only for rows that
    # were in the slice (an exact hit built from the lookup was never counted).
    moved = [h for h in rows if part.exact is not None and any(h is m for m in part.matched)]
    hits = [h for h in rows if not any(h is m for m in moved)]
    total = found.total if found else 0
    return SearchGroup(
        app=part.plugin.name,
        display_name=part.plugin.display_name,
        total=max(0, total - len(moved)),
        hits=hits,
        status=part.search_status,
        more=(found.more or found.partial) if found else False,
    )
