# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""1.9.0 P2: every request to Spoolman carries the configured credentials (#172)."""

from __future__ import annotations

import base64
import logging
from typing import Any

import httpx
import pytest
import respx
from app.config import get_settings
from app.integrations.spoolman.auth import spoolman_auth_from_store, spoolman_auth_headers
from app.integrations.spoolman.plugin import SpoolmanPlugin
from app.security.secret_box import SecretBox
from app.settings_store import SettingsStore
from app.settings_store.probes import probe_integration

HOST = "https://spoolman.example.invalid"
PASSWORD = "p4ss-test"
HEADER_VALUE = "k3y-test"
TOKEN = base64.b64encode(f"u:{PASSWORD}".encode()).decode()
SPOOL = {
    "id": 7,
    "filament": {"vendor": {"name": "V"}, "name": "PLA", "color_hex": "000000"},
    "remaining_weight": 100,
}
KEY = b"test-secret-key-0123456789abcdef"
MODE = "integrations.spoolman.auth_mode"
USER = "integrations.spoolman.username"
PW = "integrations.spoolman.password"
HNAME = "integrations.spoolman.header_name"
HVALUE = "integrations.spoolman.header_value"
URL = "integrations.spoolman.url"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in (
        "LABELYARD_SPOOLMAN_URL",
        "LABELYARD_SPOOLMAN_AUTH_MODE",
        "LABELYARD_SPOOLMAN_USERNAME",
        "LABELYARD_SPOOLMAN_PASSWORD",
        "LABELYARD_SPOOLMAN_HEADER_NAME",
        "LABELYARD_SPOOLMAN_HEADER_VALUE",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY))


async def _set(factory: Any, store: SettingsStore, values: dict[str, Any]) -> None:
    async with factory() as session:
        await store.set_many(session, values)


# -- the header builder ------------------------------------------------------------------------


def test_none_sends_nothing() -> None:
    assert spoolman_auth_headers("none", "u", "p", "X-Api-Key", "k") == {}


def test_basic_header() -> None:
    assert spoolman_auth_headers("basic", "u", "p", "", "") == {"Authorization": "Basic dTpw"}


def test_basic_encodes_utf8() -> None:  # the username is base64-encoded, so non-ASCII is safe
    headers = spoolman_auth_headers("basic", "ü", "p", "", "")
    assert headers == {"Authorization": "Basic " + base64.b64encode("ü:p".encode()).decode()}


def test_key_header() -> None:
    assert spoolman_auth_headers("header", "", "", "X-Api-Key", "k") == {"X-Api-Key": "k"}


@pytest.mark.parametrize(
    ("args"),
    [
        ("basic", "u", "", "", ""),  # no password
        ("basic", "", "p", "", ""),  # no username
        ("basic", "a:b", "p", "", ""),  # a colon cannot be encoded unambiguously
        ("header", "", "", "", "k"),  # no header name
        ("header", "", "", "X-Api-Key", ""),  # no value
        ("header", "", "", "X-Api-Key", "k\r\nX-Evil: 1"),  # no control characters
        ("header", "", "", "X-Api-Key", "k3y-test "),  # trailing whitespace (httpx would refuse)
        ("header", "", "", "X-Api-Key", " k3y-test"),  # leading whitespace
        ("header", "", "", "X-Api-Key", "k3y-tést"),  # non-ASCII
        ("header", "", "", "Bad Name", "k"),  # not a header name (tchar)
        ("header", "", "", "Host", "k"),  # owned by the HTTP client
        ("basic", "u", "p4ss-test ", "", ""),  # password with trailing whitespace
        ("basic", "u ", "p", "", ""),  # username with trailing whitespace
        ("basic", "u", "pä", "", ""),  # non-ASCII password
        ("bogus", "u", "p", "X-Api-Key", "k"),  # unknown mode
    ],
)
def test_incomplete_auth_sends_nothing(args: tuple[str, ...]) -> None:
    assert spoolman_auth_headers(*args) == {}


async def test_from_store_uses_only_the_chosen_mode(store, async_session_factory) -> None:
    await _set(
        async_session_factory,
        store,
        {
            URL: HOST,
            MODE: "basic",
            USER: "u",
            PW: PASSWORD,
            HNAME: "X-Api-Key",
            HVALUE: HEADER_VALUE,
        },
    )
    assert spoolman_auth_from_store(store) == {"Authorization": f"Basic {TOKEN}"}
    await _set(async_session_factory, store, {MODE: "header"})
    assert spoolman_auth_from_store(store) == {"X-Api-Key": HEADER_VALUE}
    await _set(async_session_factory, store, {MODE: "none"})
    assert spoolman_auth_from_store(store) == {}


