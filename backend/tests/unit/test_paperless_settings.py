# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ASN settings of the default Paperless connection (1.9.0 P4, #151, spec 10.4 and 10.7).

``asn_prefix`` and ``asn_stale_days`` describe the connection ``default`` only; padding belongs
to a series, so there is no ``asn_padding`` setting. The settings that existed before keep
working.
"""

from __future__ import annotations

import pytest
from app.config import get_settings
from app.security.secret_box import SecretBox
from app.settings_store import SETTINGS, InvalidSettingValueError, SettingsStore

KEY = b"test-secret-key-0123456789abcdef"
PREFIX = "integrations.paperless.asn_prefix"
STALE = "integrations.paperless.asn_stale_days"


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY))


def test_asn_settings_defaults(store) -> None:
    assert (SETTINGS[PREFIX].kind, SETTINGS[PREFIX].default) == ("str", "ASN")
    assert (SETTINGS[STALE].kind, SETTINGS[STALE].default) == ("int", 30)
    assert store.get(PREFIX) == "ASN"
    assert store.get(STALE) == 30
    # Not environment settings: nothing locks them.
    assert SETTINGS[PREFIX].env_field is None
    assert SETTINGS[STALE].env_field is None


def test_no_asn_padding_setting_exists() -> None:
    assert not [key for key in SETTINGS if "padding" in key]
    assert "integrations.paperless.asn_padding" not in SETTINGS


def test_the_settings_that_existed_before_keep_working(store) -> None:
    assert SETTINGS["integrations.paperless.url"].env_field == "paperless_url"
    assert SETTINGS["integrations.paperless.token"].kind == "secret"
    assert SETTINGS["integrations.paperless.token"].env_field == "paperless_token"
    assert SETTINGS["integrations.paperless.timeout"].env_field == "paperless_timeout"
    assert store.get("integrations.paperless.timeout") == 5.0


async def test_the_asn_settings_are_saved_and_read_back(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await store.set_many(s, {PREFIX: "ASN2", STALE: 90})
    assert store.get(PREFIX) == "ASN2"  # a digit in the instance prefix is allowed (spec 10.1)
    assert store.get(STALE) == 90


@pytest.mark.parametrize("bad", ["", "   ", "A SN", "AS\tN", "ÄSN", "A" * 33, "AS\x00N"])
async def test_the_prefix_is_a_short_word_without_spaces(store, async_session_factory, bad) -> None:
    async with async_session_factory() as s:
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(s, {PREFIX: bad})
    assert store.get(PREFIX) == "ASN"


@pytest.mark.parametrize("bad", [0, -1, 3651, True, "30", 1.5])
async def test_stale_days_are_a_whole_number_in_range(store, async_session_factory, bad) -> None:
    async with async_session_factory() as s:
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(s, {STALE: bad})
    assert store.get(STALE) == 30
