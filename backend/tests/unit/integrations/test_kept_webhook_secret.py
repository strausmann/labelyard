# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept label webhook secret: lifecycle, storage, and its place in the settings store.

Every secret below is an invented test value built at runtime.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Iterator

import pytest
from app.config import get_settings
from app.integrations.kept.webhook_secret import (
    OVERLAP_SECONDS,
    KeptSecretInvalidError,
    KeptSecretRequiredError,
    KeptWebhookSecrets,
)
from app.models.app_setting import AppSetting
from app.security.secret_box import SecretBox
from app.settings_store import SettingManagedError, SettingsStore
from app.settings_store.registry import (
    KEPT_WEBHOOK_ENABLED_KEY,
    KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY,
    KEPT_WEBHOOK_SECRET_KEY,
    MANAGED_KEYS,
    SETTINGS,
    integration_secret_keys,
)
from sqlalchemy import select

KEY_A = b"test-secret-key-0123456789abcdef"
KEY_B = b"other-secret-key-0123456789abcde"
FIRST = "a" * 40
SECOND = "b" * 40
THIRD = "c" * 40


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _fresh_settings() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def store() -> SettingsStore:
    return SettingsStore(SecretBox(KEY_A))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def secrets(store: SettingsStore, clock: Clock) -> KeptWebhookSecrets:
    return KeptWebhookSecrets(store, clock)


async def test_first_secret_has_no_previous(secrets, async_session_factory) -> None:
    async with async_session_factory() as s:
        rotation = await secrets.rotate(s, FIRST)
    assert rotation.previous_valid_until is None
    assert secrets.candidates() == [FIRST.encode()]
    assert secrets.previous_valid_until() is None


async def test_rotation_moves_current_to_previous_for_60_minutes(
    secrets, clock, async_session_factory
) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        rotation = await secrets.rotate(s, SECOND)
    assert OVERLAP_SECONDS == 3600
    assert rotation.previous_valid_until == int(clock.now) + 3600
    assert secrets.candidates() == [SECOND.encode(), FIRST.encode()]
    assert secrets.previous_valid_until() == rotation.previous_valid_until


async def test_previous_not_a_candidate_after_expiry(secrets, clock, async_session_factory) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
    clock.now += 3599
    assert secrets.candidates() == [SECOND.encode(), FIRST.encode()]
    clock.now += 2  # 3601 s after the rotation
    assert secrets.candidates() == [SECOND.encode()]
    assert secrets.previous_valid_until() is None


async def test_drop_previous_removes_it_at_once(secrets, async_session_factory) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
        await secrets.drop_previous(s)
    assert secrets.candidates() == [SECOND.encode()]
    assert secrets.previous_valid_until() is None


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("x" * 31, False),
        ("x" * 32, True),
        ("x" * 256, True),
        ("x" * 257, False),
        ("x" * 15 + " " + "x" * 16, False),
        (" " + "x" * 32, False),
        ("x" * 32 + " ", False),
        ("x" * 31 + "ä", False),
        ("x" * 31 + "\n", False),
    ],
)
async def test_secret_length_and_characters(value, ok, secrets, async_session_factory) -> None:
    async with async_session_factory() as s:
        if ok:
            await secrets.rotate(s, value)
            assert secrets.candidates() == [value.encode()]
        else:
            with pytest.raises(KeptSecretInvalidError) as caught:
                await secrets.rotate(s, value)
            assert value not in str(caught.value)
            assert secrets.candidates() == []


async def test_fingerprint_changes_on_rotation_and_reveals_nothing(
    secrets, async_session_factory
) -> None:
    assert secrets.fingerprint() is None
    async with async_session_factory() as s:
        first = await secrets.rotate(s, FIRST)
        second = await secrets.rotate(s, SECOND)
    assert first.fingerprint != second.fingerprint
    assert secrets.fingerprint() == second.fingerprint
    assert len(second.fingerprint) == 8
    expected = hashlib.sha256(("labelyard-kept-webhook:" + SECOND).encode()).hexdigest()[:8]
    assert second.fingerprint == expected
    assert hashlib.sha256(SECOND.encode()).hexdigest()[:8] != expected  # salted
    assert SECOND not in second.fingerprint


