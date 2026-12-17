<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Kept integration

Read-only plugin (plus the label webhook, below) for [Kept](https://keptinventory.info), a home inventory (1.9.0 P4, #173,
ADR 0081). The hub sends only `GET` requests to Kept: it never marks a label printed, writes a
note or moves anything.

| File | What it holds |
|---|---|
| `plugin.py` | Lookup, search, details and the picture; the label of an item (`lookup`) |
| `codes.py` | The identifier forms: short code in any spelling, `/l/`, `/t/` and `/p/` links, ids |
| `lines.py` | The line rules of the three label kinds, `line_map(kind)` |

## The labels

All three kinds print on the QL 62 mm continuous roll, across, with the `compact` preset and the
`qr_three_lines` content type. The QR code is `<web address>/l/<short code>`, built from the
**web address** (ADR 0033); without one there is no code and a print is refused.

| Kind | Line 1 (large) | Line 2 (medium) | Line 3 (small) | Copies |
|---|---|---|---|---|
| Container | name | brand and model, a leading "Box " and a size such as "(14 × 18 × 10 cm)" dropped | `Kept 7KQ-4MZ` | 2 |
| Place | name | path of the place | `Kept 3PD-8RX` | 1 |
| Thing | name | the full place path, e.g. `UG › Büro` (two lines when the thing has no place) | `Kept 9AB-CDE` | 1 |

The place is left off a container label on purpose: boxes move, and the QR code opens the current
place in Kept. The cleaning rules are pure functions in `lines.py`; the webhook (P5a) calls the
same ones. An empty line collapses upward and `content_type_for(lines)` names the content type that draws what is left (three, two or one line); a path is joined with `join_path`. Without a web address a print is refused with 422 `web_address_required`. The defaults (style, direction, the Classic content type and preset, copies per kind) are the runtime
settings `integrations.kept.label.<kind>.*` and reach the web app as
`extra["label_defaults"]` of the lookup, together with the item's `kind` (`container`, `place` or `thing`); the client holds no copy.
The print dialog preselects them and shows where each line comes from; without a web address the lookup adds `extra["label_blocked"] = "web_address_required"` and the dialog explains it instead of failing a print.

## Rate limit

A Labelyard API key allows **60 requests per minute** by default (`rate_limit_per_minute`, 1 to
10,000; above it the hub answers `429` with `Retry-After`). One print call is one request, so a
bulk run of Kept labels, one call per label or per batch, paces itself under that limit or the key
gets a higher one. The hub does not change the print path for Kept.

## Receiving labels (P5a, #489)

`POST /api/v1/webhook/kept/label` takes the labels Kept sends on Print (ADR 0085 to 0087 and 0090). The
route (`app/api/routes/kept_label.py`) is public and authenticated by its signature alone
(`signature.py`: `Kept-Signature`, HMAC-SHA256 over the raw body, five-minute window); the secret
lives in `webhook_secret.py` (sealed, rotation keeps the previous one for 60 minutes). A delivery
is accepted once (`once.py`, the delivery id bound to location, kind and target, plus the signed
message) and decided by the Kept rule source; the executor prints or parks with the delivery's
copies (at most 10).

- The lines come from `lines.py` (shared with the lookup through `label.py`); the QR is
  `<web address>/l/<code>`, built by the server from the web address. The
  payload's `label_url` is never read. The QR holds the address from 12 mm tape, QL rolls and
  cells up and the bare short code on 9 and 6 mm tape (ADR 0090); a web address is needed only
  where the variant that prints carries it: the webhook reads the loaded tape before it reserves
  and answers 422 `web_address_required` (a tape it cannot read leaves the decision to the
  deferred job, which fails with the same code), a sheet without QR prints text, and a parked line
  keeps no code.
- Kept's **Header name** is ignored and must stay empty.
- Kept's **Try again** is a new print: Kept reuses an `Idempotency-Key` (and so the delivery id) only when it got no answer at all, so after any answer a retry is a new delivery and prints the label again from the start. A repeat is recognised only with the same `Idempotency-Key` through Kept's print API. The `kept_delivery_incomplete` answer therefore tells the person to check the printer and set the copies to what is missing.
- At most `ADMISSION` (1) delivery works at a time (`kept_execute.admission`, taken after the signature check and before the first database access, because the first query checks a pooled connection out and the request keeps it). A burst of 30 all writing at once starved one SQLite writer past its 5 s busy timeout (`database is locked`, a 500); fewer at a time also shortened the slowest answer (SQLite takes one writer at a time anyway). A delivery waits at most `ADMISSION_WAIT_S` (1.5 s) for a place, holding no connection and no lock while it waits, then answers `429 rate_limit_exceeded` with `Retry-After: 2`, call-log reason `admission_busy`, and stores nothing and takes no cap token.
- A failed Kept sheet job cannot be retried from the Jobs page; the person prints again from Kept.
- The path must bypass SSO behind a proxy; the endpoint is public until the 1.9.0 release audit.

User documentation: `website/src/content/docs/integrations/kept.md` (and `de/`), section "Receive
labels from Kept"; the route in `webhooks.md`.
