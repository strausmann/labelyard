# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A secret sent over the settings API names the address it belongs to.

Without the address the hub would bind the secret to whatever is stored now: another admin may
have changed it since the sender saw it. A request that carries only the secret is refused, and
nothing is stored or sent. An address the container sets cannot be sent and needs not be.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings

TOKEN = "fake-token-value-for-tests"
SEEN = "https://seen.example.invalid"
MOVED = "https://moved.example.invalid"

# (integration, key of the secret, other values the integration needs to use it)
SECRETS: list[tuple[str, str, dict[str, Any]]] = [
    ("grocy", "api_key", {}),
    ("kept", "token", {}),
    ("paperless", "token", {}),
    ("snipeit", "api_key", {}),
    ("spoolman", "password", {"auth_mode": "basic", "username": "someone"}),
    ("spoolman", "header_value", {"auth_mode": "header", "header_name": "X-Auth"}),
]


def _ids(case: tuple[str, str, dict[str, Any]]) -> str:
    return f"{case[0]}-{case[1]}"


def _keys(name: str, secret: str) -> tuple[str, str]:
    return f"integrations.{name}.url", f"integrations.{name}.{secret}"


async def _put(client: httpx.AsyncClient, values: dict[str, Any]) -> httpx.Response:
    return await client.put("/api/v1/settings", json={"values": values})


async def _is_set(client: httpx.AsyncClient, key: str) -> bool:
    listed = await client.get("/api/v1/settings")
    return next(v["is_set"] for v in listed.json() if v["key"] == key)


async def _stored_url(client: httpx.AsyncClient, key: str) -> str:
    listed = await client.get("/api/v1/settings")
    return next(v["value"] for v in listed.json() if v["key"] == key)


async def _setup(client: httpx.AsyncClient, name: str, extra: dict[str, Any], url: str) -> None:
    values = {f"integrations.{name}.url": url}
    values.update({f"integrations.{name}.{k}": v for k, v in extra.items()})
    assert (await _put(client, values)).status_code == 200


@pytest.mark.parametrize("case", SECRETS, ids=_ids)
async def test_a_secret_alone_is_refused_and_not_stored(
    client: httpx.AsyncClient, case: tuple[str, str, dict[str, Any]]
) -> None:
    name, secret, extra = case
    _url_key, secret_key = _keys(name, secret)
    await _setup(client, name, extra, SEEN)
    await _setup(client, name, extra, MOVED)  # another admin moved the address meanwhile

    resp = await _put(client, {secret_key: TOKEN})

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "secret_address_required"
    assert detail["keys"] == [secret_key]
    assert TOKEN not in resp.text
    assert await _is_set(client, secret_key) is False


@pytest.mark.parametrize("case", SECRETS, ids=_ids)
async def test_a_secret_with_its_address_is_bound_to_that_address(
    client: httpx.AsyncClient, case: tuple[str, str, dict[str, Any]]
) -> None:
    name, secret, extra = case
    url_key, secret_key = _keys(name, secret)
    await _setup(client, name, extra, MOVED)

    resp = await _put(client, {url_key: SEEN, secret_key: TOKEN})

    assert resp.status_code == 200
    assert await _stored_url(client, url_key) == SEEN
    assert await _is_set(client, secret_key) is True


@pytest.mark.parametrize("case", SECRETS, ids=_ids)
async def test_a_test_with_a_secret_alone_sends_nothing(
    client: httpx.AsyncClient, case: tuple[str, str, dict[str, Any]]
) -> None:
    name, secret, extra = case
    _url_key, secret_key = _keys(name, secret)
    await _setup(client, name, extra, MOVED)

    with respx.mock(assert_all_called=False) as router:
        upstream = router.route().respond(200, json={})
        resp = await client.post(
            f"/api/v1/settings/integrations/{name}/test", json={"values": {secret_key: TOKEN}}
        )
        assert resp.status_code == 422
        assert resp.json()["detail"]["error_code"] == "secret_address_required"
        assert TOKEN not in resp.text
        assert upstream.call_count == 0


@pytest.mark.parametrize("case", SECRETS, ids=_ids)
async def test_a_secret_is_cleared_without_an_address(
    client: httpx.AsyncClient, case: tuple[str, str, dict[str, Any]]
) -> None:
    name, secret, extra = case
    url_key, secret_key = _keys(name, secret)
    await _setup(client, name, extra, SEEN)
    assert (await _put(client, {url_key: SEEN, secret_key: TOKEN})).status_code == 200

    assert (await _put(client, {secret_key: ""})).status_code == 200
    assert await _is_set(client, secret_key) is False


@pytest.mark.parametrize(
    "case", [c for c in SECRETS if c[0] != "spoolman" or c[1] == "password"], ids=_ids
)
async def test_an_address_set_by_the_container_needs_not_be_sent(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, str, dict[str, Any]],
) -> None:
    name, secret, extra = case
    _url_key, secret_key = _keys(name, secret)
    monkeypatch.setenv(f"LABELYARD_{name.upper()}_URL", SEEN)
    get_settings.cache_clear()
    if extra:
        assert (
            await _put(client, {f"integrations.{name}.{k}": v for k, v in extra.items()})
        ).status_code == 200

    resp = await _put(client, {secret_key: TOKEN})

    assert resp.status_code == 200
    assert await _is_set(client, secret_key) is True


async def test_both_secrets_of_spoolman_need_the_address(client: httpx.AsyncClient) -> None:
    await _setup(client, "spoolman", {}, SEEN)
    password = "integrations.spoolman.password"
    header = "integrations.spoolman.header_value"

    resp = await _put(client, {password: TOKEN, header: TOKEN})

    assert resp.status_code == 422
    assert resp.json()["detail"]["keys"] == [header, password]
    assert await _is_set(client, password) is False
    assert await _is_set(client, header) is False


async def test_without_any_address_the_answer_still_says_to_set_one(
    client: httpx.AsyncClient,
) -> None:
    resp = await _put(client, {"integrations.grocy.api_key": TOKEN})

    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "url_required_for_secret"
