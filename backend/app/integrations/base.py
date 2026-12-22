# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Protocol contract for integration-lookup plugins.

Each external app (Snipe-IT, Spoolman, Grocy, future integrations) lives
in its own module under app.integrations.<name>, implements this Protocol,
and registers itself via setuptools entry-points (group
'label_hub.integrations'). The Protocol is @runtime_checkable so the
entry-points discovery in `app.integrations.__init__` can validate each
loaded class with isinstance() before registering it, rejecting broken
third-party plugins with a clear log message.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from app.images.source import ImageSource, ImageTarget
from app.schemas.label_data import LabelData
from app.schemas.lookup import ItemDetails, LookupHit

if TYPE_CHECKING:
    from app.settings_store import SettingsStore


@runtime_checkable
class IntegrationPlugin(Protocol):
    """Per-integration lookup contract."""

    name: str  # canonical id, e.g. "snipeit" — matches TemplateSchema.app
    display_name: str  # UI-friendly, e.g. "Snipe-IT"

    async def lookup(self, identifier: str) -> LabelData:
        """Resolve an integration-specific identifier to LabelData.

        Raises AppLookupNotFoundError (or a subclass) if the entity does not
        exist on the upstream app.
        """

    def bind(self, store: SettingsStore) -> None:
        """Attach the runtime settings store (called once in the lifespan after discovery)."""

    async def reconfigure(self) -> None:
        """Close and recreate the HTTP client from the current store values."""

    def is_configured(self) -> bool:
        """True when URL (and key, where needed) are set and usable. False before ``bind``."""


@dataclass(frozen=True)
class SearchHits:
    """What :meth:`SearchablePlugin.search` answers: one slice of the matching items."""

    hits: tuple[LookupHit, ...]
    #: How many items match in all, not only in this slice.
    total: int
    #: Only the newest items were read (a very large collection); older ones can match too.
    truncated: bool = False
    #: ``total`` is a lower bound, not an upstream count (Kept pages by cursor and does not count).
    more: bool = False
    #: A deadline cut the search: ``hits`` holds what was read until then.
    partial: bool = False


@runtime_checkable
class SearchablePlugin(Protocol):
    """Optional part of the contract (#242, #383): list and search the integration's items.

    A plugin without it keeps working; the listing endpoint answers 404
    ``integration_search_unsupported`` for it.
    """

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        """The items matching ``query`` (all of them for a blank one), newest first.

        ``offset`` and ``limit`` select the slice; ``total`` counts every match.
        """


@dataclass(frozen=True)
class LocationAssets:
    """What :meth:`LocationAssetsPlugin.location_assets` answers (Task 10)."""

    location: LookupHit
    sublocations: list[LookupHit]
    #: The requested slice of the assets read.
    hits: list[LookupHit]
    #: How many assets were read in all (at most the per-request bound), not only this slice.
    total: int
    #: A bound (child locations, assets) or a read limit cut what was read.
    truncated: bool


@runtime_checkable
class LocationAssetsPlugin(Protocol):
    """Optional: the assets at a location, for a scanned location label (Task 10, #236)."""

    async def location_assets(
        self, code_or_id: str, *, offset: int, limit: int, include_sublocations: bool
    ) -> LocationAssets:
        """The location, its child locations and a slice of its assets (and the children's)."""


@runtime_checkable
class DeadlineSearchPlugin(Protocol):
    """Optional, next to :class:`SearchablePlugin`: a search that reads several pages.

    It answers what it has read when ``deadline`` (a time of the running event loop,
    ``loop.time()``) comes, with ``SearchHits.partial`` set, instead of being cancelled and
    losing the pages it already holds.
    """

    async def search_until(
        self, query: str, *, offset: int, limit: int, deadline: float
    ) -> SearchHits:
        """Like :meth:`SearchablePlugin.search`, but stops at ``deadline`` with a partial answer."""


@runtime_checkable
class DetailsPlugin(Protocol):
    """Optional: facts and a picture flag for one item, for the item page."""

    #: The fact keys that carry a person; empty for a plugin without one.
    person_fact_keys: frozenset[str]

    async def details(self, identifier: str) -> ItemDetails:
        """The item's title, kind and facts. Raises like ``lookup`` when it does not exist."""


@runtime_checkable
class ImagePlugin(Protocol):
    """Optional: says where an item's picture comes from; never fetches it itself."""

    async def image(self, identifier: str) -> ImageSource | None:
        """The picture source, or ``None`` when the item has no picture."""


@runtime_checkable
class ImageTargetPlugin(Protocol):
    """Optional, next to :class:`ImagePlugin`: where and how the image service may fetch.

    Built by the same code that builds the plugin's own requests, so the app's
    authentication is honoured. A plugin that never fetches (Spoolman, whose ``image()``
    answers ``Generated`` only) does not have it; ``None`` means the service never fetches
    for that plugin either.
    """

    def image_target(self) -> ImageTarget | None:
        """The fetch target for the current settings, or ``None`` when not configured."""


@runtime_checkable
class RecognisingPlugin(Protocol):
    """Optional: tells, without a network call, whether a text is one of its identifiers."""

    def canonical_id(self, identifier: str) -> str | None:
        """The form the plugin's own ``LookupHit.id`` takes, or ``None`` if not recognised.

        Qualified by kind where kinds collide: a Snipe-IT asset is ``12`` for ``12``, ``#12`` or
        an asset link, but a location stays ``loc:12``.
        """

    def recognises(self, identifier: str) -> bool:
        """``canonical_id(identifier) is not None``."""


@runtime_checkable
class WordLikePlugin(Protocol):
    """Optional, next to :class:`RecognisingPlugin`: some of its id forms are also ordinary words.

    Kept recognises any six characters of its code alphabet (``garage``) and Snipe-IT any text
    of the asset-tag characters (``laptop``). The search counts such a text as an id only when
    the item exists. A plugin without this part recognises every form definitively: a form is
    an id whether or not the item exists.
    """

    def could_be_a_word(self, identifier: str) -> bool:
        """True when ``identifier`` (a text ``canonical_id`` recognises) may be an ordinary word.

        No network. Links, uuids and forms with a prefix (``loc:<id>``, ``place:<id>``) and
        digits are no words.
        """


@runtime_checkable
class RowIdentityPlugin(Protocol):
    """Optional: the search row ids of the item a lookup just resolved, when they differ.

    The lookup's label does not always carry the id the plugin's search rows use (Kept: a place
    resolved by its short code has the row id ``place:<uuid>``). A plugin without this part has
    rows that are matched by id or address alone.
    """

    def row_ids(self, label: LabelData) -> set[str]:
        """The ids of the search rows that are the item ``label`` was built for; may be empty."""


@runtime_checkable
class StoredRefPlugin(Protocol):
    """Optional: one reference for one item, whichever form it was added by.

    An inbox line is merged by its reference. Kept names a place ``place:<uuid>`` in a search row
    and by its short code on a scan, a thing by a ``/t/<uuid>`` link or its code: without one
    reference the same item becomes two lines.
    """

    def stored_ref(self, identifier: str, label: LabelData) -> str:
        """The reference to store for ``identifier`` once it resolved to ``label``."""