# -- the plugin ----------------------------------------------------------------------------------


@respx.mock
async def test_plugin_lookup_sends_credentials(store, async_session_factory) -> None:
    lookup = respx.get(f"{HOST}/api/v1/spool/7").mock(return_value=httpx.Response(200, json=SPOOL))
    listing = respx.get(url__regex=rf"{HOST}/api/v1/spool\?.*").mock(
        return_value=httpx.Response(200, json=[SPOOL])
    )
    plugin = SpoolmanPlugin()
    plugin.bind(store)
    await _set(
        async_session_factory,
        store,
        {URL: HOST, MODE: "basic", USER: "u", PW: PASSWORD},
    )
    await plugin.lookup("7")
    assert lookup.calls.last.request.headers["Authorization"] == f"Basic {TOKEN}"
    await plugin.search("pla", offset=0, limit=10)
    assert listing.called
    assert listing.calls.last.request.headers["Authorization"] == f"Basic {TOKEN}"
    # the client's own headers still win
    assert listing.calls.last.request.headers["Accept-Encoding"] == "identity"

    # a settings change applies to the next request, without a restart
    await _set(
        async_session_factory,
        store,
        {MODE: "header", HNAME: "X-Api-Key", HVALUE: HEADER_VALUE},
    )
    await plugin.lookup("7")
    request = lookup.calls.last.request
    assert request.headers["X-Api-Key"] == HEADER_VALUE
    assert "authorization" not in request.headers
    await _set(async_session_factory, store, {MODE: "none"})
    await plugin.lookup("7")
    request = lookup.calls.last.request
    assert "authorization" not in request.headers
    assert "x-api-key" not in request.headers


@respx.mock
async def test_plugin_never_overrides_its_own_headers(store, async_session_factory) -> None:
    """Even a header name that slipped past the validator (environment) cannot win."""
    route = respx.get(f"{HOST}/api/v1/spool/7").mock(return_value=httpx.Response(200, json=SPOOL))
    plugin = SpoolmanPlugin()
    plugin.bind(store)
    await _set(async_session_factory, store, {URL: HOST})
    plugin._auth_headers = {"Accept-Encoding": "gzip", "Accept": "text/html"}  # type: ignore[attr-defined]
    await plugin.lookup("7")
    headers = route.calls.last.request.headers
    assert headers["Accept-Encoding"] == "identity"
    assert headers["Accept"] == "application/json"


# -- the connection test -------------------------------------------------------------------------


@respx.mock
async def test_probe_uses_spoolman_auth() -> None:
    route = respx.get(f"{HOST}/api/v1/info").mock(return_value=httpx.Response(200, json={}))
    result = await probe_integration(
        "spoolman",
        url=HOST,
        secret="",
        timeout=5,
        extra_headers={"Authorization": f"Basic {TOKEN}"},
    )
    assert (result.ok, result.status, result.detail) == (True, 200, "ok")
    assert route.calls.last.request.headers["Authorization"] == f"Basic {TOKEN}"


@respx.mock
async def test_probe_headers_cannot_override_its_own() -> None:
    route = respx.get(f"{HOST}/api/v1/info").mock(return_value=httpx.Response(200, json={}))
    await probe_integration(
        "spoolman",
        url=HOST,
        secret="",
        timeout=5,
        extra_headers={"Accept-Encoding": "gzip", "accept": "text/html"},
    )
    headers = route.calls.last.request.headers
    assert headers["Accept-Encoding"] == "identity"
    assert headers["Accept"] == "application/json"


# -- no secret in an error or a log --------------------------------------------------------------

_SECRETS = (PASSWORD, HEADER_VALUE, TOKEN)


def _clean(text: str) -> None:
    for secret in _SECRETS:
        assert secret not in text


