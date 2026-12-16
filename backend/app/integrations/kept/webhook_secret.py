# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The shared secret of the Kept label webhook: rotation with an overlap, removal, fingerprint.

The secret authenticates every incoming Kept print request. It is kept in the settings store as
managed secrets (sealed at rest, never part of ``describe`` or the export) and only this class
writes them, through ``SettingsStore.set_managed``. Nothing here returns, logs or raises the
secret: callers get the fingerprint, the first eight hex digits of a salted SHA-256.

A rotation keeps the old secret for one hour, so Kept can be switched over without a gap.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.settings_store import SecretState, SettingsStore
from app.settings_store.registry import (
    KEPT_WEBHOOK_ENABLED_KEY,
    KEPT_WEBHOOK_PREVIOUS_KEY,
    KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY,
    KEPT_WEBHOOK_SECRET_KEY,
)

OVERLAP_SECONDS = 3600
SECRET_MIN_LENGTH = 32
SECRET_MAX_LENGTH = 256
_FINGERPRINT_SALT = "labelyard-kept-webhook:"


class KeptSecretError(Exception):
    """Base class; ``code`` is the machine-readable error code. Messages never hold a secret."""

    code = "kept_secret_error"


class KeptSecretInvalidError(KeptSecretError):
    code = "secret_invalid"


class KeptSecretRequiredError(KeptSecretError):
    code = "secret_required"


@dataclass(frozen=True)
class Rotation:
    fingerprint: str
    previous_valid_until: int | None


def _fingerprint(secret: str) -> str:
    return hashlib.sha256((_FINGERPRINT_SALT + secret).encode()).hexdigest()[:8]


def _check_shape(secret: str) -> None:
    """32 to 256 printable ASCII characters without a space; the message names no value."""
    if not SECRET_MIN_LENGTH <= len(secret) <= SECRET_MAX_LENGTH:
        raise KeptSecretInvalidError(
            f"the secret must be {SECRET_MIN_LENGTH} to {SECRET_MAX_LENGTH} characters"
        )
    if any(not 0x21 <= ord(c) <= 0x7E for c in secret):
        raise KeptSecretInvalidError("the secret must be printable ASCII without spaces")


class KeptWebhookSecrets:
    def __init__(self, store: SettingsStore, clock: Callable[[], float] = time.time) -> None:
        self._store = store
        self._clock = clock
        self._lock = asyncio.Lock()

    # -- reading ------------------------------------------------------------

    def _current(self) -> str:
        return str(self._store.get(KEPT_WEBHOOK_SECRET_KEY) or "")

    def _previous_until(self) -> int:
        return int(self._store.get(KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY) or 0)

    def _previous_live(self) -> str:
        previous = str(self._store.get(KEPT_WEBHOOK_PREVIOUS_KEY) or "")
        return previous if previous and self._clock() < self._previous_until() else ""

    def enabled(self) -> bool:
        return bool(self._store.get(KEPT_WEBHOOK_ENABLED_KEY))

    def secret_state(self) -> SecretState:
        """``not_set``, ``ok`` or ``undecryptable`` (a lost ``LABELYARD_SECRET_KEY``)."""
        return self._store.secret_state(KEPT_WEBHOOK_SECRET_KEY)

    def candidates(self) -> list[bytes]:
        """The secrets a request may present: the current one, then the previous while it lives.

        Empty when there is no current secret (none set, or one that cannot be opened): the
        webhook then refuses every call.
        """
        current = self._current()
        if not current:
            return []
        found = [current.encode()]
        if previous := self._previous_live():
            found.append(previous.encode())
        return found

    def fingerprint(self) -> str | None:
        current = self._current()
        return _fingerprint(current) if current else None

    def previous_valid_until(self) -> int | None:
        return self._previous_until() if self._previous_live() else None

    # -- writing ------------------------------------------------------------

    async def rotate(self, session: AsyncSession, secret: str) -> Rotation:
        """Make ``secret`` the current one; the old one stays valid for an hour.

        One transaction: a failure leaves the old state whole.
        """
        _check_shape(secret)
        async with self._lock:
            current = self._current()
            until = math.ceil(self._clock()) + OVERLAP_SECONDS if current else None
            await self._store.set_managed(
                session,
                {
                    KEPT_WEBHOOK_SECRET_KEY: secret,
                    KEPT_WEBHOOK_PREVIOUS_KEY: current,
                    KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY: until,
                },
            )
        return Rotation(fingerprint=_fingerprint(secret), previous_valid_until=until)

    async def remove(self, session: AsyncSession) -> None:
        """Remove both secrets and switch the webhook off."""
        async with self._lock:
            await self._store.set_managed(
                session,
                {
                    KEPT_WEBHOOK_SECRET_KEY: "",
                    KEPT_WEBHOOK_PREVIOUS_KEY: "",
                    KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY: None,
                    KEPT_WEBHOOK_ENABLED_KEY: False,
                },
            )

    async def _drop_previous_unlocked(self, session: AsyncSession) -> None:
        """The write alone: the caller holds the lock (an ``asyncio.Lock`` is not reentrant)."""
        await self._store.set_managed(
            session, {KEPT_WEBHOOK_PREVIOUS_KEY: "", KEPT_WEBHOOK_PREVIOUS_UNTIL_KEY: None}
        )

    async def drop_previous(self, session: AsyncSession) -> None:
        async with self._lock:
            await self._drop_previous_unlocked(session)

    async def drop_expired_previous(self, session: AsyncSession) -> bool:
        """The cleanup step: forget a previous secret whose hour is over.

        The expiry is judged inside the lock: a rotation that ran meanwhile installed a fresh
        previous secret, which must not be dropped on the strength of the old one's expiry.
        """
        async with self._lock:
            if self._store.secret_state(KEPT_WEBHOOK_PREVIOUS_KEY) == "not_set":
                return False
            if self._clock() < self._previous_until():
                return False
            await self._drop_previous_unlocked(session)
            return True

    async def set_enabled(self, session: AsyncSession, enabled: bool) -> None:
        async with self._lock:
            # Checked inside the lock: a removal that ran meanwhile must not be undone.
            if enabled and not self._current():
                raise KeptSecretRequiredError("set a secret before the webhook is enabled")
            await self._store.set_managed(session, {KEPT_WEBHOOK_ENABLED_KEY: enabled})
