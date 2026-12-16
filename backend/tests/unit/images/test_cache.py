# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The image cache and the image service around it (ADR 0078, spec 7).

The cache is exercised on a real temporary directory with an injected clock, so the time
to live and the ten-minute negative answer need no sleeping. The service is exercised with
fake plugins and a fake ``fetch_image``; the real re-encoding runs on real sample pictures.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import re
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from app.images import cache as cache_module
from app.images import encode as encode_module
from app.images import service as service_module
from app.images.cache import NEGATIVE_MAX, ImageCache, PurgeResult
from app.images.errors import (
    ImageError,
    ImageNotFound,
    ImageRefused,
    ImageRefusedReason,
    ImageUpstreamFailed,
    ImageUpstreamStalled,
    ImageUpstreamUnreachable,
)
from app.images.fetch import FetchedImage, NotModified
from app.images.service import APP_FAILING_S, REVALIDATE_AFTER_S, STALLS_TO_OPEN, ImageService
from app.images.source import Generated, ImageSource, ImageTarget, UpstreamImage
from app.integrations.registry import IntegrationNotFoundError
from app.integrations.snipeit.plugin import SnipeITPlugin
from app.services import lookup_gate

from tests.unit.images import _samples
from tests.unit.integrations._bound import bound

JPEG = _samples.jpeg()
DAY = 86_400.0
CANARY_ADDRESS = "https://canary-app.example.invalid"


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_cache(
    root: Path,
    clock: Clock,
    *,
    budget: int = 1_000_000,
    ttl: float = 7 * DAY,
    share: int = 100,
) -> ImageCache:
    return ImageCache(root, budget_bytes=budget, ttl=ttl, share_percent=share, clock=clock)


def put(cache: ImageCache, app: str, ident: str, *, size: int = 1000, key: str = "k1") -> None:
    cache.put(app, ident, "thumb", b"x" * size, "image/webp", None, key)


# --- the cache itself ---------------------------------------------------------------


def test_id_is_hashed_in_file_name(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    cache = make_cache(root, Clock())
    put(cache, "snipeit", "../../etc/x")
    files = sorted(p for p in root.rglob("*") if p.is_file())
    assert files, "nothing was stored"
    pattern = re.compile(r"^[0-9a-f]{32}-thumb\.(webp|json)$")
    assert all(pattern.match(p.name) for p in files), [p.name for p in files]
    expected = hashlib.sha256(b"../../etc/x").hexdigest()[:32]
    assert all(p.name.startswith(expected) for p in files)
    # nothing was formed outside the cache root
    assert {p.name for p in tmp_path.iterdir()} == {"cache"}
    assert all(root in p.parents for p in files)


def test_entry_stored_under_another_base_key_is_not_served_before_the_purge_runs(
    tmp_path: Path,
) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "1", key="address-a")
    assert cache.get("snipeit", "1", "thumb", "address-a") is not None
    assert cache.get("snipeit", "1", "thumb", "address-b") is None
    # the file is still there: only the scheduled purge reclaims the space
    assert any((tmp_path / "c" / "snipeit").iterdir())


def test_a_read_during_a_replacing_write_never_mixes_old_metadata_with_new_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #545: ``get`` read the metadata outside the lock and the bytes inside it, so a
    ``put`` between the two gave the old etag with the new picture."""
    cache = make_cache(tmp_path / "c", Clock())
    cache.put("snipeit", "1", "thumb", b"old-bytes", "image/webp", "etag-old", "k1")
    data_written = threading.Event()
    go_on = threading.Event()
    real = ImageCache._write_atomic

    def paused(path: Path, data: bytes, when: float) -> None:
        real(path, data, when)
        if path.suffix == ".webp":  # the bytes are new, the metadata is not yet
            data_written.set()
            assert go_on.wait(5)

    monkeypatch.setattr(ImageCache, "_write_atomic", staticmethod(paused))
    writer = threading.Thread(
        target=cache.put,
        args=("snipeit", "1", "thumb", b"new-bytes", "image/webp", "etag-new", "k1"),
    )
    writer.start()
    assert data_written.wait(5)
    seen: list[Any] = []
    reader = threading.Thread(target=lambda: seen.append(cache.get("snipeit", "1", "thumb", "k1")))
    reader.start()
    reader.join(0.3)  # it must wait for the write, not read around it
    go_on.set()
    writer.join(5)
    reader.join(5)
    (got,) = seen
    assert got is not None
    assert (got.data, got.etag) in {(b"old-bytes", "etag-old"), (b"new-bytes", "etag-new")}


def test_a_failed_metadata_write_never_leaves_old_metadata_beside_new_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #545: the bytes are replaced first; if the metadata write then fails, the entry
    must be gone, not the old metadata (old etag, old key) paired with the new picture."""
    cache = make_cache(tmp_path / "c", Clock())
    cache.put("snipeit", "1", "thumb", b"old-bytes", "image/webp", "etag-old", "k1")
    real = ImageCache._write_atomic

    def failing_meta(path: Path, data: bytes, when: float) -> None:
        if path.suffix == ".json":
            raise OSError("disk full")
        real(path, data, when)

    monkeypatch.setattr(ImageCache, "_write_atomic", staticmethod(failing_meta))
    with pytest.raises(OSError):
        cache.put("snipeit", "1", "thumb", b"new-bytes", "image/webp", "etag-new", "k1")
    monkeypatch.undo()
    got = cache.get("snipeit", "1", "thumb", "k1")
    assert got is None or (got.data, got.etag) == (b"new-bytes", "etag-new")
    assert got is None  # and in fact nothing is served: the pair is gone
    assert not [p for p in (tmp_path / "c").rglob("*") if p.is_file()]


def test_budget_eviction_is_lru(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock, budget=2_600)
    put(cache, "snipeit", "a")
    clock.advance(1)
    put(cache, "snipeit", "b")
    clock.advance(1)
    assert cache.get("snipeit", "a", "thumb", "k1") is not None  # a is now the newest use
    clock.advance(1)
    put(cache, "snipeit", "c")  # three do not fit: the least recently used one (b) goes
    assert cache.get("snipeit", "a", "thumb", "k1") is not None
    assert cache.get("snipeit", "b", "thumb", "k1") is None
    assert cache.get("snipeit", "c", "thumb", "k1") is not None


