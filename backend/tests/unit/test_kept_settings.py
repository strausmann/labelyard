# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's connection settings: address, web address, sealed read token, timeout, probe (#173)."""

from __future__ import annotations

import httpx
import pytest
import respx
from app.config import Settings, get_settings
from app.models.app_setting import AppSetting
from app.security.secret_box import SecretBox
from app.settings_store import (
    SETTINGS,
    SecretRequiredForNewUrlError,
    SettingsStore,
    UrlRequiredForSecretError,
)
from app.settings_store.probes import probe_integration
from app.settings_store.registry import INTEGRATIONS, integration_secret_keys
from sqlalchemy import select

URL = "https://kept.example.invalid"
OTHER_URL = "https://kept-other.example.invalid"
TOKEN = "kpt_canary-token-0123456789abcdef"
KEY = b"test-secret-key-0123456789abcdef"


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY))


def test_kept_keys_registered_with_sealed_token() -> None:
    assert "kept" in INTEGRATIONS
    assert (
        SETTINGS["integrations.kept.url"].kind,
        SETTINGS["integrations.kept.url"].env_field,
    ) == (
        "url",
        "kept_url",
    )
    web = SETTINGS["integrations.kept.web_url"]
    assert (web.kind, web.env_field) == ("url", "kept_web_url")
    token = SETTINGS["integrations.kept.token"]
    assert (token.kind, token.env_field) == ("secret", "kept_token")
    timeout = SETTINGS["integrations.kept.timeout"]
    assert (timeout.kind, timeout.default, timeout.env_field) == ("float", 5.0, "kept_timeout")
    assert integration_secret_keys("kept") == ("integrations.kept.token",)
    # Every setting binds to a Settings field.
    for key in ("url", "web_url", "token", "timeout"):
        assert SETTINGS[f"integrations.kept.{key}"].env_field in Settings.model_fields


def test_the_environment_fields_exist_with_the_agreed_defaults() -> None:
    fields = Settings.model_fields
    assert fields["kept_url"].default == ""
    assert fields["kept_web_url"].default == ""
    assert fields["kept_timeout"].default == 5.0
    assert fields["kept_token"].default.get_secret_value() == ""


async def test_token_is_stored_sealed(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {"integrations.kept.url": URL, "integrations.kept.token": TOKEN})
    async with async_session_factory() as s:
        rows = {r.key: r for r in (await s.execute(select(AppSetting))).scalars()}
    stored = rows["integrations.kept.token"]
    assert TOKEN not in stored.value_json
    assert "kpt_" not in stored.value_json
    assert store.get("integrations.kept.token") == TOKEN


async def test_a_token_needs_an_address(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        with pytest.raises(UrlRequiredForSecretError):
            await store.set_many(s, {"integrations.kept.token": TOKEN})


async def test_changing_address_requires_token_again(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {"integrations.kept.url": URL, "integrations.kept.token": TOKEN})
        with pytest.raises(SecretRequiredForNewUrlError) as exc:
            await store.set_many(s, {"integrations.kept.url": OTHER_URL})
        assert exc.value.keys == ["integrations.kept.token"]
        # The old token is not sent to the new address: entered again, it is bound to it.
        await store.set_many(
            s, {"integrations.kept.url": OTHER_URL, "integrations.kept.token": TOKEN}
        )
    assert store.get("integrations.kept.url") == OTHER_URL


# -- the probe ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "outcome"),
    [(200, "connected"), (401, "access_denied"), (403, "access_denied"), (500, "error")],
)
@respx.mock
async def test_probe_reads_with_the_token_and_names_the_outcome(status: int, outcome: str) -> None:
    route = respx.get(f"{URL}/api/v1/locations").mock(return_value=httpx.Response(status))
    result = await probe_integration("kept", url=URL, secret=TOKEN, timeout=5.0)
    assert result.outcome == outcome
    assert route.calls.last.request.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in result.detail


@pytest.mark.parametrize(
    "failure", [httpx.ConnectError("boom"), httpx.ConnectTimeout("slow"), httpx.ReadTimeout("slow")]
)
@respx.mock
async def test_probe_unreachable(failure: Exception) -> None:
    respx.get(f"{URL}/api/v1/locations").mock(side_effect=failure)
    result = await probe_integration("kept", url=URL, secret=TOKEN, timeout=5.0)
    assert result.outcome == "not_reachable"
    assert TOKEN not in result.detail


@respx.mock
async def test_probe_only_sends_a_get() -> None:
    route = respx.route(host="kept.example.invalid").mock(return_value=httpx.Response(200))
    await probe_integration("kept", url=URL, secret=TOKEN, timeout=5.0)
    assert {c.request.method for c in route.calls} == {"GET"}
