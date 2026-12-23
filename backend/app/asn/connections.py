# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Paperless connections and the one holder of their clients (1.9.0 P4, #151, spec 10.7).

A connection is a Paperless instance with its own address, sealed token, prefix and integer ASN
space. ``default`` is the connection of the settings (``integrations.paperless.*``): it has no row
and is changed through the settings store. Further connections are rows of
``paperless_connections``; their token is sealed with the secret box and bound to the connection's
address (ADR 0049, 0073): a change of scheme, host, port or path needs the token again, and a
probe with unsaved values sends the saved token only to the saved address.

:class:`PaperlessConnections` owns every :class:`PaperlessClient` and their whole life (Task 22
review, finding 4):

- the ``default`` client follows the settings (``store.subscribe``): a change of the address, the
  token or the timeout swaps it; an unrelated setting keeps it;
- a swap is **build, publish, retire**: the new client is built, published as the one
  :meth:`client` returns, and only then is the old one closed (``aclose``), so a request in flight
  on the old client finishes and no caller meets a closed client. The assigned-set cache lives in
  the client and goes with it;
- :meth:`aclose` (the lifespan's shutdown) closes all of them, and a call after it is
  ``PaperlessUnavailableError``, never a bare ``RuntimeError``.

The tokens of the table connections are held in memory in plain text after :meth:`load`, as the
settings store holds its secrets; no view, error, log line or representation shows one.
"""

from __future__ import annotations

import asyncio
import builtins
import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.asn.audit import audit
from app.asn.errors import AsnApiError
from app.integrations.paperless.client import (
    UNAVAILABLE_MESSAGE,
    PaperlessClient,
    PaperlessUnavailableError,
)
from app.integrations.urls import base_url as normalise_base_url
from app.models.asn import (
    AsnPrefixConfirmation,
    AsnReservation,
    AsnSeries,
    PaperlessConnection,
)
from app.repositories.write_lock import write_transaction
from app.schemas.asn import (
    ConnectionCreate,
    ConnectionDetail,
    ConnectionPatch,
    ConnectionView,
    ProbeAnswer,
    ProbeIn,
    TokenState,
    Visibility,
)
from app.security.secret_box import SecretBox, UndecryptableSecret
from app.services.errors import IntegrationNotConfiguredError
from app.settings_store import InvalidSettingValueError, SettingsStore, validate_setting_value
from app.settings_store.probes import ProbeOutcome, probe_integration
from app.settings_store.registry import (
    PAPERLESS_ASN_PREFIX_KEY,
    PAPERLESS_ASN_STALE_DAYS_KEY,
)
from app.settings_store.status_cache import StatusCache
from app.sheets.text import sanitise_text

_log = logging.getLogger(__name__)

DEFAULT_ID: Final = "default"
"""The slug of the connection that the settings hold: reserved, never a row."""
DEFAULT_NAME: Final = "Default"
MAX_CONNECTIONS: Final = 20
"""The most connections the table holds (the connection ``default`` is not counted)."""
SLUG_PATTERN: Final = re.compile(r"[a-z][a-z0-9-]{0,31}")
PROBE_TTL_S: Final = 60.0
"""How long a connection's probe result is reused for the list (one tile, as the settings show)."""

URL_KEY: Final = "integrations.paperless.url"
TOKEN_KEY: Final = "integrations.paperless.token"
TIMEOUT_KEY: Final = "integrations.paperless.timeout"
_CLIENT_KEYS: Final = frozenset({URL_KEY, TOKEN_KEY, TIMEOUT_KEY})
_PROBE_KEYS: Final = _CLIENT_KEYS | {PAPERLESS_ASN_PREFIX_KEY}

ClientFactory = Callable[[str, str, float], PaperlessClient]


@dataclass(frozen=True, slots=True)
class _Config:
    """What a table connection is, in memory; the token is plain text and never shown."""

    slug: str
    name: str
    url: str
    token: str = field(repr=False)
    token_state: TokenState
    timeout: float
    prefix: str
    stale_days: int


@dataclass(frozen=True, slots=True)
class _Probed:
    outcome: ProbeOutcome
    status: int | None
    visibility: Visibility | None
    detail: str


def _invalid(name: str) -> AsnApiError:
    return AsnApiError("asn_invalid_value", field=name)


def _check(key: str, value: object, name: str) -> Any:
    """The setting rules for a value of a connection; the error names the field only."""
    try:
        return validate_setting_value(key, value)
    except InvalidSettingValueError:
        raise _invalid(name) from None


def _clean_name(value: str) -> str:
    try:
        return sanitise_text(value, max_len=64, required=True)
    except ValueError:
        raise _invalid("name") from None


def _clean_token(value: str) -> str:
    token = _check(TOKEN_KEY, value, "token")
    if not token.strip():
        raise _invalid("token")
    return str(token)


def _clean_prefix(value: str) -> str:
    return str(_check(PAPERLESS_ASN_PREFIX_KEY, value, "prefix"))


def location(url: str) -> tuple[str, str, int | None, str]:
    """Where a request to ``url`` goes: scheme, host, port and path of the client's base address.

    Compared as such, so ``HTTPS://Host:443/`` and ``https://host`` are one place, and a changed
    scheme, host, port or path is another: the token goes with the address only.
    """
    parts = urlsplit(normalise_base_url(url, strip_api=True))
    scheme = parts.scheme.lower()
    port = parts.port if parts.port is not None else {"http": 80, "https": 443}.get(scheme)
    return scheme, (parts.hostname or "").lower(), port, parts.path


def address_key(url: str) -> tuple[str, int | None, str]:
    """The place an address names, whatever the scheme: host (lower case), effective port, path.

    Two connections with the same key are one Paperless (``http://h:443`` and ``https://h`` too).
    A trailing slash, a trailing ``/api`` and the case of the host do not matter. Another DNS name
    or an IP of the same host cannot be told apart: every connection must be a different
    Paperless, and the documentation says so.
    """
    _scheme, host, port, path = location(url)
    return host, port, path


def _without_userinfo(url: str) -> str:
    try:
        parts = urlsplit(url)
        if parts.username is None and parts.password is None:
            return url
        host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else (parts.hostname or "")
        netloc = host if parts.port is None else f"{host}:{parts.port}"
        return parts._replace(netloc=netloc).geturl()
    except ValueError:
        return ""


class PaperlessConnections:
    """The connections, their clients and their probes. See the module text."""

    def __init__(
        self,
        store: SettingsStore,
        box: SecretBox,
        *,
        client_factory: ClientFactory = PaperlessClient,
        probe_ttl: float = PROBE_TTL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._box = box
        self._factory = client_factory
        self._configs: dict[str, _Config] = {}
        self._clients: dict[str, PaperlessClient] = {}
        self._retiring: set[asyncio.Task[None]] = set()
        self._status = StatusCache(ttl=probe_ttl, clock=clock)
        self._closed = False
        store.subscribe(self._on_settings_changed)

    # -- loading and reading ---------------------------------------------------------------

    async def load(self, session: AsyncSession) -> None:
        """Read the connection rows into memory (at start, once)."""
        rows = (await session.execute(select(PaperlessConnection))).scalars().all()
        configs = {row.slug: self._config_of(row) for row in rows}
        self._configs = configs

    def _config_of(self, row: PaperlessConnection, plain: str | None = None) -> _Config:
        token_state: TokenState = "ok"
        try:
            token = plain if plain is not None else row.reveal_token(self._box)
        except UndecryptableSecret:
            _log.warning("the token of a Paperless connection cannot be decrypted")
            token, token_state = "", "undecryptable"
        return _Config(
            slug=row.slug,
            name=row.name,
            url=row.url,
            token=token,
            token_state=token_state,
            timeout=float(row.timeout),
            prefix=row.prefix,
            stale_days=int(row.stale_days),
        )

    def _exists(self, connection_id: str) -> bool:
        return connection_id == DEFAULT_ID or connection_id in self._configs

    def require(self, connection_id: str) -> None:
        """Raise ``paperless_connection_not_found`` unless the connection exists."""
        if not self._exists(connection_id):
            raise AsnApiError("paperless_connection_not_found")

    async def ensure_row_locked(self, session: AsyncSession, connection_id: str) -> None:
        """Inside a write transaction: the connection exists now (``default`` always does).

        The read is the database's, not the memory's: a delete that ran before this transaction
        took the lock is seen.
        """
        if connection_id == DEFAULT_ID:
            return
        found = await session.execute(
            select(col(PaperlessConnection.id)).where(
                col(PaperlessConnection.slug) == connection_id
            )
        )
        if found.first() is None:
            raise AsnApiError("paperless_connection_not_found")

    def prefix(self, connection_id: str) -> str:
        """The instance prefix of the label text; ``default`` reads the ASN prefix setting."""
        if connection_id == DEFAULT_ID:
            return str(self._store.get(PAPERLESS_ASN_PREFIX_KEY))
        self.require(connection_id)
        return self._configs[connection_id].prefix

    def stale_days(self, connection_id: str) -> int:
        """Days after which a printed, unscanned number is listed as stale (per connection)."""
        if connection_id == DEFAULT_ID:
            return int(self._store.get(PAPERLESS_ASN_STALE_DAYS_KEY))
        self.require(connection_id)
        return self._configs[connection_id].stale_days

    def _ids(self) -> Sequence[str]:
        rows = sorted(self._configs.values(), key=lambda c: (c.name.casefold(), c.slug))
        return [DEFAULT_ID, *(c.slug for c in rows)]

    def _stored(self, connection_id: str) -> tuple[str, str, float]:
        """The saved ``(url, token, timeout)``; the token is ``""`` when it cannot be opened."""
        if connection_id == DEFAULT_ID:
            return (
                str(self._store.get(URL_KEY) or ""),
                str(self._store.get(TOKEN_KEY) or ""),
                float(self._store.get(TIMEOUT_KEY)),
            )
        self.require(connection_id)
        cfg = self._configs[connection_id]
        return cfg.url, cfg.token, cfg.timeout

    async def _series_counts(self, session: AsyncSession) -> dict[str, int]:
        result = await session.execute(
            select(col(AsnSeries.connection_id), func.count()).group_by(
                col(AsnSeries.connection_id)
            )
        )
        return {slug: int(n) for slug, n in result.all()}

    async def list(self, session: AsyncSession) -> builtins.list[ConnectionView]:
        """``default`` first, then the table connections; no address, no token."""
        counts = await self._series_counts(session)
        ids = self._ids()
        probed = await asyncio.gather(*(self._state(slug) for slug in ids))
        return [
            self._view(slug, p, counts.get(slug, 0))
            for slug, p in zip(ids, probed, strict=True)
            if self._exists(slug)  # one removed while the probes ran is not listed
        ]

    async def detail(self, session: AsyncSession, connection_id: str) -> ConnectionDetail:
        self.require(connection_id)
        counts = await self._series_counts(session)
        return self._detail(connection_id, await self._state(connection_id), counts)

    def _view(self, connection_id: str, probed: _Probed, series_count: int) -> ConnectionView:
        name = DEFAULT_NAME if connection_id == DEFAULT_ID else self._configs[connection_id].name
        return ConnectionView(
            id=connection_id,
            name=name,
            prefix=self.prefix(connection_id),
            state=probed.outcome,
            visibility=probed.visibility,
            series_count=series_count,
            address_shared=self._shares_address(connection_id),
        )

    def _shares_address(self, connection_id: str) -> bool:
        """Whether another connection points to the same address (a warning, see the schema)."""
        mine = self._stored(connection_id)[0]
        if not mine:
            return False
        key = address_key(mine)
        others = [self._stored(other)[0] for other in self._ids() if other != connection_id]
        return any(url and address_key(url) == key for url in others)

    def _detail(
        self, connection_id: str, probed: _Probed, counts: dict[str, int]
    ) -> ConnectionDetail:
        view = self._view(connection_id, probed, counts.get(connection_id, 0))
        url, token, timeout = self._stored(connection_id)
        if connection_id == DEFAULT_ID:
            state: TokenState = "ok" if token else "not_set"
            if self._store.secret_state(TOKEN_KEY) == "undecryptable":
                state = "undecryptable"
            url = _without_userinfo(url)
        else:
            state = self._configs[connection_id].token_state
        return ConnectionDetail(
            **view.model_dump(),
            url=url,
            timeout=timeout,
            stale_days=self.stale_days(connection_id),
            token_state=state,
            editable=connection_id != DEFAULT_ID,
        )

    # -- the clients -----------------------------------------------------------------------

    def client(self, connection_id: str) -> PaperlessClient:
        """The client of a connection: the one holder, built on first use and kept until retired.

        Raises:
            PaperlessUnavailableError: the holder was shut down.
            AsnApiError: ``paperless_connection_not_found``.
            IntegrationNotConfiguredError: no address or no usable token (503).
        """
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        existing = self._clients.get(connection_id)
        if existing is not None:
            return existing
        self.require(connection_id)
        built = self._build(connection_id)
        if built is None:
            raise IntegrationNotConfiguredError("Paperless is not configured")
        self._clients[connection_id] = built
        return built

    def _build(self, connection_id: str) -> PaperlessClient | None:
        if not self._exists(connection_id):
            return None
        url, token, timeout = self._stored(connection_id)
        if not url or not token:
            return None
        try:
            return self._factory(url, token, timeout)
        except ValueError:
            # An address from the environment can bypass the settings check; the hub starts anyway.
            _log.warning("a Paperless address is not usable; the connection is not configured")
            return None

    def _swap(self, connection_id: str) -> PaperlessClient | None:
        """Build the new client and publish it (or none, when unconfigured); return the old one.

        The old client is not closed here: the caller retires it after this call, which is the
        order *build, publish, retire* (a request in flight on it finishes).
        """
        old = self._clients.get(connection_id)
        new = None if self._closed else self._build(connection_id)
        if new is None:
            self._clients.pop(connection_id, None)
        else:
            self._clients[connection_id] = new
        self._status.invalidate(connection_id)
        return old

    def _on_settings_changed(self, keys: set[str]) -> None:
        """The ``default`` connection follows its settings: swap its client, retire the old one."""
        if keys & _PROBE_KEYS:
            self._status.invalidate(DEFAULT_ID)
        if not keys & _CLIENT_KEYS:
            return
        old = self._swap(DEFAULT_ID)
        if old is None:
            return
        try:
            task = asyncio.get_running_loop().create_task(old.aclose())
        except RuntimeError:  # no running loop (a sync caller): nothing is in flight
            return
        self._retiring.add(task)
        task.add_done_callback(self._retiring.discard)

    async def aclose(self) -> None:
        """Close every client (the lifespan's shutdown). Safe to call more than once."""
        self._closed = True
        clients = list(self._clients.values())
        self._clients.clear()
        retiring = list(self._retiring)
        await asyncio.gather(*(c.aclose() for c in clients), *retiring, return_exceptions=True)

    # -- writes ----------------------------------------------------------------------------

    async def create(
        self, session: AsyncSession, data: ConnectionCreate, *, actor: str
    ) -> ConnectionDetail:
        slug = data.slug
        if slug.lower() == DEFAULT_ID:
            raise AsnApiError("paperless_connection_slug_reserved", field="slug")
        if SLUG_PATTERN.fullmatch(slug) is None:
            raise _invalid("slug")
        name = _clean_name(data.name)
        url = _check(URL_KEY, data.url, "url")
        if not url:
            raise _invalid("url")
        token = _clean_token(data.token)
        timeout = float(_check(TIMEOUT_KEY, data.timeout, "timeout"))
        prefix = _clean_prefix(data.prefix)
        stale_days = int(_check(PAPERLESS_ASN_STALE_DAYS_KEY, data.stale_days, "stale_days"))
        try:
            async with write_transaction(session):
                count = (
                    await session.execute(select(func.count()).select_from(PaperlessConnection))
                ).scalar_one()
                if count >= MAX_CONNECTIONS:
                    raise AsnApiError("paperless_connection_limit")
                taken = await session.execute(
                    select(col(PaperlessConnection.id)).where(col(PaperlessConnection.slug) == slug)
                )
                if taken.first() is not None:
                    raise AsnApiError("paperless_connection_exists", field="slug")
                if await self._address_taken_locked(session, url):
                    raise AsnApiError("paperless_connection_address_in_use", field="url")
                row = PaperlessConnection(  # type: ignore[call-arg]  # the sealed token is set next
                    slug=slug,
                    name=name,
                    url=url,
                    timeout=timeout,
                    prefix=prefix,
                    stale_days=stale_days,
                )
                row.set_token(self._box, token)
                session.add(row)
                await session.flush()
                await session.commit()
        except IntegrityError:
            raise AsnApiError("paperless_connection_exists", field="slug") from None
        self._configs[slug] = self._config_of(row, plain=token)
        self._swap(slug)  # nothing to retire: the connection is new
        audit("connection created", actor=actor, connection=slug)
        return await self.detail(session, slug)

    async def update(
        self, session: AsyncSession, connection_id: str, data: ConnectionPatch, *, actor: str
    ) -> ConnectionDetail:
        if connection_id == DEFAULT_ID:
            raise AsnApiError("paperless_connection_default_in_settings")
        self.require(connection_id)
        if data.slug is not None and data.slug != connection_id:
            raise AsnApiError("paperless_connection_slug_immutable", field="slug")
        sent = {name for name in data.model_fields_set if getattr(data, name) is not None}
        sent.discard("slug")
        name = _clean_name(data.name) if data.name is not None else None
        url = _check(URL_KEY, data.url, "url") if data.url is not None else None
        if url is not None and not url:
            raise _invalid("url")
        token = _clean_token(data.token) if data.token is not None else None
        timeout = (
            float(_check(TIMEOUT_KEY, data.timeout, "timeout"))
            if data.timeout is not None
            else None
        )
        prefix = _clean_prefix(data.prefix) if data.prefix is not None else None
        stale_days = (
            int(_check(PAPERLESS_ASN_STALE_DAYS_KEY, data.stale_days, "stale_days"))
            if data.stale_days is not None
            else None
        )
        try:
            async with write_transaction(session):
                row = await self._row_locked(session, connection_id)
                if url is not None and token is None and location(url) != location(row.url):
                    raise AsnApiError("paperless_token_required", field="token")
                if (
                    url is not None
                    and address_key(url) != address_key(row.url)
                    and await self._address_taken_locked(session, url, own=connection_id)
                ):
                    raise AsnApiError("paperless_connection_address_in_use", field="url")
                if name is not None:
                    row.name = name
                if url is not None:
                    row.url = url
                if timeout is not None:
                    row.timeout = timeout
                if prefix is not None:
                    row.prefix = prefix
                if stale_days is not None:
                    row.stale_days = stale_days
                if token is not None:
                    row.set_token(self._box, token)
                session.add(row)
                await session.flush()
                await session.commit()
        except IntegrityError:
            raise AsnApiError("asn_write_conflict") from None
        previous = self._configs[connection_id]
        kept = previous.token if previous.token_state == "ok" else None
        self._configs[connection_id] = self._config_of(row, plain=token if token else kept)
        old = self._swap(connection_id)
        if old is not None:
            await old.aclose()
        audit("connection changed", actor=actor, connection=connection_id, fields=sent)
        return await self.detail(session, connection_id)

    async def delete(self, session: AsyncSession, connection_id: str, *, actor: str) -> None:
        if connection_id == DEFAULT_ID:
            raise AsnApiError("paperless_connection_in_use")
        self.require(connection_id)
        try:
            async with write_transaction(session):
                row = await self._row_locked(session, connection_id)
                series = (
                    await session.execute(
                        select(func.count())
                        .select_from(AsnSeries)
                        .where(col(AsnSeries.connection_id) == connection_id)
                    )
                ).scalar_one()
                reservations = (
                    await session.execute(
                        select(func.count())
                        .select_from(AsnReservation)
                        .where(col(AsnReservation.connection_id) == connection_id)
                    )
                ).scalar_one()
                if series or reservations:
                    raise AsnApiError("paperless_connection_in_use")
                await session.execute(
                    delete(AsnPrefixConfirmation).where(
                        col(AsnPrefixConfirmation.connection_id) == connection_id
                    )
                )
                await session.delete(row)
                await session.flush()
                await session.commit()
        except IntegrityError:
            raise AsnApiError("paperless_connection_in_use") from None
        self._configs.pop(connection_id, None)
        old = self._swap(connection_id)
        if old is not None:
            await old.aclose()
        audit("connection deleted", actor=actor, connection=connection_id)

    async def _address_taken_locked(
        self, session: AsyncSession, url: str, *, own: str | None = None
    ) -> bool:
        """Inside a write transaction: another connection (``default`` too) has this address.

        The rows are read from the database, so a connection added a moment ago by another
        request is seen: two creates of one address cannot both pass.
        """
        key = address_key(url)
        default_url = str(self._store.get(URL_KEY) or "")
        if own != DEFAULT_ID and default_url and address_key(default_url) == key:
            return True
        rows = await session.execute(
            select(col(PaperlessConnection.slug), col(PaperlessConnection.url))
        )
        return any(slug != own and address_key(other) == key for slug, other in rows.all())

    async def _row_locked(self, session: AsyncSession, connection_id: str) -> PaperlessConnection:
        found = await session.execute(
            select(PaperlessConnection).where(col(PaperlessConnection.slug) == connection_id)
        )
        row = found.scalars().first()
        if row is None:
            raise AsnApiError("paperless_connection_not_found")
        return row

    # -- the probe -------------------------------------------------------------------------

    async def _state(self, connection_id: str) -> _Probed:
        """The probe result of the saved connection, cached for a minute."""
        cached = self._status.get(connection_id)
        if cached is not None:
            return cached  # type: ignore[no-any-return]
        generation = self._status.generation(connection_id)
        try:
            probed = await self._probe_values(
                connection_id, *self._stored(connection_id), saved=True
            )
        except Exception:
            _log.warning("a Paperless probe failed unexpectedly")
            probed = _Probed("error", None, None, "error")
        self._status.put(connection_id, probed, generation)
        return probed

    async def probe(self, connection_id: str, unsaved: ProbeIn | None = None) -> ProbeAnswer:
        """Test a connection, with its saved values or with unsaved ones.

        The saved token goes only to the saved address: unsaved values that name another place
        (scheme, host, port or path) need a token of their own, else nothing is sent and the
        answer is ``paperless_token_required``. The answer carries the outcome, Paperless' HTTP
        status and the fixed detail of the probe; the visibility warning of a connected probe
        never changes the outcome.
        """
        self.require(connection_id)
        typed = unsaved is not None and any(
            value is not None for value in (unsaved.url, unsaved.token, unsaved.timeout)
        )
        if connection_id == DEFAULT_ID and typed:
            raise AsnApiError("paperless_connection_default_in_settings")
        url, token, timeout = self._stored(connection_id)
        saved = True
        if unsaved is not None and typed:
            if unsaved.url is not None:
                new_url = _check(URL_KEY, unsaved.url, "url")
                if location(new_url) != location(url) and unsaved.token is None:
                    raise AsnApiError("paperless_token_required", field="token")
                url = new_url
            if unsaved.token is not None:
                token = _clean_token(unsaved.token)
            if unsaved.timeout is not None:
                timeout = float(_check(TIMEOUT_KEY, unsaved.timeout, "timeout"))
            saved = False
        generation = self._status.generation(connection_id)
        probed = await self._probe_values(connection_id, url, token, timeout, saved=saved)
        if saved:
            self._status.put(connection_id, probed, generation)
        return ProbeAnswer(
            outcome=probed.outcome,
            status=probed.status,
            visibility=probed.visibility,
            detail=probed.detail,
        )

    async def _probe_values(
        self, connection_id: str, url: str, token: str, timeout: float, *, saved: bool
    ) -> _Probed:
        if not url or not token:
            return _Probed("not_configured", None, None, "no address or token")
        result = await probe_integration("paperless", url=url, secret=token, timeout=timeout)
        visibility: Visibility | None = None
        if result.outcome == "connected":
            visibility = await self._visibility(connection_id, url, token, timeout, saved=saved)
        return _Probed(result.outcome, result.status, visibility, result.detail)

    async def _visibility(
        self, connection_id: str, url: str, token: str, timeout: float, *, saved: bool
    ) -> Visibility:
        """Whether the token's user sees every document; ``unverified`` when it cannot be told."""
        temporary: PaperlessClient | None = None
        try:
            if saved:
                client = self.client(connection_id)
            else:
                temporary = client = self._factory(url, token, timeout)
            return await client.visibility()
        except (PaperlessUnavailableError, IntegrationNotConfiguredError, AsnApiError, ValueError):
            return "unverified"
        finally:
            if temporary is not None:
                await temporary.aclose()
