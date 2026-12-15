# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The on-disk cache of hub-produced integration pictures (ADR 0078, spec 7).

Layout: ``<root>/<app>/<sha256(id)[:32]>-<size>.<ext>`` plus a ``.json`` file beside it with
the content type, the upstream ETag, when the entry was fetched and the ``base_key`` it was
stored under. The id is hashed, so a hostile id can never form a path. An entry stored under
another ``base_key`` (another address or credential) is never served; the scheduled purge
only reclaims the space.

The picture file's modification time is its last use (set from the injected clock), which
drives both the least-recently-used eviction and the time to live ("untouched for"). The sizes
and last uses are indexed in memory, built from one scan of the directory the first time they
are needed (and again after a purge), so a put never walks the disk. All methods are
synchronous and blocking; the service runs them in threads, and one lock serialises the disk
work and the index. The negative list is touched from the event loop only. No log line and no
exception carries a path or an operating-system message.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_log = logging.getLogger(__name__)

NEGATIVE_TTL_S = 600.0
"""How long "this item has no picture" (or "the hub refused it") is remembered, so a long list
does not hammer the app."""

NEGATIVE_MAX = 10_000
"""The most negative answers kept in memory; ids come from callers, so the list is bounded."""

_PRUNE_EVERY_S = 60.0
"""Expired entries are looked for at most this often; the byte limits are checked on every put."""

MISSING = "missing"

_EXTENSIONS = {"image/webp": "webp", "image/png": "png"}
_ALL_EXTENSIONS = tuple(_EXTENSIONS.values())

IntOrFn = int | float | Callable[[], int | float]


def _value(source: IntOrFn) -> float:
    return float(source() if callable(source) else source)


@dataclass(frozen=True)
class CachedImage:
    data: bytes
    content_type: str
    etag: str | None
    stored_at: float
    last_modified: str | None = None


@dataclass(frozen=True)
class PurgeResult:
    removed: int
    failed: int


@dataclass
class _Entry:
    app: str
    data_path: Path
    meta_path: Path
    size: int
    last_used: float


