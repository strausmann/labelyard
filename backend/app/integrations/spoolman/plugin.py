# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spoolman REST API client — filament-spool lookup by id, listing and search.

Spoolman needs no authentication by default; behind a proxy that asks for one, the credentials
of ``integrations.spoolman.auth_mode`` go with every request (:mod:`.auth`). The label title
is composed from the spool's filament vendor + name; primary_id is prefixed with '#' to read
like an entity id on the printed label.

The listing (#242, #383) is newest first. A blank query uses Spoolman's own paging; a query is
matched here over the spools Spoolman lists (at most :data:`SCAN_MAX`), because Spoolman's
filters match one field each and cannot combine "Bambu" in the vendor with "red" in the name.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final

import httpx

from app.images.encode import SIZES
from app.images.source import Generated, ImageSource
from app.integrations.base import SearchHits
from app.integrations.details import RawField, build_fields
from app.integrations.live_config import StoreBoundPlugin, read_json_bounded
from app.integrations.spoolman.auth import spoolman_auth_from_store
from app.integrations.spoolman.swatch import (
    DEFAULT_SWATCH_KEYS,
    SwatchKeys,
    build_swatch,
    color_hexes,
    swatch_png,
)
from app.schemas.label_data import LabelData
from app.schemas.lookup import Fact, ItemDetails, LookupHit
from app.schemas.spool_swatch import SpoolSwatch
from app.services.errors import AppLookupNotFoundError
from app.settings_store.registry import (
    SPOOLMAN_LABEL_KEY_SETTINGS,
    SPOOLMAN_LABEL_TITLE_SOURCE_KEY,
)

# Spool ids are integers. Anything else (dot-segments included) would change the request path.
_SPOOL_ID = re.compile(r"[0-9]{1,20}")

#: Spools one listing request asks for while a query is matched (~1 KiB each, far below the
#: response limit of ``read_json_bounded``).
SCAN_PAGE = 250
#: Most spools a query is matched over; a larger collection is matched over its newest ones.
SCAN_MAX = 2000
#: How long one scan serves later searches (and "show more") before Spoolman is read again.
SCAN_TTL_S = 30.0
#: How long one scan may read before it answers with the pages it has. Below
#: ``LOOKUP_DEADLINE_S`` (15 s), so a slow Spoolman with a big collection still gets an answer.
SCAN_BUDGET_S = 10.0
#: Most requests one search sends to Spoolman (a scan, or a blank listing's page): a proxy that
#: clamps pages to a few rows must not turn one keystroke into thousands of reads.
MAX_READS = 2 * SCAN_MAX // SCAN_PAGE

#: Characters of each text field (vendor, filament, material, location, lot) a query is matched
#: against. A hostile Spoolman can answer fields of megabytes; folding them again for every word of
#: every search held the event loop for over a second (audit 1.8.0 run 1, R1-4). Real names are
#: far shorter; what lies beyond the cap is not searched.
SEARCH_FIELD_CHARS = 512

#: Characters of each text fact of a hit (vendor, material); a hit is read at a glance.
TEXT_MAX: Final = 200
#: Unicode categories dropped from a fact's text: control, format (bidi overrides), line/paragraph.
_HIDDEN = frozenset({"Cc", "Cf", "Zl", "Zp"})

#: The clock of the scan cache (seam for tests).
_clock = time.monotonic


class _ConfigChangedError(Exception):
    """The Spoolman address changed while a scan was reading its pages."""


@dataclass
class _Scan:
    """The newest spools of one Spoolman address, read at one moment."""

    base_url: str
    taken_at: float
    spools: tuple[tuple[Mapping[str, Any], int], ...]
    #: Spoolman has more spools than were read (the cap stopped the scan).
    truncated: bool
    #: The folded search text of each spool, in the order of ``spools``; built by the first search
    #: that looks at the text, and kept as long as the scan is (audit 1.8.0 run 2, R2-4).
    texts: tuple[str, ...] | None = None


#: ``41-50``, ``#41-#50``, ``41..50`` or with an en dash, standing alone: the spools with these ids.
#: Not inside a word, so a lot number such as ``LOT-2024-11`` stays text.
_RANGE = re.compile(r"(?<!\S)#?([0-9]{1,20})\s*(?:-|\N{EN DASH}|\.\.)\s*#?([0-9]{1,20})(?!\S)")
_HASH_ID = re.compile(r"#([0-9]{1,20})")


@dataclass(frozen=True)
class _Term:
    """One word of a query. A spool matches a query when it matches every term."""

    text: str = ""
    #: The id a number names: matched whole against the spool id (and, without ``#``, as text).
    spool_id: int | None = None
    id_only: bool = False
    low: int | None = None
    high: int | None = None

    def matches(self, spool_id: int, texts: str) -> bool:
        if self.low is not None and self.high is not None:
            return self.low <= spool_id <= self.high
        if self.spool_id == spool_id:
            return True
        return not self.id_only and self.text in texts


def _terms(query: str) -> list[_Term]:
    """The words of ``query``: id ranges, ``#id``, numbers and text, lower-cased."""
    terms: list[_Term] = []

    def take_range(match: re.Match[str]) -> str:
        first, last = int(match[1]), int(match[2])
        terms.append(_Term(low=min(first, last), high=max(first, last)))
        return " "

    rest = _RANGE.sub(take_range, unicodedata.normalize("NFC", query))
    for word in _fold(rest).split():
        if hashed := _HASH_ID.fullmatch(word):
            terms.append(_Term(spool_id=int(hashed[1]), id_only=True))
        elif _SPOOL_ID.fullmatch(word):
            terms.append(_Term(text=word, spool_id=int(word)))
        else:
            terms.append(_Term(text=word))
    return terms


def _fold(text: str) -> str:
    """Case-folded and composed (NFC), so ``u`` + a combining diaeresis equals ``ü``.

    Composed again after the fold: the case folding of some letters is not composed.
    """
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def _obj(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _spool_id(spool: Mapping[str, Any]) -> int | None:
    value = spool.get("id")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _texts(spool: Mapping[str, Any]) -> str:
    """Where a query word is looked for: vendor, filament, material, location and lot.

    Only what the item lookup answers too: a free-text field it does not show (the comment)
    would let a read key probe it by searching.
    """
    filament = _obj(spool.get("filament"))
    values = (
        _obj(filament.get("vendor")).get("name"),
        filament.get("name"),
        filament.get("material"),
        spool.get("location"),
        spool.get("lot_nr"),
    )
    # Each field is cut before it is joined and folded, so the work is bounded whatever Spoolman
    # sends (:data:`SEARCH_FIELD_CHARS`).
    return _fold("\n".join(v[:SEARCH_FIELD_CHARS] for v in values if isinstance(v, str)))


def _title(spool: Mapping[str, Any]) -> str:
    """The label title: the filament's vendor and name."""
    filament = _obj(spool.get("filament"))
    vendor_name = str(_obj(filament.get("vendor")).get("name") or "Unknown")
    return f"{vendor_name} {filament.get('name') or 'Unknown'}"


def _grams(remaining: object) -> int | None:
    """Grams left, rounded half up (``round`` would show 850 for 850.5, wrong for a weight)."""
    if isinstance(remaining, bool) or not isinstance(remaining, (int, float)):
        return None
    if not math.isfinite(remaining):
        return None
    return math.floor(float(remaining) + 0.5)


def _hit_text(value: object, limit: int = TEXT_MAX) -> str | None:
    """Text from Spoolman: hidden characters dropped, trimmed, cut to ``limit``; else ``None``."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(ch for ch in value if unicodedata.category(ch) not in _HIDDEN).strip()
    return cleaned[:limit] if cleaned else None


def _facts(spool: Mapping[str, Any], codes: tuple[str, ...]) -> list[Fact]:
    """What tells two spools apart at a glance; a fact Spoolman has no value for is left out."""
    filament = _obj(spool.get("filament"))
    grams = _grams(spool.get("remaining_weight"))
    facts = (
        Fact(
            key="material", label="Material", value=_hit_text(filament.get("material")), kind="text"
        ),
        Fact(
            key="colour",
            label="Colour",
            value=", ".join(f"#{c}" for c in codes) or None,
            kind="text",
        ),
        Fact(
            key="vendor",
            label="Vendor",
            value=_hit_text(_obj(filament.get("vendor")).get("name")),
            kind="text",
        ),
        Fact(
            key="remaining",
            label="Remaining",
            value=f"{grams} g" if grams is not None else None,
            kind="quantity",
        ),
    )
    return [f for f in facts if f.value]


def _hit(spool: Mapping[str, Any], spool_id: int, base: str) -> LookupHit:
    filament = _obj(spool.get("filament"))
    material, location = filament.get("material"), spool.get("location")
    codes = color_hexes(filament)
    return LookupHit(
        id=str(spool_id),
        name=_title(spool),
        # The internal deep link, like the item lookup's; the route rebases it onto ``web_url``.
        url=f"{base}/spool/show/{spool_id}",
        detail=material if isinstance(material, str) and material.strip() else None,
        location=location if isinstance(location, str) and location.strip() else None,
        remaining_g=_grams(spool.get("remaining_weight")),
        colors=list(codes),
        kind="spool",
        facts=_facts(spool, codes),
        # The picture is a swatch the hub draws from the colour: no colour, no picture.
        image=bool(codes),
    )


class SpoolmanNotFoundError(AppLookupNotFoundError):
    """Raised when no Spoolman spool matches the given id."""


class SpoolmanPlugin(StoreBoundPlugin):
    """Spoolman integration plugin.

    Implements the IntegrationPlugin protocol — exposes `name`,
    `display_name`, and an async `lookup` resolving spool-id → LabelData.
    Configuration (base URL, timeout and the optional credentials) is read from settings.
    """

    name = "spoolman"
    display_name = "Spoolman"

    secret_suffix = None

    #: Spoolman names no person: a spool has no owner or borrower, and the free-text comment
    #: (which could) is never read into the details.
    person_fact_keys: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self._init_live()
        #: The auth headers of the settings at the last refresh; sent with every request.
        self._auth_headers: dict[str, str] = {}
        self._scan: _Scan | None = None
        # One scan at a time: searches arriving together wait for it and then share it.
        self._scan_lock = asyncio.Lock()
        self._fold_lock = asyncio.Lock()

    def _refresh(self) -> None:
        super()._refresh()
        if self._store is not None:
            self._auth_headers = spoolman_auth_from_store(self._store)

    async def _get(
        self, path: str, headers: Callable[[str], dict[str, str]]
    ) -> tuple[httpx.Response, str]:
        """Every Spoolman request goes through here, so none can go out without the credentials.

        The call's own headers (``Accept``, ``Accept-Encoding``) win over the credentials.
        """
        auth = self._auth_headers

        def merged(key: str) -> dict[str, str]:
            own = headers(key)
            taken = {name.lower() for name in own}
            return {**{n: v for n, v in auth.items() if n.lower() not in taken}, **own}

        return await super()._get(path, merged)

    def canonical_id(self, identifier: str) -> str | None:
        """The form a hit's ``id`` takes (no network): the spool id as plain digits.

        ``#12`` (as printed on the label) and ``12`` both name spool 12.
        """
        text = identifier.strip().removeprefix("#")
        return str(int(text)) if _SPOOL_ID.fullmatch(text) else None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    async def _read_spool(self, spool_id: str) -> tuple[dict[str, Any], str]:
        """The spool's payload and the base address the request used; not found raises."""
        self._require_configured()
        if not _SPOOL_ID.fullmatch(spool_id):
            raise SpoolmanNotFoundError(f"Spool {spool_id!r} not found")
        response, base = await self._get(
            f"/api/v1/spool/{spool_id}",
            lambda _key: {"Accept": "application/json"},
        )

        if response.status_code == 404:
            raise SpoolmanNotFoundError(f"Spool {spool_id!r} not found")
        # 401/403/5xx surface as httpx.HTTPStatusError — callers (AppLookupService)
        # decide whether to treat them as configuration errors vs transient failures.
        response.raise_for_status()

        payload = await read_json_bounded(response)
        if not isinstance(payload, dict):
            raise ValueError(f"Spoolman response for {spool_id!r} is not an object")
        return payload, base

    async def lookup(self, spool_id: str) -> LabelData:
        """Return LabelData for `spool_id`, or raise SpoolmanNotFoundError."""
        payload, base = await self._read_spool(spool_id)
        return self._payload_to_label(payload, spool_id, base)

    async def image(self, spool_id: str) -> ImageSource | None:
        """The spool's picture: a swatch the hub draws from the filament's (first) colour.

        There is nothing to fetch (no ``image_target``), so the image service serves it as
        drawn. A spool whose filament has no usable colour has no picture.
        """
        payload, _base = await self._read_spool(spool_id)
        filament = payload.get("filament")
        codes = color_hexes(filament) if isinstance(filament, Mapping) else ()
        if not codes:
            return None
        return Generated(
            swatch_png(codes[0], SIZES["thumb"]), detail_png=swatch_png(codes[0], SIZES["detail"])
        )

    async def details(self, spool_id: str) -> ItemDetails:
        """The fixed fields of a spool (spec 6.1); never the comment or the extra fields."""
        payload, _base = await self._read_spool(spool_id)
        facts, restricted = build_fields(self._spool_rows(payload), show_person=False)
        return ItemDetails(
            title=_title(payload),
            kind="spool",
            fields=facts,
            image=bool(color_hexes(_obj(payload.get("filament")))),
            restricted=restricted,
        )

    @staticmethod
    def _spool_rows(spool: Mapping[str, Any]) -> list[RawField]:
        filament = _obj(spool.get("filament"))
        grams = _grams(spool.get("remaining_weight"))
        colour = ", ".join(f"#{c}" for c in color_hexes(filament))
        return [
            RawField(
                "vendor", "Vendor", _hit_text(_obj(filament.get("vendor")).get("name")), "text"
            ),
            RawField("filament", "Filament", _hit_text(filament.get("name")), "text"),
            RawField("material", "Material", _hit_text(filament.get("material")), "text"),
            RawField("colour", "Colour", colour or None, "text"),
            RawField("remaining", "Remaining", None if grams is None else f"{grams} g", "quantity"),
            RawField("location", "Location", _hit_text(spool.get("location")), "text"),
            RawField("lot_number", "Lot number", _hit_text(spool.get("lot_nr")), "text"),
        ]

    def _payload_to_label(
        self, payload: dict[str, Any], spool_id: str, base: str | None = None
    ) -> LabelData:
        spoolman_id = payload.get("id")
        if spoolman_id is None:
            raise ValueError(f"Spoolman response for {spool_id!r} is missing required field 'id'")
        secondary_parts: list[str] = []
        remaining = payload.get("remaining_weight")
        if remaining is not None:
            # Round half up — Python's round() and f"{x:.0f}" use banker's rounding,
            # which would display 850 for 850.5. Wrong for a weight label.
            grams = math.floor(float(remaining) + 0.5)
            secondary_parts.append(f"{grams}g remaining")

        return LabelData(
            title=_title(payload),
            primary_id=f"#{spoolman_id}",
            qr_payload=f"{base if base is not None else self._base_url}/spool/show/{spoolman_id}",
            source_app="spoolman",
            secondary=tuple(secondary_parts),
            swatch=self._swatch(payload),
        )

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        """Spools matching ``query``, newest first; a blank query lists them all.

        Every word must match: a number the spool id or a text, ``#12`` the id only, ``41-50``
        an id range, any other word a part of the vendor, filament name, material, location,
        lot number. Spools whose id is named come first. Archived spools are left
        out (Spoolman's default).
        """
        self._require_configured()
        terms = _terms(query)
        if not terms:
            # The links use the address the page was read from, not the one in force by now.
            spools, total, more, base = await self._listed(offset=offset, limit=limit)
            hits = tuple(_hit(s, i, base) for s in spools if (i := _spool_id(s)) is not None)
            if total is None:
                # No total: "show more" is offered while the end was not seen.
                total = offset + len(spools) + (1 if more else 0)
            return SearchHits(hits=hits, total=total)

        scan = await self._scanned()
        # A spool's text is folded once per scan, not once per search or per word, and only when a
        # word looks at it (an id range or ``#id`` does not).
        reads_text = any(t.low is None and not t.id_only for t in terms)
        folded = await self._folded(scan) if reads_text else None
        matched = []
        for index, (spool, spool_id) in enumerate(scan.spools):
            texts = folded[index] if folded is not None else ""
            if all(term.matches(spool_id, texts) for term in terms):
                matched.append((spool, spool_id))

        named = {t.spool_id for t in terms if t.spool_id is not None}
        matched.sort(key=lambda found: (found[1] not in named, -found[1]))
        return SearchHits(
            hits=tuple(_hit(s, i, scan.base_url) for s, i in matched[offset : offset + limit]),
            total=len(matched),
            truncated=scan.truncated,
        )

    async def _listed(
        self, *, offset: int, limit: int
    ) -> tuple[list[Mapping[str, Any]], int | None, bool, str]:
        """``limit`` spools from ``offset``, however small the pages Spoolman (or a proxy) answers.

        Reads until the page is filled or an empty page ends the list, advancing by what came
        back, within :data:`MAX_READS`. Returns the spools, Spoolman's total (``None`` without
        one), whether the end was not seen, and the address the pages were read from.
        """
        rows: list[Mapping[str, Any]] = []
        seen: set[int] = set()
        total: int | None = None
        base: str | None = None
        more = True
        for _read in range(MAX_READS):
            if len(rows) >= limit:
                break
            try:
                page, declared, _full, used = await self._list(
                    offset=offset + len(rows), limit=limit - len(rows), base=base
                )
            except _ConfigChangedError:
                break  # the address changed between pages: show what the first one gave
            base = used
            total = declared if declared is not None else total
            if not page:
                more = False
                break
            # An upstream that ignores the offset repeats itself: take each spool once, and stop
            # when a page brings nothing new.
            fresh = [s for s in page if (i := _spool_id(s)) is None or i not in seen]
            seen.update(i for s in fresh if (i := _spool_id(s)) is not None)
            rows.extend(fresh)
            if not fresh:
                break
            if total is not None and offset + len(rows) >= total:
                more = False
                break
        else:
            if len(rows) < limit:
                # Every read answered less than asked: a short page would skip the rows between
                # its end and the next page's start, so no page is better than a wrong one.
                raise ValueError("Spoolman cut the spool listing short")
        if base is None:
            base = self._base_url
        if total is not None:
            more = offset + len(rows) < total
        return rows[:limit], total, more, base

    async def _folded(self, scan: _Scan) -> tuple[str, ...]:
        """The search text of every spool of ``scan``, folded once and then kept with the scan.

        The folding runs in a worker thread: a hostile Spoolman's 2000 spools of 2500 characters
        held the event loop for up to 0.65 s per search (audit 1.8.0 run 2, R2-4). The lock makes
        searches that arrive together wait for the one that folds.
        """
        async with self._fold_lock:
            if scan.texts is None:
                scan.texts = await asyncio.to_thread(
                    lambda: tuple(_texts(spool) for spool, _ in scan.spools)
                )
            return scan.texts

    async def _scanned(self) -> _Scan:
        """The newest spools, from the scan of the last :data:`SCAN_TTL_S` seconds if there is one.

        Typing, "show more" and a changed query all match over the same scan, so one burst of
        searches costs Spoolman one scan, not one each. The scan belongs to the address it read:
        a changed configuration reads again.
        """
        async with self._scan_lock:
            for _attempt in range(2):
                base = self._base_url
                scan = self._scan
                if scan and scan.base_url == base and _clock() - scan.taken_at < SCAN_TTL_S:
                    return scan
                self._scan = None
                try:
                    self._scan = scan = await self._read_scan(base)
                except _ConfigChangedError:
                    continue  # the pages came from two addresses: read again from the new one
                return scan
            raise RuntimeError("The Spoolman address kept changing while its spools were read")

    async def _read_scan(self, base: str) -> _Scan:
        """Reads the listing page by page, newest first, up to :data:`SCAN_MAX` spools.

        Every page must come from ``base``. When :data:`SCAN_BUDGET_S` runs out after at least one
        page, the pages read are the scan and it is marked truncated: it is kept like a whole one,
        so a slow Spoolman is not asked again by every keystroke, and the answer says it is partial.
        """
        page_size = min(SCAN_PAGE, SCAN_MAX)
        found: list[tuple[Mapping[str, Any], int]] = []
        scanned, truncated, pages = 0, False, 0
        try:
            async with asyncio.timeout(SCAN_BUDGET_S):
                while True:
                    spools, total, _full, _used = await self._list(
                        offset=scanned, limit=page_size, base=base
                    )
                    pages += 1
                    found.extend((s, i) for s in spools if (i := _spool_id(s)) is not None)
                    scanned += len(spools)
                    # Only an empty page (or the declared total) ends the list: a page can be
                    # shorter than asked because a proxy clamps it.
                    if not spools or (total is not None and scanned >= total):
                        break
                    if scanned >= SCAN_MAX or pages >= MAX_READS:
                        truncated = True
                        break
        except TimeoutError:
            if pages == 0:
                raise
            truncated = True
        return _Scan(base, _clock(), tuple(found), truncated)

    async def _list(
        self, *, offset: int, limit: int, base: str | None = None
    ) -> tuple[list[Mapping[str, Any]], int | None, bool, str]:
        """One page of Spoolman's spool listing, newest first.

        Returns the spools, how many spools there are (``None`` when Spoolman did not say),
        whether the page was full and the address the page was read from. With ``base``, the
        page must have been read from that address.
        """
        response, used = await self._get(
            f"/api/v1/spool?sort=id:desc&limit={limit}&offset={offset}",
            lambda _key: {"Accept": "application/json"},
        )
        if base is not None and used != base:
            raise _ConfigChangedError
        response.raise_for_status()
        payload = await read_json_bounded(response)
        if not isinstance(payload, list):
            raise ValueError("Spoolman's spool listing is not a list")
        spools = [s for s in payload if isinstance(s, Mapping)]
        declared = response.headers.get("x-total-count", "")
        return (
            spools,
            int(declared) if (declared.isascii() and declared.isdecimal()) else None,
            len(payload) >= limit,
            used,
        )

    def _swatch(self, payload: dict[str, Any]) -> SpoolSwatch | None:
        """The swatch label's data (#346), read with the settings as they are now."""
        store = self._store
        if store is None:
            keys, title_source, language, time_zone = DEFAULT_SWATCH_KEYS, "material", "en", "UTC"
        else:
            keys = SwatchKeys(*(str(store.get(k) or "") for k, _ in SPOOLMAN_LABEL_KEY_SETTINGS))
            title_source = str(store.get(SPOOLMAN_LABEL_TITLE_SOURCE_KEY))
            language = str(store.get("general.language"))
            time_zone = str(store.get("general.time_zone"))
        return build_swatch(
            payload,
            keys=keys,
            title_source="name" if title_source == "name" else "material",
            language=language if language in ("en", "de") else "en",
            time_zone=time_zone,
        )
