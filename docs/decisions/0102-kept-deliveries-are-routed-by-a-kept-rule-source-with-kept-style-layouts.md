<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0102 — Kept deliveries are routed by a Kept rule source with Kept style layouts

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D78, D93
- **Applies to:** `backend/app/inbox/kept_execute.py`, `backend/app/inbox/sources.py`, the Kept label webhook route
- **Supersedes:** 0087
- **Related:** 0085, 0086, 0089, 0098, 0100

## Decision

1. A Kept label delivery is decided by the print rule set of the `kept` rule source (0098): seven properties (`kind`, `type`, `place_kind`, `location`, `tags`, `copies`, `params`). Without a stored default everything is parked.
2. D93 — a decision's layout is a `kept_style` layout (style and direction); the source offers no content types and no presets.
3. The label comes from the payload alone, through the pure functions of the Kept plugin; nothing is looked up. An item with facts prints `kept_label` in the decision's style and direction, else the default's, else the kind's settings. A stored `content_type` layout, or an item without facts, prints the generic label with the content type fitted to the item's lines.
4. The copies come from the sender (Kept's print dialog), 1 to 10; a decision's `copies` is not used. N copies are N deferred jobs on a roll or tape, N cells on a sheet, one line with N copies in the inbox.
5. A delivery executes as units (one park unit, one print unit per decision and copy), each claimed before its effect (0086). The park unit writes all lines and its own final row in one transaction.
6. A Kept test delivery (`"test": true` in the signed body) is checked like any delivery and then stops: it prints and parks nothing.
7. Every error is a status with a fixed text; the finer reason is in the webhook call log, because Kept shows only the status. The hub accepts at most 120 deliveries a minute for all senders; a refused one is `429` with `Retry-After`.

## Context

Kept sends one signed `label.print` per label and shows only the status next to "The printer didn't take the label". The rule set already decides print now, park or skip; the Kept source reuses it and its executor, so one admin page serves both sources. A Kept label has its own form (0089), so a content type does not describe it.

## Rejected alternatives

- A separate Kept routing table: a second place to configure what the rule set does.
- Looking the item up in Kept's API: the webhook must answer within seconds and calls nothing.
- Multiplying the sender's copies by the decision's copies: the person chose the number a moment ago.
- Offering content types for Kept rules: they would replace the Kept form.

## Consequences

- The Kept rule editor hides the copies field and says "as chosen in Kept".
- A payload field can change which rule matches without changing the rule-set version, so a partial delivery is resumed only under the decision fingerprint as well (0086).

## Enforced by

- `backend/tests/integration/api/test_kept_label_webhook_routing.py`
- `backend/tests/unit/inbox/test_kept_rule_source.py`

## Revisit when

Kept adds a field a rule should test, or a second source needs a different copies rule.

## References

- Supersedes ADR 0087: rules 1 and 2 change, the rest is carried over.
- Issue #489; spec `docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md`, sections 6.4, 8
