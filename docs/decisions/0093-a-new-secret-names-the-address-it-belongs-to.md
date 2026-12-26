<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0093 — A new secret names the address it belongs to

- **Status:** Accepted
- **Date:** 2026-12-26
- **Deciders:** Björn Strausmann
- **Decision labels:** D84
- **Applies to:** `PUT /api/v1/settings`, the integration test route, `backend/app/settings_store/`, the connection forms of the web UI
- **Related:** 0049, 0083

## Decision

1. A request that sets a secret of an integration carries the integration's address in the same request. Without it the answer is `422 secret_address_required`; nothing is stored and nothing is sent.
2. The address is not asked for when the secret is cleared, when the container sets the address, or when the integration has no address yet (`url_required_for_secret` says that).
3. The web UI always sends the address the person sees together with a typed secret, for Save and for Test.

## Context

A secret is bound to the address stored when it is saved (0049). A form showed one address while another admin had already stored a different one, so a new secret could go to an address its owner never saw.

## Rejected alternatives

- Accept the secret alone and bind it to the stored address: the hub cannot know which address the sender saw.
- A version number of the form: protects the page only, not an API caller.

## Consequences

- An API caller that rotates a secret sends the address with it. 1.8.x accepted the secret alone; the upgrade page says so.

## Enforced by

- `backend/tests/integration/api/test_settings_secret_address.py`
- `frontend/src/features/settings/integrations/ConnectionTab.guards.test.tsx`

## Revisit when

- Settings of one integration get a resource of their own with a version.

## References

- #558