async def test_remove_disables_the_webhook(secrets, store, async_session_factory) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
        await secrets.set_enabled(s, True)
        assert store.get(KEPT_WEBHOOK_ENABLED_KEY) is True
        await secrets.remove(s)
    assert secrets.candidates() == []
    assert secrets.fingerprint() is None
    assert store.get(KEPT_WEBHOOK_ENABLED_KEY) is False
    assert secrets.secret_state() == "not_set"


async def test_enabling_needs_a_secret(secrets, async_session_factory) -> None:
    async with async_session_factory() as s:
        with pytest.raises(KeptSecretRequiredError):
            await secrets.set_enabled(s, True)
        await secrets.set_enabled(s, False)


# -- the settings store ------------------------------------------------------


async def test_secret_saves_with_no_kept_url_configured(
    secrets, store, async_session_factory
) -> None:
    assert not store.get("integrations.kept.url")
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
    assert secrets.candidates() == [FIRST.encode()]
    reloaded = SettingsStore(SecretBox(KEY_A))
    async with async_session_factory() as s:
        await reloaded.load(s)
    assert KeptWebhookSecrets(reloaded).candidates() == [FIRST.encode()]


async def test_changing_the_kept_url_keeps_the_webhook_secret_verifying(
    secrets, store, async_session_factory
) -> None:
    async with async_session_factory() as s:
        await store.set_many(
            s,
            {
                "integrations.kept.url": "https://kept-one.example.invalid",
                "integrations.kept.token": "kept-token-value-for-tests",
            },
        )
        await secrets.rotate(s, FIRST)
        await store.set_many(
            s,
            {
                "integrations.kept.url": "https://kept-two.example.invalid",
                "integrations.kept.token": "another-kept-token-for-tests",
            },
        )
    assert secrets.candidates() == [FIRST.encode()]


async def test_the_admin_routes_write_through_set_managed_not_set_many(
    secrets, store, async_session_factory, monkeypatch
) -> None:
    async def forbidden(*_a, **_k):
        raise AssertionError("set_many must not be used")

    monkeypatch.setattr(store, "set_many", forbidden)
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
        await secrets.set_enabled(s, True)
        await secrets.drop_previous(s)
        await secrets.remove(s)


async def test_an_undecryptable_secret_reports_the_state_and_gives_no_candidate(
    secrets, async_session_factory
) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
    other = SettingsStore(SecretBox(KEY_B))
    async with async_session_factory() as s:
        await other.load(s)
    lost = KeptWebhookSecrets(other)
    assert lost.secret_state() == "undecryptable"
    assert lost.candidates() == []
    assert lost.fingerprint() is None


def test_webhook_keys_are_not_in_integration_secret_keys() -> None:
    kept = integration_secret_keys("kept")
    assert not set(kept) & MANAGED_KEYS
    assert kept == ("integrations.kept.token",)
    assert all(not key.startswith("integrations.") for key in MANAGED_KEYS)
    assert SETTINGS[KEPT_WEBHOOK_SECRET_KEY].env_field is None


