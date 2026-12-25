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

A Kept label is drawn from the item's **facts** (`KeptFacts`: kind, short code, name, place path, brand and
model, style, direction) by `app/services/kept_label/` with the content type `kept_label`; `lines.py` keeps the
rc.2 three-line rules for Classic (`classic_lines`) and for the plain fallback. `styles.py` holds the variant
table as plain data and `resolve_variant(style, direction, kind, medium)` is the one pure function every
reader uses (lookup, webhook, rule tester, print check): it never fails, it falls back inside the direction
(style, its neighbour, `kept`, `name_first`, `tower`, the plain label) and says why in `Variant.fallback_from`
and `Variant.direction_note`.

Six styles: `kept`, `name_first`, `headline`, `kind_bar`, `tower`, `classic`. Default on a fresh install: `kept`;
an installation that had Kept configured was migrated to `classic` (the rc.2 label, byte-identical on QL 62,
QL 102 and P-touch 12, 18, 24 mm; QL 29 and 9, 6, 3.5 mm tape draw the Kept style). Direction is the existing
`LabelOrientation` (`auto`, `across`, `along`); the Tower is stacked by nature: on a roll or tape that has a Tower
form, a stored `along` draws the Tower across and says `tower_is_stacked`. On the QL 62 roll a Kept label
prints across only, Classic included (the one difference to rc.2): a stored `along` draws the style's automatic
form and the variant's `direction_note` says `ql62_across_only` (`tower_is_stacked` for the Tower). The size follows the medium and is
never stored: a line stores only `{"kind": "kept_style", "style": ..., "orientation": ...}`.

The QR code is `<web address>/l/<short code>` (ADR 0033, ADR 0090); on 9 and 6 mm tape it holds the bare short
code and needs no web address. Without one a label that needs it is refused at print, check and preview
(`web_address_required`, 422); adding the item with `POST /api/v1/inbox/items` still answers 200 `parked`, and the
lookup reports `label_blocked`. The path form is the full place path without the location (`path.py`, cut at the
front); only Classic prints `In <last step>`. The printed code uses an ASCII hyphen in every font.

| Kind | Container | Place | Thing |
|---|---|---|---|
| Third line | brand and model (a leading "Box " and a trailing size dropped) | place path | place path |
| Copies | 2 | 1 | 1 |

The place is left off a container label on purpose: boxes move, and the QR code opens the current place in
Kept. Settings: `integrations.kept.label.<kind>.{style, orientation, copies}` plus
`.classic_content_type` and `.classic_layout_preset` (renamed from `.content_type` and `.layout_preset`, read by
Classic only); they reach the web app as `extra["label_defaults"]` of the lookup, together with the item's `kind`.
The print dialog preselects them; without a web address the lookup adds `extra["label_blocked"] =
"web_address_required"`. The layout of a line or a rule decision wins over the style in the facts on every print
path. Medium facts and print results: `docs/learnings/print-feasibility.md`, section "Kept labels".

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
