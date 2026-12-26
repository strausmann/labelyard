<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0097 — One API key holds only a share of the print inbox

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D88
- **Applies to:** `backend/app/inbox/service.py`, `/api/v1/inbox`, `inbox_items.created_by_key_id`
- **Related:** 0074 (print inbox), 0076 (`inbox` scope), 0095 (the same share for sheets)

## Decision

1. One API key below admin scope holds at most 80 % (at least 1) of `inbox.max_items` and of the picture byte budget. Over it the answer is `409 inbox_key_limit_reached` with `held`, `cap` and `scope`. The share is fixed: no setting.
2. Admin keys and callers without a key (SSO, Pangolin bypass, signed Kept deliveries, lines from before 1.9.0) are held by the totals only. A browser session and the Grocy webhook count as the key behind them.
3. Every line has one holder, a key or none, and its copies count for that holder.
4. An add merges only into a line of the same holder, for every scope; no key equals no key. A merge that adds no copies changes nothing.
5. Raising the copies of another holder's line makes the caller its holder, once the whole line, its picture included, fits the caller's share. No other change moves the holder.

## Context

The security audit of 1.9.0 filled the whole inbox with one request of a key that may only add labels; everybody else got `409 inbox_full` until a person cleared it. ADR 0095 had solved the same for sheets.

## Rejected alternatives

- A share for `inbox` keys only: a `print` key in a faulty script does the same harm.
- Merging across keys and counting the copies per contributor: a second table for a case that is rare.
- Refusing a raise on another holder's line: a person signed in with a key could not correct the number on a line a webhook added.

## Consequences

- The same label added by two keys, or with and without a key, is two lines.
- An app that filled the inbox with one key stops at 400 labels with the defaults.
- Accepted: two keys at their share can still fill the inbox, and `inbox_full` names the hub-wide count and limit to every caller who may add.

## Enforced by

- `backend/tests/integration/api/test_inbox_key_share.py`
- `backend/tests/integration/test_migration_20261226a1.py`

## Revisit when

A household reaches the share in ordinary use, or the hub gets a user model per person.

## References

- Security audit of 1.9.0; issue #473 (sheets)