def test_per_integration_share_caps_one_integration(tmp_path: Path) -> None:
    clock = Clock()
    # budget 100 kB, share 10 %: one integration may hold about 10 kB
    cache = make_cache(tmp_path / "c", clock, budget=100_000, share=10)
    for n in range(3):
        put(cache, "grocy", f"g{n}")
        clock.advance(1)
    for n in range(20):
        put(cache, "snipeit", f"s{n}")
        clock.advance(1)
    snipeit = list((tmp_path / "c" / "snipeit").glob("*.webp"))
    assert 0 < len(snipeit) < 20
    assert sum(p.stat().st_size for p in snipeit) <= 10_000
    assert all(cache.get("grocy", f"g{n}", "thumb", "k1") is not None for n in range(3))
    # the whole budget was never the limit here
    total = sum(p.stat().st_size for p in (tmp_path / "c").rglob("*.webp"))
    assert total < 100_000


def test_ttl_expires_untouched_entry(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock, ttl=7 * DAY)
    put(cache, "snipeit", "1")
    clock.advance(7 * DAY - 10)
    assert cache.get("snipeit", "1", "thumb", "k1") is not None  # touched: the clock restarts
    clock.advance(7 * DAY - 10)
    assert cache.get("snipeit", "1", "thumb", "k1") is not None
    clock.advance(7 * DAY + 10)  # untouched for longer than the ttl
    assert cache.get("snipeit", "1", "thumb", "k1") is None
    assert not list((tmp_path / "c" / "snipeit").glob("*.webp"))


def test_negative_answer_is_remembered_for_ten_minutes(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock)
    assert not cache.is_missing("snipeit", "1")
    cache.note_missing("snipeit", "1")
    clock.advance(599)
    assert cache.is_missing("snipeit", "1")
    clock.advance(2)
    assert not cache.is_missing("snipeit", "1")


def test_cache_dir_is_created_and_writable_by_the_service_user(tmp_path: Path) -> None:
    root = tmp_path / "data" / "image-cache"
    cache = make_cache(root, Clock())
    cache.ensure_root()
    assert root.is_dir()
    assert (root.stat().st_mode & 0o777) == 0o700
    assert os.access(root, os.W_OK)
    put(cache, "snipeit", "1")
    assert cache.get("snipeit", "1", "thumb", "k1") is not None


def test_purge_removes_one_integration_only(tmp_path: Path) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "1")
    put(cache, "grocy", "1")
    result = cache.purge("snipeit")
    assert result == PurgeResult(removed=2, failed=0)  # data file and its metadata
    assert cache.get("snipeit", "1", "thumb", "k1") is None
    assert cache.get("grocy", "1", "thumb", "k1") is not None


def test_purge_disk_error_is_reported_and_leaves_other_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "stubborn")
    put(cache, "snipeit", "gone")
    put(cache, "grocy", "other")
    stubborn = hashlib.sha256(b"stubborn").hexdigest()[:32]
    real_unlink = Path.unlink

    def failing_unlink(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name.startswith(stubborn) and self.suffix == ".webp":
            raise OSError("disk is gone: /secret/path")
        real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing_unlink)
    with caplog.at_level(logging.DEBUG):
        result = cache.purge("snipeit")
    assert result.failed == 1
    assert result.removed == 3
    assert (tmp_path / "c" / "snipeit" / f"{stubborn}-thumb.webp").exists()
    assert cache.get("grocy", "other", "thumb", "k1") is not None
    assert "/secret/path" not in caplog.text and "disk is gone" not in caplog.text


# --- the service --------------------------------------------------------------------


class FakeImagePlugin:
    """A plugin with a picture on an upstream path and a fetch target."""

    name = "fakeapp"
    display_name = "Fake App"

    def __init__(self, source: ImageSource | None = None, *, base_key: str = "k1") -> None:
        self.source = UpstreamImage("/pic/1.jpg") if source is None else source
        self.base_key = base_key
        self.image_calls = 0

    async def image(self, identifier: str) -> ImageSource | None:
        self.image_calls += 1
        return self.source

    def image_target(self) -> ImageTarget:
        return ImageTarget(CANARY_ADDRESS, self.base_key, lambda: {"X-Token": "canary-token"})


class GeneratedPlugin:
    """Like Spoolman: it draws its picture and has no fetch target."""

    name = "drawn"
    display_name = "Drawn"

    async def image(self, identifier: str) -> ImageSource | None:
        return Generated(b"\x89PNG\r\n\x1a\n-generated")


class NoImagePlugin:
    name = "plain"
    display_name = "Plain"


def fetched(etag: str | None = "u1") -> FetchedImage:
    return FetchedImage(data=JPEG, content_type="image/jpeg", etag=etag, last_modified=None)


def make_service(
    tmp_path: Path, plugin: Any, clock: Clock | None = None
) -> tuple[ImageService, ImageCache, Clock]:
    clock = clock or Clock()
    cache = make_cache(tmp_path / "c", clock)
    service = ImageService(cache, get_plugin=lambda _name: plugin)
    return service, cache, clock


