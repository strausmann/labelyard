# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""API schema for the lookup endpoint (Phase 6a Task 4).

``LookupResult`` is the JSON-serialisable view of what ``AppLookupService``
returns.  It wraps ``LabelData`` (the internal domain object) by projecting its
fields into a stable REST shape — callers see ``app``, ``id``, ``name``,
``url`` (external deep-link), and ``extra`` for integration-specific extras.

Keeping this as a separate schema (rather than exposing ``LabelData`` directly)
means we can evolve the internal ``LabelData`` shape without changing the
public API contract.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LookupResult(BaseModel):
    """REST view of a resolved integration entity."""

    model_config = ConfigDict(frozen=True)

    app: Literal["snipeit", "grocy", "spoolman", "kept"] = Field(  # keep in step with LOOKUP_APPS
        description="Integration app that resolved this entity",
    )
    id: str = Field(
        description="The entity identifier as supplied by the caller",
    )
    name: str | None = Field(
        default=None,
        description="Human-readable display name of the entity",
    )
    url: str | None = Field(
        default=None,
        description=(
            "Deep-link URL to the entity in the integration's web UI "
            "(e.g. Snipe-IT asset page, Grocy product page, Spoolman spool page)"
        ),
    )
    extra: dict[str, object] = Field(
        default_factory=dict,
        description=(
            "Integration-specific extras not covered by the core fields. "
            "Contents vary by app — see each integration's plugin docs."
        ),
    )


#: Most items one page of a listing or search answers.
LOOKUP_PAGE_SIZE_MAX = 100
#: Longest search text the listing takes.
LOOKUP_QUERY_MAX = 200


FactKind = Literal["text", "badge", "date", "money", "quantity"]


class Fact(BaseModel):
    """One labelled fact about an item (an asset's status, a product's stock, a spool's weight).

    ``value`` is ``None`` when the app has none. ``person`` marks a value that names a person;
    it is dropped before it leaves the hub unless the person-names switch is on.
    """

    model_config = ConfigDict(frozen=True)

    key: str = Field(description="Stable key of the fact (not translated)")
    label: str = Field(description="The fact's name as the app calls it")
    value: str | None = Field(default=None, description="The fact's value; null when unknown")
    kind: FactKind = Field(description="How the value is shown")
    currency: str | None = Field(default=None, description="ISO 4217 code, for kind money")
    person: bool = Field(default=False, description="The value names a person")


class ItemDetails(BaseModel):
    """What the item page shows: title, kind, facts, whether a picture exists."""

    model_config = ConfigDict(frozen=True)

    title: str
    kind: str
    fields: list[Fact] = Field(default_factory=list)
    image: bool = Field(description="The item has a picture at the image route")
    restricted: list[str] = Field(
        default_factory=list,
        description="Keys of facts left out because the caller may not see them",
    )


class LookupHit(BaseModel):
    """One item of a listing or search (#242, #383): enough to recognise and pick it.

    ``id`` is ready for ``GET /api/v1/lookup/{app}/{id}`` and for the batch print. The texts
    come from the integration and are cut like a label's text. ``url`` is the item's page
    under the integration's web address, ``None`` without one (ADR 0033).
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(description="The identifier the item lookup and the batch print take")
    name: str = Field(description="The item's name, the same title its label carries")
    url: str | None = Field(
        default=None,
        description="The item's page under the integration's web address; null without one",
    )
    detail: str | None = Field(
        default=None,
        description="One line of context from the integration (for a spool: its material)",
    )
    location: str | None = Field(default=None, description="Where the item is, if the app knows")
    remaining_g: int | None = Field(
        default=None, description="Spools only: the filament left on the spool, in grams"
    )
    colors: list[str] = Field(
        default_factory=list,
        description="Spools only: the filament colours as RRGGBB codes (several: multi-colour)",
    )
    kind: str | None = Field(
        default=None,
        description="What the item is (asset, location, product, ...), if the app has kinds",
    )
    facts: list[Fact] = Field(
        default_factory=list, description="Facts that help to recognise the item before printing"
    )
    image: bool = Field(default=False, description="The item has a picture at the image route")


class LookupPage(BaseModel):
    """One page of an integration's items, newest first (ADR 0046, #242, #383)."""

    model_config = ConfigDict(frozen=True)

    app: Literal["snipeit", "grocy", "spoolman", "kept"]  # keep in step with LOOKUP_APPS
    items: list[LookupHit]
    page: int = Field(ge=1, description="The page asked for, from 1")
    page_size: int = Field(ge=1, le=LOOKUP_PAGE_SIZE_MAX)
    total: int = Field(ge=0, description="How many items match, over all pages")
    truncated: bool = Field(
        default=False,
        description=(
            "The search read only the newest items of a very large collection: older ones "
            "can match without being counted"
        ),
    )


class LocationAssetsPage(BaseModel):
    """One page of the assets at a Snipe-IT location (1.9.0 P4 Task 10, #236).

    ``sublocations`` are the locations named ``<code>-...`` (at most 200), always listed;
    ``items`` also holds their assets only when asked for. ``truncated`` says that a bound
    (200 child locations, 1000 assets) or a read limit cut the answer.
    """

    model_config = ConfigDict(frozen=True)

    location: LookupHit
    sublocations: list[LookupHit]
    items: list[LookupHit]
    page: int = Field(ge=1, description="The page asked for, from 1")
    page_size: int = Field(ge=1, le=LOOKUP_PAGE_SIZE_MAX)
    total: int = Field(ge=0, description="How many assets were read, over all pages")
    truncated: bool = Field(
        default=False, description="Child locations or assets beyond the read bounds exist"
    )


#: How one integration's part of a search across integrations ended. Fixed words: the status
#: carries no text of the upstream or of the query.
SearchStatus = Literal["ok", "unreachable", "timeout", "error"]


class SearchGroup(BaseModel):
    """One integration's answer to a search across integrations (#343).

    A failing integration is a group with a status, never an HTTP error: the others still
    answer. ``total`` is what the integration reports for all pages, not the number of ``hits``.
    """

    model_config = ConfigDict(frozen=True)

    app: str = Field(description="The integration (the ``app`` of the lookup routes)")
    display_name: str = Field(description="The integration's name for people")
    total: int = Field(ge=0, description="How many items match, or at least that many (``more``)")
    hits: list[LookupHit] = Field(description="The first hits, in the integration's own ranking")
    status: SearchStatus = Field(
        description="ok; unreachable (no connection); timeout (too slow, ``hits`` may be partial); "
        "error (anything else)"
    )
    more: bool = Field(
        default=False,
        description="``total`` is a lower bound (Kept does not count): show it as ``N+``",
    )


class ExactHit(LookupHit):
    """The item an id names, with the integration it belongs to (a hit alone does not say)."""

    app: str = Field(description="The integration the item belongs to")


class AggregateSearch(BaseModel):
    """The answer of ``GET /api/v1/lookup/search`` (#343, ADR 0079)."""

    model_config = ConfigDict(frozen=True)

    query_is_exact_id: bool = Field(
        description="At least one integration recognises the text as one of its ids "
        "(whether or not the item exists)"
    )
    exact: list[ExactHit] = Field(
        description="The items that the recognised ids name, one per recognising integration"
    )
    groups: list[SearchGroup] = Field(
        description="One group per configured, searchable integration: the one with an exact "
        "match first, then in the order of the integration list"
    )
