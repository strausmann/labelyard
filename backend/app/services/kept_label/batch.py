# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A Kept label in a batch (1.9.0 P5b, #551): turned so it prints in the direction it was drawn.

The QL backend turns every image of an ``along`` batch with ``ROTATE_270`` and none of an
``across`` batch (``brother_ql_backend.prepare_image``). A Kept image is drawn in its variant's
direction (an ``along`` variant as the along band, an ``across`` variant as the across image), so
one whose direction differs from the batch's is turned first, as the spool labels are
(``spool_label_for_batch``). P-touch batches need no turn: their images are bands.
"""

from __future__ import annotations

from PIL import Image

from app.schemas.label_layout import LabelOrientation


def kept_label_for_batch(
    image: Image.Image,
    variant_direction: LabelOrientation,
    batch_orientation: LabelOrientation | None,
) -> Image.Image:
    """The Kept image as handed to the backend in a batch of ``batch_orientation``.

    The same direction, or no batch direction: unchanged. An ``along`` image in an ``across``
    batch (which the backend does not turn): ``ROTATE_270``, the turn the backend would have made.
    An ``across`` image in an ``along`` batch (which the backend turns by ``ROTATE_270``):
    ``ROTATE_90``, the inverse of that turn, so it reaches the head as drawn.
    """
    if batch_orientation is None or batch_orientation is variant_direction:
        return image
    if variant_direction is LabelOrientation.ALONG:
        return image.transpose(Image.Transpose.ROTATE_270)
    return image.transpose(Image.Transpose.ROTATE_90)
