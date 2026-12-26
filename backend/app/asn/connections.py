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

**Probes (fix round 1, review finding 2).** A Paperless can hang for the whole timeout, so nothing
waits for it while it holds a pooled database connection or a transaction (ADR 0069, rule 3):

- one probe per connection runs at a time, as a task of its own; the list, the detail and an
  explicit probe share it, and a caller that is cancelled does not stop it;
- the list and the detail answer at once with the last known state (``checking`` while none is
  known) and start a probe in the background when the state is out of date;
- a save follows the pattern of ``PUT /api/v1/settings`` for the other integrations: write,
  invalidate the cached state, answer, without asking Paperless; the next read asks. It answers
  ``checking`` first.

The tokens of the table connections are held in memory in plain text after :meth:`load`, as the
settings store holds its secrets; no view, error, log line or representation shows one.
"""

from __future__ import annotations

import asyncio
import builtins
import ipaddress
import json
import logging
import re
import socket
import string
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, cast
from urllib.parse import urlsplit

import httpx
import idna
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.asn.audit import audit
from app.asn.errors import AsnApiError, AsnNotConfiguredError
from app.asn.last_known import LastKnown
from app.integrations.paperless.client import (
    UNAVAILABLE_MESSAGE,
    PaperlessClient,
    PaperlessUnavailableError,
)
from app.integrations.urls import base_url as normalise_base_url
from app.models.asn import (
    AsnPrefixConfirmation,
    AsnSeries,
    PaperlessConnection,
)
from app.repositories.write_lock import write_transaction
from app.schemas.asn import (
    ConnectionCreate,
    ConnectionDetail,
    ConnectionPatch,
    ConnectionState,
    ConnectionView,
    ProbeAnswer,
    ProbeIn,
    TokenState,
    Visibility,
)
from app.security.secret_box import SecretBox, UndecryptableSecret
from app.services.errors import IntegrationNotConfiguredError
from app.settings_store import (
    InvalidSettingValueError,
    SettingsStore,
    strip_userinfo,
    validate_setting_value,
)
from app.settings_store.probes import ProbeOutcome, probe_integration
from app.settings_store.registry import (
    PAPERLESS_ASN_PREFIX_KEY,
    PAPERLESS_ASN_STALE_DAYS_KEY,
    PAPERLESS_NAME_KEY,
)
from app.settings_store.status_cache import StatusCache
from app.sheets.text import sanitise_text

_log = logging.getLogger(__name__)

DEFAULT_ID: Final = "default"
"""The slug of the connection that the settings hold: reserved, never a row."""
MAX_CONNECTIONS: Final = 20
"""The most connections the table holds (the connection ``default`` is not counted)."""
SLUG_PATTERN: Final = re.compile(r"[a-z][a-z0-9-]{0,31}")
PROBE_TTL_S: Final = 60.0
"""How long a connection's probe result is reused for the list (one tile, as the settings show)."""
_JOIN_ATTEMPTS: Final = 3
"""How often an explicit probe joins the probe of newer values after an edit cancelled its own."""
PROBE_DEADLINE_S: Final = 60.0
"""The most a whole probe takes (the reachability request and the visibility check together),
whatever the connection's timeout (up to 300 s) and the number of requests the check sends."""

URL_KEY: Final = "integrations.paperless.url"
TOKEN_KEY: Final = "integrations.paperless.token"
TIMEOUT_KEY: Final = "integrations.paperless.timeout"
_CLIENT_KEYS: Final = frozenset({URL_KEY, TOKEN_KEY, TIMEOUT_KEY})
_PROBE_KEYS: Final = _CLIENT_KEYS | {PAPERLESS_ASN_PREFIX_KEY}

ClientFactory = Callable[[str, str, float], PaperlessClient]

AddressKey = tuple[str, int | None, str]
"""Host, port (``None`` for the default ports) and path: what :func:`address_key` returns."""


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
    outcome: ConnectionState
    status: int | None
    visibility: Visibility | None
    detail: str


_CHECKING: Final = _Probed("checking", None, None, "checking")


