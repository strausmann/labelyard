<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0074 — Items are found by list, search, scan or ID and collected in a server-side print inbox that every device and other apps share

- **Status:** Accepted
- **Date:** 2026-12-14
- **Deciders:** maintainer
- **Decision labels:** D64
- **Applies to:** `backend/app/inbox/`, `backend/app/api/routes/inbox*.py`, `backend/app/models/inbox.py`, `backend/app/api/routes/lookup.py`, `backend/app/integrations/spoolman/plugin.py` (`search`), `frontend/src/features/inbox/`, `frontend/src/features/lookup/`, `frontend/src/features/integrations/ItemList.tsx`, `frontend/src/shell/CartButton.tsx`
- **Supersedes:** 0046
- **Related:** 0053, 0059, 0075, 0076

## Decision

**Ways to an item** (unchanged from 0046 items 1–6).

1. An integration is reached by free-text search over a list, by scan or by typing its ID; `GET /api/v1/lookup/{app}` lists and searches where a plugin implements search (Spoolman), with the limits, scan reuse and messages of 0046 items 2–6.

**The print inbox.**

2. The cart is the hub's print inbox: one inbox per hub, stored on the server, the same list on every device; other apps add to it with an API key. The page is called "Print inbox" ("Druck-Eingang"); `/cart` redirects to `/inbox`.
3. A line holds label data (with a snapshot of the item, clipped to the label bounds) or an image. A client-supplied snapshot or QR payload is never stored for an integration line; if the source does not answer, only display fields are kept and the line is marked incomplete and refreshable.
4. Freshness is a hub setting: `snapshot`, `fresh` or `fresh_with_fallback` (default). A line printed from its snapshot is flagged in the job. "Refresh data" re-looks up lines without changing them; changes are accepted or kept per line, guarded by a version token.
5. Limits: 500 labels counting copies; lines expire after 30 days (setting) with a warning before and a notice after, never silently; adds are idempotent per key and caller.
6. Selection is per device and never stored. Lines leave the inbox only when the hub accepted their print; a partly placed line keeps its unplaced copies. Lines being printed are claimed in the database; a claimed line is not merged into, changed or expired.
7. Read access may add to and select in the inbox, never print, change or remove (see 0076 for the `inbox` scope that may only add). `GET /inbox` shows each line's `intended_printer_id` to every read credential: an id, not a name.
8. Printing keeps 0046's batch semantics: one tape run per print, the whole selection validated and refused as one, the chosen QL layout (direction, arrangement) applied as on `/batch`. Page printers print the selection onto a scanned or chosen sheet.
9. Before printing, lines are checked and previewed from their stored snapshot without a lookup; read callers see a stand-in code, never the hub's internal address (0033).
10. Existing local carts are imported once on first load; refused lines stay local until the person tries again or discards them.

## Context

The browser-local cart of 0046 could not be shared between phone and desktop, and other apps (Grocy after a shopping scan, later Kept and the label-printer add-on) need a place to park labels until a sheet is loaded or a person decides.

## Rejected alternatives

- Keeping the cart browser-local: no sharing between devices, no place for webhook deliveries.
- One inbox per user: the hub has no user model for API keys; one shared inbox matches how a household prints.
- Storing selection on the server: two people selecting at once would overwrite each other.

## Consequences

- The cart follows a person to every device; other apps can deliver labels without printing them.
- The hub holds label data for up to 30 days; expiry, limits and idempotency are server work.
- 0046's statement "server-side cart: more surface than one browser needs" no longer holds.

## Enforced by

- `backend/tests/integration/api/test_inbox_*.py` (add, read, change, refresh, preview, print tape and sheet, import), `backend/tests/unit/inbox/`
- `frontend/src/features/inbox/*.test.tsx`
- `frontend/e2e/inbox.spec.ts`

## Revisit when

A user model per person is introduced, or the 500-label limit is reached in normal use.

## References

- #27; PR #535; spec `docs/superpowers/specs/2026-12-13-p3-print-inbox-design.md`; supersedes 0046, which holds the history of items 1–6, 7, 9, 12, 13.
