# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The image service: one picture per (app, id, size), cached, bounded, fixed-text errors.

What it adds around ``fetch_image`` (ADR 0078, ADR 0069): the disk cache keyed to the
integration's address and credential, single flight per (app, canonical id, size), at most four
parallel upstream fetches per integration, every upstream step under one deadline and a
``lookup_gate()`` slot, the ten-minute negative answer, and re-encoding on the bounded decode
thread (``app.images.decode``).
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

from app.images.cache import MISSING, CachedImage, ImageCache, PurgeResult
from app.images.decode import DecodeQueue
from app.images.encode import EncodedImage, reencode
from app.images.errors import (
    ImageBusy,
    ImageError,
    ImageNotFound,
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamStalled,
    ImageUpstreamUnreachable,
)
from app.images.fetch import (
    CONNECT_PHASE_ERRORS,
    READ_PHASE_ERRORS,
    FetchedImage,
    NotModified,
    fetch_image,
)
from app.images.source import Generated, ImageTarget, UpstreamImage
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
"""Once the app is found unreachable it is not asked again for this long: stale copies are
served at once and a missing picture answers 502 at once, so a hanging app does not make
every request wait for the deadline. Only the app being unreachable opens this window,
never one item and never the hub's own slowness (see ``_produce``)."""

STALLS_TO_OPEN: Final = 3
"""Read-phase failures (an answer that did not arrive) on this many different pictures, with
no success in between, count as an unreachable app. One picture asked for again and again
counts once, however often it fails."""

REVALIDATE_AFTER_S: Final = 3600.0
"""A cached picture this young is served without asking the app; older ones are revalidated
with the stored ETag (a 304 keeps the copy)."""


_PLUGIN_STALLS: tuple[type[BaseException], ...] = (*READ_PHASE_ERRORS, TimeoutError)
"""A plugin's own request that connected but got no answer (or its own timeout ran out)."""


@dataclass
class _Run:
    """Where one picture's upstream work stands.

    ``asking`` is true only while the slot and the gate are held and the app is being asked:
    a deadline that runs out before (waiting in the queue) or after (re-encoding, writing the
    cache) is the hub's own time and says nothing about the app. ``key`` is what a read-phase
    failure is counted against: the item (its canonical id) until the plugin named the
    picture, then the picture path, so spellings of one id or ids sharing one picture count
    once.
    """

    key: str
    asking: bool = False


@dataclass(frozen=True)
class ServedImage:
    data: bytes
    content_type: str
    etag: str

    @classmethod
    def of(cls, data: bytes, content_type: str) -> ServedImage:
        digest = hashlib.sha256(data).hexdigest()[:24]
        return cls(data, content_type, f'"{digest}"')


