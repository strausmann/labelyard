# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What a lifespan binds into module level slots, and how it is put back (1.9.0 P4, #151).

A slot is one module level value with a way to read and to write it (a settings reader, a page
job handler). ``Bindings`` remembers what it bound and puts it back in reverse order, on a clean
stop as well as on a start that fails half way (it is a context manager, and ``undo`` may also be
called earlier: what is undone once is not undone again).

One process has one app in the hub. Tests may run two, and they need not end in the order they
started, so the claims of all living ``Bindings`` are kept: a slot is only written when it still
holds the own value, and the claim that replaced it inherits what it had replaced.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self


@dataclass(frozen=True)
class Slot:
    """One module level value: ``name`` identifies it, ``read`` and ``write`` reach it."""

    name: str
    read: Callable[[], Any]
    write: Callable[[Any], object]

    @classmethod
    def swapping(cls, name: str, swap: Callable[[Any], Any]) -> Slot:
        """A slot whose only access is ``swap(new) -> previous`` (the ``bind_*`` functions)."""

        def read() -> Any:
            current = swap(None)
            swap(current)
            return current

        return cls(name, read, swap)


@dataclass(eq=False)
class _Claim:
    slot: Slot
    value: object
    previous: object


_live: list[_Claim] = []


class Bindings:
    """The bindings of one lifespan."""

    def __init__(self) -> None:
        self._claims: list[_Claim] = []

    def bind(self, slot: Slot, value: object) -> None:
        claim = _Claim(slot, value, slot.read())
        # Remembered before the write: a write that fails half way is put back too.
        self._claims.append(claim)
        _live.append(claim)
        slot.write(value)

    def undo(self) -> None:
        while self._claims:
            claim = self._claims.pop()
            _live.remove(claim)
            for other in _live:
                if other.slot.name == claim.slot.name and other.previous is claim.value:
                    other.previous = claim.previous
            if claim.slot.read() is claim.value:
                claim.slot.write(claim.previous)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.undo()
