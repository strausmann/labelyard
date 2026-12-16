# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The types a plugin uses to say where an item's picture comes from.

A plugin never fetches a picture itself. It answers with an :class:`ImageSource` (a path
under the configured base address, or a picture it generated) and, if it can fetch at all,
an :class:`ImageTarget` that tells the image service where and how to ask.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field


def make_base_key(base_url: str, credential_identity: str) -> str:
    """A one-way key for the cache: the base address plus who is asking, never the credential.

    credential_identity is a stable handle of the credential in use that is not the credential
    itself: the settings key it is stored under plus a version counter, or a one-way digest of
    the credential (Kept). A changed credential or address starts a fresh cache namespace. The
    result is a SHA-256 digest and cannot be turned back into either input.
    """
    digest = hashlib.sha256()
    digest.update(base_url.encode())
    digest.update(b"\0")
    digest.update(credential_identity.encode())
    return digest.hexdigest()


@dataclass(frozen=True)
class ImageTarget:
    """Where a plugin's pictures live and how to authenticate to fetch them.

    ``auth_headers`` is called once per request; its result is never stored, logged or
    returned. ``repr``/``str`` show the base address only.
    """

    base_url: str
    base_key: str = field(repr=False)
    auth_headers: Callable[[], Mapping[str, str]] = field(repr=False)

    def __repr__(self) -> str:
        return f"ImageTarget(base_url={self.base_url!r})"

    __str__ = __repr__


@dataclass(frozen=True)
class UpstreamImage:
    """A picture the app serves, at ``path`` below the configured base address."""

    path: str


@dataclass(frozen=True)
class Generated:
    """A picture the plugin drew itself (a filament swatch): PNG bytes, nothing to fetch.

    ``png`` is the ``thumb`` size; ``detail_png`` is the ``detail`` size when it differs.
    """

    png: bytes
    detail_png: bytes | None = None


ImageSource = UpstreamImage | Generated