@dataclass(frozen=True, slots=True)
class _Running:
    """The probe that runs for a connection, and the generation of its values it started with."""

    generation: int
    task: asyncio.Task[_Probed]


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
    scheme, host, port or path is another: the token goes with the address only. This is the
    strict question (where may the token be sent), not "which Paperless is that"
    (:func:`address_key`).
    """
    parts = urlsplit(normalise_base_url(url, strip_api=True))
    scheme = parts.scheme.lower()
    port = parts.port if parts.port is not None else {"http": 80, "https": 443}.get(scheme)
    return scheme, (parts.hostname or "").lower(), port, parts.path


_UNRESERVED: Final = frozenset(string.ascii_letters + string.digits + "-._~")
_ESCAPE: Final = re.compile(r"%([0-9A-Fa-f]{2})")
_DEFAULT_PORT: Final = {"http": 80, "https": 443}
_NUMERIC_HOST: Final = re.compile(r"[0-9a-fA-FxX.]+")
"""What a legacy numeric IPv4 spelling is made of (``127.1``, ``2130706433``, ``0x7f.0.0.1``)."""


def _unescape_unreserved(path: str) -> str:
    """RFC 3986 6.2.2.2: decode the escapes of unreserved characters, upper-case all others.

    ``%64`` is ``d``, ``%2e`` is ``.``; ``%2f`` stays an escape (a slash that is not a separator).
    """

    def one(match: re.Match[str]) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in _UNRESERVED else match.group(0).upper()

    return _ESCAPE.sub(one, path)


def _ip_of(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The IP address a host text is, in any spelling the resolver reads as one, else ``None``.

    ``ipaddress`` reads the canonical forms; the legacy numeric IPv4 spellings (``127.1``,
    ``2130706433``, ``0x7f.0.0.1``) are read by the C library's own rule (``inet_aton``), the one
    the resolver applies to the same text. A text that is not made of digits, hex letters, ``x``
    and dots is a name and never reaches it (``inet_aton`` forgives trailing text).
    """
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    if _NUMERIC_HOST.fullmatch(host):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(host))
        except (OSError, ValueError):
            return None
    return None


def _host_key(host: str) -> str:
    """The host as one text: no trailing dot, an IP in its compressed form (an IPv4-mapped IPv6
    address as the IPv4 address it is), a name in IDNA form."""
    host = host.removesuffix(".")
    address = _ip_of(host)
    if address is not None:
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        return address.compressed
    try:
        return idna.encode(host, uts46=True).decode("ascii")
    except idna.IDNAError:
        return host.lower()


def address_key(url: str) -> AddressKey | None:
    """What an address names, whatever the scheme: host, port and path, normalised.

    Two connections with the same key are one Paperless. The scheme does not count; the host is
    lower case, without one trailing dot, an IP address in its compressed text form (a numeric
    IPv4 spelling such as ``127.1`` and an IPv4-mapped IPv6 address as the IPv4 address) and a
    name in its IDNA form; an explicit port is the same as none only when it is the default of
    the address' own scheme (80 for ``http``, 443 for ``https``; ``https://h:80`` is another
    place); the path is cut like the client cuts it, a literal trailing ``/api`` and trailing
    slashes, and then has its unreserved percent-escapes decoded and the others in upper case
    and its dot segments removed; the query and the fragment count for nothing. The parsing is
    the HTTP library's (``httpx``), the IDNA form the ``idna`` package's, the IP forms
    ``ipaddress``'s and the C library's: no parser of our own.

    The address itself is stored and used as typed; only this comparison is normalised. Another
    DNS name or an IP of the same host cannot be told apart from the text: aliases stay
    undetectable, and the documentation says so.

    Returns ``None`` for an address that cannot be read (an environment address bypasses the
    settings check): "no address", never an exception.
    """
    try:
        # The client cuts the literal text (``base_url(strip_api=True)``), so the key does too,
        # before any decoding: ``/%61pi`` is a sub-path for both, not the API root for the key.
        base = normalise_base_url(url, strip_api=True)
        _ = urlsplit(base).port  # a port that is not a number or out of range raises here
        parsed = httpx.URL(base)
        if parsed.scheme not in ("http", "https") or not parsed.host:
            return None
        # httpx has removed the dot segments it can see; decoding the unreserved escapes may
        # show new ones (``%2e%2e``), so the path is put through the parser once more.
        path = _unescape_unreserved(parsed.raw_path.decode("ascii"))
        path = httpx.URL(f"http://x{path}").raw_path.decode("ascii").rstrip("/")
        port = None if parsed.port == _DEFAULT_PORT[parsed.scheme] else parsed.port
        return _host_key(parsed.host), port, path
    except (ValueError, httpx.InvalidURL, UnicodeError):
        return None


