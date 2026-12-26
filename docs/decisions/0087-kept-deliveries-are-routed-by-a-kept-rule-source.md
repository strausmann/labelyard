<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0087 — Kept deliveries are routed by a Kept rule source

- **Status:** Superseded by 0102
- **Date:** 2026-12-16
- **Deciders:** maintainer
- **Decision labels:** D78
- **Applies to:** `backend/app/inbox/kept_execute.py`, `backend/app/inbox/sources.py`, the Kept label webhook route
- **Related:** 0075, 0081, 0085

## Decision

1. A Kept label delivery is decided by the print rule set of the `kept` rule source, as a Grocy label is by the `grocy` one: seven properties (`kind`, `type`, `place_kind`, `location`, `tags`, `copies`, `params`), four offered content types with `qr_three_lines` first, no presets. Without a stored default the preset parks everything.
2. The label comes from the payload alone, through the pure functions of the Kept plugin (`label_from_payload`, `fit_content_type`, `label_defaults_for`); nothing is looked up. Each decision builds its own label, and its content type is the decision's layout fitted to the lines the item has.
3. The copies come from the sender (Kept's print dialog), 1 to 10. A decision's own `copies` is not used for a Kept delivery (`copies_from_source`); N copies are N deferred jobs on a roll or tape, N cells on a sheet, one line with N copies in the inbox.
4. A delivery executes as units (one park unit, one print unit per decision and copy), each claimed before its effect (ADR 0086). The park unit writes all lines and its own final row in one transaction.
5. A Kept test delivery (`"test": true` in the signed body) is checked like any delivery and then stops: it prints and parks nothing.
6. Every error is a status with a fixed text; the finer reason lives in the webhook call log, because Kept shows only the status. The hub accepts at most 120 deliveries a minute for all senders; a refused one is `429` with `Retry-After`.

## Context

Kept sends one signed `label.print` per label and shows only the status next to "The printer didn't take the label". The rule set of 1.9.0 P3 already decides print now, park or skip for Grocy; the Kept source reuses it and its executor, so one admin page serves both.

## Rejected alternatives

- A separate Kept routing table: a second place to configure what the rule set already does.
- Looking the item up in Kept's API: the webhook must answer within seconds and calls nothing.
- Multiplying the sender's copies by the decision's copies: the person chose the number a moment ago.

## Consequences

- The Kept rule editor hides the copies field and says "as chosen in Kept".
- A payload field can change which rule matches without changing the rule-set version, so a partial delivery is resumed only under the decision fingerprint as well (ADR 0086).

## Enforced by

- `backend/tests/integration/api/test_kept_label_webhook_routing.py`
- `backend/tests/unit/inbox/test_kept_rule_source.py`

## Revisit when

Kept adds a field a rule should test, or a second source needs a different copies rule.

## References

- Issue #489; spec `docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md` sections 6.4, 8
