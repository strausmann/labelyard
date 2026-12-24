# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one bound a test puts on a wait that must end, so that a hang fails instead of freezing.

A test that proves "this answer does not wait for X" proves it **by order**: X is held shut (a gate
that is not opened, a Paperless that does not answer), the answer comes anyway, and only then is X
let go. The time the answer took is not the proof, so no test asserts a duration against real
work: a runner that is two or three times slower than the one the limit was chosen on turns a
correct hub red (the 5 second budget of the Kept webhook test, CI of 1.9.0 P4). The bound below
only turns a hang into a failure; it is far above any honest run and never the property itself.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

HANG_BOUND_S: Final = 60.0

#: How many times the configured deadline a correct wait may take, and the flat allowance on top.
#: A deadline of 0.05 s ends at about 0.05 s; a runner would have to be ten times slower, plus
#: half a second, to reach the bound, while a deadline that is three seconds too long (the mistake
#: the test is there for) is over it at once for every deadline used (up to 0.2 s). Order is still
#: the proof that the wait ended for the right reason; this only pins that it ended at the
#: deadline that was configured.
DEADLINE_SLACK_FACTOR: Final = 10.0
DEADLINE_SLACK_FLAT_S: Final = 0.5


@asynccontextmanager
async def ends_near(deadline_s: float) -> AsyncIterator[None]:
    """A wait that a configured deadline of ``deadline_s`` ends: it must end, and near that
    deadline. Inside: ``HANG_BOUND_S`` is the guard against a hang, then the elapsed time is held
    against a bound **relative to the deadline** (``DEADLINE_SLACK_FACTOR``), never an absolute
    number of seconds that a slow runner could reach."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    async with asyncio.timeout(HANG_BOUND_S):
        yield
    took = loop.time() - started
    limit = DEADLINE_SLACK_FACTOR * deadline_s + DEADLINE_SLACK_FLAT_S
    assert took < limit, (
        f"the wait took {took:.2f} s: a deadline of {deadline_s} s ends it by {limit:.2f} s"
    )
