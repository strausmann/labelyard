<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0085 — The Kept label webhook is authenticated by its signature alone

- **Status:** Accepted
- **Date:** 2026-12-15
- **Deciders:** maintainer
- **Decision labels:** D76
- **Applies to:** `backend/app/integrations/kept/signature.py`, `backend/app/integrations/kept/webhook_secret.py`, the Kept label webhook route and its settings
- **Related:** 0049, 0059, 0073, 0076

## Decision

1. A Kept label delivery is accepted only if `Kept-Signature` verifies. No other header, token or address is consulted; a header name the operator saved in Kept is ignored.
2. The signature is `t=<unix seconds>,v1=<hex>`, with `v1 = HMAC-SHA256(secret, b"<t>." + raw request bytes)` over the bytes as received, before any parsing. A re-serialised body never verifies.
3. `|now - t| <= 300` seconds, both directions. The comparison is `hmac.compare_digest` on bytes, and the HMAC is computed for every candidate secret and every `v1` value without an early exit.
4. The parser takes at most 512 bytes and 8 parameters, exactly one canonical `t` (no sign, no leading zero) and one to three `v1` values of 64 lowercase hex characters, all tried. Other `name=value` parameters are ignored. Anything else is malformed.
5. Nothing derived from the header text is ever a key. The digest that identifies a signed message is the SHA-256 of `b"<t>." + raw body` with the verified `t`.
6. The secret is chosen in the browser, sealed at rest, never returned and rotated with a 60-minute overlap in which the previous secret also verifies. It is kept outside the Kept URL binding of 0049 (the address does not carry it).
7. A refusal has a reason (`signature_missing`, `signature_malformed`, `signature_mismatch`, `timestamp_stale`, `secret_not_set`) for the call log only; every refusal gets the same answer. Reasons are decided in this order: `secret_not_set` (also for an empty secret), `signature_missing`, `signature_malformed`, `signature_mismatch`, `timestamp_stale`; freshness is judged only for an authentic message.
8. The receiver acts as the fixed `kept-webhook` principal, bounded by the admin rules (0076); it holds no user's rights.

## Context

Kept sends one print request per label and signs it when a secret is saved. The signature is the only thing that tells the hub the request is Kept's, and a secret sent in a header would travel in clear over an `http://` address. This settles milestone decision D2 of 1.9.0.

## Rejected alternatives

- A bearer token in a header: it travels with every request and is replayable at will.
- A shared URL path token: it lands in proxy logs and has no freshness.
- Keying replay protection on the header text: an attacker varies it without touching the signature.
- Stopping at the first matching `v1` or secret: the time taken would show which one matched.

## Consequences

- With a signature only, the secret never travels, so an `http://` address on a trusted network is acceptable.
- A clock more than five minutes off on either side refuses every delivery.
- Replay inside the window is closed by the receiver's accepted-once rule, not by the signature.

## Enforced by

- `backend/tests/unit/integrations/test_kept_signature.py` (every point above, including `::test_digest_covers_t_and_body_only`, `::test_timestamp_window_outside_refused`, `::test_every_candidate_is_computed` and `::test_compare_is_constant_time`)
- `backend/tests/unit/integrations/test_kept_webhook_secret.py` (sealing, rotation, overlap)

## Revisit when

Kept changes its signature format or adds a second signature scheme.

## References

- Issue #489; spec `docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md`, section 6.2
- Kept's signer: https://github.com/keptinventory/kept/blob/main/apps/server/src/notify/webhook.ts (`signWebhook`, lines 61-64) and the format: https://github.com/keptinventory/kept/blob/main/packages/shared/src/webhooks.ts lines 31-47 (`t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>">`)
