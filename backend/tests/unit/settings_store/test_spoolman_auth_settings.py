# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spoolman auth settings (1.9.0 P2): several secrets per integration, URL binding by mode."""

from __future__ import annotations

import pytest
from app.config import get_settings
from app.security.secret_box import SecretBox
from app.settings_store import (
    SETTINGS,
    InvalidSettingValueError,
    SecretRequiredForNewUrlError,
    SettingsStore,
    UrlRequiredForSecretError,
)
from app.settings_store.registry import (
    SPOOLMAN_AUTH_MODES,
    integration_active_secret_keys,
    integration_secret_keys,
)

FAKE_PASSWORD = "fake-password-value-for-tests"
KEY_A = b"test-secret-key-0123456789abcdef"
URL = "https://spool.example.invalid"
OTHER_URL = "https://other.example.invalid"
MODE = "integrations.spoolman.auth_mode"
USER = "integrations.spoolman.username"
PASSWORD = "integrations.spoolman.password"
HEADER_NAME = "integrations.spoolman.header_name"
HEADER_VALUE = "integrations.spoolman.header_value"
URL_KEY = "integrations.spoolman.url"


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY_A))


def test_spoolman_auth_keys_registered() -> None:
    assert SETTINGS[MODE].kind == "enum"
    assert SETTINGS[MODE].default == "none"
    assert SETTINGS[MODE].choices == SPOOLMAN_AUTH_MODES == ("none", "basic", "header")
    assert SETTINGS[MODE].env_field == "spoolman_auth_mode"
    assert (SETTINGS[USER].kind, SETTINGS[USER].default) == ("str", "")
    assert (SETTINGS[HEADER_NAME].kind, SETTINGS[HEADER_NAME].default) == ("str", "")
    for key, env in ((PASSWORD, "spoolman_password"), (HEADER_VALUE, "spoolman_header_value")):
        assert SETTINGS[key].kind == "secret"
        assert SETTINGS[key].env_field == env
    assert integration_secret_keys("spoolman") == (PASSWORD, HEADER_VALUE)
    assert integration_secret_keys("grocy") == ("integrations.grocy.api_key",)
    assert integration_secret_keys("paperless") == ("integrations.paperless.token",)


@pytest.mark.parametrize(
    "name",
    [
        "X Api",
        "Host",
        "content-length",
        "Transfer-Encoding",
        "Connection",
        "Cookie",
        "Accept",
        "accept-encoding",
        "Proxy-Authorization",
        "TE",
        "Upgrade",
        "Expect",
        "Keep-Alive",
        "X" * 65,
    ],
)
async def test_header_name_rejects_non_token(store, async_session_factory, name) -> None:
    async with async_session_factory() as s:
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(s, {HEADER_NAME: name})


@pytest.mark.parametrize("name", ["X-Api-Key", "Authorization"])
async def test_header_name_accepts_token(store, async_session_factory, name) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {HEADER_NAME: name})
    assert store.get(HEADER_NAME) == name


async def test_username_rejects_colon(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(s, {USER: "a:b"})


@pytest.mark.parametrize(("mode", "secret_key"), [("basic", PASSWORD), ("header", HEADER_VALUE)])
async def test_url_change_requires_active_secret(
    store, async_session_factory, mode, secret_key
) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: mode, secret_key: FAKE_PASSWORD})
        with pytest.raises(SecretRequiredForNewUrlError) as exc:
            await store.set_many(s, {URL_KEY: OTHER_URL})
    assert exc.value.keys == [secret_key]


async def test_inactive_secret_does_not_block_url_change(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: "basic", PASSWORD: FAKE_PASSWORD})
        await store.set_many(s, {MODE: "none"})
        await store.set_many(s, {URL_KEY: OTHER_URL})  # accepted: mode none, secret inactive
        # switching back activates the password bound to the OLD url: refused (I2)
        with pytest.raises(SecretRequiredForNewUrlError) as exc:
            await store.set_many(s, {MODE: "basic"})
        assert exc.value.keys == [PASSWORD]
        assert store.get(MODE) == "none"
        # with the password entered again it is bound to the new URL and accepted
        await store.set_many(s, {MODE: "basic", PASSWORD: FAKE_PASSWORD})
    assert store.get(MODE) == "basic"
    assert store.get(PASSWORD) == FAKE_PASSWORD


async def test_mode_change_in_same_call_counts(store, async_session_factory) -> None:
    third = "https://third.example.invalid"
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: "basic", PASSWORD: FAKE_PASSWORD})
        # switching to none and moving the URL in one call is fine
        await store.set_many(s, {URL_KEY: OTHER_URL, MODE: "none"})
        # the reverse: moving the URL and switching to basic with the stale password is refused
        with pytest.raises(SecretRequiredForNewUrlError):
            await store.set_many(s, {URL_KEY: third, MODE: "basic"})


def test_active_secret_keys() -> None:
    assert integration_active_secret_keys("spoolman", {MODE: "none"}) == ()
    assert integration_active_secret_keys("spoolman", {MODE: "basic"}) == (PASSWORD,)
    assert integration_active_secret_keys("spoolman", {MODE: "header"}) == (HEADER_VALUE,)
    assert integration_active_secret_keys("grocy", {}) == ("integrations.grocy.api_key",)


