<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0079 — Search across integrations answers partial results as data

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** maintainer
- **Decision labels:** D70
- **Applies to:** `backend/app/services/search_service.py`, `GET /api/v1/lookup/search` in `backend/app/api/routes/lookup.py`, `AggregateSearch`, `SearchGroup` and `ExactHit` in `backend/app/schemas/lookup.py`, `KeptPlugin.search_until`, the access log's handling of `q` on that path
- **Related:** 0069, 0074

## Decision

1. `GET /api/v1/lookup/search?q=&limit=&apps=` (read scope) asks every configured integration that can search, in parallel, and answers `AggregateSearch(query_is_exact_id, exact, groups)`. `q` is 2 to 200 characters, `limit` 1 to 20 per integration (default 5), `apps` a comma list that limits the fan-out; an unknown app is 422 `integration_unknown_app`. The aggregate takes 2 characters at least; the per-integration listing keeps accepting a blank `q` (an item list needs it).
2. A slow, unreachable or broken integration is a group with a fixed `status` (`ok`, `unreachable`, `timeout`, `error`), never an error of the request. The answer is 200 even when every group failed. An unconfigured integration has no group.
3. Each integration has its own deadline (5 s) and the whole search one (8 s); both are injectable. An integration cut at its deadline is `timeout` with no hits; at the overall deadline the groups that finished are kept. Each plugin call takes a slot of the lookup gate (0069), and the aggregate counts as one request of its caller.
4. `total` is what the integration reports, not the length of `hits`. `more` is true when `total` is a lower bound (Kept pages by cursor and does not count): clients show "N+".
5. A multi-page search (Kept) runs under the per-integration deadline and answers the pages it has read as `timeout` with `more` true, never as an exact count.
6. **Exact match first.** When an integration recognises the text as one of its ids (`canonical_id`), it is looked up; the item is an entry of `exact` (with its `app`), and its row leaves the group. The entry is the plugin's own search row when the search returned that item, else a hit built from the lookup (name and link). Several recognising integrations give several entries. The group of an integration with an exact match is listed first, the others in the order of the integration list.
7. The row and the exact hit are the same item when they carry the same `canonical_id` of the **resolved item** (the address its label carries), not the same hit `id`: a Kept `/t/<uuid>` link and the search row with the short code are one row.
8. `query_is_exact_id` is true when at least one integration recognises the text, whether or not the item exists. A recognition that an ordinary word also satisfies counts only when the lookup resolves: a bare six-character token for Kept (any word of Kept's code alphabet, such as `garage`, folds to a short code) and a plain word for Snipe-IT (any asset-tag character set). A link, `loc:<id>` or digits are ids without a lookup.
9. A recognised id whose lookup finds nothing or fails gives no exact hit; the group keeps its rows and its normal status, never a new error.
10. The query appears in no response body, log line or access-log line of this path.

## Context

One search field has to cover four integrations that answer at different speeds and fail independently; failing the whole answer for one slow upstream would make the search unusable. Ids that look like words (a Kept code, a Snipe-IT tag) must not turn every word into an "id".

## Rejected alternatives

- An HTTP error when an integration fails: the other groups would be lost.
- A hit `id` as the key for removing the exact row: Kept names one item by two forms.
- Reporting Kept's `len(hits)` as an exact total: it is a lower bound.
- Applying the 2-character minimum to the per-integration listing: the item list lists everything for a blank `q`.

## Consequences

- The group `total` still counts the exact hit that left the group; "Show all" lists it again.
- `exact` entries carry an `app` (an `ExactHit`), which a plain hit does not have.
- The access log hides the `q` value of this path; other routes keep their query strings.

## Enforced by

- `backend/tests/unit/services/test_search_service.py` (fan-out, deadlines, exact match, Kept and Snipe-IT rules)
- `backend/tests/integration/api/test_lookup_search_all.py` (scope, limits, no echo of the query, one request)
- `backend/tests/unit/observability/test_access_log.py::test_the_text_of_the_search_across_integrations_is_not_logged`

## Revisit when

An integration reports a real total across pages, or a fifth searchable integration is added.

## References

- #343; spec `docs/superpowers/specs/2026-12-15-p4-integration-layer-design.md` section 5.3; ADR 0074 (search in more apps; none of its rules change).
