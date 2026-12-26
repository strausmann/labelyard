# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The app the browser tests (Playwright) run against.

``uvicorn tests.e2e_app:app`` serves the real FastAPI app and the built web UI
(``LABELYARD_WEB_DIST_DIR``) on a throw-away SQLite database. Hardware and upstream
apps are replaced: both tape printers use ``MockPrinterBackend`` and Snipe-IT, Grocy and
Spoolman are in-memory fakes, so no network is involved. The one page printer is real IPP
against a scriptable fake on a loopback port; ``E2EApp`` (below) starts it, seeds the sheets
and serves the ``/__e2e/`` control paths that switch its state.

Environment:

- ``E2E_KEY_FILE``: path that receives the plaintext key to sign in with (mode 0600).
  With the default seeding this is an admin API key.
- ``E2E_PORT``: the port uvicorn listens on (default 8765); it forms ``public_url``.
- ``E2E_FIXTURE_TIME``: an ISO 8601 instant (UTC); when set, every timestamp of the seeded jobs and
  sheets is rewritten to it once the seeding is done, so a page that shows a date shows the same
  date on every run (the README screenshots, ``pnpm screenshots``). Unset, the real clock is used.
- ``E2E_BOOTSTRAP=1``: start with no API keys and the one-time bootstrap key instead (D7);
  the file then holds the bootstrap key.

