# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The image service: one picture per (app, id, size), cached, bounded, fixed-text errors.

What it adds around ``fetch_image`` (ADR 0078, ADR 0069): the disk cache keyed to the
integration's address and credential, single flight per (app, id, size), at most four
parallel upstream fetches per integration, every upstream step under one deadline and a
``lookup_gate()`` slot, the ten-minute negative answer, and re-encoding off the event loop.
Nothing that reaches an exception or a log line carries an address, path or upstream text.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

import httpx

from app.images.cache import MISSING, CachedImage, ImageCache, PurgeResult
from app.images.encode import reencode
from app.images.errors import (
    ImageError,
    ImageNotFound,
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamUnreachable,
)
from app.images.fetch import FetchedImage, NotModified, fetch_image
from app.images.source import Generated, UpstreamImage
from app.integrations.registry import IntegrationNotFoundError, IntegrationRegistry
from app.services.errors import (
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
)
from app.services.lookup_gate import BatchDeadline, lookup_gate

_log = logging.getLogger(__name__)

Size = Literal["thumb", "detail"]

MAX_PARALLEL_FETCHES: Final = 4
"""Parallel upstream image fetches per integration (spec 7)."""

IMAGE_DEADLINE_S: Final[float] = 15.0
"""One deadline over a picture's whole upstream work: waiting for the gate, asking the plugin
where the picture is, fetching it (the fetch itself has its own 10 s total)."""

APP_FAILING_S: Final = 60.0
"""After a failed check or fetch the app is not asked again for this long: stale copies are
served at once and a missing picture answers 502 at once, so a hanging app does not make
every request wait for the deadline."""

REVALIDATE_AFTER_S: Final = 3600.0
"""A cached picture this young is served without asking the app; older ones are revalidated
with the stored ETag (a 304 keeps the copy)."""


@dataclass
class _Run:
    """Where one picture's upstream work stands: only a deadline that runs out after the slot
    and the gate were held says anything about the app (waiting in the queue is our own)."""

    holding: bool = False


@dataclass(frozen=True)
class ServedImage:
    data: bytes
    content_type: str
    etag: str

    @classmethod
    def of(cls, data: bytes, content_type: str) -> ServedImage:
        digest = hashlib.sha256(data).hexdigest()[:24]
        return cls(data, content_type, f'"{digest}"')


