<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0078 — Integration images reach the browser only through a hub proxy

- **Status:** Superseded by 0099
- **Date:** 2026-12-15
- **Deciders:** maintainer
- **Decision labels:** D69
- **Applies to:** `backend/app/images/` (`fetch.py`, `pinned.py`, `encode.py`, `errors.py`, the cache and the route that follow), `GET /api/v1/lookup/{app}/{id}/image`, the `image()` and `image_target()` methods of the integration plugins
- **Related:** 0046, 0074, 0033, 0068, 0069

## Decision

1. `GET /api/v1/lookup/{app}/{id}/image` serves pictures of integration items. What it sends is always bytes the hub produced itself: decoded, turned upright by the EXIF orientation, bounded to a long edge of 160 px (`thumb`) or 640 px (`detail`), and re-encoded as WebP, or PNG when the source has an alpha channel. No metadata is carried over.
2. A plugin names a picture only as a path below the integration's configured base address, or generates one (the Spoolman swatch). The path must be relative, without `..`, scheme, authority or fragment; it is joined to the sealed base address.
3. The hub contacts no other host than the configured base address. A redirect is followed only to the same scheme, host and port below the same base path, at most twice, and each hop is checked like the first request. The name is resolved once per fetch and every answer is judged (an IPv4-mapped IPv6 address by the IPv4 it carries); the connection goes to that validated address, with the original name kept for the `Host` header and the TLS server name, so a second DNS answer is never used. Loopback, link-local, unspecified and multicast targets are refused unless the configured base address is itself such an address. The client ignores proxy settings of the environment.
4. At most 5 MiB are read, as a stream that is abandoned at the cap; requests send `Accept-Encoding: identity`. The declared content type must be JPEG, PNG or WebP and the first bytes must match it; SVG and everything else is refused. The declared pixel size (cap 40 megapixels) is checked from the header before any decoding. Connect and read time out after 5 s, the whole fetch after 10 s.
5. The pictures are cached on disk, bounded by a budget and a time to live, keyed to the integration's base address and credential, and purged by an admin only.
6. The browser never receives an upstream address, path or token. Every failure has a fixed code and text; the reason a picture was refused stays internal (ADR 0068).

## Context

Search hits and the item page need a picture to tell similar items apart. The pictures sit behind each app's token on addresses the browser may not reach, and an image URL in a plugin answer is attacker-influenced text: fetching it from the hub is a request-forgery surface. ADR 0046 had listed an image proxy among the things never built; the need arose in P4.

## Rejected alternatives

- Hot-linking the upstream from the browser: leaks the address and needs the app's credentials in the browser.
- No pictures: similar items stay hard to tell apart.
- Passing the upstream bytes through unchanged: the hub would vouch for content it never looked at (SVG scripts, decompression bombs, metadata).
- Letting the HTTP client follow redirects and resolve the name itself: a redirect or a second DNS answer can leave the configured host.

## Consequences

- Every picture costs one decode and one encode on the hub; the cache and a bound on parallel fetches (ADR 0069) keep that small.
- An app whose picture is served from a different host than its configured address shows no picture; the plugin has to name a path below the base address.
- A self-hosted app on the same machine keeps working, because the loopback rule is "no more than the admin configured".

## Enforced by

- `backend/tests/unit/images/test_fetch.py` (path, redirect, address, pinned connection, environment proxy, size, type, magic, SVG, pixel cap, fixed texts), run against a real loopback server
- `backend/tests/unit/images/test_pinned.py`, `backend/tests/unit/images/test_encode.py`
- `backend/tests/unit/images/test_cache.py` (the cache: hashed names, base-key binding, budget, share, TTL, negative answer, single flight, parallel bound, gate slot and deadline, purge on a changed address or token) and `backend/tests/integration/api/test_lookup_image.py` (scope, headers, fixed texts, work bounds, one request per image)

## Revisit when

A plugin needs a picture that lives on a different host than its configured address, or an app serves pictures only as SVG.

## References

- Spec: `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 7
- Issue: #28
