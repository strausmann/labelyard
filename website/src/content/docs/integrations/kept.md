---
title: Kept
description: Connect Labelyard to the Kept home inventory to find its boxes, places and things, and to print their labels, read-only.
---

[Kept](https://keptinventory.info) is a self-hosted home inventory. Labelyard connects to it as an integration: it reads Kept to find a box, a place or a thing and to show what tells it apart, and it prints the label. Labelyard only reads Kept. It never writes to it: no label is marked as printed, no note is added, nothing is moved.

## Connect Kept

1. In Kept, create a personal token with the scope **read**.
2. In Labelyard, open **Settings > Integrations > Kept**, enter the Kept address as you open it in the browser (for example `https://kept.example.invalid`) and the token, and test the connection. Or set `LABELYARD_KEPT_URL` and `LABELYARD_KEPT_TOKEN`.
3. Optional: enter the **Public web address** of Kept, the address people open and scan. The QR code of a Kept label is `<public web address>/l/<code>`, so a phone that scans it opens the item in Kept. See [Public web address](/integrations/#public-web-address).

The token belongs to the address it was saved with: when you change the address, enter the token again. It is never shown, logged or put in an error.

## What is a Kept item

Kept gives every thing and place a permanent short ID of six characters, printed in two groups of three (`7KQ-4MZ`). Labelyard knows three kinds:

| Kind | What it is |
|---|---|
| **Place** | A room, a shelf, a drawer. |
| **Container** | A thing that holds things, such as a box. |
| **Thing** | Everything else. |

To find an item, type or scan any of these:

- the short ID, in any case and with or without the hyphen (`7KQ-4MZ`, `7kq4mz`);
- a label link, `/l/<code>` on any host (the host does not matter);
- the address of a thing (`/t/<id>`) or of a place (`/p/<id>`) in Kept.

Items are also found by name, brand, serial number, place or alias; Kept does the matching, and every word must match. Places come first, then things.

## What a lookup shows

A lookup and the item page show the name, the short ID, where the item is (its place path), and for a thing its brand, model, tags and state. A container also shows how many things it holds. A place shows how many things and places it holds. The item's picture is shown when Kept has one and it is stored under Kept's own address; a picture on another host (an object store) is not shown.

A search result row shows the kind, name, place path, tags and state. The brand and model are on the item page.

Kept shows who owns or has borrowed a thing. Labelyard does not read that: no person's name reaches the hub.

From a script, `GET /api/v1/lookup/kept/{id}` resolves an item and `GET /api/v1/lookup/kept?q=…` lists or searches. See the [API reference](/developers/api/).

## Printing from Kept through the API

Kept can also call Labelyard's API and print its labels there; this is the other way round and needs no plugin.

1. In Labelyard, create an API key with `print` scope for Kept. Limit it to the printers Kept should use (see [API keys](/admin/api-keys/)).
2. In Kept, enter the hub's address and that key. Kept's own documentation shows where.

If both run in the same Docker stack, Kept can reach the hub at `http://labelyard:8000` without going through the reverse proxy; the key is all it needs. The key needs `print` scope; with `read` the print calls are refused. A job from Kept appears on the **Jobs** page like any other, with its source.

## What to check

- The connection test says **Access denied** when the token is wrong or lacks the scope `read`, and **Not reachable** when Kept does not answer.
- Kept limits a token to 120 reads per minute. A long list or a big search uses several reads.
