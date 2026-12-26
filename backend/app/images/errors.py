# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The failures of fetching and validating an integration image (ADR 0078).

Every failure carries a fixed ``code`` and a fixed text. Neither ever contains the upstream's
address, the path asked for, the answer received or the reason a picture was refused (ADR
0068, CWE-209): the reason lives only in ``ImageRefused.reason`` for tests and counters.
The route layer (Task 3) maps ``code`` to ``status``.
"""

from __future__ import annotations

from enum import StrEnum


class ImageRefusedReason(StrEnum):
    """Which check refused a picture. Internal: never part of a response or a log line."""

    BAD_PATH = "bad_path"
    FOREIGN_REDIRECT = "foreign_redirect"
    TOO_MANY_REDIRECTS = "too_many_redirects"
    PRIVATE_ADDRESS = "private_address"
    BAD_CONTENT_TYPE = "bad_content_type"
    BAD_MAGIC = "bad_magic"
    SVG = "svg"
    TOO_LARGE = "too_large"
    TOO_MANY_PIXELS = "too_many_pixels"
    DECODE_FAILED = "decode_failed"
    CROWDED_HEADER = "crowded_header"
    TOO_MANY_SCANS = "too_many_scans"


class ImageError(Exception):
    """Base of every image failure; ``code`` and ``status`` are fixed per subclass."""

    code: str = "image_upstream_failed"
    status: int = 502
    message: str = "The image could not be fetched."

    def __init__(self) -> None:
        super().__init__(self.message)

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"


class ImageNotFound(ImageError):  # noqa: N818 (the plan names these classes)
    """The item has no picture (or the upstream does not have the file)."""

    code = "item_image_not_found"
    status = 404
    message = "The item has no image."


class ImageUpstreamFailed(ImageError):  # noqa: N818
    """The app did not answer in time, or answered with an error."""

    code = "image_upstream_failed"
    status = 502
    message = "The image could not be fetched."


class ImageUpstreamUnreachable(ImageUpstreamFailed):
    """The app could not be reached at all: the name did not resolve (or resolved to nothing),
    the connection was refused or timed out, or no connection slot was free.

    Same code and text as its parent: the response does not change. The service tells them
    apart because only an unreachable app is left alone for a while; an error answer about one
    item says nothing about the next one.
    """


class ImageUpstreamStalled(ImageUpstreamFailed):
    """Reached, but this answer did not arrive: a read or write timed out or broke off, the
    answer was malformed, or the total time ran out.

    That can be one slow or broken picture as well as a hanging app, so the service only
    counts it: failures on several different pictures in a row leave the app alone for a
    while, one picture asked for again and again never does. Same code and text as its parent.
    """


class ImageBusy(ImageError):  # noqa: N818
    """Too many pictures are waiting to be decoded: ask again after ``retry_after_s``.

    The code is the hub's usual one for "too much at once". Nothing is remembered about the
    item: the next request tries again.
    """

    code = "rate_limit_exceeded"
    status = 429
    message = "Too many pictures at once; try again shortly."
    retry_after_s = 5


class ImageRefused(ImageError):  # noqa: N818
    """The hub refused to touch or to pass on this picture."""

    code = "image_refused"
    status = 502
    message = "The image was refused."

    def __init__(self, reason: ImageRefusedReason) -> None:
        super().__init__()
        self.reason = reason

    def __repr__(self) -> str:
        return "ImageRefused()"  # the reason is an attribute for tests, not for a log line