class FetchRecorder:
    def __init__(self, result: Any = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.result = fetched() if result is None else result

    async def __call__(self, target: ImageTarget, path: str, **kwargs: Any) -> Any:
        self.calls.append({"path": path, **kwargs})
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.asyncio
async def test_second_request_served_from_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    first = await service.image("fakeapp", "1", "thumb")
    second = await service.image("fakeapp", "1", "thumb")
    assert len(fetch.calls) == 1
    assert first.data == second.data
    assert first.content_type == "image/webp"  # the hub's own bytes, not the upstream's type
    assert first.etag == second.etag


@pytest.mark.asyncio
async def test_etag_revalidation_304_keeps_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    first = await service.image("fakeapp", "1", "thumb")
    clock.advance(REVALIDATE_AFTER_S + 1)
    fetch.result = NotModified()
    second = await service.image("fakeapp", "1", "thumb")
    assert [c.get("etag") for c in fetch.calls] == [None, "u1"]
    assert second.data == first.data
    await service.image("fakeapp", "1", "thumb")
    assert len(fetch.calls) == 2  # the 304 made the copy fresh again


@pytest.mark.asyncio
async def test_none_target_never_triggers_a_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def must_not_fetch(*_a: Any, **_k: Any) -> Any:
        pytest.fail("a plugin without a fetch target must never cause a fetch")

    monkeypatch.setattr(service_module, "fetch_image", must_not_fetch)
    service, _cache, _clock = make_service(tmp_path, GeneratedPlugin())
    served = await service.image("drawn", "7", "detail")
    assert served.content_type == "image/png"
    assert served.data == b"\x89PNG\r\n\x1a\n-generated"  # served as drawn, not re-encoded


@pytest.mark.asyncio
async def test_plugin_without_image_is_404(tmp_path: Path) -> None:
    service, _cache, _clock = make_service(tmp_path, NoImagePlugin())
    with pytest.raises(ImageNotFound):
        await service.image("plain", "1", "thumb")


@pytest.mark.asyncio
async def test_negative_answer_cached_ten_minutes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = FakeImagePlugin()
    plugin.image = _none_image(plugin)  # type: ignore[method-assign,assignment]
    service, _cache, clock = make_service(tmp_path, plugin)
    monkeypatch.setattr(service_module, "fetch_image", FetchRecorder())
    for _ in range(2):
        with pytest.raises(ImageNotFound):
            await service.image("fakeapp", "1", "thumb")
    assert plugin.image_calls == 1
    clock.advance(601)
    with pytest.raises(ImageNotFound):
        await service.image("fakeapp", "1", "thumb")
    assert plugin.image_calls == 2


def _none_image(plugin: FakeImagePlugin) -> Callable[[str], Awaitable[None]]:
    async def image(identifier: str) -> None:
        plugin.image_calls += 1

    return image


@pytest.mark.asyncio
async def test_single_flight_one_upstream_call_for_ten_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    release = asyncio.Event()
    calls = 0

    async def slow_fetch(*_a: Any, **_k: Any) -> FetchedImage:
        nonlocal calls
        calls += 1
        await release.wait()
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", slow_fetch)
    tasks = [asyncio.create_task(service.image("fakeapp", "1", "thumb")) for _ in range(10)]
    await asyncio.sleep(0.05)
    release.set()
    results = await asyncio.gather(*tasks)
    assert calls == 1
    assert len({r.data for r in results}) == 1


@pytest.mark.asyncio
async def test_a_request_after_reconfiguration_does_not_join_an_old_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = FakeImagePlugin(base_key="old")
    service, _cache, _clock = make_service(tmp_path, plugin)
    release = asyncio.Event()
    keys: list[str] = []

    async def slow_fetch(target: ImageTarget, *_a: Any, **_k: Any) -> FetchedImage:
        keys.append(target.base_key)
        await release.wait()
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", slow_fetch)
    old = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    plugin.base_key = "new"  # the operator changed the address or token
    fresh = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    assert keys == ["old", "new"]  # the new request fetched on its own
    release.set()
    await asyncio.gather(old, fresh)
    # Counter-test: same configuration still joins the one flight (see the single-flight test).


@pytest.mark.asyncio
async def test_a_failure_under_an_old_configuration_does_not_close_the_window_for_the_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #545: the failing window is the app's, but it belongs to the configuration that
    found it down. A request started before a purge must not reopen it for the new address."""
    plugin = FakeImagePlugin(base_key="old")
    service, _cache, _clock = make_service(tmp_path, plugin)
    release = asyncio.Event()
    fetches: list[str] = []

    async def fetch(target: ImageTarget, path: str, **_k: Any) -> FetchedImage:
        fetches.append(target.base_key)
        if target.base_key == "old":
            await release.wait()
            raise ImageUpstreamUnreachable
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", fetch)
    pending = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    plugin.base_key = "new"  # the operator changed the address ...
    await service.purge("fakeapp")  # ... and the purge ran
    release.set()
    with pytest.raises(ImageUpstreamFailed):
        await pending
    served = await service.image("fakeapp", "2", "thumb")  # the new address is asked, not skipped
    assert served.data and fetches == ["old", "new"]


@pytest.mark.asyncio
async def test_a_success_under_an_old_configuration_does_not_close_the_window_of_the_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = FakeImagePlugin(base_key="old")
    service, _cache, _clock = make_service(tmp_path, plugin)
    release = asyncio.Event()
    fetches: list[str] = []

    async def fetch(target: ImageTarget, path: str, **_k: Any) -> FetchedImage:
        fetches.append(target.base_key)
        if target.base_key == "old":
            await release.wait()
            return fetched()
        raise ImageUpstreamUnreachable

    monkeypatch.setattr(service_module, "fetch_image", fetch)
    old = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    plugin.base_key = "new"
    await service.purge("fakeapp")
    with pytest.raises(ImageUpstreamFailed):  # the new address is down: its window opens
        await service.image("fakeapp", "2", "thumb")
    release.set()
    assert (await old).data  # the old request succeeds late
    with pytest.raises(ImageUpstreamFailed):  # the window of the new address is still open ...
        await service.image("fakeapp", "3", "thumb")
    assert fetches == ["old", "new"]  # ... so it was answered at once, without a fetch


def _touch_spy(cache: ImageCache, monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    touched: list[tuple[Any, ...]] = []
    real = cache.touch

    def spy(*args: Any) -> None:
        touched.append(args)
        real(*args)

    monkeypatch.setattr(cache, "touch", spy)
    return touched


@pytest.mark.asyncio
@pytest.mark.parametrize(("switch", "touches"), [(False, 1), (True, 0)])
async def test_a_304_touches_the_copy_only_under_the_current_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, switch: bool, touches: int
) -> None:
    plugin = FakeImagePlugin(base_key="old")
    service, cache, clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    await service.image("fakeapp", "1", "thumb")  # a copy under "old"
    clock.advance(REVALIDATE_AFTER_S + 1)
    touched = _touch_spy(cache, monkeypatch)
    release = asyncio.Event()

    async def slow_304(*_a: Any, **_k: Any) -> NotModified:
        await release.wait()
        return NotModified()

    monkeypatch.setattr(service_module, "fetch_image", slow_304)
    pending = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    if switch:
        plugin.base_key = "new"
    release.set()
    assert (await pending).data  # the copy is served either way
    assert len(touched) == touches


@pytest.mark.asyncio
async def test_a_picture_fetched_under_an_old_configuration_is_served_but_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = FakeImagePlugin(base_key="old")
    service, cache, _clock = make_service(tmp_path, plugin)
    release = asyncio.Event()

    async def fetch(*_a: Any, **_k: Any) -> FetchedImage:
        await release.wait()
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", fetch)
    pending = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    plugin.base_key = "new"
    release.set()
    assert (await pending).data
    assert cache.get("fakeapp", "1", "thumb", "old") is None
    assert cache.get("fakeapp", "1", "thumb", "new") is None


@pytest.mark.asyncio
async def test_a_missing_picture_learned_under_an_old_configuration_is_not_remembered(
    tmp_path: Path,
) -> None:
    plugin = FakeImagePlugin(base_key="old")
    service, _cache, _clock = make_service(tmp_path, plugin)
    release = asyncio.Event()

    async def late_none(identifier: str) -> None:
        plugin.image_calls += 1
        await release.wait()

    plugin.image = late_none  # type: ignore[method-assign]
    pending = asyncio.create_task(service.image("fakeapp", "1", "thumb"))
    await asyncio.sleep(0.05)
    plugin.base_key = "new"
    release.set()
    with pytest.raises(ImageNotFound):
        await pending
    # The answer came from the old Kept; the new one is asked again instead of "no picture".
    assert service.cache.negative("fakeapp", "1") is None


@pytest.mark.asyncio
async def test_a_missing_picture_under_the_current_configuration_is_remembered(
    tmp_path: Path,
) -> None:
    plugin = FakeImagePlugin()

    async def none_image(identifier: str) -> None:
        return None

    plugin.image = none_image  # type: ignore[method-assign]
    service, _cache, _clock = make_service(tmp_path, plugin)
    with pytest.raises(ImageNotFound):
        await service.image("fakeapp", "1", "thumb")
    assert service.cache.negative("fakeapp", "1") is not None


@pytest.mark.asyncio
async def test_parallel_upstream_fetches_bounded_to_four_per_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    release = asyncio.Event()
    running = peak = 0

    async def slow_fetch(*_a: Any, **_k: Any) -> FetchedImage:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await release.wait()
        running -= 1
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", slow_fetch)
    tasks = [asyncio.create_task(service.image("fakeapp", str(n), "thumb")) for n in range(8)]
    await asyncio.sleep(0.1)
    assert peak == 4
    release.set()
    await asyncio.gather(*tasks)
    assert peak == 4


@pytest.mark.asyncio
async def test_each_upstream_fetch_takes_a_gate_slot_and_one_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    gate = lookup_gate.lookup_gate()
    seen_free: list[int] = []

    async def watching_fetch(*_a: Any, **_k: Any) -> FetchedImage:
        seen_free.append(gate._value)
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", watching_fetch)
    before = gate._value
    await service.image("fakeapp", "1", "thumb")
    assert seen_free == [before - 1], "the fetch ran without holding a lookup_gate slot"
    assert gate._value == before  # and the slot was given back

    # one deadline: a fetch that never returns ends as a fixed upstream failure
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.2)

    async def hanging_fetch(*_a: Any, **_k: Any) -> FetchedImage:
        await asyncio.sleep(30)
        return fetched()

    monkeypatch.setattr(service_module, "fetch_image", hanging_fetch)
    with pytest.raises(ImageUpstreamFailed):
        await asyncio.wait_for(service.image("fakeapp", "2", "thumb"), timeout=5)
    assert gate._value == before


@pytest.mark.asyncio
async def test_cache_write_failure_still_serves_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    service, cache, _clock = make_service(tmp_path, FakeImagePlugin())
    monkeypatch.setattr(service_module, "fetch_image", FetchRecorder())

    def disk_full(*_a: Any, **_k: Any) -> None:
        raise OSError(28, "No space left on device: /canary/path")

    monkeypatch.setattr(cache, "put", disk_full)
    with caplog.at_level(logging.DEBUG):
        served = await service.image("fakeapp", "1", "thumb")
    assert served.content_type == "image/webp"
    assert served.data
    assert "/canary/path" not in caplog.text


@pytest.mark.asyncio
async def test_a_changed_address_makes_the_old_entry_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = FakeImagePlugin(base_key="address-a")
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    await service.image("fakeapp", "1", "thumb")
    plugin.base_key = "address-b"
    await service.image("fakeapp", "1", "thumb")
    assert len(fetch.calls) == 2


# --- the settings hook ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_settings_hook_schedules_purge_without_blocking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.integrations import live_config

    started = asyncio.Event()
    release = asyncio.Event()
    purged: list[str] = []

    async def purge(app: str) -> None:
        started.set()
        await release.wait()
        purged.append(app)

    previous = live_config.bind_image_purge(purge)
    try:
        plugin = bound(SnipeITPlugin)
        plugin._on_settings_changed({"integrations.snipeit.url"})  # sync: must return at once
        assert purged == []  # not awaited inline
        await asyncio.wait_for(started.wait(), timeout=2)
        release.set()
        await asyncio.gather(*list(plugin._closing))
    finally:
        live_config.bind_image_purge(previous)
    assert purged == ["snipeit"]


async def _changed(tmp_path: Path, changed: str) -> tuple[ImageCache, int]:
    """Change ``changed`` on a bound Snipe-IT plugin; how many purges were scheduled."""
    from app.integrations import live_config

    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "1")
    put(cache, "grocy", "1")
    scheduled = 0

    async def purge(app: str) -> None:
        nonlocal scheduled
        scheduled += 1
        await asyncio.to_thread(cache.purge, app)

    previous = live_config.bind_image_purge(purge)
    try:
        plugin = bound(SnipeITPlugin)
        plugin._on_settings_changed({changed})
        await asyncio.gather(*list(plugin._closing))
    finally:
        live_config.bind_image_purge(previous)
    return cache, scheduled


@pytest.mark.asyncio
async def test_cache_cleared_when_base_address_changes(tmp_path: Path) -> None:
    cache, scheduled = await _changed(tmp_path, "integrations.snipeit.url")
    assert scheduled == 1
    assert not list((tmp_path / "c" / "snipeit").glob("*"))
    assert cache.get("grocy", "1", "thumb", "k1") is not None  # another integration is untouched


@pytest.mark.asyncio
async def test_cache_cleared_when_token_changes(tmp_path: Path) -> None:
    cache, scheduled = await _changed(tmp_path, "integrations.snipeit.api_key")
    assert scheduled == 1
    assert not list((tmp_path / "c" / "snipeit").glob("*"))
    assert cache.get("grocy", "1", "thumb", "k1") is not None


@pytest.mark.asyncio
async def test_an_unrelated_setting_keeps_the_cache(tmp_path: Path) -> None:
    cache, scheduled = await _changed(tmp_path, "integrations.snipeit.timeout")
    assert scheduled == 0
    assert cache.get("snipeit", "1", "thumb", "k1") is not None


# --- review round: I1 purge races ----------------------------------------------------


def test_purge_counts_a_file_removed_meanwhile_as_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "1")
    real_unlink = Path.unlink

    def vanishing(self: Path, *args: Any, **kwargs: Any) -> None:
        real_unlink(self, missing_ok=True)  # someone else removed it between list and unlink
        real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", vanishing)
    result = cache.purge("snipeit")
    assert result.failed == 0
    assert result.removed == 2


def test_purge_while_puts_run_leaves_no_error(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock, budget=40_000)
    for n in range(30):
        put(cache, "snipeit", f"seed{n}")
    errors: list[BaseException] = []
    failed: list[int] = []
    stop = threading.Event()

    def writer(tag: str) -> None:
        n = 0
        try:
            while not stop.is_set():
                put(cache, "snipeit", f"{tag}{n % 40}")
                cache.get("snipeit", f"{tag}{(n * 7) % 40}", "thumb", "k1")
                n += 1
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(t,)) for t in ("a", "b", "c")]
    for t in threads:
        t.start()
    try:
        for _ in range(25):
            failed.append(cache.purge("snipeit").failed)
    finally:
        stop.set()
        for t in threads:
            t.join()
    assert errors == []
    assert failed == [0] * 25
    cache.purge("snipeit")
    put(cache, "snipeit", "after")
    assert cache.get("snipeit", "after", "thumb", "k1") is not None  # written after the purge


# --- I2 / I3: the negative list ---------------------------------------------------------


@pytest.mark.asyncio
async def test_service_purge_clears_negatives_on_the_loop_before_the_disk_work(
    tmp_path: Path,
) -> None:
    service, cache, _clock = make_service(tmp_path, FakeImagePlugin())
    cache.note_missing("fakeapp", "1")
    seen: list[bool] = []

    def blocking_purge(app: str) -> PurgeResult:
        seen.append(cache.is_missing("fakeapp", "1"))
        return PurgeResult(0, 0)

    cache.purge = blocking_purge  # type: ignore[method-assign]
    await service.purge("fakeapp")
    assert seen == [False]  # already forgotten when the thread starts


def test_purge_itself_does_not_touch_the_negative_list(tmp_path: Path) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    cache.note_missing("snipeit", "1")
    cache.purge("snipeit")
    assert cache.is_missing("snipeit", "1")  # only forget_missing (on the loop) clears it
    cache.forget_missing("snipeit")
    assert not cache.is_missing("snipeit", "1")


def test_negative_list_is_bounded(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock)
    for n in range(NEGATIVE_MAX + 100):
        cache.note_missing("snipeit", f"id{n}")
    assert len(cache._negative) <= NEGATIVE_MAX
    assert cache.is_missing("snipeit", f"id{NEGATIVE_MAX + 99}")  # the newest are kept
    assert not cache.is_missing("snipeit", "id0")  # the oldest went


def test_expired_negatives_are_pruned_first(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock)
    for n in range(NEGATIVE_MAX):
        cache.note_missing("snipeit", f"old{n}")
    clock.advance(601)
    cache.note_missing("snipeit", "fresh")
    assert len(cache._negative) == 1


# --- I4: no rescan per put ------------------------------------------------------------


def test_put_does_not_rescan_the_cache_each_time(tmp_path: Path) -> None:
    cache = make_cache(tmp_path / "c", Clock(), budget=10_000)
    scans = 0
    real = cache._scan

    def counting() -> Any:
        nonlocal scans
        scans += 1
        return real()

    cache._scan = counting  # type: ignore[method-assign]
    for n in range(50):
        put(cache, "snipeit", f"n{n}", size=500)
        cache.get("snipeit", f"n{n}", "thumb", "k1")
    assert scans <= 1
    cache.purge("snipeit")
    put(cache, "snipeit", "again")
    assert scans <= 2  # a rescan only after a purge


def test_index_survives_a_restart(tmp_path: Path) -> None:
    clock = Clock()
    first = make_cache(tmp_path / "c", clock, budget=2_600)
    put(first, "snipeit", "a")
    clock.advance(1)
    put(first, "snipeit", "b")
    clock.advance(1)
    second = make_cache(tmp_path / "c", clock, budget=2_600)  # a new process: index from disk
    put(second, "snipeit", "c")  # over the budget: the oldest, found on disk, goes
    assert second.get("snipeit", "a", "thumb", "k1") is None
    assert second.get("snipeit", "c", "thumb", "k1") is not None


# --- I5 / M3 / M4 / M2 / M5 in the service -----------------------------------------------


@pytest.mark.asyncio
async def test_last_modified_revalidation_304_keeps_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, clock = make_service(tmp_path, FakeImagePlugin())
    stamp = "Tue, 15 Dec 2026 08:00:00 GMT"
    fetch = FetchRecorder(
        FetchedImage(data=JPEG, content_type="image/jpeg", etag=None, last_modified=stamp)
    )
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    first = await service.image("fakeapp", "1", "thumb")
    clock.advance(REVALIDATE_AFTER_S + 1)
    fetch.result = NotModified()
    second = await service.image("fakeapp", "1", "thumb")
    assert [(c.get("etag"), c.get("last_modified")) for c in fetch.calls] == [
        (None, None),
        (None, stamp),
    ]
    assert second.data == first.data


@pytest.mark.asyncio
async def test_refusal_is_remembered_ten_minutes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder(ImageRefused(ImageRefusedReason.TOO_LARGE))
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    for _ in range(2):
        with pytest.raises(ImageRefused) as caught:
            await service.image("fakeapp", "1", "thumb")
    assert len(fetch.calls) == 1
    assert caught.value.reason is ImageRefusedReason.TOO_LARGE
    clock.advance(601)
    with pytest.raises(ImageRefused):
        await service.image("fakeapp", "1", "thumb")
    assert len(fetch.calls) == 2


@pytest.mark.asyncio
async def test_stale_copy_served_when_revalidation_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    first = await service.image("fakeapp", "1", "thumb")
    clock.advance(REVALIDATE_AFTER_S + 1)
    fetch.result = ImageUpstreamFailed()
    assert (await service.image("fakeapp", "1", "thumb")).data == first.data
    clock.advance(APP_FAILING_S + 1)
    fetch.result = RuntimeError("canary")  # any non-picture failure, too
    assert (await service.image("fakeapp", "1", "thumb")).data == first.data
    # a refusal or a vanished picture still wins over the stale copy (once the app is asked again)
    clock.advance(APP_FAILING_S + 1)
    fetch.result = ImageRefused(ImageRefusedReason.SVG)
    with pytest.raises(ImageRefused):
        await service.image("fakeapp", "1", "thumb")
    # and without a copy a failure stays a failure
    clock.advance(APP_FAILING_S + 1)
    fetch.result = ImageUpstreamFailed()
    with pytest.raises(ImageUpstreamFailed):
        await service.image("fakeapp", "2", "thumb")


@pytest.mark.asyncio
async def test_unregistered_plugin_is_not_found(tmp_path: Path) -> None:
    def unknown(_name: str) -> Any:
        raise IntegrationNotFoundError("nope")

    service = ImageService(make_cache(tmp_path / "c", Clock()), get_plugin=unknown)
    with pytest.raises(ImageNotFound):
        await service.image("snipeit", "1", "thumb")


def test_cache_clock_is_public(tmp_path: Path) -> None:
    clock = Clock()
    assert make_cache(tmp_path / "c", clock).clock is clock


# --- review round 2: N1 / N2 / O1 ---------------------------------------------------------


def _bytes_on_disk(cache: ImageCache, app: str) -> int:
    return sum(p.stat().st_size for p in (cache.root / app).iterdir() if p.is_file())


def test_purge_of_one_integration_keeps_the_others_indexed(tmp_path: Path) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "1")
    put(cache, "grocy", "1")
    scans = 0
    real = cache._scan

    def counting() -> Any:
        nonlocal scans
        scans += 1
        return real()

    cache._scan = counting  # type: ignore[method-assign]
    cache.purge("snipeit")
    assert cache.get("grocy", "1", "thumb", "k1") is not None
    put(cache, "snipeit", "2")
    put(cache, "grocy", "2")
    assert scans == 0  # no rebuild of the whole index for one integration's purge
    assert cache._app_bytes["snipeit"] == _bytes_on_disk(cache, "snipeit")
    assert cache._app_bytes["grocy"] == _bytes_on_disk(cache, "grocy")


def test_a_file_that_would_not_go_stays_indexed_after_purge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = make_cache(tmp_path / "c", Clock())
    put(cache, "snipeit", "stubborn")
    stubborn = hashlib.sha256(b"stubborn").hexdigest()[:32]
    real_unlink = Path.unlink

    def failing(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name.startswith(stubborn) and self.suffix == ".webp":
            raise OSError("no")
        real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing)
    cache.purge("snipeit")
    assert cache._app_bytes["snipeit"] == _bytes_on_disk(cache, "snipeit") > 0


def test_eviction_does_not_sort_per_put(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock, budget=100_000, share=10)  # share: ~10 kB
    for n in range(15):  # past the share: every further put evicts
        put(cache, "snipeit", f"s{n}")
        clock.advance(1)
    sorts = 0
    real_sorted = sorted

    def counting_sorted(*a: Any, **k: Any) -> Any:
        nonlocal sorts
        sorts += 1
        return real_sorted(*a, **k)

    monkeypatch.setattr(cache_module, "sorted", counting_sorted, raising=False)
    for n in range(50):
        put(cache, "snipeit", f"t{n}")
        clock.advance(1)
    assert sorts == 0
    # the oldest went first: the earliest of the new ones is gone, the newest is there
    assert cache.get("snipeit", "t49", "thumb", "k1") is not None
    assert cache.get("snipeit", "s0", "thumb", "k1") is None


def test_a_get_moves_an_entry_to_the_back_of_the_line(tmp_path: Path) -> None:
    clock = Clock()
    cache = make_cache(tmp_path / "c", clock, budget=3_900)
    for ident in ("a", "b", "c"):
        put(cache, "snipeit", ident)
        clock.advance(1)
    cache.get("snipeit", "a", "thumb", "k1")  # a is now the newest
    clock.advance(1)
    put(cache, "snipeit", "d")
    assert cache.get("snipeit", "b", "thumb", "k1") is None
    assert cache.get("snipeit", "a", "thumb", "k1") is not None


@pytest.mark.asyncio
async def test_failing_app_is_remembered_for_a_minute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    first = await service.image("fakeapp", "1", "thumb")
    clock.advance(REVALIDATE_AFTER_S + 1)
    fetch.result = ImageUpstreamUnreachable()
    assert (await service.image("fakeapp", "1", "thumb")).data == first.data
    calls = len(fetch.calls)
    # inside the window: no upstream call, the stale copy at once, a 502 at once without one
    assert (await service.image("fakeapp", "1", "thumb")).data == first.data
    with pytest.raises(ImageUpstreamFailed):
        await service.image("fakeapp", "2", "thumb")
    assert len(fetch.calls) == calls
    clock.advance(APP_FAILING_S + 1)
    fetch.result = NotModified()
    assert (await service.image("fakeapp", "1", "thumb")).data == first.data
    assert len(fetch.calls) == calls + 1  # asked again once the window is over
    fetch.result = fetched()
    assert (await service.image("fakeapp", "2", "thumb")).data  # and it works again


@pytest.mark.asyncio
async def test_a_refusal_does_not_mark_the_app_as_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder(ImageRefused(ImageRefusedReason.SVG))
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    with pytest.raises(ImageRefused):
        await service.image("fakeapp", "1", "thumb")
    fetch.result = fetched()
    assert (await service.image("fakeapp", "2", "thumb")).data  # another item still fetched


class RaisingPlugin(FakeImagePlugin):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error: Exception | None = error

    async def image(self, identifier: str) -> ImageSource | None:
        if self.error is not None:
            raise self.error
        return await super().image(identifier)


async def _second_is_fetched(
    service: ImageService, fetch: FetchRecorder, monkeypatch: pytest.MonkeyPatch
) -> bool:
    """After a failure on id 1: is id 2 still sent to the app (the window stayed shut)?"""
    before = len(fetch.calls)
    fetch.result = fetched()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    try:
        await service.image("fakeapp", "2", "thumb")
    except ImageUpstreamFailed:
        return False
    return len(fetch.calls) == before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [ImageNotFound(), ImageUpstreamFailed(), RuntimeError("canary")],
    ids=["404", "error-status-for-one-item", "unexpected"],
)
async def test_answers_about_one_item_do_not_open_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder(failure)
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    with pytest.raises(ImageError):
        await service.image("fakeapp", "1", "thumb")
    assert await _second_is_fetched(service, fetch, monkeypatch)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        httpx.HTTPStatusError(
            "canary",
            request=httpx.Request("GET", "https://x.invalid"),
            response=httpx.Response(500),
        ),
        ValueError("a malformed record"),
    ],
    ids=["plugin-status-error", "malformed-record"],
)
async def test_a_plugin_error_about_one_item_does_not_open_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    plugin = RaisingPlugin(error)
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    with pytest.raises(ImageUpstreamFailed):
        await service.image("fakeapp", "1", "thumb")
    plugin.error = None  # the plugin answers normally from now on
    assert await _second_is_fetched(service, fetch, monkeypatch)


@pytest.mark.asyncio
async def test_waiting_for_the_gate_does_not_open_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.2)
    gate = lookup_gate.lookup_gate()
    for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
        await gate.acquire()
    try:
        with pytest.raises(ImageUpstreamFailed):
            await asyncio.wait_for(service.image("fakeapp", "1", "thumb"), timeout=5)
    finally:
        for _ in range(lookup_gate.MAX_BATCH_LOOKUPS):
            gate.release()
    assert fetch.calls == []
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 15.0)
    assert await _second_is_fetched(service, fetch, monkeypatch)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        ImageUpstreamUnreachable(),
        httpx.ConnectError("canary"),
        httpx.ConnectTimeout("canary"),
        httpx.PoolTimeout("canary"),
    ],
    ids=["unreachable", "plugin-connect-error", "plugin-connect-timeout", "plugin-pool-timeout"],
)
async def test_a_connect_error_opens_the_window_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder(failure)
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    with pytest.raises(ImageUpstreamFailed):
        await service.image("fakeapp", "1", "thumb")
    assert not await _second_is_fetched(service, fetch, monkeypatch)


class PerIdPlugin(FakeImagePlugin):
    """Every item has its own picture path; ``stall`` names the step that fails."""

    def __init__(self) -> None:
        super().__init__()
        self.plugin_error: Exception | None = None

    async def image(self, identifier: str) -> ImageSource | None:
        self.image_calls += 1
        if self.plugin_error is not None:
            raise self.plugin_error
        return UpstreamImage(f"/pic/{identifier}.jpg")


def _stall_in(
    step: str, plugin: PerIdPlugin, fetch: FetchRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make every upstream attempt fail in the read phase, in the named step."""
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    if step == "fetch":
        fetch.result = ImageUpstreamStalled()
    elif step == "plugin-read-timeout":
        plugin.plugin_error = httpx.ReadTimeout("canary")
    elif step == "plugin-remote-protocol":
        plugin.plugin_error = httpx.RemoteProtocolError("canary")
    elif step == "plugin-timeout":
        plugin.plugin_error = TimeoutError()
    elif step == "deadline-while-asking":
        monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.1)

        async def hanging(*_a: Any, **_k: Any) -> FetchedImage:
            fetch.calls.append({})
            await asyncio.sleep(30)
            return fetched()

        monkeypatch.setattr(service_module, "fetch_image", hanging)
    else:  # pragma: no cover
        raise AssertionError(step)


