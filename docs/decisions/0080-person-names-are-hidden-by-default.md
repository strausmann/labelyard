<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0080 — Person names from integrations are hidden unless an admin turns them on per integration

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** maintainer
- **Decision labels:** D71
- **Applies to:** `GET /api/v1/lookup/{app}/{id}/details` in `backend/app/api/routes/lookup.py`, `AppLookupService.details`, `backend/app/integrations/details.py` (`RawField`, `build_fields`), `DetailsPlugin.person_fact_keys`, `SnipeITPlugin.details` and `SnipeITPlugin.search`, the setting `integrations.<app>.show_person_names` and `person_switch_key` in `backend/app/settings_store/registry.py`, `ItemDetails.restricted`, `Fact.person`
- **Related:** 0049, 0070, 0081

## Decision

1. A plugin declares the facts that name a person in `person_fact_keys` and marks them `person: true`. Only an integration that declares one has a switch: `integrations.<app>.show_person_names`, a boolean, default `false`, an ordinary admin-only setting (0049) with no environment variable. In 1.9.0 that is Snipe-IT's "assigned to" alone; Kept declares none (0081).
2. The switch is enforced in the plugin projection, on the server. With it off the plugin does not read the person value from the upstream answer: the details answer keeps the row with `value: null` and lists its key in `restricted`, so the item page can show a masked row and one sentence. An item without a person has no row and nothing in `restricted`. `build_fields` masks every `person: true` row as a second layer.
3. With the switch off a person's name appears in no answer, log line, error text or stored record: details, search hits, group facts and exact hits of the search across integrations, labels and inbox snapshots, rule properties and the webhook call log. Facts that are not personal (an asset's status, such as "Deployed") stay.
4. With the switch off a person's name also does not find items. Snipe-IT's own search matches the assignee; a row whose text matches only a person field is left out, and the total of such a page ends at what the page shows instead of counting rows nobody may see.
5. The switch is not retroactive: nothing personal is stored while it is off, so turning it on rewrites nothing and turning it off needs no purge.
6. A guard builds every lookup DTO and the P5 surfaces from invented upstreams that carry a canary person and fails if the canary appears with the switch off, if a lookup route answers a model no builder produces, or if a plugin returns a person fact without a switch or outside `person_fact_keys`.

## Context

The item details page (#244) and the search across integrations (#343) show what the connected apps know about an item. Some apps know who has it. A label printer hub needs the item, not the person, and an admin decides whether names may be shown at all (milestone decision D10 of the 1.9.0 design). A hub that never stores the names keeps the decision cheap to reverse.

## Rejected alternatives

- Hide names in the web UI only: the API, logs and the inbox would still carry them.
- One global switch for every integration: an admin who trusts one app's data cannot trust all of them.
- Read names and mask them afterwards only: a later field or log line would leak them; the plugin does not read them at all.
- Keep person-only search matches with the switch off: a name typed into search would still reveal what the person has.

## Consequences

- The details answer carries `restricted`; a client that sees a key there shows a masked row.
- A search for a person's name in Snipe-IT finds nothing with the switch off, and a page with a person-only row ends there (its total is not the upstream's).
- A new integration with a person field needs a `person_fact_keys` entry, a switch setting and a builder in the guard; the guard fails until all three exist.

## Enforced by

- `backend/tests/integration/api/test_person_names_guard.py` (`test_canary_never_appears_with_switch_off`, `test_kept_canary_never_appears_anywhere`, `test_person_fact_without_switch_fails`, `test_every_lookup_dto_is_registered_with_the_guard`)
- `backend/tests/unit/integrations/test_snipeit_details.py` (`test_assigned_to_masked_when_switch_off`, `test_person_value_never_read_with_switch_off`, `test_person_name_does_not_find_assets_with_switch_off`)
- `backend/tests/unit/integrations/test_details_build_fields.py`

## Revisit when

An integration needs a person shown to some users but not others (a per-role rule instead of a per-integration switch), or Snipe-IT gains a search that can exclude person fields upstream.

## References

- https://github.com/strausmann/labelyard/issues/244
- https://github.com/strausmann/labelyard/issues/343
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 6.2
