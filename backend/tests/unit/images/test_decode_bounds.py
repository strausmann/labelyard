# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Picture decodes are bounded: how many run, how many wait, one flight per item.

A decode of a picture at the pixel cap needs hundreds of MiB, so the number of decoding
threads is fixed and small, a deadline that ends a wait does not free the thread's slot, and
the pictures (and bytes) held for decoding are bounded.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import app.images.decode as decode_module
import app.images.service as service_module
import pytest
from app.images.cache import ImageCache
from app.images.encode import EncodedImage
from app.images.errors import ImageBusy, ImageRefused, ImageRefusedReason, ImageUpstreamFailed
from app.images.fetch import FetchedImage
from app.images.service import ImageService
from app.images.source import ImageSource, ImageTarget, UpstreamImage

PICTURE = b"x" * 1000


class Plugin:
    name = "fakeapp"
    display_name = "Fake"

    def __init__(self) -> None:
        self.asked: list[str] = []

    def image_target(self) -> ImageTarget:
        return ImageTarget("http://up.test", "k", lambda: {})

    def canonical_id(self, identifier: str) -> str | None:
        return str(int(identifier)) if identifier.isdigit() else None

    async def image(self, identifier: str) -> ImageSource | None:
        self.asked.append(identifier)
        return UpstreamImage(f"/p/{identifier}")


