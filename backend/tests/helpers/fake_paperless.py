# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A fake Paperless for the browser tests: the read routes the ASN client uses, invented numbers.

The shapes follow what the client sends and reads (``app/integrations/paperless/client.py``):
the document list by key with ``archive_serial_number__gte``, ``__lte`` and ``__gt``, ``ordering``
and ``page_size``, ``next_asn``, ``/api/config/``, ``/api/ui_settings/`` and ``/api/statistics/``.
It holds a set of numbers and nothing else: no document, no title, no content. Like the fake Kept it
is read-only by construction (it answers any request that is not a GET with 405) and every host,
token and number is made up.

``down`` makes it answer 503 to everything, so a spec can show the "Paperless did not answer"
pages without stopping a server; ``delay_s`` makes every answer late, so the hub's own timeout is
the one that ends the call (the path of a Paperless that hangs). ``superuser`` says whether the
token's user sees every document (the real answer of ``/api/ui_settings/``), and a page of the
document list holds at most ``PAGE_CAP`` rows like the real one; ``more`` documents can be added
(``pad``) so that an archive is longer than the 1000 rows of one request of the client.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any
from urllib.parse import parse_qs, urlsplit

AUTH_SCHEME = "Token"
PAGE_CAP = 100_000
"""The most rows of a page: Paperless clamps a larger ``page_size`` to its ``max_page_size``.

The client asks for 1000 rows and treats any shorter page than ``min(1000, count)`` as an
inconsistent answer, so a fake that clamped lower would not model Paperless but break the read.
An archive longer than 1000 numbers is what makes the client page."""


class FakePaperless:
    def __init__(self, token: str, numbers: Collection[int], *, prefix: str | None = None) -> None:
        self.token = token
        self.numbers: set[int] = set(numbers)
        self.prefix = prefix
        self.down = False
        self.delay_s = 0.0
        self.superuser = True
        self.requests: list[tuple[str, str]] = []

    def reset(self, numbers: Collection[int]) -> None:
        self.numbers = set(numbers)
        self.down = False
        self.delay_s = 0.0
        self.superuser = True

    def _json(self, status: int, body: Any) -> tuple[int, dict[str, str], bytes]:
        return status, {"content-type": "application/json"}, json.dumps(body).encode()

    def answer(
        self, method: str, target: str, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        self.requests.append((method, target))
        if self.down:
            return self._json(503, {"detail": "down"})
        if method != "GET":
            return self._json(405, {"detail": "read only"})
        if headers.get("authorization") != f"{AUTH_SCHEME} {self.token}":
            return self._json(401, {"detail": "bad token"})
        parts = urlsplit(target)
        query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        path = parts.path
        if path == "/api/ui_settings/":
            return self._json(200, {"user": {"is_superuser": self.superuser}})
        if path == "/api/statistics/":
            # The statistics count what the instance holds; a user who does not see
            # everything lists fewer (hidden documents).
            hidden = 0 if self.superuser else 7
            return self._json(200, {"documents_total": len(self.numbers) + hidden})
        if path == "/api/config/":
            return self._json(
                200,
                [
                    {
                        "id": 1,
                        "externally_configured_variables": ["PAPERLESS_REDIS", "PAPERLESS_URL"],
                        "barcode_asn_prefix": self.prefix,
                    }
                ],
            )
        if path == "/api/documents/next_asn/":
            return self._json(200, max(self.numbers, default=0) + 1)
        if path == "/api/documents/":
            return self._documents(query)
        return self._json(404, {"detail": "not found"})

    def _documents(self, query: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        low = int(query.get("archive_serial_number__gte", "0"))
        high = int(query.get("archive_serial_number__lte", "4294967295"))
        after = int(query.get("archive_serial_number__gt", "-1"))
        rows = sorted(n for n in self.numbers if low <= n <= high and n > after)
        if query.get("ordering", "").startswith("-"):
            rows.reverse()
        size = min(int(query.get("page_size", "25")), PAGE_CAP)
        wants_id = "id" in query.get("fields", "")
        results = [{"id": n} if wants_id else {"archive_serial_number": n} for n in rows[:size]]
        more = len(rows) > size
        return self._json(
            200,
            {
                "count": len(rows),
                "next": "/api/documents/?page=2" if more else None,
                "previous": None,
                "results": results,
            },
        )