@pytest.mark.parametrize("failure", ["401", "connect"])
@respx.mock
async def test_spoolman_secrets_never_in_errors_or_logs(
    failure: str, store, async_session_factory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await _set(
        async_session_factory,
        store,
        {
            URL: HOST,
            MODE: "basic",
            USER: "u",
            PW: PASSWORD,
            HNAME: "X-Api-Key",
            HVALUE: HEADER_VALUE,
        },
    )
    answer: dict[str, Any] = (
        {"return_value": httpx.Response(401)}
        if failure == "401"
        else {"side_effect": httpx.ConnectError("boom")}
    )
    respx.get(f"{HOST}/api/v1/info").mock(**answer)
    respx.get(f"{HOST}/api/v1/spool/7").mock(**answer)

    headers = spoolman_auth_from_store(store)
    result = await probe_integration(
        "spoolman", url=HOST, secret="", timeout=5, extra_headers=headers
    )
    assert result.ok is False
    _clean(result.detail)

    plugin = SpoolmanPlugin()
    plugin.bind(store)
    with pytest.raises(httpx.HTTPError) as lookup_error:
        response = await plugin.lookup("7")  # a 401 surfaces as HTTPStatusError
        del response
    _clean(str(lookup_error.value))
    _clean(repr(lookup_error.value))
    _clean(caplog.text)


@respx.mock
async def test_secret_guard_goes_red_when_headers_are_logged(
    store, async_session_factory, caplog: pytest.LogCaptureFixture, monkeypatch
) -> None:
    """Counter-test of the redaction test above: a log of the headers must be caught."""
    from app.integrations.spoolman import plugin as plugin_module

    caplog.set_level(logging.DEBUG)
    await _set(async_session_factory, store, {URL: HOST, MODE: "basic", USER: "u", PW: PASSWORD})
    respx.get(f"{HOST}/api/v1/spool/7").mock(return_value=httpx.Response(200, json=SPOOL))
    plugin = SpoolmanPlugin()
    plugin.bind(store)
    logging.getLogger(plugin_module.__name__).warning("%s", spoolman_auth_from_store(store))
    await plugin.lookup("7")
    with pytest.raises(AssertionError):
        _clean(caplog.text)


# -- a value from the environment never passed the store validator ------------------------------


@respx.mock
async def test_env_header_value_with_whitespace_leaks_nothing(
    store, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``"k3y-test "`` via the environment: no header goes out, no secret in any error or log."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", HOST)
    monkeypatch.setenv("LABELYARD_SPOOLMAN_AUTH_MODE", "header")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_HEADER_NAME", "X-Api-Key")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_HEADER_VALUE", HEADER_VALUE + " ")
    get_settings.cache_clear()
    assert spoolman_auth_from_store(store) == {}
    route = respx.get(f"{HOST}/api/v1/spool/7").mock(return_value=httpx.Response(200, json=SPOOL))
    plugin = SpoolmanPlugin()
    plugin.bind(store)
    await plugin.lookup("7")
    assert "x-api-key" not in route.calls.last.request.headers
    _clean(caplog.text)


async def test_lookup_error_text_carries_the_class_name_only() -> None:
    """A transport error that quotes a secret must not reach ``str()`` or ``repr()``."""
    from app.services.lookup_service import AppLookupService, LookupFailedError

    async def boom() -> None:
        raise httpx.LocalProtocolError(f"Illegal header value b'{HEADER_VALUE} '")

    with pytest.raises(LookupFailedError) as err:
        await AppLookupService._run(boom(), "spoolman lookup")
    _clean(str(err.value))
    _clean(repr(err.value))
    assert err.value.__cause__ is None
    assert "LocalProtocolError" in str(err.value)


@respx.mock
async def test_probe_illegal_header_is_error_not_unreachable() -> None:
    respx.get(f"{HOST}/api/v1/info").mock(
        side_effect=httpx.LocalProtocolError(f"Illegal header value b'{HEADER_VALUE} '")
    )
    result = await probe_integration(
        "spoolman", url=HOST, secret="", timeout=5, extra_headers={"X-Api-Key": "k"}
    )
    assert (result.ok, result.outcome) == (False, "error")
    _clean(result.detail)


@pytest.mark.parametrize("key", [PW, HVALUE])
async def test_store_refuses_edge_whitespace_in_sent_secrets(
    key: str, store, async_session_factory
) -> None:
    from app.settings_store import InvalidSettingValueError

    for bad in (PASSWORD + " ", " " + PASSWORD):
        with pytest.raises(InvalidSettingValueError) as err:
            await _set(async_session_factory, store, {URL: HOST, key: bad})
        assert "whitespace" in str(err.value)
        _clean(str(err.value))
