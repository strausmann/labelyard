# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The bounded stage every picture decode goes through (ADR 0069).

A decode holds the whole picture, so the number of decoding threads is fixed: ``DECODE_WORKERS``
is 1, which keeps the peak at one picture's worth. Measured for the largest accepted pictures
(peak of the process, which idles at about 25 MiB): PNG with any kind of transparency 345 MiB,
progressive JPEG 270 MiB, CMYK-like progressive JPEG of four components 490 MiB, WebP at its
own cap of 24 megapixels about 430 MiB. The shape does not matter, as each side is bounded
(``MAX_SIDE``). One takes 1 to 2 s on the development machine; a
progressive JPEG with the most scans it may hold up to 3.5 s. So the ten or so decodes that fit
in a request's 15 s drain an ordinary queue, not one full of the largest pictures. The threads
are the hub's own, not the default executor's: a slot is
given back only when its thread has finished, never when the caller stopped waiting.

Behind the slot at most ``MAX_WAITING_DECODES`` pictures and ``MAX_WAITING_BYTES`` of their
fetched bytes wait; over that the answer is ``ImageBusy`` (429, ask again shortly). A wait that
is cancelled (the request's deadline) gives its place back at once.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Final

from app.images.errors import ImageBusy

DECODE_WORKERS: Final = 1
MAX_WAITING_DECODES: int = 64
"""More than the rows of one list page, so an ordinary view is never turned away."""
MAX_WAITING_BYTES: int = 64 * 1024 * 1024


class DecodeQueue:
    """Runs ``work(data, size)`` on the decode thread, bounded as the module text says.

    Its counters belong to the event loop thread.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=DECODE_WORKERS, thread_name_prefix="image-decode"
        )
        self._slot = asyncio.Semaphore(DECODE_WORKERS)
        self.waiting = 0
        self.waiting_bytes = 0

    async def run[S: str, T](
        self,
        work: Callable[[bytes, S], T],
        data: bytes,
        size: S,
        done: Callable[[asyncio.Future[T]], None] | None = None,
    ) -> T:
        """``done`` sees the finished work also when the caller has stopped waiting."""
        await self._enter(len(data))
        try:
            running = asyncio.get_running_loop().run_in_executor(self._executor, work, data, size)
        except BaseException:  # closed: the hub is stopping
            self._slot.release()
            raise
        running.add_done_callback(self._finished)
        if done is not None:
            running.add_done_callback(done)
        # shield: cancelling the caller must not mark the thread's future done while it runs,
        # or the slot would be free with the thread still decoding.
        return await asyncio.shield(running)

    async def _enter(self, size: int) -> None:
        """Take a decode slot, waiting within the bounds."""
        if not self._slot.locked():
            await self._slot.acquire()  # free: returns at once
            return
        if self.waiting >= MAX_WAITING_DECODES or self.waiting_bytes + size > MAX_WAITING_BYTES:
            raise ImageBusy
        self.waiting += 1
        self.waiting_bytes += size
        try:
            await self._slot.acquire()
        finally:
            self.waiting -= 1
            self.waiting_bytes -= size

    def _finished(self, done: asyncio.Future[Any]) -> None:
        self._slot.release()
        if not done.cancelled():
            done.exception()  # retrieved: the caller re-raises it, or has already given up

    def close(self) -> None:
        """Accept nothing more; a decode in progress ends on its own thread."""
        self._executor.shutdown(wait=False, cancel_futures=True)