def _item_id(plugin: object, identifier: str) -> str:
    """The item as the plugin knows it: spellings of one id (``12``, ``#12``) are one item,
    so they share one flight, one cached copy and one remembered answer."""
    canonical_of = getattr(plugin, "canonical_id", None)
    if callable(canonical_of):
        try:
            canonical = canonical_of(identifier)
        except Exception:  # a recogniser must never decide a request's fate
            canonical = None
        if isinstance(canonical, str) and canonical:
            return canonical
    return identifier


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
        self._flights: dict[tuple[str, str, str, str], asyncio.Task[ServedImage]] = {}
        self._slots: dict[str, asyncio.Semaphore] = {}
        self._failing: dict[str, float] = {}  # app -> until
        self._stalls: dict[str, set[str]] = {}  # app -> pictures that stalled since a success
        self.decoder = DecodeQueue()

    def close(self) -> None:
        """End the decode thread (hub shutdown)."""
        self.decoder.close()

    def _slot(self, app: str) -> asyncio.Semaphore:
        slot = self._slots.get(app)
        if slot is None:
            slot = self._slots[app] = asyncio.Semaphore(MAX_PARALLEL_FETCHES)
        return slot

    async def purge(self, app: str) -> PurgeResult:
        # The negative list belongs to the loop thread: clear it here, then do the disk work.
        self.cache.forget_missing(app)
        self._failing.pop(app, None)  # the operator changed something: ask the app again
        self._stalls.pop(app, None)
        return await asyncio.to_thread(self.cache.purge, app)

    # -- the one entry point -----------------------------------------------------------

    async def image(self, app: str, identifier: str, size: Size) -> ServedImage:
        try:
            plugin = self._get_plugin(app)
        except IntegrationNotFoundError:
            raise ImageNotFound from None
        if not hasattr(plugin, "image"):
            raise ImageNotFound
        identifier = _item_id(plugin, identifier)
        remembered = self.cache.negative(app, identifier)
        if remembered == MISSING:
            raise ImageNotFound
        if remembered is not None:
            raise ImageRefused(ImageRefusedReason(remembered))
        # The flight belongs to the configuration it started under: a request made after the
        # address or token changed must not join (and be answered by) the old one.
        target = self._target(plugin)
        key = (app, identifier, size, target.base_key if target is not None else "")
        flight = self._flights.get(key)
        if flight is None:
            flight = asyncio.ensure_future(self._produce(app, identifier, size, plugin, target))
            self._flights[key] = flight
            flight.add_done_callback(functools.partial(self._landed, key))
        # shield: one waiter giving up must not cancel the fetch the others wait for
        return await asyncio.shield(flight)

    def _landed(self, key: tuple[str, str, str, str], done: asyncio.Task[ServedImage]) -> None:
        self._flights.pop(key, None)
        if not done.cancelled():
            done.exception()  # retrieved: the waiters re-raise it, nobody else must warn

    # -- one picture -------------------------------------------------------------------

    @staticmethod
    def _target(plugin: object) -> ImageTarget | None:
        target_of = getattr(plugin, "image_target", None)
        return target_of() if callable(target_of) else None

    def _current(self, plugin: object, base_key: str | None) -> bool:
        """Whether the plugin still points at the configuration the request started under."""
        target = self._target(plugin)
        return (target.base_key if target is not None else None) == base_key

    async def _produce(
        self, app: str, identifier: str, size: Size, plugin: object, target: ImageTarget | None
    ) -> ServedImage:
        base_key = target.base_key if target is not None else None
        cached: CachedImage | None = None
        if base_key is not None:
            cached = await self._cached(app, identifier, size, base_key)
            if cached is not None and self._clock() - cached.stored_at < REVALIDATE_AFTER_S:
                return ServedImage.of(cached.data, cached.content_type)
        if self._failing.get(app, 0.0) > self._clock():
            return self._stale_or_raise(app, cached)  # the app is failing: do not wait for it
        run = _Run(key=f"id:{identifier}")
        # Every way the window can open is below: an unreachable app at once (no connection
        # came about), a stalled answer only by count. Nothing else opens it.
        try:
            served = await BatchDeadline(IMAGE_DEADLINE_S).run(
                self._upstream(app, identifier, size, plugin, target, base_key, cached, run)
            )
            if self._current(plugin, base_key):  # a request of an old configuration says nothing
                self._failing.pop(app, None)
                self._stalls.pop(app, None)  # the app answered: start counting afresh
            return served
        except ImageRefused as exc:
            if self._current(plugin, base_key):
                self.cache.note_refused(app, identifier, exc.reason.value)
            raise
        except ImageUpstreamUnreachable:
            self._open_window(app, plugin, base_key)
            return self._stale_or_raise(app, cached)
        except ImageUpstreamStalled:
            self._count_stall(app, run.key, plugin, base_key)
            return self._stale_or_raise(app, cached)
        except ImageUpstreamFailed:
            return self._stale_or_raise(app, cached)  # an answer about this item only
        except ImageBusy:
            if cached is None:  # the hub's own load: says nothing about the app or the item
                raise
            return ServedImage.of(cached.data, cached.content_type)
        except ImageError:
            raise
        except IntegrationNotConfiguredError:
            raise
        except AppLookupNotFoundError:
            if self._current(plugin, base_key):
                self.cache.note_missing(app, identifier)
            raise ImageNotFound from None
        except LookupDeadlineError:
            if run.asking:  # ran out while the app was being asked: a stall, counted
                self._count_stall(app, run.key, plugin, base_key)
            return self._stale_or_raise(app, cached)
        except CONNECT_PHASE_ERRORS:  # the plugin's own request found no connection
            self._open_window(app, plugin, base_key)
            return self._stale_or_raise(app, cached)
        except _PLUGIN_STALLS:  # the plugin's answer did not arrive
            self._count_stall(app, run.key, plugin, base_key)
            return self._stale_or_raise(app, cached)
        except Exception as exc:
            # The class name only: the text of an upstream error can carry its address.
            _log.warning("image for %s failed (%s)", app, type(exc).__name__)
            return self._stale_or_raise(app, cached)

    def _open_window(self, app: str, plugin: object, base_key: str | None) -> None:
        """Mark the app failing, if the request that found it down still has the current
        configuration: after a purge (a changed address or token) an old request's failure is
        about the old app, not the new one."""
        if not self._current(plugin, base_key):
            return
        self._stalls.pop(app, None)
        self._failing[app] = self._clock() + APP_FAILING_S

    def _count_stall(self, app: str, key: str, plugin: object, base_key: str | None) -> None:
        if not self._current(plugin, base_key):
            return
        stalled = self._stalls.setdefault(app, set())
        stalled.add(key)  # never more than STALLS_TO_OPEN keys: the window then clears it
        if len(stalled) >= STALLS_TO_OPEN:
            self._open_window(app, plugin, base_key)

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
            run.asking = True
            source = await plugin.image(identifier)  # type: ignore[attr-defined]
            if source is None:
                self._note_missing(app, identifier, plugin, base_key)
                raise ImageNotFound
            if isinstance(source, Generated):
                # Drawn by the hub: nothing to fetch, nothing to re-encode (spec 14).
                drawn = source.detail_png if size == "detail" and source.detail_png else source.png
                return ServedImage.of(drawn, "image/png")
            if not isinstance(source, UpstreamImage) or target is None or base_key is None:
                raise ImageUpstreamFailed
            run.key = f"path:{source.path}"
            try:
                fetched = await fetch_image(
                    target,  # type: ignore[arg-type]
                    source.path,
                    etag=cached.etag if cached is not None else None,
                    last_modified=cached.last_modified if cached is not None else None,
                )
            except ImageNotFound:
                self._note_missing(app, identifier, plugin, base_key)
                raise
            # The app has answered. What follows (re-encoding on the thread pool, waiting for
            # the cache lock) is the hub's own time: a deadline there must not count. Set on
            # the normal path only: a deadline that cancels the call above keeps it true.
            run.asking = False
        if isinstance(fetched, NotModified):
            if cached is None:  # a 304 to a request that sent no ETag: not a picture
                raise ImageUpstreamFailed
            if self._current(plugin, base_key):
                await self._remember(self.cache.touch, app, identifier, size)
            return ServedImage.of(cached.data, cached.content_type)
        return await self._encode_and_store(app, identifier, size, fetched, plugin, base_key)

    def _note_missing(
        self, app: str, identifier: str, plugin: object, base_key: str | None
    ) -> None:
        """Remember "no picture" only if the answer came from the configuration still in force."""
        if self._current(plugin, base_key):
            self.cache.note_missing(app, identifier)

    async def _encode_and_store(
        self,
        app: str,
        identifier: str,
        size: Size,
        fetched: FetchedImage,
        plugin: object,
        base_key: str,
    ) -> ServedImage:

        def remember_refusal(done: asyncio.Future[EncodedImage]) -> None:
            # Here and not only in ``_produce``: the decode may end after every waiter's
            # deadline, and the picture must not be fetched and decoded again on every view.
            exc = None if done.cancelled() else done.exception()
            if isinstance(exc, ImageRefused) and self._current(plugin, base_key):
                self.cache.note_refused(app, identifier, exc.reason.value)

        encoded = await self.decoder.run(reencode, fetched.data, size, remember_refusal)
        if not self._current(plugin, base_key):
            # Fetched under an address or token that has since changed: served, never kept.
            return ServedImage.of(encoded.data, encoded.content_type)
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
