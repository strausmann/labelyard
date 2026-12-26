# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Grocy integration plugin — product lookup by id, plus read-only battery and chore details.

Grocy uses a custom `GROCY-API-KEY` header (not Bearer) and returns 400
with `{"error_message": "..."}` for missing products instead of 404 —
both quirks are explicit in the plugin's mapping logic.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import re
import unicodedata
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Protocol, runtime_checkable
from urllib.parse import quote, urlsplit

import httpx

from app.images.errors import ImageRefused
from app.images.fetch import check_path
from app.images.source import ImageSource, ImageTarget, UpstreamImage, make_base_key
from app.integrations.base import SearchHits
from app.integrations.details import RawField, build_fields
from app.integrations.links import check_web_url
from app.integrations.live_config import StoreBoundPlugin, read_json_bounded
from app.schemas.grocy_object import GrocyBatteryResult, GrocyChoreResult
from app.schemas.label_data import LabelData
from app.schemas.lookup import Fact, ItemDetails, LookupHit
from app.services.errors import AppLookupNotFoundError
from app.settings_store.registry import person_switch_key_of

_log = logging.getLogger(__name__)
_DAYS = re.compile(r"[-+]?[0-9]{1,5}")


class GrocyNotFoundError(AppLookupNotFoundError):
    """Raised when no Grocy product, battery or chore matches the given id or barcode."""


_DIGITS = re.compile(r"[0-9]+")
# A barcode goes into a URL path. quote() leaves dots alone and httpx collapses dot-segments,
# so ".." would reach another authenticated Grocy endpoint: letters, digits, "-" and "_" only.
_BARCODE = re.compile(r"[A-Za-z0-9_-]{1,64}")
# Grocy writes "no next date" as the far-future 2999-12-31 23:59:59 (its OpenAPI example shows it).
_NEVER_YEAR = 2999


def _grocy_date(value: object) -> datetime | None:
    """Grocy's "YYYY-MM-DD HH:MM:SS" (local time) as a naive datetime.

    None for no date and for Grocy's "never" marker.
    """
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return None if parsed.year >= _NEVER_YEAR else parsed


_NAME_MAX = 200
_DESCRIPTION_MAX = 2000

#: Rows of one read of ``objects/products`` (Grocy answers a bare array and no total).
PAGE_ROWS: Final = 100
#: The most product rows one search reads (``PAGE_ROWS`` x 10 pages); more says ``truncated``.
MAX_ROWS: Final = 1000
#: The most hits of one page, and so the most stock reads of one search.
MAX_LIMIT: Final = 100
#: Barcode rows read for one search; a barcode names one product, a few rows are plenty.
BARCODE_ROWS: Final = 10
#: Stock reads in flight at once.
_STOCK_PARALLEL: Final = 8
#: Characters of each text taken from Grocy for a search hit (a name, a location, a unit).
TEXT_MAX: Final = 200
#: A product id is a small integer; a longer run of digits is an EAN, found by the text search.
_PRODUCT_ID = re.compile(r"[0-9]{1,6}")
_ROW_ID = re.compile(r"[0-9]{1,9}")
_PRODUCT_LINK = re.compile(r"/product/([0-9]{1,6})/?")
_HIDDEN = frozenset({"Cc", "Cf", "Zl", "Zp"})
_FILE_NAME_MAX = 255
_PICTURES = "/api/files/productpictures/"
#: The most barcodes one product's details list.
_BARCODES_MAX: Final = 20
_BARCODE_TEXT_MAX: Final = 64


