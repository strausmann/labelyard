# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Turn a fetched picture into bytes the hub produced itself (ADR 0078).

The rule, stated once: the output is WebP (quality 80), or PNG when the source has an alpha
channel; the long edge is 160 px (``thumb``) or 640 px (``detail``); the content type is the
one the hub produced, never the source's. Metadata (EXIF, ICC, text chunks) is not carried
over, and Pillow never sees it (``app.images.strip``); the EXIF orientation is applied to
the pixels, so the picture still stands upright.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Literal

from PIL import Image, UnidentifiedImageError

from app.images.errors import ImageRefused, ImageRefusedReason
from app.images.headers import PictureHeader, read_header
from app.images.strip import strip_metadata

MAX_PIXELS = 40_000_000
MAX_WEBP_PIXELS = 24_000_000
"""libwebp keeps two full canvases beside Pillow's own copies, 16 bytes for every pixel: at 40
megapixels that peaked at 650 MiB, at 24 it stays near the other formats. 6000 x 4000 passes."""
SIZES: dict[str, int] = {"thumb": 160, "detail": 640}
WEBP_QUALITY = 80
_TURNS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


@dataclass(frozen=True)
class EncodedImage:
    data: bytes
    content_type: str


def check_dimensions(data: bytes) -> PictureHeader:
    """The declared type and size of ``data``, refused above the pixel cap, without Pillow.

    Pillow's own ``MAX_IMAGE_PIXELS`` merely warns at its value and raises at twice of it, so
    the cap is compared here, before Pillow sees the file.
    """
    header = read_header(data)
    cap = MAX_WEBP_PIXELS if header.kind == "WEBP" else MAX_PIXELS
    if header.width * header.height > cap:
        raise ImageRefused(ImageRefusedReason.TOO_MANY_PIXELS)
    return header


def reencode(data: bytes, size: Literal["thumb", "detail"]) -> EncodedImage:
    """Decode ``data`` and produce the hub's own bounded picture (see the module text)."""
    header = check_dimensions(data)
    edge = SIZES[size]
    # Pillow gets the picture without its metadata, checked again (``app.images.strip``).
    picture = strip_metadata(data)
    bare, orientation = picture.data, picture.orientation
    try:
        # ``formats``: only the reader of the type that was checked may touch the file.
        with Image.open(io.BytesIO(bare), formats=(header.kind,)) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ImageRefused(ImageRefusedReason.TOO_MANY_PIXELS)
            has_alpha = source.mode in ("RGBA", "LA", "PA") or "transparency" in source.info
            target = "RGBA" if has_alpha else "RGB"
            # Memory: scale first, turn and convert the small picture. A full-size copy of a
            # picture at the pixel cap is 160 MiB, and ``thumbnail`` on the not yet loaded
            # source lets a JPEG be decoded at a fraction of its size (``draft``). Every other
            # mode is converted first: a palette would otherwise be scaled without smoothing.
            plain = source.mode == target or (source.mode == "L" and not has_alpha)
            work: Image.Image = source if plain else source.convert(target)
            if not plain:
                # Held on to, the source would be a third full-size picture beside the
                # converted one and the premultiplied copy the resize makes of that.
                source.close()
            work.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            # The box is square, so turning after scaling gives the same picture size.
            turn = _TURNS.get(orientation)
            if turn is not None:
                work = work.transpose(turn)
            if work.mode != target:
                work = work.convert(target)
            # A picture that already fits the box is not loaded yet, and until then ``info`` says
            # how to read it (interlaced PNG).
            work.load()
            work.info = {}  # nothing of the source survives beside the pixels
            out = io.BytesIO()
            if has_alpha:
                work.save(out, format="PNG", optimize=True)
                content_type = "image/png"
            else:
                work.save(out, format="WEBP", quality=WEBP_QUALITY)
                content_type = "image/webp"
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ImageRefused(ImageRefusedReason.DECODE_FAILED) from None
    return EncodedImage(out.getvalue(), content_type)
