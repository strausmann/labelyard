# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The P-touch band (1.9.0 P5b, #551, plan Task 8).

The tape backend takes only a band whose height equals the head's pins (``PTouchBackend``,
``ptouch_raw._ptouch_print`` and ``printer_models/pt.py`` have no orientation argument). A stacked
Kept label is therefore drawn upright, its width the printable dots and its length by content, and
turned into the band here, as the QL backend turns an along image. That is not a rotated copy of a
landscape label: the label was drawn stacked first.

Which way the turn must go for the text to read right on the stuck tape is **not** known from the
code: it is an open check for the hardware print (``docs/learnings/print-feasibility.md``).
"""

from __future__ import annotations

from typing import Final

from PIL import Image

#: Counter-clockwise: the top row of the upright label is the first column of the band.
PT_ACROSS_TURN: Final = Image.Transpose.ROTATE_90


def to_pt_band(upright: Image.Image, printable_px: int) -> Image.Image:
    """``upright`` (``printable_px`` wide) turned into the band: ``printable_px`` high.

    Raises ``ValueError`` for an image of another width: the turn would hand the printer a band
    that is not as high as its pins.
    """
    if upright.width != printable_px:
        raise ValueError(
            f"an upright tape label must be the printable {printable_px} dots wide, "
            f"not {upright.width}"
        )
    return upright.transpose(PT_ACROSS_TURN)
