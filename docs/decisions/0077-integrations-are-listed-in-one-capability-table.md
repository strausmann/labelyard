<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0077 — Integrations are listed in one capability table

- **Status:** Accepted
- **Date:** 2026-12-15
- **Deciders:** maintainer
- **Decision labels:** D68
- **Applies to:** `backend/app/integrations/capabilities.py`, `backend/app/integrations/base.py`, `backend/app/api/routes/info.py`, `backend/app/api/routes/lookup.py`, `backend/app/schemas/info.py`, `backend/app/schemas/lookup.py`, `backend/app/settings_store/registry.py`, `backend/app/inbox/sources.py`
- **Related:** 0074

## Decision

1. `CAPABILITIES` in `integrations/capabilities.py` is the one list of integrations the hub knows, in the order the web UI shows them. Each entry has four flags: `lookup`, `search`, `details`, `asn`.
2. `LOOKUP_APPS` (the entries with `lookup`) is the list of `app` values the lookup routes accept. Paperless is in the table with `asn` only: it is not a lookup app and not a plugin.
3. The static `Literal` types of the lookup route, the lookup schemas and `/info` stay hand-written (a `Literal` built at import time does not type-check). A parametrised guard test compares each of them, and `INTEGRATIONS` in `info.py` and in the settings registry, with the table and names the list that drifted; separate tests check that the keys of `RULE_SOURCES` are lookup apps and that every lookup app has a plugin class whose protocols are checked.
4. A `search` or `details` flag is true exactly when the registered plugin satisfies `SearchablePlugin` or `DetailsPlugin`; a guard test checks it per plugin.

## Context

The same list of app names was kept by hand in six places (route type, two schemas, `/info`, settings registry, inbox rule sources). A new integration (Kept, Paperless numbering) would have to touch each, and a missed one fails silently, in the UI.

## Rejected alternatives

- Derive every list from the plugin entry points at import time: the types cannot follow, and Paperless is not a plugin.
- Keep hard-coding each list: they drift, as the Paperless gap in `/info` showed.

## Consequences

- Adding an integration is one table row plus its plugin; the guard test names every list that was missed.
- The `Literal` types still need a manual edit, caught at test time, not at runtime.
- The web UI can switch on flags instead of on app names.
- Optional abilities are separate runtime-checkable protocols (`DetailsPlugin`, `ImagePlugin`, `ImageTargetPlugin`, `RecognisingPlugin`); a plugin implements only what it can do, and its flags follow from that.
- `/info` reports the four flags per integration and builds `features` per request, not from a module constant; `searchable` stays for compatibility and equals `search`.

## Enforced by

- `backend/tests/unit/integrations/test_capabilities.py::test_hardcoded_app_lists_agree_with_capabilities`, `::test_rule_sources_are_lookup_apps`, `::test_every_lookup_app_has_a_plugin_class_to_check`, `::test_flags_match_plugin_protocols`, `::test_paperless_is_asn_only`
- `backend/tests/integration/api/test_info.py`

## Revisit when

A second source of integrations appears that cannot be listed in the table (a third-party plugin that must show up in `/info` without a code change).

## References

- Spec: `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, sections 5 and 7