def _heal(plugin: PerIdPlugin, fetch: FetchRecorder, monkeypatch: pytest.MonkeyPatch) -> None:
    plugin.plugin_error = None
    fetch.result = fetched()
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 15.0)
    monkeypatch.setattr(service_module, "fetch_image", fetch)


async def _fails(service: ImageService, ident: str) -> None:
    with pytest.raises(ImageUpstreamFailed):
        await asyncio.wait_for(service.image("fakeapp", ident, "thumb"), timeout=5)


async def _asked(service: ImageService, plugin: PerIdPlugin, ident: str) -> bool:
    """Was the app asked for ``ident`` (the window was shut)?"""
    before = plugin.image_calls
    with contextlib.suppress(ImageUpstreamFailed):
        await asyncio.wait_for(service.image("fakeapp", ident, "thumb"), timeout=5)
    return plugin.image_calls == before + 1


READ_PHASE_STEPS = [
    "fetch",
    "plugin-read-timeout",
    "plugin-remote-protocol",
    "plugin-timeout",
    "deadline-while-asking",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("step", READ_PHASE_STEPS)
async def test_a_slow_answer_for_one_item_does_not_open_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    plugin = PerIdPlugin()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in(step, plugin, fetch, monkeypatch)
    for _ in range(STALLS_TO_OPEN + 2):  # one caller asking for one slow item, again and again
        await _fails(service, "1")
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "2")


