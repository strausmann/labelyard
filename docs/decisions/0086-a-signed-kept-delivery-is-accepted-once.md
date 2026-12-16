<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0086 — A signed Kept delivery is accepted once

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** maintainer
- **Decision labels:** D77
- **Applies to:** `backend/app/integrations/kept/once.py`, `backend/app/inbox/idempotency.py`, the Kept label webhook route
- **Related:** 0047, 0074, 0075, 0085

## Decision

1. A delivery is identified by one canonical digest `D0`: the SHA-256 of `b"<t>." + raw body` of the first signed message that created it (never of the header text). The delivery id and every later signed message are aliases of `D0`; every unit row is scoped to `D0`, never to the delivery id.
2. A request that matches an existing delivery by either alias resumes that delivery whatever `Kept-Delivery` it carries, and runs only the units nobody has claimed. A final delivery answers `200 duplicate` with the first result's ids, print-now decisions included.
3. Reserve first: the state row and both aliases are created in one transaction; each effect unit (`park`, `print:<decision>:<copy>`) inserts its row under the unique key before the effect and finalises it after. A row is reserved while `job_ids` is `None` (decided from the Python value) and final once it is a list.
4. No row of a delivery is released once any unit row exists. A failure before an accepted effect releases that unit; anything after, a cancellation included, keeps it, so a crash can lose a label but never print twice. With no unit row, the state row and every alias that points at `D0` are removed. A release never follows a finalisation.
5. The state row stores the expected unit set, the rule-set version and a fingerprint of the resolved decisions (effective printer, default printer resolved). A partial delivery resumes only under both. Precedence, first match wins: complete (finalise, duplicate); no unit row (rewrite the plan, resume); version or fingerprint differs (`409 kept_rules_changed`); resume. "Complete" means every expected unit has a final row and none is reserved.
6. Finalisation requires a complete delivery and copies the ids to every alias that points at `D0`. Rows are stored with `settled_at` set and the stored outcome is mapped into `parked`, `merged` or `printed`.
7. In-process locks are load-bearing: the delivery-id hash and the digest, taken in sorted order before `prepare`, then a lock on the resolved `D0` in its own namespace, always last, held for the whole execution and removed when idle. The unique keys protect single inserts only, so exactly one worker process is supported (0047).
8. The delivery-id alias is bound to the print target: its key is the SHA-256 of the delivery id, a newline and `sha256("<location id>|<kind>|<target id>")`, so an id seen on the network cannot make a captured signed message of another target a repeat. The ids are read from the verified body and are not declared in the payload schema, so they are never stored; a body without them binds to its short code and an empty location. The delivery-id alias is recorded only when the request resolved by that id or created the delivery; the signed-message alias is recorded on every path that meets an existing delivery. `Kept-Delivery` is unsigned: a dedupe key, never authentication.

## Context

`Kept-Delivery` is not covered by the signature and Kept regenerates `sent_at` on every send, so neither the id nor the body alone identifies a print. A signed message captured within the 300-second window can be replayed under any id, and a crash can leave a delivery half done.

## Rejected alternatives

- Keying on the delivery id alone: a replay with a fresh id prints again.
- Keying on the body: Kept's own repeat (same id, new `sent_at`) prints again.
- Releasing everything on any failure: a retry would print the units that already happened a second time.
- Unique keys without locks: a delivery and its aliases are built over several statements and interleave.

## Consequences

- Residuals, accepted: distinct signed messages of one print are linked only by the unsigned id, so a withheld Try again replayed under a fresh id can print once more; an observer who can inject a request can suppress a repeat print of the same target within one delivery id's reach (a lost label, never a double print); a fully released original (refused before any unit, so no row exists) followed by a replay of the same bytes inside the window prints once, because the original printed nothing; a withheld valid message replayed with an unrelated delivery's id is linked only through its own digest; a genuine repeat refused at validation (`422 kept_label_invalid`, `kept_copies_too_many`) records no alias, but a captured copy of it carries the same bytes and is refused the same way.
- Every answer for an existing delivery follows the recording of its digest alias: `200 duplicate`, `429`, the `503`/`403`/`422` of `prepare` and both 409s. A delivery released after a known failure can be re-run once inside the window: the intended Try again.
- A crash can lose a label; it never prints twice.
- Every write to a delivery sets `settled_at` of its state row, aliases and unit rows, so the group is purged together, from its last activity.

## Enforced by

- `backend/tests/integration/test_kept_once_database.py` (every point, with a lock counter-test per concurrency claim)
- `backend/tests/unit/integrations/test_kept_once.py`

## Revisit when

The hub runs more than one worker process, or Kept signs the delivery id.

## References

- Issue #489; spec `docs/superpowers/specs/2026-12-15-p5a-kept-webhook-design.md`, section 6.3
