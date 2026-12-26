# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The address key of a Paperless connection (1.9.0 P4, #151, ADR 0083, review finding 3).

"One address, one connection" compares addresses by what they name, not by how they are
written: scheme, host case, a trailing dot, the text form of an IPv6 address, an IDNA host,
default ports, percent-encoding and dot segments do not make a second Paperless. What cannot be
told from the text (another DNS name, an IP of the same host) stays undetectable, and the tests
below pin that limit too. Every host is invented.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from app.asn import connections
from app.asn.connections import address_key, location

BASE = "https://paperless-b.example.invalid"


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("http://p.example.invalid", "https://p.example.invalid"),  # the scheme
        ("https://p.example.invalid", "https://p.example.invalid:443"),  # a default port
        ("http://p.example.invalid", "http://p.example.invalid:80"),
        ("https://[::1]:443", "http://[::1]"),  # each scheme has its own default port
        ("https://P.Example.INVALID", "https://p.example.invalid"),  # the case of the host
        ("https://p.example.invalid.", "https://p.example.invalid"),  # a trailing dot
        ("https://[::1]", "https://[0:0:0:0:0:0:0:1]"),  # the text form of an IPv6 address
        ("https://[2001:DB8::1]:8443", "https://[2001:0db8:0:0:0:0:0:1]:8443"),
        ("https://bücher.example.invalid", "https://xn--bcher-kva.example.invalid"),  # IDNA
        ("https://BÜCHER.example.invalid", "https://xn--bcher-kva.example.invalid"),
        (f"{BASE}/%64oc", f"{BASE}/doc"),  # a percent-encoded unreserved character
        (f"{BASE}/%7Euser", f"{BASE}/~user"),
        (f"{BASE}/x/../doc", f"{BASE}/doc"),  # dot segments
        (f"{BASE}/./doc", f"{BASE}/doc"),
        (f"{BASE}/x/%2e%2e/doc", f"{BASE}/doc"),  # encoded dot segments
        (f"{BASE}/a%2fb", f"{BASE}/a%2Fb"),  # the case of a percent-escape
        (f"{BASE}/doc/", f"{BASE}/doc"),  # the trailing slash
        (f"{BASE}/doc/api", f"{BASE}/doc"),  # the API root
        (f"{BASE}/api", BASE),
        ("http://127.1", "http://127.0.0.1"),  # numeric spellings of one IPv4 address
        ("http://2130706433", "http://127.0.0.1"),
        ("http://0x7f.0.0.1", "http://127.0.0.1"),
        ("http://0x7f000001:8080", "http://127.0.0.1:8080"),
        ("https://[::ffff:127.0.0.1]", "https://127.0.0.1"),  # IPv4-mapped IPv6
        ("https://[::ffff:7f00:1]", "https://127.0.0.1"),
        ("https://[0:0:0:0:0:ffff:7f00:1]:8443", "https://127.0.0.1:8443"),
        (f"{BASE}/doc?x=1#y", f"{BASE}/doc"),  # query and fragment name nothing
    ],
)
def test_written_another_way_is_one_address(one: str, other: str) -> None:
    assert address_key(one) is not None
    assert address_key(one) == address_key(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (BASE, "https://paperless-c.example.invalid"),  # another host
        (BASE, f"{BASE}:8443"),  # another port
        ("http://p.example.invalid:8080", "https://p.example.invalid:8080/x"),  # another path
        (f"{BASE}/a", f"{BASE}/b"),
        (f"{BASE}/a%2Fb", f"{BASE}/a/b"),  # an escaped slash is not a path separator
        ("https://[::1]", "https://[::2]"),
        ("https://bücher.example.invalid", "https://bucher.example.invalid"),
        (BASE, "https://sub.paperless-b.example.invalid"),
        ("http://p.example.invalid:443", "https://p.example.invalid"),  # 443 is https' port only
        ("http://p.example.invalid:443", "http://p.example.invalid"),
        ("https://p.example.invalid:80", "https://p.example.invalid"),  # 80 is http's port only
        ("https://p.example.invalid:80", "http://p.example.invalid"),
        ("http://127.0.0.2", "http://127.0.0.1"),  # another IPv4 address
        ("http://127.2", "http://127.0.0.1"),
        ("https://[::ffff:127.0.0.2]", "https://127.0.0.1"),
        ("https://[::ffff:0:1]", "https://[::1]"),  # the mapped 0.0.0.1 is not ::1
        ("https://cafe.example.invalid", "https://0xcafe.example.invalid"),  # a name, not a number
        (f"{BASE}/%61pi", BASE),  # the client drops only a literal ``/api``
        (f"{BASE}/x/%61pi", f"{BASE}/x"),
        (f"{BASE}/api%2f", f"{BASE}/api"),
    ],
)
def test_another_place_is_another_address(one: str, other: str) -> None:
    assert address_key(one) != address_key(other)


def test_aliases_of_one_host_stay_undetectable() -> None:
    """Another DNS name or an IP of the same host cannot be told apart from the text."""
    assert address_key("https://paperless.example.invalid") != address_key("https://192.0.2.7")
    assert address_key("https://paperless.example.invalid") != address_key(
        "https://paperless-alias.example.invalid"
    )


@pytest.mark.parametrize(
    "broken", ["", "   ", "http://paperless:port", "http://[paperless", "https://h:99999", "::::"]
)
def test_an_address_that_cannot_be_parsed_has_no_key(broken: str) -> None:
    """An environment address bypasses the settings check: "no address", never an exception."""
    assert address_key(broken) is None


def test_the_token_binding_stays_strict() -> None:
    """Where a token may go is not the same question as which Paperless that is."""
    assert location("http://p.example.invalid") != location("https://p.example.invalid")
    assert location("https://p.example.invalid") != location("https://p.example.invalid:8443")
    assert location(f"{BASE}/a") != location(f"{BASE}/b")
    assert location("HTTPS://Paperless-B.example.invalid:443/") == location(BASE)


def test_one_helper_removes_credentials_from_an_address() -> None:
    """The detail of ``default`` uses the settings store's helper: no second copy of the rule."""
    from app import settings_store

    assert vars(connections)["strip_userinfo"] is settings_store.strip_userinfo
    assert settings_store.strip_userinfo("https://user:pw@h.example.invalid:8443/x") == (
        "https://h.example.invalid:8443/x"
    )


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/doc",
        "/doc/",
        "/doc/api",
        "/doc/api/",
        "/api",
        "/%61pi",
        "/x/%61pi",
        "/apiary",
        "/x/api/y",
    ],
)
def test_the_key_and_the_client_cut_the_api_root_alike(path: str) -> None:
    """The client drops a literal trailing ``/api`` (``base_url(strip_api=True)``). The key must cut
    the same text, not the text after decoding: two addresses are one Paperless only when the
    client would send their requests to the same place."""
    from app.integrations.urls import base_url

    url = f"{BASE}{path}"
    client_path = urlsplit(base_url(url, strip_api=True)).path
    key = address_key(url)
    assert key is not None
    assert key[2] == connections._unescape_unreserved(client_path)


def test_a_numeric_host_that_is_no_address_stays_a_name() -> None:
    key = address_key("https://decade.example.invalid")
    assert key is not None and key[0] == "decade.example.invalid"
    key = address_key("https://1e2.example.invalid")
    assert key is not None and key[0] == "1e2.example.invalid"
