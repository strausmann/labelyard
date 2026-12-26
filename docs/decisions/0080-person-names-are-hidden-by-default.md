<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0080 — Person names from integrations are hidden unless an admin turns them on per integration

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** maintainer
- **Decision labels:** D71
- **Applies to:** `GET /api/v1/lookup/grocy/chores/{id}` (`GrocyChoreResult.restricted`, `GrocyPlugin.chore`), `GET /api/v1/lookup/{app}/{id}/details` in `backend/app/api/routes/lookup.py`, `AppLookupService.details`, `backend/app/integrations/details.py` (`RawField`, `build_fields`), `DetailsPlugin.person_fact_keys`, `SnipeITPlugin.details` and `SnipeITPlugin.search`, the setting `integrations.<app>.show_person_names` and `person_switch_key` in `backend/app/settings_store/registry.py`, `ItemDetails.restricted`, `Fact.person`
- **Related:** 0049, 0070, 0081

## Decision

1. A plugin declares the facts that name a person in `person_fact_keys` and marks them `person: true`. Only an integration that declares one has a switch: `integrations.<app>.show_person_names`, a boolean, default `false`, an ordinary admin-only setting (0049) with no environment variable. In 1.9.0 these are Snipe-IT's "assigned to" and the assigned user of a Grocy chore (`GET /api/v1/lookup/grocy/chores/{id}`, which the `/grocycode/chore/<id>` page shows; maintainer decision 2026-12-22); Kept declares none (0081).
2. The switch is enforced in the plugin projection, on the server. With it off the plugin does not read the person value from the upstream answer: the details answer keeps the row with `value: null` and lists its key in `restricted`, so the item page can show a masked row and one sentence. An item without a person has no row and nothing in `restricted`. `build_fields` masks every `person: true` row as a second layer.
3. With the switch off a person's name appears in no answer, log line, error text or stored record: details, search hits, group facts and exact hits of the search across integrations, labels and inbox snapshots, rule properties and the webhook call log. Facts that are not personal (an asset's status, such as "Deployed") stay.
4. With the switch off a person's name also does not find items: a search matches only fields that cannot hold a person. Snipe-IT's global search also matches the assignee, so the hub asks assets with Snipe-IT's field `filter` (`filter_operator=or`) on the non-person catalogue and place fields `asset_tag`, `name`, `serial`, `model`, `model_number`, `manufacturer`, `category`, `status_label`, `location`, `rtd_location`, `company` and `supplier`, and never on notes, custom fields, order number, `assigned_to` or `created_by`. It asks locations with `search=` and matches them on name and address. Text is one phrase, in one field, for assets and locations alike. Snipe-IT reads a leading `!`, `not:`, `is_not:` or `is:` as an operator and `%`/`_` as wildcards, so the hub strips a leading operator from the text it sends and checks every returned row literally (folded) on the same fields; the original text is what must occur. Both kinds are read up to 200 rows each (`truncated` beyond them) and the one list is the matching locations followed by the matching assets: `total` is its length, the same on every page, and the read is kept for 30 seconds so the pages of one search cost one read. A row that does not name the text in a safe field is left out (fail closed: an older Snipe-IT that ignores the filter shows fewer rows, never a person's). The behaviour was verified on Snipe-IT v8.8.7 only; the read tolerates a lower page limit and is cut (`truncated`) after eight reads per kind. With the switch on and for a blank query, Snipe-IT's own search and total apply.
5. The switch is not retroactive: nothing personal is stored while it is off, so turning it on rewrites nothing and turning it off needs no purge.
6. A guard builds every lookup DTO and the P5 surfaces (rule properties, rule preview, the call-log projection of every recorded webhook route) from invented upstreams in which every row carries a canary person, and fails if any part of the person (first name, last name, user name, mail) appears with the switch off, if a route of the hub answers a model holding lookup data that no builder produces and no listed builder stands for, or if a plugin returns a person fact without a switch or outside `person_fact_keys`.
7. The hub hides the fields it knows name a person. It does not interpret free text a sender chose to send: a Kept delivery's `params`, `tags`, `name`, `path` and `location` are rule properties as sent (the call log stores only declared fields, so not the entries of `params`). A Spoolman spool's comment and extra fields, free text people write names into, are not read into the details or matched by the search.
8. Money is a typed amount; Snipe-IT's asset answer carries no currency (a location has one), so an asset's purchase cost is a plain amount without a currency.

## Context

The item details page (#244) and the search across integrations (#343) show what the connected apps know about an item. Some apps know who has it. A label printer hub needs the item, not the person, and an admin decides whether names may be shown at all (milestone decision D10 of the 1.9.0 design). A hub that never stores the names keeps the decision cheap to reverse.

## Rejected alternatives

- Hide names in the web UI only: the API, logs and the inbox would still carry them.
- One global switch for every integration: an admin who trusts one app's data cannot trust all of them.
- Read names and mask them afterwards only: a later field or log line would leak them; the plugin does not read them at all.
- Keep person-only search matches with the switch off: a name typed into search would still reveal what the person has.
- Undo Snipe-IT's global search by comparing the text with the person fields: Snipe-IT splits words, folds accents and matches relations the hub cannot see, so such a check misses rows and leaves totals that differ per page.

## Consequences

- The details answer carries `restricted`; a client that sees a key there shows a masked row.
- With the switch off a Snipe-IT search finds assets by tag, name, serial, model, model number, manufacturer, category, status, location, default location, company or supplier (not by notes, custom fields or order number) and locations by name and address, as one phrase in one field; words spread over several fields no longer match.
- A Grocy chore answers `assigned_to: null` and `restricted: ["assigned_to"]` while the Grocy switch is off.
- A new integration with a person field needs a `person_fact_keys` entry, a switch setting and a builder in the guard; the guard fails until all three exist.

## Enforced by

- `backend/tests/integration/api/test_person_names_guard.py` (`test_canary_never_appears_with_switch_off`, `test_kept_canary_never_appears_anywhere`, `test_the_guard_sees_each_part_of_the_person`, `test_person_fact_without_switch_fails`, `test_every_lookup_dto_is_registered_with_the_guard`, `test_every_route_with_lookup_data_is_built_or_stood_for`, `test_text_a_sender_puts_in_params_is_kept_as_sent`)
- `backend/tests/unit/integrations/test_snipeit_details.py` (`test_assigned_to_masked_when_switch_off`, `test_person_value_never_read_with_switch_off`, `test_person_name_finds_nothing_with_switch_off`, `test_totals_are_the_same_on_every_page_with_switch_off`, `test_an_upstream_that_ignores_the_filter_fails_closed`, `test_typed_text_never_becomes_a_snipe_it_operator`, `test_wildcards_cannot_widen_the_result`, `test_the_filter_names_exactly_the_safe_keys_and_never_a_person_key`)
- `backend/tests/unit/integrations/test_grocy_plugin.py` (`test_chore_assigned_user_hidden_by_default`, `test_chore_assigned_user_never_read_with_switch_off`)
- `backend/tests/unit/integrations/test_details_build_fields.py`

## Revisit when

An integration needs a person shown to some users but not others (a per-role rule instead of a per-integration switch), or Snipe-IT gains a search that can exclude person fields upstream.

## References

- https://github.com/strausmann/labelyard/issues/244
- https://github.com/strausmann/labelyard/issues/343
- `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md`, section 6.2
