<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0100 — Kept is a read-only integration, and a Kept label needs the web address only when it carries it

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** maintainer
- **Decision labels:** D72, D91
- **Applies to:** `backend/app/integrations/kept/`, `integrations.kept.*` settings, `backend/app/settings_store/probes.py` (the `kept` probe), the `kept` entry of `backend/app/integrations/capabilities.py`, `frontend/src/features/lookup/labelUrl.ts`
- **Supersedes:** 0081
- **Related:** 0049, 0073, 0077, 0090, 0099

## Decision

1. Kept is an integration with the capabilities `lookup`, `search` and `details` (and a picture). The hub reads Kept's HTTP API with one personal token of scope `read`; every request it sends is a GET.
2. The hub writes nothing to Kept: no `labelPrinted` flag, no note, no move, no token or webhook set-up. The connection test reads (`GET /api/v1/locations`) and nothing else.
3. The token is a sealed secret, bound to the Kept address it was saved with and sent only to it (0049): a changed address requires entering the token again. It is never part of a response, a log line or an error text; only a one-way digest of it enters the key of the image cache.
4. Three kinds are printable and are told apart by the page Kept answers: a place, a container (a thing with `isContainer: true`) and a thing. A hit's id is the item's 6-character short code (a place without a known code is `place:<id>`); the links `/l/<code>`, `/t/<id>` and `/p/<id>` from any host name the same items.
5. D91 — the address in a label's QR code is `<configured web address>/l/<code>` (the item's page path when it has no code). Whether a label needs it is decided by the variant that prints (0090): without a web address a label that carries the address is refused, a label with the bare code or with text only prints.
6. Kept exposes no person field to the hub (no owner, borrower or lender): the plugin reads none, so item details carry no person fact and Kept has no person-names switch.
7. A picture is the thumbnail address Kept answers, taken only when it lies under the configured address (`/f/<token>`); a signed address on another host gives no picture (0099).

## Context

The hub writes nothing back to the apps (#173). Kept's pages also name who owns or has borrowed an item, which the hub neither needs nor may hold, and a token that can write would be a hazard without a use. The base address is often internal and does not open on a phone, hence the separate web address.

## Rejected alternatives

- A token with write scope, to mark labels as printed: a leaked token could then change the inventory.
- Resolving a short code through Kept's scan endpoint: it is a POST; the search finds the same item.
- Hit ids by thing id: the code is what is printed and scanned.
- Refusing every Kept label without a web address: a narrow tape label carries no address at all.

## Consequences

- The "printed" state of a label stays unknown to Kept until Kept has its own Labelyard integration.
- A search row carries no brand or model; the item page shows them.
- Kept stored on an object store (signed addresses on another host) shows no pictures.

## Enforced by

- `backend/tests/unit/integrations/test_kept_plugin.py::test_kept_receives_only_get_requests`, `::test_details_have_no_person_fields`, `::test_token_never_in_errors_logs_or_responses`
- `backend/tests/unit/test_kept_settings.py`
- `backend/tests/unit/integrations/test_capabilities.py`
- `backend/tests/integration/test_kept_print_without_web_address.py` (rule 5)

## Revisit when

Kept offers a read endpoint for a label's printed state, or an integration of its own that marks labels printed.

## References

- Supersedes ADR 0081: rule 4 changes, the rest is carried over.
- Issue #173; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 9
