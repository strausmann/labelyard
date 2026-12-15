---
title: Snipe-IT
description: Print asset and location labels from Snipe-IT.
---

The Snipe-IT plugin looks up assets and locations in your Snipe-IT and prints their labels, with a QR code that leads back to the item.

## Setup

1. In Snipe-IT, create a personal API token for a user that may read assets and locations.
2. In Labelyard, open **Settings > Integrations > Snipe-IT**, enter the Snipe-IT address and the token, and test the connection. Or set `LABELYARD_SNIPEIT_URL` and `LABELYARD_SNIPEIT_API_KEY`.
3. Optional: enter the **Public web address** of Snipe-IT, the address people open, so the item page shows an "Open in Snipe-IT" link and printed codes lead there. See [Public web address](/integrations/#public-web-address).

## Printing

Scan or type one of these on the lookup page:

- an asset tag, for example `AT-0042`,
- a numeric asset ID, for example `42`,
- a location with the `loc:` prefix: a numeric ID (`loc:17`) or a location code (`loc:SH-A01-D03`). The hub finds a code by name, ignoring case: the location is named like the code, or like the code followed by a dash (`-`, `–` or `—`) **with a space on both sides** and a title. For the code `SH`, the names `SH` and `SH - Shelf` match; `SH-A01 - D03` does not, because a dash without spaces belongs to a longer code. If two locations answer to the same code, the hub refuses the scan (HTTP 409, `app-lookup-ambiguous`) instead of picking one. The answer lists up to ten of them as `candidates` (`id` and `name`) and the number of matches as `total`; the scan page shows them. A code that matches more location names than the hub reads (at most 20 pages of the page size Snipe-IT allows: 2,000 names at the default of 100; for example a very short code) is refused with HTTP 422 `app-lookup-too-broad`; use a longer code. If your Snipe-IT limits the page size (`MAX_RESULTS`), the hub reads the code search in pages of that size; the limit stays 20 pages, so a smaller page size means fewer names. An answer that is cut short or has a row without a name is treated as a Snipe-IT failure, never as "no match",
- or a label link the hub printed earlier (`/asset/…`, `/loc/…`).

From a script, the same lookup in one step:

```bash
curl -X POST https://labelyard.example.com/api/v1/print \
  -H "X-Label-Hub-Key: lh_..." -H "Content-Type: application/json" \
  -d '{"content_type": "qr_two_lines", "lookup": {"app": "snipeit", "identifier": "42"}}'
```