def _obj(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _hit_text(value: object, limit: int = TEXT_MAX) -> str | None:
    """Text from Grocy: hidden characters dropped, trimmed, cut to ``limit``; else ``None``."""
    if not isinstance(value, str):
        return None
    cleaned = "".join(ch for ch in value if unicodedata.category(ch) not in _HIDDEN).strip()
    return cleaned[:limit] if cleaned else None


def _row_id(value: object) -> str | None:
    """A Grocy id (it writes integers as numbers or as digit strings) as plain digits."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value >= 0 else None
    if isinstance(value, str) and _ROW_ID.fullmatch(value):
        return str(int(value))
    return None


def _picture_path(value: object) -> str | None:
    """The path of a product picture below the base address, or ``None``.

    Grocy serves ``/api/files/productpictures/<file name, base64>``. The base64 form goes into
    one path segment, quoted; a name whose base64 contains ``/`` would name another path, so the
    image proxy's own rule refuses it and the product shows no picture.
    """
    if not isinstance(value, str) or not value.strip() or len(value) > _FILE_NAME_MAX:
        return None
    encoded = base64.b64encode(value.encode()).decode()
    try:
        return check_path(f"{_PICTURES}{quote(encoded, safe='')}")
    except ImageRefused:
        return None


def _quantity(amount: object, unit: Mapping[str, Any]) -> str | None:
    """``2 Packs``: the stock amount without trailing zeros and the unit in its right form."""
    if isinstance(amount, bool) or not isinstance(amount, int | float | str):
        return None
    try:
        number = Decimal(str(amount).strip())
    except InvalidOperation:
        return None
    if not number.is_finite() or number < 0:
        return None
    shown = format(number.normalize(), "f") if number else "0"
    singular, plural = _hit_text(unit.get("name"), 80), _hit_text(unit.get("name_plural"), 80)
    name = plural if number != 1 and plural else singular
    return f"{shown} {name}" if name else shown


def _best_before(value: object) -> str | None:
    """The product's default best-before days as a number; -1 is Grocy's "does not spoil".

    The interface words it in the viewer's language. 0 is Grocy's unset default and is left out.
    """
    days: object = value
    if isinstance(value, str):
        days = int(value) if _DAYS.fullmatch(value.strip()) else None
    if isinstance(days, bool) or not isinstance(days, int):
        return None
    return str(days) if days == -1 or days > 0 else None


def _barcodes(value: object) -> str | None:
    """The product's barcodes, each cut, without repeats, at most ``_BARCODES_MAX``."""
    if not isinstance(value, list):
        return None
    found = list(
        dict.fromkeys(
            code
            for row in value
            if (code := _hit_text(_obj(row).get("barcode"), _BARCODE_TEXT_MAX)) is not None
        )
    )
    shown = ", ".join(found[:_BARCODES_MAX])
    cut = len(found) - _BARCODES_MAX
    return f"{shown}, and {cut} more" if cut > 0 and shown else shown or None


def _origin(url: str) -> tuple[str, str, int] | None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return None
    return parts.scheme, host.casefold(), port or (443 if parts.scheme == "https" else 80)


def _text(value: object, limit: int) -> str | None:
    """Trimmed text cut to ``limit`` characters; None when it is not text or empty."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text[:limit] if text else None


@runtime_checkable
class GrocyObjectReader(Protocol):
    """What the scan page's battery and chore view needs from the registered Grocy integration."""

    async def battery(self, battery_id: str) -> GrocyBatteryResult: ...

    async def chore(self, chore_id: str) -> GrocyChoreResult: ...


class GrocyPlugin(StoreBoundPlugin):
    """Grocy integration plugin.

    Implements the IntegrationPlugin protocol — exposes `name`,
    `display_name`, and an async `lookup` resolving product-id →
    LabelData. Configuration injection follows the same pattern as
    SnipeITPlugin and SpoolmanPlugin.
    """

    name = "grocy"
    display_name = "Grocy"

    secret_suffix = "api_key"
    strip_api = True  # Grocy's API page shows the address with "/api"; the paths add it

    #: The facts that name a person (ADR 0080): a chore's assigned user, hidden unless
    #: ``integrations.grocy.show_person_names`` is on.
    person_fact_keys: frozenset[str] = frozenset({"assigned_to"})

    def __init__(self) -> None:
        self._init_live()

    def _show_person(self) -> bool:
        """Whether an admin turned on the person names (``show_person_names``, ADR 0080)."""
        store = self._store
        return store is not None and store.get(person_switch_key_of(self.name)) is True

    @staticmethod
    def _headers(key: str) -> dict[str, str]:
        return {"GROCY-API-KEY": key, "Accept": "application/json"}

    async def lookup(self, product_id: str) -> LabelData:
        """Resolve a product id or a barcode, or raise GrocyNotFoundError.

        A pure integer is a product id first; a barcode (EAN) can be all digits too,
        so a digits-only value no product has as id is then tried as a barcode.
        Anything else is a barcode right away.
        """
        self._require_configured()
        payload, base = await self._read_product(product_id)
        return self._payload_to_label(payload, product_id, base)

    async def _read_product(self, identifier: str) -> tuple[dict[str, Any], str]:
        """The product's payload and the base address the request used; not found raises."""
        if not _DIGITS.fullmatch(identifier):
            return await self._read_barcode(identifier)
        encoded_id = quote(identifier, safe="")
        response, base = await self._get(f"/api/objects/products/{encoded_id}", self._headers)

        # Grocy returns 400 with error_message for missing products, not 404.
        if response.status_code in (400, 404):
            return await self._read_barcode(identifier)
        # 401/403/5xx surface as httpx.HTTPStatusError — callers (AppLookupService)
        # decide whether to treat them as configuration errors vs transient failures.
        response.raise_for_status()
        payload: dict[str, Any] = await read_json_bounded(response)
        return payload, base

    # -- details ------------------------------------------------------------------------

    async def details(self, identifier: str) -> ItemDetails:
        """The fixed fields of a product (spec 6.1), read from Grocy's stock details.

        A product has no person field: no row here is a person row, and nothing like a user
        field, a note or a barcode note is read (ADR 0080 and the maintainer decision of
        2026-12-22: the switch hides every person Grocy names, and the product names none).
        """
        self._require_configured()
        stock, _ = await self._read_stock(identifier)
        product = stock.get("product")
        if not isinstance(product, dict):
            raise ValueError(f"Grocy response for {identifier!r} has no product object")
        group = await self._product_group(product.get("product_group_id"))
        facts, restricted = build_fields(
            self._product_rows(product, stock, group), show_person=self._show_person()
        )
        pid = _row_id(product.get("id")) or identifier
        return ItemDetails(
            title=_hit_text(product.get("name")) or f"Product {pid}",
            kind="product",
            fields=facts,
            image=_picture_path(product.get("picture_file_name")) is not None,
            restricted=restricted,
        )

    @staticmethod
    def _product_rows(
        product: Mapping[str, Any], stock: Mapping[str, Any], group: str | None
    ) -> list[RawField]:
        return [
            RawField("name", "Name", _hit_text(product.get("name")), "text"),
            RawField("product_group", "Product group", group, "text"),
            RawField(
                "location", "Location", _hit_text(_obj(stock.get("location")).get("name")), "text"
            ),
            RawField(
                "stock",
                "Stock",
                _quantity(stock.get("stock_amount"), _obj(stock.get("quantity_unit_stock"))),
                "quantity",
            ),
            RawField(
                "best_before_default",
                "Default best before",
                _best_before(product.get("default_best_before_days")),
                "quantity",
            ),
            RawField("barcodes", "Barcodes", _barcodes(stock.get("product_barcodes")), "text"),
        ]

    async def _read_stock(self, identifier: str) -> tuple[dict[str, Any], str]:
        """Grocy's product details (``ProductDetailsResponse``) of an id or a barcode."""
        if _DIGITS.fullmatch(identifier):
            response, base = await self._get(f"/api/stock/products/{identifier}", self._headers)
            if response.status_code not in (400, 404):
                return await self._stock_body(response, identifier, base)
        if not _BARCODE.fullmatch(identifier):
            raise GrocyNotFoundError(f"Product {identifier!r} not found")
        response, base = await self._get(
            f"/api/stock/products/by-barcode/{identifier}", self._headers
        )
        if response.status_code in (400, 404):
            raise GrocyNotFoundError(f"Product {identifier!r} not found")
        return await self._stock_body(response, identifier, base)

    @staticmethod
    async def _stock_body(response: Any, identifier: str, base: str) -> tuple[dict[str, Any], str]:
        response.raise_for_status()
        body = await read_json_bounded(response)
        if not isinstance(body, dict):
            raise ValueError(f"Grocy response for {identifier!r} is not an object")
        return body, base

    async def _product_group(self, group_id: object) -> str | None:
        """The name of a product group; ``None`` for a product without one or a group gone."""
        gid = _row_id(group_id)
        if gid is None:
            return None
        # The group name only decorates the answer: whatever goes wrong with this second read
        # (a key without the right, a 5xx, a timeout, an unreadable body) omits the row. The
        # first read keeps failing as before. Only the error class is logged.
        try:
            response, _ = await self._get(f"/api/objects/product_groups/{gid}", self._headers)
            if response.status_code in (400, 404):
                return None
            response.raise_for_status()
            return _hit_text(_obj(await read_json_bounded(response)).get("name"))
        except (httpx.HTTPError, ValueError) as exc:
            _log.warning("grocy product group read failed: %s", type(exc).__name__)
            return None

    async def _read_barcode(self, barcode: str) -> tuple[dict[str, Any], str]:
        """``GET /api/stock/products/by-barcode/{barcode}`` (per Grocy's own OpenAPI file).

        200 is a ProductDetailsResponse whose ``product`` is the product; 400 is
        "Unknown barcode".
        """
        if not _BARCODE.fullmatch(barcode):
            raise GrocyNotFoundError(f"Product {barcode!r} not found")
        response, base = await self._get(f"/api/stock/products/by-barcode/{barcode}", self._headers)
        if response.status_code in (400, 404):
            raise GrocyNotFoundError(f"Product {barcode!r} not found")
        response.raise_for_status()
        details = await read_json_bounded(response)
        product = details.get("product") if isinstance(details, dict) else None
        if not isinstance(product, dict):
            raise ValueError(f"Grocy response for barcode {barcode!r} has no product object")
        return product, base

    def _payload_to_label(
        self, payload: dict[str, Any], product_id: str, base: str | None = None
    ) -> LabelData:
        grocy_id = payload.get("id")
        if grocy_id is None:
            raise ValueError(f"Grocy response for {product_id!r} is missing required field 'id'")
        return LabelData(
            title=str(payload.get("name") or f"Product {product_id}"),
            primary_id=str(grocy_id),
            qr_payload=f"{base if base is not None else self._base_url}/product/{grocy_id}",
            source_app="grocy",
            secondary=(),
        )

    async def battery(self, battery_id: str) -> GrocyBatteryResult:
        """``GET /api/batteries/{batteryId}`` (BatteryDetailsResponse in Grocy's OpenAPI file).

        Grocy answers 400 with ``error_message`` for a battery that does not exist.
        The object sits under ``battery`` (what Grocy's code returns and its example shows;
        the schema section names the key ``chore`` by mistake).
        """
        details, base = await self._details("batteries", battery_id, "Battery")
        battery = details.get("battery")
        if not isinstance(battery, dict):
            raise ValueError(f"Grocy response for battery {battery_id!r} has no battery object")
        cycles = details.get("charge_cycles_count")
        # The id and the link come from the id that was asked for (digits only, checked), not from
        # the answer: Grocy's JSON never decides where the link points.
        return GrocyBatteryResult(
            id=battery_id,
            name=_text(battery.get("name"), _NAME_MAX) or f"Battery {battery_id}",
            description=_text(battery.get("description"), _DESCRIPTION_MAX),
            url=f"{base}/battery/{battery_id}",
            last_charged=_grocy_date(details.get("last_charged")),
            next_estimated_charge=_grocy_date(details.get("next_estimated_charge_time")),
            charge_cycles=cycles
            if isinstance(cycles, int) and not isinstance(cycles, bool) and cycles >= 0
            else 0,
        )

    async def chore(self, chore_id: str) -> GrocyChoreResult:
        """``GET /api/chores/{choreId}`` (ChoreDetailsResponse in Grocy's OpenAPI file)."""
        details, base = await self._details("chores", chore_id, "Chore")
        chore = details.get("chore")
        if not isinstance(chore, dict):
            raise ValueError(f"Grocy response for chore {chore_id!r} has no chore object")
        assigned = details.get("next_execution_assigned_user")
        # The user's name is read only while the switch is on; with it off only the existence of
        # an assigned user is known, and ``restricted`` says so (ADR 0080).
        show_person = self._show_person()
        hidden = not show_person and isinstance(assigned, dict) and bool(assigned)
        return GrocyChoreResult(
            id=chore_id,
            name=_text(chore.get("name"), _NAME_MAX) or f"Chore {chore_id}",
            description=_text(chore.get("description"), _DESCRIPTION_MAX),
            url=f"{base}/chore/{chore_id}",
            last_tracked=_grocy_date(details.get("last_tracked")),
            next_estimated_execution=_grocy_date(details.get("next_estimated_execution_time")),
            assigned_to=(
                _text(assigned.get("display_name"), _NAME_MAX)
                if show_person and isinstance(assigned, dict)
                else None
            ),
            restricted=["assigned_to"] if hidden else [],
        )

    async def _details(
        self, collection: str, object_id: str, label: str
    ) -> tuple[dict[str, Any], str]:
        """The details object of one battery or chore, with the base URL the request used."""
        self._require_configured()
        if not _DIGITS.fullmatch(object_id):
            raise GrocyNotFoundError(f"{label} {object_id!r} not found")
        response, base = await self._get(f"/api/{collection}/{object_id}", self._headers)
        if response.status_code in (400, 404):
            raise GrocyNotFoundError(f"{label} {object_id!r} not found")
        response.raise_for_status()
        details = await read_json_bounded(response)
        if not isinstance(details, dict):
            raise ValueError(f"Grocy response for {label.lower()} {object_id!r} is not an object")
        return details, base

    # -- identifiers --------------------------------------------------------------------

    def _web_base(self) -> str:
        """The web address people open (``integrations.grocy.web_url``), or ``""``."""
        store = self._store
        return check_web_url(str(store.get(self._key("web_url")) or "")) if store else ""

    def canonical_id(self, identifier: str) -> str | None:
        """The form a hit's ``id`` takes (no network): a product id as it is written.

        A product page link under the web address names its product. A barcode (an EAN has
        eight digits or more) is no id: the text search finds it. Leading zeros stay: ``0012``
        is product 12 when there is one, else the barcode ``0012``, which ``12`` is not.
        """
        text = identifier.strip()
        if _PRODUCT_ID.fullmatch(text):
            return text
        return self._link_id(text)

    def _link_id(self, text: str) -> str | None:
        web = self._web_base()
        if not web or "?" in text or "#" in text or _origin(text) != _origin(web):
            return None
        prefix = urlsplit(web).path.rstrip("/")
        path = urlsplit(text).path
        if not path.startswith(f"{prefix}/"):
            return None
        found = _PRODUCT_LINK.fullmatch(path[len(prefix) :])
        return str(int(found[1])) if found else None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    # -- images -------------------------------------------------------------------------

    def image_target(self) -> ImageTarget | None:
        """Where and how the image service fetches: the configured address and the API key.

        The cache key follows the address and a credential id kept beside the sealed key (a
        new random one on every save); the key itself is never part of it.
        """
        if not self.is_configured() or self._store is None:
            return None
        base, headers = self._base_url, self._headers(self._api_key)
        identity = f"integrations.grocy.api_key#{self._store.credential_id(self._key('api_key'))}"
        return ImageTarget(
            base_url=base,
            base_key=make_base_key(base, identity),
            auth_headers=lambda: headers,
        )

    async def image(self, identifier: str) -> ImageSource | None:
        """The product's picture as a path below the base address, or ``None``."""
        self._require_configured()
        payload, _ = await self._read_product(identifier)
        path = _picture_path(payload.get("picture_file_name"))
        return UpstreamImage(path) if path else None

    # -- search -------------------------------------------------------------------------

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        """The products whose barcode is ``query``, then those whose name contains it.

        A blank query lists every product by name. Grocy answers a bare array without a total,
        so the matching rows are read page by page (``PAGE_ROWS`` each, at most ``MAX_ROWS``)
        and ``total`` is their count (``truncated`` when the cap cut the read). A page is a
        slice of that list; only its hits get a stock read (``MAX_LIMIT`` at most).
        """
        self._require_configured()
        text = unicodedata.normalize("NFC", query).strip()
        start, size = max(0, offset), max(0, min(limit, MAX_LIMIT))
        by_barcode = await self._barcode_products(text) if text else []
        rows, truncated, base = await self._name_rows_cased(text)
        merged: dict[str, Mapping[str, Any]] = {}
        for row in [*by_barcode, *rows]:
            if (pid := _row_id(_obj(row).get("id"))) is not None and pid not in merged:
                merged[pid] = _obj(row)
        page = list(merged.items())[start : start + size]
        stocks = await self._stocks([pid for pid, _ in page])
        hits = tuple(
            self._hit(pid, row, stock, base) for (pid, row), stock in zip(page, stocks, strict=True)
        )
        return SearchHits(hits=hits, total=len(merged), truncated=truncated)

    async def _list(self, path: str, what: str) -> tuple[list[Any], str]:
        response, base = await self._get(path, self._headers)
        # 401/403/429/5xx surface as httpx.HTTPStatusError; the lookup service maps them to a
        # fixed text, so neither the answer, the key nor the query reaches a response.
        response.raise_for_status()
        body = await read_json_bounded(response)
        if not isinstance(body, list):
            raise ValueError(f"Grocy answered an incomplete {what} listing")
        return body, base

    async def _name_rows_cased(self, text: str) -> tuple[list[Any], bool, str]:
        """Name matches with Grocy's quirks undone (4.7.1: LIKE wildcards, ASCII-only folding).

        Grocy folds only ASCII case and treats ``%`` and ``_`` as wildcards. So the one request
        carries every non-ASCII character of the query as ``_`` (one character, any case), and
        each returned row is kept only when its name contains the query literally, casefolded.
        One request keeps Grocy's name order, the row cap and the page budget.
        """
        # Known limit: ``_`` stands for ONE character, so a name Grocy stores decomposed (a letter
        # plus a combining mark, two characters) is missed. Typed names are composed; widening
        # the request to ``%`` was judged not worth the extra rows to read and drop.
        asked = "".join(c if c.isascii() else "_" for c in text)
        # One budget of list reads per search: an upstream that answers a row per page cannot
        # turn one search into ~1000 requests.
        rows, truncated, base = await self._name_rows(asked, [MAX_ROWS // PAGE_ROWS + 1])
        needle = text.casefold()
        kept = [
            r
            for r in rows
            if not needle
            or needle in unicodedata.normalize("NFC", str(_obj(r).get("name") or "")).casefold()
        ]
        return kept, truncated, base

    async def _name_rows(self, text: str, budget: list[int]) -> tuple[list[Any], bool, str]:
        """The products matching ``text`` by name (all when blank), the cap flag, the base used."""
        find = f"&query[]=name~{quote(text, safe='')}" if text else ""
        rows: list[Any] = []
        base, at = "", 0
        while True:
            if budget[0] <= 0:
                return rows[:MAX_ROWS], True, base  # out of reads: say so, keep what was read
            budget[0] -= 1
            page, base = await self._list(
                f"/api/objects/products?limit={PAGE_ROWS}&offset={at}&order=name{find}", "product"
            )
            if not page:
                break  # only an empty page ends the read: a clamped page size loses no rows
            rows.extend(page)
            if len(page) > PAGE_ROWS:
                # Grocy ignored the limit: this one answer is the whole list, nothing follows.
                if at:
                    raise ValueError("Grocy answered an inconsistent product listing")
                break
            at += len(page)  # by what came back, not by what was asked
            if at >= MAX_ROWS:
                return rows[:MAX_ROWS], True, base
        return rows[:MAX_ROWS], len(rows) > MAX_ROWS, base

    async def _barcode_products(self, text: str) -> list[Any]:
        """The products that carry the barcode ``text`` (an exact match), in barcode order."""
        rows, _ = await self._list(
            f"/api/objects/product_barcodes?limit={BARCODE_ROWS}"
            f"&query[]=barcode={quote(text, safe='')}",
            "barcode",
        )
        ids = dict.fromkeys(
            pid for row in rows if (pid := _row_id(_obj(row).get("product_id"))) is not None
        )
        gate = asyncio.Semaphore(_STOCK_PARALLEL)

        async def one(pid: str) -> Any:
            async with gate:
                response, _ = await self._get(f"/api/objects/products/{pid}", self._headers)
            if response.status_code in (400, 404):  # a barcode of a product that is gone
                return None
            response.raise_for_status()
            return await read_json_bounded(response)

        done = await asyncio.gather(
            *(one(p) for p in list(ids)[:BARCODE_ROWS]), return_exceptions=True
        )
        for outcome in done:
            if isinstance(outcome, BaseException):
                raise outcome
        return [row for row in done if row is not None]

    async def _stocks(self, product_ids: list[str]) -> list[Mapping[str, Any] | None]:
        """``GET /api/stock/products/<id>`` of each product, ``None`` where Grocy has no stock."""
        gate = asyncio.Semaphore(_STOCK_PARALLEL)

        async def one(pid: str) -> Mapping[str, Any] | None:
            async with gate:
                response, _ = await self._get(f"/api/stock/products/{pid}", self._headers)
            if response.status_code in (400, 404, 500):
                # Stock only decorates a hit: a product Grocy cannot compute stock for (a 500
                # on a broken unit or a deleted location) must not hide the rest of the page.
                return None
            response.raise_for_status()  # 401/403/429/502-504 are systemic: fail the search
            try:
                return _obj(await read_json_bounded(response))
            except ValueError:  # an unreadable body of this one product
                return None

        done = await asyncio.gather(*(one(p) for p in product_ids), return_exceptions=True)
        for outcome in done:
            if isinstance(outcome, BaseException):
                raise outcome
        return list(done)  # type: ignore[arg-type]

    @staticmethod
    def _hit(
        pid: str, row: Mapping[str, Any], stock: Mapping[str, Any] | None, base: str
    ) -> LookupHit:
        where = None
        facts: list[Fact] = []
        if stock is not None:
            where = _hit_text(_obj(stock.get("location")).get("name"))
            amount = _quantity(stock.get("stock_amount"), _obj(stock.get("quantity_unit_stock")))
            facts = [
                Fact(key="location", label="Location", value=where, kind="text"),
                Fact(key="stock", label="Stock", value=amount, kind="quantity"),
            ]
        return LookupHit(
            id=pid,
            name=_hit_text(row.get("name")) or f"Product {pid}",
            url=f"{base}/product/{pid}",
            location=where,
            kind="product",
            facts=[f for f in facts if f.value],
            image=_picture_path(row.get("picture_file_name")) is not None,
        )