class ImageCache:
    """Disk cache with a budget, a per-integration share, a TTL and a bounded negative list.

    ``budget_bytes``, ``ttl`` (seconds) and ``share_percent`` may be numbers or callables, so
    the settings store can change them live. ``clock`` is wall time (the timestamps survive a
    restart, which a monotonic clock's would not) and injectable for the tests.
    """

    def __init__(
        self,
        root: Path,
        *,
        budget_bytes: IntOrFn,
        ttl: IntOrFn,
        share_percent: IntOrFn,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = root
        self._budget = budget_bytes
        self._ttl = ttl
        self._share = share_percent
        self.clock = clock
        # (app, id) -> (until, MISSING or the reason a picture was refused); loop thread only
        self._negative: dict[tuple[str, str], tuple[float, str]] = {}
        self._lock = threading.RLock()
        self._index: dict[Path, _Entry] | None = None  # data path -> entry; None = rescan
        self._app_bytes: dict[str, int] = {}
        self._total = 0
        self._last_prune = float("-inf")

    # -- directory -------------------------------------------------------------------

    def ensure_root(self) -> None:
        """Create the cache directory for the service user (mode 0700)."""
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root.chmod(0o700)

    def _stem(self, app: str, identifier: str, size: str) -> tuple[Path, str]:
        digest = hashlib.sha256(identifier.encode()).hexdigest()[:32]
        return self.root / app, f"{digest}-{size}"

    # -- the index (call with the lock held) ---------------------------------------------

    def _scan(self) -> list[_Entry]:
        """Walk the cache directory once: every picture with its size and last use."""
        found: list[_Entry] = []
        try:
            apps = [p for p in self.root.iterdir() if p.is_dir()]
        except OSError:
            return found
        for app_dir in apps:
            try:
                files = list(app_dir.iterdir())
            except OSError:
                continue
            for data_path in files:
                if data_path.suffix.lstrip(".") not in _ALL_EXTENSIONS:
                    continue
                meta_path = data_path.with_suffix(".json")
                try:
                    stat = data_path.stat()
                    meta_size = meta_path.stat().st_size if meta_path.exists() else 0
                except OSError:
                    continue
                found.append(
                    _Entry(
                        app_dir.name, data_path, meta_path, stat.st_size + meta_size, stat.st_mtime
                    )
                )
        return found

    def _indexed(self) -> dict[Path, _Entry]:
        if self._index is None:
            self._index = {}
            self._app_bytes = {}
            self._total = 0
            for entry in self._scan():
                self._add(entry)
        return self._index

    def _add(self, entry: _Entry) -> None:
        assert self._index is not None
        self._discount(self._index.get(entry.data_path))
        self._index[entry.data_path] = entry
        self._app_bytes[entry.app] = self._app_bytes.get(entry.app, 0) + entry.size
        self._total += entry.size

    def _discount(self, entry: _Entry | None) -> None:
        if entry is not None:
            self._app_bytes[entry.app] = self._app_bytes.get(entry.app, 0) - entry.size
            self._total -= entry.size

    def _remove(self, entry: _Entry) -> None:
        """Delete an entry's files and forget it."""
        for path in (entry.meta_path, entry.data_path):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                _log.warning("image cache: an entry could not be removed")
        if self._index is not None and self._index.pop(entry.data_path, None) is not None:
            self._discount(entry)

    # -- reading ---------------------------------------------------------------------

    def get(self, app: str, identifier: str, size: str, base_key: str) -> CachedImage | None:
        """The stored picture, or ``None`` (absent, expired, or stored under another key)."""
        directory, stem = self._stem(app, identifier, size)
        meta = self._read_meta(directory / f"{stem}.json")
        if meta is None:
            return None
        ext = _EXTENSIONS.get(str(meta.get("content_type")))
        if ext is None:
            return None
        data_path = directory / f"{stem}.{ext}"
        with self._lock:
            entry = self._indexed().get(data_path)
            if entry is None:
                return None
            now = self.clock()
            if now - entry.last_used > _value(self._ttl):
                self._remove(entry)
                return None
            if meta.get("base_key") != base_key:
                return None
            try:
                data = data_path.read_bytes()
            except OSError:
                return None
            entry.last_used = now
            with contextlib.suppress(OSError):  # served anyway; only the on-disk use is stale
                os.utime(data_path, (now, now))
        etag, last_modified, stored = (
            meta.get("etag"),
            meta.get("last_modified"),
            meta.get("stored_at"),
        )
        return CachedImage(
            data=data,
            content_type=str(meta["content_type"]),
            etag=etag if isinstance(etag, str) else None,
            stored_at=float(stored) if isinstance(stored, int | float) else 0.0,
            last_modified=last_modified if isinstance(last_modified, str) else None,
        )

    @staticmethod
    def _read_meta(path: Path) -> dict[str, object] | None:
        try:
            loaded = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        return loaded if isinstance(loaded, dict) else None

    # -- writing ---------------------------------------------------------------------

    def put(
        self,
        app: str,
        identifier: str,
        size: str,
        data: bytes,
        content_type: str,
        etag: str | None,
        base_key: str,
        last_modified: str | None = None,
    ) -> None:
        """Store a picture (replacing an earlier one) and evict down to the bounds."""
        ext = _EXTENSIONS[content_type]
        directory, stem = self._stem(app, identifier, size)
        with self._lock:
            self._indexed()
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            now = self.clock()
            for other in _ALL_EXTENSIONS:
                if other != ext:
                    old = self._index.get(directory / f"{stem}.{other}") if self._index else None
                    if old is not None:
                        self._remove(old)
                    else:
                        (directory / f"{stem}.{other}").unlink(missing_ok=True)
            self._write_atomic(directory / f"{stem}.{ext}", data, now)
            meta = json.dumps(
                {
                    "content_type": content_type,
                    "etag": etag,
                    "last_modified": last_modified,
                    "stored_at": now,
                    "base_key": base_key,
                }
            ).encode()
            # The metadata lands last: an entry without it is never served.
            self._write_atomic(directory / f"{stem}.json", meta, now)
            self._add(
                _Entry(
                    app,
                    directory / f"{stem}.{ext}",
                    directory / f"{stem}.json",
                    len(data) + len(meta),
                    now,
                )
            )
            self._evict_locked()

    def touch(self, app: str, identifier: str, size: str) -> None:
        """A 304 kept the copy: it counts as fetched now."""
        directory, stem = self._stem(app, identifier, size)
        path = directory / f"{stem}.json"
        with self._lock:
            meta = self._read_meta(path)
            if meta is None:
                return
            now = self.clock()
            meta["stored_at"] = now
            self._write_atomic(path, json.dumps(meta).encode(), now)

    @staticmethod
    def _write_atomic(path: Path, data: bytes, when: float) -> None:
        temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temp.write_bytes(data)
            os.utime(temp, (when, when))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    # -- negative answers (event loop thread only) ------------------------------------------

    def _note(self, app: str, identifier: str, reason: str) -> None:
        now = self.clock()
        key = (app, identifier)
        self._negative.pop(key, None)  # re-inserted last: insertion order is expiry order
        if len(self._negative) >= NEGATIVE_MAX:
            for stale in [k for k, (until, _r) in self._negative.items() if until <= now]:
                del self._negative[stale]
        while len(self._negative) >= NEGATIVE_MAX:
            del self._negative[next(iter(self._negative))]
        self._negative[key] = (now + NEGATIVE_TTL_S, reason)

    def note_missing(self, app: str, identifier: str) -> None:
        self._note(app, identifier, MISSING)

    def note_refused(self, app: str, identifier: str, reason: str) -> None:
        self._note(app, identifier, reason)

    def negative(self, app: str, identifier: str) -> str | None:
        """``"missing"`` or the reason the picture was refused, while remembered; else ``None``."""
        found = self._negative.get((app, identifier))
        if found is None:
            return None
        until, reason = found
        if self.clock() >= until:
            del self._negative[(app, identifier)]
            return None
        return reason

    def is_missing(self, app: str, identifier: str) -> bool:
        return self.negative(app, identifier) == MISSING

    def forget_missing(self, app: str) -> None:
        """Drop the remembered negative answers of one integration (call on the loop)."""
        for key in [k for k in self._negative if k[0] == app]:
            del self._negative[key]

    # -- bounds ----------------------------------------------------------------------

    def evict(self) -> None:
        """Drop expired entries, then enforce the per-integration share and the total budget."""
        with self._lock:
            self._indexed()
            self._evict_locked(force_prune=True)

    def _evict_locked(self, *, force_prune: bool = False) -> None:
        assert self._index is not None
        now = self.clock()
        ttl = _value(self._ttl)
        budget = _value(self._budget)
        share = budget * _value(self._share) / 100.0
        if force_prune or now - self._last_prune >= _PRUNE_EVERY_S:
            self._last_prune = now
            for entry in [e for e in self._index.values() if now - e.last_used > ttl]:
                self._remove(entry)
        for app, held in [(a, b) for a, b in self._app_bytes.items() if b > share]:
            mine = sorted((e for e in self._index.values() if e.app == app), key=_by_use)
            for entry in mine:
                if held <= share:
                    break
                held -= entry.size
                self._remove(entry)
        if self._total > budget:
            for entry in sorted(self._index.values(), key=_by_use):
                if self._total <= budget:
                    break
                self._remove(entry)

    # -- purge -----------------------------------------------------------------------

    def purge(self, app: str) -> PurgeResult:
        """Remove every file of one integration; a file that cannot go is counted, not fatal.

        A file that is already gone (evicted, expired, a temp file renamed) counts as removed
        by someone else, not as a failure. Safe to run in a thread next to ``put``/``get``.
        """
        removed = failed = 0
        directory = self.root / app
        with self._lock:
            try:
                files = list(directory.iterdir())
            except OSError:
                return PurgeResult(0, 0)
            for path in files:
                try:
                    path.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    failed += 1
            self._index = None  # rebuilt from disk the next time it is needed
        if failed:
            _log.warning("image cache purge for %s left %d file(s) behind", app, failed)
        return PurgeResult(removed, failed)


def _by_use(entry: _Entry) -> float:
    return entry.last_used
