# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared exception base types for App-Lookup clients."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar, TypedDict


class AppLookupNotFoundError(Exception):
    """Raised when an App-Lookup client cannot find the requested entity.

    All concrete not-found errors (SnipeITNotFoundError, GrocyNotFoundError,
    SpoolmanNotFoundError) inherit from this base so callers can catch any
    client's not-found in a single ``except AppLookupNotFoundError`` clause.
    """


class IntegrationNotConfiguredError(Exception):
    """Raised when a lookup targets an integration without URL (or key) in the settings."""


HUB_STOPPING_CODE = "hub_stopping"
HUB_STOPPING_MESSAGE = "The hub is stopping and takes no new print. Try again in a minute."
"""The fixed text of ``hub_stopping`` (HTTP 503, with ``Retry-After``): every way into the print
queue refuses with it from the moment the hub is told to stop (1.9.0 P4, #151)."""

HUB_STOPPING_RETRY_AFTER_S = 30
"""The ``Retry-After`` of a ``hub_stopping`` answer: a restart takes about this long (migrations
included); a sender that tries again then finds the hub up."""


class HubStoppingError(Exception):
    """The hub was told to stop (SIGTERM) and takes no new print; a restart will.

    Raised by every way into the ``PrintQueue`` once ``begin_drain`` ran. Nothing was stored or
    printed by the refused call: the caller (a browser, a webhook sender) tries again later.
    """

    def __init__(self) -> None:
        super().__init__(HUB_STOPPING_MESSAGE)


LOOKUP_TIMEOUT_CODE = "lookup-timeout"
LOOKUP_TIMEOUT_MESSAGE = "The integration lookups did not finish in time."
"""The fixed text of ``lookup-timeout``, for every route and the render check (#405)."""

DEFAULT_LOOKUP_BATCH_DEADLINE_S = 30.0
"""Default of ``integrations.lookup_batch_deadline_s`` and ``LABELYARD_LOOKUP_BATCH_DEADLINE_S``."""


class LookupDeadlineError(Exception):
    """A lookup of a fan-out request was not done when the request's deadline passed (#405).

    Not a ``LookupFailedError``: the integration did not fail, the request ran out of time
    (``integrations.lookup_batch_deadline_s``). Answered as 504 ``lookup-timeout``.
    """


class LookupFailedError(Exception):
    """Resolving label data via an integration plugin failed.

    This is the umbrella exception for all lookup failures:

    - UnknownAppError: config mismatch (unknown app name)
    - LookupResponseTooLargeError: the upstream answer exceeded the size limit
    - LookupResponseCompressedError: the upstream compressed its answer despite ``identity``
    - Any runtime exception from a plugin is wrapped into this type

    The REST layer catches this single type to return HTTP 502. It lives here, not in
    ``lookup_service``, so the plugin base can raise subclasses without an import cycle;
    ``app.services.lookup_service`` re-exports it.
    """


class LookupRefusedError(LookupFailedError):
    """A lookup the integration answered, but whose answer cannot be used as asked.

    Not an outage and not "not found": the REST layer answers it with its own ``status`` and
    ``code`` and the fixed ``message`` (ADR 0068: the exception text is never relayed, it can hold
    upstream data). What a client may act on is in :meth:`detail`, as fields. A
    ``LookupFailedError`` subclass so every lookup path that already handles a failed lookup keeps
    working; the sites that know it answer it before the generic 502.
    """

    status: ClassVar[int] = 502
    code: ClassVar[str] = "integration_lookup_failed"
    message: ClassVar[str] = "The integration failed or could not be reached."

    def detail(self) -> dict[str, object]:
        """The structured values of the answer; empty when there are none."""
        return {}


class WebAddressRequiredError(LookupRefusedError):
    """A label whose QR code is the item's page under the web address, and none is set (HTTP 422).

    Kept's code is ``<web address>/l/<code>``; the base address is often internal and opens
    nowhere on a phone, so the hub prints nothing instead. Reading, searching and the inbox
    snapshot do not need the address; only a print, a sheet, the render check and the preview
    raise this. The text names the setting and no address, code or token.
    """

    status = 422
    code = "web_address_required"
    message = (
        "Kept needs its public web address before labels can be printed. "
        "Set it under Settings > Integrations > Kept."
    )


class LookupCandidate(TypedDict):
    """One item an ambiguous identifier names: the integration's integer id and its name."""

    id: int
    name: str


#: Candidates an ambiguous answer lists; the rest is counted in ``total``.
MAX_LOOKUP_CANDIDATES = 10


class AmbiguousLookupError(LookupRefusedError):
    """The identifier names several items in the integration, so none can be picked (HTTP 409).

    Not an ``AppLookupNotFoundError``: the item exists, it is just not unique. Clients and the
    inbox refresh must not treat it as a deleted item. ``candidates`` are validated by the
    plugin (integer id, string name, at most :data:`MAX_LOOKUP_CANDIDATES`), ``total`` is how
    many items matched.
    """

    status = 409
    code = "app-lookup-ambiguous"
    message = "Several items in the integration have this identifier."

    def __init__(
        self,
        message: str,
        candidates: Sequence[LookupCandidate] = (),
        total: int | None = None,
    ) -> None:
        super().__init__(message)
        self.candidates: tuple[LookupCandidate, ...] = tuple(candidates)[:MAX_LOOKUP_CANDIDATES]
        self.total = total if total is not None else len(self.candidates)

    def detail(self) -> dict[str, object]:
        return {"candidates": list(self.candidates), "total": self.total}


class LookupTooBroadError(LookupRefusedError):
    """The identifier matches more items than the hub reads, so no answer is certain (HTTP 422).

    The client can fix it with a longer identifier, so it is a 422 of its own and not a 502.
    """

    status = 422
    code = "app-lookup-too-broad"
    message = "The identifier matches too many items in the integration; use a longer one."
