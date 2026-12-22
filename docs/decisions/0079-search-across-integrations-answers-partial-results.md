<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0079 — Search across integrations answers partial results as data

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** maintainer
- **Decision labels:** D70
- **Applies to:** `backend/app/services/search_service.py`, `GET /api/v1/lookup/search` in `backend/app/api/routes/lookup.py`, `AggregateSearch`, `SearchGroup` and `ExactHit` in `backend/app/schemas/lookup.py`, `KeptPlugin.search_until`, `WordLikePlugin` in `backend/app/integrations/base.py`, the access log's handling of typed text on the lookup routes
- **Related:** 0069, 0074

## Decision

1. `GET /api/v1/lookup/search?q=&limit=&apps=` (read scope) asks every configured integration that can search, in parallel, and answers `AggregateSearch(query_is_exact_id, exact, groups)`. `q` is 2 to 200 characters, `limit` 1 to 20 per integration (default 5), `apps` a comma list that limits the fan-out; an unknown app is 422 `integration_unknown_app`. The aggregate takes 2 characters at least; the per-integration listing keeps accepting a blank `q` (an item list needs it).
2. A slow, unreachable or broken integration is a group with a fixed `status` (`ok`, `unreachable`, `timeout`, `error`), never an error of the request. The answer is 200 even when every group failed. An unconfigured integration has no group.
3. Each integration has its own deadline (5 s) and the whole search one (8 s); both are injectable. An integration cut at its deadline is `timeout` with no hits; at the overall deadline the groups that finished are kept. Each plugin call takes a slot of the lookup gate (0069), and the aggregate counts as one request of its caller.
4. `total` is what the integration reports, not the length of `hits`. `more` is true when `total` is a lower bound (Kept pages by cursor and does not count): clients show "N+".
5. A multi-page search (Kept) runs under the per-integration deadline and answers the pages it has read as `timeout` with `more` true, never as an exact count.
6. **Exact match first.** When an integration recognises the text as one of its ids (`canonical_id`), that canonical form (not the typed text: `#12` is `12`, a label link its item id) is looked up; the item is an entry of `exact` (with its `app`), and its row leaves the group. The entry is the plugin's own search row when the search returned that item, else a hit built from the lookup (name and link). Several recognising integrations give several entries. The group of an integration with an exact match is listed first, the others in the order of the integration list.
7. The row and the exact hit are the same item when they carry the same `canonical_id` of the **resolved item** (the address its label carries) or when the row's `url` is the address of that label, not only the same hit `id`: a Kept `/t/<uuid>` link and the search row with the short code are one row, and Snipe-IT's row (id: the asset tag) and the number `12` are one asset. A plugin whose rows use another id than its lookup can add `RowIdentityPlugin.row_ids(label)`: Kept names `place:<uuid>` for a place resolved by its code (read from the code memo of the lookup; an evicted entry leaves the row in the group).
8. `query_is_exact_id` is true when at least one integration recognises the text, whether or not the item exists. A plugin declares the forms an ordinary word can also have with `WordLikePlugin.could_be_a_word` (default: none, every recognised form is an id): Kept's typed short codes, with or without the hyphen (`garage` and `hot-dog` fold to codes), and Snipe-IT's tag-shaped text. Such a text counts only when the item exists; the aggregate never branches on an integration's name. A link, a uuid, `loc:<id>`, `place:<id>` or digits are ids without a lookup.
9. A word-like text is looked up only when the search did not decide it. When the search answered in full and has a row with the id, that row is the exact hit; when it answered in full without one and the text is the canonical form itself, the text is a word and nothing is looked up (Kept reads are limited). A row of another id form (Kept's `place:<uuid>`: a place's row carries no code) is no evidence either. A text typed differently from its canonical form (`hot-dog` against `HOTDOG`), a failed search and a cut search still look up; a hyphenated or place-matching code-shaped word therefore costs one Kept lookup more than a plain word.
10. A recognised id whose lookup finds nothing or fails gives no exact hit; the group keeps its rows and its normal status, never a new error.
11. The query appears in no response body or log line. The access log hides `q` on every `/api/v1/lookup/` route and replaces the identifier of `/lookup/{app}/{id}` (and its `/image` and `/details`), of the Grocy battery and chore routes, of the label-link pages `/loc`, `/asset`, `/spool` and `/product`, of the browser pages `/lookup/{app}/{id}` and `/grocycode/{entity}/{id}` by `***`, and hides `ref` of `/api/v1/sheet-cells`.

## Context

One search field has to cover four integrations that answer at different speeds and fail independently; failing the whole answer for one slow upstream would make the search unusable. Ids that look like words (a Kept code, a Snipe-IT tag) must not turn every word into an "id".

## Rejected alternatives

- An HTTP error when an integration fails: the other groups would be lost.
- A hit `id` as the key for removing the exact row: Kept names one item by two forms.
- Reporting Kept's `len(hits)` as an exact total: it is a lower bound.
- Naming Kept and Snipe-IT in the aggregate to treat their words: a new integration could not declare the same without editing the service.
- Applying the 2-character minimum to the per-integration listing: the item list lists everything for a blank `q`.

## Consequences

- The group `total` does not count the row that moved to `exact`; "Show all" lists the exact item again, so its list can hold one more than the group's count. An exact hit built from the lookup was never counted and subtracts nothing.
- `exact` entries carry an `app` (an `ExactHit`), which a plain hit does not have.
- The access log hides typed and scanned text on the lookup routes; other routes keep their query strings. A new route that takes typed text in its path or query must be added to `access_log.py`.
- A probe of a word costs the integration no read beyond its search, and an id found by the search costs none either; the lookups of the search share the 8 slots of the lookup gate (`MAX_BATCH_LOOKUPS`) with print batches, so one search can occupy all of them for a moment.

## Enforced by

- `backend/tests/unit/services/test_search_service.py` (fan-out, deadlines, exact match, the word-like rule, lookups saved, totals, Kept and Snipe-IT rules)
- `backend/tests/unit/services/test_search_recognised_contract.py` (every recognised form of every lookup integration resolves with its canonical form)
- `backend/tests/integration/api/test_lookup_search_all.py` (scope, limits, no echo of the query, one request)
- `backend/tests/unit/observability/test_access_log.py` (`test_the_text_of_the_search_across_integrations_is_not_logged`, `test_typed_or_scanned_text_is_not_logged_on_the_lookup_routes`)

## Revisit when

An integration reports a real total across pages, or a fifth searchable integration is added.

## References

- #343; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md` section 5.3; ADR 0074 (search in more apps; none of its rules change).
