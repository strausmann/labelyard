# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``inbox.*`` settings (P3 spec 6.4): defaults, ranges, the warning/expiry rule."""

from __future__ import annotations

import pytest
from app.config import get_settings
from app.security.secret_box import SecretBox
from app.settings_store import SETTINGS, InvalidSettingValueError, SettingsStore
from sqlalchemy.ext.asyncio import async_sessionmaker

KEY_A = b"test-secret-key-0123456789abcdef"
EXPIRY = "inbox.expiry_days"
WARNING = "inbox.expiry_warning_days"

DEFAULTS = {
    "inbox.max_items": 500,
    EXPIRY: 30,
    WARNING: 3,
    "inbox.idempotency_days": 7,
    "inbox.max_image_mib": 64,
    "inbox.freshness": "fresh_with_fallback",
}
RANGES = {
    "inbox.max_items": (1, 500),
    EXPIRY: (1, 365),
    WARNING: (1, 30),
    "inbox.idempotency_days": (1, 90),
    "inbox.max_image_mib": (1, 1024),
}


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY_A))


def test_inbox_defaults() -> None:
    for key, default in DEFAULTS.items():
        assert SETTINGS[key].default == default, key
    assert SETTINGS["inbox.freshness"].kind == "enum"
    assert SETTINGS["inbox.freshness"].choices == ("snapshot", "fresh", "fresh_with_fallback")


def test_inbox_keys_have_no_env_field() -> None:
    inbox = [d for k, d in SETTINGS.items() if k.startswith("inbox.")]
    assert {d.key for d in inbox} == set(DEFAULTS)
    assert all(d.env_field is None for d in inbox)


@pytest.mark.parametrize(("key", "bounds"), list(RANGES.items()))
async def test_range_is_enforced_at_both_ends(
    store: SettingsStore,
    async_session_factory: async_sessionmaker,
    key: str,
    bounds: tuple[int, int],
) -> None:
    low, high = bounds
    async with async_session_factory() as session:
        for bad in (low - 1, high + 1):
            with pytest.raises(InvalidSettingValueError):
                await store.set_many(session, {key: bad})
        # keep the warning/expiry rule out of the way of the range test
        await store.set_many(session, {key: low if key != EXPIRY else high})
        assert store.get(key) == (low if key != EXPIRY else high)


async def test_freshness_rejects_unknown_choice(
    store: SettingsStore, async_session_factory: async_sessionmaker
) -> None:
    async with async_session_factory() as session:
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(session, {"inbox.freshness": "stale"})
        await store.set_many(session, {"inbox.freshness": "snapshot"})
    assert store.get("inbox.freshness") == "snapshot"


async def test_warning_days_must_stay_below_expiry_days(
    store: SettingsStore, async_session_factory: async_sessionmaker
) -> None:
    async with async_session_factory() as session:
        # both in one call
        with pytest.raises(InvalidSettingValueError) as both:
            await store.set_many(session, {EXPIRY: 5, WARNING: 5})
        assert sorted(both.value.keys) == sorted([EXPIRY, WARNING])
        # one key against the effective stored value of the other
        with pytest.raises(InvalidSettingValueError) as only_warning:
            await store.set_many(session, {WARNING: 30})  # expiry default is 30
        assert sorted(only_warning.value.keys) == sorted([EXPIRY, WARNING])
        await store.set_many(session, {EXPIRY: 10, WARNING: 9})
        with pytest.raises(InvalidSettingValueError):
            await store.set_many(session, {EXPIRY: 9})  # shrinks below the stored warning
        # a rejected save stores nothing
        assert (store.get(EXPIRY), store.get(WARNING)) == (10, 9)
        # a reset (None) falls back to the defaults 30 / 3, which are consistent
        await store.set_many(session, {EXPIRY: None, WARNING: None})
        assert (store.get(EXPIRY), store.get(WARNING)) == (30, 3)
