---
title: Kept
description: Connect Labelyard to the Kept home inventory to find its boxes, places and things, and to print their labels, read-only.
---

[Kept](https://keptinventory.info) is a self-hosted home inventory. Labelyard connects to it as an integration: it reads Kept to find a box, a place or a thing and to show what tells it apart, and it prints the label. Labelyard only reads Kept. It never writes to it: no label is marked as printed, no note is added, nothing is moved.

## Connect Kept

1. In Kept, create a personal token with the scope **read**.
2. In Labelyard, open **Settings > Integrations > Kept**, enter the Kept address as you open it in the browser (for example `https://kept.example.invalid`) and the token, and test the connection. Or set `LABELYARD_KEPT_URL` and `LABELYARD_KEPT_TOKEN`.
3. Enter the **Public web address** of Kept, the address people open and scan. The QR code of a Kept label is `<public web address>/l/<code>`, so a phone that scans it opens the item in Kept. Without it no Kept label is printed: the hub never prints the base address, which is often internal and does not open on a phone. See [Public web address](/integrations/#public-web-address).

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

## The labels

All three kinds print on the QL 62 mm continuous roll with the `compact` layout and the content type **QR code with three lines**, about 62 × 17 mm (the Classic style; an installation without earlier Kept settings starts on the style `kept`).

| Kind | Line 1 (large) | Line 2 (medium) | Line 3 (small) | Copies |
|---|---|---|---|---|
| **Container** | The name | Brand and model. A leading "Box " and a size in brackets such as "(14 × 18 × 10 cm)" are dropped. | `Kept 7KQ-4MZ` | 2 |
| **Place** | The name | The path of the place | `Kept 3PD-8RX` | 1 |
| **Thing** | The name | The full place path, e.g. `UG › Büro`; two lines when the thing has no place | `Kept 9AB-CDE` | 1 |

A box gets two copies, one for each side. The place is left off a container label on purpose: boxes move, and the QR code always opens the current place in Kept. A thing shows its place because people look for where a thing is; its brand and model are not printed. When a line has no content (a box without brand and model, a thing without a place, an item without a code), the next line moves up and the label has two or one line.

Without the public web address Labelyard prints no Kept label and answers `web_address_required` (422) naming the setting. The print dialog says so before you press Print: it names the setting, links to it and offers no print until the address is set.

Style, direction and copies per kind are settings (`integrations.kept.label.<kind>.style`, `.orientation` (`auto`, `across` or `along`) and `.copies`). The style **Classic** is the label of version 1.9.0-rc.2: it draws with the two values `.classic_content_type` and `.classic_layout_preset` (formerly `.content_type` and `.layout_preset`), which no other style reads. An installation that already used Kept is moved to Classic by the update, with the content type, layout and direction it had stored, so no printed label changes; a new installation starts on the style `kept`. Print rules and the default of the Kept source are moved to Classic in the same step. The print dialog starts from the settings: the style, the direction and the number of copies are preselected for the kind of item (two copies for a box, one for a place or a thing), and you can change every one of them for this print. Under the preview the dialog lists where each line of the label comes from, so you can check a label without opening Kept.

Labelyard never marks a label as printed in Kept, so Kept still offers the item under "print unprinted".

A Labelyard API key allows 60 requests per minute by default, and one print call is one request. A bulk run of Kept labels from a script stays under that limit or uses a key with a higher one (see [API keys](/admin/api-keys/)).

## Receive labels from Kept

Kept can send a label to Labelyard whenever someone presses **Print** on a thing, a box or a place. Labelyard checks the signature, applies your [print rules](/using/print-inbox/#rules-decide-what-happens-to-a-label) and either prints the label or parks it in the print inbox. This needs no API key and no Kept connection in Labelyard. Labelyard still never writes to Kept.

:::caution[The endpoint is public]
The endpoint is public until the 1.9.0 release audit. It is protected by its signature alone, so keep the webhook switched off until you want to use it.
:::

### Set it up

1. In Labelyard, open **Settings > Integrations > Kept** and the **Label webhook** tab. Copy the **Address**; it is your public URL plus `/api/v1/webhook/kept/label`, for example `https://labelyard.example.invalid/api/v1/webhook/kept/label`.
2. Press **Generate and set secret**. Labelyard makes the secret in your browser and shows it once; it is stored sealed and can never be shown again. Copy it, and tick **I copied the secret** before you close the dialog.
3. Switch the webhook **On**. It cannot be switched on without a secret. Leave **Otherwise** at its default for the first run: labels no rule picks wait in the print inbox.
4. In Kept, open **Location settings > Label webhook > Set up a webhook**. Paste the address and the secret. Leave **Header name** empty: Labelyard ignores that header and checks the signature only, so the secret never travels over the network. Kept signs every request on its own.
5. If Labelyard runs on your home network or tailnet and Kept refuses the address as private, switch on **Admin > Sign-up > Allow private addresses** in Kept. That switch is instance-wide and covers every outbound address of that Kept, so read its warning first.
6. Press **Test webhook** in Kept. It must answer `200`. The tab shows the call under **Last test**, and the [webhook log](/integrations/webhooks/#the-webhook-log) has a `kept/label` record with the outcome `test`. A test prints nothing and parks nothing.
7. Press **Print** on a real container in Kept, with one copy. It answers `202`, and the label waits in the print inbox.

If CrowdSec reads the access log, put the address Kept calls from on its whitelist before you test: a refused signature answers `401`, and a few of them in seconds get Kept banned. See [Read it with CrowdSec](/admin/security/#read-it-with-crowdsec).

Both servers need the right time. Labelyard refuses a signature that is more than five minutes off.

### What Kept sends

Kept sends one request for each label, signed with `Kept-Signature`. The QR code of the label always comes from the **Public web address** of Kept that you set under **Settings > Integrations > Kept**: Labelyard never reads the `label_url` in the delivery, so a sender cannot choose what a printed code opens.

- **With the web address**, every label has its QR code.
- **Without it**, a label on a roll or tape printer with a QR layout is refused with `422 web_address_required`. A label on a sheet type without a QR code prints as text. A label that waits in the inbox keeps no code until it prints; Labelyard builds the code then, from the address as it is at that moment.
- **Copies** are the number chosen in Kept. A rule cannot change them. More than 10 copies are refused (`422 kept_copies_too_many`).
- The lines come from the same rules as the labels you print from Labelyard (see [The labels](#the-labels)), except that the delivery carries only the name, brand, model and place path; the label prints from those alone and Labelyard asks Kept for nothing.

### Rules and the default

Under **Rules for Kept** you decide where each kind of label goes. A rule can look at the `kind` (thing, container, place), the `type`, the `place_kind`, the `location`, the `tags`, the `copies` and the `params` Kept sent. **Otherwise** is what happens to a label no rule picks; in a new setup that is the print inbox.

Three rules that cover the usual case:

| Rule | Decision |
|---|---|
| `kind` is `thing` | Print now on the QL roll printer |
| `kind` is `place` and `place_kind` is not `shelf` | Print now on the P-touch tape printer |
| `kind` is `container` | Print in the inbox, so several boxes fill one sheet; or print now on a page printer with its sheet type |

**Test rules** under **Settings > Print rules** has a Kept sample for each kind and shows **the label this decision would print**. It prints and parks nothing. The tester also takes the last test delivery from the webhook log.

### Answers Kept shows

Kept shows only the status next to "The printer didn't take the label". The reason is in the [webhook log](/integrations/webhooks/#the-webhook-log) under **Settings**.

| Status | Meaning |
|---|---|
| `200` | A test, or a repeat of a delivery Labelyard already accepted. Nothing is done again |
| `202` | Accepted: printed, parked, mixed or skipped |
| `400` | `delivery_id_invalid`: Kept sent no usable `Kept-Delivery` header |
| `401` | `invalid_signature`: one answer for every cause. The log says which: secret not set, signature missing or malformed, secret wrong, clocks too far apart |
| `409` | `kept_delivery_incomplete`, `kept_rules_changed` or `inbox_full`; see below |
| `413`, `415`, `422` | The body is too large (over 64 KiB), is not JSON, or does not fit (`kept_label_invalid`, `kept_copies_too_many`, `web_address_required`) |
| `429` | `rate_limit_exceeded` with `Retry-After`: more than 120 accepted deliveries a minute, or too many at once (Labelyard works on one at a time and a delivery waits at most 1.5 seconds for its turn). Nothing was printed or stored: use **Try again** in Kept |
| `500` | `kept_label_failed`: Labelyard could not store the delivery before anything was printed or parked, so nothing happened; press Print again |
| `503` | `kept_label_disabled` (the switch is off), `kept_label_printer_unavailable` or `kept_label_sheet_type_unavailable` (a rule names a printer that is unknown or off, or a sheet type that is not usable) |

- **One print is accepted once.** If Kept sends the same print again, for example because you replay the same `Idempotency-Key` in Kept's print API, Labelyard answers `200` and prints nothing a second time. The repeat counts only for the same location and target.
- **`kept_delivery_incomplete`** means a label of this print may be missing. It also answers a failure that hits after part of the label was printed or parked, for example a storage error between two copies. After a Kept timeout or a crash, **Try again** can keep answering it **although the label did print**. Check the printer's output first. Kept's **Try again** sends the label again as a new print, so set the copies to what is missing (or cancel). Only a repeat with the same `Idempotency-Key` through Kept's print API is recognised and prints nothing twice.
- **`kept_rules_changed`**: you changed the rules while a delivery was half done. Press Print in Kept again.
- A failed Kept **sheet** job cannot be retried from the **Jobs** page: print the label again from Kept. A failed tape or roll job retries as usual.

### Change or rotate the secret

Press **Rotate secret**. Labelyard makes a new secret and shows it once. The old secret keeps working for **60 minutes**, so change it in Kept, press **Test webhook** there, then press **Remove previous now**. **Remove secret** switches the webhook off, and the previous secret stops working too. The fingerprint next to the switch is not the secret; it only tells you that a rotation happened.

### Behind a proxy with SSO

Kept cannot sign in to an SSO proxy. Route the path `/api/v1/webhook/kept/label` around the SSO: with Pangolin, a second resource with authentication bypassed; with Traefik, a router of its own (see [reverse proxy](/install/reverse-proxy/)). The signature is the authentication, so nothing else protects that path.

## Printing from Kept through the API

Kept can also call Labelyard's API and print its labels there; this is the other way round and needs no plugin.

1. In Labelyard, create an API key with `print` scope for Kept. Limit it to the printers Kept should use (see [API keys](/admin/api-keys/)).
2. In Kept, enter the hub's address and that key. Kept's own documentation shows where.

If both run in the same Docker stack, Kept can reach the hub at `http://labelyard:8000` without going through the reverse proxy; the key is all it needs. The key needs `print` scope; with `read` the print calls are refused. A job from Kept appears on the **Jobs** page like any other, with its source.

## What to check

- The connection test says **Access denied** when the token is wrong or lacks the scope `read`, and **Not reachable** when Kept does not answer.
- Kept limits a token to 120 reads per minute. A long list or a big search uses several reads.
