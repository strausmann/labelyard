# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``images.*`` settings of the picture cache (ADR 0078): defaults and ranges."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.config import get_settings
from app.security.secret_box import SecretBox
from app.settings_store import SETTINGS, InvalidSettingValueError, SettingsStore
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

DEFAULTS = {
    "images.cache_budget_mib": 200,
    "images.cache_ttl_days": 7,
    "images.cache_share_percent": 50,
}
RANGES = {
    "images.cache_budget_mib": (1, 102_400),
    "images.cache_ttl_days": (1, 365),
    "images.cache_share_percent": (10, 100),
}


@pytest.fixture(autouse=True)
def _fresh_settings() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_image_defaults_and_no_env_field() -> None:
    assert {k: SETTINGS[k].default for k in DEFAULTS} == DEFAULTS
    assert all(SETTINGS[k].kind == "int" and SETTINGS[k].env_field is None for k in DEFAULTS)


@pytest.mark.parametrize(("key", "bounds"), list(RANGES.items()))
async def test_range_is_enforced_at_both_ends(
    async_session_factory: async_sessionmaker[AsyncSession], key: str, bounds: tuple[int, int]
) -> None:
    store = SettingsStore(SecretBox(b"test-secret-key-0123456789abcdef"))
    low, high = bounds
    async with async_session_factory() as session:
        for bad in (low - 1, high + 1):
            with pytest.raises(InvalidSettingValueError):
                await store.set_many(session, {key: bad})
        await store.set_many(session, {key: high})
    assert store.get(key) == high
