<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0075 — One ordered rule set decides, per integration, whether a delivered label prints now, parks in the inbox or is not printed

- **Status:** Superseded by 0098
- **Date:** 2026-12-14
- **Deciders:** maintainer
- **Decision labels:** D65, D67
- **Applies to:** `backend/app/inbox/rules.py`, `rule_admin.py`, `rule_tester.py`, `backend/app/inbox/grocy_execute.py`, `backend/app/api/routes/print_rules.py`, `backend/app/api/routes/grocy_label.py`, `backend/app/api/webhook_call_log.py`, `backend/app/observability/payload_projection.py`, `frontend/src/features/settings/rules/`, `frontend/src/features/settings/webhooklog/`
- **Related:** 0059, 0074

## Decision

1. Every integration that delivers labels has a default (target print now or inbox, printer, layout, copies) and an ordered list of rules. Without a matching rule the default applies.
2. A rule names one integration and one or more conditions on payload properties; all conditions must hold. OR is two rules. The first matching rule in the user's order wins.
3. A missing, empty or wrongly typed property makes every condition on it false. Conditions use fixed operators per property type; no regular expressions and no evaluation of payload text.
4. A rule yields one to four decisions (each: target, printer, layout as a tagged format, copies) or "do not print". `cut` is reserved for P5 (#477).
5. All print-now decisions of a call are pre-checked before anything is stored; if one cannot print, nothing is printed or parked, so a two-decision rule whose print-now printer is unusable loses its park half too. A full inbox refuses the whole call. A park taken back after a failed print is undone only while the line is untouched.
6. A newly set-up integration parks every delivery until the user changes its default. An update keeps what an installation prints today: the Grocy label settings become the Grocy default plus rules (printer and content type per label type), and the old settings keys are refused.
7. Rules are written only by admins; the rule tester evaluates a sample without printing or storing.
8. Every call to a hub webhook is recorded (D67): when, from where, whether authenticated, the outcome and the final state of the lines and jobs it produced, kept in a `settlements` column because a live join cannot show what happened to a line that is gone (amends spec section 9.3). The stored payload is an allow-list projection of the route's declared request fields; undeclared fields are dropped and counted, an invalid body stores nothing, tokens in the path or query are shown redacted. Retention: 14 days, at most 2000 authenticated and 500 unauthenticated calls.
9. An admin may replay a call that was refused because its printer or sheet type was unavailable; the replay passes the route's gates and the original key's current rights and is recorded with `replay_of`.

## Context

Grocy, Kept, Snipe-IT, Spoolman and the label-printer add-on deliver labels in different ways; per-integration special cases (categories, locations, label types) would each need their own mechanism. One rule set with defaults covers them and lets the user see in one place why a label printed.

## Rejected alternatives

- "Page printers always park" (2026-11-09 inbox design, decision 2): would change what installations print today.
- Per-event settings per integration: no order, no AND conditions, no several labels per event.
- Regular expressions in conditions: unbounded cost and hard to read for non-developers.
- Recording raw webhook bodies with name-based redaction: leaked secret variants in review; the allow-list stores only what the route declares.

## Consequences

- Later integrations (P5) plug in a rule source; no new routing code per integration.
- The Grocy label route reads the default and rules instead of per-type settings; ADR 0059 (print-scope token) is unchanged.

## Enforced by

- `backend/tests/unit/inbox/test_rules_engine.py`, `test_grocy_execute.py`, `test_legacy_grocy.py` (golden table against today's behaviour)
- `backend/tests/integration/test_grocy_label_rules.py`, `test_webhook_call_log.py`, `test_webhook_call_settlements.py`, `test_webhook_call_replay.py`; `backend/tests/integration/api/test_print_rules_api.py`, `test_print_rules_tester.py`

## Revisit when

A rule needs OR within one rule, or an integration needs a condition the fixed operators cannot express.

## References

- #27; PR #535; spec `docs/superpowers/specs/2026-12-13-p3-print-inbox-design.md` (D1, D21, D22 of the 1.9.0 milestone design)