@pytest.mark.asyncio
@pytest.mark.parametrize("step", READ_PHASE_STEPS)
async def test_read_failures_on_three_distinct_ids_open_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    assert STALLS_TO_OPEN == 3
    plugin = PerIdPlugin()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in(step, plugin, fetch, monkeypatch)
    await _fails(service, "1")
    await _fails(service, "2")
    assert await _asked(service, plugin, "3")  # the third distinct failure: still asked
    _heal(plugin, fetch, monkeypatch)
    assert not await _asked(service, plugin, "4")  # ... and now the app is left alone


@pytest.mark.asyncio
async def test_two_distinct_read_failures_keep_the_window_shut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = PerIdPlugin()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in("fetch", plugin, fetch, monkeypatch)
    await _fails(service, "1")
    await _fails(service, "2")
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "3")


@pytest.mark.asyncio
async def test_a_success_resets_the_read_failure_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = PerIdPlugin()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in("fetch", plugin, fetch, monkeypatch)
    await _fails(service, "1")
    await _fails(service, "2")
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "3")  # a success
    _stall_in("fetch", plugin, fetch, monkeypatch)
    await _fails(service, "4")
    await _fails(service, "5")
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "6")  # 2 since the success: still shut


@pytest.mark.asyncio
async def test_ids_sharing_one_slow_picture_count_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Different ids (or spellings of one id) that lead to one picture: one slow picture.
    plugin = FakeImagePlugin()  # every id answers the same path
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder(ImageUpstreamStalled())
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    for ident in ("1", "#1", "01", "x"):
        with pytest.raises(ImageUpstreamFailed):
            await service.image("fakeapp", ident, "thumb")
    assert await _second_is_fetched(service, fetch, monkeypatch)


