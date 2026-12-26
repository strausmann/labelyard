# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept: things, places and boxes of a home inventory, read-only (1.9.0 P4, #173, ADR 0081).

The plugin reads Kept's HTTP API with a personal token of scope ``read`` and sends nothing but
GET requests: it never marks a label printed, never writes a note and never moves anything
(milestone decision D2). Three kinds are printable: a *place* (a room, a shelf), a *container*
(a thing that holds things, a box) and a *thing*; Kept answers a container as a thing with
``isContainer: true``.

Routes read (Kept's API, ``/api/v1``):

- ``GET /search?q=<text>[&kind=things|places&limit=&cursor=]``: the things and places matching a
  text, an exact short code first. A place row carries no short code, so a place is confirmed
  from its own page.
- ``GET /things?sort=updated&dir=desc&limit=&cursor=``: the newest things, for a blank query.
- ``GET /things/{id}`` and ``GET /places/{id}``: the page of one thing or place.

Nothing about a person is read: a thing page also carries who owns or has borrowed it, a place
page who uploaded a photo, and none of those fields is looked at (no person facts, no switch).
A picture is the thumbnail address of the thing or place; Kept answers it as ``/f/<token>`` under
its own address (local storage) or as a signed address on an object store, which is on another
host and so gives no picture (ADR 0078).

Identifiers (:mod:`.codes`): a short code in any spelling, an ``/l/<code>`` label link, a thing
id or ``/t/<id>`` link, a place as ``place:<id>`` or ``/p/<id>``. The hit ids are the short code
where there is one, so a scanned label and a search hit name the item the same way.
"""

from __future__ import annotations

import asyncio
import re
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import quote

from app.images.source import ImageSource, ImageTarget, UpstreamImage, make_base_key
from app.integrations.base import SearchHits
from app.integrations.details import RawField, build_fields
from app.integrations.kept.codes import (
    KeptRef,
    canonical_form,
    parse_reference,
    printed_code,
)
from app.integrations.kept.label import (
    build_item_label,
    label_defaults_for,
)
from app.integrations.kept.lines import PATH_MAX, Kind, join_path
from app.integrations.live_config import StoreBoundPlugin, read_json_bounded
from app.schemas.label_data import LabelData, LabelDefaults
from app.schemas.lookup import Fact, ItemDetails, LookupHit
from app.services.errors import AppLookupNotFoundError

_UUID: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_SHORT_CODE: Final = re.compile(r"[0-9A-HJKMNP-TV-Z]{6}")

#: Characters of each text taken from Kept (a name, a tag, a path step). A hostile Kept can
#: answer fields of megabytes; the label and the list carry shorter texts anyway.
TEXT_MAX: Final = 200
#: Tags shown on one item.
TAGS_MAX: Final = 12
#: Places a text search lists (they come first), and places checked for a short code.
PLACE_CAP: Final = 10
#: Rows one request to Kept asks for (Kept's own page limit is 200).
PAGE_SIZE: Final = 200
#: Pages one search reads, and so the most things (``PAGE_SIZE`` x ``MAX_PAGES``) it looks at.
MAX_PAGES: Final = 6
MAX_THINGS: Final = 1000
#: Short codes remembered between requests (code to kind and id). A code is permanent and never
#: reissued by Kept, so an entry stays right until the item is deleted.
MEMO_MAX: Final = 1024
#: The longest text sent to Kept as a search.
QUERY_MAX: Final = 200


class KeptNotFoundError(AppLookupNotFoundError):
    """Raised when Kept has no thing or place for the identifier."""


@dataclass(frozen=True)
class _Item:
    """One thing or place as its page answered it."""

    kind: str  # place | container | thing
    id: str
    code: str | None
    page: Mapping[str, Any]
    base: str

    @property
    def title(self) -> str:
        return _text(self.page.get("name")) or "Unnamed"


def _label_kind(kind: str) -> Kind:
    return "place" if kind == "place" else "container" if kind == "container" else "thing"


def _obj(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: object, limit: int = TEXT_MAX) -> str | None:
    """Trimmed text cut to ``limit`` characters; ``None`` when it is not text or empty."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text[:limit] if text else None


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _uuid(value: object) -> str | None:
    return value.lower() if isinstance(value, str) and _UUID.fullmatch(value) else None


def _code(value: object) -> str | None:
    return value if isinstance(value, str) and _SHORT_CODE.fullmatch(value) else None


def _path_names(
    steps: object, *, own_id: str | None = None, drop_unplaced: bool = False
) -> list[str]:
    """The names of the path steps; the item's own step is left out.

    With ``drop_unplaced`` a step Kept marks ``isUnplaced`` goes too (the location's Unplaced
    area, whatever its name is called): an item outside any place has no path line. The
    webhook gets no flag and drops the literal step instead (``place_path_of``).
    """
    if not isinstance(steps, list):
        return []
    return [
        name
        for step in steps[:PATH_MAX]
        if (step_obj := _obj(step)).get("id") != own_id
        if not (drop_unplaced and step_obj.get("isUnplaced") is True)
        if (name := _text(step_obj.get("name")))
    ]


def _path(steps: object, *, own_id: str | None = None) -> str | None:
    """The names of the path steps joined for reading; the item's own step is left out."""
    return join_path(_path_names(steps, own_id=own_id)) or None


def _tags(tags: object) -> str | None:
    if not isinstance(tags, list):
        return None
    names = [n for t in tags[:TAGS_MAX] if (n := _text(_obj(t).get("name")))]
    return ", ".join(names) or None


def _image_path(url: object, base: str) -> str | None:
    """A thumbnail address as a path below ``base``, or ``None``.

    Local storage answers ``/f/<token>``; an address under the configured base is cut to its
    path. An address on another host (an object store) or a scheme-relative one gives none.
    """
    if not isinstance(url, str) or not url or url != url.strip():
        return None
    if url.startswith("/") and not url.startswith("//"):
        return url
    if url.startswith(f"{base}/"):
        return url[len(base) :]
    return None


def _cover_thumb(place: Mapping[str, Any]) -> object:
    """A place's picture: its cover photo's thumbnail, else its template's."""
    cover = place.get("coverId")
    attachments = place.get("attachments")
    for attachment in attachments if isinstance(attachments, list) else ():
        if cover is not None and _obj(attachment).get("id") == cover:
            thumb = _obj(_obj(attachment).get("file")).get("thumbUrl")
            if thumb:
                return thumb
    return _obj(place.get("templatePicture")).get("thumbUrl")


def _link(base: str, kind: str, item_id: str, code: str | None) -> str:
    """The item's page under ``base``: ``/l/<code>``, else ``/t/<id>`` or ``/p/<id>``."""
    return f"{base}/l/{code}" if code else f"{base}/{'p' if kind == 'place' else 't'}/{item_id}"


class KeptPlugin(StoreBoundPlugin):
    """Kept integration plugin (read-only)."""

    name = "kept"
    display_name = "Kept"

    secret_suffix = "token"

    #: Kept exposes no person (no owner, borrower or lender), so there is nothing to switch.
    person_fact_keys: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self._init_live()
        #: code -> (kind, id), least recently used first; see :meth:`_remember`.
        self._codes: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self._memo_scope: tuple[str, str] | None = None

    def _refresh(self) -> None:
        """Take the settings; the memo of codes belongs to one address and one token."""
        super()._refresh()
        scope = (self._base_url, self._api_key)
        if scope != self._memo_scope:
            self._memo_scope = scope
            self._codes.clear()

    def _remember(self, code: str, kind: str, item_id: str, scope: tuple[str, str] | None) -> None:
        """Remember ``code``, only while the address and token are still those ``scope`` names.

        A request that spans a settings change read the old Kept (or read with the old token):
        what it learned belongs to that scope and must not enter the new one.
        """
        if scope != self._memo_scope:
            return
        self._codes[code] = (kind, item_id)
        self._codes.move_to_end(code)
        while len(self._codes) > MEMO_MAX:
            self._codes.popitem(last=False)

    @staticmethod
    def _headers(key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}", "Accept": "application/json"}

    # -- identifiers --------------------------------------------------------------------

    def canonical_id(self, identifier: str) -> str | None:
        """The form a hit's ``id`` takes (no network): code, thing id or ``place:<id>``.

        Two properties callers rely on. Any six characters of the code alphabet are recognised,
        a word such as ``garage`` included (Kept's own scanner does the same): only a lookup says
        whether an item has the code. And a ``/t/<uuid>`` link canonicalises to the uuid, while
        the search hit of that thing carries its short code, so the two ids differ.
        """
        ref = parse_reference(identifier)
        return canonical_form(ref) if ref is not None else None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    def stored_ref(self, identifier: str, label: LabelData) -> str:
        """The folded short code of the item when its label or the identifier has one.

        Else the canonical form of the identifier (a thing without a code yet keeps its uuid).
        """
        if label.kept is not None:
            return label.kept.code
        for text in (label.qr_payload or "", identifier):
            ref = parse_reference(text)
            if ref is not None and ref.kind == "code":
                return ref.value
        ref = parse_reference(identifier)
        return canonical_form(ref) if ref is not None else identifier

    def row_ids(self, label: LabelData) -> set[str]:
        """``{place:<uuid>}`` for a place resolved by its code (its search row carries no code).

        A thing's or container's row id is its code already. Read from the code memo the lookup
        just filled; an entry evicted since gives an empty set (the row then stays).
        """
        facts = label.kept
        known = self._codes.get(facts.code) if facts is not None else None
        return {f"place:{known[1]}"} if known is not None and known[0] == "place" else set()

    def could_be_a_word(self, identifier: str) -> bool:
        """A typed short code (``7KQ4MZ``, ``7kq-4mz``) may be a word (``garage``, ``hot-dog``).

        Links, thing and place ids are no words: they carry a ``/`` or a uuid.
        """
        ref = parse_reference(identifier)
        return ref is not None and ref.kind == "code" and "/" not in identifier

    # -- reading Kept -------------------------------------------------------------------

    async def _read(self, path: str, *, page: bool = False) -> tuple[Mapping[str, Any], str]:
        """One GET of Kept as an object, with the base address the request used.

        With ``page`` a 404 means the thing or place does not exist. Every other failure
        (401, 403, 429, 5xx) surfaces as ``httpx.HTTPStatusError``: the lookup service maps it to
        a fixed text, so neither Kept's answer nor the token can reach a response.
        """
        self._require_configured()
        response, base = await self._get(path, self._headers)
        if page and response.status_code == 404:
            raise KeptNotFoundError("Kept has no such item")
        response.raise_for_status()
        payload = await read_json_bounded(response)
        if not isinstance(payload, dict):
            raise ValueError("Kept answered with something other than an object")
        return payload, base

    async def _thing(self, thing_id: str) -> _Item:
        page, base = await self._read(f"/api/v1/things/{thing_id}", page=True)
        kind = "container" if page.get("isContainer") is True else "thing"
        return _Item(kind, thing_id, _code(page.get("shortCode")), page, base)

    async def _place(self, place_id: str) -> _Item:
        page, base = await self._read(f"/api/v1/places/{place_id}", page=True)
        return _Item("place", place_id, _code(page.get("shortCode")), page, base)

    async def _by_code(self, code: str) -> _Item:
        """The thing or place whose short ID is ``code``.

        A code seen before is read from its page directly (one read). Otherwise Kept's search
        ranks an exact code first, but also finds legacy codes, names and notes, so only a row
        whose ``shortCode`` is the code counts, and for a place only the first place row is
        confirmed from its own page (a place row carries no short code).
        """
        scope = self._memo_scope
        if (known := self._codes.get(code)) is not None:
            self._codes.move_to_end(code)  # least recently used goes first
            try:
                item = (
                    await self._thing(known[1])
                    if known[0] == "thing"
                    else await self._place(known[1])
                )
                if item.code == code:
                    return item
            except KeptNotFoundError:
                pass
            self._codes.pop(code, None)  # gone, or the code moved to another item: ask the search
        found, _base = await self._read(f"/api/v1/search?q={code}")
        for row in _obj(found.get("things")).get("items") or ():
            thing_id = _uuid(_obj(row).get("id"))
            if thing_id and _obj(row).get("shortCode") == code:
                self._remember(code, "thing", thing_id, scope)
                return await self._thing(thing_id)
        places = found.get("places")
        first = _uuid(_obj(places[0]).get("id")) if isinstance(places, list) and places else None
        if first:
            item = await self._place(first)
            if item.code == code:
                self._remember(code, "place", first, scope)
                return item
        raise KeptNotFoundError("Kept has no item with this short ID")

    async def _item(self, identifier: str) -> _Item:
        self._require_configured()
        ref: KeptRef | None = parse_reference(identifier)
        if ref is None:
            raise KeptNotFoundError("Not a Kept identifier")
        if ref.kind == "thing":
            return await self._thing(ref.value)
        if ref.kind == "place":
            return await self._place(ref.value)
        return await self._by_code(ref.value)

    # -- lookup -------------------------------------------------------------------------

    async def lookup(self, identifier: str) -> LabelData:
        """The label of the item: three lines, the item's ``/l/<code>`` address and its defaults.

        Line 1 is the name, line 2 brand and model (a place or thing: its path), line 3
        ``Kept <code>``; :func:`line_map` names the label field of each. The QR address is
        built under the configured address here; the lookup route and the print paths move it
        onto the web address (ADR 0033), and without a web address there is no code to print.
        """
        item = await self._item(identifier)
        page = item.page
        kind = _label_kind(item.kind)
        steps = _path_names(page.get("path"), own_id=item.id, drop_unplaced=True)
        brand = _text(_obj(page.get("brand")).get("name")) if kind != "place" else None
        model = _text(page.get("model")) if kind != "place" else None
        raw, lines = build_item_label(
            kind,
            name=item.title,
            brand=brand,
            model=model,
            place_path=steps,
            code=item.code,
            qr_payload=_link(item.base, item.kind, item.id, item.code),
            store=self._store,
        )
        # item_name and label_defaults are dump-excluded: set them explicitly, they are not in
        # the raw dump.
        return LabelData(
            source_app="kept",
            item_name=item.title,
            label_defaults=self._label_defaults(kind, lines, has_facts=raw.kept is not None),
            **raw.model_dump(),
        )

    def _label_defaults(
        self, kind: Kind, lines: tuple[str, str, str], *, has_facts: bool
    ) -> LabelDefaults:
        """The print format of ``kind`` from the settings (:func:`label_defaults_for`)."""
        return label_defaults_for(self._store, kind, lines, has_facts=has_facts)

    # -- details ------------------------------------------------------------------------

    async def details(self, identifier: str) -> ItemDetails:
        """What tells the item apart: brand and model, where it is, tags, state, contents."""
        item = await self._item(identifier)
        page = item.page
        rows = [
            RawField(
                "short_code", "Short ID", printed_code(item.code) if item.code else None, "text"
            )
        ]
        if item.kind == "place":
            counts = _obj(page.get("counts"))
            rows += [
                RawField("place_kind", "Kind", _text(page.get("kindKey")), "text"),
                RawField("place_path", "Where", _path(page.get("path"), own_id=item.id), "text"),
                *_count_rows(
                    ("things_count", "Things", counts.get("things")),
                    ("places_count", "Places", counts.get("places")),
                ),
            ]
            thumb = _cover_thumb(page)
        else:
            brand = _obj(page.get("brand")).get("name")
            rows += [
                RawField("brand", "Brand", _text(brand), "text"),
                RawField("model", "Model", _text(page.get("model")), "text"),
                RawField("place_path", "Where", _path(page.get("path"), own_id=item.id), "text"),
                RawField("tags", "Tags", _tags(page.get("tags")), "text"),
                RawField("lifecycle", "State", _text(page.get("lifecycle")), "badge"),
            ]
            if item.kind == "container":
                rows += _count_rows(("contents_count", "Contents", page.get("contentsCount")))
            thumb = page.get("thumbUrl")
        facts, restricted = build_fields(rows, show_person=False)
        return ItemDetails(
            title=item.title,
            kind=item.kind,
            fields=facts,
            image=_image_path(thumb, item.base) is not None,
            restricted=restricted,
        )

    # -- image --------------------------------------------------------------------------

    async def image(self, identifier: str) -> ImageSource | None:
        """The thumbnail of the item as a path below the configured address, if it has one."""
        item = await self._item(identifier)
        thumb = _cover_thumb(item.page) if item.kind == "place" else item.page.get("thumbUrl")
        path = _image_path(thumb, item.base)
        return UpstreamImage(path) if path else None

    def image_target(self) -> ImageTarget | None:
        """Where and how the image service fetches: the configured address and the read token.

        The cache key follows the address and a credential id of the token, so a changed address
        or token starts a fresh cache namespace and the token itself is never part of it.
        """
        if not self.is_configured():
            return None
        base, token = self._base_url, self._api_key
        # The id the settings store keeps beside the sealed token (a new random one on every save):
        # nothing here is computed from the token, and it is never written to the cache itself.
        if self._store is None:
            return None
        identity = f"integrations.kept.token#{self._store.credential_id('integrations.kept.token')}"
        return ImageTarget(
            base_url=base,
            base_key=make_base_key(base, identity),
            auth_headers=lambda: {"Authorization": f"Bearer {token}"},
        )

    # -- search -------------------------------------------------------------------------

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        """Places, then things, matching ``query``; a blank query lists the newest things.

        Kept pages by cursor and gives no total, so the plugin reads pages until it holds one
        thing more than the requested slice ends with: the total is then one more than the slice
        reaches and the list can offer "show more". It reads at most :data:`MAX_THINGS` things
        and says so (``truncated``) when Kept has more.
        """
        return await self.search_until(query, offset=offset, limit=limit, deadline=None)

    async def search_until(
        self, query: str, *, offset: int, limit: int, deadline: float | None
    ) -> SearchHits:
        """:meth:`search` that stops at ``deadline`` (a ``loop.time()``) with what it has read.

        The answer then carries ``partial`` and ``more``: pages are missing, so the total is a
        lower bound. A page is taken whole or not at all.
        """
        self._require_configured()
        text = query.strip()[:QUERY_MAX]
        base = self._base_url
        scope = self._memo_scope  # what the hits below were read with
        places: list[LookupHit] = []
        things: list[LookupHit] = []
        more = partial = False
        cm = asyncio.timeout_at(deadline)
        try:
            async with cm:
                if text:
                    places.extend(await self._place_hits(text, base))
                wanted = max(0, offset + limit - len(places))
                more = await self._thing_hits(text, wanted + 1, base, scope, things)
        except TimeoutError:
            if not cm.expired():
                raise  # a timeout of the upstream call itself, not this deadline
            partial = more = True
        hits = (*places, *things)
        # Nothing beyond the cap was looked at when Kept still had more after it.
        truncated = more and not partial and len(things) >= MAX_THINGS
        return SearchHits(
            hits=tuple(hits[offset : offset + limit]),
            total=len(hits),
            truncated=truncated,
            more=more,
            partial=partial,
        )

    async def _place_hits(self, text: str, base: str) -> list[LookupHit]:
        found, _ = await self._read(
            f"/api/v1/search?q={quote(text, safe='')}&kind=places&limit={PLACE_CAP}"
        )
        rows = found.get("places")
        hits: list[LookupHit] = []
        for row in (rows if isinstance(rows, list) else [])[:PLACE_CAP]:
            if (place_id := _uuid(_obj(row).get("id"))) is None:
                continue
            where = _path(_obj(row).get("path"), own_id=place_id)
            facts = [
                Fact(
                    key="place_kind",
                    label="Kind",
                    value=_text(_obj(row).get("kindKey")),
                    kind="text",
                )
            ]
            facts += (
                [Fact(key="place_path", label="Where", value=where, kind="text")] if where else []
            )
            hits.append(
                LookupHit(
                    id=f"place:{place_id}",
                    name=_text(_obj(row).get("name")) or "Unnamed",
                    url=_link(base, "place", place_id, None),
                    location=where,
                    kind="place",
                    facts=[f for f in facts if f.value],
                    image=_image_path(_obj(row).get("thumbUrl"), base) is not None,
                )
            )
        return hits

    async def _thing_hits(
        self,
        text: str,
        target: int,
        base: str,
        scope: tuple[str, str] | None,
        hits: list[LookupHit],
    ) -> bool:
        """Append up to ``target`` thing hits (at most :data:`MAX_THINGS`) to ``hits``.

        Answers whether Kept has more. ``hits`` is the caller's list so that a deadline which
        cancels this method still leaves the pages read so far.
        """
        target = min(target, MAX_THINGS)
        cursor: str | None = None
        for _page in range(MAX_PAGES):
            if len(hits) >= target:
                break
            size = min(PAGE_SIZE, target - len(hits))
            if text:
                path = f"/api/v1/search?q={quote(text, safe='')}&kind=things&limit={size}"
            else:
                path = f"/api/v1/things?sort=updated&dir=desc&limit={size}"
            if cursor:
                path += f"&cursor={quote(cursor, safe='')}"
            found, _ = await self._read(path)
            body = _obj(found.get("things")) if text else found
            rows = body.get("items")
            for row in rows if isinstance(rows, list) else []:
                if (hit := _thing_hit(row, base)) is None:
                    continue
                hits.append(hit)
                if _SHORT_CODE.fullmatch(hit.id) and (thing_id := _uuid(_obj(row).get("id"))):
                    self._remember(hit.id, "thing", thing_id, scope)
            next_cursor = body.get("next_cursor")
            cursor = next_cursor if isinstance(next_cursor, str) and next_cursor else None
            if cursor is None or not rows:
                break
        more = cursor is not None or len(hits) > target
        del hits[target:]
        return more


def _count_rows(*rows: tuple[str, str, object]) -> list[RawField]:
    return [
        RawField(key, label, str(n), "quantity")
        for key, label, value in rows
        if (n := _count(value)) is not None
    ]


def _thing_hit(row: object, base: str) -> LookupHit | None:
    data = _obj(row)
    if (thing_id := _uuid(data.get("id"))) is None:
        return None
    code = _code(data.get("shortCode"))
    kind = "container" if data.get("isContainer") is True else "thing"
    where = _path(data.get("path"))
    facts = [
        Fact(key="place_path", label="Where", value=where, kind="text"),
        Fact(key="tags", label="Tags", value=_tags(data.get("tags")), kind="text"),
        Fact(key="lifecycle", label="State", value=_text(data.get("lifecycle")), kind="badge"),
    ]
    return LookupHit(
        id=code or thing_id,
        name=_text(data.get("name")) or "Unnamed",
        url=_link(base, kind, thing_id, code),
        location=where,
        kind=kind,
        facts=[f for f in facts if f.value],
        image=_image_path(data.get("thumbUrl"), base) is not None,
    )
