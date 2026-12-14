<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0076 — API keys gain the lowest scope `inbox`, which may only add labels to the print inbox

- **Status:** Accepted
- **Date:** 2026-12-14
- **Deciders:** maintainer
- **Decision labels:** D66
- **Applies to:** `backend/app/auth/dependencies.py`, `backend/app/api/routes/inbox.py`, `frontend/src/features/settings/AccessKeys.tsx`
- **Related:** 0074, 0059

## Decision

1. The scope chain is `admin > print > read > inbox`; a key's effective scope is its strongest listed scope.
2. An `inbox` key may call `POST /api/v1/inbox/items` and nothing else: no reading, no printing, no settings, no event stream.
3. An `inbox` key cannot sign in to the browser (refused like other keys below the browser minimum); sessions and their schema are unchanged.
4. Read keys and read sessions keep their rights and may also add to and select in the inbox; they never print, change or remove lines.
5. Every scope comparison fails closed for an unknown scope.

## Context

Apps that deliver labels (Grocy, Kept, the label-printer add-on) need to park labels without being able to read stored items or print. The existing lowest scope `read` exposes too much for such a key.

## Rejected alternatives

- Using `read` for delivering apps: exposes the inbox, items and job history.
- A capability set per key instead of a chain: a larger change to sessions and every route for one new right.

## Consequences

- A leaked delivery key can only add lines, bounded by the inbox limits and idempotency.

## Enforced by

- `backend/tests/unit/auth/test_scope_fail_closed.py`; `backend/tests/unit/api/test_route_auth_coverage_guardrail.py`; `backend/tests/integration/api/test_inbox_add.py`

## Revisit when

A key needs a right that is not a prefix of the chain.

## References

- #27; PR #535; spec section 13.1 and builder's call B41
