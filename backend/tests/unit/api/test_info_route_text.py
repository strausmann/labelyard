# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``GET /api/v1/info`` says what it tells a stranger (1.9.0 P4, #151; review of Task 28b2, M8).

The route is public (the sign-in screen needs it). ``features.asn`` is true when a Paperless
connection has an address and a token and an enabled page printer exists: a little more than the
``integrations`` block says before the sign-in, accepted by the design and written in the route
text so that nobody finds it out by reading the code.
"""

from __future__ import annotations

from app.api.routes.info import router


def test_the_route_text_says_what_features_asn_tells_before_the_sign_in() -> None:
    (route,) = [r for r in router.routes if getattr(r, "path", "") == "/api/v1/info"]
    text = str(getattr(route, "description", ""))

    assert "features.asn" in text
    assert "before the sign-in" in text
    assert "Paperless connection" in text and "page printer" in text
    assert "never" in text and "probe" in text  # reachability is not part of it