class ImageService:
    def __init__(
        self,
        cache: ImageCache,
        *,
        get_plugin: Callable[[str], object] = IntegrationRegistry.get,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.cache = cache
        self._get_plugin = get_plugin
        self._clock = clock or cache.clock
        self._flights: dict[tuple[str, str, str], asyncio.Task[ServedImage]] = {}
        self._slots: dict[str, asyncio.Semaphore] = {}
        self._failing: dict[str, float] = {}  # app -> until

    def _slot(self, app: str) -> asyncio.Semaphore:
        slot = self._slots.get(app)
        if slot is None:
            slot = self._slots[app] = asyncio.Semaphore(MAX_PARALLEL_FETCHES)
        return slot

    async def purge(self, app: str) -> PurgeResult:
        # The negative list belongs to the loop thread: clear it here, then do the disk work.
        self.cache.forget_missing(app)
        self._failing.pop(app, None)  # the operator changed something: ask the app again
        return await asyncio.to_thread(self.cache.purge, app)

    # -- the one entry point -----------------------------------------------------------

    async def image(self, app: str, identifier: str, size: Size) -> ServedImage:
        try:
            plugin = self._get_plugin(app)
        except IntegrationNotFoundError:
            raise ImageNotFound from None
        if not hasattr(plugin, "image"):
            raise ImageNotFound
        remembered = self.cache.negative(app, identifier)
        if remembered == MISSING:
            raise ImageNotFound
        if remembered is not None:
            raise ImageRefused(ImageRefusedReason(remembered))
        key = (app, identifier, size)
        flight = self._flights.get(key)
        if flight is None:
            flight = asyncio.ensure_future(self._produce(app, identifier, size, plugin))
            self._flights[key] = flight
            flight.add_done_callback(functools.partial(self._landed, key))
        # shield: one waiter giving up must not cancel the fetch the others wait for
        return await asyncio.shield(flight)

    def _landed(self, key: tuple[str, str, str], done: asyncio.Task[ServedImage]) -> None:
        self._flights.pop(key, None)
        if not done.cancelled():
            done.exception()  # retrieved: the waiters re-raise it, nobody else must warn

    # -- one picture -------------------------------------------------------------------

    async def _produce(self, app: str, identifier: str, size: Size, plugin: object) -> ServedImage:
        target_of = getattr(plugin, "image_target", None)
        target = target_of() if callable(target_of) else None
        base_key = target.base_key if target is not None else None
        cached: CachedImage | None = None
        if base_key is not None:
            cached = await self._cached(app, identifier, size, base_key)
            if cached is not None and self._clock() - cached.stored_at < REVALIDATE_AFTER_S:
                return ServedImage.of(cached.data, cached.content_type)
        if self._failing.get(app, 0.0) > self._clock():
            return self._stale_or_raise(app, cached)  # the app is failing: do not wait for it
        run = _Run()
        try:
            served = await BatchDeadline(IMAGE_DEADLINE_S).run(
                self._upstream(app, identifier, size, plugin, target, base_key, cached, run)
            )
            self._failing.pop(app, None)
            return served
        except ImageRefused as exc:
            self.cache.note_refused(app, identifier, exc.reason.value)
            raise
        except ImageUpstreamUnreachable:
            self._open_window(app)
            return self._stale_or_raise(app, cached)
        except ImageUpstreamFailed:
            return self._stale_or_raise(app, cached)  # an answer about this item only
        except ImageError:
            raise
        except IntegrationNotConfiguredError:
            raise
        except AppLookupNotFoundError:
            self.cache.note_missing(app, identifier)
            raise ImageNotFound from None
        except LookupDeadlineError:
            if run.holding:  # it ran out while the app was being asked, not while queueing
                self._open_window(app)
            return self._stale_or_raise(app, cached)
        except (httpx.TransportError, TimeoutError):
            self._open_window(app)
            return self._stale_or_raise(app, cached)
        except Exception as exc:
            # The class name only: the text of an upstream error can carry its address.
            _log.warning("image for %s failed (%s)", app, type(exc).__name__)
            return self._stale_or_raise(app, cached)

    def _open_window(self, app: str) -> None:
        self._failing[app] = self._clock() + APP_FAILING_S

    @staticmethod
    def _stale_or_raise(app: str, cached: CachedImage | None) -> ServedImage:
        """The app is down while a copy is on disk: serve the copy; without one, fail."""
        if cached is None:
            raise ImageUpstreamFailed
        _log.warning("image for %s: serving the cached copy, the app did not answer", app)
        return ServedImage.of(cached.data, cached.content_type)

    async def _cached(
        self, app: str, identifier: str, size: str, base_key: str
    ) -> CachedImage | None:
        try:
            return await asyncio.to_thread(self.cache.get, app, identifier, size, base_key)
        except OSError:
            _log.warning("image cache for %s could not be read", app)
            return None

    async def _upstream(
        self,
        app: str,
        identifier: str,
        size: Size,
        plugin: object,
        target: object,
        base_key: str | None,
        cached: CachedImage | None,
        run: _Run,
    ) -> ServedImage:
        async with self._slot(app), lookup_gate():
            run.holding = True
            source = await plugin.image(identifier)  # type: ignore[attr-defined]
            if source is None:
                self.cache.note_missing(app, identifier)
                raise ImageNotFound
            if isinstance(source, Generated):
                # Drawn by the hub: nothing to fetch, nothing to re-encode (spec 14).
                return ServedImage.of(source.png, "image/png")
            if not isinstance(source, UpstreamImage) or target is None or base_key is None:
                raise ImageUpstreamFailed
            try:
                fetched = await fetch_image(
                    target,  # type: ignore[arg-type]
                    source.path,
                    etag=cached.etag if cached is not None else None,
                    last_modified=cached.last_modified if cached is not None else None,
                )
            except ImageNotFound:
                self.cache.note_missing(app, identifier)
                raise
        if isinstance(fetched, NotModified):
            if cached is None:  # a 304 to a request that sent no ETag: not a picture
                raise ImageUpstreamFailed
            await self._remember(self.cache.touch, app, identifier, size)
            return ServedImage.of(cached.data, cached.content_type)
        return await self._encode_and_store(app, identifier, size, fetched, base_key)

    async def _encode_and_store(
        self, app: str, identifier: str, size: Size, fetched: FetchedImage, base_key: str
    ) -> ServedImage:
        encoded = await asyncio.to_thread(reencode, fetched.data, size)
        await self._remember(
            self.cache.put,
            app,
            identifier,
            size,
            encoded.data,
            encoded.content_type,
            fetched.etag,
            base_key,
            fetched.last_modified,
        )
        return ServedImage.of(encoded.data, encoded.content_type)

    async def _remember(self, write: Callable[..., None], *args: object) -> None:
        """A cache write that fails (disk full, read-only volume) never loses the picture."""
        try:
            await asyncio.to_thread(write, *args)
        except OSError:
            _log.warning("image cache for %s could not be written", args[0])