class _CanonicalPlugin(PerIdPlugin):
    def canonical_id(self, identifier: str) -> str | None:
        digits = identifier.lstrip("#").lstrip("0")
        return digits or None


@pytest.mark.asyncio
async def test_spellings_of_one_id_count_once_in_the_plugin_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = _CanonicalPlugin()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in("plugin-read-timeout", plugin, fetch, monkeypatch)
    for ident in ("7", "#7", "007"):
        await _fails(service, ident)
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "8")


@pytest.mark.asyncio
async def test_a_purge_clears_the_read_failure_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = PerIdPlugin()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in("fetch", plugin, fetch, monkeypatch)
    await _fails(service, "1")
    await _fails(service, "2")
    await service.purge("fakeapp")  # the operator changed the address: count afresh
    await _fails(service, "3")
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "4")


@pytest.mark.asyncio
async def test_the_count_starts_afresh_after_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = PerIdPlugin()
    service, _cache, clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in("fetch", plugin, fetch, monkeypatch)
    for ident in ("1", "2", "3"):
        await _fails(service, ident)  # the window opens on the third
    clock.advance(APP_FAILING_S + 1)
    await _fails(service, "4")  # one stall after the window: not yet a fourth
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "5")


class _BrokenRecogniser(PerIdPlugin):
    def canonical_id(self, identifier: str) -> str | None:
        raise ValueError("canary")


