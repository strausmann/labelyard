---
title: Webhooks
description: Let Spoolman, Grocy and Kept print or park a label when something changes. Spoolman and Grocy use a webhook key; the Kept route is authenticated by its signature.
---

Two endpoints accept events and print a label in response. A third one takes [Grocy's own labels](#grocys-label-printer) and a fourth takes [Kept's labels](#kepts-label-webhook); both let the [print rules](/using/print-inbox/#rules-decide-what-happens-to-a-label) decide what happens to them. Every call to these endpoints is written to the [webhook log](#the-webhook-log).

The first two, `/webhook/spoolman` and `/webhook/grocy`, work as before 1.9.0: they always print at once, on the first enabled tape printer, and the rules do not apply to them.

`POST /api/v1/webhook/spoolman` prints the spool's label. `quantity` is the remaining filament in grams and optional:

```json
{ "spool_id": "17", "type": "updated", "quantity": 640 }
```

`POST /api/v1/webhook/grocy` prints the product's label. `quantity` is optional:

```json
{ "product_id": "42", "type": "stock_added", "quantity": 2 }
```

## The quantity on the label

A `quantity` in range prints as the label's third line, in the language set under **Settings > General**, not the language of the sender. Without a `quantity`, or with one out of range, the label keeps its two lines. It is never a number of copies: one label prints per event.

| Source | `quantity` | English | German |
|---|---|---|---|
| Spoolman | 0 to 1000000, rounded half up to whole grams | `851g remaining` | `851 g übrig` |
| Grocy | -1000000 to 1000000, rounded half up to two decimals, with a sign | `Stock change: +2` | `Bestandsänderung: +2` (a decimal comma: `-1,5`) |

A third language falls back to English.

Each call answers `202` with the ID of the new job, which goes to the first enabled tape printer. The label data comes from the [Spoolman](/integrations/spoolman/) or [Grocy](/integrations/grocy/) plugin, so the integration must be connected.

## The webhook key

Webhooks do not use API keys. They share one secret, sent in the `X-API-Key` header:

```bash
openssl rand -hex 32   # at least 32 characters
```

Set it as `LABELYARD_WEBHOOK_API_KEY` (or in Settings > Access and keys) and configure the same value in the sending app.

| Answer | Meaning |
|---|---|
| `202` | Accepted; the job is queued |
| `401` | The `X-API-Key` header is missing or wrong |
| `413` | The body is larger than 2 MiB (`body_too_large`) |
| `422` | A required field of the body is missing, or an id or event type is longer than 64 characters |
| `502` | The plugin could not look the item up in its app |
| `503` | No webhook key is set, no tape printer is enabled, or the hub is stopping (`hub_stopping`, with `Retry-After`: nothing was stored, send the event again after the restart) |

## Grocy's label printer

`POST /api/v1/webhook/grocy/label` is the address Grocy's own label printer feature calls (`LABEL_PRINTER_WEBHOOK`); set it up as described under [printing Grocy's own labels](/integrations/grocy/#printing-grocys-own-labels). Unlike the two endpoints above it does not use the webhook key. Grocy sends no headers, so an API key with the `print` scope travels in the `token` parameter of the address (see [keys in a URL](/admin/api-keys/#keys-in-a-url)). The `X-Label-Hub-Key` header works too and wins when both are sent.

What happens to the label comes from the **print rules** and the default of **Settings > Integrations > Grocy > Labels**: it prints now, waits in the [print inbox](/using/print-inbox/) or is not printed. The hub answers before it prints, within two seconds, because Grocy waits no longer and shows its user the address, key included, when the answer is an error or late.

| Answer | Meaning |
|---|---|
| `202` | Accepted. The answer says what became of the label in `outcome`: `printed`, `parked` (it waits in the inbox), `mixed` (a rule made several labels and they went different ways), `skipped` (a rule says not to print it), `duplicate` (the same label arrived again within 10 seconds) or `rejected`. `item_ids` and `job_ids` list the inbox lines and jobs it made, and `job_id` is the first job, or `null` when nothing printed at once. A label the hub cannot read (`grocy_label_invalid`) or whose name field does not match its type (`grocy_label_mismatch`) also answers `202`, with a failed job |
| `401` | `invalid_token`: the key is missing, unknown, disabled or expired |
| `403` | `insufficient_scope` (a `read` key), `token_scope_too_wide` (an `admin` key) or `printer_not_allowed` (the key may not use the label's printer) |
| `413` | `body_too_large`: the body is larger than 1 MiB |
| `415` | `json_required`: set `LABEL_PRINTER_HOOK_JSON` to `true` in Grocy |
| `429` | `rate_limit_exceeded`: the key's limit per minute, with `Retry-After` |
| `503` | `grocy_label_disabled` (switched off in the settings), `grocy_label_printer_unavailable` (the mapped printer is unknown or disabled), `grocy_label_sheet_type_unavailable` (a page printer whose sheet type is not set, unknown or archived), no tape printer is enabled, or the hub is stopping (`hub_stopping`, with `Retry-After`: nothing was stored, print the label again after the restart) |

A printer failure after the answer (offline, no tape) sets the job to failed with the same code `POST /api/v1/print` would answer. No answer names a printer.

A label that a rule parks never reaches the printer, so the printer, its tape and its sheet type are not checked until someone prints the inbox.

## Kept's label webhook

`POST /api/v1/webhook/kept/label` takes the labels Kept sends when someone presses Print. It uses neither the webhook key nor an API key: Kept signs every request with a secret you set under **Settings > Integrations > Kept > Label webhook**, and the signature is the only authentication. The setup, the rules and the answers Kept shows are on the [Kept page](/integrations/kept/#receive-labels-from-kept).

| Header | Meaning |
|---|---|
| `Kept-Signature` | `t=<unix seconds>,v1=<HMAC-SHA256 of "<t>.<body>">`, computed over the raw body; at most five minutes old |
| `Kept-Delivery` | The delivery id, 1 to 128 printable ASCII characters; a repeat of the same print carries the same id |
| `Kept-Event`, `Kept-Test` | Informational. A delivery is a test only when the signed body says `"test": true` |

What happens to the label comes from the print rules and the default of the Kept tab. Answers: `202` (`outcome`: `printed`, `parked`, `mixed` or `skipped`, with `item_ids` and `job_ids`), `200` (`outcome`: `test` or `duplicate`), `400 delivery_id_invalid`, `401 invalid_signature` (one answer for every cause; the log has the reason), `409` (`kept_delivery_incomplete`, `kept_rules_changed`, `inbox_full`), `413 body_too_large` (over 64 KiB), `415 json_required`, `422` (`kept_label_invalid`, `kept_copies_too_many`, `web_address_required`), `429 rate_limit_exceeded` (over 120 accepted deliveries a minute, or too many at once: nothing was done, try again), `500 kept_label_failed` and `503` (`kept_label_disabled`, `kept_label_printer_unavailable`, `kept_label_sheet_type_unavailable`, or `hub_stopping` with `Retry-After` while the hub stops: nothing was stored or printed, use Try again in Kept after the restart). The endpoint is public until the 1.9.0 release audit.

## The webhook log

**Settings > Webhook log** (admins only) lists every call the hub got on `POST /api/v1/webhook/grocy/label`, `/webhook/kept/label`, `/webhook/grocy` and `/webhook/spoolman`, and every `POST /api/v1/inbox/items` made with an API key. Refused calls are in it too: a wrong key, a body that is too large, the wrong media type, a rate limit. A call a browser session makes by clicking is not.

Each record holds when the call came, the route, the address it came from (as the trusted proxy tells the hub), the user agent, which key signed it (its name, never the key), what the hub answered and why, how long it took, which rule decided and which inbox lines and jobs came out of it. The final state of a line or job (printed, removed, expired) is added when it settles, so you can still see what became of a label that is gone. Filter by integration, outcome or time.

What it stores of the body is kept small on purpose:

- **Only the fields the route declares.** Everything else in the body is dropped and only counted, not named. A body the hub cannot read or does not accept stores no content at all, only its size class, content type and the error code.
- **No secrets, ever.** A field named `token`, `key`, `secret`, `signature` or `password`, or ending in one of them, is stored as `[redacted]`. The `token` in the address of Grocy's label call is `[redacted]` too, any other query parameter is dropped, and anything shaped like a hub key becomes `lh_pat_***`. Headers are not stored, except the content type and the user agent.
- **Only the media type of the content type.** `application/json; charset=utf-8` is stored as `application/json`; parameters are dropped.
- **The answer is kept short and redacted.** The hub's answer is stored with the same redaction, at most 2 KiB of it; an answer larger than 32 KiB is not stored at all, because it cannot be redacted by field name once it is cut.
- **At most 32 KiB per record**, 2 KiB for a call from an unknown caller.

The log keeps the last 14 days or 2000 records, whichever comes first. Calls without a valid key have their own limit of 500 records, so a flood of unknown callers cannot push out the history of your own. To keep such a flood from slowing down printing, the hub records at most 30 calls per minute from one source (an IPv4 address, or an IPv6 /64 prefix) that carry no valid key, and at most 300 across all sources; further calls are answered exactly as before but not recorded, and the log shows one summary entry ("N unauthenticated calls not recorded") for them when the minute ends.

A refused `POST /api/v1/inbox/items` that carries only a session cookie, an `Authorization` header or the SSO header is taken for browser or proxy traffic and is not recorded, because the hub cannot trust those headers before sign-in has finished. That means someone without a key can keep a refused call out of the list by adding such a header. The call is still counted in the summary entry, so the volume stays visible; and a key is never guessed this way, because hub keys travel only in the `X-Label-Hub-Key` header, which is always recorded.

The list follows the hub live: when a line or a job changes, the page reloads the log by itself.

**Replay this call.** When a Grocy label was refused because its printer or sheet type was not available, fix the printer, then use **Replay this call**: the stored content runs through the rules as they are now, as if Grocy had sent it again, and a rule that says print now prints. The result is a new record that points back to the old one. It runs with your admin rights; the old key is never sent again. A call can be replayed again until a replay has gone through, and only if its content was stored whole. A call made with a key that is limited to some printers cannot be replayed. A Kept call cannot be replayed either (`replay_not_allowed`): press Print in Kept again.

The same records are in the API: `GET /api/v1/admin/webhook-calls`, `GET /api/v1/admin/webhook-calls/{id}` and `POST /api/v1/admin/webhook-calls/{id}/replay`, all with an `admin` key.

## Behind a proxy with SSO

The apps that send webhooks cannot sign in to an SSO proxy. Route `/api/v1/webhook/` around it: the Traefik example has a separate router for the path, and the Pangolin example a second resource with authentication bypassed (see [reverse proxy](/install/reverse-proxy/)). The webhook key still protects the endpoints. Kept's route has no key: its signature is its authentication, so the path `/api/v1/webhook/kept/label` must bypass SSO as well.