The Grocy URL is set through the environment, so the settings UI has a locked field to test; so are
the Snipe-IT URL and its public web address (#247).

Paperless is three fake servers on loopback ports (``tests.helpers.fake_paperless``), each with its
own token and numbers: the connection ``default`` of the settings, a seeded ``second``, and a
``third`` that belongs to no connection until a spec adds one through the settings page.

Kept is the real plugin against ``tests.helpers.fake_kept.FakeKept`` served over HTTP on a loopback
port (``start_fake_kept``): a container, a place and a thing, searchable, with one invented JPEG as
every picture. Its address, token and public web address come from the environment too.

The module builds the app on import (like ``app.main``), because that is how uvicorn
loads it. Importing it therefore needs the same settings ``app.main`` needs; they are
filled with throw-away values below, never read from the real environment.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from tests.helpers.modules import rebind

E2E_ADMIN_KEY_NAME = "Workshop tablet"
E2E_FAILED_JOB_TITLE = "Failed cable label"
E2E_FAILED_JOB_ERROR = "Printer reported: cover open"

# Printers created through the admin service (the model ids are real driver ids).
E2E_PRINTERS: tuple[dict[str, Any], ...] = (
    {
        "name": "Workshop PT-P750W",
        "slug": "workshop-pt",
        "model": "PT-P750W",
        "backend": "ptouch",
        "connection": {"host": "192.0.2.10", "port": 9100},
    },
    {
        "name": "Office QL-820NWB",
        "slug": "office-ql",
        "model": "QL-820NWB",
        "backend": "brother_ql",
        "connection": {"host": "192.0.2.11", "port": 9100},
    },
)

# The one tape printer the hub polls (263-29): its status comes from ``_fake_preflight``.
E2E_POLLED_TAPE_NAME = "Bench PT-P750W"
E2E_POLLED_TAPE_SLUG = "bench-pt"
E2E_POLLED_TAPE_MM = 12
"""The tape width the fake status writer reports for the polled printer."""
E2E_POLLED_TAPE_PRINTER: dict[str, Any] = {
    "name": E2E_POLLED_TAPE_NAME,
    "slug": E2E_POLLED_TAPE_SLUG,
    "model": "PT-P750W",
    "backend": "ptouch",
    "connection": {
        "host": "192.0.2.12",
        "port": 9100,
        "snmp": {"discover": True, "community": "public"},
    },
}


_door_open = False
"""Set by ``POST /__e2e/tape-printer/state {door_open}``: the cover is open (#376)."""


async def _fake_preflight(host: str, **_kwargs: Any) -> Any:
    """The fake SNMP status writer: the polled printer is idle with a 12 mm tape loaded."""
    from app.printer_backends.snmp_helper import PreflightStatus

    return PreflightStatus(
        hr_printer_status="idle",
        loaded_tape_mm=E2E_POLLED_TAPE_MM,
        error_flags=["doorOpen"] if _door_open else [],
        media_raw=None,
    )


async def _fake_model_pjl(host: str, **_kwargs: Any) -> str:
    """No SNMP agent to ask for the model: the printer falls back to the model it was saved with."""
    from app.printer_backends.exceptions import SnmpDiscoveryError

    raise SnmpDiscoveryError("e2e: no SNMP agent")


async def _fake_identity(host: str, **_kwargs: Any) -> Any:
    """No hardware identity: the e2e hub has no SNMP agent to ask."""
    from app.printer_backends.snmp_helper import ObservedIdentity

    return ObservedIdentity()


_LOOKUP_SUFFIX = ""
"""Appended to the title the fake integrations answer (``POST /__e2e/lookup/state``): a source whose
item was renamed since a line of the print inbox stored it, so a refresh finds a change to show."""


class _Person:
    """An invented person the fakes hold; the switch-off branches never read ``name``."""

    def __init__(self, name: str) -> None:
        self.name = name


_ALEX = "Alex Example"
#: Who an asset is assigned to, by tag (the fake Snipe-IT; a test swaps it for a tripwire).
_ASSIGNEES: dict[str, Any] = {"AT-0001": _Person(_ALEX), "AT-0002": _Person(_ALEX)}
_DEFAULT_ASSIGNEES = dict(_ASSIGNEES)
#: The user the fake Grocy assigns every chore to.
_CHORE_ASSIGNEE: Any = _Person(_ALEX)
_DEFAULT_CHORE_ASSIGNEE = _CHORE_ASSIGNEE

#: Where the fake pictures live (``start_fake_image_server``); set by ``register_e2e_integrations``.
_IMAGE_BASE: str | None = None

#: What ``POST /__e2e/location-state`` set: the answer of the fake Snipe-IT location route.
_LOCATION_STATES = ("ok", "several", "notfound", "down", "too-broad")
_LOCATION_STATE = "ok"
_LOCATION_TRUNCATED = False
#: Extra invented assets at the first location (``AT-1001`` ...): a list long enough to page.
_LOCATION_EXTRA_ASSETS = 0
#: What ``POST /__e2e/search-state`` set: the fakes whose search fails, and how (#343).
_SEARCH_FAILURES = ("timeout", "unreachable", "error")
_SEARCH_DOWN: set[str] = set()
_SEARCH_FAILURE = "timeout"
_SNIPE_TAG = re.compile(r"AT-[0-9]{4}")
_DIGITS = re.compile(r"[0-9]{1,7}")


def _invented_png(color: str) -> bytes:
    """A plain swatch in ``color`` (RRGGBB): what the fake Spoolman draws for a spool."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (96, 72), f"#{color}").save(out, "PNG")
    return out.getvalue()


class _ImageTargetMixin:
    """The fake image server as the place pictures are fetched from (Snipe-IT and Grocy)."""

    name: str

    def image_target(self) -> Any:
        """The fake image server, no credential."""
        from app.images.source import ImageTarget, make_base_key

        if _IMAGE_BASE is None:
            return None
        return ImageTarget(
            base_url=_IMAGE_BASE,
            base_key=make_base_key(_IMAGE_BASE, f"e2e-fake-{self.name}"),
            auth_headers=dict,
        )


def _gate_search(name: str) -> None:
    """Fail like a slow or dead app when ``POST /__e2e/search-state`` named ``name``."""
    if name not in _SEARCH_DOWN:
        return
    if _SEARCH_FAILURE == "timeout":
        raise httpx.ReadTimeout("the fake search is switched to time out")
    if _SEARCH_FAILURE == "unreachable":
        raise httpx.ConnectError("the fake search is switched to be unreachable")
    raise RuntimeError("the fake search is switched to fail")


class _FakeIntegration:
    """In-memory stand-in for an integration plugin (satisfies ``IntegrationPlugin``)."""

    person_fact_keys: frozenset[str] = frozenset()

    def __init__(self, name: str, display_name: str) -> None:
        self.name = name
        self.display_name = display_name
        self._store: Any = None

    async def _label(self, identifier: str) -> Any:
        from app.schemas.label_data import LabelData

        return LabelData(
            source_app=self.name,
            title=f"{self.display_name} item{_LOOKUP_SUFFIX}",
            primary_id=identifier,
            qr_payload=f"https://example.invalid/{self.name}/{identifier}",
        )

    def bind(self, store: Any) -> None:
        self._store = store

    async def reconfigure(self) -> None:
        return None

    def is_configured(self) -> bool:
        return True

    def _show_person(self) -> bool:
        """Like the real plugins: only an explicit ``True`` of the switch shows a person."""
        from app.settings_store.registry import person_switch_key_of

        store = self._store
        return store is not None and store.get(person_switch_key_of(self.name)) is True

    def _search_gate(self) -> None:
        _gate_search(self.name)

    @staticmethod
    def _slice(hits: list[Any], offset: int, limit: int) -> Any:
        from app.integrations.base import SearchHits

        return SearchHits(hits=tuple(hits[offset : offset + limit]), total=len(hits))

    @staticmethod
    def _matches(words: list[str], text: str) -> bool:
        return all(w in text.casefold() for w in words)


#: The invented Dell assets: tag, name, model, status, picture type (``None``: no picture), place.
_ASSETS: tuple[tuple[str, str, str, str, str | None, int], ...] = (
    ("AT-0001", "Dell Latitude 7440", "Latitude 7440", "Ready to deploy", "jpg", 1),
    ("AT-0002", "Dell Precision 5680", "Precision 5680", "Deployed", "png", 1),
    ("AT-0003", "Dell UltraSharp U2723QE", "UltraSharp U2723QE", "Ready to deploy", "webp", 1),
    ("AT-0004", "Dell Dock WD22TB4", "WD22TB4", "Pending", None, 2),
)
#: The invented locations: id and name (``<code> <words>``; the child code is ``<code>-A``).
_PLACES: tuple[tuple[int, str], ...] = (
    (1, "DE-HAM-01 Server room"),
    (2, "DE-HAM-01-A Rack A"),
)


#: The parent of each invented location, by name (a site above the first, the first above the
#: second).
_PLACE_PARENTS: dict[int, str] = {1: "Hamburg site", 2: _PLACES[0][1]}


def _place_code(place_id: int) -> str:
    return dict(_PLACES)[place_id].split(" ", 1)[0]


def _location_assets() -> tuple[tuple[str, str, str, str, str | None, int], ...]:
    """The invented assets plus the extra ones a browser test asked for (all at the first place)."""
    extra = tuple(
        (f"AT-{1000 + n}", f"Dell Extra {n}", f"Extra {n}", "Ready to deploy", None, 1)
        for n in range(1, _LOCATION_EXTRA_ASSETS + 1)
    )
    return (*_ASSETS, *extra)


class _FakeSnipeIt(_ImageTargetMixin, _FakeIntegration):
    """Snipe-IT: invented Dell assets and two locations; the assignee is a person (ADR 0080)."""

    #: The facts that name a person: masked unless ``show_person_names`` is on.
    person_fact_keys: frozenset[str] = frozenset({"assigned_to"})
    _WEB = "https://snipeit.example.invalid"

    async def lookup(self, asset_tag: str) -> Any:
        """One of the invented assets answers with its name, any other tag with a generic one."""
        label = await self._label(asset_tag)
        found = {a[0]: a for a in _ASSETS}.get(asset_tag)
        if found is None:
            return label
        return label.model_copy(update={"title": f"{found[1]}{_LOOKUP_SUFFIX}"})

    def could_be_a_word(self, identifier: str) -> bool:
        """Like the real plugin: a tag-shaped text may be a word; digits, ``loc:`` not."""
        text = identifier.strip()
        return (
            _DIGITS.fullmatch(text) is None
            and not text.startswith("loc:")
            and self.canonical_id(text) == text
        )

    def canonical_id(self, identifier: str) -> str | None:
        text = identifier.strip()
        if text.startswith("loc:"):
            return text if _DIGITS.fullmatch(text[4:]) else None
        return text if _SNIPE_TAG.fullmatch(text) else None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    async def search(self, query: str, *, offset: int, limit: int) -> Any:
        from app.schemas.lookup import LookupHit

        self._search_gate()
        words = query.casefold().split()
        hits = [
            LookupHit(
                id=f"loc:{i}",
                name=name,
                url=f"{self._WEB}/locations/{i}",
                kind="location",
                location=_place_code(i),
            )
            for i, name in _PLACES
            if self._matches(words, name)
        ]
        hits += [self._asset_hit(a) for a in _ASSETS if self._matches(words, f"{a[0]} {a[1]}")]
        return self._slice(hits, offset, limit)

    def _asset_hit(self, asset: tuple[str, str, str, str, str | None, int]) -> Any:
        from app.schemas.lookup import Fact, LookupHit

        tag, name, model, status, picture, place = asset
        where = _place_code(place)
        # The facts of the real plugin's asset hit, in its order.
        facts = [
            Fact(key="tag", label="Asset tag", value=tag, kind="text"),
            Fact(key="model", label="Model", value=model, kind="text"),
            Fact(key="serial", label="Serial", value=f"SN{int(tag[3:]):05d}", kind="text"),
            Fact(key="status", label="Status", value=status, kind="badge"),
            Fact(key="location", label="Location", value=where, kind="text"),
        ]
        return LookupHit(
            id=tag,
            name=name,
            url=f"{self._WEB}/hardware/{int(tag[3:])}",
            detail=model,
            location=where,
            kind="asset",
            facts=facts,
            image=picture is not None,
        )

    async def details(self, identifier: str) -> Any:
        from app.integrations.details import RawField, build_fields
        from app.integrations.snipeit.plugin import SnipeITNotFoundError
        from app.schemas.lookup import ItemDetails

        show_person = self._show_person()
        if identifier.startswith("loc:"):
            place_id = int(identifier[4:]) if _DIGITS.fullmatch(identifier[4:]) else 0
            place = dict(_PLACES).get(place_id)
            if place is None:
                raise SnipeITNotFoundError(f"Location {identifier!r} not found")
            code = place.split(" ", 1)[0]
            rows = [
                RawField("name", "Name", place, "text"),
                RawField("code", "Code", code, "text"),
                RawField("asset_count", "Assets", str(len(_ASSETS)), "quantity"),
            ]
            facts, restricted = build_fields(rows, show_person=show_person)
            return ItemDetails(
                title=place, kind="location", fields=facts, image=False, restricted=restricted
            )
        found = {a[0]: a for a in _ASSETS}.get(identifier)
        if identifier == "404":
            raise SnipeITNotFoundError(f"Asset {identifier!r} not found")
        tag, name, model, status, picture, place_id = found or (
            identifier,
            f"{self.display_name} item",
            "",
            "",
            None,
            1,
        )
        # The name is read only inside the branch where the switch is on; with it off only the
        # existence of an assignee is known, so the masked row can say that there is one.
        assignee = _ASSIGNEES.get(tag)
        person = assignee.name if show_person and assignee else ("hidden" if assignee else None)
        rows = [
            RawField("tag", "Asset tag", tag, "text"),
            RawField("name", "Name", name, "text"),
            RawField("model", "Model", model or None, "text"),
            RawField("manufacturer", "Manufacturer", "Dell" if found else None, "text"),
            RawField("serial", "Serial", f"SN{int(tag[3:]):05d}" if found else None, "text"),
            RawField("category", "Category", "Laptops" if found else None, "text"),
            RawField("status", "Status", status or None, "badge"),
            RawField("assigned_to", "Assigned to", person, "text", person=True),
            # The day belongs to the person: only with the switch on, like the real plugin.
            RawField(
                "checked_out",
                "Checked out",
                "2026-11-03" if show_person and assignee else None,
                "date",
            ),
            RawField("location", "Location", _place_code(place_id), "text"),
            RawField(
                "default_location",
                "Default location",
                _place_code(2 if place_id == 1 else 1) if found else None,
                "text",
            ),
            # Dates and a cost in a currency: the browser formats them from the typed values.
            RawField("purchase_date", "Purchase date", "2025-03-14" if found else None, "date"),
            RawField(
                "purchase_cost",
                "Purchase cost",
                "1249.00" if found else None,
                "money",
                currency="EUR",
            ),
            RawField("last_audit", "Last audit", "2026-10-02" if found else None, "date"),
        ]
        facts, restricted = build_fields(rows, show_person=show_person)
        return ItemDetails(
            title=name,
            kind="asset",
            fields=facts,
            image=picture is not None,
            restricted=restricted,
        )

    async def image(self, identifier: str) -> Any:
        from app.images.source import UpstreamImage

        picture = {a[0]: a[4] for a in _ASSETS}.get(identifier)
        return UpstreamImage(f"/img/{identifier}.{picture}") if picture else None

    async def location_assets(
        self, code_or_id: str, *, offset: int, limit: int, include_sublocations: bool
    ) -> Any:
        """The answer ``POST /__e2e/location-state`` chose, shaped like the real plugin's."""
        from app.integrations.base import LocationAssets
        from app.integrations.snipeit.plugin import (
            _ASSET_TAG,
            _DIGITS,
            LOCATION_PREFIX,
            SnipeITAmbiguousLocationError,
            SnipeITInvalidLocationCodeError,
            SnipeITLocationSearchTruncatedError,
            SnipeITNotFoundError,
        )
        from app.services.errors import LookupCandidate, LookupFailedError

        # The real plugin's own parsing (``resolve_location``): it asks Snipe-IT nothing for a text
        # that is neither a numeric id nor a code.
        value = code_or_id.removeprefix(LOCATION_PREFIX)
        if not (_DIGITS.fullmatch(value) or _ASSET_TAG.fullmatch(value)):
            raise SnipeITInvalidLocationCodeError("not a location code")
        if _LOCATION_STATE == "notfound":
            raise SnipeITNotFoundError("Location not found")
        if _LOCATION_STATE == "down":
            raise LookupFailedError("Snipe-IT did not answer")
        if _LOCATION_STATE == "too-broad":
            raise SnipeITLocationSearchTruncatedError("too many locations match")
        if _LOCATION_STATE == "several":
            candidates: list[LookupCandidate] = [
                {"id": i, "name": name} for i, name in ((1, _PLACES[0][1]), (3, "DE-HAM-01 Annex"))
            ]
            raise SnipeITAmbiguousLocationError("Several locations", candidates, total=2)
        # A numeric id or the code of the child is the child's own page; any other valid code is
        # the first place.
        place_id = next(
            (
                i
                for i, _ in _PLACES
                if value == str(i) or value.casefold() == _place_code(i).casefold()
            ),
            1,
        )
        wanted = {1, 2} if include_sublocations and place_id == 1 else {place_id}
        assets = [self._asset_hit(a) for a in _location_assets() if a[5] in wanted]
        assets = [
            h.model_copy(update={"location": _place_code(2)}) if h.id == "AT-0004" else h
            for h in assets
        ]
        places = {i: self._place_hit(i, n) for i, n in _PLACES}
        return LocationAssets(
            location=places[place_id],
            sublocations=[places[2]] if place_id == 1 else [],
            hits=assets[offset : offset + limit],
            total=len(assets),
            truncated=_LOCATION_TRUNCATED,
        )

    def _place_hit(self, place_id: int, name: str) -> Any:
        from app.schemas.lookup import Fact, LookupHit

        # The facts of the real plugin's location hit (`_location_hit`): code, parent, asset count.
        facts = [
            Fact(key="code", label="Code", value=_place_code(place_id), kind="text"),
            Fact(key="parent", label="Parent", value=_PLACE_PARENTS[place_id], kind="text"),
            Fact(
                key="asset_count",
                label="Assets",
                value=str(sum(1 for a in _location_assets() if a[5] == place_id)),
                kind="quantity",
            ),
        ]
        return LookupHit(
            id=f"loc:{place_id}",
            name=name,
            # Under the internal base (``https://example.invalid``): rebased onto the web address.
            url=f"https://example.invalid/locations/{place_id}",
            kind="location",
            facts=facts,
        )


#: The invented products of the fake Grocy: id, name, product group, picture type.
_PRODUCTS: tuple[tuple[int, str, str, str | None], ...] = (
    (1, "Oat milk", "Dairy alternatives", "png"),
    (2, "AA batteries", "Household", None),
    (3, "Olive oil", "Pantry", None),
)


class _FakeGrocy(_ImageTargetMixin, _FakeIntegration):
    """The Grocy fake: invented products, and batteries and chores (the Grocycode view)."""

    #: A chore's assigned user is a person (ADR 0080).
    person_fact_keys: frozenset[str] = frozenset({"assigned_to"})

    async def lookup(self, product_id: str) -> Any:
        return await self._label(product_id)

    def canonical_id(self, identifier: str) -> str | None:
        text = identifier.strip()
        return str(int(text)) if _DIGITS.fullmatch(text) else None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    async def search(self, query: str, *, offset: int, limit: int) -> Any:
        from app.schemas.lookup import LookupHit

        self._search_gate()
        words = query.casefold().split()
        hits = [
            LookupHit(
                id=str(i),
                name=name,
                url=f"https://grocy.example.invalid/product/{i}",
                detail=group,
                kind="product",
                image=picture is not None,
            )
            for i, name, group, picture in _PRODUCTS
            if self._matches(words, f"{i} {name} {group}")
        ]
        return self._slice(hits, offset, limit)

    async def details(self, identifier: str) -> Any:
        from app.integrations.details import RawField, build_fields
        from app.schemas.lookup import ItemDetails

        found = {str(p[0]): p for p in _PRODUCTS}.get(identifier)
        _id, name, group, picture = found or (0, f"{self.display_name} item", "", None)
        rows = [
            RawField("name", "Name", name, "text"),
            RawField("group", "Product group", group or None, "text"),
            RawField("stock", "In stock", "4" if found else None, "quantity"),
        ]
        facts, restricted = build_fields(rows, show_person=self._show_person())
        return ItemDetails(
            title=name,
            kind="product",
            fields=facts,
            image=picture is not None,
            restricted=restricted,
        )

    async def image(self, identifier: str) -> Any:
        from app.images.source import UpstreamImage

        picture = {str(p[0]): p[3] for p in _PRODUCTS}.get(identifier)
        return UpstreamImage(f"/img/product-{identifier}.{picture}") if picture else None

    async def battery(self, battery_id: str) -> Any:
        from app.schemas.grocy_object import GrocyBatteryResult

        if battery_id == "404":
            from app.integrations.grocy.plugin import GrocyNotFoundError

            raise GrocyNotFoundError("Battery not found")
        return GrocyBatteryResult(
            id=battery_id,
            name="Remote AAA",
            description="Warranty ends 2027",
            url=f"https://grocy.example.invalid/battery/{battery_id}",
            charge_cycles=4,
        )

    async def chore(self, chore_id: str) -> Any:
        from app.schemas.grocy_object import GrocyChoreResult

        show_person = self._show_person()
        assigned = _CHORE_ASSIGNEE
        # Like the real plugin: the name is read only while the switch is on.
        return GrocyChoreResult(
            id=chore_id,
            name="Water the plants",
            url=f"https://grocy.example.invalid/chore/{chore_id}",
            assigned_to=assigned.name if show_person and assigned else None,
            restricted=["assigned_to"] if not show_person and assigned else [],
        )


#: The fictitious spools the fake Spoolman lists (#242, #383): id, name, material, grams left,
#: colours, location. Their ids are apart from the ones other specs look up, which keep the
#: generic "Spoolman item".
_SPOOLS: tuple[tuple[str, str, str, int, tuple[str, ...], str | None], ...] = (
    ("37", "TecBears PLA Dual Silk Red/Blue", "PLA", 740, ("C62828", "1E4FD8"), "Shelf A"),
    ("36", "Northern Spool TPU 95A Red", "TPU", 120, ("C62828",), None),
    ("35", "Northern Spool ABS White", "ABS", 955, ("F5F5F5",), "Dry box"),
    ("34", "Polar Filament PETG Transparent Blue", "PETG", 312, ("3A7BD5",), None),
    ("33", "Polar Filament PLA Silk Gold", "PLA", 870, ("C9A227",), "Shelf B"),
    ("32", "TecBears PLA Matte Black", "PLA", 1000, ("1A1A1A",), "AMS 1 · slot 1"),
    ("31", "TecBears PETG Orange", "PETG", 640, ("FF5F00",), "AMS 1 · slot 2"),
)


class _FakeSpoolman(_FakeIntegration):
    """Spoolman with one fictitious spool per id, carrying the swatch label's data (#346).

    It also lists and searches the spools of :data:`_SPOOLS`, newest first: every word must be
    part of the name, material or location (the plugin's own matching has its unit tests).
    """

    async def search(self, query: str, *, offset: int, limit: int) -> Any:
        from app.integrations.base import SearchHits
        from app.schemas.lookup import LookupHit

        self._search_gate()
        words = query.casefold().split()
        hits = tuple(
            LookupHit(id=i, name=n, detail=m, remaining_g=g, colors=list(c), location=loc)
            for i, n, m, g, c, loc in _SPOOLS
            if all(w == i or w in f"{n} {m} {loc or ''}".casefold() for w in words)
        )
        return SearchHits(hits=hits[offset : offset + limit], total=len(hits))

    def canonical_id(self, identifier: str) -> str | None:
        text = identifier.strip().removeprefix("#")
        return str(int(text)) if _DIGITS.fullmatch(text) else None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    async def details(self, spool_id: str) -> Any:
        from app.integrations.details import RawField, build_fields
        from app.schemas.lookup import ItemDetails

        found = {spool[0]: spool for spool in _SPOOLS}.get(spool_id)
        _id, name, material, grams, _colors, place = found or (
            spool_id,
            f"{self.display_name} item",
            "",
            0,
            (),
            None,
        )
        rows = [
            RawField("name", "Name", name, "text"),
            RawField("material", "Material", material or None, "text"),
            RawField("remaining", "Remaining (g)", str(grams) if found else None, "quantity"),
            RawField("location", "Location", place, "text"),
        ]
        facts, restricted = build_fields(rows, show_person=False)
        return ItemDetails(
            title=name, kind="spool", fields=facts, image=True, restricted=restricted
        )

    async def image(self, spool_id: str) -> Any:
        """A swatch the hub gets drawn, nothing to fetch (so no ``image_target``)."""
        from app.images.source import Generated

        found = {spool[0]: spool for spool in _SPOOLS}.get(spool_id)
        return Generated(_invented_png(found[4][0] if found and found[4] else "9E9E9E"))

    async def lookup(self, spool_id: str) -> Any:
        from app.schemas.label_data import LabelData
        from app.schemas.spool_swatch import SpoolSwatch

        listed = {spool[0]: spool for spool in _SPOOLS}.get(spool_id)

        url = f"https://spoolman.example.invalid/spool/show/{spool_id}"
        swatch = SpoolSwatch(
            spool_id=int(spool_id) if spool_id.isdigit() and int(spool_id) > 0 else 12,
            vendor="TecBears",
            title="PETG",
            color_name="Orange",
            color_hexes=("FF5F00",),
            nozzle_c=(230, 230),
            bed_c=80,
            pressure_advance=0.029,
            spool_weight_g=124,
            net_weight_g=1000,
            location="AMS 1 · slot 2",
            diameter_mm=1.75,
            density_g_cm3=1.27,
            lot="2511-07",
        )
        return LabelData(
            source_app=self.name,
            title=listed[1] if listed else f"{self.display_name} item",
            primary_id=f"#{spool_id}",
            qr_payload=url,
            secondary=(f"{listed[3]}g remaining",) if listed else ("640g remaining",),
            swatch=swatch,
        )


#: The token the e2e hub holds for the fake Kept (made up; the fake accepts exactly this one).
E2E_KEPT_TOKEN = "kpt_e2e-canary-token-0123456789abcdef"
#: The address people open Kept on; it is only ever printed in a QR code, never fetched.
E2E_KEPT_WEB_URL = "https://kept.example.invalid"


def _invented_jpeg() -> bytes:
    """One picture for every thumbnail the fake Kept serves: a made-up gradient, no real photo."""
    from PIL import Image

    image = Image.new("RGB", (96, 72))
    image.putdata([(40 + x * 2, 90 + y * 2, 160) for y in range(72) for x in range(96)])
    out = io.BytesIO()
    image.save(out, "JPEG", quality=80)
    return out.getvalue()


def start_fake_kept(token: str = E2E_KEPT_TOKEN) -> tuple[str, Any]:
    """Serve the fake Kept on a loopback port from a daemon thread; returns (address, FakeKept).

    The thread has its own event loop: the hub's settings are read at import time, before the
    server's loop exists, and the address must be known then. Pictures (``/f/...``) are the one
    invented JPEG for any request that carries the token; everything else is the fake's own answer.
    """
    from tests.helpers.fake_kept import FakeKept
    from tests.helpers.loopback_http import LoopbackHTTP, ServedRequest, ServedResponse

    fake = FakeKept(token=token)
    jpeg = _invented_jpeg()

    def handle(request: ServedRequest) -> ServedResponse:
        if request.method == "GET" and request.target.startswith("/f/"):
            if request.headers.get("authorization") != f"Bearer {token}":
                return ServedResponse(401)
            return ServedResponse(200, {"Content-Type": "image/jpeg"}, jpeg)
        status, headers, body = fake.answer(request.method, request.target, request.headers)
        return ServedResponse(
            status, {"Content-Type": headers.get("content-type", "application/json")}, body
        )

    ready = threading.Event()
    box: dict[str, int] = {}

    def serve() -> None:
        async def run() -> None:
            async with LoopbackHTTP(handle) as server:
                box["port"] = server.port
                ready.set()
                await asyncio.Event().wait()  # until the process ends (daemon thread)

        asyncio.run(run())

    threading.Thread(target=serve, name="e2e-fake-kept", daemon=True).start()
    if not ready.wait(10):
        raise RuntimeError("the fake Kept did not start")
    return f"http://127.0.0.1:{box['port']}", fake


def _prepare_environment(workdir: Path) -> tuple[bool, Path | None]:
    """Fill the settings ``app.main`` reads at import time. Returns (bootstrap, key_file)."""
    bootstrap = os.environ.get("E2E_BOOTSTRAP") == "1"
    key_file_raw = os.environ.get("E2E_KEY_FILE")
    os.environ["LABELYARD_SECRET_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    os.environ["LABELYARD_PUBLIC_URL"] = f"http://localhost:{os.environ.get('E2E_PORT', '8765')}"
    os.environ["LABELYARD_DATABASE_URL"] = f"sqlite+aiosqlite:///{workdir / 'e2e.db'}"
    # Every spec signs in from 127.0.0.1; the production default (10/min) would trip.
    os.environ["LABELYARD_SIGN_IN_LIMIT_PER_MINUTE"] = "100000"
    # The page printer's status is probed over IPP; a 30 s interval would make every state
    # switch in the specs take half a minute. The tape printers use the in-memory backend.
    os.environ["LABELYARD_SSE_PROBE_INTERVAL_S"] = E2E_PROBE_INTERVAL_S
    os.environ.setdefault("LABELYARD_WEB_DIST_DIR", "../frontend/dist")
    # One integration URL comes from the container, so the settings UI has a locked field (D4).
    os.environ["LABELYARD_GROCY_URL"] = "http://grocy.example.invalid"
    # Snipe-IT has a public web address (#247): the lookup answers a link and the settings
    # page shows a locked field. The fake's codes lie under ``https://example.invalid``, so
    # they rebase onto the public address. Spoolman has none: its field is editable and empty.
    os.environ["LABELYARD_SNIPEIT_URL"] = "https://example.invalid"
    os.environ["LABELYARD_SNIPEIT_WEB_URL"] = "https://assets.example.invalid"
    # Paperless: the settings-backed connection ``default`` and a second one (``_seed_asn``), each a
    # fake server with its own token and its own numbers.
    global _PAPERLESS_SECOND_URL, _PAPERLESS_THIRD_URL
    default_url, _default = start_fake_paperless("default", E2E_PAPERLESS_TOKEN)
    _PAPERLESS_SECOND_URL, _second = start_fake_paperless(
        "second", E2E_PAPERLESS_SECOND_TOKEN, prefix="BIZ"
    )
    _PAPERLESS_THIRD_URL, _third = start_fake_paperless(
        "third", E2E_PAPERLESS_THIRD_TOKEN, prefix="TRD"
    )
    os.environ["LABELYARD_PAPERLESS_URL"] = default_url
    os.environ["LABELYARD_PAPERLESS_TOKEN"] = E2E_PAPERLESS_TOKEN
    kept_url, _kept = start_fake_kept()
    os.environ["LABELYARD_KEPT_URL"] = kept_url
    os.environ["LABELYARD_KEPT_TOKEN"] = E2E_KEPT_TOKEN
    os.environ["LABELYARD_KEPT_WEB_URL"] = E2E_KEPT_WEB_URL
    if bootstrap:
        # A throw-away bootstrap key: at least 32 characters.
        os.environ["LABELYARD_BOOTSTRAP_ADMIN_KEY"] = "e2e-bootstrap-" + secrets.token_urlsafe(24)
    else:
        os.environ.pop("LABELYARD_BOOTSTRAP_ADMIN_KEY", None)
    return bootstrap, Path(key_file_raw) if key_file_raw else None


def _migrate(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    cfg = Config(str(ini))
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


async def _seed(database_url: str, *, with_admin_key: bool) -> str | None:
    """Create the two mock printers (and the admin key); returns the admin key plaintext."""
    from app.auth.key_generator import generate_api_key
    from app.models.api_key import ApiKey
    from app.models.job import Job, JobState
    from app.repositories import api_keys as api_keys_repo
    from app.repositories.write_lock import install_statement_counter
    from app.schemas.printer_admin import PrinterCreatePayload
    from app.services.printer_admin_service import PrinterAdminService
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(database_url, connect_args={"check_same_thread": False})
    install_statement_counter(engine.sync_engine)  # the sheet write lock needs it (264-01)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            service = PrinterAdminService(session, "e2e")
            created = [
                await service.create_printer(PrinterCreatePayload(**printer))
                for printer in E2E_PRINTERS
            ]
            # One failed job, so the jobs page has something to retry.
            session.add(
                Job(
                    printer_id=created[1].id,
                    state=JobState.FAILED.value,
                    error=E2E_FAILED_JOB_ERROR,
                    payload={
                        "content_type": "qr_two_lines",
                        # Same keys PrintService writes: retry re-renders from them.
                        # 24 mm = what the mock printer reports as loaded: a retry no longer
                        # fails with a tape mismatch, which would pause this printer and
                        # leak into the printer specs.  (The QL driver has no 24 mm spec, so
                        # the retried job still ends up failed; the jobs spec does not
                        # depend on that outcome.)
                        "rendered_tape_mm": 24,
                        "tape_mm": 24,
                        "options": {"copies": 1},
                        "label_data": {
                            "source_app": "snipeit",
                            "title": E2E_FAILED_JOB_TITLE,
                            "primary_id": "A-0001",
                            "qr_payload": "https://example.invalid/snipeit/1",
                            "secondary": [],
                            "items": [],
                        },
                    },
                )
            )
            await session.commit()
        if not with_admin_key:
            return None
        plaintext, prefix, hashed = generate_api_key()
        async with factory() as session:
            await api_keys_repo.create(
                session,
                ApiKey(
                    name=E2E_ADMIN_KEY_NAME,
                    key_hash=hashed,
                    key_prefix=prefix,
                    scopes=["admin"],
                    allowed_printer_ids=[],
                    rate_limit_per_minute=10000,
                    enabled=True,
                ),
            )
        return plaintext
    finally:
        await engine.dispose()


def _write_key_file(path: Path, key: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(key)


# --- page printer, seeded sheets and the control path (Plan 4, Task 1) ---------------------------

E2E_PAGE_PRINTER_NAME = "Office page printer"
E2E_PAGE_PRINTER_SLUG = "office-page"
E2E_PAGE_TRAY = "main-tray"
# What the real HP CP1525N reports (spike #231): a default paper size, no per-tray media.
E2E_MEDIA_DEFAULT = "iso_a4_210x297mm"
E2E_CONTROL_PREFIX = "/__e2e/"
# Short probe interval: the hub learns of a state switch within about a second (default: 30 s).
E2E_PROBE_INTERVAL_S = "1"

TAPE_L4736 = "avery-zweckform-l4736rev"  # 4 x 12 = 48 cells
TAPE_L4731 = "avery-zweckform-l4731rev"  # 189 cells, the edge sheet
E2E_CUSTOM_TYPE_KEY = "e2e-custom-unknown-radius"


_TAPE_BACKENDS: list[Any] = []
"""The in-memory backends of the tape printers (``MockPrinterBackend``), in build order."""


class _TapeState(BaseModel):
    """Body of ``POST /__e2e/tape-printer/state``: at least one field.

    ``tape_runs_out_in``: the tape ends after this many more labels. ``door_open``: the cover
    is open (the polled printer reports ``doorOpen``, prints are refused) or closed again.
    """

    model_config = ConfigDict(extra="forbid")

    tape_runs_out_in: int | None = Field(default=None, ge=0, le=10_000)
    door_open: bool | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> _TapeState:
        if self.tape_runs_out_in is None and self.door_open is None:
            raise ValueError("set tape_runs_out_in or door_open")
        return self


def _tape_out_in(labels: int) -> None:
    for backend in _TAPE_BACKENDS:
        backend.tape_runs_out_after = len(backend.printed_images) + labels


def _set_door_open(open_: bool) -> None:
    """Open or close the cover: the status reports ``doorOpen``, every tape print is refused."""
    global _door_open
    _door_open = open_
    for backend in _TAPE_BACKENDS:
        backend._cover_open = open_


def _apply_tape_state(tape: _TapeState) -> None:
    if tape.tape_runs_out_in is not None:
        _tape_out_in(tape.tape_runs_out_in)
    if tape.door_open is not None:
        _set_door_open(tape.door_open)


def _new_tape() -> None:
    """A fresh tape in every tape printer: it no longer runs out, and it is not empty."""
    for backend in _TAPE_BACKENDS:
        backend.tape_runs_out_after = None
        backend._tape_empty = False


def _reset_tape_state() -> None:
    """``POST /__e2e/tape-printer/reset``: a fresh tape, and the cover closed."""
    _new_tape()
    _set_door_open(False)


def _new_fake() -> Any:
    from tests.helpers.fake_ipp_printer import FakeIppPrinter

    return FakeIppPrinter(media_sources=[E2E_PAGE_TRAY], media_default=E2E_MEDIA_DEFAULT)


class _PageState(BaseModel):
    """Body of ``POST /__e2e/page-printer/state``: every field optional, none unknown."""

    model_config = ConfigDict(extra="forbid")

    printer_state: int | None = None
    reasons: list[str] | None = None
    markers: list[dict[str, Any]] | None = None
    accepting_jobs: bool | None = None
    job_script: list[int] | None = None
    margins_hmm: int | None = Field(default=None, ge=0, le=5000)
    cancel_steps: int | None = Field(default=None, ge=0, le=20)
    media_default: str | None = Field(default=None, max_length=64)
    """A media keyword; ``""`` clears it (a real ``None`` means "leave unchanged")."""
    printer_uuid: str | None = Field(default=None, max_length=64)
    """The ``printer-uuid`` the printer reports (the identity the hub stores); ``""`` clears it."""


_RESET_KEEP = frozenset({"received", "_jobs", "_next_job_id"})


def _reset_fake(fake: Any) -> None:
    """Back to a fresh idle printer, in place: the running server keeps the same object."""
    fresh = _new_fake()
    for f in dataclasses.fields(fake):
        if f.name not in _RESET_KEEP:
            setattr(fake, f.name, getattr(fresh, f.name))
    fake.received.clear()


class _PersonNames(BaseModel):
    """Body of ``POST /__e2e/person-names``: which app's person switch, and its new value."""

    model_config = ConfigDict(extra="forbid")

    app: Literal["snipeit", "grocy"]
    show: bool


class _LocationState(BaseModel):
    """Body of ``POST /__e2e/location-state``: what the fake Snipe-IT location route answers."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["ok", "several", "notfound", "down", "too-broad"]
    truncated: bool = False
    extra_assets: int = Field(default=0, ge=0, le=1000)


class _SearchState(BaseModel):
    """Body of ``POST /__e2e/search-state``: which fakes fail their search, and how."""

    model_config = ConfigDict(extra="forbid")

    down: list[Literal["snipeit", "grocy", "spoolman", "kept"]]
    failure: Literal["timeout", "unreachable", "error"] = "timeout"


def reset_e2e_state() -> None:
    """Put the module-level state of the fakes back: location answer, assignees, image address.

    The person switches live in the settings store, which is the hub's (or a test's) own.
    """
    global _IMAGE_BASE, _CHORE_ASSIGNEE
    _set_location_state(_LocationState(state="ok"))
    _set_search_state(_SearchState(down=[]))
    _ASSIGNEES.clear()
    _ASSIGNEES.update(_DEFAULT_ASSIGNEES)
    _CHORE_ASSIGNEE = _DEFAULT_CHORE_ASSIGNEE
    _IMAGE_BASE = None
    _reset_paperless()


def _set_search_state(body: _SearchState) -> dict[str, Any]:
    global _SEARCH_FAILURE
    _SEARCH_DOWN.clear()
    _SEARCH_DOWN.update(body.down)
    _SEARCH_FAILURE = body.failure
    return {"down": sorted(_SEARCH_DOWN), "failure": _SEARCH_FAILURE}


def _set_location_state(body: _LocationState) -> dict[str, Any]:
    global _LOCATION_STATE, _LOCATION_TRUNCATED, _LOCATION_EXTRA_ASSETS
    _LOCATION_STATE, _LOCATION_TRUNCATED = body.state, body.truncated
    _LOCATION_EXTRA_ASSETS = body.extra_assets
    return {
        "state": _LOCATION_STATE,
        "truncated": _LOCATION_TRUNCATED,
        "extra_assets": _LOCATION_EXTRA_ASSETS,
    }


# --- Paperless: two fake servers, own token and own invented numbers each (1.9.0 P4, Task 30) ---

E2E_PAPERLESS_TOKEN = "e2e-paperless-token-" + "default" * 3
E2E_PAPERLESS_SECOND_TOKEN = "e2e-paperless-token-" + "second" * 3
E2E_PAPERLESS_THIRD_TOKEN = "e2e-paperless-token-" + "third" * 3
"""Invented tokens: each fake knows only its own; the others are refused."""

_PAPERLESS_FAKES: dict[str, Any] = {}
"""``default``, ``second`` and ``third``: the fakes, by name (``tests.helpers.fake_paperless``)."""
_PAPERLESS_SECOND_URL = ""
_PAPERLESS_THIRD_URL = ""
"""The third fake belongs to no connection when the hub starts: a spec adds one through the
settings page (``POST /__e2e/paperless-third`` says where it is and which token it takes)."""


def e2e_paperless_numbers() -> dict[str, set[int]]:
    """What each fake Paperless holds. ``default`` is the archive of the mockups: 237 numbers, gaps
    107, 112 and 118 to 121 below the highest number 460 (the hub holds it), 56 and 90 lost.
    ``second`` is a business archive with its own numbering, ``third`` a small one for the
    connection that a spec adds."""
    gaps = {107, 112, 118, 119, 120, 121}
    lost = {56, 90}
    default = set(range(1, 246)) - gaps - lost
    return {"default": default, "second": set(range(1, 812)), "third": set(range(1, 40))}


def start_fake_paperless(name: str, token: str, prefix: str | None = None) -> tuple[str, Any]:
    """Serve one fake Paperless on a loopback port from a daemon thread: (address, FakePaperless).

    Like ``start_fake_kept``: the thread has its own event loop, the address is needed before the
    hub's loop exists. Nothing but numbers is served.
    """
    from tests.helpers.fake_paperless import FakePaperless
    from tests.helpers.loopback_http import LoopbackHTTP, ServedRequest, ServedResponse

    fake = FakePaperless(token, e2e_paperless_numbers()[name], prefix=prefix)

    def handle(request: ServedRequest) -> ServedResponse:
        if fake.delay_s:
            # Late on purpose (a Paperless that hangs): the hub's timeout ends the call.
            time.sleep(fake.delay_s)
        status, headers, body = fake.answer(request.method, request.target, request.headers)
        return ServedResponse(
            status, {"Content-Type": headers.get("content-type", "application/json")}, body
        )

    ready = threading.Event()
    box: dict[str, int] = {}

    def serve() -> None:
        async def run() -> None:
            async with LoopbackHTTP(handle) as server:
                box["port"] = server.port
                ready.set()
                await asyncio.Event().wait()  # until the process ends (daemon thread)

        asyncio.run(run())

    threading.Thread(target=serve, name=f"e2e-fake-paperless-{name}", daemon=True).start()
    if not ready.wait(10):
        raise RuntimeError("the fake Paperless did not start")
    _PAPERLESS_FAKES[name] = fake
    return f"http://127.0.0.1:{box['port']}", fake


class _PaperlessState(BaseModel):
    """Body of ``POST /__e2e/paperless-state``: switch one fake Paperless down (or up again)."""

    model_config = ConfigDict(extra="forbid")

    connection: Literal["default", "second"] = "default"
    down: bool = False
    delay_s: float = Field(default=0.0, ge=0.0, le=60.0)
    """Every answer comes this late: past the connection's timeout the hub ends the call."""
    superuser: bool = True
    """``False``: the token's user does not see every document (``hidden_documents``)."""
    pad: int = Field(default=0, ge=0, le=5000)
    """This many more numbers above the highest one: an archive longer than one page of 1000 rows
    (the client then reads it in several requests). Reset by ``/__e2e/reset``."""


def _set_paperless_state(app: Any, body: _PaperlessState) -> dict[str, Any]:
    """Make a fake answer 503, late or as a user who does not see everything, and drop the hub
    cache (30 s) of its numbers: the next read meets it.

    Only the client cache goes: the last read kept for the numbers page while down stays. The
    attributes are read plainly: if the hub renames them this fails with the name in the error,
    instead of leaving the cache in place and a spec red for a reason nobody can see.
    """
    fake = _PAPERLESS_FAKES[body.connection]
    fake.down = body.down
    fake.delay_s = body.delay_s
    fake.superuser = body.superuser
    if body.pad:
        top = max(fake.numbers, default=0)
        fake.numbers |= set(range(top + 1, top + 1 + body.pad))
    client = app.state.paperless_connections._clients.get(body.connection)
    if client is not None:
        client._cached.clear()
    return {
        "connection": body.connection,
        "down": fake.down,
        "delay_s": fake.delay_s,
        "superuser": fake.superuser,
    }


def _reset_paperless() -> None:
    for name, fake in _PAPERLESS_FAKES.items():
        fake.reset(e2e_paperless_numbers()[name])


async def _seed_asn() -> None:
    """The second connection, the series, the hub's own numbers and one started ASN sheet.

    Runs before the hub lifespan, which reads the connections once at start. The hub holds what
    the mockups draw: 215 printed, never scanned (246 to 460, two sheets, 41 days old), two lost, a
    started ASN sheet with 40 free cells. Everything is invented.
    """
    from datetime import UTC, datetime, timedelta

    from app.config import get_settings
    from app.db.engine import async_session
    from app.models.asn import AsnReservation, AsnSeries, PaperlessConnection
    from app.repositories.write_lock import write_transaction
    from app.security.secret_box import secret_box_from_settings

    from tests.helpers.asn import tagged_sheet

    box = secret_box_from_settings(get_settings())
    # With ``E2E_FIXTURE_TIME`` (the screenshots) the age counts from that instant, so a page that
    # shows a date of these numbers shows the same one on every run.
    pinned = os.environ.get("E2E_FIXTURE_TIME")
    now = datetime.fromisoformat(pinned) if pinned else datetime.now(UTC)
    aged = now - timedelta(days=41)
    async with async_session() as session:
        second = PaperlessConnection(  # type: ignore[call-arg]
            slug="second",
            name="Business Paperless",
            url=_PAPERLESS_SECOND_URL,
            timeout=5.0,
            prefix="BIZ",
            stale_days=30,
        )
        second.set_token(box, E2E_PAPERLESS_SECOND_TOKEN)
        session.add(second)
        mine = AsnSeries(
            connection_id="default", name="Mine", marker="", range_from=1, range_to=9999, padding=5
        )
        shared = AsnSeries(
            connection_id="default",
            name="Shared",
            marker="GEM",
            range_from=20000,
            range_to=29999,
            padding=5,
        )
        invoices = AsnSeries(
            connection_id="second",
            name="Invoices",
            marker="",
            range_from=1,
            range_to=99999,
            padding=6,
        )
        session.add_all([mine, shared, invoices])
        await session.commit()
        await tagged_sheet(session, TAPE_L4731, marked=149, actor="sam")
        async with write_transaction(session):
            for number in range(246, 461):
                index = number - 246
                sheet_code, cell = (
                    ("L4731-0003", index + 1) if index < 189 else ("L4731-0002", index - 188)
                )
                session.add(
                    AsnReservation(
                        connection_id="default",
                        number=number,
                        series_id=mine.id,
                        state="printed",
                        sheet_code=sheet_code,
                        cell_no=cell,
                        state_changed_at=aged,
                    )
                )
            for number in (56, 90):
                session.add(
                    AsnReservation(
                        connection_id="default", number=number, series_id=mine.id, state="lost"
                    )
                )
            await session.commit()


class _KeptDelivery(BaseModel):
    """Body of ``POST /__e2e/kept-delivery``: one signed Kept label, every field optional."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Cordless drill", min_length=1, max_length=100)
    kind: str = Field(default="thing", pattern="^(thing|container|place)$")
    short_code: str = Field(default="K7D2QX", min_length=6, max_length=6)
    copies: int = Field(default=1, ge=1, le=10)
    test: bool = False


def _signed_kept_delivery(
    secret: bytes, body: _KeptDelivery, now: int
) -> tuple[bytes, dict[str, str]]:
    """The raw body and the headers of one delivery, signed the way Kept signs it.

    ``Kept-Signature`` is ``t=<now>,v1=HMAC-SHA256(secret, b"<now>." + raw body)``. The plaintext
    secret comes in as an argument: only the e2e app reads it, through the store's internal
    accessor; the sealed store never returns it through the API.
    """
    payload = {
        "event": "label.print",
        "kind": body.kind,
        "short_code": body.short_code,
        "name": body.name,
        "path": ["Home", "Workshop"],
        "copies": body.copies,
        "test": body.test,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    mac = hmac.new(secret, f"{now}.".encode() + raw, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "Kept-Signature": f"t={now},v1={mac}",
        "Kept-Delivery": str(uuid.uuid4()),
    }
    return raw, headers


def _fake_state(fake: Any) -> dict[str, Any]:
    return {
        "printer_state": fake.printer_state,
        "reasons": list(fake.reasons),
        "markers": [dict(m) for m in fake.markers],
        "accepting_jobs": fake.accepting_jobs,
        "job_script": list(fake.job_script),
        "margins_hmm": fake.margins_hmm,
        "cancel_steps": fake.cancel_steps,
        "media_default": fake.media_default,
        "printer_uuid": fake.printer_uuid,
        "media_sources": list(fake.media_sources),
    }


class E2EApp:
    """ASGI wrapper around the hub for the browser tests.

    - On ``lifespan.startup`` it first brings up the fake page printer, creates its printer row
      and the seed sheets, and only then lets the hub's own lifespan run (C4): the hub reads its
      enabled page printers once at startup, so the row has to exist before that.
    - It serves ``/__e2e/…`` itself, ahead of the hub's SPA catch-all (C5), so a GET never
      returns ``index.html``. These paths exist in this wrapper only, never in ``app.main``.
    """

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.fake = _new_fake()
        self.uri: str | None = None
        self._stop: Any = None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            await self._lifespan(scope, receive, send)
        elif scope["type"] == "http" and scope["path"].startswith(E2E_CONTROL_PREFIX):
            await self._control(scope, receive, send)
        else:
            await self.inner(scope, receive, send)

    async def _lifespan(self, scope: Any, receive: Any, send: Any) -> None:
        async def receive_with_setup() -> Any:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await self._setup()
            return message

        async def send_with_teardown(message: Any) -> None:
            if message["type"] in ("lifespan.shutdown.complete", "lifespan.shutdown.failed"):
                await self._teardown()
            await send(message)

        await self.inner(scope, receive_with_setup, send_with_teardown)

    async def _setup(self) -> None:
        import httpx
        from app.printer_backends.ipp.transport import GuardedTransport

        from tests.helpers.fake_ipp_printer import serve_on_loopback

        self.uri, self._stop = await serve_on_loopback(self.fake)
        # #353: the hub refuses loopback printers; the fake is the one exception here.
        app = getattr(self.inner, "_app", self.inner)
        app.state.ipp_transport_factory = lambda uri: (
            httpx.AsyncHTTPTransport() if uri == self.uri else GuardedTransport()
        )
        await _seed_page_printer_and_sheets(self.uri, app.state.ipp_transport_factory)
        await _seed_asn()
        await _pin_fixture_time()

    async def _teardown(self) -> None:
        if self._stop is not None:
            stop, self._stop = self._stop, None
            await stop()

    async def _resume_tape_printers(self) -> None:
        """Lift a pause an empty tape caused, so the next spec finds the printers ready."""
        app = getattr(self.inner, "_app", self.inner)
        queue = getattr(app.state, "print_queue", None)
        if queue is None:
            return
        for printer_id in list(getattr(queue, "_printers", {})):
            info = queue.pause_info(printer_id)
            if info is not None and info.source == "printer_error":
                await queue.resume_printer(printer_id)

    async def _kept_delivery(self, request: Request) -> Response:
        """Sign one Kept delivery with the webhook's current secret and post it to the hub itself.

        The answer carries the hub's status and its outcome word, never the secret or a header.
        """
        import httpx

        try:
            body = _KeptDelivery.model_validate(await request.json())
        except (ValueError, ValidationError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        app = getattr(self.inner, "_app", self.inner)
        candidates = app.state.kept_webhook_secrets.candidates()
        if not candidates:
            return JSONResponse({"error": "the Kept webhook has no secret yet"}, status_code=409)
        raw, headers = _signed_kept_delivery(candidates[0], body, int(time.time()))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.inner), base_url="http://localhost"
        ) as client:
            answer = await client.post("/api/v1/webhook/kept/label", content=raw, headers=headers)
        is_json = answer.headers.get("content-type", "").startswith("application/json")
        outcome = answer.json().get("outcome") if is_json else None
        return JSONResponse({"status": answer.status_code, "outcome": outcome})

    async def _person_names(self, request: Request) -> Response:
        """Switch ``integrations.<app>.show_person_names`` (Snipe-IT and Grocy have one)."""
        from app.db.engine import async_session
        from app.settings_store.registry import person_switch_key_of

        try:
            body = _PersonNames.model_validate(await request.json())
        except (ValueError, ValidationError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=422)
        store = getattr(self.inner, "_app", self.inner).state.settings_store
        async with async_session() as session:
            await store.set_many(session, {person_switch_key_of(body.app): body.show})
        return JSONResponse({"app": body.app, "show": body.show})

    async def _control(self, scope: Any, receive: Any, send: Any) -> None:
        request = Request(scope, receive)
        path = request.url.path.rstrip("/")
        method = request.method
        response: Response
        if path == "/__e2e/page-printer" and method == "GET":
            response = JSONResponse({"uri": self.uri, "state": _fake_state(self.fake)})
        elif path == "/__e2e/page-printer/state" and method == "POST":
            try:
                body = _PageState.model_validate(await request.json())
            except (ValueError, ValidationError) as exc:
                response = JSONResponse({"error": str(exc)}, status_code=422)
            else:
                for name, value in body.model_dump(exclude_none=True).items():
                    clearable = name in ("media_default", "printer_uuid")
                    setattr(self.fake, name, value or None if clearable else value)
                response = JSONResponse({"uri": self.uri, "state": _fake_state(self.fake)})
        elif path == "/__e2e/page-printer/reset" and method == "POST":
            _reset_fake(self.fake)
            response = JSONResponse({"uri": self.uri, "state": _fake_state(self.fake)})
        elif path == "/__e2e/tray-loading/reset" and method == "POST":
            # #350: how the trays take paper, back to unset (a spec that answered the guided test).
            from app.db.engine import async_session
            from app.models.printer_tray_loading import PrinterTrayLoading
            from sqlalchemy import delete

            async with async_session() as session:
                result = await session.execute(delete(PrinterTrayLoading))
                await session.commit()
            response = JSONResponse({"removed": getattr(result, "rowcount", 0)})
        elif path == "/__e2e/lookup/state" and method == "POST":
            # The fake sources rename their item: a refresh of an inbox line then finds a change.
            global _LOOKUP_SUFFIX
            try:
                _LOOKUP_SUFFIX = str((await request.json()).get("suffix", ""))[:40]
            except (ValueError, AttributeError):
                response = JSONResponse({"error": "send {suffix}"}, status_code=422)
            else:
                response = JSONResponse({"suffix": _LOOKUP_SUFFIX})
        elif path == "/__e2e/lookup/reset" and method == "POST":
            _LOOKUP_SUFFIX = ""
            _set_location_state(_LocationState(state="ok"))
            _set_search_state(_SearchState(down=[]))
            response = JSONResponse({"suffix": _LOOKUP_SUFFIX})
        elif path == "/__e2e/tape-printer/state" and method == "POST":
            try:
                tape = _TapeState.model_validate(await request.json())
            except (ValueError, ValidationError) as exc:
                response = JSONResponse({"error": str(exc)}, status_code=422)
            else:
                _apply_tape_state(tape)
                response = JSONResponse({"backends": len(_TAPE_BACKENDS)})
        elif path == "/__e2e/tape-printer/reset" and method == "POST":
            _reset_tape_state()
            await self._resume_tape_printers()
            response = JSONResponse({"backends": len(_TAPE_BACKENDS)})
        elif path == "/__e2e/person-names" and method == "POST":
            response = await self._person_names(request)
        elif path == "/__e2e/location-state" and method == "POST":
            try:
                response = JSONResponse(
                    _set_location_state(_LocationState.model_validate(await request.json()))
                )
            except (ValueError, ValidationError) as exc:
                response = JSONResponse({"error": str(exc)}, status_code=422)
        elif path == "/__e2e/search-state" and method == "POST":
            try:
                response = JSONResponse(
                    _set_search_state(_SearchState.model_validate(await request.json()))
                )
            except (ValueError, ValidationError) as exc:
                response = JSONResponse({"error": str(exc)}, status_code=422)
        elif path == "/__e2e/paperless-state" and method == "POST":
            try:
                state = _PaperlessState.model_validate(await request.json())
            except (ValueError, ValidationError) as exc:
                response = JSONResponse({"error": str(exc)}, status_code=422)
            else:
                response = JSONResponse(
                    _set_paperless_state(getattr(self.inner, "_app", self.inner), state)
                )
        elif path == "/__e2e/paperless-third" and method == "POST":
            response = JSONResponse(
                {"url": _PAPERLESS_THIRD_URL, "token": E2E_PAPERLESS_THIRD_TOKEN}
            )
        elif path == "/__e2e/paperless-reset" and method == "POST":
            _reset_paperless()
            response = JSONResponse({"reset": sorted(_PAPERLESS_FAKES)})
        elif path == "/__e2e/kept-delivery" and method == "POST":
            response = await self._kept_delivery(request)
        else:
            response = JSONResponse({"error": "unknown control path"}, status_code=404)
        await response(scope, receive, send)


async def _seed_page_printer_and_sheets(uri: str, transport_factory: Any) -> None:
    """Create the page printer row and the seed sheets; the order of the sheets is fixed."""
    from app.db.engine import async_session
    from app.models.sheet import SheetCell
    from app.schemas.printer_admin import PrinterCreatePayload
    from app.seed.sheet_seed import run_sheet_seed
    from app.services.printer_admin_service import PrinterAdminService
    from app.sheets import sheet_service, type_service
    from app.sheets.geometry import Geometry
    from app.sheets.sheet_service import MarkedCell
    from sqlalchemy import update
    from sqlmodel import col

    async with async_session() as session:
        # After the two tape printers (created_at order): ``usable[0]`` stays Workshop PT-P750W.
        service = PrinterAdminService(session, "e2e", ipp_transport_factory=transport_factory)
        await service.create_printer(
            PrinterCreatePayload.model_validate(
                {
                    "name": E2E_PAGE_PRINTER_NAME,
                    "slug": E2E_PAGE_PRINTER_SLUG,
                    "backend": "ipp",
                    "connection": {"uri": uri, "tls_verify": True},
                    "trays": [
                        {
                            "key": E2E_PAGE_TRAY,
                            "label": "Main tray",
                            "load_hint": "written side down, top edge first",
                            "is_default": True,
                        },
                        {"key": "auto", "label": "Automatic"},
                    ],
                }
            )
        )
        # Last, so every list keeps the first three printers where they were.
        await service.create_printer(PrinterCreatePayload.model_validate(E2E_POLLED_TAPE_PRINTER))

    # The 1.7.x seeder: 1.8.0 inserts no types on start (ADR 0060), so the demo hub starts as an
    # upgraded installation; the lifespan's catalog step then gives these types their provenance.
    await run_sheet_seed(async_session)

    def marks(numbers: range, purpose: Any) -> list[MarkedCell]:
        return [MarkedCell(n, purpose(n)) for n in numbers]

    async def _mk_sheet(
        session: Any, type_key: str, used: range, purpose: Callable[[int], str]
    ) -> Any:
        """A sheet of *type_key* with the cells *used* marked, written by ``purpose``."""
        return await sheet_service.create_sheet(
            session,
            type_key=type_key,
            version=None,
            used_cells=marks(used, purpose),
            note=None,
            actor="sam",
        )

    def item(n: int) -> str:
        return f"item {n}"

    async with async_session() as session:
        # 1. L4736-0001: 17 of 48 cells used.
        await _mk_sheet(session, TAPE_L4736, range(1, 18), item)
        # 2. L4736-0002: full.
        await _mk_sheet(session, TAPE_L4736, range(1, 49), item)
        # 3. L4736-0003: discarded.
        discarded = await _mk_sheet(session, TAPE_L4736, range(1, 4), item)
        await sheet_service.discard_sheet(session, discarded.code, actor="sam")
        # 4. L4731-0001: the 189-cell edge sheet, 120 used, every purpose 120 characters long.
        await _mk_sheet(
            session,
            TAPE_L4731,
            range(1, 121),
            lambda n: f"cell {n:03d} " + "a" * (120 - len(f"cell {n:03d} ")),
        )
        # 5./6. L4736-0004 and L4736-0005: no free cell, the last two wait for confirmation
        #    (resolve all, #282). Full, so the default lists and the picker keep their sheets.
        #    Two: the sheets spec resolves one, the short-viewport spec needs its own.
        for _ in range(2):
            waiting = await _mk_sheet(session, TAPE_L4736, range(1, 49), item)
            await session.execute(
                update(SheetCell)
                .where(col(SheetCell.sheet_id) == waiting.id, col(SheetCell.cell_no).in_((47, 48)))
                .values(state="unconfirmed", source="grocy", purpose=None, marked_by_hand=False)
            )
            await session.commit()
        # A custom type whose corner radius is unknown (the "measure it" case).
        await type_service.create_type(
            session,
            type_service.TypeFields(
                key=E2E_CUSTOM_TYPE_KEY,
                prefix="E2ECUSTOM",
                vendor="E2E Labels",
                product_codes=["E2E-3x4"],
                description="Custom type, corner radius unknown",
                allow_qr=None,
            ),
            Geometry(
                page_size="A4",
                page_w=21000,
                page_h=29700,
                label_w=6000,
                label_h=4000,
                cols=3,
                rows=4,
                pitch_x=6500,
                pitch_y=4500,
                margin_top=1500,
                margin_left=1500,
                corner_radius=None,
                shape="rectangle",
            ),
            actor="sam",
        )


# Tables whose rows the seeding creates and whose timestamps a page can show.
_FIXTURE_TIME_TABLES = ("jobs", "sheets", "sheet_cells", "sheet_types", "sheet_type_versions")


async def _pin_fixture_time() -> None:
    """Rewrite the timestamps of the seeded rows to ``E2E_FIXTURE_TIME`` (a no-op when unset)."""
    raw = os.environ.get("E2E_FIXTURE_TIME")
    if not raw:
        return
    from datetime import UTC, datetime

    from app.db.engine import async_session
    from sqlalchemy import DateTime, update
    from sqlmodel import SQLModel

    instant = datetime.fromisoformat(raw)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    async with async_session() as session:
        for name in _FIXTURE_TIME_TABLES:
            table = SQLModel.metadata.tables[name]
            for column in table.columns:
                if isinstance(column.type, DateTime):
                    await session.execute(
                        update(table).where(column.is_not(None)).values({column.name: instant})
                    )
        await session.commit()


def register_e2e_integrations(image_base: str) -> None:
    """Register the fakes (and the real Kept plugin) in the now empty integration registry.

    ``image_base`` is the fake image server the fakes of Snipe-IT and Grocy fetch pictures from.
    """
    from app.integrations.kept.plugin import KeptPlugin
    from app.integrations.registry import IntegrationRegistry

    class _GateKept(KeptPlugin):
        """The real Kept plugin, whose search ``POST /__e2e/search-state`` can fail too."""

        async def search(self, query: str, *, offset: int, limit: int) -> Any:
            _gate_search(self.name)
            return await super().search(query, offset=offset, limit=limit)

        async def search_until(
            self, query: str, *, offset: int, limit: int, deadline: float | None
        ) -> Any:
            _gate_search(self.name)
            return await super().search_until(query, offset=offset, limit=limit, deadline=deadline)

    global _IMAGE_BASE
    _IMAGE_BASE = image_base
    IntegrationRegistry.register(_FakeSnipeIt("snipeit", "Snipe-IT"))
    IntegrationRegistry.register(_FakeGrocy("grocy", "Grocy"))
    IntegrationRegistry.register(_FakeSpoolman("spoolman", "Spoolman"))
    # Kept is the real plugin: lookup, search, details and pictures run against the fake over HTTP.
    IntegrationRegistry.register(_GateKept())


def build_e2e_app() -> ASGIApp:
    """Build the app against a fresh temp database; see the module docstring."""
    workdir = Path(tempfile.mkdtemp(prefix="lph-e2e-"))
    bootstrap, key_file = _prepare_environment(workdir)

    # Imported only now: ``app.main`` and ``app.db.engine`` read the settings at import time.
    from app.config import get_settings

    get_settings.cache_clear()
    database_url = os.environ["LABELYARD_DATABASE_URL"]
    _migrate(database_url)
    admin_key = asyncio.run(_seed(database_url, with_admin_key=not bootstrap))

    import app.main as main_module
    from app.integrations.registry import IntegrationRegistry
    from app.printer_backends.mock_backend import MockPrinterBackend
    from app.services.backend_router import BackendRouter

    # The database is migrated above; the lifespan's own run would use alembic.ini's path.
    async def _already_migrated() -> None:
        return None

    rebind(main_module, "run_migrations", _already_migrated)

    # No printer is reachable: every configured printer gets the in-memory backend. They are
    # kept, so ``/__e2e/tape-printer/state`` can let their tape run out (#277).
    def _mock_backend(cfg: Any) -> MockPrinterBackend:
        # The QL fixture printer holds 62 mm endless (the swatch label, #346); the PT ones 24 mm.
        tape = 62 if getattr(cfg, "backend", None) == "brother_ql" else 24
        backend = MockPrinterBackend(loaded_tape_mm=tape)
        _TAPE_BACKENDS.append(backend)
        return backend

    BackendRouter._build_one = staticmethod(_mock_backend)  # type: ignore[method-assign]
    # The polled tape printer (263-29): the runtime and the status probe ask these, not the network.
    from app.services import printer_runtime
    from app.services.producers import status_probe_producer

    rebind(printer_runtime, "query_model_pjl", _fake_model_pjl)
    rebind(status_probe_producer, "query_preflight", _fake_preflight)
    rebind(status_probe_producer, "query_identity", _fake_identity)
    IntegrationRegistry.clear()  # importing app.main discovered the real plugins
    from tests.helpers.fake_image_server import start_fake_image_server

    # Lives as long as the process: the fakes fetch their pictures from it.
    register_e2e_integrations(start_fake_image_server().base_url)

    if key_file is not None:
        key = os.environ["LABELYARD_BOOTSTRAP_ADMIN_KEY"] if bootstrap else admin_key
        assert key is not None
        _write_key_file(key_file, key)
    return E2EApp(main_module.create_app())


_APP: ASGIApp | None = None


def __getattr__(name: str) -> ASGIApp:
    """``tests.e2e_app:app`` is built on first access, not at import.

    Building the app writes ``os.environ``, clears the settings cache and patches
    ``app.main`` and the backend router. A unit test that only imports the helpers above
    (``test_e2e_page_state``) must not change the process, so only the server entry point
    (``uvicorn tests.e2e_app:app``), which reads the attribute, pays for it.
    """
    global _APP
    if name != "app":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if _APP is None:
        _APP = build_e2e_app()
    return _APP
