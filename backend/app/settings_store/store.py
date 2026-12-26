# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Runtime settings store.

D4: an environment variable wins over a stored value; such a setting is *locked*.
D5: secrets are sealed with ``LABELYARD_SECRET_KEY`` and are write-only: the store
returns plaintext only inside the process, never through :meth:`SettingsStore.describe`.

A secret belonging to an integration is bound to the URL it was saved with and is only
used for that URL; pointing the integration somewhere else requires re-entering it.
"""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings, is_placeholder_secret
from app.models.app_setting import AppSetting
from app.render_limits import MAX_CONCURRENT_RENDERS_LIMIT, MIN_CONCURRENT_RENDERS
from app.schemas.settings_api import SettingView
from app.security.secret_box import SecretBox, UndecryptableSecret, secret_box_from_settings
from app.settings_store.registry import (
    ALWAYS_LOCKED,
    IMAGE_INT_RANGES,
    INBOX_EXPIRY_KEY,
    INBOX_INT_RANGES,
    INBOX_WARNING_KEY,
    INTEGRATIONS,
    KEPT_LABEL_COPIES_RANGE,
    KEPT_LABEL_KINDS,
    MANAGED_KEYS,
    PAPERLESS_ASN_PREFIX_KEY,
    PAPERLESS_ASN_PREFIX_MAX,
    PAPERLESS_ASN_STALE_DAYS_KEY,
    PAPERLESS_ASN_STALE_DAYS_RANGE,
    PAPERLESS_NAME_KEY,
    PAPERLESS_NAME_MAX,
    SETTINGS,
    SPOOLMAN_AUTH_MODE_KEY,
    SPOOLMAN_HEADER_VALUE_KEY,
    SPOOLMAN_PASSWORD_KEY,
    SettingDef,
    credential_problem,
    header_name_problem,
    integration_active_secret_keys,
    integration_secret_keys,
    integration_url_key,
)
from app.sheets.limits import MAX_ACTIVE_LIMIT
from app.sheets.text import check_http_url, sanitise_text

_log = logging.getLogger(__name__)


SecretState = Literal["not_set", "ok", "undecryptable"]


class SettingsError(Exception):
    """Base class; ``code`` is the machine-readable error code of the API."""

    code = "settings_error"

    def __init__(self, message: str, *, keys: list[str] | None = None) -> None:
        super().__init__(message)
        self.keys = keys or []


class UnknownSettingError(SettingsError):
    code = "unknown_setting"


class InvalidSettingValueError(SettingsError):
    code = "invalid_value"


class SettingManagedError(SettingsError):
    code = "setting_managed"


class SettingLockedError(SettingsError):
    code = "setting_locked"


class UrlRequiredForSecretError(SettingsError):
    code = "url_required_for_secret"


class SecretRequiredForNewUrlError(SettingsError):
    code = "secret_required_for_new_url"


class SecretAddressRequiredError(SettingsError):
    code = "secret_address_required"


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/")


def strip_userinfo(url: str) -> str:
    """Remove ``user:pass@`` from a URL before it is shown anywhere.

    The one helper: the settings description and the detail of a Paperless connection use it.
    An address that cannot be read gives ``""`` (it is not shown at all).
    """
    try:
        parts = urlsplit(url)
        if parts.username is None and parts.password is None:
            return url
        host = parts.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        netloc = host if parts.port is None else f"{host}:{parts.port}"
        return parts._replace(netloc=netloc).geturl()
    except ValueError:
        return ""


_SPOOLMAN_HEADER_NAME_KEY = "integrations.spoolman.header_name"
_SPOOLMAN_USERNAME_KEY = "integrations.spoolman.username"
_SPOOLMAN_SENT_SECRET_KEYS = frozenset({SPOOLMAN_PASSWORD_KEY, SPOOLMAN_HEADER_VALUE_KEY})

_SHEET_CAP_KEYS = frozenset({"sheets.max_active", "sheets.max_active_per_type"})
KEPT_COPIES_KEYS = frozenset(f"integrations.kept.label.{kind}.copies" for kind in KEPT_LABEL_KINDS)


def _validate(d: SettingDef, value: Any) -> Any:
    """Return the normalised value or raise; the message never contains the value."""

    def bad(msg: str) -> InvalidSettingValueError:
        return InvalidSettingValueError(f"{d.key}: {msg}", keys=[d.key])

    kind = d.kind
    if kind == "bool":
        if not isinstance(value, bool):
            raise bad("expected a boolean")
        return value
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise bad("expected an integer")
        if d.key == "jobs.retention_days" and not 1 <= value <= 3650:
            raise bad("must be between 1 and 3650")
        if d.key == "render.max_concurrent" and not (
            MIN_CONCURRENT_RENDERS <= value <= MAX_CONCURRENT_RENDERS_LIMIT
        ):
            raise bad(
                f"must be between {MIN_CONCURRENT_RENDERS} and {MAX_CONCURRENT_RENDERS_LIMIT}"
            )
        if d.key in _SHEET_CAP_KEYS and not 1 <= value <= MAX_ACTIVE_LIMIT:
            raise bad(f"must be between 1 and {MAX_ACTIVE_LIMIT}")
        if d.key in INBOX_INT_RANGES or d.key in IMAGE_INT_RANGES:
            low, high = (INBOX_INT_RANGES | IMAGE_INT_RANGES)[d.key]
            if not low <= value <= high:
                raise bad(f"must be between {low} and {high}")
        if d.key == PAPERLESS_ASN_STALE_DAYS_KEY and not (
            PAPERLESS_ASN_STALE_DAYS_RANGE[0] <= value <= PAPERLESS_ASN_STALE_DAYS_RANGE[1]
        ):
            raise bad(
                f"must be between {PAPERLESS_ASN_STALE_DAYS_RANGE[0]} "
                f"and {PAPERLESS_ASN_STALE_DAYS_RANGE[1]}"
            )
        if d.key in KEPT_COPIES_KEYS and not (
            KEPT_LABEL_COPIES_RANGE[0] <= value <= KEPT_LABEL_COPIES_RANGE[1]
        ):
            raise bad(
                f"must be between {KEPT_LABEL_COPIES_RANGE[0]} and {KEPT_LABEL_COPIES_RANGE[1]}"
            )
        return value
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise bad("expected a number")
        if not 0 < value <= 300:
            raise bad("must be greater than 0 and at most 300")
        return float(value)
    if not isinstance(value, str):
        raise bad("expected a string")
    if kind == "secret":
        # Printable ASCII only: the value ends up in an HTTP header.
        if len(value) > 4096 or any(not 0x20 <= ord(c) <= 0x7E for c in value):
            raise bad("must be printable ASCII")
        if d.key in _SPOOLMAN_SENT_SECRET_KEYS and value and (problem := credential_problem(value)):
            raise bad(problem)
        if d.key == "access.webhook_api_key":
            value = value.strip()
            if is_placeholder_secret(value):
                raise bad("is the placeholder from .env.example; generate a key instead")
            if value and len(value) < 32:
                raise bad("must be empty or at least 32 characters")
        return value
    text = value.strip()
    if kind == "enum":
        if text not in d.choices:
            raise bad("must be one of: " + ", ".join(d.choices))
        return text
    if kind == "url":
        if text == "":
            return ""
        try:
            parts = urlsplit(text)
            host = parts.hostname
            _ = parts.port
        except ValueError:
            raise bad("not a valid URL") from None
        if parts.scheme not in ("http", "https") or not host or len(text) > 2048:
            raise bad("must be an http(s) URL")
        if parts.username is not None or parts.password is not None:
            raise bad("credentials in the URL are not allowed")
        if d.key.endswith(".web_url") and ("?" in text or "#" in text):
            # #247: a web address is a base; links append the item's path, query and fragment.
            raise bad("a web address has no query or fragment")
        if any(c.isspace() for c in text):
            raise bad("not a valid URL")
        if d.key.endswith(".web_url"):
            # #204 note 2: a web address people open must not hide a look-alike host.
            try:
                check_http_url(text)
            except ValueError as exc:
                raise bad(str(exc)) from None
        return _norm_url(text)
    # str
    if d.key == PAPERLESS_NAME_KEY:
        # The name of a connection, cleaned as the name of a table connection is (one rule).
        try:
            return sanitise_text(value, max_len=PAPERLESS_NAME_MAX, required=True)
        except ValueError:
            raise bad(f"must be 1 to {PAPERLESS_NAME_MAX} characters") from None
    if len(text) > 256:
        raise bad("too long")
    if d.key == _SPOOLMAN_HEADER_NAME_KEY and text:
        problem = header_name_problem(text)
        if problem:
            raise bad(problem)
    if d.key == _SPOOLMAN_USERNAME_KEY and ":" in text:
        raise bad("must not contain a colon")
    if d.key == PAPERLESS_ASN_PREFIX_KEY and (
        not text
        or len(text) > PAPERLESS_ASN_PREFIX_MAX
        or any(not 0x21 <= ord(c) <= 0x7E for c in text)
    ):
        # The text of a label and the QR code on it: visible ASCII, no space (a digit is allowed,
        # Paperless strips the prefix before it reads the number, spec 10.1).
        raise bad(f"must be 1 to {PAPERLESS_ASN_PREFIX_MAX} visible ASCII characters, no space")
    if d.key == "general.time_zone":
        try:
            ZoneInfo(text)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise bad("unknown time zone") from None
    return text


def validate_setting_value(key: str, value: Any) -> Any:
    """The normalised ``value`` for the setting ``key``, or :class:`InvalidSettingValueError`.

    The one rule set of a setting's value, for callers that hold a value of the same kind
    outside the store (a Paperless connection's address, token, timeout and prefix, ADR 0049).
    The error names the key and never the value.
    """
    return _validate(SETTINGS[key], value)


class SettingsStore:
    def __init__(self, box: SecretBox | None = None) -> None:
        self._box = box
        self._values: dict[str, Any] = {}
        self._secrets: dict[str, str] = {}
        self._bound: dict[str, str] = {}
        self._secret_present: set[str] = set()
        self._undecryptable: set[str] = set()
        # A random handle per saved secret (stored with it) and, where none is stored, one per
        # process: caches key on it instead of on anything computed from the secret.
        self._credential_ids: dict[str, str] = {}
        self._process_credential_ids: dict[str, str] = {}
        self._subscribers: list[Callable[[set[str]], None]] = []

    # -- plumbing -----------------------------------------------------------

    def _get_box(self) -> SecretBox:
        if self._box is None:
            self._box = secret_box_from_settings(get_settings())
        return self._box

    def subscribe(self, callback: Callable[[set[str]], None]) -> None:
        self._subscribers.append(callback)

    def _notify(self, keys: set[str]) -> None:
        for cb in list(self._subscribers):
            try:
                cb(set(keys))
            except Exception:
                _log.exception("settings subscriber failed")

    # -- env ----------------------------------------------------------------

    def _env_raw(self, d: SettingDef) -> Any:
        assert d.env_field is not None
        value = getattr(get_settings(), d.env_field)
        if isinstance(value, SecretStr):
            return value.get_secret_value()
        if d.kind == "url":
            return str(value)
        return value

    def is_locked(self, key: str) -> bool:
        d = SETTINGS[key]
        if key in ALWAYS_LOCKED:
            return True
        if d.env_field is None:
            return False
        settings = get_settings()
        if d.env_field not in settings.model_fields_set:
            return False
        raw = self._env_raw(d)
        # `${VAR:-}` in compose yields an empty value; it must not lock the field.
        return not (isinstance(raw, str) and raw.strip() == "")

    # -- reading ------------------------------------------------------------

    def get(self, key: str) -> Any:
        d = SETTINGS[key]
        if d.kind == "secret":
            return self._secret_value(key)
        if self.is_locked(key):
            return self._env_raw(d)
        return self._values.get(key, d.default)

    def stored(self, key: str) -> Any:
        """The value stored for ``key``, ``None`` when none is: no default, no environment.

        For readers that must tell "never set" from "set to the default" (the Grocy label
        migration, ``app.inbox.legacy_grocy``).
        """
        return self._values.get(key)

    def _secret_value(self, key: str) -> str:
        """Plaintext of a secret, only if it may be sent to the effective URL (S1/S2)."""
        d = SETTINGS[key]
        url_key = self._url_key_for(key)
        if self.is_locked(key):
            # An environment secret is only usable together with an environment URL.
            if url_key is not None and not self.is_locked(url_key):
                return ""
            return str(self._env_raw(d))
        plain = self._secrets.get(key, "")
        if url_key is None or not plain:
            return plain
        bound = self._bound.get(key, "")
        current = _norm_url(str(self.get(url_key)))
        # Missing binding = deny.
        return plain if bound and bound == current else ""

    def credential_id(self, key: str) -> str:
        """An opaque id of the secret ``key`` as it is now, never derived from its value.

        A save of the secret gives it a fresh random id, stored beside the sealed token, so a
        restart keeps it. A secret from the environment (or an older row without an id) has an id
        that lasts as long as the process. Caches use it to tell one credential from another.
        """
        stored = None if self.is_locked(key) else self._credential_ids.get(key)
        return stored or self._process_credential_ids.setdefault(key, secrets.token_hex(8))

    def _secret_is_sent(self, key: str) -> bool:
        """Whether ``key`` goes out with a request; Spoolman's other secret is inactive."""
        for name in INTEGRATIONS:
            if key in integration_secret_keys(name):
                values = {SPOOLMAN_AUTH_MODE_KEY: self.get(SPOOLMAN_AUTH_MODE_KEY)}
                return key in integration_active_secret_keys(
                    name, values if name == "spoolman" else {}
                )
        return True

    def describe(self) -> list[SettingView]:
        views: list[SettingView] = []
        for key, d in SETTINGS.items():
            if d.deprecated or key in MANAGED_KEYS:
                continue  # still read, but no longer offered / written by a service only
            locked = self.is_locked(key)
            if d.kind == "secret":
                is_set = bool(self._env_raw(d)) if locked else key in self._secret_present
                value: Any = None
            else:
                is_set = locked or key in self._values
                value = self.get(key)
                if d.kind == "url" and isinstance(value, str):
                    value = strip_userinfo(value)
            state = "ok"
            if key in self._undecryptable and not locked:
                state = "undecryptable"
            elif d.kind == "secret" and locked and self._secret_is_sent(key):
                url_key = self._url_key_for(key)
                if url_key is not None and not self.is_locked(url_key) and self._env_raw(d):
                    state = "env_secret_needs_env_url"
            views.append(
                SettingView(
                    key=key,
                    kind=d.kind,
                    value=value,
                    is_set=is_set,
                    locked=locked,
                    state=state,  # type: ignore[arg-type]
                    choices=list(d.choices),
                )
            )
        return views

    # -- loading ------------------------------------------------------------

    async def load(self, session: AsyncSession) -> None:
        values: dict[str, Any] = {}
        secrets: dict[str, str] = {}
        bound: dict[str, str] = {}
        present: set[str] = set()
        undecryptable: set[str] = set()
        credential_ids: dict[str, str] = {}
        rows = (await session.execute(select(AppSetting))).scalars().all()
        for row in rows:
            d = SETTINGS.get(row.key)
            if d is None:
                continue
            if d.kind == "secret":
                if not row.secret_token:
                    continue
                present.add(row.key)
                bound[row.key] = _norm_url(self._bound_from_row(row))
                if credential := self._credential_id_from_row(row):
                    credential_ids[row.key] = credential
                try:
                    secrets[row.key] = self._get_box().open(row.secret_token, aad=row.key)
                except UndecryptableSecret:
                    undecryptable.add(row.key)
                    _log.warning("stored secret %s cannot be decrypted", row.key)
                continue
            if row.value_json is None:
                continue
            try:
                values[row.key] = _validate(d, json.loads(row.value_json))
            except (ValueError, SettingsError):
                _log.warning("ignoring invalid stored setting %s", row.key)
        self._values, self._secrets, self._bound = values, secrets, bound
        self._secret_present, self._undecryptable = present, undecryptable
        self._credential_ids = credential_ids

    @staticmethod
    def _credential_id_from_row(row: AppSetting) -> str:
        try:
            data = json.loads(row.value_json or "{}")
        except ValueError:
            return ""
        value = data.get("credential_id", "") if isinstance(data, dict) else ""
        return value if isinstance(value, str) else ""

    @staticmethod
    def _bound_from_row(row: AppSetting) -> str:
        try:
            data = json.loads(row.value_json or "{}")
            url = data.get("bound_url", "") if isinstance(data, dict) else ""
            return url if isinstance(url, str) else ""
        except ValueError:
            return ""

    # -- secret / URL binding -----------------------------------------------

    def _bound_url_of(self, secret_key: str) -> str | None:
        """URL a stored secret is bound to; None when no stored secret exists.

        An environment secret has no stored binding here: it is usable only with an
        environment URL, see :meth:`_secret_value`.
        """
        if self.is_locked(secret_key) or secret_key not in self._secret_present:
            return None
        return self._bound.get(secret_key, "")

    @staticmethod
    def _url_key_for(secret_key: str) -> str | None:
        for name in INTEGRATIONS:
            if secret_key in integration_secret_keys(name):
                return integration_url_key(name)
        return None

    def _check_binding(self, secret_key: str, new_url: str) -> None:
        if not new_url:
            return
        bound = self._bound_url_of(secret_key)
        if bound is not None and bound != new_url:
            raise SecretRequiredForNewUrlError(
                "the URL changed; enter the secret again so it is only sent to the new URL",
                keys=[secret_key],
            )

    def require_secret_addresses(self, values: dict[str, Any]) -> None:
        """A secret from outside names, in the same request, the address it belongs to.

        For the settings API only; services that write settings themselves are not senders that
        saw an address. Without the address the secret would be bound to whatever is stored now,
        which another admin may have changed since the sender saw it. Not asked for: a cleared
        secret, an address the container sets (it cannot be sent) and an integration that has no
        address yet (``url_required_for_secret`` says that).

        Raises:
            SecretAddressRequiredError: ``keys`` names the secrets sent without their address.
        """
        missing = []
        for key, value in values.items():
            url_key = self._url_key_for(key)
            if url_key is None or url_key in values or value in ("", None):
                continue
            if self.is_locked(key) or self.is_locked(url_key):
                continue
            if _norm_url(str(self.get(url_key) or "")):
                missing.append(key)
        if missing:
            raise SecretAddressRequiredError(
                "send the address of the integration in the same request as its secret; "
                "in the web app, reload the page",
                keys=sorted(missing),
            )

    # -- writing ------------------------------------------------------------

    def _check_inbox_warning_below_expiry(self, clean: dict[str, Any]) -> None:
        """The warning must come before the expiry, judged on the effective values.

        ``_validate`` sees one value, so the cross-key rule lives here. A key reset to ``None``
        counts as its default; a key not in this save keeps its current effective value. The
        message names the two keys and no value.
        """
        if INBOX_EXPIRY_KEY not in clean and INBOX_WARNING_KEY not in clean:
            return

        def effective(key: str) -> int:
            if key in clean:
                return int(SETTINGS[key].default if clean[key] is None else clean[key])
            return int(self.get(key))

        if effective(INBOX_WARNING_KEY) >= effective(INBOX_EXPIRY_KEY):
            raise InvalidSettingValueError(
                f"{INBOX_WARNING_KEY} must be less than {INBOX_EXPIRY_KEY}",
                keys=[INBOX_EXPIRY_KEY, INBOX_WARNING_KEY],
            )

    def secret_state(self, key: str) -> SecretState:
        """``not_set``, ``ok`` or ``undecryptable`` for a stored secret; never the value."""
        if key in self._undecryptable:
            return "undecryptable"
        return "ok" if key in self._secret_present else "not_set"

    async def set_many(self, session: AsyncSession, values: dict[str, Any]) -> None:
        managed = [k for k in values if k in MANAGED_KEYS]
        if managed:
            raise SettingManagedError("setting is managed by a service", keys=sorted(managed))
        await self._write(session, values)

    async def set_managed(self, session: AsyncSession, values: dict[str, Any]) -> None:
        """Write managed settings in one transaction; the only writer of ``MANAGED_KEYS``.

        Called by the service that owns them (``KeptWebhookSecrets``) and by nothing else.
        """
        other = [k for k in values if k not in MANAGED_KEYS]
        if other:
            raise UnknownSettingError("not a managed setting", keys=sorted(other))
        await self._write(session, values)

    async def _write(self, session: AsyncSession, values: dict[str, Any]) -> None:
        unknown = [k for k in values if k not in SETTINGS]
        if unknown:
            raise UnknownSettingError("unknown setting key", keys=sorted(unknown))
        locked = [k for k in values if self.is_locked(k)]
        if locked:
            raise SettingLockedError("setting is set by the environment", keys=sorted(locked))

        clean: dict[str, Any] = {}
        for key, value in values.items():
            d = SETTINGS[key]
            if value is None and d.kind != "secret":
                clean[key] = None  # reset to default
            else:
                clean[key] = _validate(d, value)

        self._check_inbox_warning_below_expiry(clean)

        # A secret goes only to the URL it was saved with; only the secrets that are sent
        # (Spoolman: the active auth mode, taken from this call or the stored value) count.
        # A mode switch alone activates a secret too: check it against the URL in force.
        for name in INTEGRATIONS:
            url_key = integration_url_key(name)
            mode_in_save = name == "spoolman" and SPOOLMAN_AUTH_MODE_KEY in clean
            if url_key not in clean and not mode_in_save:
                continue
            mode_value = (
                clean[SPOOLMAN_AUTH_MODE_KEY] or SETTINGS[SPOOLMAN_AUTH_MODE_KEY].default
                if mode_in_save
                else self.get(SPOOLMAN_AUTH_MODE_KEY)
            )
            active = integration_active_secret_keys(name, {SPOOLMAN_AUTH_MODE_KEY: mode_value})
            effective_url = clean[url_key] if url_key in clean else self.get(url_key)
            for sec_key in active:
                if sec_key not in clean:
                    self._check_binding(sec_key, _norm_url(str(effective_url or "")))

        for key, value in clean.items():
            pair_key = self._url_key_for(key)
            if pair_key is not None and value not in ("", None):
                effective = clean[pair_key] if pair_key in clean else self.get(pair_key)
                if not _norm_url(str(effective or "")):
                    raise UrlRequiredForSecretError(
                        "set the integration URL first; a secret is bound to its URL",
                        keys=[key],
                    )

        now = datetime.now(UTC)
        sealed: dict[str, tuple[str, str]] = {}
        new_credential_ids: dict[str, str] = {}
        for key, value in clean.items():
            d = SETTINGS[key]
            if d.kind == "secret" and value != "":
                paired_url_key = self._url_key_for(key)
                if paired_url_key is None:
                    bound_url = ""
                elif paired_url_key in clean:
                    bound_url = clean[paired_url_key] or ""
                else:
                    bound_url = _norm_url(str(self.get(paired_url_key)))
                sealed[key] = (self._get_box().seal(value, aad=key), bound_url)
                new_credential_ids[key] = secrets.token_hex(8)

        try:
            for key, value in clean.items():
                d = SETTINGS[key]
                row = await session.get(AppSetting, key)
                if d.kind == "secret":
                    if value == "":
                        if row is not None:
                            await session.delete(row)
                        continue
                    token, bound_url = sealed[key]
                    payload = json.dumps(
                        {"bound_url": bound_url, "credential_id": new_credential_ids[key]}
                    )
                    if row is None:
                        session.add(
                            AppSetting(
                                key=key, value_json=payload, secret_token=token, updated_at=now
                            )
                        )
                    else:
                        row.value_json, row.secret_token, row.updated_at = payload, token, now
                    continue
                if value is None:
                    if row is not None:
                        await session.delete(row)
                    continue
                payload = json.dumps(value)
                if row is None:
                    session.add(AppSetting(key=key, value_json=payload, updated_at=now))
                else:
                    row.value_json, row.updated_at = payload, now
            await session.commit()
        except Exception:
            await session.rollback()
            raise

        for key, value in clean.items():
            d = SETTINGS[key]
            if d.kind == "secret":
                self._undecryptable.discard(key)
                if value == "":
                    self._secrets.pop(key, None)
                    self._bound.pop(key, None)
                    self._secret_present.discard(key)
                    self._credential_ids.pop(key, None)
                else:
                    self._credential_ids[key] = new_credential_ids[key]
                    self._secrets[key] = value
                    self._bound[key] = sealed[key][1]
                    self._secret_present.add(key)
            elif value is None:
                self._values.pop(key, None)
            else:
                self._values[key] = value
        self._notify(set(clean))

    # -- test connection ----------------------------------------------------

    def _pick(self, form: dict[str, Any], key: str) -> Any:
        """The form's value for ``key`` when it is editable, else the effective one."""
        if key in form and not self.is_locked(key):
            return _validate(SETTINGS[key], form[key])
        return self.get(key)

    def resolve_spoolman_auth_fields(self, form: dict[str, Any]) -> tuple[str, str, str]:
        """Spoolman's ``(auth_mode, username, header_name)`` for a connection test.

        Form over stored, exactly as ``resolve_probe`` picks the URL; the secrets come from
        ``resolve_probe`` (inactive ones blank, URL binding checked).
        """
        return (
            str(self._pick(form, SPOOLMAN_AUTH_MODE_KEY) or "none"),
            str(self._pick(form, _SPOOLMAN_USERNAME_KEY) or ""),
            str(self._pick(form, _SPOOLMAN_HEADER_NAME_KEY) or ""),
        )

    def resolve_probe(self, name: str, form: dict[str, Any]) -> tuple[str, dict[str, str], float]:
        """Merge unsaved form values over the effective ones: ``(url, secrets, timeout)``.

        ``secrets`` maps every secret key of the integration to its value; one that must not
        be sent (not active for the auth mode) is ``""``, even when a value is stored or typed.

        Raises :class:`SecretRequiredForNewUrlError` when an active stored (or environment)
        secret would be sent to a URL it was not saved with; nothing is sent in that case.
        """
        prefix = f"integrations.{name}."
        url_key = integration_url_key(name)
        timeout_key = f"{prefix}timeout"
        for key in form:
            if key not in SETTINGS:
                raise UnknownSettingError("unknown setting key", keys=[key])
            if not key.startswith(prefix):
                raise InvalidSettingValueError(
                    f"{key}: does not belong to integration {name}", keys=[key]
                )

        pick = partial(self._pick, form)
        url = _norm_url(str(pick(url_key) or ""))
        timeout = float(pick(timeout_key))
        values = (
            {SPOOLMAN_AUTH_MODE_KEY: pick(SPOOLMAN_AUTH_MODE_KEY)} if name == "spoolman" else {}
        )
        active = integration_active_secret_keys(name, values)
        secrets: dict[str, str] = {}
        for sec_key in integration_secret_keys(name):
            if sec_key not in active:
                # Never handed out, whatever is stored, locked or typed into the form.
                secrets[sec_key] = ""
            elif sec_key in form and not self.is_locked(sec_key):
                secrets[sec_key] = _validate(SETTINGS[sec_key], form[sec_key])
            elif self.is_locked(sec_key):
                if not self.is_locked(url_key):
                    # Environment secret without an environment URL: unconfigured.
                    raise SecretRequiredForNewUrlError(
                        "the secret comes from the environment; set the URL there too",
                        keys=[sec_key],
                    )
                secrets[sec_key] = str(self._env_raw(SETTINGS[sec_key]))
            else:
                self._check_binding(sec_key, url)
                secrets[sec_key] = self._secrets.get(sec_key, "")
        return url, secrets, timeout
