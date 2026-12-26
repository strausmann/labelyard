# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The person-names guard (1.9.0 P4 Task 8b, #244, ADR 0080, spec 6.2).

Every DTO the hub builds from an integration's data is registered here in ``GUARDED_DTOS`` as a
``(name, builder)`` pair, ``name`` being ``<app>.<surface>``. The builders run against invented
upstreams in which a person, ``Zed Canary``, sits in every field that can name one (an asset's
assignee, a location's manager, a Kept thing's owner and borrower, a photo's uploader). With the
person switch off the canary must appear in no answer, no log line and no exception text.

A later task that adds a DTO with upstream data appends a builder here; the route test at the
bottom fails while a response model of the lookup routes is missing (it reads the real route
registration, not a list).
"""

from __future__ import annotations

import importlib.metadata
import json
import logging
import re
import traceback
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx
import pytest
import respx
from app.api.routes.lookup import _label_data_to_result
from app.api.webhook_call_log import RECORDED_PATHS, _projected_payload
from app.config import get_settings
from app.inbox.lookup import lookup_snapshot
from app.inbox.sources import RULE_SOURCES, declared_properties
from app.integrations.base import IntegrationPlugin
from app.integrations.grocy.plugin import GrocyPlugin
from app.integrations.kept.plugin import KeptPlugin
from app.integrations.registry import IntegrationRegistry
from app.integrations.snipeit.plugin import SnipeITPlugin
from app.integrations.spoolman.plugin import SpoolmanPlugin
from app.schemas.grocy_object import GrocyBatteryResult, GrocyChoreResult
from app.schemas.label_data import LabelData
from app.schemas.lookup import (
    Fact,
    ItemDetails,
    LocationAssetsPage,
    LookupHit,
    LookupPage,
    LookupResult,
)
from app.schemas.print_request import RawLabelData
from app.services.errors import AmbiguousLookupError
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService
from app.services.search_service import search_all
from app.settings_store.registry import person_switch_key
from pydantic import BaseModel

from tests.helpers import fake_kept
from tests.helpers.fake_kept import BOX_CODE, DRILL_CODE, SHELF_CODE, FakeKept
from tests.helpers.routes import iter_api_routes
from tests.unit.integrations._bound import bound

CANARY = "Zed Canary"
#: Every part of the canary person a leak could carry on its own (I1): the first and the last
#: name, the user name and the e-mail's local part, matched as whole words and case-sensitive so
#: that the lower-case ``canary`` in invented keys and addresses does not count. The person's
#: numeric id (9) is left out: a bare number occurs in ids, counts and dates of any answer.
CANARY_PARTS = ("Zed", "Canary", "zcanary", "zed.canary", "2031-07-19", "19.07.2031")
_CANARY_RE = re.compile("|".join(rf"(?<![\w.]){re.escape(p)}(?![\w])" for p in CANARY_PARTS))
#: A text a sender put into Kept's free ``params``: kept as sent, by design (M2, ADR 0080 rule 7).
SENT_TEXT = "Ida Sent"
SNIPE = "https://snipe-guard.example.invalid"
GROCY = "https://grocy-guard.example.invalid"
SPOOL = "https://spool-guard.example.invalid"
SWITCH = "integrations.snipeit.show_person_names"

pytestmark = pytest.mark.asyncio

assert fake_kept.OWNER == CANARY, "the fake Kept must carry the same canary"


def _plugin_classes() -> dict[str, type[Any]]:
    """The bundled and installed plugins, from the entry points (not from the registry state)."""
    found: dict[str, type[Any]] = {}
    for ep in importlib.metadata.entry_points(group="label_hub.integrations"):
        cls = ep.load()
        found[cls.name] = cls
    return found


#: The integrations that declare a person fact (``person_fact_keys``): only they get a switch.
PERSON_FACT_APPS: frozenset[str] = frozenset(
    name for name, cls in _plugin_classes().items() if getattr(cls, "person_fact_keys", None)
)


# -- the invented upstreams ---------------------------------------------------------------

_PERSON = {
    "id": 9,
    "name": CANARY,
    "username": "zcanary",
    "first_name": "Zed",
    "last_name": "Canary",
    "email": "zed.canary@example.invalid",
    "type": "user",
}


def _asset(i: int) -> dict[str, Any]:
    return {
        "id": i,
        "name": f"Laptop {i}",
        "asset_tag": f"AT-{i}",
        "serial": f"SN-{i}",
        "model": {"id": 1, "name": "ThinkPad X1"},
        "status_label": {"id": 4, "name": "Deployed", "status_meta": "deployed"},
        "assigned_to": dict(_PERSON),
        "created_by": dict(_PERSON),
        # When the canary person got the asset: part of the person, masked with the name.
        "last_checkout": {"datetime": "2031-07-19 08:09:10", "formatted": "19.07.2031"},
        "location": {"id": 5, "name": "SH-A"},
        "rtd_location": {"id": 6, "name": "Store room"},
        "purchase_cost": "10.00",
        "notes": "",
        "image": "",
    }


_LOCATION = {
    "id": 5,
    "name": "SH-5 - Shelf five",
    "parent": {"id": 1, "name": "Cellar"},
    "manager": dict(_PERSON),
    "assets_count": 2,
    "image": "",
}


def _listed(rows: list[dict[str, Any]], params: httpx.QueryParams) -> httpx.Response:
    """A list answer: ``search=`` matches every row (as if through the person in it), a field
    ``filter`` matches the named fields only."""
    if "filter" in params:
        wanted = json.loads(params["filter"])
        rows = [
            r
            for r in rows
            if any(str(v).casefold() in str(r.get(k) or "").casefold() for k, v in wanted.items())
        ]
    return httpx.Response(200, json={"total": len(rows), "rows": rows})


def _snipe(request: httpx.Request) -> httpx.Response:
    assert request.method == "GET"
    path = request.url.path
    if path == "/api/v1/hardware/bytag/AT-1":
        return httpx.Response(200, json=_asset(1))
    if path == "/api/v1/hardware/bytag/BROKEN":
        return httpx.Response(500, json={"messages": f"failed for {CANARY}"})
    if path == "/api/v1/locations/5":
        return httpx.Response(200, json=_LOCATION)
    if path == "/api/v1/locations" and request.url.params.get("search") == "DUP":
        # Two locations of one code, each with the canary as its manager (Task 10).
        twins = [{**_LOCATION, "id": 21, "name": "DUP"}, {**_LOCATION, "id": 22, "name": "DUP - 2"}]
        return httpx.Response(200, json={"total": 2, "rows": twins})
    if path == "/api/v1/locations":
        return _listed([_LOCATION], request.url.params)
    if path == "/api/v1/hardware":
        return _listed([_asset(1), _asset(2)], request.url.params)
    return httpx.Response(404, json={"messages": f"no asset of {CANARY}"})


def _grocy(router: respx.MockRouter) -> None:
    # A product with the canary in every free field a product has (user field, description, a
    # barcode note, the group's description): none of them is a person field, none may be read.
    router.get(f"{GROCY}/api/stock/products/7").respond(
        200,
        json={
            "product": {
                "id": 7,
                "name": "Oat Flakes",
                "product_group_id": 3,
                "default_best_before_days": 30,
                "description": f"bought by {CANARY}",
                "userfields": {"owner": CANARY},
            },
            "location": {"id": 2, "name": "Pantry"},
            "stock_amount": 2,
            "quantity_unit_stock": {"name": "Pack", "name_plural": "Packs"},
            "product_barcodes": [{"barcode": "4001234567890", "note": CANARY}],
        },
    )
    router.get(f"{GROCY}/api/objects/product_groups/3").respond(
        200, json={"name": "Breakfast", "description": CANARY}
    )
    router.get(f"{GROCY}/api/stock/products/by-barcode/BROKEN").respond(
        500, json={"error_message": f"failed for {CANARY}"}
    )
    router.get(f"{GROCY}/api/stock/products/by-barcode/NOPE").respond(
        400, json={"error_message": "no such barcode"}
    )
    router.get(f"{GROCY}/api/objects/products/7").respond(
        200, json={"id": 7, "name": "Oat Flakes", "description": CANARY}
    )
    router.get(f"{GROCY}/api/batteries/4").respond(
        200, json={"battery": {"name": "Smoke Alarm"}, "charge_cycles_count": 2}
    )
    router.get(f"{GROCY}/api/chores/7").respond(
        200,
        json={
            "chore": {"name": "Water Plants"},
            "next_execution_assigned_user": {
                "id": 9,
                "username": "zcanary",
                "display_name": CANARY,
                "first_name": "Zed",
                "last_name": "Canary",
            },
        },
    )


def _spoolman(router: respx.MockRouter) -> None:
    # The comment and the extra fields of a spool are free text a person wrote: never read.
    router.get(f"{SPOOL}/api/v1/spool/3").respond(
        200,
        json={
            "id": 3,
            "filament": {
                "name": "PLA",
                "material": "PLA",
                "color_hex": "ff0000",
                "vendor": {"name": "Acme"},
                "comment": f"ordered by {CANARY}",
            },
            "remaining_weight": 100.0,
            "comment": f"belongs to {CANARY}",
            "extra": {"owner": CANARY},
        },
    )
    router.get(f"{SPOOL}/api/v1/spool/500").respond(500, json={"message": f"failed for {CANARY}"})


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.MockRouter]:
    """Snipe-IT, Kept and Grocy answered by invented upstreams; the real plugins, switch off."""
    monkeypatch.setenv("LABELYARD_SNIPEIT_URL", SNIPE)
    monkeypatch.setenv("LABELYARD_SNIPEIT_API_KEY", "snipe-guard-key")
    monkeypatch.setenv("LABELYARD_KEPT_URL", fake_kept.BASE)
    monkeypatch.setenv("LABELYARD_KEPT_TOKEN", fake_kept.TOKEN)
    monkeypatch.setenv("LABELYARD_GROCY_URL", GROCY)
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", "grocy-guard-key")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", SPOOL)
    get_settings.cache_clear()
    saved = IntegrationRegistry.all()
    IntegrationRegistry.clear()
    IntegrationRegistry.register(bound(SnipeITPlugin))
    IntegrationRegistry.register(bound(KeptPlugin))
    IntegrationRegistry.register(bound(GrocyPlugin))
    IntegrationRegistry.register(bound(SpoolmanPlugin))
    with respx.mock(assert_all_called=False) as router:
        router.route(host="snipe-guard.example.invalid").mock(side_effect=_snipe)
        FakeKept(router)
        _grocy(router)
        _spoolman(router)
        yield router
    IntegrationRegistry.clear()
    for plugin in saved.values():
        IntegrationRegistry.register(plugin)
    get_settings.cache_clear()


# -- the builders -------------------------------------------------------------------------

Builder = Callable[[], Awaitable[list[object]]]
_lookup = AppLookupService()


async def _errors(*calls: Callable[[], Awaitable[object]]) -> list[object]:
    """The text of every exception the calls raise, with its chain and traceback."""
    texts: list[object] = []
    for call in calls:
        try:
            await call()
        except Exception as exc:
            texts.append("".join(traceback.format_exception(exc)))
    return texts


async def _snipe_details() -> list[object]:
    return [await _lookup.details("snipeit", "AT-1"), await _lookup.details("snipeit", "loc:5")]


async def _search(app: str, query: str) -> list[object]:
    found = await _lookup.search(app, query, offset=0, limit=10)
    return [
        LookupPage(app=app, items=list(found.hits), page=1, page_size=10, total=found.total)  # type: ignore[arg-type]
    ]


async def _aggregate(app: str, query: str) -> list[object]:
    return [await search_all(query, 5, frozenset({app}))]


async def _label(app: str, identifier: str) -> list[object]:
    data = await _lookup.lookup(app, identifier)
    return [data, data.model_dump(mode="json"), _label_data_to_result(app, identifier, data)]  # type: ignore[arg-type]


async def _snapshot(app: str, identifier: str) -> list[object]:
    return [await lookup_snapshot(_lookup, app, identifier, BatchDeadline(10.0))]


async def _location_assets() -> list[object]:
    """The assets at a location (Task 10), with and without the sub-locations."""
    out: list[object] = []
    for sub in (False, True):
        found = await _lookup.location_assets(
            "snipeit", "SH-5", offset=0, limit=10, include_sublocations=sub
        )
        out.append(
            LocationAssetsPage(
                location=found.location,
                sublocations=found.sublocations,
                items=found.hits,
                page=1,
                page_size=10,
                total=found.total,
                truncated=found.truncated,
            )
        )
    return out


async def _location_candidates() -> list[object]:
    """The candidate list of an ambiguous code (Task 10) and the errors of the new route."""
    try:
        await _lookup.location_assets(
            "snipeit", "DUP", offset=0, limit=10, include_sublocations=False
        )
    except AmbiguousLookupError as exc:
        found: list[object] = [exc.candidates, exc.total, exc.detail()]
    else:
        raise AssertionError("DUP must be ambiguous")
    found += await _errors(
        lambda: _lookup.location_assets(
            "snipeit", "NOPE", offset=0, limit=10, include_sublocations=True
        )
    )
    return found


def _kept_delivery() -> dict[str, Any]:
    """A label delivery of Kept with every person field Kept could send set to the canary."""
    return {
        "event": "label.print",
        "kind": "thing",
        "short_code": DRILL_CODE,
        "name": "Cordless Drill",
        "path": ["Garage", "Shelf 2"],
        "location": {"name": "Home", "owner": CANARY},
        "copies": 1,
        "details": {
            "type": "tool",
            "brand": "Acme",
            "tags": ["power"],
            "owner": CANARY,
            "borrower": CANARY,
            "belongsTo": {"displayName": CANARY},
            "loanLine": {"counterpartyName": CANARY},
        },
        "owner": CANARY,
        "borrower": CANARY,
        "uploader": {"displayName": CANARY},
        "createdBy": {"displayName": CANARY},
    }


async def _kept_rule_properties() -> list[object]:
    source = RULE_SOURCES["kept"]
    raw = source.extract_properties(_kept_delivery())
    return [raw, declared_properties(source, raw)]


#: Person fields a sender could add to any webhook body; none of them is declared by a schema.
_PERSON_EXTRAS: dict[str, Any] = {
    "owner": CANARY,
    "user": {"name": CANARY, "first_name": "Zed", "last_name": "Canary"},
    "assigned_to": CANARY,
    "created_by": {"username": "zcanary", "email": "zed.canary@example.invalid"},
}

#: A valid body per recorded webhook route, with the person extras at the top and one level down.
_CALL_LOG_BODIES: dict[str, dict[str, Any]] = {
    "/api/v1/webhook/grocy/label": {"product": "Oat milk", "grocycode": "grcy:p:12"},
    "/api/v1/webhook/grocy": {"product_id": "12", "type": "stock_added", "quantity": 2.0},
    "/api/v1/webhook/spoolman": {"spool_id": "3", "type": "updated", "quantity": 851.0},
    "/api/v1/inbox/items": {"items": [{"lookup": {"app": "snipeit", "identifier": "AT-1"}}]},
}


def _call_log(path: str, body: dict[str, Any]) -> list[object]:
    route = RECORDED_PATHS[path]
    raw = json.dumps(body).encode()
    return [_projected_payload(raw, route, keyed=True), _projected_payload(raw, route, keyed=False)]


async def _kept_call_log() -> list[object]:
    return _call_log("/api/v1/webhook/kept/label", _kept_delivery())


async def _other_call_logs() -> list[object]:
    """The call-log projection of every other recorded route, with the person extras added."""
    out: list[object] = []
    for path, body in _CALL_LOG_BODIES.items():
        out += _call_log(path, {**body, **_PERSON_EXTRAS, "nested": dict(_PERSON_EXTRAS)})
    return out


async def _kept_rule_preview() -> list[object]:
    preview = RULE_SOURCES["kept"].preview
    assert preview is not None
    result = preview(_kept_delivery(), None, None)
    return [result.label, list(result.lines or ())]


async def _grocy_objects() -> list[object]:
    return [await _lookup.grocy_battery("4"), await _lookup.grocy_chore("7")]


GUARDED_DTOS: list[tuple[str, Builder]] = [
    # Snipe-IT: the integration with a person fact (assigned to).
    ("snipeit.details", _snipe_details),
    ("snipeit.search", lambda: _search("snipeit", "")),
    ("snipeit.search_by_person", lambda: _search("snipeit", CANARY)),
    ("snipeit.aggregate", lambda: _aggregate("snipeit", "laptop")),
    ("snipeit.aggregate_by_person", lambda: _aggregate("snipeit", CANARY)),
    ("snipeit.exact_hit", lambda: _aggregate("snipeit", "AT-1")),
    ("snipeit.location_assets", _location_assets),
    ("snipeit.location_candidates", _location_candidates),
    ("snipeit.label", lambda: _label("snipeit", "AT-1")),
    ("snipeit.location_label", lambda: _label("snipeit", "loc:5")),
    ("snipeit.inbox_snapshot", lambda: _snapshot("snipeit", "AT-1")),
    (
        "snipeit.errors",
        lambda: _errors(
            lambda: _lookup.details("snipeit", "BROKEN"),
            lambda: _lookup.details("snipeit", "NOPE"),
            lambda: _lookup.lookup("snipeit", "BROKEN"),
        ),
    ),
    # Kept: no person fact at all, but its upstream carries owner, borrower and uploader.
    (
        "kept.details",
        lambda: _many(
            _lookup.details("kept", BOX_CODE),
            _lookup.details("kept", DRILL_CODE),
            _lookup.details("kept", SHELF_CODE),
        ),
    ),
    ("kept.thing_hits", lambda: _search("kept", "")),
    ("kept.place_hits", lambda: _search("kept", "shelf")),
    ("kept.search_by_person", lambda: _search("kept", CANARY)),
    ("kept.aggregate", lambda: _aggregate("kept", "drill")),
    ("kept.exact_hit", lambda: _aggregate("kept", BOX_CODE)),
    ("kept.label_facts", lambda: _label("kept", BOX_CODE)),
    ("kept.place_label_facts", lambda: _label("kept", SHELF_CODE)),
    ("kept.inbox_snapshot", lambda: _snapshot("kept", DRILL_CODE)),
    ("kept.rule_properties", _kept_rule_properties),
    ("kept.webhook_call_log", _kept_call_log),
    ("kept.rule_preview", _kept_rule_preview),
    (
        "kept.errors",
        lambda: _errors(
            lambda: _lookup.details("kept", "ZZZZZ2"),
            lambda: _lookup.lookup("kept", "ZZZZZ2"),
        ),
    ),
    # Grocy: the assigned user of a chore is a person fact (maintainer decision 2026-12-22).
    ("grocy.objects", _grocy_objects),
    (
        "grocy.errors",
        lambda: _errors(lambda: _lookup.grocy_chore("99"), lambda: _lookup.grocy_battery("99")),
    ),
    # Grocy product details: a product names no person, whatever its free fields carry.
    ("grocy.details", lambda: _many(_lookup.details("grocy", "7"), _lookup.lookup("grocy", "7"))),
    (
        "grocy.details_errors",
        lambda: _errors(
            lambda: _lookup.details("grocy", "BROKEN"), lambda: _lookup.details("grocy", "NOPE")
        ),
    ),
    # Spoolman: no person fact at all, but a spool's comment and extra fields are free text.
    (
        "spoolman.details",
        lambda: _many(_lookup.details("spoolman", "3"), _lookup.lookup("spoolman", "3")),
    ),
    ("spoolman.label", lambda: _label("spoolman", "3")),
    (
        "spoolman.errors",
        lambda: _errors(
            lambda: _lookup.details("spoolman", "500"), lambda: _lookup.details("spoolman", "9")
        ),
    ),
    # The call log of every other recorded webhook route (I3): grocy/label, grocy, spoolman,
    # inbox/items; listed under Grocy, whose payloads they mostly are.
    ("grocy.webhook_call_logs", _other_call_logs),
]


async def _many(*calls: Awaitable[object]) -> list[object]:
    return [await c for c in calls]


def _apps(entries: list[tuple[str, Builder]]) -> set[str]:
    return {name.partition(".")[0] for name, _ in entries}


def _text(value: object) -> str:
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str, ensure_ascii=False)


def _models(value: object) -> Iterator[BaseModel]:
    """Every model instance inside ``value`` (nested fields, lists, dicts, tuples)."""
    if isinstance(value, BaseModel):
        yield value
        for name in type(value).model_fields:
            yield from _models(getattr(value, name))
    elif isinstance(value, list | tuple | set):
        for item in value:
            yield from _models(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _models(item)


def person_fact_problems(app: str, plugin: object, outputs: list[object]) -> list[str]:
    """Why a ``person: true`` fact of ``app`` is not covered by a switch (empty: it is)."""
    problems: list[str] = []
    declared: frozenset[str] = getattr(plugin, "person_fact_keys", frozenset())
    for model in (m for out in outputs for m in _models(out)):
        if isinstance(model, Fact) and model.person:
            if person_switch_key(app) is None:
                problems.append(f"{app}: person fact {model.key!r} but no switch setting")
            if model.key not in declared:
                problems.append(f"{app}: person fact {model.key!r} not in person_fact_keys")
    return problems


async def _run(names: set[str], caplog: pytest.LogCaptureFixture) -> dict[str, list[object]]:
    caplog.set_level(logging.DEBUG)
    built: dict[str, list[object]] = {}
    for name, build in GUARDED_DTOS:
        if name.partition(".")[0] in names:
            built[name] = await build()
            assert built[name], f"{name} built nothing"
    return built


def _assert_no_canary(built: dict[str, list[object]], caplog: pytest.LogCaptureFixture) -> None:
    for name, outputs in built.items():
        for out in outputs:
            text = _text(out)
            found = _CANARY_RE.search(text)
            assert found is None, f"{name} carries {found[0]!r} of the person: {text[:300]}"
    found = _CANARY_RE.search(caplog.text)
    assert found is None, f"a log line carries {found[0]!r} of the person"


# -- the guards ---------------------------------------------------------------------------


async def test_canary_never_appears_with_switch_off(
    world: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    assert {"snipeit", "grocy"} == PERSON_FACT_APPS
    assert _apps(GUARDED_DTOS) >= PERSON_FACT_APPS
    built = await _run(set(PERSON_FACT_APPS), caplog)
    _assert_no_canary(built, caplog)
    # The masked row is there (the switch hides the value, not the fact that there is one).
    details = built["snipeit.details"][0]
    assert isinstance(details, ItemDetails) and details.restricted == ["assigned_to"]
    chore = built["grocy.objects"][1]
    assert isinstance(chore, GrocyChoreResult) and chore.restricted == ["assigned_to"]
    for app in PERSON_FACT_APPS:
        outputs = [o for n, outs in built.items() if n.startswith(f"{app}.") for o in outs]
        assert person_fact_problems(app, IntegrationRegistry.get(app), outputs) == []


async def test_canary_reaches_details_with_switch_on(world: respx.MockRouter) -> None:
    """The fixture really carries the person: with the switch on the details name them."""
    plugin = IntegrationRegistry.get("snipeit")
    store = plugin._store  # type: ignore[attr-defined]
    store._values[SWITCH] = True
    details = await _lookup.details("snipeit", "AT-1")
    assert CANARY in details.model_dump_json()
    found = await _lookup.search("snipeit", CANARY, offset=0, limit=10)
    assert found.hits  # and a search by the name finds the assets again
    grocy = IntegrationRegistry.get("grocy")
    grocy._store._values["integrations.grocy.show_person_names"] = True  # type: ignore[attr-defined]
    assert (await _lookup.grocy_chore("7")).assigned_to == CANARY


@pytest.mark.parametrize("part", CANARY_PARTS)
async def test_the_guard_sees_each_part_of_the_person(part: str) -> None:
    """I1: a leak of the first name, the last name, the user name or the mail alone is caught."""
    leaked = Fact(key="note", label="Note", value=f"seen by {part} today", kind="text")
    with pytest.raises(AssertionError, match=re.escape(repr(part))):
        _assert_no_canary({"probe": [leaked]}, _NoLog())  # type: ignore[arg-type]
    clean = Fact(key="k", label="Key", value="kpt_canary-token and canary-snipe", kind="text")
    _assert_no_canary({"probe": [clean]}, _NoLog())  # type: ignore[arg-type]


class _NoLog:
    text = ""


async def test_text_a_sender_puts_in_params_is_kept_as_sent(world: respx.MockRouter) -> None:
    """M2: the hub hides the fields it knows are people; free text a sender chose to put into
    ``params`` is no such field and stays a rule property (ADR 0080 rule 7). Changing that is a
    decision, so this test pins it."""
    delivery = {**_kept_delivery(), "params": {"note": SENT_TEXT}}
    source = RULE_SOURCES["kept"]
    props = declared_properties(source, source.extract_properties(delivery))
    logged = _call_log("/api/v1/webhook/kept/label", delivery)
    assert SENT_TEXT in props["params"]
    # The call log keeps the declared fields only; the names inside ``params`` are not declared,
    # so the call log stores the object without its entries.
    assert SENT_TEXT not in _text(logged[0])


async def test_no_person_fact_declared(
    world: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 9: no details builder of Grocy or Spoolman yields a person fact, switch off or on.

    Derived from ``GUARDED_DTOS``: every ``<app>.details*`` builder of an app other than
    Snipe-IT and Kept (the two with a person row of their own) is run twice. Spoolman declares
    no person key at all; Grocy declares only the chore's ``assigned_to``, which a product never
    carries.
    """
    assert "spoolman" not in PERSON_FACT_APPS
    assert getattr(SpoolmanPlugin, "person_fact_keys", frozenset()) == frozenset()
    assert GrocyPlugin.person_fact_keys == frozenset({"assigned_to"})
    apps = {"grocy", "spoolman"}
    for state in (False, True):
        grocy = IntegrationRegistry.get("grocy")
        grocy._store._values["integrations.grocy.show_person_names"] = state  # type: ignore[attr-defined]
        built = await _run(apps, caplog)
        # With the switch on a chore names its assignee by design: judge the product and spool
        # surfaces, never the chore's (its guard is the test above).
        built = {n: o for n, o in built.items() if n != "grocy.objects"}
        assert {"grocy.details", "spoolman.details"} <= set(built)
        _assert_no_canary(built, caplog)
        for outputs in built.values():
            facts = [m for out in outputs for m in _models(out) if isinstance(m, Fact)]
            assert not any(f.person for f in facts)
        for app in apps:
            outs = [o for n, os in built.items() if n.startswith(f"{app}.") for o in os]
            assert person_fact_problems(app, IntegrationRegistry.get(app), outs) == []


@pytest.mark.parametrize("app", ["grocy", "spoolman"])
async def test_the_guard_catches_a_person_leaked_into_new_details(
    world: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    app: str,
) -> None:
    """Counter-test: a details row that reads a free-text field (the canary sits in it) turns
    the guard red, whatever the row is called."""
    if app == "grocy":
        original = GrocyPlugin._product_rows

        def leaky(product: Any, stock: Any, group: Any) -> list[Any]:
            from app.integrations.details import RawField

            userfields = product.get("userfields") or {}
            return [
                *original(product, stock, group),
                RawField("note", "Note", userfields["owner"], "text"),
            ]

        monkeypatch.setattr(GrocyPlugin, "_product_rows", staticmethod(leaky))
    else:
        original_spool = SpoolmanPlugin._spool_rows

        def leaky_spool(spool: Any) -> list[Any]:
            from app.integrations.details import RawField

            return [*original_spool(spool), RawField("note", "Note", spool["comment"], "text")]

        monkeypatch.setattr(SpoolmanPlugin, "_spool_rows", staticmethod(leaky_spool))
    built = await _run({app}, caplog)
    with pytest.raises(AssertionError, match="carries"):
        _assert_no_canary(built, caplog)


async def test_the_guard_catches_an_assignee_leaked_into_the_location_assets(
    world: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Counter-test (Task 10): an asset hit that reads ``assigned_to`` (the canary sits in the
    upstream row) turns the guard red for the new surface, and the clean one stays green."""
    import app.integrations.snipeit.plugin as plugin_module

    clean = {"snipeit.location_assets": await _location_assets()}
    _assert_no_canary(clean, _NoLog())  # type: ignore[arg-type]
    original = plugin_module._asset_hit

    def leaky(row: object, base: str, roots: Any) -> LookupHit | None:
        hit = original(row, base, roots)
        who = _models_assignee(row)
        if hit is None or who is None:
            return hit
        leak = Fact(key="assigned_to", label="Assigned to", value=who, kind="text")
        return hit.model_copy(update={"facts": [*hit.facts, leak]})

    monkeypatch.setattr(plugin_module, "_asset_hit", leaky)
    leaked = {"snipeit.location_assets": await _location_assets()}
    with pytest.raises(AssertionError, match="carries"):
        _assert_no_canary(leaked, _NoLog())  # type: ignore[arg-type]


def _models_assignee(row: object) -> str | None:
    who = row.get("assigned_to") if isinstance(row, dict) else None
    return who.get("name") if isinstance(who, dict) else None


async def test_kept_canary_never_appears_anywhere(
    world: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    assert "kept" in _apps(GUARDED_DTOS)
    assert "kept" not in PERSON_FACT_APPS
    built = await _run({"kept"}, caplog)
    for surface in (
        "details",
        "thing_hits",
        "place_hits",
        "label_facts",
        "inbox_snapshot",
        "rule_properties",
        "webhook_call_log",
        "rule_preview",
        "errors",
    ):
        assert f"kept.{surface}" in built
    _assert_no_canary(built, caplog)
    assert (
        person_fact_problems(
            "kept", IntegrationRegistry.get("kept"), [o for outs in built.values() for o in outs]
        )
        == []
    )


async def test_kept_details_flag_is_true_after_the_route_exists() -> None:
    from app.integrations.capabilities import CAPABILITIES

    assert CAPABILITIES["kept"].details is True
    assert CAPABILITIES["snipeit"].details is True


class _Leaky:
    """A plugin that returns a person fact without any switch for it."""

    name = "leakyapp"
    display_name = "Leaky"
    person_fact_keys: frozenset[str] = frozenset({"owner"})

    async def details(self, identifier: str) -> ItemDetails:
        fact = Fact(key="owner", label="Owner", value=CANARY, kind="text", person=True)
        return ItemDetails(title="T", kind="thing", fields=[fact], image=False)


async def test_person_fact_without_switch_fails() -> None:
    leaky = _Leaky()
    problems = person_fact_problems(leaky.name, leaky, [await leaky.details("1")])
    assert problems == ["leakyapp: person fact 'owner' but no switch setting"]
    # A person fact under a key the plugin does not declare fails as well, switch or not.
    undeclared = Fact(key="buyer", label="Buyer", value=None, kind="text", person=True)
    snipe = SnipeITPlugin()
    assert person_fact_problems("snipeit", snipe, [undeclared]) == [
        "snipeit: person fact 'buyer' not in person_fact_keys"
    ]


async def test_every_person_fact_app_has_a_switch() -> None:
    for app in PERSON_FACT_APPS:
        assert person_switch_key(app) == f"integrations.{app}.show_person_names"


#: Response models of the lookup routes that carry nothing from an integration.
_NO_UPSTREAM_DATA: dict[str, str] = {
    "ImageCachePurge": "two counters of the hub's own cache (admin route)",
}

#: What marks a model of ANY route as holding data a lookup answered (I3): one of these models,
#: or a field of one of these names (a stored snapshot, a job payload, a label, facts).
_CARRIER_MODELS: frozenset[type[BaseModel]] = frozenset(
    (
        LookupHit,
        Fact,
        ItemDetails,
        LookupResult,
        LabelData,
        RawLabelData,
        GrocyBatteryResult,
        GrocyChoreResult,
    )
)
_CARRIER_FIELDS = frozenset({"snapshot", "payload", "label", "facts"})

_INBOX = ("snipeit.inbox_snapshot", "kept.inbox_snapshot")
_PRINTED = ("snipeit.label", "snipeit.inbox_snapshot", "kept.label_facts", "kept.inbox_snapshot")
_CALL_LOG = ("kept.webhook_call_log", "grocy.webhook_call_logs")

#: Route models (outside the lookup routes) that hold lookup data, built by the projection a
#: builder already runs: the reason and the builders that stand for them. A model of a new route
#: or a new carrier field fails the test until it is listed here or built directly.
_STANDS_FOR: dict[str, tuple[str, tuple[str, ...]]] = {
    "InboxRead": ("lines whose snapshot is the LabelData of lookup_snapshot", _INBOX),
    "InboxItemRead": ("snapshot is the LabelData of lookup_snapshot", _INBOX),
    "InboxAcceptResponse": ("accepted lines, snapshot of lookup_snapshot", _INBOX),
    "InboxRefreshRead": ("RefreshChange.label is a fresh lookup_snapshot", _INBOX),
    "JobRead": ("payload is the label printed_label built from a lookup", _PRINTED),
    "BatchRead": ("its jobs' payloads, as JobRead", _PRINTED),
    "CellLabelRead": ("the label a sheet cell was printed with, as JobRead", _PRINTED),
    "TesterResultRead": (
        "label is the rule source's preview of a delivery",
        ("kept.rule_preview",),
    ),
    "WebhookCallDetail": ("payload is the call-log projection of its route", _CALL_LOG),
    "PrintRulesRead": ("PropertyRead.label is the property's own name in RULE_SOURCES", ()),
    "IntegrationRulesRead": ("PropertyRead.label is the property's own name in RULE_SOURCES", ()),
    "Capabilities": ("a tray's label is the loaded medium of a printer", ()),
    "PrinterRead": ("a tray's label is the loaded medium of a printer", ()),
    "PrinterStatus": ("a tray's label is the loaded medium of a printer", ()),
    "TapeRead": ("label is the loaded tape of a printer", ()),
}


def _carries(model: type[BaseModel], seen: set[type[BaseModel]]) -> bool:
    if model in seen:
        return False
    seen.add(model)
    if model in _CARRIER_MODELS:
        return True
    for name, field in model.model_fields.items():
        if name in _CARRIER_FIELDS:
            return True
        for arg in _annotation_types(field.annotation):
            if isinstance(arg, type) and issubclass(arg, BaseModel) and _carries(arg, seen):
                return True
    return False


def _all_route_carriers() -> dict[str, set[str]]:
    """Every response model of every route that holds lookup data, with its paths."""
    from app.main import create_app

    found: dict[str, set[str]] = {}
    for route in iter_api_routes(create_app()._app.routes):
        for arg in _annotation_types(route.response_model):
            if isinstance(arg, type) and issubclass(arg, BaseModel) and _carries(arg, set()):
                found.setdefault(arg.__name__, set()).add(route.path)
    return found


def _route_models() -> set[type[BaseModel]]:
    """Every model a ``/api/v1/lookup`` route answers, nested ones included."""
    from app.main import create_app

    found: set[type[BaseModel]] = set()

    def walk(model: object) -> None:
        if isinstance(model, type) and issubclass(model, BaseModel) and model not in found:
            found.add(model)
            for field in model.model_fields.values():
                for arg in _annotation_types(field.annotation):
                    walk(arg)

    for route in iter_api_routes(create_app()._app.routes):
        if route.path.startswith("/api/v1/lookup") and route.response_model is not None:
            walk(route.response_model)
    return found


def _annotation_types(annotation: Any) -> Iterator[Any]:
    from typing import get_args

    yield annotation
    for arg in get_args(annotation):
        yield from _annotation_types(arg)


async def test_every_lookup_dto_is_registered_with_the_guard(
    world: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    required = {m for m in _route_models() if m.__name__ not in _NO_UPSTREAM_DATA}
    assert required, "no lookup route found"
    built = await _run(_apps(GUARDED_DTOS), caplog)
    produced = {type(m) for outs in built.values() for out in outs for m in _models(out)}
    missing = sorted(m.__name__ for m in required - produced)
    assert missing == [], f"lookup DTOs without a builder in GUARDED_DTOS: {missing}"


async def test_every_route_with_lookup_data_is_built_or_stood_for(
    world: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    """I3: all routes, not only ``/api/v1/lookup``; derived from the route registration."""
    carriers = _all_route_carriers()
    assert {"InboxRead", "JobRead", "WebhookCallDetail", "ItemDetails"} <= set(carriers)
    built = await _run(_apps(GUARDED_DTOS), caplog)
    produced = {type(m).__name__ for outs in built.values() for out in outs for m in _models(out)}
    unlisted = sorted(set(carriers) - produced - set(_STANDS_FOR))
    assert unlisted == [], f"routes with lookup data and no builder: {unlisted}"
    for model, (_reason, builders) in _STANDS_FOR.items():
        for builder in builders:
            assert built.get(builder), f"{model} stands on {builder}, which built nothing"
    stale = sorted(set(_STANDS_FOR) - set(carriers))
    assert stale == [], f"entries for models no route answers any more: {stale}"


async def test_guarded_apps_are_registered_plugins() -> None:
    plugins: dict[str, type[Any]] = _plugin_classes()
    for app in _apps(GUARDED_DTOS):
        assert app in plugins
        assert isinstance(plugins[app](), IntegrationPlugin)
