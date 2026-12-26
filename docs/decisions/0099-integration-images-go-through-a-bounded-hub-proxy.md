<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0099 — Integration images reach the browser only through a hub proxy, with bounded decoding

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D69, D90
- **Applies to:** `backend/app/images/`, `backend/app/inbox/images.py`, `GET /api/v1/lookup/{app}/{id}/image`, `DELETE /api/v1/lookup/{app}/image-cache`, the `image()` and `image_target()` methods of the integration plugins
- **Supersedes:** 0078
- **Related:** 0033, 0046, 0068, 0069, 0074

## Decision

1. `GET /api/v1/lookup/{app}/{id}/image` sends only bytes the hub produced itself: decoded, turned upright by the EXIF orientation, bounded to a long edge of 160 px (`thumb`) or 640 px (`detail`), re-encoded as WebP, or PNG when the source has an alpha channel. No metadata is carried over.
2. A plugin names a picture only as a path below the integration's configured base address, or generates one (the Spoolman swatch). The path is relative, without `..`, scheme, authority or fragment, and is joined to the sealed base address.
3. The hub contacts no other host. A redirect is followed only to the same scheme, host and port below the same base path, at most twice, each hop checked like the first request. The name is resolved once per fetch, every answer is judged (an IPv4-mapped address by its IPv4), and the connection goes to that address with the original name for `Host` and TLS. Loopback, link-local, unspecified and multicast targets are refused unless the configured base address is itself such an address. Proxy settings of the environment are ignored.
4. At most 5 MiB are read, abandoned at the cap, with `Accept-Encoding: identity`. Only JPEG, PNG or WebP, declared type and first bytes agreeing; SVG and all else refused. Type and pixel size are read by the hub's own bounded reader, without Pillow, and checked before decoding (cap 40 megapixels, WebP 24, and 30,000 pixels a side); a file with a crowded header area, a marker outside the usual set, an arithmetic-coded, lossless or hierarchical JPEG or too many JPEG scans (100, fewer above 15 megapixels) is refused. Connect and read time out after 5 s, the fetch after 10 s.
5. D90 — pictures are decoded one at a time on their own executor. At most 64 pictures and 64 MiB wait; over that the answer is `429 rate_limit_exceeded` with `Retry-After`, or the cached copy when there is one. A request deadline ends the waiting, not the running decode's slot. A refused picture is remembered for ten minutes like a missing one, also when the refusal comes after every caller gave up; an upstream failure or "busy" never is.
6. Pictures are cached on disk, bounded by a budget and a time to live (eviction is automatic), keyed to base address and credential. The hub drops an integration's pictures itself when its address or token changes; a manual purge needs admin scope.
7. The answer is `Cache-Control: private, no-cache` with an `ETag`: the browser asks again every time and gets `304` when nothing changed. These requests take from a picture limit of their own, ten times the per-minute limit of the key, so a list of pictures never uses up the limit for printing and the rest of the API.
8. The browser never receives an upstream address, path or token. Every failure has a fixed code and text; why a picture was refused stays internal (0068).
9. Pillow gets every foreign picture rebuilt from whole parts without its metadata, and only after the same reader has read the rebuilt bytes again with the same type and size. An image the inbox takes follows the same rules, with its own caps (PNG or JPEG, 1 MiB, 8 megapixels), and only the rebuilt bytes, plus the EXIF orientation, are stored.

## Context

Hits and item pages need a picture to tell similar items apart. The pictures sit behind each app's token on addresses the browser may not reach, and a picture URL in an app's answer is attacker-influenced: fetching it is a request-forgery surface, and decoding it costs much memory. ADR 0046 had listed an image proxy among the things never built.

## Rejected alternatives

- Hot-linking from the browser: leaks the address and needs the app's credentials in the browser.
- No pictures: similar items stay hard to tell apart.
- Passing the upstream bytes through: the hub would vouch for content it never looked at (SVG scripts, decompression bombs, metadata).
- Letting the HTTP client follow redirects and resolve itself: a redirect or a second DNS answer can leave the configured host.
- Decoding in parallel: a few large pictures at once use several GiB.

## Consequences

- One key can make the hub ask an app for up to ten times as many new pictures a minute as before; the four fetches per app and the decode queue still bound the work.
- Every new picture costs one decode and one encode; a burst of uncached pictures is answered partly with "busy".
- An app whose picture is on another host than its configured address shows none.
- A self-hosted app on the same machine keeps working: loopback is no more than the admin configured.

## Enforced by

- `backend/tests/unit/images/test_fetch.py`, `test_pinned.py`, `test_headers.py`, `test_shape_bounds.py`, `test_metadata.py`, `test_encode.py`, `test_cache.py`, `test_decode_bounds.py`, `test_item_spellings.py`, `test_strip_rebuild.py`
- `backend/tests/unit/inbox/test_images.py`
- `backend/tests/integration/api/test_lookup_image.py`

## Revisit when

A plugin needs a picture on another host, an app serves pictures only as SVG, or "busy" answers show up in ordinary use.

## References

- Supersedes ADR 0078: the cache rule changes, decoding and the browser cache header are new, the rest is carried over.
- Issue #28; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 7
