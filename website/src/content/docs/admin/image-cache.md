---
title: Picture cache
description: Which pictures the hub keeps from your apps, how much space they take and how to clear them.
sidebar:
  label: Picture cache
---

Search results and item pages show a picture of the item when the app has one. The browser never talks to the app for it: the hub fetches the picture with the app's own address and token, turns it into a small picture of its own (WebP, or PNG when it has transparency; 160 px for lists, 640 px for the item page) and keeps that copy on disk. The copy is what the browser receives. The app's address and token never reach the browser.

## What is cached

- One small file per item, size and integration, below `LABELYARD_IMAGE_CACHE_DIR` (default `/data/image-cache`, inside the data volume). The item's ID is hashed in the file name.
- Spoolman pictures are drawn by the hub and are not cached.
- "This item has no picture" and "the hub refused this picture" (wrong type, too large, not a picture) are remembered for 10 minutes, so a long list does not ask the app again and again. A picture you change in the app is seen after that time at the latest.
- A copy younger than one hour is served as it is; an older one is checked with the app first (the app's `ETag` or `Last-Modified`, whichever it sends), and kept when the app says it did not change. If the app does not answer during that check, the copy you already have is shown. If the app cannot be reached at all (its name does not resolve, or no connection comes about), the hub does not ask it again for a minute; pictures it has no copy of fail at once in that minute. A picture that is slow or breaks off on the way does not start that pause on its own: only when three different pictures in a row fail that way, with no picture arriving in between, is the app treated as unreachable. An error answer about a single picture, and the hub's own work (shrinking a picture, writing the cache), never start it.

## Which pictures are accepted

- JPEG, PNG and WebP, up to 5 MiB.
- Up to 40 megapixels; a WebP up to 24 megapixels (6000 × 4000), because decoding it costs much more memory.
- Width and height each up to 30,000 pixels. A very long, narrow picture costs far more memory than its area suggests; phone panoramas are about 16,000 wide.
- A progressive JPEG with up to 100 scans, and above 15 megapixels fewer (37 at 40 megapixels). Usual encoders write about 10.
- A JPEG with Huffman coding, which is what cameras and editors write. Arithmetic-coded, lossless and hierarchical JPEG are refused.
- A file whose structure is crowded or unusual is refused before it is decoded: hundreds of extra segments or chunks, more than 16 compressed text or profile chunks in a PNG, markers a JPEG does not normally hold. Pictures from phones, cameras and image editors, with their EXIF, colour profile and XMP data, are far from these bounds.

A refused picture shows as a placeholder. Save it again with an image editor, as a smaller JPEG for example, and upload it to the app anew.

## In the browser

The browser may keep a picture, but it asks the hub before every use (`Cache-Control: private, no-cache`); while the picture is the same, the answer is a short `304`. So after signing out, the pictures are not shown from the browser's cache any more. For an API key, and for a browser signed in with one, pictures have a limit of their own: ten times the key's [per-minute limit](/admin/api-keys/#rate-limits), so 600 a minute by default. Showing a list takes nothing from the key's other requests or from printing. Above the picture limit the hub answers `429` `rate_limit_exceeded`, and the picture shows as a placeholder until the page is opened again.

When many large pictures have to be shrunk at once, the hub does one at a time and lets at most 64 (and 64 MiB of data) wait. Beyond that a picture it has no copy of is answered `429 rate_limit_exceeded` with `Retry-After`.

## Limits

Set them in the settings (or ask the API for `images.*`):

| Setting | Default | Meaning |
|---|---|---|
| `images.cache_budget_mib` | 200 | The most the cache may hold in total. The least recently used pictures go first. |
| `images.cache_share_percent` | 50 | The most one integration may hold of that budget (10 to 100). |
| `images.cache_ttl_days` | 7 | A picture nobody asked for in this time is removed. |

## Clearing it

Changing an integration's address or token clears its pictures on its own: pictures fetched with the old address or token are never shown again, and their space is reclaimed in the background. To clear one integration by hand, send `DELETE /api/v1/lookup/<app>/image-cache` with an admin key. The answer says how many files were removed; if some could not be, it is a `500` with the fixed code `image_cache_purge_failed` and the rest stay.

A token set through the environment (for example `LABELYARD_KEPT_TOKEN`) has no saved identity, so every restart of the hub starts a fresh picture cache for that integration: pictures fetched before the restart are not shown again and age out through the budget and the time limit above. A token saved in the web app keeps its cache across restarts.

## The directory must be writable

The cache directory must be writable by the user the hub runs as. In the container that is the data volume the examples already mount at `/data`. If the directory cannot be written, pictures are still shown, only not kept: every request then asks the app again, within the same limits (at most four parallel fetches per integration).