async def test_generic_write_refuses_and_describe_lists_none(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        for key, value in (
            (KEPT_WEBHOOK_ENABLED_KEY, True),
            (KEPT_WEBHOOK_SECRET_KEY, FIRST),
            (KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY, 5),
        ):
            with pytest.raises(SettingManagedError):
                await store.set_many(s, {key: value})
    assert not [v.key for v in store.describe() if v.key in MANAGED_KEYS]


async def test_set_managed_refuses_other_keys(store, async_session_factory) -> None:
    async with async_session_factory() as s:
        with pytest.raises(Exception, match="not a managed setting"):
            await store.set_managed(s, {"general.display_name": "x"})


async def test_secret_saved_sealed_at_rest(secrets, async_session_factory) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
        rows = (await s.execute(select(AppSetting))).scalars().all()
    stored = json.dumps([[r.key, r.value_json, r.secret_token] for r in rows])
    assert FIRST not in stored
    assert SECOND not in stored
    secret_rows = [r for r in rows if r.key == KEPT_WEBHOOK_SECRET_KEY]
    assert secret_rows and secret_rows[0].secret_token


async def test_expired_previous_is_dropped_by_the_cleanup_step(
    secrets, clock, async_session_factory
) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
        assert await secrets.drop_expired_previous(s) is False  # still within the hour
        clock.now += 3601
        assert await secrets.drop_expired_previous(s) is True
        assert await secrets.drop_expired_previous(s) is False
    assert secrets.candidates() == [SECOND.encode()]


# -- ceil of the overlap -------------------------------------------------------


async def test_a_fractional_clock_never_shortens_the_overlap(
    secrets, clock, async_session_factory
) -> None:
    clock.now = 1_800_000_000.7
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        rotation = await secrets.rotate(s, SECOND)
    assert rotation.previous_valid_until == 1_800_003_601
    clock.now = 1_800_000_000.7 + 3599.9
    assert secrets.candidates() == [SECOND.encode(), FIRST.encode()]
    clock.now = 1_800_003_601.0
    assert secrets.candidates() == [SECOND.encode()]


# -- concurrency: the lock covers the check and the write ------------------------


class _Gate:
    """Holds the first ``set_managed`` call that matches ``when`` until released."""

    def __init__(self, store: SettingsStore, when) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self._real = store.set_managed
        self._when = when
        self._used = False
        store.set_managed = self._wrapped  # type: ignore[method-assign]

    async def _wrapped(self, session, values):
        if not self._used and self._when(values):
            self._used = True
            self.entered.set()
            await self.release.wait()
        await self._real(session, values)


async def _settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def test_enabling_while_the_secret_is_being_removed_stays_off(
    secrets, store, async_session_factory
) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
    gate = _Gate(store, lambda v: KEPT_WEBHOOK_SECRET_KEY in v and v[KEPT_WEBHOOK_SECRET_KEY] == "")

    async def remove() -> None:
        async with async_session_factory() as s:
            await secrets.remove(s)

    async def enable() -> None:
        async with async_session_factory() as s:
            await secrets.set_enabled(s, True)

    removing = asyncio.create_task(remove())
    await gate.entered.wait()
    enabling = asyncio.create_task(enable())
    await _settle()
    gate.release.set()
    await removing
    with pytest.raises(KeptSecretRequiredError):
        await enabling
    assert store.get(KEPT_WEBHOOK_ENABLED_KEY) is False
    assert secrets.candidates() == []


async def test_cleanup_never_drops_the_previous_secret_a_rotation_just_installed(
    secrets, store, clock, async_session_factory
) -> None:
    async with async_session_factory() as s:
        await secrets.rotate(s, FIRST)
        await secrets.rotate(s, SECOND)
    clock.now += 3601  # the previous secret (FIRST) has expired
    gate = _Gate(
        store, lambda v: KEPT_WEBHOOK_SECRET_KEY in v and v[KEPT_WEBHOOK_SECRET_KEY] == THIRD
    )

    async def rotate() -> None:
        async with async_session_factory() as s:
            await secrets.rotate(s, THIRD)

    async def cleanup() -> None:
        async with async_session_factory() as s:
            await secrets.drop_expired_previous(s)

    rotating = asyncio.create_task(rotate())
    await gate.entered.wait()
    cleaning = asyncio.create_task(cleanup())
    await _settle()
    gate.release.set()
    await asyncio.gather(rotating, cleaning)
    assert secrets.candidates() == [THIRD.encode(), SECOND.encode()]
    assert secrets.previous_valid_until() == int(clock.now) + 3600