@pytest.mark.parametrize(("mode", "secret_key"), [("basic", PASSWORD), ("header", HEADER_VALUE)])
async def test_probe_refuses_active_secret_on_new_url(
    store, async_session_factory, mode, secret_key
) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: mode, secret_key: FAKE_PASSWORD})
    with pytest.raises(SecretRequiredForNewUrlError):
        store.resolve_probe("spoolman", {URL_KEY: OTHER_URL})


async def test_probe_ignores_inactive_secret_on_new_url(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: "basic", PASSWORD: FAKE_PASSWORD})
    url, secrets, _ = store.resolve_probe("spoolman", {URL_KEY: OTHER_URL, MODE: "none"})
    assert url == OTHER_URL
    assert secrets == {PASSWORD: "", HEADER_VALUE: ""}  # inactive and bound elsewhere: not sent


async def test_env_locks_spoolman_auth(monkeypatch, store) -> None:
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", URL)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_AUTH_MODE", "basic")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_PASSWORD", FAKE_PASSWORD)
    get_settings.cache_clear()
    assert store.is_locked(MODE) and store.is_locked(PASSWORD)
    assert store.get(MODE) == "basic"
    assert store.get(PASSWORD) == FAKE_PASSWORD


async def test_secret_needs_url_first_for_spoolman(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        for key in (PASSWORD, HEADER_VALUE):
            with pytest.raises(UrlRequiredForSecretError):
                await store.set_many(s, {key: FAKE_PASSWORD})


async def test_resolve_probe_returns_all_secrets(store, async_session_factory) -> None:
    form = {URL_KEY: URL, MODE: "basic", USER: "u", PASSWORD: FAKE_PASSWORD}
    url, secrets, timeout = store.resolve_probe("spoolman", form)
    assert url == URL and timeout == 5.0
    assert secrets == {PASSWORD: FAKE_PASSWORD, HEADER_VALUE: ""}


async def test_probe_blanks_inactive_secret_same_url(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: "basic", PASSWORD: FAKE_PASSWORD})
        await store.set_many(s, {MODE: "header", HEADER_VALUE: "k3y-test"})
    _, secrets, _ = store.resolve_probe("spoolman", {})
    assert secrets == {PASSWORD: "", HEADER_VALUE: "k3y-test"}
    # a value typed for an inactive key does not matter either
    _, secrets, _ = store.resolve_probe("spoolman", {PASSWORD: "typed-test"})
    assert secrets[PASSWORD] == ""


async def test_probe_blanks_inactive_env_secret(monkeypatch, store) -> None:
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", URL)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_AUTH_MODE", "header")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_PASSWORD", FAKE_PASSWORD)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_HEADER_VALUE", "k3y-test")
    get_settings.cache_clear()
    _, secrets, _ = store.resolve_probe("spoolman", {})
    assert secrets == {PASSWORD: "", HEADER_VALUE: "k3y-test"}


@pytest.mark.parametrize("env_url", [URL + "/", f" {URL}/ "])
async def test_mode_only_save_normalises_the_environment_url(
    monkeypatch, store, async_session_factory, env_url
) -> None:
    """A mode switch compares the env URL after normalising it, like the stored binding."""
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: "basic", PASSWORD: FAKE_PASSWORD})
        await store.set_many(s, {MODE: "none"})
        monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", env_url)
        get_settings.cache_clear()
        assert store.is_locked(URL_KEY)
        # Same address as the binding, only spelled with a slash or spaces: no re-entry needed.
        await store.set_many(s, {MODE: "basic"})
    assert store.get(MODE) == "basic"


async def test_resetting_the_mode_in_a_save_means_the_default(store, async_session_factory) -> None:
    """``None`` resets the mode to ``none``; the stored mode must not stay in force."""
    async with async_session_factory() as s:
        await store.set_many(s, {URL_KEY: URL, MODE: "basic", PASSWORD: FAKE_PASSWORD})
        # The reset deactivates the password, so the URL move in the same save is accepted.
        await store.set_many(s, {URL_KEY: OTHER_URL, MODE: None})
    assert store.get(MODE) == "none"
    assert store.get(URL_KEY) == OTHER_URL


async def test_describe_flags_only_the_active_env_secret(monkeypatch, store) -> None:
    """An env secret of the inactive auth mode is not a configuration problem."""
    monkeypatch.setenv("LABELYARD_SPOOLMAN_PASSWORD", FAKE_PASSWORD)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_AUTH_MODE", "header")
    get_settings.cache_clear()
    assert not store.is_locked(URL_KEY)
    view = next(v for v in store.describe() if v.key == PASSWORD)
    assert view.state == "ok"
    monkeypatch.setenv("LABELYARD_SPOOLMAN_AUTH_MODE", "basic")
    get_settings.cache_clear()
    view = next(v for v in store.describe() if v.key == PASSWORD)
    assert view.state == "env_secret_needs_env_url"


async def test_header_name_message_names_the_whole_token_set(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        with pytest.raises(InvalidSettingValueError) as exc:
            await store.set_many(s, {HEADER_NAME: "X Api"})
    message = str(exc.value)
    assert "RFC 9110" in message and "~" in message and FAKE_PASSWORD not in message
