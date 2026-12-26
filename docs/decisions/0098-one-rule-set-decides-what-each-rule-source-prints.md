<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0098 — One ordered rule set decides, per rule source, whether a delivered label prints now, parks in the inbox or is not printed

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D65, D67, D89
- **Applies to:** `backend/app/inbox/` (rules, sources, execution, replay), `backend/app/api/routes/print_rules.py`, `grocy_label.py`, `webhooks.py`, `backend/app/api/webhook_call_log.py`, `backend/app/observability/payload_projection.py`, `frontend/src/features/settings/rules/`, `frontend/src/features/settings/webhooklog/`
- **Supersedes:** 0075
- **Related:** 0059, 0074, 0087, 0102

## Decision

1. Every rule source (the Grocy label webhook, the Kept label webhook) has a default (print now or inbox, printer, layout, copies) and an ordered list of rules. Without a matching rule the default applies.
2. A rule names one source and one or more conditions on payload properties; all must hold. OR is two rules. The first matching rule in the user's order wins.
3. A missing or wrongly typed property makes every condition on it false, and so does an empty one, except a property the source declares as possibly blank (Kept `tags` and `params`), which `is_not` and `is_not_set` can match. Operators are fixed per property type; no regular expressions and no evaluation of payload text.
4. A rule yields one to four decisions (each: target, printer, layout as a tagged format, copies) or "do not print". `cut` is reserved (#477).
5. All print-now decisions of a call are checked before anything is stored; if one cannot print, nothing is printed or parked, the park half of the same rule included. A full inbox refuses the whole call. A park taken back after a failed print is undone only while the line is untouched.
6. A newly set-up rule source parks every delivery until its default is changed. An update keeps what an installation prints today: the Grocy label settings become the Grocy default plus rules, and the old setting keys are refused.
7. Rules are written only by admins; the rule tester evaluates a sample without printing or storing.
8. D67 — every call to a hub webhook and every inbox add with an API key is recorded: when, from where, whether authenticated, the outcome and the final state of the lines and jobs it produced (stored with the call, because a later join cannot show a line that is gone). Unauthenticated calls over the recording budget are only counted. The stored payload is an allow-list projection of the route's declared request fields; other fields are dropped and counted, an invalid body stores nothing, tokens in path or query are redacted. Retention: 14 days, at most 2000 authenticated and 500 unauthenticated calls.
9. An admin may replay a Grocy label call that was refused because its printer or sheet type was unavailable; the replay passes the route's gates and the original key's current rights and is recorded with `replay_of`.
10. D89 — `POST /api/v1/webhook/spoolman` and `POST /api/v1/webhook/grocy` are not rule sources, on purpose: each call prints one label at once on the first enabled tape printer, without rules or inbox, so an update keeps what an installation prints today. The calls are recorded (rule 8).

## Context

Apps deliver labels in different ways; special cases per app (categories, locations, label types) would each need their own mechanism. One rule set with defaults shows in one place why a label printed. The two older webhooks predate the rules.

## Rejected alternatives

- "Page printers always park": would change what installations print today.
- Per-event settings per integration: no order, no AND conditions, no several labels per event.
- Regular expressions in conditions: unbounded cost and hard to read for non-developers.
- Recording raw webhook bodies with name-based redaction: leaked secret variants in review.
- Routing the Spoolman and Grocy print webhooks through rules: with the parking default, an update would stop labels that print today.

## Consequences

- A new delivering app plugs in a rule source; no new routing code per app.
- A user finds no rules or inbox for the Spoolman and Grocy print webhooks.
- The Grocy label route reads default and rules; ADR 0059 (URL token) is unchanged.

## Enforced by

- `backend/tests/unit/inbox/test_rules_engine.py`, `test_grocy_execute.py`, `test_legacy_grocy.py`
- `backend/tests/integration/test_grocy_label_rules.py`, `test_webhook_call_log.py`, `test_webhook_call_settlements.py`, `test_webhook_call_replay.py`
- `backend/tests/integration/api/test_print_rules_api.py`, `test_print_rules_tester.py`
- Rule 10: `backend/tests/integration/test_webhook_prints.py`

## Revisit when

A rule needs OR within one rule, a condition the fixed operators cannot express, or the two older webhooks need rules.

## References

- Supersedes ADR 0075: rules 1, 3, 6, 8 and 9 are narrowed to what the hub does, rule 10 is new.
- Issue #27; PR #535; spec `docs/superpowers/specs/2026-12-13-p3-print-inbox-design.md`