def address_key_text(url: str) -> str:
    """:func:`address_key` as the one text that a prefix confirmation stores and compares.

    ``""`` for an address that cannot be read (no client is built for it, so nothing is checked
    or confirmed there).
    """
    key = address_key(url)
    return "" if key is None else json.dumps(list(key), separators=(",", ":"))


class PaperlessConnections:
    """The connections, their clients and their probes. See the module text."""

    def __init__(
        self,
        store: SettingsStore,
        box: SecretBox,
        *,
        client_factory: ClientFactory = PaperlessClient,
        probe_ttl: float = PROBE_TTL_S,
        probe_deadline: float = PROBE_DEADLINE_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._box = box
        self._factory = client_factory
        self._deadline = probe_deadline
        self._configs: dict[str, _Config] = {}
        self._clients: dict[str, PaperlessClient] = {}
        self._retiring: set[asyncio.Task[None]] = set()
        self._status = StatusCache(ttl=probe_ttl, clock=clock)
        self._known: dict[str, _Probed] = {}
        self._probes: dict[str, _Running] = {}
        self._probe_tasks: set[asyncio.Task[_Probed]] = set()
        self._closed = False
        #: The last complete read of each series, for the numbers page while Paperless is down
        #: (display only, see ``app.asn.last_known``). Dropped with every client swap.
        self.last_known = LastKnown(self._clients.get)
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

    def prefix_snapshot(self, connection_id: str) -> tuple[str, str]:
        """The current prefix and the key of the current address, read together (no ``await``).

        What a prefix confirmation is made for and compared with: it counts only while both are
        the ones it was given for. The address of ``default`` comes from the settings store, an
        environment value included, so a change there reaches the same comparison.
        """
        return self.prefix(connection_id), address_key_text(self._stored(connection_id)[0])

    def stale_days(self, connection_id: str) -> int:
        """Days after which a printed, unscanned number is listed as stale (per connection)."""
        if connection_id == DEFAULT_ID:
            return int(self._store.get(PAPERLESS_ASN_STALE_DAYS_KEY))
        self.require(connection_id)
        return self._configs[connection_id].stale_days

    def _name(self, connection_id: str) -> str:
        """The display name: ``default`` has the one of its setting, a row has its own."""
        if connection_id == DEFAULT_ID:
            return str(self._store.get(PAPERLESS_NAME_KEY))
        self.require(connection_id)
        return self._configs[connection_id].name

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

    def any_configured(self) -> bool:
        """Whether any connection has an address and a token: ``default`` (the settings) or one
        of the table's. What ``FEATURES["asn"]`` asks (plan P7, review of Task 28a, G7).

        Synchronous on purpose, and **no probe, no client and no cached state**: the shell asks it
        on every ``/info``, and the approved "Paperless is not answering" view must stay reachable
        while Paperless is down, so the answer is about what is saved, never about reachability.
        A table token that cannot be opened is empty here, so that connection does not count.
        """
        # Address and token only, never the timeout (``_stored`` parses it): a bad value there is
        # the business of a connection that uses it, and this question runs on every ``/info``.
        default_url = str(self._store.get(URL_KEY) or "")
        default_token = str(self._store.get(TOKEN_KEY) or "")
        if default_url.strip() and default_token.strip():
            return True
        return any(cfg.url.strip() and cfg.token.strip() for cfg in self._configs.values())

    async def _series_counts(self, session: AsyncSession) -> dict[str, int]:
        result = await session.execute(
            select(col(AsnSeries.connection_id), func.count()).group_by(
                col(AsnSeries.connection_id)
            )
        )
        return {slug: int(n) for slug, n in result.all()}

    async def list(self, session: AsyncSession) -> builtins.list[ConnectionView]:
        """``default`` first, then the table connections; no address, no token.

        Answers at once: the state of each is the last known one, or ``checking`` while none is
        known (a probe is started in the background when the state is out of date).
        """
        counts = await self._series_counts(session)
        # Read after the await: a connection removed while the counts were read is not listed.
        return [self._view(slug, self._answer(slug), counts.get(slug, 0)) for slug in self._ids()]

    async def detail(
        self, session: AsyncSession, connection_id: str, *, probe: bool = True
    ) -> ConnectionDetail:
        """One connection with its address. ``probe=False`` (a save's answer) starts no probe."""
        self.require(connection_id)
        counts = await self._series_counts(session)
        self.require(connection_id)  # removed while the counts were read: not found, not a 500
        return self._detail(connection_id, self._answer(connection_id, start=probe), counts)

    def _view(self, connection_id: str, probed: _Probed, series_count: int) -> ConnectionView:
        return ConnectionView(
            id=connection_id,
            name=self._name(connection_id),
            prefix=self.prefix(connection_id),
            state=probed.outcome,
            visibility=probed.visibility,
            series_count=series_count,
            address_shared=self._shares_address(connection_id),
        )

    def _shares_address(self, connection_id: str) -> bool:
        """Whether another connection points to the same address (a warning, see the schema)."""
        key = address_key(self._stored(connection_id)[0])
        if key is None:
            return False
        others = [self._stored(other)[0] for other in self._ids() if other != connection_id]
        return any(address_key(url) == key for url in others)

    def _detail(
        self, connection_id: str, probed: _Probed, counts: dict[str, int]
    ) -> ConnectionDetail:
        view = self._view(connection_id, probed, counts.get(connection_id, 0))
        url, token, timeout = self._stored(connection_id)
        if connection_id == DEFAULT_ID:
            state: TokenState = "ok" if token else "not_set"
            # A token the environment sets shadows a stored one that cannot be opened.
            from_environment = self._store.is_locked(TOKEN_KEY)
            if self._store.secret_state(TOKEN_KEY) == "undecryptable" and not from_environment:
                state = "undecryptable"
            url = strip_userinfo(url)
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
            AsnNotConfiguredError: no address or no usable token (503).
        """
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        existing = self._clients.get(connection_id)
        if existing is not None:
            return existing
        self.require(connection_id)
        built = self._build(connection_id)
        if built is None:
            raise AsnNotConfiguredError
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
        order *build, publish, retire* (a request in flight on it finishes). The state of the
        connection is out of date with its values: it is dropped, so that a fixed token is not
        shown as "access denied" for another minute.
        """
        old = self._clients.get(connection_id)
        new = None if self._closed else self._build(connection_id)
        if new is None:
            self._clients.pop(connection_id, None)
        else:
            self._clients[connection_id] = new
        self._invalidate(connection_id)
        return old

    def _invalidate(self, connection_id: str) -> None:
        """Drop the state of a connection and stop the probe that asks with the old values.

        A probe that an edit has superseded has nothing left to say (its result would be
        refused), so it is cancelled, not left to run to its own end against a Paperless that
        hangs. A caller that waits for it is given the probe of the new values
        (:meth:`probe`).
        """
        self._status.invalidate(connection_id)
        self.last_known.forget_connection(connection_id)  # the numbers of the old values
        self._known.pop(connection_id, None)
        running = self._probes.pop(connection_id, None)
        if running is not None and not running.task.done():
            running.task.cancel()

    def _on_settings_changed(self, keys: set[str]) -> None:
        """The ``default`` connection follows its settings: swap its client, retire the old one."""
        if keys & _PROBE_KEYS:
            self._invalidate(DEFAULT_ID)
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
        probes = list(self._probe_tasks)
        for task in probes:
            task.cancel()
        clients = list(self._clients.values())
        self._clients.clear()
        retiring = list(self._retiring)
        await asyncio.gather(
            *probes, *(c.aclose() for c in clients), *retiring, return_exceptions=True
        )

    async def idle(self) -> None:
        """Wait until no probe is running (tests, and anything that must not leave one behind)."""
        while self._probe_tasks:
            await asyncio.gather(*list(self._probe_tasks), return_exceptions=True)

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
        return await self.detail(session, slug, probe=False)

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
                moved = url is not None and address_key(url) != address_key(row.url)
                if moved and await self._address_taken_locked(
                    session, url or "", own=connection_id
                ):
                    raise AsnApiError("paperless_connection_address_in_use", field="url")
                if moved:
                    # The confirmation says "this prefix matches this Paperless": another
                    # Paperless needs a new one (spec 10.1).
                    await session.execute(
                        delete(AsnPrefixConfirmation).where(
                            col(AsnPrefixConfirmation.connection_id) == connection_id
                        )
                    )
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
        # A token that stays is read from the row the address came from, in that transaction:
        # never from memory, which could pair an older token with the new address.
        current = self._config_of(row, plain=token)
        self._configs[connection_id] = current
        # The client, its running reads and the state of the connection depend on the address,
        # the token and the timeout only: a rename, a prefix or a stale-days edit changes none of
        # them and must not end a read in flight or reset the state.
        if (current.url, current.token, current.timeout) != (
            previous.url,
            previous.token,
            previous.timeout,
        ):
            old = self._swap(connection_id)
            if old is not None:
                await old.aclose()  # the transaction has ended: no database connection is held
        audit("connection changed", actor=actor, connection=connection_id, fields=sent)
        return await self.detail(session, connection_id, probe=False)

    async def delete(self, session: AsyncSession, connection_id: str, *, actor: str) -> None:
        """Remove a connection that has no series; ``default`` cannot be removed.

        Its prefix confirmation goes with it, in the same transaction. A connection with a series
        cannot be removed, so the series goes first: deleting a series removes its released
        reservations in the same transaction and refuses a held one, and a reservation always
        belongs to a series. A connection without series therefore has no reservation left, and
        nothing here has to look at them.
        """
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
                if series:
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
            await old.aclose()  # the transaction has ended: no database connection is held here
        audit("connection deleted", actor=actor, connection=connection_id)

    async def _address_taken_locked(
        self, session: AsyncSession, url: str, *, own: str | None = None
    ) -> bool:
        """Inside a write transaction: another connection (``default`` too) has this address.

        The rows are read from the database, so a connection added a moment ago by another
        request is seen: two creates of one address cannot both pass. An address that cannot be
        read (``default`` from a bad environment variable) is no address: it takes nothing.
        """
        key = address_key(url)
        if key is None:
            return False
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

    def _local(self, url: str, token: str) -> _Probed | None:
        """The answer that needs no request: nothing to ask, or an address that cannot be read."""
        if not url or not token:
            return _Probed("not_configured", None, None, "no address or token")
        if address_key(url) is None:
            return _Probed("error", None, None, "the address is not usable")
        return None

    def _answer(self, connection_id: str, *, start: bool = True) -> _Probed:
        """The state of the saved connection **at once**: it never waits for Paperless.

        A fresh result is returned as it is. Otherwise the last known result is (``checking``
        when there is none), and a probe starts in the background unless ``start`` is false or the
        holder is shut down. Several callers share the one probe.
        """
        url, token, _timeout = self._stored(connection_id)
        local = self._local(url, token)
        if local is not None:
            return local
        fresh: _Probed | None = self._status.get(connection_id)
        if fresh is not None:
            return fresh
        if start and not self._closed:
            self._ensure_probe(connection_id)
        return self._known.get(connection_id, _CHECKING)

    def _ensure_probe(self, connection_id: str) -> asyncio.Task[_Probed]:
        """The running probe of a connection, started when there is none for its current values.

        Raises:
            PaperlessUnavailableError: the holder was shut down; nothing starts after that.
        """
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        generation = self._status.generation(connection_id)
        running = self._probes.get(connection_id)
        if running is not None and not running.task.done():
            if running.generation == generation:
                return running.task
            running.task.cancel()  # superseded (``_invalidate`` has done this already)
        values = self._stored(connection_id)  # one snapshot: address, token and timeout together
        task = asyncio.get_running_loop().create_task(
            self._run(connection_id, values, generation, saved=True)
        )
        self._probes[connection_id] = _Running(generation, task)
        self._probe_tasks.add(task)
        task.add_done_callback(self._probe_done)
        return task

    def _probe_done(self, task: asyncio.Task[_Probed]) -> None:
        self._probe_tasks.discard(task)
        for connection_id, running in list(self._probes.items()):
            if running.task is task:
                del self._probes[connection_id]

    async def probe(self, connection_id: str, unsaved: ProbeIn | None = None) -> ProbeAnswer:
        """Test a connection, with its saved values or with unsaved ones.

        With the saved values the probe is the one that runs for the connection (shared with the
        list and the detail); a caller that is cancelled does not stop it. The saved token goes
        only to the saved address: unsaved values that name another place (scheme, host, port or
        path) need a token of their own, else nothing is sent and the answer is
        ``paperless_token_required``. The answer carries the outcome, Paperless' HTTP status and
        the fixed detail of the probe; the visibility warning of a connected probe never changes
        the outcome. The result of unsaved values is never kept as the state of the connection.
        """
        if self._closed:
            raise PaperlessUnavailableError(UNAVAILABLE_MESSAGE)
        self.require(connection_id)
        typed = unsaved is not None and any(
            value is not None for value in (unsaved.url, unsaved.token, unsaved.timeout)
        )
        if connection_id == DEFAULT_ID and typed:
            raise AsnApiError("paperless_connection_default_in_settings")
        if unsaved is None or not typed:
            probed = await self._join_probe(connection_id)
        else:
            url, token, timeout = self._stored(connection_id)
            if unsaved.url is not None:
                new_url = _check(URL_KEY, unsaved.url, "url")
                if location(new_url) != location(url) and unsaved.token is None:
                    raise AsnApiError("paperless_token_required", field="token")
                url = new_url
            if unsaved.token is not None:
                token = _clean_token(unsaved.token)
            if unsaved.timeout is not None:
                timeout = float(_check(TIMEOUT_KEY, unsaved.timeout, "timeout"))
            generation = self._status.generation(connection_id)
            probed = await self._run(connection_id, (url, token, timeout), generation, saved=False)
        return ProbeAnswer(
            outcome=cast(ProbeOutcome, probed.outcome),  # a finished probe is never ``checking``
            status=probed.status,
            visibility=probed.visibility,
            detail=probed.detail,
        )

    async def _join_probe(self, connection_id: str) -> _Probed:
        """Wait for the probe of the saved values, whichever is running when the wait starts.

        The caller does not stop the probe (it is shielded). When an edit cancels the probe that
        was joined, the probe of the new values is joined instead, a few times at most; when the
        **caller** is cancelled, that cancellation goes through.
        """
        for _ in range(_JOIN_ATTEMPTS):
            task = self._ensure_probe(connection_id)
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                caller = asyncio.current_task()
                if not task.cancelled() or (caller is not None and caller.cancelling() > 0):
                    raise
        return _Probed("error", None, None, "error")

    async def _run(
        self,
        connection_id: str,
        values: tuple[str, str, float],
        generation: int,
        *,
        saved: bool,
    ) -> _Probed:
        """One probe. Only the result of the **saved** values is kept as the state, and only when
        no save or settings change came in since it started (``generation``)."""
        url, token, timeout = values
        try:
            probed = await self._probe_values(connection_id, url, token, timeout, saved=saved)
        except Exception:
            _log.warning("a Paperless probe failed unexpectedly")
            probed = _Probed("error", None, None, "error")
        if saved and self._status.put(connection_id, probed, generation):
            self._known[connection_id] = probed
        return probed

    async def _probe_values(
        self, connection_id: str, url: str, token: str, timeout: float, *, saved: bool
    ) -> _Probed:
        """The probe of one snapshot ``(url, token, timeout)``, outcome and visibility together.

        The whole probe ends at the deadline: the reachability request is bound by ``timeout``
        (up to 300 s) and the visibility check sends up to three requests of its own, so without
        an overall limit ``checking`` could last four times the timeout.
        """
        local = self._local(url, token)
        if local is not None:
            return local
        deadline = asyncio.get_running_loop().time() + self._deadline
        try:
            async with asyncio.timeout_at(deadline):
                result = await probe_integration(
                    "paperless", url=url, secret=token, timeout=timeout
                )
        except TimeoutError:
            return _Probed("not_reachable", None, None, "timeout")
        visibility: Visibility | None = None
        if result.outcome == "connected":
            try:
                async with asyncio.timeout_at(deadline):
                    visibility = await self._visibility(
                        connection_id, url, token, timeout, saved=saved
                    )
            except TimeoutError:
                visibility = "unverified"
        return _Probed(result.outcome, result.status, visibility, result.detail)

    async def _visibility(
        self, connection_id: str, url: str, token: str, timeout: float, *, saved: bool
    ) -> Visibility:
        """Whether the token's user sees every document; ``unverified`` when it cannot be told.

        Asked with the values of the probe's own snapshot: the held client is used only while it
        still has exactly those values, else a temporary one is built from the snapshot, so an
        edit between the outcome and this request never pairs the outcome of the old values with
        the visibility of the new ones.
        """
        temporary: PaperlessClient | None = None
        try:
            if saved and self._stored(connection_id) == (url, token, timeout):
                client = self.client(connection_id)
            else:
                temporary = client = self._factory(url, token, timeout)
            return await client.visibility()
        except (PaperlessUnavailableError, IntegrationNotConfiguredError, AsnApiError, ValueError):
            return "unverified"
        finally:
            if temporary is not None:
                await temporary.aclose()