class SlowEncode:
    """A ``reencode`` that holds its thread until released and counts the threads inside."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.release = threading.Event()
        self.now = 0
        self.max = 0
        self.calls = 0

    def __call__(self, data: bytes, size: str) -> EncodedImage:
        with self._lock:
            self.calls += 1
            self.now += 1
            self.max = max(self.max, self.now)
        try:
            self.release.wait(10)
            return EncodedImage(b"done", "image/webp")
        finally:
            with self._lock:
                self.now -= 1


@pytest.fixture
def slow(monkeypatch: pytest.MonkeyPatch) -> Iterator[SlowEncode]:
    encode = SlowEncode()

    async def fetch(target: ImageTarget, path: str, **_: Any) -> FetchedImage:
        return FetchedImage(PICTURE, "image/png", None, None)

    monkeypatch.setattr(service_module, "reencode", encode)
    monkeypatch.setattr(service_module, "fetch_image", fetch)
    yield encode
    encode.release.set()  # never leave a thread waiting


def make_service(tmp_path: Path, plugin: Plugin | None = None) -> ImageService:
    cache = ImageCache(tmp_path / "c", budget_bytes=10**8, ttl=1000, share_percent=50)
    used = plugin or Plugin()
    return ImageService(cache, get_plugin=lambda _name: used)


async def settle(condition: Any, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.005)


@pytest.mark.asyncio
async def test_many_ids_never_decode_in_parallel(tmp_path: Path, slow: SlowEncode) -> None:
    service = make_service(tmp_path)
    waiting = [
        asyncio.ensure_future(service.image("fakeapp", str(i), "thumb")) for i in range(1, 13)
    ]
    await settle(lambda: slow.now >= 1)
    await asyncio.sleep(0.2)  # enough for every other fetch to reach the decode step
    slow.release.set()
    served = await asyncio.gather(*waiting)
    assert [s.data for s in served] == [b"done"] * 12
    assert slow.max == 1


@pytest.mark.asyncio
async def test_a_deadline_does_not_free_the_slot_of_a_running_decode(
    tmp_path: Path, slow: SlowEncode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.1)
    service = make_service(tmp_path)
    for start in (1, 7):  # two rounds: the second arrives while the first thread still runs
        results = await asyncio.gather(
            *(service.image("fakeapp", str(i), "thumb") for i in range(start, start + 6)),
            return_exceptions=True,
        )
        assert all(isinstance(r, Exception) for r in results)
    assert slow.max == 1
    assert slow.calls == 1  # the ones that only waited never reached a thread
    slow.release.set()
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 15.0)
    served = await service.image("fakeapp", "99", "thumb")  # no slot leaked
    assert served.data == b"done"
    assert slow.max == 1


@pytest.mark.asyncio
async def test_two_spellings_of_one_id_are_one_flight_and_one_copy(
    tmp_path: Path, slow: SlowEncode
) -> None:
    plugin = Plugin()
    service = make_service(tmp_path, plugin)
    waiting = [
        asyncio.ensure_future(service.image("fakeapp", spelling, "thumb"))
        for spelling in ("5", "05", "005")
    ]
    await settle(lambda: slow.now >= 1)
    slow.release.set()
    await asyncio.gather(*waiting)
    await service.image("fakeapp", "0005", "thumb")  # from the cache
    assert plugin.asked == ["5"]
    assert slow.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bound", "value"), [("MAX_WAITING_DECODES", 2), ("MAX_WAITING_BYTES", 2 * len(PICTURE))]
)
async def test_over_the_waiting_bound_is_busy_and_nothing_is_remembered(
    tmp_path: Path, slow: SlowEncode, monkeypatch: pytest.MonkeyPatch, bound: str, value: int
) -> None:
    monkeypatch.setattr(decode_module, bound, value)
    service = make_service(tmp_path)
    first = asyncio.ensure_future(service.image("fakeapp", "1", "thumb"))
    await settle(lambda: slow.now == 1)
    queued = [asyncio.ensure_future(service.image("fakeapp", i, "thumb")) for i in ("2", "3")]
    await settle(lambda: service.decoder.waiting == 2)
    with pytest.raises(ImageBusy) as refused:
        await service.image("fakeapp", "4", "thumb")
    assert (refused.value.status, refused.value.code) == (429, "rate_limit_exceeded")
    slow.release.set()
    await asyncio.gather(first, *queued)
    assert (service.decoder.waiting, service.decoder.waiting_bytes) == (0, 0)
    assert (await service.image("fakeapp", "4", "thumb")).data == b"done"  # asked again


@pytest.mark.asyncio
async def test_a_cancelled_waiter_gives_its_place_back(
    tmp_path: Path, slow: SlowEncode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.2)
    service = make_service(tmp_path)
    results = await asyncio.gather(
        *(service.image("fakeapp", str(i), "thumb") for i in (1, 2, 3)), return_exceptions=True
    )
    assert all(isinstance(r, Exception) for r in results)
    assert (service.decoder.waiting, service.decoder.waiting_bytes) == (0, 0)
    assert slow.calls == 1


@pytest.mark.asyncio
async def test_busy_serves_the_stale_copy(
    tmp_path: Path, slow: SlowEncode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decode_module, "MAX_WAITING_DECODES", 0)
    now = [1000.0]
    cache = ImageCache(
        tmp_path / "c", budget_bytes=10**8, ttl=10**6, share_percent=50, clock=lambda: now[0]
    )
    plugin = Plugin()
    service = ImageService(cache, get_plugin=lambda _name: plugin)
    cache.put("fakeapp", "2", "thumb", b"old", "image/webp", None, "k")
    now[0] += service_module.REVALIDATE_AFTER_S + 1
    first = asyncio.ensure_future(service.image("fakeapp", "1", "thumb"))
    await settle(lambda: slow.now == 1)
    assert (await service.image("fakeapp", "2", "thumb")).data == b"old"
    slow.release.set()
    await first


@pytest.mark.asyncio
async def test_close_ends_the_decoder(tmp_path: Path, slow: SlowEncode) -> None:
    slow.release.set()
    service = make_service(tmp_path)
    await service.image("fakeapp", "1", "thumb")
    service.close()
    with pytest.raises(Exception, match="could not be fetched"):
        await service.image("fakeapp", "2", "thumb")
    assert slow.calls == 1
    assert (service.decoder.waiting, service.decoder.waiting_bytes) == (0, 0)
    with pytest.raises(RuntimeError):
        service.decoder._executor.submit(int)


@pytest.mark.asyncio
@pytest.mark.parametrize("purged", [False, True], ids=["kept", "purged"])
async def test_a_refusal_that_comes_after_the_deadline_is_still_remembered(
    tmp_path: Path, slow: SlowEncode, monkeypatch: pytest.MonkeyPatch, purged: bool
) -> None:
    """Else a slow picture that is refused is fetched and decoded again on every view."""
    calls: list[int] = []
    release = threading.Event()

    def refusing(data: bytes, size: str) -> EncodedImage:
        calls.append(1)
        release.wait(10)
        raise ImageRefused(ImageRefusedReason.DECODE_FAILED)

    monkeypatch.setattr(service_module, "reencode", refusing)
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 0.1)
    plugin = Plugin()
    service = make_service(tmp_path, plugin)
    with pytest.raises(ImageUpstreamFailed):
        await service.image("fakeapp", "1", "thumb")
    if purged:  # the operator changed something meanwhile: nothing old is kept
        plugin.image_target = lambda: ImageTarget("http://up.test", "new", lambda: {})  # type: ignore[method-assign]
        await service.purge("fakeapp")
    release.set()
    await settle(lambda: not service.decoder._slot.locked())
    monkeypatch.setattr(service_module, "IMAGE_DEADLINE_S", 15.0)

    with pytest.raises(ImageRefused):
        await service.image("fakeapp", "1", "thumb")

    assert len(calls) == (2 if purged else 1)