@pytest.mark.asyncio
async def test_a_failing_recogniser_falls_back_to_the_raw_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = _BrokenRecogniser()
    service, _cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    _stall_in("plugin-read-timeout", plugin, fetch, monkeypatch)
    for _ in range(STALLS_TO_OPEN):
        await _fails(service, "9")  # still answered with a fixed 502, never the ValueError
    _heal(plugin, fetch, monkeypatch)
    assert await _asked(service, plugin, "10")


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["reencode", "cache-put"])
async def test_a_slow_encode_does_not_open_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    # The app answered; the hub's own work after the slot and gate are given back (a thread
    # pool full of re-encodes, the cache lock held by a purge) runs the deadline out.
    plugin = PerIdPlugin()
    service, cache, _clock = make_service(tmp_path, plugin)
    fetch = FetchRecorder()
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.2)
    release = threading.Event()
    if where == "reencode":
        real = encode_module.reencode

        def slow_encode(data: bytes, size: str) -> Any:
            release.wait(2)
            return real(data, size)  # type: ignore[arg-type]

        monkeypatch.setattr(service_module, "reencode", slow_encode)
    else:
        real_put = cache.put

        def slow_put(*a: Any, **k: Any) -> None:
            release.wait(2)
            real_put(*a, **k)

        monkeypatch.setattr(cache, "put", slow_put)
    try:
        for ident in ("1", "2", "3", "4"):  # more than STALLS_TO_OPEN distinct ids
            await _fails(service, ident)
    finally:
        release.set()
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 15.0)
    assert await _asked(service, plugin, "5")


@pytest.mark.asyncio
async def test_a_purge_closes_the_failing_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _cache, _clock = make_service(tmp_path, FakeImagePlugin())
    fetch = FetchRecorder(ImageUpstreamUnreachable())
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    with pytest.raises(ImageUpstreamFailed):
        await service.image("fakeapp", "1", "thumb")
    await service.purge("fakeapp")  # the operator fixed the address
    assert await _second_is_fetched(service, fetch, monkeypatch)
