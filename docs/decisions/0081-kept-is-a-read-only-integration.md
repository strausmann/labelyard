<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0081 — Kept is a read-only integration

- **Status:** Superseded by 0100
- **Date:** 2026-12-15
- **Deciders:** maintainer
- **Decision labels:** D72
- **Applies to:** `backend/app/integrations/kept/` (plugin, codes), `integrations.kept.*` settings, `backend/app/settings_store/probes.py` (the `kept` probe), the `kept` entry of `backend/app/integrations/capabilities.py`, the Kept label links in `frontend/src/features/lookup/labelUrl.ts`
- **Related:** 0049, 0073, 0077, 0078

## Decision

1. Kept is an integration with the capabilities `lookup`, `search` and `details` (and a picture). The hub reads Kept's HTTP API with one personal token of scope `read`; every request it sends is a GET.
2. The hub writes nothing to Kept: no `labelPrinted` flag, no note, no move, no token or webhook set-up. The connection test reads (`GET /api/v1/locations`) and nothing else.
3. The token is a sealed secret, bound to the Kept address it was saved with and sent only to it (0049): a changed address requires entering the token again. It is never part of a response, a log line or an error text; only a one-way digest of it enters the key of the image cache.
4. Three kinds are printable and are told apart by the page Kept answers: a place, a container (a thing with `isContainer: true`) and a thing. A hit's id is the item's 6-character short code (a place without a known code is `place:<id>`); a label link `/l/<code>`, a thing link `/t/<id>` and a place link `/p/<id>` from any host name the same items, and the QR address of a label is `<web address>/l/<code>`, and without a web address no label is printed (the base address is often internal and does not open on a phone).
5. Kept exposes no person field to the hub (no owner, borrower or lender): the plugin reads none, so the item details carry no person fact and Kept has no person-names switch in 1.9.0.
6. A picture is the thumbnail address Kept answers, taken only when it lies under the configured address (`/f/<token>`); a signed address on another host gives no picture (0078).

## Context

This builds on the milestone decision that the hub writes nothing back to the apps (issue #173). The maintainer wants Kept labels printed from the hub (Kept to Labelyard to printer). Kept's pages also name who owns or has borrowed an item, which the hub neither needs nor may hold; and the hub's apps are read-only, so a token that can write would be a hazard without a use.

## Rejected alternatives

- A token with write scope, to mark labels as printed: a leaked token could then change the inventory.
- Resolving a short code through Kept's scan endpoint: it is a POST; a read-only client sends only GETs, and the search finds the same item.
- Hit ids by thing id: the code is what is printed and scanned, so a hit and a scan name an item the same way.

## Consequences

- The "printed" state of a label stays unknown to Kept until Kept has its own Labelyard integration.
- A search row of Kept carries no brand or model, so a hit shows kind, name, place path, tags and state; the item page shows brand and model.
- Kept stored on an object store (signed addresses on another host) shows no pictures.

## Enforced by

- `backend/tests/unit/integrations/test_kept_plugin.py::test_kept_receives_only_get_requests` (the fake Kept fails on any other method) and `::test_details_have_no_person_fields`
- `backend/tests/unit/test_kept_settings.py` (sealed token, address change, probe) and `backend/tests/unit/integrations/test_kept_plugin.py::test_token_never_in_errors_logs_or_responses`
- `backend/tests/unit/integrations/test_capabilities.py` (the `kept` entry agrees with the lists)

## Revisit when

Kept offers a read endpoint for a label's printed state, or an integration of its own that marks labels printed.

## References

- Issue #173; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 9
