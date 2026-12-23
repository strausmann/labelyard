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

from typing import Final

HANG_BOUND_S: Final = 60.0
