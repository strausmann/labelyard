# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guard: no route answers an integration link with the internal base address (ADR 0033).

The routes are taken from the running app, not from a list: every route whose response model
carries a field named ``url`` (at any depth) is found. Each one needs a sample request in
``SAMPLES`` (a new route without one fails the first test), and each sample is called with a
read key, without and with web addresses: the answer never names an internal base, and every
``url`` is either ``null`` or under a web address. Harness: ``tests/helpers/web_url_hub.py``.
"""

from __future__ import annotations

import types
import typing
from typing import Any

import app.models  # noqa: F401
import pytest
from pydantic import BaseModel

from tests.helpers.routes import iter_api_routes
from tests.helpers.web_url_hub import WEB, Hub, assert_no_internal, h, hub

pytestmark = pytest.mark.asyncio

CELL_SHEET = "WEBC-0001"  # the code ``_labelled_sheet`` gets on a fresh database
__all__ = ["hub"]

#: Routes whose ``url`` is the hub's own public address (the Kept webhook address an admin copies
#: into Kept), not a link into an integration: no internal base can reach it, and it is not under
#: an integration's web address.
OWN_ADDRESS = {"/api/v1/integrations/kept/label-webhook"}

#: The Paperless connection routes. Their ``url`` is the connection's own address, which an admin
#: reads and edits (``ConnectionDetail``, admin scope: create, read and change): it is not a link
#: into an integration, and it is meant to be the internal address (there is no web address of a
#: Paperless connection). The list a print key reads (``ConnectionView``) has no ``url`` at all;
#: ``test_asn_connections.py::test_default_connection_listed_first_without_token`` pins that, and
#: ``test_the_print_list_shows_nothing_of_a_failed_probe`` pins that no host is in it. The
#: detail routes are admin-only (``test_series_and_connection_writes_are_admin_only_and_audited``).
ADMIN_CONNECTION_ADDRESS = {"/api/v1/asn/connections", "/api/v1/asn/connections/{connection}"}

#: path template -> a request path the harness's upstreams answer.
SAMPLES = {
    "/api/v1/lookup/{app}/{entity_id}": [
        "/api/v1/lookup/snipeit/A-1",
        "/api/v1/lookup/grocy/7",
        "/api/v1/lookup/spoolman/3",
    ],
    # #243: every hit of a listing or search carries its link.
    "/api/v1/lookup/{app}": ["/api/v1/lookup/spoolman"],
    # #343: the hits and the exact hit of the search across integrations carry links too.
    "/api/v1/lookup/search": [
        "/api/v1/lookup/search?q=PLA&apps=spoolman",
        "/api/v1/lookup/search?q=%233&apps=spoolman",
    ],
    # 1.9.0 P4 Task 10: the location, its children and the assets carry links.
    "/api/v1/lookup/snipeit/loc/{code_or_id}/assets": [
        "/api/v1/lookup/snipeit/loc/SH-A01/assets?include_sublocations=true"
    ],
    "/api/v1/lookup/grocy/batteries/{battery_id}": ["/api/v1/lookup/grocy/batteries/4"],
    "/api/v1/lookup/grocy/chores/{chore_id}": ["/api/v1/lookup/grocy/chores/7"],
    # #248: the stored label of a cell. ``_labelled_sheet`` stores, on the first sheet of its
    # type, one label per integration (cells 1-3) with internal codes; cell 4 is a ``manual``
    # listing, which has no integration link and so is left out here (it is in test_web_url).
    "/api/v1/sheets/{code}/cells/{n}": [
        f"/api/v1/sheets/{CELL_SHEET}/cells/{n}" for n in (1, 2, 3)
    ],
}


def _models(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    if isinstance(annotation, (typing._GenericAlias, types.GenericAlias, types.UnionType)):  # type: ignore[attr-defined]
        return [m for arg in typing.get_args(annotation) for m in _models(arg)]
    return []


def _has_url(model: type[BaseModel], seen: set[type[BaseModel]] | None = None) -> bool:
    seen = seen if seen is not None else set()
    if model in seen:
        return False
    seen.add(model)
    for name, field in model.model_fields.items():
        if name == "url":
            return True
        if any(_has_url(m, seen) for m in _models(field.annotation)):
            return True
    return False


def _routes_with_url() -> set[str]:
    from app.main import create_app

    inner = create_app()._app
    return {
        route.path
        for route in iter_api_routes(inner.routes)
        if route.response_model is not None
        and route.path not in OWN_ADDRESS | ADMIN_CONNECTION_ADDRESS
        and any(_has_url(m) for m in _models(route.response_model))
    }


async def test_every_route_with_a_url_field_has_a_sample() -> None:
    found = _routes_with_url()
    assert found, "the walk over the response models found nothing"
    assert found == set(SAMPLES), f"routes with a url field: {sorted(found)}"


async def test_the_connection_list_a_print_key_reads_carries_no_address() -> None:
    """The exemption above holds only because the list has its own schema without ``url``."""
    from app.schemas.asn import ConnectionDetail, ConnectionView

    assert not _has_url(ConnectionView)
    assert _has_url(ConnectionDetail)  # the admin detail does: it is the exempt one


def _urls(node: Any) -> list[Any]:
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == "url"] + [
            u for v in node.values() for u in _urls(v)
        ]
    if isinstance(node, list):
        return [u for v in node for u in _urls(v)]
    return []


@pytest.mark.parametrize("with_web", [False, True])
async def test_no_link_answers_an_internal_base_url(hub: Hub, with_web: bool) -> None:
    if with_web:
        hub.web("snipeit", "grocy", "spoolman")
    async with hub.running() as (client, keys):
        from tests.integration.api.test_web_url import _labelled_sheet

        assert await _labelled_sheet() == CELL_SHEET
        answers = [
            (path, await client.get(path, headers=h(keys.read)))
            for paths in SAMPLES.values()
            for path in paths
        ]
    for path, r in answers:
        assert r.status_code == 200, f"{path}: {r.text}"
        assert_no_internal(path, r.text)
        for url in _urls(r.json()):
            if with_web:
                assert any(url.startswith(w.rstrip("/")) for w in WEB.values()), path
            else:
                assert url is None, path
