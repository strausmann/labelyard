# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The on-disk cache of hub-produced integration pictures (ADR 0078, spec 7).

Layout: ``<root>/<app>/<sha256(id)[:32]>-<size>.<ext>`` plus a ``.json`` file beside it with
the content type, the upstream ETag, when the entry was fetched and the ``base_key`` it was
stored under. The id is hashed, so a hostile id can never form a path. An entry stored under
another ``base_key`` (another address or credential) is never served; the scheduled purge
only reclaims the space.

The picture file's modification time is its last use (set from the injected clock), which
drives both the least-recently-used eviction and the time to live ("untouched for"). All
methods are synchronous and blocking; the service runs them in a thread. No log line and no
exception carries a path or an operating-system message.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_log = logging.getLogger(__name__)

NEGATIVE_TTL_S = 600.0
"""How long "this item has no picture" is remembered, so a long list does not hammer the app."""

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


@dataclass(frozen=True)
class PurgeResult:
    removed: int
    failed: int


@dataclass(frozen=True)
class _Entry:
    app: str
    data_path: Path
    meta_path: Path
    size: int
    last_used: float


class ImageCache:
    """Disk cache with a budget, a per-integration share, a TTL and an in-memory negative list.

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
        self._clock = clock
        self._missing: dict[tuple[str, str], float] = {}

    # -- directory -------------------------------------------------------------------

    def ensure_root(self) -> None:
        """Create the cache directory for the service user (mode 0700)."""
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root.chmod(0o700)

    def _stem(self, app: str, identifier: str, size: str) -> tuple[Path, str]:
        digest = hashlib.sha256(identifier.encode()).hexdigest()[:32]
        return self.root / app, f"{digest}-{size}"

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
        try:
            last_used = data_path.stat().st_mtime
        except OSError:
            return None
        now = self._clock()
        if now - last_used > _value(self._ttl):
            self._remove_entry(data_path, directory / f"{stem}.json")
            return None
        if meta.get("base_key") != base_key:
            return None
        try:
            data = data_path.read_bytes()
        except OSError:
            return None
        with contextlib.suppress(OSError):  # served anyway; only its last use is not refreshed
            os.utime(data_path, (now, now))
        etag = meta.get("etag")
        stored = meta.get("stored_at")
        return CachedImage(
            data=data,
            content_type=str(meta["content_type"]),
            etag=etag if isinstance(etag, str) else None,
            stored_at=float(stored) if isinstance(stored, int | float) else 0.0,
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
    ) -> None:
        """Store a picture (replacing an earlier one) and evict down to the bounds."""
        ext = _EXTENSIONS[content_type]
        directory, stem = self._stem(app, identifier, size)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        now = self._clock()
        for other in _ALL_EXTENSIONS:
            if other != ext:
                (directory / f"{stem}.{other}").unlink(missing_ok=True)
        self._write_atomic(directory / f"{stem}.{ext}", data, now)
        meta = {
            "content_type": content_type,
            "etag": etag,
            "stored_at": now,
            "base_key": base_key,
        }
        # The metadata lands last: an entry without it is never served.
        self._write_atomic(directory / f"{stem}.json", json.dumps(meta).encode(), now)
        self.evict()

    def touch(self, app: str, identifier: str, size: str) -> None:
        """A 304 kept the copy: it counts as fetched now."""
        directory, stem = self._stem(app, identifier, size)
        path = directory / f"{stem}.json"
        meta = self._read_meta(path)
        if meta is None:
            return
        now = self._clock()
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

    # -- negative answers --------------------------------------------------------------

    def note_missing(self, app: str, identifier: str) -> None:
        self._missing[(app, identifier)] = self._clock() + NEGATIVE_TTL_S

    def is_missing(self, app: str, identifier: str) -> bool:
        until = self._missing.get((app, identifier))
        if until is None:
            return False
        if self._clock() >= until:
            del self._missing[(app, identifier)]
            return False
        return True

    # -- bounds ----------------------------------------------------------------------

    def _entries(self) -> list[_Entry]:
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

    def evict(self) -> None:
        """Drop expired entries, then enforce the per-integration share and the total budget."""
        now = self._clock()
        ttl = _value(self._ttl)
        budget = _value(self._budget)
        share = budget * _value(self._share) / 100.0
        entries = []
        for entry in self._entries():
            if now - entry.last_used > ttl:
                self._remove_entry(entry.data_path, entry.meta_path)
            else:
                entries.append(entry)
        by_app: dict[str, list[_Entry]] = {}
        for entry in entries:
            by_app.setdefault(entry.app, []).append(entry)
        survivors: list[_Entry] = []
        for items in by_app.values():
            items.sort(key=lambda e: e.last_used)
            held = sum(e.size for e in items)
            while items and held > share:
                dropped = items.pop(0)
                held -= dropped.size
                self._remove_entry(dropped.data_path, dropped.meta_path)
            survivors.extend(items)
        survivors.sort(key=lambda e: e.last_used)
        total = sum(e.size for e in survivors)
        while survivors and total > budget:
            dropped = survivors.pop(0)
            total -= dropped.size
            self._remove_entry(dropped.data_path, dropped.meta_path)

    @staticmethod
    def _remove_entry(data_path: Path, meta_path: Path) -> None:
        for path in (meta_path, data_path):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                _log.warning("image cache: an entry could not be removed")

    # -- purge -----------------------------------------------------------------------

    def purge(self, app: str) -> PurgeResult:
        """Remove every file of one integration; a file that cannot go is counted, not fatal."""
        for key in [k for k in self._missing if k[0] == app]:
            del self._missing[key]
        removed = failed = 0
        directory = self.root / app
        try:
            files = list(directory.iterdir())
        except OSError:
            return PurgeResult(0, 0)
        for path in files:
            try:
                path.unlink()
                removed += 1
            except OSError:
                failed += 1
        if failed:
            _log.warning("image cache purge for %s left %d file(s) behind", app, failed)
        return PurgeResult(removed, failed)
