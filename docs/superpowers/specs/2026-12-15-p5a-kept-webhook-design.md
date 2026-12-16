<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 1.9.0 P5a: receive Kept label webhooks

- **Date:** 2026-12-15
- **Status:** design for maintainer review; mockups (section 14) gate the UI tasks, ADRs (section 16) gate the merges
- **Milestone:** [1.9.0](https://github.com/strausmann/labelyard/milestone/9), package **P5a**: the first part of #489 ("receive Kept label webhooks into the cart, route per kind to roll, tape or sheet printers"), pulled forward from P5 by the operator's decision of 2026-12-15 so that Kept to Labelyard to printer can be tested on a 1.9.0 release candidate soon.
- **Builds on:** [`2026-12-09-milestone-1.9.0-design.md`](2026-12-09-milestone-1.9.0-design.md) (D1, D2, D21), [`2026-12-13-p3-print-inbox-design.md`](2026-12-13-p3-print-inbox-design.md) (inbox, rule set, call log, scope `inbox`; merged), [`2026-12-15-p4-integration-layer-design.md`](2026-12-15-p4-integration-layer-design.md) (section 9, the Kept plugin and the three label kinds; in progress), ADR 0033 (server-computed QR payloads), 0049 and 0073 (sealed secrets), 0059 (Grocy label webhook), 0074 to 0076 (inbox, rules, scope chain).
- **Upstream contract:** keptinventory/kept PR #639, "print a label to a webhook", merged, shipped in Kept 1.14.13 (docs page `users/label-webhook`). Everything below that describes what Kept sends is taken from that PR and its docs page and nothing else; field and header names are quoted exactly.
- **Decision marking:** **"D#"** in sections 1 to 13 is a decision of the milestone design; **"B#"** is a builder's call of this document, collected in section 17. Register labels for the new ADRs are in section 16.

## 1. Intent

Kept 1.14.13 can send one label to an HTTP endpoint when someone presses **Print**. Labelyard is the receiver the Kept author had in mind: Kept sends what a label says (name, path, short code, QR address, copies); Labelyard decides where and how it is printed, using the one rule set it already has for every integration (D1). A shelf can go to a QL roll, a compartment to a P-touch tape, a box onto a label sheet, and the person who decides is the Labelyard user, through rules, not Kept and not a hard-wired policy.

P3 built the inbox and the rule set, and P4 builds the Kept plugin and the three label kinds. P5a adds the missing piece: a **public, signed receiver** that turns each Kept delivery into one or more print decisions, and the settings to switch it on. It is small on purpose: one route, one rule source, one settings tab. The rest of #489 (grouping by Kept's print job, the rule tester's rendered previews per job) waits for what Kept has not shipped yet (section 12).

## 2. Goals, non-goals, anti-goals

**Goals**

1. A Kept label delivery that passes the signature check is routed by the **Kept rule set** (D1, D21): print now on a roll, tape or sheet printer, park in the print inbox, or do not print. A newly set-up Kept webhook parks everything (D1 builder's call).
2. A person can set it up without reading code: the address to paste into Kept, the secret to paste into Kept, a switch, the default decision and the rules, all on the Kept settings page.
3. A delivery is **accepted at most once**, even if it is sent twice or captured and replayed (section 6.3).
4. A wrong, missing, stale or replayed signature never prints, parks or stores anything, and tells the caller nothing beyond `401`.
5. Kept's **Test webhook** button works as a real check of address and secret, and **never prints** (section 7).
6. Kept lines in the cart behave like every other line: sheet labels from several Kept deliveries fill one sheet from the cart, freshness and refresh work when the Kept connection of P4 is configured.
7. The operator can test the whole chain on a 1.9.0 release candidate (section 15).

**Non-goals**

- Writing anything back to Kept (D2). No "printed" mark, no note, no acknowledgement beyond the HTTP answer. Kept marks the label as printed itself when it gets a 2xx.
- Grouping deliveries by Kept's print job (`job`), the compartment reference and Kept's "Send as test" switch. These are not in Kept 1.14.13 (PR #639 says they "follow on #421"); section 12 says how the receiver stays compatible.
- A second authentication way (API key, URL token, `Authorization` header). The signature is the only credential.
- Receiving Kept events other than `label.print` (created, moved, updated). Kept sends none.
- A rendered preview per entry of a *job* in the rule tester. P5a adds a preview for one delivery (section 9.3); per-job previews need jobs.
- Calling Kept while a delivery is received. The receiver uses the payload alone (section 8.2).

**Anti-goals**

- A route that works without a valid signature, or whose answer tells an unauthenticated caller more than "refused".
- A secret, a signature, a delivery id, a request body, a name or a path in an application log line or an error message. The webhook call log (P3 section 9.3) stores only the projection it already defines.
- A Kept delivery printing on a printer no admin rule or default names.
- An update to 1.9.0 changing what an existing installation prints: the webhook is off until an admin switches it on.
- Any Labelyard function requiring Kept (milestone anti-goal). The receiver works without the P4 Kept connection (read token); the connection only adds refresh.

## 3. Constraints

- Public repository: English prose, invented hosts and ids only (`labelyard.example.invalid`, `kept.example.invalid`).
- The route lives under the webhook prefix the P3 call log already records (`/api/v1/webhook/`), so every call, refused ones included, gets a record.
- Kept sends **once** and does not retry (docs: "No retry"). It waits at most 10 seconds and shows only the status, never the body. So an error must be an honest status code, and the *reason* must be findable in Labelyard's call log, not in the answer.
- Kept limits itself to 30 prints per minute per location and refuses private addresses unless an instance admin allows them (docs: "Addresses on your own network").
- Migrations strictly in package order; this package adds none if the secret fits the settings store (section 11) and one if it does not.
- Tests: full suite only in CI; locally lint, types, the changed tests and counter-tests (milestone design section 6).

## 4. What exists, what Kept sends

### 4.1 Labelyard today (milestone branch, after P3)

| Piece | State | Where |
|---|---|---|
| Rule set, `RULE_SOURCES`, `evaluate`/`resolve` | built; only `grocy` is registered | `backend/app/inbox/rules.py`, `sources.py` |
| Writers of inbox lines | `add_label_line`, `add_image_line` | `backend/app/inbox/service.py` |
| Decision execution | built **inside** `grocy_execute.py` (`prepare`, `run`, `_park`, `_accept`), Grocy-named; the P3 spec's source-neutral `execute(...)` was not extracted | `backend/app/inbox/grocy_execute.py` |
| Idempotency records | `inbox_idempotency` keyed by `<caller>:<key>`, outcomes `parked`, `merged`, `printed`, 7 days | `backend/app/inbox/idempotency.py` |
| Webhook call log | middleware on `/api/v1/webhook/`, allow-list projection of the declared schema, `authenticated` rows have their own cap (2000), unauthenticated rows 500, per-source recording budget (30 per minute, IPv6 grouped by /64, 300 global) | `backend/app/api/webhook_call_log.py` |
| Fixed-text logging | `app/inbox/safe_log.py` logs type names only | |
| Scope chain | `inbox` below `read` (ADR 0076) | |
| Grocy label route | authenticates with a print-scope key, builds the label from the payload alone | `backend/app/api/routes/grocy_label.py` |

There is **no** HMAC verification of an incoming webhook anywhere yet (the legacy webhooks compare a shared `X-API-Key`).

### 4.2 What Kept sends (PR #639, shipped in Kept 1.14.13)

One `POST` per label, JSON, `Content-Type: application/json`. Headers: `Kept-Event: label.print`, `Kept-Delivery`, and, when a secret is set, `Kept-Signature: t=<unix seconds>,v1=<HMAC-SHA256 of "<t>.<body>">`. If a header name is saved, the secret is **also** sent in that header; with no secret, neither is sent. `Kept-Delivery` is "the same for a request sent with the same `Idempotency-Key` and fresh for every other send". The test sample from **Test webhook** carries `"test": true` and `Kept-Test: true`; a real print has `"test": false` and no such header. Kept times out after 10 seconds, does not follow redirects, never retries, never shows the receiver's answer body, and shows the status.

Body fields (names exactly as in the docs): `event` (always `label.print`), `kind` (`thing`, `container`, `place`), `id`, `short_code`, `label_url`, `url`, `own_codes`, `name`, `path` (array: the location's name first, then the places and containers above it), `location` (`id`, `name`), `copies` (1 to 99), `params` (string to string, up to 20 pairs, may be `{}`), `sent_at` (ISO 8601 UTC), `test`; for things and containers also `quantity` and `details` (`type`, `brand`, `model`, `serial`, `lifecycle`, `condition`, `container`, `tags`, `purchase`; containers also `contents`); for places `details` is `place_kind`, `children`, `things`.

Never sent: notes, prices, receipts, files, photos.

**There is no per-event id and no `job`.** The deduplication key Kept offers is the `Kept-Delivery` header. (The issue text mentions `job: {id, index, total}` and a compartment reference; PR #639 states these are not part of the first step.)

## 5. Approaches considered

| | Approach | Verdict |
|---|---|---|
| **A** | **A dedicated receiver route with its own signature authentication**, a Kept rule source, and the existing execute path made source-neutral. | **Chosen.** Matches D2 and D1; no new credential type for the rest of the hub; Kept's own signing is the only auth Kept can do without a header name trick. |
| B | Reuse the Grocy-style route: a print-scope **API key** in Kept's configurable header (`Authorization: Bearer ...`). | Rejected: puts a hub key in a third system, in clear text on `http://`, and gives every holder of that key all print routes. The signature needs no hub key. |
| C | Let Kept call the generic `POST /api/v1/inbox/items` with an `inbox` key. | Rejected: Kept cannot shape the body (it sends its own JSON), cannot send an `Idempotency-Key` we can use, and the rule set would be bypassed. |
| D | A small relay (n8n, a script) translating Kept's body to the inbox API. | Rejected: more to run and configure, and it still needs the same authentication. |

## 6. The endpoint

### 6.1 Route and answers

`POST /api/v1/webhook/kept/label` (milestone decision D2; the issue's `/webhooks/` plural is not used, so it sits beside `/webhook/grocy/label`).

Order of checks; nothing is written before step 5 except the call log row (budgeted, P3):

1. **Switch.** `webhooks.kept_label.enabled` is off: `503 kept_label_disabled`.
2. **Media type.** Not `application/json`: `415 json_required`.
3. **Bounded read.** Body at most **64 KiB** (B1): more is `413 body_too_large`. The raw bytes are kept as read.
4. **Signature** (section 6.2): any failure is the same `401 invalid_signature`.
5. **Authenticated.** The route calls `publish_auth(request, "kept-webhook", None)`, so the call log counts the call as authenticated (own row cap, 32 KiB payload cap).
6. **Delivery id.** `Kept-Delivery` missing or not 1 to 128 printable ASCII characters: `400 delivery_id_invalid`.
7. **Once only** (section 6.3): a repeat answers `200`, `outcome: duplicate`, with the first result's ids.
8. **Parse and validate** the JSON against `KeptLabelPayload` (section 8.1): unknown extra fields are ignored; wrong shape, `event` other than `label.print`, unknown `kind`: `422 kept_label_invalid`. `copies` above 10: `422 kept_copies_too_many` (B2). A `short_code` that does not fold to six characters: `422 kept_label_invalid`. The payload's `label_url` is **not read** (section 8.3).
9. **Test deliveries** (`test: true`): section 7.
10. **Rule set.** `extract_properties`, `evaluate`, `resolve` (P3), then the P3 `prepare` checks for every print-now decision before anything is stored: unknown or disabled printer `503 kept_label_printer_unavailable`; page printer without a valid sheet type `503 kept_label_sheet_type_unavailable`.
11. **Execute** (section 6.4) and remember the delivery (section 6.3).

Success: `202 {"outcome": "printed" | "parked" | "mixed" | "skipped", "item_ids": [...], "job_ids": [...]}`. Test: `200 {"outcome": "test"}`. The hub answers within 5 seconds (Kept waits 10): the receiver makes no call to Kept or any other service, and print jobs run after the answer, as on the Grocy route.

| Status | Code | Meaning |
|---|---|---|
| 202 | | accepted: printed, parked, mixed or skipped |
| 200 | `outcome: duplicate` | a repeat of an accepted delivery (same delivery id, or the same signed message); the first result's ids; nothing is done again |
| 200 | `outcome: test` | a valid test delivery; nothing printed or parked |
| 400 | `delivery_id_invalid` | |
| 401 | `invalid_signature` | one text for every cause |
| 409 | `kept_delivery_incomplete` | a resumed delivery found a unit left reserved by a crash and could claim nothing, **or** a run failed after one of its units took effect (a copy accepted, the park unit committed, a finalise that raised): a label of this print may be missing; the label may in fact have printed (a timeout), so check the printer first. Kept's **Try again** after any answer is a **new** print (a new `Idempotency-Key`, so a new delivery id): it prints the label again from the start, so the person sets the copies to what is missing or cancels. Only a repeat with the same `Idempotency-Key` (Kept's print API, or the web app's retry when Kept got no answer at all) reaches the same delivery. The call log records the ids of the units that ran |
| 409 | `kept_rules_changed` | an open delivery that already did part of its work meets changed rules; print the label again from Kept |
| 409 | `inbox_full` | a decision parks and the inbox is full; the whole delivery is refused |
| 413 | `body_too_large` | |
| 415 | `json_required` | |
| 422 | `kept_label_invalid`, `kept_copies_too_many` | |
| 422 | `web_address_required` | a print now on a roll or tape printer with a QR layout while no Kept web address is set (section 8.3) |
| 429 | `rate_limit_exceeded` | more than 120 accepted deliveries per minute for the hub (B3), **or** no place among the deliveries worked on at once (one) within 1.5 s (`ADMISSION`, `ADMISSION_WAIT_S`: SQLite takes one writer at a time and a burst of 30 starved one past its busy timeout). `Retry-After` in both; the second stores nothing and takes no cap token; call-log reason `admission_busy`. A late answer would show Kept an error for a label that printed, and a new Print would print it twice |
| 500 | `kept_label_failed` | a storage error before any unit took effect (also in the duplicate lookup); nothing printed or parked; Kept may retry |
| 503 | `kept_label_disabled`, `kept_label_printer_unavailable`, `kept_label_sheet_type_unavailable` | |

Texts are fixed per code (ADR 0068); no answer repeats the body, a header, the secret or a printer name. Content errors answer with an **error status**, not `202`-with-failed-job as the Grocy route does: Grocy shows its URL to its user on an error, Kept shows only the status next to "The printer didn't take the label", which is exactly what a person needs to see.

**Reasons are in the call log.** Because Kept shows the status only, the call log record carries a finer `reason` for every refusal (`secret_not_set`, `signature_missing`, `signature_malformed`, `signature_mismatch`, `timestamp_stale`, `delivery_id_invalid`, `payload_invalid`, ...). The answer stays `401 invalid_signature`; the admin sees the cause in Settings, Webhook log.

### 6.2 Authentication: the signature, alone

Kept's one secret signs every request when a secret is set (`Kept-Signature`). Labelyard accepts a delivery only if:

1. A secret is configured (`webhooks.kept_label.secret`); otherwise `401` with reason `secret_not_set`.
2. `Kept-Signature` is present, at most **512 bytes**, and of the exact form `t=<digits>,v1=<64 lowercase hex>` with exactly one `t` (canonical decimal, no sign and no leading zeros) and one to **three** `v1` values (each tried); further parameters of the form `name=value` are ignored for forward compatibility, at most 8 parameters in all; a fourth `v1`, a repeated `t`, a malformed parameter or more than 8 parameters is `signature_malformed`. The header text is **never used as a key** (spec 6.3), so what the parser ignores cannot be varied to mint new keys.
3. `|now - t| <= 300` seconds (B4). The same window Kept's docs suggest. Both too old and too far in the future fail.
4. `HMAC-SHA256(secret, b"<t>." + raw_body)` equals a `v1` value, compared with `hmac.compare_digest` on bytes. The HMAC is computed over the **raw request bytes as received**, before any parsing; a re-serialised body never verifies.
5. The **previous** secret is tried as well while its grace period lasts (section 6.5). An empty secret counts as none.

Reasons are decided in this order: `secret_not_set`, `signature_missing`, `signature_malformed`, `signature_mismatch`, `timestamp_stale`; freshness is judged only for an authentic message, so a forged header with an old `t` reads as `signature_mismatch`.

No other header is consulted. If an operator has saved a header name in Kept, that header (with the secret in it) is ignored by Labelyard. The setup text tells the operator to leave **Header name** empty: with a signature only, **the secret never travels**, which makes an `http://` address on a trusted LAN much less risky than Kept's header mode would.

Unauthenticated callers can only cause a bounded read and one HMAC, and one call log row subject to the P3 budget (30 recorded per source and minute, IPv6 grouped by /64, 300 global).

### 6.3 Accepted once

`Kept-Delivery` is not covered by the signature, so on its own it cannot protect against replay: an attacker who captured a signed request could resend it with a **fresh** `Kept-Delivery` within the five-minute window. And Kept regenerates `sent_at` on every send, so a genuine repeat of one print (the print API replayed with the same `Idempotency-Key`, or Kept's concurrent repeat) carries the **same delivery id with another body**. Two lookup keys are therefore remembered, and **both are only aliases of one canonical delivery** (in `inbox_idempotency`, which holds `scope_key`, `request_hash`, `outcome`, `item_id`, `job_ids`, `settled_at`):

| Key | Scope key | Catches |
|---|---|---|
| Kept's delivery id, **bound to the print target** | `kept-webhook:<SHA-256 of the delivery id, a newline and the binding>`, `binding = sha256("<location id>|<kind>|<target id>")` computed from the parsed payload (copies are not part of it: Kept's default can change between two sends) | Kept's own repeat (a new signed message carrying the same id and the same location, kind and target id, whatever else changed: name, path, codes, `sent_at`); the rest of the body is not compared. The id is unsigned, so an id seen on the network cannot make a captured signed message of **another** target look like a repeat |
| The signed message | `kept-webhook-sig:<SHA-256 of the verified "<t>." and the raw body>` (the exact bytes the HMAC covers, never the header text) | a captured message resent with any other `Kept-Delivery`, with extra `v1` values, reordered or extra parameters |

Each alias row stores in `request_hash` the **canonical digest** `D0` of the delivery it belongs to: the signed-message digest of the first request that created the delivery. The delivery's state lives in one **state row** `kept-webhook-state:<D0>` and **every unit row is scoped to `D0`**, never to the delivery id (the id is unsigned and a replay can carry any id). A request is resolved to `D0` through either alias (the signed-message alias wins when both exist and differ, because it is authenticated); a request that matches an existing delivery **resumes that delivery**, whatever `Kept-Delivery` it carries, and records its own **signed-message alias** against `D0` before answering, on every path including the duplicate answer (otherwise a captured copy of a genuine repeat `(A, S1)`, resent as `(B, S1)`, would match nothing and print again). The **delivery-id alias is recorded only when the request resolved by that id or when the delivery is created**: an id that arrives with already-known signed bytes (`(B, S0)`) is attacker-chosen and unsigned, and aliasing it could make Kept's genuine later delivery with that id look like a duplicate and be dropped. Both rules run under the id, digest and `D0` locks inside `write_transaction`. **Order for a request that meets an existing delivery:** under the id and digest locks and **before the cap and `prepare`**, resolve `D0`; take the `D0` lock; record the signed-message alias; evaluate the precedence below. A final delivery is answered as a duplicate right there; only fresh deliveries and open deliveries that actually resume go on to the cap, `prepare` and the units. **Every answer for an existing delivery therefore follows the alias recording:** `200 duplicate`, `429`, the `503`/`403` of `prepare`, `409 kept_rules_changed` and `409 kept_delivery_incomplete` (both 409s record the alias), and the cap token is refunded whenever no unit was claimed. A fresh delivery that is refused (`429`, `503`) left no row, so there is nothing to alias. A resolved delivery that is final answers `200`, `outcome: duplicate`, the first result's ids, and changes nothing, **print-now decisions included** (Kept's docs ask receivers to drop a delivery they already took; this differs from the Grocy route, which only de-duplicates parked decisions). There is no `409`: a repeat with another body is a repeat.

**Reserve first** (B5). All rows are in `inbox_idempotency`. A unit is one effect that either happened or did not: the **park unit** (all lines of the delivery, one write transaction) and one **print unit** per decision and copy (`print:<decision>:<copy>`, one deferred job or one sheet cell); its row is `kept-webhook-unit:<D0>:<unit>`. The **state row stores the expected unit set** (the park unit when a decision parks, and the number of copies per print-now decision, computed once from the decisions of the run that created the delivery) **and the version of the Kept rule set** the delivery was decided with (in its `request_hash`, for example `v=<rules>;d=<fingerprint>;p=<0|1>;c=<copies per print-now decision, comma separated>`; `<decision>` in a unit name is the 0-based index among the **print-now decisions only**, the same order as `c`). **`d` is a fingerprint** (the first 16 hex characters of the SHA-256 of the resolved decisions in order: target, **effective printer** (a decision without a printer is resolved to the default printer before fingerprinting, so a default-printer change between tries counts as a difference), sheet type, layout and copies), because a payload field can change which rule matches without changing the rule-set version, and a partial delivery is resumed **only under that version**: if the rules changed since, a request that meets the open delivery under another version **or another decision fingerprint** answers **`409 kept_rules_changed`** (fixed text: the rules changed after part of this label was printed; print the label again from Kept) and the call log records the reason `rules_changed_partial`. A new **Print** in Kept, and Kept's **Try again** after an answer (a new `Idempotency-Key`), start a new delivery; a repeat that carries the same delivery id (Kept's print API with the same `Idempotency-Key`, the web app's retry after no answer) keeps getting `409` by design. **Precedence when a request meets an open delivery** (first match wins): (1) the delivery is **complete**: it is finalised and answers `200 duplicate`, whatever differs in version or fingerprint; (2) **no unit row exists**: nothing was done, so the stored expected set, version and fingerprint are rewritten and it resumes; (3) the version or the fingerprint differs: `409 kept_rules_changed`; (4) otherwise it resumes. An open delivery that is final-so-far but **not complete** (copies 1 and 2 done, copy 3 released after a pre-accept failure, copies 4 and 5 never claimed) is **not** a duplicate: under changed rules it answers `409 kept_rules_changed`, under the same rules it resumes. Under a lock on the delivery-id hash and a lock on the signature digest, **taken in sorted order before `prepare` and held until the delivery ends** (one process, ADR 0047), the receiver (1) resolves `D0`; when no alias exists it inserts the state row, the signed-message alias and the delivery-id alias **in one transaction**, so a racing replay loses all or none; when a delivery exists it inserts the aliases it lacks; (2) for each unit inserts its unit row **before** the effect (the unique key claims the unit, also on a resumed delivery); (3) runs the effect; (4) finalises the unit row with the ids; (5) when the delivery is **complete** (every expected unit has a final row) **and no unit row of `D0` is reserved-but-not-final**, finalises the state row and copies its ids to both aliases (a reserved unit left by a crash keeps the delivery open; the next run answers `409 kept_delivery_incomplete`, and the rows are purged with the rest). **A release never follows a finalisation:** `release_unit` and `release_failed` delete only a row that is still reserved and refuse once the state row is final. **The locks are load-bearing.** The unique keys protect each single insert, but a delivery's state row and its aliases are created and extended over several statements, and two requests of one delivery (two different valid signatures with the same id, a replay of Try-again bytes racing the genuine Try-again, a replay arriving while the original has not committed) must not interleave there. A third lock closes the last gap: two requests of one delivery can hold **disjoint** id and digest locks (a Try-again with a new id and signature, and a replay of the original bytes under another id) yet resolve to the **same `D0`**, so after resolving `D0` the request takes a **lock on `D0`**, always last (the id and digest locks first, sorted; the `D0` lock in its own namespace), and holds it for the whole execution. Every request takes the levels in the same order, so there is no cycle. The in-process locks serialise them, so **more than one worker process is not supported** (ADR 0086 records this). Only a lost *creation* race (two requests that both found no alias) rolls everything back and leaves the loser no row; a request that meets an existing open delivery keeps the alias it added.

- **Row state.** A row is *reserved* while its `job_ids` is `NULL` and *final* once it holds a list (possibly empty). `outcome` of a reserved row is the placeholder `parked`, always inside the check constraint; it becomes the mapped outcome at finalisation. A reserved state row means "resume", not "duplicate". A run after which **any** unit is still reserved-but-not-final, even when it claimed and ran other units, answers **`409 kept_delivery_incomplete`** (the delivery stays open) and the call log records `delivery_incomplete`; a resumed delivery answers `200 duplicate` only when it is complete; completeness is never inferred from the rows that happen to exist, because a released or never-claimed unit leaves no row.
- **Known failure** (an exception, not cancellation, raised **before** an effect was accepted): that unit's row is released. **No row of the delivery is released once any unit row exists**, whether the unit is final or reserved: the state row and every alias, including the signed-message alias of the failed request, stay, so a replay of the same signed bytes under any delivery id, and a repeat that carries the same delivery id with a new signed message (Kept's print API with the same `Idempotency-Key`, the web app's retry after no answer), both resume the same delivery and run **only the units that are not claimed**. The aliases are removed only when **no unit row exists at all** (nothing was accepted): then, under the `D0` lock, the state row and **every alias that points at `D0`**, whoever created it, are deleted, so no alias is left without a state row; a request re-resolves under the `D0` lock and treats an alias without a state row as none. A creator takes both its digest lock and its `D0` lock (the same digest, in separate lock namespaces, so it cannot deadlock on itself). An exception after `finalize_delivery` (publishing the inbox event, for instance) is logged and swallowed and **never** routed to release. A mixed delivery whose park unit succeeded and whose print unit was refused retries the print unit only; of five copies where copy 3 raised before its job was accepted, copies 1 and 2 are never printed again and the retry prints 3 to 5.
- **Never released after an effect.** Once a unit's accept call has returned, or the task was cancelled (`BaseException`, for instance Kept's 10-second timeout) at any point after the unit row exists, the unit row **stays reserved or final**: a retry skips it, so nothing prints twice. The cost is that such a unit's label may be lost; the call log shows the delivery without a result. A lost label is the lesser harm and is documented. A replay of captured bytes after a partial delivery can complete the delivery's missing units, once, and nothing beyond what the original delivery asked for.
- **Residuals, accepted:** an original that was refused before any unit (a fully released delivery leaves no row) and a captured copy of it replayed within the 300-second window print once, because nothing was ever accepted; a valid signed message that was withheld and later replayed with an unrelated delivery's id resumes or duplicates that unrelated delivery only through its own digest alias, never through the id. Also: distinct signed messages of one print are linked only by the unsigned delivery id, so a Try-again message that was withheld and later replayed under a fresh id can print once more (inherent to an unsigned id); and an observer of the network who can inject a request can suppress a repeat print of the **same target** within one delivery id's reach (a lost label, never a double print), but cannot drop a print of another target, because the id alias is bound to location, kind and target id.
- `peek_duplicate` is a read-only **fast path** used at step 7 of the route (before parse and cap): it answers a duplicate when the **digest** is already a known alias of a delivery whose state row is *final*; **the delivery id is irrelevant** (a signed message is the authenticated identity, and replays under many fresh ids then cost no write transaction and no cap token). Only an **unknown digest** (or an open delivery) goes on through validation and the locked path, which records the missing signed-message alias before it answers a duplicate; a request that claims no unit refunds its cap token. The **cap token is consumed once per run** (also across a lost creation race that repeats from the alias step) and refunded **in a `finally`**, also on an unexpected exception before any unit was claimed. `record_test` is idempotent: it writes nothing when a final row already exists.

Storage without a migration (the table's `outcome` has a check constraint of `parked`, `merged`, `printed`; the head is `20261213i4`): `outcome` is **mapped**: a delivery that only parked stores `parked` (`merged` when every line merged into an existing one), anything with a print-now decision, `skipped` and test deliveries store `printed`. The answer's outcome (`printed`, `parked`, `mixed`, `skipped`) is not stored: a repeat always answers `duplicate`. All ids a delivery produced (up to four parked lines and their jobs) are stored, tagged, in `job_ids` (`i:<line id>`, `j:<job id>`); `item_id` holds the first line. Every Kept row is written with `settled_at` set, because nothing settles them later; the existing purge therefore removes them after `inbox.idempotency_days` (7 days), far beyond the 300-second window, so the aliases outlive every timestamp that could still verify. Rows hold hashes and ids only, never the delivery id in clear and never in a log (P3 section 13.2).

### 6.4 Execution

One delivery yields one to four decisions (rule outcome, P3 section 7.1), each `print_now` or `inbox`. Each builds its **own** label (decisions may differ in content type) and prints or parks it **with the delivery's copies** (section 8.4): on a roll or tape printer `copies` N means N deferred jobs, on a sheet printer N cells, in an inbox line `copies` N. A failed Kept sheet job cannot be retried from the Jobs page (the retry is Grocycode-bound, `job-not-retryable`); the person prints again from Kept. A failed Kept tape job retries like any deferred job. The execute path of P3 lives in `grocy_execute.py` and is Grocy-specific; P5a's first task extracts a **source-neutral executor** (`app/inbox/execute.py`: prepare, park, accept, unpark, the same error codes parameterised by prefix) and makes Grocy and Kept two callers. The Grocy route's observable behaviour, answers and tests stay unchanged (B6; the unchanged Grocy test files are the counter-test).

The Kept route needs a principal for `check_printer_access` and the job's `origin`. There is no API key, so the route builds a fixed `AuthContext` named `kept-webhook`: scope `print`, no printer restriction, `source = "kept-webhook"`. What it can reach is exactly what the admin-written rules and the default name (ADR 0085).

### 6.5 Secret lifecycle

- Stored sealed in the settings store (ADR 0049, 0073): `webhooks.kept_label.secret`, **outside the `integrations.kept.` prefix** so it is not bound to the Kept URL (a secret under that prefix would be bound to `integrations.kept.url`, unusable without a Kept connection and invalidated when the address changes), write-only, never returned, logged or placed in an error.
- **The server never generates or returns it.** The UI generates a 64-character hex secret in the browser (`crypto.getRandomValues`), shows it once for copying into Kept, and sends it with `PUT /api/v1/integrations/kept/label-webhook/secret` (admin). The server accepts 32 to 256 printable ASCII characters without spaces (Kept's own field takes printable characters, at most 512) and answers with the fingerprint only (B7). This keeps the milestone anti-goal "no secret in a response" without an exception.
- **Rotation.** Saving a new secret moves the current one to `webhooks.kept_label.secret_previous` with `secret_previous_until = now + 60 minutes` (B8). While it lasts, both verify, so the operator can change Kept without a failed print in between. The settings page shows "previous secret valid until HH:MM" and **Remove previous now**. After the time, the previous secret is deleted by the cleanup task and also refused at once on read.
- **Fingerprint:** the first 8 hex characters of `SHA-256("labelyard-kept-webhook:" + secret)`, shown next to the switch so the operator can tell a rotation happened. Not a credential.
- **Enable** needs a secret: switching on without one is `422 secret_required`.
- Disabling the webhook keeps the secret; removing the secret disables it.
- The secret is bound to nothing else in Labelyard: it is not an API key and appears in no key list.

## 7. The "Test webhook" probe

Kept's **Test webhook** sends a real, signed `label.print` with invented data ("Cordless drill" in "Home"), `"test": true` and `Kept-Test: true`, up to six times a minute. Decision (B9):

- It goes through steps 1 to 8 like any delivery, so it is a **real check of address, switch, secret, clock and body shape**: a wrong secret gives `401` in Kept's dialog, a disabled webhook `503`.
- Then it **stops**: no rule evaluation with side effects, no line, no job, no idempotency row for the delivery id. It answers `200 {"outcome":"test"}`.
- The test is recognised by the body field `"test": true` (the signed field). `Kept-Test` is not trusted either way: a body that says `false` with the header present is a real delivery; a body that says `true` is a test whatever the headers say. (A test can never print; a real print can never be mistaken for one.)
- The signed-message key (section 6.3) is remembered, so a captured test cannot be replayed into noise either.
- The call log records it with outcome `test`, so the **rule tester's "From call log"** (P3 section 12.6) can use the sample as input: the operator sees what the rules would do with a drill, a box and a shelf without printing. The sample is one kind (thing); the tester also offers one **built-in sample per kind** (B10).

Rejected: printing the sample (Kept's docs warn this is what a naive receiver does), and answering `401` for tests so that nobody prints (it would make the probe useless as a check).

## 8. Mapping a delivery to inbox lines and prints

### 8.1 The payload schema

`KeptLabelPayload` (`app/schemas/kept_label.py`) declares the fields the receiver reads, with the bounds below. It is also the **declared schema** of the call log route entry (P3 B50), so the stored projection contains exactly these fields and nothing else; unknown fields are ignored on input and dropped, counted not named, in the log.

| Field | Bound |
|---|---|
| `event` | literal `label.print` |
| `kind` | `thing`, `container`, `place` |
| `short_code` | folded with P4's `fold_short_code` to six characters, else invalid |
| `name` | text 1 to 512 characters, controls removed (ADR 0070) |
| `path` | up to 20 strings of at most 200 characters |
| `location.name` | text, at most 200 |
| `copies` | integer 1 to 99; above 10 refused (section 6.1) |
| `params` | up to 20 string pairs, names `[A-Za-z0-9_.-]`, values at most 200 |
| `details.type`, `.brand`, `.model`, `.place_kind` | text or null, at most 200 |
| `details.tags` | up to 20 strings of at most 100 |
| `test` | boolean, default false |

Not declared, so never stored, never used: `id`, `url`, `own_codes`, `quantity`, `serial`, `lifecycle`, `condition`, `purchase`, `children`, `things`, `contents`, `sent_at`. (`sent_at` is untrusted text from the sender and is not used for the window; the signed `t` is.)

**A real test delivery, checked field by field (2026-12-15, operator's Kept; host replaced by an invented one).** Every field of the body below matches the names, types and nesting in this section and in the Kept docs; no mismatch was found. It is the fixture shape for the tests (`test: true`, `kind: thing`):

```json
{"event":"label.print","kind":"thing","id":"0190f3a2-5b7c-7d10-9e21-3c4d5e6f7a8b","short_code":"K7D2QX","label_url":"https://kept.example.invalid/l/K7D2QX","url":"https://kept.example.invalid/t/K7D2QX","own_codes":["G-03"],"name":"Cordless drill","path":["Home","Garage","Shelf 2"],"location":{"id":"0190f3a2-0000-7000-8000-000000000001","name":"Home"},"quantity":1,"copies":1,"details":{"type":"Power tool","brand":"ExampleBrand","model":"X200","serial":"SN-0000-EXAMPLE","lifecycle":"in_use","condition":"good","container":false,"tags":["tools"],"purchase":{"purchased_on":"2026-01-15"}},"params":{},"sent_at":"2026-11-26T12:00:00.000Z","test":true}
```

What the mapping does with the fields that are easy to misread:

- **`kind` versus `details.container`:** `kind` alone decides (`thing`, `container`, `place`); `details.container` is not read. A container arrives as `kind: "container"` with `details.container: true`, a thing as `kind: "thing"` with `false`; a disagreement is not an error, `kind` wins.
- **`own_codes`** (here `["G-03"]`): not declared, not stored, not printed or used by rules. The printed code is the short code.
- **`path`** (`["Home","Garage","Shelf 2"]`): the first element is the location's name and is dropped for the place line (B12); the rest is the place path of a thing label and line 2 of a place label.
- **`params`** (`{}` here): flattened to the `params` rule property as `name=value` joined with `; `; empty gives an empty text, so `is_not_set` matches and `contains` does not.
- **`sent_at`:** the sample carries a fixed past date (2026-11-26), which confirms it must never drive freshness; only the signed `t` does.

### 8.2 Label data from the payload alone

Like the Grocy label webhook, the receiver builds the label from the payload and calls nothing:

- **Lines and QR** come from the **same pure functions the merged P4 Kept plugin uses** (`app/integrations/kept/lines.py`): `container_lines(name, brand, model, code)`, `place_lines(name, path, code)` and `thing_lines(name, brand_model, place_path, code)` (each returns three lines, an empty one where the item has nothing), `line_map(kind)` and `LineMap.apply(lines)` (line 1 to `primary_id`, line 2 to `title`, line 3 to `secondary`, **empty lines collapsed upward**), `content_type_for(lines)`, `join_path` with `PATH_SEPARATOR` and `PATH_MAX`, and the per-kind label defaults of the settings `integrations.kept.label.<kind>.{content_type,layout_preset,orientation,copies}` (container: two copies, QL 62 mm, `across`, `compact`, `qr_three_lines`). A new shared helper `label_defaults_for(store, kind, lines) -> LabelDefaults` and `fit_content_type(wanted, lines) -> str` are extracted from the plugin (which then calls them), so one rule serves the lookup, the print dialog and the webhook (B11).
- `name` is line 1 (`primary_id`, the large one). For a container line 2 is brand plus model with P4's cleaning (leading "Box " and trailing size dropped); for a place line 2 is the path; for a **thing line 2 is `In <the last step of its place path>`** (brand and model are not printed on a thing label). Line 3 is `Kept <code>` for every kind (3 + 3, ASCII hyphen). The place path is `path` without its first element (the location's name; B12), passed as a list of steps.
- **Fewer lines:** the content type is `fit_content_type(wanted, lines)`: the type that draws the lines the item has (`content_type_for`: three, two or one), and a wanted type that asks for fewer lines is kept. A container without brand and model, or a thing outside any place, therefore prints with `qr_two_lines`. The Kept rule source offers the four types of `KEPT_LABEL_CONTENT_TYPES` (B13).
- **Name in the inbox:** the snapshot is the `LineMap.apply` result, so the item's name is in `primary_id` and line 2 in `title`; the inbox reads it through `name_and_other("kept", title, primary_id)` (cart rows, sheet cell purposes, job titles). The webhook never sets `item_name` (it is excluded from every dump) and never uses `stored_display` (that is for display data a client sent).

### 8.3 The QR address

ADR 0033: printed QR payloads are computed by the server, and Kept is an app whose code **is** its web address (`WEB_ADDRESS_ONLY_APPS`). The code is `<integrations.kept.web_url>/l/<short_code>`, built by `stored_code_link("kept", <short code>, settings)` (the function the inbox uses for stored lines); **the payload's `label_url` is never read.** Without a web address:

- a **parked** line is stored **without a code whether or not an address is set**: the webhook strips `qr_payload` from the snapshot, and the code is built at print time from the address as it is then (`stored_code_link`), as for every stored Kept line, so a stale link cannot survive an address change;
- a **print-now on a roll or tape printer** with a QR content type answers `422 web_address_required` (the fixed text of a print of the item), as `printable_label(..., needs_qr=has_qr(content_type))` does;
- a **print-now on a page printer** is accepted and the sheet print applies the **same deferred check** as the sheet routes: the item carries the hint `ItemHint(source_app="kept")`, `resolve_items` refuses it with `web_address_required` only when the sheet it lands on draws a QR code (`allow_qr`), and a sheet type without QR prints the label as text; a refusal fails the deferred job with that code;
- the check runs in the executor's **prepare stage, before the delivery is reserved**, so a refused fresh delivery stores nothing, and the route maps the refusal through the same fixed `422 web_address_required` the lookup and print routes answer (no unmapped error, no 500);
- **Test webhook** is unaffected (it prints and parks nothing).

Rejected: using the payload's `label_url` as a fallback (`qr_payload_for` would drop it as not under the web address anyway, and a sender-chosen address must never reach a printed QR).

### 8.4 Fields of the inbox line

| Line field | Value |
|---|---|
| `kind` | `label` |
| `source_app` | `kept` |
| `item_ref` | the folded short code (six characters, upper case), not the Kept `id` |
| `refreshable` | true when the P4 Kept connection is configured (the plugin can look the code up), else false |
| `layout` | `{kind: content_type, ...}` from the decision, else the default's; preset `qr_three_lines` |
| `snapshot` | the label of section 8.2; never stores `serial`, `condition`, `lifecycle` or `purchase` |
| `copies` | the delivery's `copies`, 1 to 10 (B2) |
| `origin`, `origin_detail`, `origin_rule_id` | `webhook`, `kept`, the deciding rule |
| `intended_printer_id` | the decision's printer |
| `cut` | `printer_default` |

Identity (P3 section 6.2): the same box delivered twice (different delivery ids, same snapshot) **merges** into one line with the copies added, clamped to 10; a changed name is a separate line.

**Copies come from Kept** (B2, decided 2026-12-15): the person chose the number in Kept's print dialog a moment ago, so it wins. A rule's decision `copies` does not multiply or replace it for the Kept source; the rule editor hides the field for Kept and says "number of copies as chosen in Kept". The agreed "two copies per box" default (P4) applies to prints started in Labelyard, not to deliveries.

### 8.5 The Kept rule source

Registered in `RULE_SOURCES` next to `grocy` (P3 extension point; P3's own Kept examples, "created, moved, updated" events, do not exist in Kept and are replaced by this):

| Property | Type | Comes from | Notes |
|---|---|---|---|
| `kind` | enum `thing`, `container`, `place` | `kind` | |
| `type` | text | `details.type` | "Power tool", "Box"; missing for places |
| `place_kind` | text | `details.place_kind` | "shelf", ...; missing for things |
| `location` | text | `location.name` | one rule set can serve several Kept locations |
| `tags` | text | `details.tags`, joined with `, ` | use `contains` |
| `copies` | number | `copies` | 1 to 10; for rules such as "a single copy goes to the tape" |
| `params` | text | `params` as `name=value` joined with `; ` | use `contains`, e.g. `printer=garage` |

Everything else is not a property. A property missing from a payload never matches (P3 B35). **Offered layouts:** the four content types of section 8.2. **Presets:** none (B15): an unconfigured Kept webhook parks everything, and the setup text in section 15 gives three example rules.

### 8.6 Printer classes

Which of roll, tape and sheet a label goes to is **not a rule property** but a consequence of the printer a decision names, as in P3:

| Printer class | Decision | Path |
|---|---|---|
| Roll (QL) | `print_now` + a QL printer | tape path, `accept_deferred_job`; print options (orientation, layout preset) from the P4 per-kind label defaults, as the print dialog does for the same item |
| Tape (P-touch) | `print_now` + a PT printer | same path; options not applicable to tape are ignored as in the print dialog |
| Sheet | `print_now` + a page printer and a sheet type | the generalised `SheetLabels.accept`: lowest free cell of the fullest started sheet, else a new sheet |
| Any | `inbox` | a line; sheet labels from several deliveries (and Grocy or hub-UI lines) fill one sheet from the cart (P3 section 8.4) |

The issue's three example rules are expressible without code: `kind is place` and `place_kind is not shelf` to the P-touch, `kind is place` otherwise to the QL 62 mm roll, `kind is container` to a sheet printer's sheet type.

**Bursts.** Kept sends a large "print contents" action as many single deliveries in quick succession (30 per minute per location at most). `print_now` decisions are accepted as deferred jobs in arrival order into the normal queue; the receiver does not block on a printer. The cart is the fallback for everything the default parks. The hub-wide cap of 120 accepted deliveries per minute (B3) keeps a misbehaving sender from filling the queue; refused deliveries get `429` and are visible in Kept.

## 9. Settings, API and rule tester

### 9.1 Settings keys

All under `webhooks.kept_label.` in the settings store (ADR 0049): `enabled` (bool, default false), `secret` (secret, sealed), `secret_previous` (secret, sealed) and `secret_previous_until` (integer, epoch seconds; the store has no datetime kind). The three secret-bearing keys and the expiry are **managed**: the generic settings API refuses to write them and does not list them. The Kept default decision is the P3 `integration_print_defaults` row for `kept`; no row means the preset default (park). Inbound cap and skew window are constants, not settings (B3, B4). **If the settings store cannot hold the previous secret and its expiry in two keys**, the plan adds one small table `kept_webhook_secrets`; the spec prefers the settings store.

### 9.2 API (admin scope)

| Route | Effect |
|---|---|
| `GET /api/v1/integrations/kept/label-webhook` | `{enabled, url, secret_set, fingerprint, previous_valid_until, last_call}`; `url` is `<public_url>/api/v1/webhook/kept/label` |
| `PUT /api/v1/integrations/kept/label-webhook` | `{enabled}`; `422 secret_required` when enabling without a secret |
| `PUT /api/v1/integrations/kept/label-webhook/secret` | `{secret}`; rotation as in section 6.5; answers `{fingerprint, previous_valid_until}` |
| `DELETE /api/v1/integrations/kept/label-webhook/secret` | removes the secret and disables the webhook |
| `DELETE /api/v1/integrations/kept/label-webhook/secret/previous` | ends the grace period now |

These join the envelope-with-field-paths error handler and the route-auth guardrail test. The webhook route itself is registered in the guardrail as "public, authenticated by its own signature".

### 9.3 Rule tester

P3's tester takes a raw payload and runs it through `extract_properties`; with the Kept source registered it works for Kept bodies unchanged, including **From call log**. P5a adds two small things, both read-only: a **Kept sample** picker (thing, container, place; invented data) and, for a tested payload, the **label the winning decision would print**: the tester answers the label data of section 8.2 and the UI renders it with the existing preview route (`POST /api/v1/render/preview`) on the routed medium. Nothing is printed or parked (B16).

## 10. Security

| Threat | Defence |
|---|---|
| Anyone posts to the public route | Signature required; one `401` text for every cause; no DB write before authentication except the budgeted log row |
| Forged body or tampered field | HMAC over the raw bytes; any changed byte, added whitespace or re-serialisation fails |
| Timing attack on the signature | `hmac.compare_digest` on bytes; the HMAC is computed for every well-formed header, mismatch and stale are indistinguishable by answer |
| Replay of a captured request | Five-minute window **and** the signed-message key (6.3), which survives a changed `Kept-Delivery` |
| Replay of a test delivery | Same keys; a test never prints anyway |
| Secret at rest and in transit | Sealed (ADR 0017/0049/0073); never returned or logged; with a signature only, never on the wire; the UI generates it client-side and the server only stores it |
| Secret sprayed into other systems | Not an API key; unusable on any other route; worth: it can cause prints and parked lines allowed by the admin's rules, nothing else |
| Oversized or malformed bodies | 64 KiB cap while streaming, 415, strict schema with bounds, no regular expressions, no code in rules |
| Hostile text in `name` or `path` | Text nodes only in every UI surface (P3 13.3); cleaned on write (ADR 0070); QR address never taken from the payload when `web_url` is set, otherwise shape-checked |
| Information in errors and logs | Fixed texts; application logs name outcome and line ids only (`safe_log`, `log_value`); the call log stores the declared-field projection, never the signature or secret, admin only, 14 days |
| Flood | Hub-wide 120 per minute for accepted deliveries; P3 per-source recording budget with IPv6 /64 grouping; a refused call costs one HMAC at most |
| Header name set to `Authorization` in Kept | Ignored by the route; a refused call carrying it is recorded like any other unauthenticated call (the P3 I8 filter applies only to `POST /api/v1/inbox/items`). The setup text still says to leave **Header name** empty, because then the secret never travels (section 6.2) |
| Clock skew | A stale or future `t` is `timestamp_stale` in the call log; the setup text says both hosts need time sync |
| Webhook secret used to print where the admin never intended | Rules and the default name the printers; there is no key-level restriction because there is no key (ADR 0085); a decision is checked against enabled printers and sheet types |

Kept's own side: the operator must enable **Allow private addresses** in Kept (Admin, Sign-up) if Labelyard is on a LAN or tailnet. The setup text says so.

## 11. Data and migrations

- **No new table** if the settings store holds the secrets (section 9.1). The call log route registry gains one entry (`kept/label`, integration `kept`, schema `KeptLabelPayload`, no stored query parameters, no request headers are stored, as for every route). The stored projection drops `params` (an open map is not projected; the pairs are only counted), so the `params` rule property works on live deliveries but not from the call log or the tester's recorded input.
- `inbox_idempotency` is reused; the `scope_key` prefixes `kept-webhook:` and `kept-webhook-sig:` are new values, not columns.
- `RULE_SOURCES["kept"]` and the label-defaults hook are code. Existing installations have no Kept rule rows; the default is the preset (park), and the webhook is off. Nothing migrates and an update changes nothing a user prints.
- The Grocy executor extraction (6.4) is a refactor, no schema change.

## 12. What Kept has not shipped, and compatibility

Not in Kept 1.14.13 and therefore not built: `job: {id, index, total}`, the compartment reference, "Send as test" and the "printed" semantics of a group. The receiver ignores unknown fields, so a later Kept can add them without breaking deliveries. When Kept ships them, a follow-up adds the `job_total` and `compartment` properties, grouping of cart lines by job ("from Kept: shelf + 8 compartments") and a rendered tester preview per job entry.

**Coverage of #489's acceptance criteria in P5a:**

| Criterion of #489 | P5a |
|---|---|
| Print-now rule prints a single Kept label on the routed printer; add-to-cart rule parks it with name, short code, QR target and copies | yes |
| The choice belongs to the user's rules alone | yes |
| Shelf plus N compartments as one group of N+1 entries, split across printers | **moved to #543**: in P5a the labels route to different printers per kind and type; the group needs `job` (Kept) |
| Containers from Kept fill one sheet together from the cart | yes |
| Same `Kept-Delivery` twice adds one entry | yes (and also prints once) |
| Wrong or missing secret gets 401, nothing lands in the cart | yes |
| Rule tester renders a preview with the template each rule picked | per delivery in P5a (9.3); per job entry **moved to #543** |
| A test job prints nothing; the tester simulates | yes for Test webhook (section 7); "Send as test" jobs **moved to #543** |
| Tests for nested contents routed per kind; a burst accepted and queued in order | yes (section 13) |

Operator decision of 2026-12-15: **split**. #489 closes with P5a (receive, signature, rules, printer per label kind, Test webhook). The rows marked "moved" go to [#543](https://github.com/strausmann/labelyard/issues/543) in milestone 1.10.0, which depends on keptinventory/kept#421.

## 13. Tests and acceptance

TDD, each mutation path with happy, refusal and network-error cases, each regression test checked against the unfixed code (counter-tests in brackets). A test sender in `backend/tests` signs bodies exactly as Kept does.

**Authentication**
- valid signature accepted; one flipped body byte, an added space, a re-serialised body refused [counter: verify over the parsed JSON instead of raw bytes]
- missing, malformed (`t=` only, uppercase hex, wrong length, 5000 bytes), wrong secret, secret not set: all `401 invalid_signature`, identical bodies and headers, different call-log reasons
- `t` 301 s old and 301 s ahead refused, 299 s accepted [counter: widen the window]
- `hmac.compare_digest` is the only comparison (static guard) and the answer for "stale" equals "mismatch"
- previous secret verifies inside the grace period, refused after it, refused at once after **Remove previous now**; rotation changes the fingerprint
- header name `Authorization` sent by the caller is ignored, and a refused call carrying it is recorded with its reason
- disabled: `503` before any other check; enabling without a secret `422`

**Once only**
- same delivery id and body twice: one line or one job set, second answers `duplicate` with the first ids, for park and for print now [counter: dedupe parked only]
- same signed message with a fresh `Kept-Delivery`: refused as duplicate [counter: key on the delivery id alone]
- same delivery id, other body: `409`
- a `503` followed by a retry with the same delivery id after the printer is fixed: prints [counter: remember failures]
- crash between effect and record: both or neither (transaction test); racing identical deliveries produce one effect

**Test deliveries and logs**
- `test: true` with a valid signature: `200`, no line, no job, no idempotency row for the delivery id, one call-log row with outcome `test`; invalid signature `401`; `Kept-Test` header alone does not make a body a test, and a test body without the header is still a test
- canary strings in secret, signature and delivery id never appear in captured application logs, error answers or any stored call-log row; the name never appears in logs or answers and in a stored row only inside the declared projection (`name`, `path`), authenticated or refused row alike (leak test over all paths, including 413, 415, 422 and 503)
- authenticated Kept calls land in the authenticated call-log bucket, an unauthenticated flood does not evict them

**Mapping and routing**
- the label of a container, place and thing equals the P4 plugin's label for the same data (shared pure functions; a table test from the examples of #173, including the dropped location name)
- copies 1, 2, 10 accepted as sent; 11 and 99 `422`; merge of identical deliveries clamps at 10
- the QR is `<web_url>/l/<code>` from the web address whatever `label_url` says (a hostile `label_url` never reaches a label); without a web address: a parked line has no code, a QL/PT print with a QR layout is `422 web_address_required`, a sheet that draws a QR fails its job with `web_address_required` and a sheet without QR prints as text
- per-kind routing end to end with fake printers: thing to a QL roll, place to a PT tape, container to a sheet printer; mixed outcome (one parks, one prints); `skip`; no matching rule falls to the default (park)
- nested contents: a place, a container in it and a thing in the container, delivered as three single deliveries, route to three printers by `kind`
- three container deliveries parked, then one sheet run from the cart fills one sheet
- a burst of 30 deliveries (print now) is accepted, queued in arrival order and does not block the answer; the 121st in a minute is `429 Retry-After`; a full inbox is `409 inbox_full` and nothing of that delivery is stored
- extra unknown fields (including future `job` and compartment fields) are ignored and not stored
- the Grocy route's existing tests pass unchanged after the executor extraction

**Frontend and end to end**
- the Kept tab: not set up, enabled, rotated with a running grace period; the secret is generated in the browser, shown once, never read back; the copy buttons; keyboard open on 390 px keeps field and Save visible
- the rule editor hides `copies` for Kept; the tester's Kept samples and the preview of the winning decision; nothing printed
- e2e: signed delivery from the test sender, line in the cart on a second session, sheet preview from it

**Hardware** (operator, section 15): one label per kind on the real printers; results into `docs/learnings/print-feasibility.md` by the builder from the operator's report.

## 14. UI touch points and mockups

| Screen | New or reused |
|---|---|
| Kept settings, tab **Label webhook** (`/settings/integrations/kept/webhook`, a stable tab id; P2 pattern): switch, address with copy, secret state with **Generate and set secret** and **Rotate**, fingerprint, previous-secret countdown, the three setup reminders (leave Header name empty; allow private addresses in Kept; clocks), the default decision block, a read-only rules summary, the last five calls | **new**, composed from P3 08 (default block) and P3 09 (last calls) |
| Secret dialog: generate in the browser, show once with a copy button, "I have pasted it into Kept", confirm rotate with the grace period explained | **new** |
| Rule editor and tester with the Kept source: property list, copies field replaced by a note, sample picker, preview of the winning decision | variant of P3 06 and 07 |
| Cart and inbox lines from Kept: origin badge "Kept", the line, merge, expiry | reused unchanged |
| Webhook call log: Kept rows, reasons, outcome `test` | reused; two small additions: the outcome word `test` and the words for the new reasons (`signature_mismatch` and so on) |
| Rule list: a Kept group | reused unchanged (the example rows in P3 05 that name Kept events are placeholders and are not what Kept sends) |

**Mockups needed** before the UI tasks (D25), as `docs/designs/1.9.0/p5a-*.html` in the style of the existing ones:

1. **P5a-1** Kept settings tab, three states (not set up; enabled and healthy; secret rotated, previous valid).
2. **P5a-2** the secret dialog (generate, copy, confirm; the rotate variant), phone and desktop.
3. **P5a-3** rule editor and tester with Kept (copies note, sample picker, preview).

Backend tasks may start before the mockups are approved.

## 15. Operator recipe for the release candidate

Prerequisites: a Labelyard 1.9.0 release candidate that contains P5a (section 18), reachable from the Kept host; at least one printer set up; Kept 1.14.13 or later (the operator's instance runs 1.14.15). Admin in both apps.

1. **Labelyard, Settings, Integrations, Kept, Label webhook.** Copy the **address**. Press **Generate and set secret** and copy the secret; do not close the dialog yet. Switch the webhook **on**. Under **Otherwise** leave the default (park in the inbox) for the first run.
2. **Kept, Location settings, Label webhook, Set up a webhook.** Paste the address. Leave **Header name** empty. Paste the **Secret**. Save. If Labelyard runs on your LAN or tailnet and Kept refuses the address as private: **Kept Admin, Sign-up, Allow private addresses** (it affects every outbound address of that Kept, so read its warning).
3. Close the Labelyard dialog ("I have pasted it").
4. Kept: **Test webhook**. Expect the answer status `200`. In Labelyard, **Settings, Webhook log**: a row `kept/label`, outcome `test`, nothing in the cart, nothing printed. A `401` is the secret, the address or the clocks; the log's reason says which. A `503` is the switch.
5. Kept: **Print** a real container label, copies 1. Expect `202`, a line "Kept" in the **cart** (from any device), the label as the QL 62 mm card would print it.
6. Labelyard rules: add `Kept: kind is thing, print now on the QL roll printer` and see the next thing label print without the cart; add `kind is place, print now on the P-touch`; add `kind is container, print now on a sheet printer with its sheet type` (or leave containers in the cart and print them from the cart onto one sheet). Use the **tester** with the Kept samples first.
7. Press **Print** on a thing, a place and a container in Kept; confirm each lands where the rules say. Press Print twice quickly on one label in Kept to see the merge (copies add) rather than a duplicate line; replaying the same Kept print API call with the same `Idempotency-Key` prints once.
8. Rotate: **Rotate** in Labelyard, paste the new secret into Kept within an hour, **Test webhook**, then **Remove previous now**.

What to report: the status Kept shows, the call log reason for anything refused, whether label text and QR on paper match Kept's data, and any printer that was not the one a rule named.

## 16. ADRs (the owner side writes them, inside the matching task, before the matching merge)

Numbers: P3 took 0074 to 0076, P4 takes 0077 to 0084 (decision labels D68 to D75). The next free are **0085 / D76**. The plan re-checks `docs/decisions/`, the README index and open PRs before taking each number. Each ADR has one decision, English, about one screen, only `Supersedes`/`Related` relations, plus the index row and the register row; guards are `tests/unit/test_adr_index.py` and `tests/unit/test_decision_register.py`. Milestone-design labels are written as "milestone decision D2".

| ADR / label | Decision | Relations |
|---|---|---|
| **0085 / D76** | The Kept label webhook authenticates by the `Kept-Signature` HMAC alone: raw bytes, 300 s window, constant-time compare; the secret is chosen in the browser, sealed, never returned, rotated with a 60-minute grace period; the receiver acts as a fixed `kept-webhook` principal bounded by admin rules | Related: 0017, 0049, 0059, 0073, 0076; settles milestone decision D2 |
| **0086 / D77** | A signed delivery is accepted once: remember the delivery id and the signed message, in one transaction with the effect, only for accepted deliveries; print-now decisions included | Related: 0074, 0075, 0085 |
| **0087 / D78** | Kept deliveries are routed by a Kept rule source with the properties of section 8.5; label data comes from the payload through the same pure functions as the plugin; copies come from the sender; test deliveries never print; errors are statuses, reasons live in the call log | Related: 0075, 0081 (P4), 0085 |
| **0088 / D79** | The printed QR address of a Kept delivery is `<Kept web address>/l/<short_code>`, built by the server; the payload's `label_url` is never read; without a web address a QR layout cannot print (`web_address_required`, deferred for sheets) | Related: 0033, 0081 |

## 17. Builder's calls

| # | Call |
|---|---|
| B1 | Body cap 64 KiB (a real label is under 4 KiB; 20 params, 20 tags, 20 path elements fit with room) |
| B2 | Copies above 10 are refused with `422`, not clamped: the inbox, batch and print limits are 10, and a silent clamp would print fewer labels than asked; Kept shows the status. Copies from the sender win over any rule (decided 2026-12-15) |
| B3 | 120 accepted deliveries per minute hub-wide, four times Kept's own 30 per location, so one busy household never meets it |
| B4 | Timestamp window 300 s both ways, fixed |
| B5 | Reserve first, per effect unit, locks plus unique keys; a failure before an accepted effect releases the unit, anything after keeps it (never a double print); outcome mapped onto the table's allowed set; scope keys hash the delivery id |
| B6 | Extract a source-neutral executor from `grocy_execute.py` as the first task; Grocy behaviour unchanged, its tests untouched |
| B7 | The browser generates the secret; the server accepts 32 to 256 printable ASCII characters, never returns it, answers a fingerprint |
| B8 | Rotation grace 60 minutes, fixed |
| B9 | Test deliveries: full authentication and shape check, then `200`; they do not evaluate rules with side effects and leave no delivery-id alias (only a final state row with its signed-message alias) |
| B10 | Built-in Kept samples (thing, container, place) in the tester |
| B11 | One set of pure label functions shared by the plugin and the receiver |
| B12 | The place path on a thing label drops the location name (first element of `path`) |
| B13 | The Kept source offers `qr_three_lines`, `qr_two_lines`, `qr_one_line`, `qr_only` |
| B14 | QR address rule of section 8.3 (web address only, no `label_url` fallback; the P4 `printable_label`/`stored_code_link` rules) |
| B15 | No preset rules; the default is the preset default (park); examples are in the setup text |
| B16 | The tester answers label data for the winning decision and the UI renders it with the existing preview route |
| B17 | Settings tab id `webhook`, label "Label webhook" |
| B18 | A call with `Content-Type` other than JSON is `415` before the signature check (cheap refusal; the call log still records it) |

## 18. Order of work and what it depends on

**Dependency on P4.** The receiver reuses P4's Kept pieces: `fold_short_code`, the three line functions, the per-kind label defaults and the `kept` capability entry (P4 Tasks 18 and 19, which in turn lean on Tasks 1 to 3 and 8a). P4 is one large package (Paperless numbers follow in Tasks 21 to 34), so waiting for all of P4 would delay the release candidate. Decided 2026-12-15: P4 lands **Tasks 1, 2, 3, 8a, 11a, 12a, 18, 19 and 20 first** (Task 18 needs the image core, cache and route of Tasks 2 and 3, with ADR 0078) as their own PR into the milestone branch (or P5a stacks on that point of `feat/1.9.0-p4` and rebases when it lands); the rest of P4 follows independently (decided 2026-12-15).

1. Extract the source-neutral executor; Grocy tests unchanged.
2. `KeptLabelPayload`, the Kept rule source, label data from payload (needs P4 Tasks 18 and 19). Counter-tests.
3. Signature verification, secret lifecycle, settings keys and admin API. ADR 0085.
4. The route: order of checks, once-only records, test deliveries, call log entry, route-auth guardrail entry, fixed answers. ADRs 0086 to 0088.
5. Burst and cap, leak test, e2e with the test sender.
6. Mockups P5a-1 to P5a-3, approval, then the UI: Kept tab, secret dialog, editor and tester variants.
7. Docs (website pages `integrations/kept` en and de, the setup reminders), `schema.gen.ts` and the OpenAPI export, README line.
8. Ship gate: whole-branch review with the four lenses (code-review-lenses), the external bot gate, and the 6-phase security audit, which runs once at the 1.9.0 release (operator rule; not at release-candidate merges), targeted at section 10. The release candidate the operator tests carries a public, signature-authenticated endpoint before that audit; the recipe says so.
9. A release candidate containing P5a; the operator runs section 15.

## 19. Open questions only the operator can answer

No open operator questions. Decided on 2026-12-15:

- **Copies (was Q1):** Kept's number wins, the operator's choice in Kept's dialog (B2). No "at least N" field in rule decisions.
- **Landing order (was Q2):** the P4 Kept part (Tasks 1, 18 to 20) lands as its own PR into `milestone/1.9.0` before P5a (section 18).
- **#489 (was Q3):** split. #489 closes with P5a; job grouping and the compartment move to #543 (1.10.0, needs keptinventory/kept#421).

## 20. Maintainer approval

Given on 2026-12-15 (spec and mockups P5a-1 to P5a-3, PR #544).
