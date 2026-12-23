<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 1.9.0 P4: the integration layer

- **Date:** 2026-12-15
- **Status:** design; mockups approved by the maintainer on 2026-12-15 (`docs/designs/1.9.0/p4-*.html`, draft PR #540). ADRs (section 15) gate the merges.
- **Milestone:** [1.9.0](https://github.com/strausmann/labelyard/milestone/9), package **P4**: #28, #244, #242, #236, #343, #173, and #151 (the milestone design lists #151 under P7; the P4 mockups and this design carry it, so P7 keeps #473, #437, #333).
- **Builds on:** [`2026-12-09-milestone-1.9.0-design.md`](2026-12-09-milestone-1.9.0-design.md) (D2, D10, D12, D19, D25, section 7), [`2026-12-12-p2-integration-settings-design.md`](2026-12-12-p2-integration-settings-design.md) (a settings page per integration), [`2026-12-13-p3-print-inbox-design.md`](2026-12-13-p3-print-inbox-design.md) (inbox, rule sources), ADR 0033 (public links), 0046/0074 (find, cart, inbox), 0049 (sealed settings), 0053/0054 (sheet archive and cells), 0075, 0076.
- **Decision labels:** `D2`, `D8`, `D10`, `D12`, `D19`, `D25` in this document are the decisions of the milestone design (`2026-12-09-milestone-1.9.0-design.md`), not rows of `docs/decisions/register.md` (where the same labels mean other decisions). ADRs, register rows and code comments cite only the public register labels (D68 onward for P4) and write the milestone labels as "milestone decision D10".
- **Code names:** the plugin code lives in `backend/app/integrations/` (not `plugins/`); the contract is `IntegrationPlugin` and the optional `SearchablePlugin` in `base.py`.

## 1. Intent

Today a person must already know an item's ID to print its label: only Spoolman can be listed, nothing shows a picture or the facts that tell two similar items apart, a scanned Snipe-IT location code answers "Not found", Kept and Paperless are not integrations at all, and the Paperless ASN label job does not exist.

P4 makes the hub a place where you **find** things in the connected apps, **recognise** the right one before printing, and print the two label families that need an integration of their own: Kept labels and Paperless ASN labels. Everything stays read-only towards the apps (D2, D19).

## 2. Goals, non-goals, anti-goals

**Goals**

1. Free-text search in every searchable integration, from the integration page ("Search or enter an ID") and from one search across all integrations. [#242, #343]
2. An item page that shows the facts of the item and its picture, so the right object is confirmed before printing. [#244, #28]
3. Person names (for Snipe-IT: "assigned to") are hidden unless an admin switches them on per integration. [D10]
4. A scanned Snipe-IT location code lists the location's assets and sub-locations and prints from that list. [#236]
5. Kept joins as an integration: containers, places and things are found and printed; the agreed container label is produced without manual mapping. [#173, D2]
6. Paperless joins as an ASN label job on numbered sheets, never printing a number twice. [#151, D19]

**Non-goals**

- Any write to Kept, Snipe-IT, Grocy, Spoolman or Paperless (D2, D8 stays in P5). Kept's `labelPrinted` flag stays untouched.
- The Kept webhook (P5, #489). P4 only adds the Kept API read access.
- Fix of the backend `loc:<code>` resolve of #236: it is done in its own PR (#541). This design only specifies what #541 leaves open (section 8).
- A central search index or cache of integration data.
- Reading Paperless document content, titles or correspondents; Paperless as a lookup plugin: no `lookup`, no item page, no details and no search in P4 (builder's call, 2026-12-15).
- A bulk "Mark selected lost" for stale ASN numbers (not in #151, not drawn; builder may add it as a follow-up issue).
- Layout catalogue entries beyond the Kept container label (P6 owns the catalogue; Kept place and thing labels use content types that exist today).

**Anti-goals**

- The browser, any response, log line or error message carrying an integration's address, token or key.
- A person's name appearing anywhere while the D10 switch of that integration is off: details, search hits, group summaries, logs, error texts, the inbox snapshot.
- The image proxy becoming a way to make the hub fetch an arbitrary URL.
- A number printed twice, or a number released while its old label may still exist.
- An update to 1.9.0 changing what an existing installation prints.

## 3. Constraints

Public repository: English prose, no real hostnames, addresses or personal data in code, docs, tests, fixtures or issues (recorded upstream responses are made up). The owner side writes the ADRs: the project owner, and Claude and its workers in the owner's own projects once the owner has decided (spec 15; rule 2 of the ADR rules); only a contributor never writes one. Full test suite only in CI. Every mutation path is tested with happy, upstream-error and network-error cases, and every regression test is run once against the unfixed code. One Alembic chain, migrations in package order. `frontend/src/api/schema.gen.ts` regenerated after each API change. Hardware results go into `docs/learnings/print-feasibility.md`.

## 4. What exists today (milestone branch, after P2 and P3)

- `SearchablePlugin.search(query, *, offset, limit) -> SearchHits` is implemented by Spoolman only; route `GET /api/v1/lookup/{app}?q=&page=&page_size=` answers a `LookupPage` of `LookupHit` (`id`, `name`, `url`, `detail`, `location`, `remaining_g`, `colors`) or 404 `integration_search_unsupported`; `/info` reports `searchable` per integration.
- Hard-coded lists of the three apps: `AppLiteral` (`routes/lookup.py`), the `Literal` in `schemas/lookup.py` (`LookupResult.app`, `LookupPage.app`), `INTEGRATIONS` (`routes/info.py`), `LOOKUP_APPS` (`frontend/src/features/lookup/apps.ts`). The settings registry already knows `paperless` (`INTEGRATIONS` in `settings_store/registry.py`, probe `/api/documents/?page_size=1`), and `INTEGRATION_TABS` (frontend settings) lists it with a connection tab only; there is no capability model yet.
- `lookup(identifier) -> LabelData` is the one read path; `LookupResult.extra` carries free-form extras; links are rebased to the web address (`integrations/links.py`, ADR 0033).
- Sheets: sheet types (`allow_qr` per type), numbered physical sheets, archive and cells (`models/sheet.py`, ADR 0053/0054), page printing over IPP, calibration. `FEATURES["asn"] = False` in `routes/info.py`.
- P3 gives the inbox and `RULE_SOURCES` (`app/inbox/sources.py`); P4 registers no rule source (Kept and Snipe-IT rule sources are P5), but inbox lines for Kept use the Kept plugin as their lookup source.

## 5. Approaches considered for search (#242, #343)

| | A. Extend the per-integration contract; an aggregating endpoint fans out | B. A central index the hub fills by syncing every integration | C. Each integration page searches alone; no cross-search |
|---|---|---|---|
| Idea | Every plugin may implement `SearchablePlugin`; one new endpoint calls them in parallel and merges | A hub-side table of items, refreshed by polling or webhooks | Only #242, drop #343 |
| Fresh data | Always live | Stale between syncs; sync load on every upstream | Live |
| Hub storage and privacy | None; nothing held | Copies of names, locations, perhaps people, in the hub database | None |
| Failure of one upstream | Partial results with a note | Index keeps answering, silently stale | Not applicable |
| Cost | A contract extension and one endpoint | Sync engine, deletion handling, per-upstream change feeds | Cheapest |
| Fit with D10 | One place to apply it (the plugin projection) | Names would be stored; a switch would have to purge | Fits |

**Chosen: A.** It reuses the contract that Spoolman already satisfies, keeps the hub free of copies of other apps' data (anti-goal on names), and gives #343 for the price of one fan-out. B is rejected for stale data, upstream load and stored personal data; C does not meet #343, which the maintainer requested.

### 5.1 Contract changes (`integrations/base.py`)

- `SearchablePlugin.search` keeps its signature and meaning. Snipe-IT, Grocy and Kept implement it (Paperless does not, section 5.1); "newest first" becomes "best match first, then newest" for plugins whose upstream ranks.
- `LookupHit` gains optional, typed **facts**: `kind` (`asset`, `location`, `product`, `spool`, `place`, `container`, `thing`), `facts: list[Fact]` where `Fact = {key, label, value, kind}` (`kind` one of `text`, `badge`, `date`, `money`, `quantity`), and `image: bool` (an image exists for `/{id}/image`). The old fields stay (spool rows keep working). A plugin declares which fact keys are decision facts; the UI shows at most four per hit.
- `IntegrationPlugin` gains optional `details(identifier) -> ItemDetails` (section 6.1) and optional `image(identifier) -> ImageSource | None` (section 7). Plugins without them keep working: details are omitted, the placeholder is shown.
- The integration registry is the single source for the app lists, and each integration declares **capability flags**: `lookup`, `search`, `details`, `asn` (builder's call, 2026-12-15). `AppLiteral` and the schema `Literal`s (`LookupResult.app`, `LookupPage.app`) stay static `Literal[...]` types (a dynamic `Literal` does not type-check) and the inbox rule sources are keyed by the apps with `lookup`; the guard test below proves they equal what the capability table derives; `INTEGRATIONS` in `info.py` and the settings pages from all registered integrations; `/info` reports the flags and the frontend reads them instead of constants (`LOOKUP_APPS`). New integrations: `kept` (`lookup`, `search`, `details`) and `paperless` (`asn` only: it appears in settings, `/info` and the ASN page, but not in the lookup app list or the inbox sources; its `configured` state in `/info` comes from the default connection's address and token). `FEATURES["asn"]` is computed per request, not a module constant. A guard test enumerates by capability and fails if any hard-coded list differs from what the registry derives.

### 5.2 Per-integration search

| Integration | Upstream call (confirm in a spike, recorded fixtures) | Hit kinds and decision facts |
|---|---|---|
| Snipe-IT | `GET /api/v1/hardware?search=…&limit=…&offset=…`, `GET /api/v1/locations?search=…` | asset: tag, model, serial, status, location; location: code/name, parent, asset count |
| Grocy | products by name and barcode (Grocy's `objects/products` with a name filter, plus the barcode table) | product: name, location, stock |
| Spoolman | existing scan and match (ADR 0046 items 3–5) | spool: material, colour, vendor, grams left |
| Kept | Kept's `search_things`-equivalent read API with the read token | container, thing: name, brand/model, place path; place: name, path |
| Paperless | none: Paperless is not a lookup plugin and has no search in P4 (builder's call, 2026-12-15) | (the aggregate has no Paperless group) |

Each plugin trims and bounds upstream text like a label's text (ADR 0070); the query is never echoed (CWE-209 style fixed messages, as ADR 0046 item 2).

### 5.3 The aggregating endpoint (#343)

`GET /api/v1/lookup/search?q=…&limit=…` (read scope, minimum query length 2, `limit` per integration at most 20, default 5):

- Fans out to every configured integration whose plugin is a `SearchablePlugin`, **in parallel with a bounded set** (all integrations at once is at most six calls; one overall deadline, 8 s, and a per-integration deadline, 5 s).
- Answers `{query_is_exact_id: bool, exact: [LookupHit], groups: [{app, display_name, total, hits, status}]}` with `status` one of `ok`, `not_configured` (group omitted), `unreachable`, `timeout`, `error`. A failing integration is a group with a fixed-text status, never an HTTP error; the call is 200 as long as the request itself is valid. If **every** integration fails the status is still 200 with all groups failed (the UI says so); 502 is for nothing here. An optional `apps` parameter limits the fan-out to the named integrations (the UI retries one failed group with it). `query_is_exact_id` is true when at least one plugin recognises the text as an id; a recognised id whose lookup finds nothing or fails gives no exact hit and leaves the group's normal state.
- **Exact match first:** if the query looks like an id, asset tag, label link or `loc:…`, the plugin that recognises it resolves it through `lookup`; the result becomes `exact` and is also removed from its group. Which plugin recognises it is decided by the plugin (`recognises(identifier) -> bool`, cheap, no network); several recognising plugins give several exact hits, never a guess.
- Counts are honest: `total` is what the upstream reports; "Show all N" calls the per-integration route with paging (`GET /api/v1/lookup/{app}?q=`), so nothing is cut silently.
- Group order: the integration with the exact match first, then registry order. Within a group: the plugin's ranking.
- Rate and work bounds follow ADR 0069 (one deadline per request, slots per key); the aggregating route counts as one request of its caller.

## 6. Item details (#244, D10)

### 6.1 Contract and fields

`ItemDetails = { title, kind, fields: [Fact], image: bool, restricted: [FactKey] }`. `fields` is built from **fixed fields per integration** (never a dump), fields without a value are omitted, money and dates are formatted by the client from typed values (`value` plus `currency` or ISO date) in the viewer's locale.

| Integration / kind | Fields |
|---|---|
| Snipe-IT asset | tag, name, model, manufacturer, serial, category, status (badge), assigned to **(person; D10)**, location, default location, company, supplier, purchase date, purchase cost, last audit, next audit |
| Snipe-IT location | name, code, parent, address, number of assets |
| Grocy product | name, product group, location, stock (with unit), best-before default, barcode(s); battery and chore keep their existing small pages |
| Spoolman spool | vendor, filament, material, colour, remaining weight, location, lot number (not the comment) |
| Kept | thing: name, brand, model, place path, tags, lifecycle state; container: the same plus contents count; place: name, path. **No** person fields at all (nothing to switch) |
| Paperless | none: no item page, no details (builder's call, 2026-12-15) (the ASN job reads `archive_serial_number` only) |

### 6.2 The person switch (D10)

- A person field is declared in the plugin by a fact flag `person: true`. Today Snipe-IT ("assigned to") and Grocy (the user a chore is next assigned to; operator decision 2026-12-22, ADR 0080 rule 1) declare one. Kept exposes no person fields in 1.9.0 (no owner, borrower or lender), so Kept gets **no** D10 panel; Paperless has no details at all (builder's call, 2026-12-15). A panel and a switch appear only for an integration that declares a person field.
- Setting `integrations.<app>.show_person_names`, boolean, **default false**, admin-only like the rest of Settings › Integrations. Shown in an "Item details" panel on the connection tab of the integration, only for integrations that declare a person field (mockup P4-4). It is a normal setting (ADR 0049), saved with the page.
- **The switch text deviates from mockup p4-04 (operator informed, 2026-12-22):** the mockup says item pages *and search results* show who an asset is checked out to, which is false (a result row never carries a person, ADR 0080 rule 4); the built text says that the switch changes the item page and what a search looks at (on: "searching for a person's name finds their assets"; off: "the search does not look at who has an asset"). Grocy's text speaks of chore pages ("who is next up for a chore"). The mockup file stays as approved.
- **Enforcement point is the plugin projection, server-side.** With the switch off the plugin never copies the person value into any DTO: the details endpoint returns the row with `value: null` and `restricted: ["assigned_to"]`, so the UI can show a masked row and the one-sentence hint (mockup P4-3). Search hits, group facts, inbox snapshots, the rule properties that P3/P5 extract, log lines, the webhook call log and error messages never contain it. The status (for example "Deployed") is not personal data and stays.
- Switching it on is not retroactive for stored data: inbox snapshots created while it was off do not contain names and are not rewritten. Switching it off does not need a purge for the same reason: nothing is stored.
- A guard test enumerates exactly the integrations that declare person fields (today Snipe-IT), builds every DTO from a fixture carrying a canary name and fails if the canary appears anywhere in a response, log capture or exception text with the switch off (builder's call, 2026-12-15). A second guard fails if a plugin returns a `person: true` fact while no switch exists for it.

## 7. The image proxy (#28)

`GET /api/v1/lookup/{app}/{id}/image` (read scope) answers the item's picture as `image/jpeg`, `image/png` or `image/webp`, or a generated image, or 404 `item_image_not_found` (the UI then shows the placeholder).

**Sources.** The plugin returns an `ImageSource`: either `UpstreamImage(path)` (a path **under the integration's configured base address**, never a full URL), or `Generated(png_bytes)`. Snipe-IT: the asset's `image` field (Snipe-IT writes an absolute URL built from its own public address, so the plugin accepts a value under the configured base address **or** under `integrations.snipeit.web_url`, same scheme, host and port, and re-joins only the path to the internal base address; any other host gives no image); Grocy: the product picture file; Kept: the item picture of the read API; Spoolman: a swatch drawn from `filament.color_hex` (reusing `integrations/spoolman/swatch.py`, no fetch); Paperless: none.

**Fetching** (the hub uses the integration's token; the browser never sees it or the address):

- Only the **configured integration base address** is contacted. The path from the plugin is joined to the sealed base address, must be a relative path without `..`, scheme, authority or fragment, and redirects are **not followed** unless the target has the same scheme, host and port as the configured base address and the redirect count is at most 2.
- The hub resolves the host once, validates the answer and **connects to that validated address** (the request keeps the original host name for the `Host` header and TLS server name), so a second DNS answer cannot redirect it (DNS rebinding); every allowed redirect hop is validated the same way, and IPv4-mapped IPv6 addresses are judged by the IPv4 they carry. It refuses loopback, link-local, unspecified and multicast targets **unless** the configured base address itself is such an address (a self-hosted app on the same host is a legitimate setup; the rule is "no more than the admin configured"). Connect and read timeouts 5 s, total 10 s. Requests send `Accept-Encoding: identity` and the decoded size is capped as well.
- Size cap 5 MiB read as a stream (abort early), content type must be one of the three allowed image types **and** the first bytes must match it (magic check); SVG and anything else is refused. The image is opened by Pillow and its declared size is checked against the pixel cap (40 megapixels) **before** it is decoded (`Image.MAX_IMAGE_PIXELS` only warns above its value and raises above twice of it, so it is not the cap), rotated by its EXIF orientation, and re-encoded to a bounded size (thumbnail 160 px and detail 640 px long edge, the request chooses with `?size=thumb|detail`), so what the browser receives is always hub-produced bytes.
- Errors map to fixed messages (ADR 0068); the upstream's address, path and answer never reach the response or a log line (only the integration name, the status class and a request id).

**Cache.** Disk under `data/image-cache/<app>/<id-hash>-<size>.<ext>`, the id hashed so a hostile id cannot form a path. Bounds: a total cache budget (default 200 MiB, setting) with least-recently-used eviction, a per-integration share, TTL 7 days untouched, an entry per distinct (app, id, size) only. Validation by the upstream's ETag/Last-Modified when present (a 304 keeps the copy); the cache is keyed to the integration's base address and cleared for that integration when the address or the token changes. Only an admin may purge (`DELETE /api/v1/lookup/{app}/image-cache`, admin scope). The directory is created for the non-root UID. A negative answer (no image) is cached for 10 minutes so a long list does not hammer the upstream.

**Response headers:** `Cache-Control: private, max-age=3600`, `ETag`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`, `Content-Disposition: inline`. The route sits behind the same read scope as the lookup; an `inbox`-scope key cannot read it.

**Concurrency:** one fetch per (app, id, size) at a time (single flight); a bound on parallel upstream image fetches per integration (default 4). Search results with thumbnails therefore cause at most that many upstream calls at a time.

## 8. Snipe-IT locations (#236)

**Done elsewhere (PR #541, do not respecify):** `loc:<value>` with digits stays the Snipe-IT id; any other value is resolved by an exact name match (`name == code` or `code - <title>`, any dash, any case), the search read page by page (100 rows, at most 20 pages). Several matches raise `SnipeITAmbiguousLocationError(AmbiguousLookupError)`, answered 409 `app-lookup-ambiguous`; #541's final state carries **structured** candidates on the error (a list of `{id: int, name: str}`, validated, at most 10, plus the total count) and maps `SnipeITLocationSearchTruncatedError` (too many rows to read) to its own non-502 problem code. Exception text is never relayed (ADR 0068).

**P4 scope (not in #541):**

1. **Assets at a location.** `GET /api/v1/lookup/snipeit/loc/{id}/assets?page=&page_size=&include_sublocations=` (read scope) lists the assets at the resolved location: `GET /api/v1/hardware?location_id=<id>` paged by Snipe-IT's own offset/limit, each row a `LookupHit` (name, tag, model, status, location). `include_sublocations` defaults to **false**; on, the plugin walks the location's children (names starting with `<code>-`, resolved by a bounded search) and adds their assets, and the row's location shows the child code. The walk is bounded: at most 200 child locations and 1000 assets per request, with `truncated: true` and a visible note when a bound hits. The response also carries the location itself and its direct sub-locations as links (`loc:<code>`).
2. **Honest outcomes in the UI and API (mockup P4-5 states `notfound`, `several`, `down`).** The location route answers fixed codes: `location_not_found` (a real search found nothing: "No location in Snipe-IT has the code `…`", the code shown as text), `app-lookup-ambiguous` (409, from #541) with the structured candidates (id, name, at most 10, and the total) so the page can ask which one, the truncated-search code of #541 (a fourth state: "This code matches too many locations, use a longer one"), `integration_not_configured` (503), `integration_lookup_failed` (502, "Snipe-IT could not be reached"). The UI never says "Not found in Snipe-IT" for a value that was not sent to Snipe-IT; the frontend maps the 409 problem to the "several" state and the truncated code to a calm notice.
3. **Print from the list.** Select one, several or all (tri-state selector, the count stated "3 of 6 selected"), then "Add to inbox" or print now. Where it prints is one line above the buttons (printer, loaded tape or roll, layout) with a "Change" button that opens the printer and layout controls of the item page; the setting is shared by "Print N labels" and "Print a label for this location", and the printer is remembered the way the item page remembers it. When printing is not possible (page printer, a roll the hub cannot print on, no printer, a read key) the buttons are off and the line says why. "Print a label for this location" prints the location's own label. Adding goes through the inbox API of P3 (lookup source `snipeit`, ids of the assets); no new print path.
4. **Page size and bulk:** a list over 50 rows is paged and says so; selecting "all" selects the rows of the shown page, and "select all N" (offered for a list of two pages or fewer, at most 100 assets, one request of the largest page) selects the whole list. A selection is dropped with a change of page or of the sub-locations switch. While assets of the other page are selected, the count says so ("80 of 80 selected, 30 of them on the other page"); unticking the select-all box clears the whole selection, hidden part included (also when only hidden assets are left); unticking one row removes only that row, and the box reads mixed as long as something is selected but not everything. No state exists in which Print or Add sends assets that neither a tick nor that text shows. #383 names no threshold: the upper bound of a bulk print and the confirmation above it are open there and belong to P5, which replaces this interim bound.

## 9. Kept (#173, D2)

- **Connection.** Settings tab `connection` for `kept` (P2 pattern): base address, API token (scope `read`, sealed, URL-bound like Spoolman's credentials, ADR 0049/0073), web address for public links (`integrations.kept.web_url`). Probe through a read call; outcomes as D61. The token is never written back anywhere, and Labelyard writes nothing to Kept: no `labelPrinted`, no notes, no moves.
- **Plugin.** `kept` registers `lookup`, `search`, `details`, `image`. Identifier forms: the 6-character short code with or without hyphen (folded, `7KQ-4MZ`), the `/l/<shortCode>` or `/t/` link, a thing id. A thing with `isContainer: true` is a container, a place is a place; all three kinds are printable.
- **Container label (agreed 2026-11-18, mockup P4-6):** QL 62 mm continuous roll, `orientation: across`, `layout_preset: compact`, content type `qr_three_lines`, **two copies** per box (default for containers, editable in the print dialog). QR = `<web_url>/l/<shortCode>` (the `/l/` address, built server-side from the web address, ADR 0033, never the internal address). Line 1 = thing name; line 2 = brand plus model with a leading "Box " dropped and a trailing dimension suffix such as "(14 × 18 × 10 cm)" dropped; line 3 = `Kept ` plus the code as 3 + 3 with an ASCII hyphen. The place is left off on purpose. Cleaning rules are pure functions with table-driven tests from the examples in #173.
- **Places and things (approved as drawn, mockup p4-06):** a place prints its name and path (lines: name, path, `Kept <code>`); a thing prints its name, where it is and its code (lines: name, `In <container or place name>`, `Kept <code>`; brand and model are not printed). Same medium, preset and content type as the container; the thing's place is shown because a thing's location is what a person looks for. Copies default to 1. **Fewer lines:** an empty line (a container without brand and model, an unplaced thing, a top-level place, an item without a code) collapses upward, and the defaults name the content type that draws the lines that exist (`qr_three_lines`, `qr_two_lines` or `qr_one_line`); an admin setting for fewer lines than the item has is kept. **No web address:** the code is the web address, so a Kept label without one is refused with 422 `web_address_required` in the print, sheet, render-check and preview paths (reads, search and the inbox snapshot keep working).
- **Layout selection:** until the catalogue of P6 exists, these three are the `qr_three_lines` content type with per-kind line mappings registered by the plugin (`line_map(kind)`), so P6 can wrap them as catalogue layouts without a data migration (D12).
- **Rate limit:** bulk Kept printing paces itself; P4 does not change the print path, but the plugin documents the per-key limit of 60 prints per minute in its README and the inbox print splits as P3/#383 define.
- **Inbox:** Kept lines in the inbox are refreshed with `lookup`; the snapshot never stores owner or borrower names.
- **Search facts:** kind badge, name, brand/model, place path; the place path is a location, not a person. Kept declares no person field (builder's call, 2026-12-15).

## 10. Paperless ASN labels (#151, D19)

### 10.1 Behaviour (exactly the maintainer's decisions of 2026-11-14)

- **Sheets only.** The ASN job offers page printers only (no tape, no QL). The job names a **sheet type per job**, chosen from types whose labels can carry a QR code (`allow_qr`, #330).
- **Two ways, per job:** *use up a started sheet* (pick a partly used numbered **ASN-tagged** sheet of the chosen type; the job fills exactly its free cells with consecutive free numbers, then the sheet is full) or *prepare a new sheet* (a fresh sheet of the chosen type, printed **complete** or **partly** with a count; the rest of the sheet stays free for later).
- **Numbers.** Printing only takes from the **free** set. Per job the person chooses *fill gaps* or *continue after the highest number*. The preview names the numbers (for example "ASN00107, 00112, 00118–00121, then from 00461"), their count and where the job ends. The API gives the numbers as typed runs and an open tail; the frontend composes this text in the user's language.
- **Barcode and text.** QR code carrying `<prefix><number>` (`ASN00107`) or, with a series marker, `<prefix>-<marker>-<number>` (`ASN-GEM-20107`, 10.7), the number zero-padded to the series' width, the same text beside it, sized to the text length. QR rendered locally, never fetched from a service. The prefix (default `ASN`) is a Labelyard setting on the Paperless connection tab, padding belongs to the series; the job shows them read-only with a link to Settings. **Digits belong to the number only** (D19, spike 2026-12-23: Paperless strips the prefix by length, removes every non-digit and parses an integer, so `ASNG3M-20109` becomes 320109): validation refuses a digit in a marker (422 `asn_marker_has_digits`). A digit inside the *instance prefix* does not disturb parsing, because the prefix is stripped before the non-digits are removed (`documents/barcodes.py:327-330`, 3.6.3; read in the source, not run), so it is allowed; the hub never splits a label text by its digits.
- **Prefix check.** A badge compares the configured prefix with what Paperless expects. The check is a read call (10.5): `GET /api/config/`. `barcode_asn_prefix` set (a string) is the expected prefix; `null` with `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX` **not** in `externally_configured_variables` means the built-in default `ASN`; `null` with that variable named, a 403 (the token lacks `view_applicationconfiguration`) or a missing key means "cannot be checked". Then the first ASN job per connection asks the person to confirm the prefix matches `PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX`; the confirmation is stored per connection and prefix (a changed prefix needs a new one) and the job refuses without it (409 `asn_prefix_unconfirmed`; a known mismatch is 422 `asn_prefix_mismatch`).
- **ASN-tagged sheets** (builder's call, 2026-12-15): a sheet printed by the ASN job is tagged ASN (a new flag or column on the sheet). "Use up a started sheet" offers only ASN-tagged sheets of the chosen type, and the Grocy and other fillers exclude ASN-tagged sheets, so a sheet with ASN labels never receives other labels. Cells are written with source `paperless-asn` and ref = the number.
- **Print** over IPP, no browser dialog, calibration of the printer/tray applied, parts and cancel as the page jobs already do.

### 10.2 The number sets

| Set | Source | Stored in the hub |
|---|---|---|
| assigned | Paperless, read **live on every free-number calculation** (10.5): documents with an ASN, field `archive_serial_number` only, never document content | no (a short in-process cache: 30 s counted from the **start** of the read, so the numbers are never older than that when reused; the read is one shared task that a cancelled caller does not stop) |
| printed, not yet scanned | the hub, per sheet and cell, recorded when a job completes | yes (`asn_reservations`) |
| lost | the hub, person decision, never reused | yes (state of the same table) |
| free | neither assigned nor printed-not-scanned nor lost: the real gaps and everything above the highest | computed |

**Uniqueness is by integer within one Paperless connection** (builder's call, 2026-12-15; refined by the operator decision of 2026-12-15, section 10.7): Paperless stores only the integer, so the prefix and a series marker are presentation only. Reservations are keyed by (connection, number), the uniqueness constraint is on that pair, and a prefix or marker change keeps every reservation.

**Outcomes** (builder's call, 2026-12-15; clarified by ruling 2026-12-23): only a definite "nothing was printed" frees numbers. The rule holds **per page job**, and a run of the ASN flow is one page job (one sheet per run, #277): a page job that failed before its page was sent, was cancelled before it started, or whose page never reached the queue frees its numbers; a page job that ends `unconfirmed` or partly printed keeps **all** the numbers of its page in "printed, not yet scanned". Should a run ever span several pages, each page decides for its own numbers: a page that was never sent frees them, a page that was sent follows its own outcome, and neither holds back or frees the numbers of another page. The stale-reservation flow (release or mark lost, 10.3) is the only way back for a kept number, and a possibly printed number is never reused. The reservation state is driven by the same outcome handler that writes the sheet cells, so the two cannot disagree.

Rules: a completed job records each number with sheet and cell; a printed number that later appears in Paperless counts as assigned (its reservation row is closed as `seen` by the Paperless read of the numbers, preview and job, an idempotent bookkeeping write; a `seen` number stays held, also if its document is deleted later); the highest number is the highest across assigned, reserved and lost, so "continue" never reuses a lost or unscanned number. A document with an existing ASN is not consumed by Paperless (also not when the other document is in the trash, D19, confirmed by the spike), which is why the live read is the guard and the hub's records are the second. **Gap (spike 2026-12-23): the live read does not see trashed documents** (list and `next_asn` skip them) although they still hold their ASN: see 10.8, an **open operator decision**.

**Concurrency:** two jobs at once must not take the same numbers. The free-number allocation and the reservation insert run in one transaction under the same write lock the sheet archive uses (`SheetWriteLock`); numbers are reserved as `pending` when the job is accepted and promoted to `printed` on completion or deleted on failure/cancel. A pending reservation of a job with a definite "nothing printed" outcome is deleted; one whose outcome is unknown at the job timeout becomes `printed` (kept), never free. The preview is advisory; the numbers are fixed when the job is created, and the job request carries the previewed numbers. The job does not read the archive again and does not recompute an identical list (that would need the full set under the lock, or a second read of up to a minute on a big range). **Outside every lock** it asks Paperless about exactly those numbers (10.5, "Exactly these numbers": never cached) and, for `continue`, for the highest number of the series range. **Under the lock, inside the transaction that reserves the cells** (the cells and the `pending` reservations are written by one call, so a crash leaves both or neither; a repair step of the sweep holds a `pending` row that has no cell as `printed`) it checks the list the person saw: every number lies inside the series range, is not held by the hub and is not in the taken set, there are no duplicates, the count equals the cells to fill, and for `continue` the first number lies above both the highest assigned and the highest held number of the range. Anything else is 409 `asn_preview_stale` carrying a fresh preview (made after the lock is released, with the bounded wait defined in 10.5; `reading` while a read still runs), never a silent renumbering. When the numbers are too wide to check one by one, the job reads the series range anew outside the lock instead (`fresh`: never the cache, and only a read that began after the call) and checks against that set. That fallback is weaker than the main path: the set is as old as the read took (seconds for a series range of a few hundred numbers, minutes on a range that spans a big archive), and the read is subject to the cap of 100,000 for the range (`asn_too_many_documents`) although the numbers could have been checked one by one. It is not rare on a mature archive: 17 gaps more than 1000 apart are enough to need it. **A number that a document gets after the check answered and before the label is scanned** is a point-in-time gap: the hub's reservations cover only numbers the hub printed itself (another job takes those under the same lock), so the one guard that remains for it is Paperless, which refuses a scanned page whose number is taken (a failed scan, not a silent duplicate; observed for folder consumption only, upload, mail and API consumption were not tested, 10.8). A retry of a failed ASN page job asks Paperless again, outside the lock, about the job's own numbers (`taken_among`; a cached range set is not live, and the ask cannot sit under the lock, 10.5), then re-inserts its reservations inside the transaction that reserves the cells (a callback of `reserve_exact`, under the same lock), as an insert-or-reuse per (connection, number): no row inserts, a `released` row is reused, and any other row fails with 409 `asn_number_taken`; a `printed`, `seen` or `lost` row is never moved back to `pending`. A retry has a new job id, so a number the failed job left `printed` after a person marked its cells "not printed" by hand is refused as well: the number stays held until it is released from the stale list, which is deliberate.

### 10.3 Stale reservations (maintainer decision 2026-11-14)

Printed numbers not seen in Paperless after a configurable time (default 30 days, setting) are listed as "not scanned for N days" with sheet and cell. Two actions per number:

- **Mark lost** (default, plain button): never reused.
- **Release** (quieter, confirmation required): the dialog says the old label may still exist and requires a checkbox "I have destroyed the old label"; **without it the action is refused in the UI and the API** (`asn_release_needs_confirmation`, 422). Release makes the number free again.

Both actions are audited like other admin actions. Both need a hub role that can print (not `read`, not `inbox`). A lost number is never listed in any later job.

**What each state answers** (ruling 2026-12-23; one table, in `asn/service.py`, the user page and its test). Only a `printed` number changes. `pending` belongs to a running job and is neither released nor marked lost (409 `asn_number_state_conflict`: the job's settlement decides it); `seen` is assigned in Paperless and is never freed or lost (409); `lost` stays lost: marking it again is safe (`changed: false`), a release is 409; `released` is free: releasing it again is safe, marking it lost is 409. An action in the wrong state is the fixed 409 with the state in `error_detail`, never a silent success; a repeat of the same action changes and audits nothing, and it never undoes a new job that took a released number (`pending` again: 409). Before a `printed` number is changed, Paperless is asked about exactly that number (outside every lock and transaction, 10.5 "Exactly these numbers"): when it holds it, the number is closed as `seen` and the action is refused, so a label that was scanned is never freed; when Paperless cannot be asked nothing changes (502). The change is one conditional update (`WHERE state = 'printed'`) under the write lock: two requests at once on one number have one winner. The row of a purged sheet (`sheet_id` null) is released and listed like any other, its `sheet_code` and `cell_no` stay.

### 10.4 Data model

New table `asn_reservations`: `connection_id` and `number` (int; **unique together**, the prefix and marker are not part of uniqueness; section 10.7), `series_id`, `state` (`pending`, `printed`, `seen`, `lost`, `released`), `sheet_id`, `cell_index`, `job_id`, `created_at`, `state_changed_at`, `released_confirmed` (bool, set only with the confirmation). One row per (connection, number); state changes are the history, plus the audit entry. New settings, for the connection `default` only: `integrations.paperless.asn_prefix` and `asn_stale_days` (not secrets); there is no `asn_padding` (padding belongs to the series, 10.7). No document data is stored. A migration lands in P4's slot of the single Alembic chain.

### 10.5 API and the Paperless client

New read client in `integrations/paperless/` (not a lookup plugin, section 5.1); it sends **only GET**. Facts below are from the spike against paperless-ngx 3.6.3 (Task 21, 2026-12-23).

- **Token.** Paperless has no read-only tokens: a token carries the rights of its user, and the document list only shows documents that user owns, may see, or that are unowned. A user who does not see every document makes used numbers look free. The connection therefore requires a user who sees **all** documents (in practice a superuser; the hub still only reads). The model permission `view_document` is the minimum for the list and `next_asn` (403 without). The connection test warns when this is not given (see "Visibility check").
- **Every call** sends `Accept: application/json; version=10` (API versions 9 and 10 exist on 3.6.3; 9 adds a legacy `all` key with every matching id on every page); on **406** (unknown version, older Paperless) it retries once without a version and ignores an `all` key. It never follows `next` (an absolute URL built from the request host) and never follows a redirect.
- **List, by key.** `GET /api/documents/?archive_serial_number__isnull=false&fields=archive_serial_number&ordering=archive_serial_number&page_size=1000`, then the same with `&archive_serial_number__gt=<last number read>` until a page holds fewer than 1000 rows (only a short page ends the read: count and rows are two queries, so a full page does not prove it is the last, and a multiple of 1000 costs one empty request more); never `page=N`, never `content`, titles or correspondents. `archive_serial_number__gt` is in the 3.6.3 filter set (`INT_KWARGS`, `documents/filters.py`) and was observed on a throwaway instance: strict, and `count` is then the number of rows above the cursor. The ASN is unique, so the order is total and a cursor on it is exact: a delete or an add before the cursor shifts nothing (with `page=N` a delete before and an add after the position left `count` equal and skipped a number). Page size **1000** (about 0.8 s a request on a 100,000-row test instance, 80 s for the whole read). Paperless clamps a larger `page_size` to 100000 and falls back to 25 on `0` or a non-number, both silently, and ignores an unknown `ordering` or filter silently; so every answer is checked on its own: its rows equal `min(1000, count)` (count and rows are two queries, so a disagreement repeats that one request once, then fails), every row is above the cursor and ascending, each row a whole number in 0 to 4294967295. An ignored `gt` or `ordering` is noticed at once (the rows do not move on), and the number of pages has a fixed bound (`ceil(cap / 1000) + 2`; a page whose count and rows disagree is asked once more, so the number of requests is at most twice that).
- **Not a snapshot.** A number that a document gets below the cursor while the read runs is missed (as one added just after the read is); a number deleted after it was read stays in the set (the safe side). The hub's own reservations (10.2) cover only the numbers the hub printed itself; for every other number the one guard is Paperless, which refuses a scanned page whose number is taken (10.2, 10.8: observed for folder consumption only). The read never returns a set that skipped a number that existed during the whole read.
- **Cap.** The first answer's `count` is the total and decides before anything else is read: above 100,000 the read ends with the explicit "too many documents" error instead of a partial set. Later counts are what is left above the cursor, and the running total (rows read plus what is left) stays under the cap too, so a read that grows past it is refused. With a range (next point) the cap is the cap of the range's count.
- **By range.** A series needs only the numbers inside its own range, because nothing outside it is ever picked. `assigned_asns(within=(low, high))` adds `archive_serial_number__gte` and `__lte` next to the `__gt` cursor, requires every row to lie inside the range (a Paperless that ignores a filter is noticed at once), and a series of a few hundred numbers is read in a request or two on an archive of 100,000. The filters `__gte`, `__lte` and `__gt` together with `ordering` were observed on a throwaway paperless-ngx 3.6.3 with invented documents (2026-12-23): the count is the number of rows above the cursor inside the range, ascending and descending (`page_size=2`) both hold, a cursor above the range gives an empty answer. The whole archive and each range are separate keys, each with its own shared read and its own 30 s cache entry; the number of keys is bounded (16 cached sets, the oldest goes; a read of one more range while 16 others run is refused with `TooManyRangesError`, its own answer and not "Paperless did not answer", and is not queued).
- **Exactly these numbers.** A list a person has already seen (the preview) is checked with `taken_among(numbers)`: which of exactly those numbers a document carries **right now**, never cached and never filling the cache. The numbers are sorted, neighbours at most 1000 apart share a span, and each span is read by key with `__gte`/`__lte` of its first and last number and the same per-answer checks, one span after the other. A span that holds many assigned numbers between its ends costs a request per 1000 of them. The call is bounded: at most 1000 distinct numbers (a sheet holds a few hundred) and at most 16 requests for all spans together (the repeat of a disagreeing answer counts). When the numbers need more, because there are more than 16 spans or very many assigned numbers between them, the call stops before the request that would go over with its own error (`TooWideToCheckError`), never with a guess or a partial answer; the caller then reads the range anew instead (`fresh`, see 10.2). The list a caller passes in is validated before any request (integers inside the series range, no duplicate, at most the cells to fill, at most 1000), so a bad body is a 422 and a scattered list costs no request.
- **Bounded wait and the `reading` state.** A route that needs a range read waits at most `ASN_READ_WAIT_S` (20 s) for the shared read; if it still runs, the route answers HTTP 202 `{"state": "reading"}` (the job answers 409 `asn_reading`) and the person asks again; the repeat joins the running read or is served from the cache within 30 s of its start. A read of 100,000 numbers takes over a minute (80 s measured), so no plain request may outlive a proxy timeout. At most 16 ranges are read at once; one more is refused (`TooManyRangesError`, its own answer, not "Paperless did not answer") and the person asks again a moment later.
- **Highest.** `ordering=-archive_serial_number&page_size=2` (two rows that must be strictly descending, so an ignored `ordering` is noticed; one row is right when the count is 1), with `archive_serial_number__gte`/`__lte` for a series range. **"Continue after the highest"** needs only that row plus the hub's own reservations, so it works at any archive size; **"fill gaps"** uses the read of the series range within the cap.
- **`next_asn`.** `GET /api/documents/next_asn/` answers a bare integer (max plus one over all documents, no gaps, no permission filter, **ignores trashed documents**); it is a cross-check for the highest number only.
- **Errors map to the unavailable outcome:** 401 (wrong or missing token), 403 (no permission), 406 after the one retry, 5xx (a non-JSON body is possible), timeout and connection errors, and a call on a retired client; the status is mapped, never the body. A 404 on `GET /api/config/` (an older Paperless) is "cannot be checked", not an error.
- **Visibility check (connection test).** `GET /api/ui_settings/`: `user.is_superuser` true means everything is visible. It answers 403 for a user without `view_uisettings`; then `GET /api/statistics/` `documents_total` is compared with the `count` of an unfiltered list call (`?page_size=1&fields=id`): **lower** means the user does not see every document (proven), equal proves nothing unless the user has `view_global_statistics` (without it the statistics are filtered like the list). Result: `ok` (superuser), `hidden_documents` (counts differ) or `unverified` (anything else); the last two show a warning on the connection and in the ASN job, and the job still runs (the person decides).

- `GET /api/v1/asn/numbers` (print scope): counts of the four sets, the free list for a given mode as typed runs (`first`, `last`) plus an optional open tail `open_from`, never a sentence (the frontend composes the localised text, for example "ASN00107, 00112, 00118–00121, dann ab 00461", from the runs, the label head and the padding), the stale list; the sets count `pending` with `printed` (held, never free) and a `seen` number as assigned; `fill_gaps` reads the series range and closes printed numbers found there as `seen` (the same for the series summary), `continue` reads only the highest row, so it works over the cap but answers `assigned` and `free` as `null` and compares nothing (`reconciled: false`); HTTP 202 `{"state": "reading"}` while the shared read runs (the summary answers its rows with `state: reading`); 502 `integration_lookup_failed` with a fixed text when Paperless does not answer (the job page shows "Paperless did not answer", mockup `down`, and the job cannot start because the assigned set cannot be read live).
- `POST /api/v1/asn/preview` and `POST /api/v1/asn/jobs` (print scope; body: sheet type, printer, mode `new|use_up`, `sheet_id` for use-up, `count` or `complete`, `number_mode` `fill_gaps|continue`); the job runs through the page-job machinery of 1.8.0 and writes the sheet cells.
- `POST /api/v1/asn/connections/{connection}/numbers/{number}/lost` and `/release` (the latter with `confirm_label_destroyed: true`); the numbers are unique per connection, so the routes are nested under it. `GET /api/v1/asn/connections/{connection}/series/summary` answers the typed `next_free` and `exhausted` per series for the series picker.
- `FEATURES["asn"]` is computed per request and is true when the default (or any) Paperless connection is connected and at least one page printer exists.

### 10.6 Spike at implementation time (explicit task, no real data in the repo)

The three "check against the running Paperless" questions of #151 are answered in the issue from the Paperless source (D19). The spike (Task 21) ran **on 2026-12-23 against a throwaway paperless-ngx 3.6.3 with invented documents** (the operator's version; the real instance was not touched) and settled: (1) parsing and padding (10.1, 10.7); (2) list without content, page size, permissions, API version (10.5); (3) the prefix is readable through `GET /api/config/` in two of three cases (10.1); (4) `next_asn` ignores trashed documents (10.8). Results are made-up fixtures (`backend/tests/fixtures/integrations/paperless/`) and a note in the PR; no real ids, hostnames or document data are committed. The L4731REV 0 mm vertical gap stays an open verification (V2); the calibration sheet decides it.

### 10.7 Connections and series (operator decision 2026-12-15)

The operator asked to separate persons, shared documents and private/business numbering. **Both** mechanisms are supported. Facts from the Paperless source (`src/documents/barcodes.py`, verified by the operator): an instance has exactly **one** barcode prefix (`PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX`); Paperless strips that prefix, removes every non-digit from the rest and parses the integer.

**Several Paperless connections.** Each connection is a Paperless instance with its own base address, sealed token (sealed and URL-bound like the others, ADR 0049/0073; the hub only reads, but the user must see all documents, 10.5), probe, instance prefix and its own integer ASN space. Today the settings registry holds one `integrations.paperless.*` set. The existing set stays and becomes the connection `default` (no data moves); further connections live in a new table `paperless_connections` (`id`, `slug`, `name`, `url`, `token` sealed with the same secret box, `timeout`, `prefix`), managed on the Paperless settings page as a list (add, edit, remove, probe each). The probe outcomes are those of D61 per connection. A connection with series (and so with reservations, which always belong to a series) cannot be removed (422 `paperless_connection_in_use`). **Every connection is a different Paperless** (review of 2026-12-23): two connections have separate number spaces in the hub, so two that point to one Paperless could print one number twice. A create or an address edit whose address names the same place as another connection, `default` included, is refused with 422 `paperless_connection_address_in_use`. Two addresses name the same place when host, effective port and path agree after a fixed normalisation by the HTTP library's parser (no parser of our own): the scheme is ignored; the host is lower case, without one trailing dot, an IP address in its compressed text form (a numeric IPv4 spelling such as `127.1`, `2130706433` or `0x7f.0.0.1`, read by the C library's `inet_aton` rule as the resolver reads it, and an IPv4-mapped IPv6 address both count as the IPv4 address) and an internationalised name in its IDNA form; an explicit port is the same as none only when it is the default of the address' own scheme (80 for `http`, 443 for `https`; `https://h:80` and `http://h:443` are other places); the path is cut the way the client cuts it (a literal trailing `/api` and trailing slashes, so `/%61pi` is a sub-path for both), then has its unreserved percent-escapes decoded and the others in upper case and its dot segments removed; query and fragment count for nothing. The address itself is stored and used as typed. An address that cannot be parsed has no key (an environment address can bypass the settings check): it never raises, and `default` then shows the state `error`. A settings change that makes `default` equal to a table connection cannot be refused (the settings store has no validation hook for another module's rule): both connections carry the warning `address_shared` until one address changes, and nothing is blocked silently. **The warning has two consumers (Tasks 30 and 31): the connection list and the connection tab of the settings page show it on both connections, in the language of the user; and the settings save of the Paperless page, whose answer cannot carry the field, re-reads the connection list and shows the warning after the save.** Aliases of one host (another DNS name, an IP) cannot be detected; the documentation says that every connection must be a different Paperless. **The name of `default`** is the setting `integrations.paperless.name` (default `Paperless`, at most the 64 characters of a table connection's name); its slug stays `default`. **Removing:** a connection with series cannot be removed, nor can `default` (422 `paperless_connection_in_use`); a series whose reservations are all `released` can be deleted and its released rows go with it in the same transaction, any held state (`pending`, `printed`, `seen`, `lost`) keeps 422 `asn_series_in_use`. A re-reserved released number rewrites `series_id` (Task 28). An address edit to another place, and the removal of a connection, delete its prefix confirmation.

**Probes and saves.** A Paperless can hang for the whole timeout, so a probe never holds a database connection or transaction. One probe per connection runs at a time; the list, the detail and an explicit probe share it, and a caller that goes away does not stop it. The list and the detail answer at once with the last known state, or `checking` while there is none (the interface asks again). A save answers without asking Paperless, as the settings save does for the other integrations (it invalidates the cached state; the next read asks again), so a save shows `checking` first. **Edits.** Only a changed address, token or timeout swaps the client and drops the known state; a rename, a prefix edit or a stale-days edit keeps the client (a read in flight is not ended) and the state. The confirmation of a prefix needs no handling there: it counts only while its stored prefix equals the connection's current prefix (10.1). **Lifetime of a probe.** The reachability request and the visibility check run under one snapshot of address, token and timeout, so an edit between them never pairs the outcome of the old values with the visibility of the new ones, and one deadline of at most 60 s covers both (a timeout of up to 300 s does not stretch it; the state is then `not_reachable`, or the outcome with the visibility `unverified`). A probe that an edit has superseded is cancelled; an explicit probe waiting for it answers for the new values. After shutdown no probe starts, and shutdown cancels one that hangs.

**Several series per connection.** A series has: `name`, `marker` (letters A-Z, 0-8 characters, shown after the instance prefix; the API takes any case and stores upper case, the table check and the label text accept capitals only), `range_from`, `range_to` (integers, `1 <= from <= to <= 4294967295`, the ASN space; the series table holds the ceiling itself) and `padding` (3-10). The label text and QR are `<instance prefix>-<marker>-<zero-padded number>` only when a marker exists, for example `ASN-GEM-20107` for prefix `ASN`, marker `GEM` (a hyphen after the prefix, one before the number, as the approved mockups p4-07a to p4-07d show; the earlier formula `<instance prefix><marker>-<number>` is withdrawn); without a marker `ASN00107` as before. Both hyphens are non-digits and so harmless to Paperless' parser (spike: `ASN-GEM-20108` gives 20108). Rules:

1. The label text starts with the **instance** prefix (Paperless would not recognise it otherwise).
2. A marker containing a digit is refused (the digits would be parsed as part of the number, spike: `ASNG3M-20109` gives 320109): 422 `asn_marker_has_digits`. Neither prefix nor marker carries digits that belong to the number; a digit in the instance prefix is harmless to parsing (prefix stripped first, 10.1) and is not refused.
3. Ranges of series on the **same connection** must not overlap: 422 `asn_series_overlap`, also on edit. Series of different connections may overlap, they are different integer spaces.
4. Free numbers are taken **only inside the series' range**. "Fill gaps" uses the gaps of the range; "Continue after the highest" uses the highest ASN **within the range** (assigned, reserved or lost), and starts at `range_from` when the range is empty. A range that is used up ends the job with the fixed message "This series has no free numbers left" before anything is reserved.
5. The assigned set is read **per series range** (`within`, 10.5; once per request burst, a cached set per range): nothing outside a series' range is ever picked, so it need not be read. A document whose ASN lies in no series of its connection is still assigned and still blocks that integer for every series whose range contains it.
6. There is **no implicit series** (operator ruling): series are explicit rows with an id, an ASN job requires one, and a connection without series shows "Add a series first" and cannot print. Padding belongs to the series, so there is no global `asn_padding` setting.

**API.** `GET /api/v1/asn/connections` (print scope; id, name, prefix, probe state, series count), series CRUD under `/api/v1/asn/connections/{connection}/series` (admin scope), and `connection` and `series` become required in `POST /api/v1/asn/preview`, `/jobs` and in the numbers routes (`GET /api/v1/asn/numbers?connection=&series=`). Mockup frame P4-7d (added after this decision).

**UI.** The ASN job dialog gets a series picker that shows connection, range and the next free number of each series; Settings › Integrations › Paperless gets the connection list and, per connection, the series list with the overlap and marker validation (mockup P4-7d).

### 10.8 Trashed documents hold their ASN (OPEN operator decision)

**Fact (spike, paperless-ngx 3.6.3).** A document in the Paperless trash keeps its ASN until the trash is emptied (`PAPERLESS_EMPTY_TRASH_DELAY`, default 30 days). The document list and `next_asn` do not show it, so the live read of 10.5 sees its number as free and `next_asn` can hand it out. Paperless then refuses the number: assigning it by hand is 400 (`already exists in the trash`), and a scanned page carrying it is **not consumed**: the task fails with `Given ASN N already exists! Note: existing document is in the trash.`, and in folder consumption the file stays in the consume folder (not moved, not deleted, not retried); the other upload paths were not tested. A label with that number is therefore a failed scan, not a silent duplicate (observed for folder consumption only; upload, mail and API consumption were not tested).

**Trash API, three facts.** `GET /api/trash/` is paged (same pagination: default 25, `page_size` up to 100000, `count`), but it takes **no filter on the ASN and no `ordering`** (both are ignored, the answer is newest first), and it ignores `fields=` and `truncate_content`: every row carries the full document including `content` (observed with a 5000-character content). Its list is limited to documents the user owns or that are unowned (a superuser sees all) and needs `view_document`.

**Options, not decided:**
- **A. The hub reads the trash too.** The client pages `GET /api/trash/` (size 1000), keeps only `archive_serial_number` from each row and discards the rest unlogged and unstored; the numbers join the assigned set (and `continue`'s highest). Cost: document content crosses the wire for every trashed document (up to 30 days of deletions), the read grows with the trash, and the rule "never `content`" holds for storage and logging but not for the transfer.
- **B. The hub does not read the trash.** A number that is only held by a trashed document can be printed; its label fails when scanned. The documentation warns ("empty the Paperless trash before printing a series" and the stale list shows it after 30 days); the person marks such a number lost.

Until the operator decides, Tasks 22, 27 and 28 build **neither**: the client has no trash method, and the open point is visible in the code as a marked extension point (a comment naming 10.8), not as hidden behaviour.

## 11. Data model and API summary

| Change | Where |
|---|---|
| Integration registry with capability flags is the one source of the app lists (adds `kept`; `paperless` with `asn` only) | `integrations/registry.py`, `routes/info.py`, `schemas/lookup.py`, `routes/lookup.py`, `frontend/.../apps.ts` |
| `LookupHit` gains `kind`, `facts`, `image`; new `ItemDetails`, `Fact` | `schemas/lookup.py` |
| `GET /api/v1/lookup/search` (aggregate) | `routes/lookup.py` |
| `GET /api/v1/lookup/{app}/{id}/details` (or details in `LookupResult`; builder's call, one request per item page) | `routes/lookup.py` |
| `GET /api/v1/lookup/{app}/{id}/image`, `DELETE .../image-cache` | new `routes/lookup_image.py`, `app/images/` |
| `GET /api/v1/lookup/snipeit/loc/{id}/assets` | `routes/lookup.py`, Snipe-IT plugin |
| ASN routes (section 10.5, 10.7), tables `asn_reservations`, `asn_series`, `paperless_connections` | new `routes/asn.py`, `models/asn.py`, Alembic revision |
| Settings: `integrations.<app>.show_person_names`, `integrations.kept.*`, `integrations.paperless.asn_*`, image-cache budget | `settings_store/registry.py` |

All routes appear in the OpenAPI contract with fixed error codes; `schema.gen.ts` regenerated.

## 12. UI (as approved in the mockups)

- **P4-1** field "Search or enter an ID" on each integration page; ID-looking input still opens directly; otherwise hits as you type (about 300 ms, at least 2 characters), thumbnail, kind, decision line, status and location, keyboard (arrows, Enter), 44 px targets, first hit active, add-to-inbox button per row, quiet placeholder for a missing image; loading skeletons, no-results neutral panel, upstream error as a calm message; phone keyboard open keeps the field and first hits visible.
- **P4-2** the top-bar search (#320) shows the grouped result with counts, exact match first, "Show all N", a failed integration as a calm notice with "Search again"; full-height sheet on phones.
- **P4-3** item page: title and picture, then Preview, Print, then "Details from <app>"; on a phone the print controls are never pushed down; hidden person row masked with one sentence; missing fields omitted; image error shows the placeholder.
- **P4-4** the switch in an "Item details" panel below the connection on the integration's page, off by default, saved with the page's Save button (part of the unsaved-changes guard), only for integrations that declare a person field.
- **P4-5** location page as in section 8, with all five states.
- **P4-6** Kept label preview with the line sources table.
- **P4-7a/b/c** ASN job, numbers and stale list, label and sheet map.
- de/en strings for everything; light and dark screenshots at 1280 and 390 px; the on-screen keyboard shot for search and the ASN count field (design-skills rule on mobile keyboards).

## 13. Security

- **SSRF (image proxy):** section 7 is the contract: only the configured integration host, path-only plugin sources, no cross-host redirects, post-resolution address checks, size and pixel caps, type and magic checks, re-encoding, fixed errors, cache bounded and keyed per base address, ids hashed in file names. Tests include a plugin returning an absolute URL, `..`, a redirect to another host, a DNS answer in a private range, a decompression bomb and an SVG.
- **Names (D10):** section 6.2; the canary test covers search, details, inbox lines, rule properties, call log, logs and errors.
- **Secrets:** Kept and Paperless tokens sealed and URL-bound (changing the address requires re-entering the token, as ADR 0073); never in a response, log, error or the image cache path. Paperless token: read scope documented; the client requests `archive_serial_number` only.
- **Query text:** never echoed in an error body; aggregate statuses are fixed strings; logs hold query length, not the query.
- **Work bounds (ADR 0069):** per-request deadline for the fan-out, per-key slots, bounded fetches for images, bounded location walks, bounded Paperless reads (the 100,000-ASN cap of 10.5 with an explicit "too many documents" error rather than a partial set that would produce duplicates).
- **Scope:** search, details, images, location assets are `read`; ASN preview/jobs/lost/release need print scope; image-cache purge needs admin. An `inbox` key sees none of the new routes (ADR 0076).
- **Injection:** upstream text reaches the UI as text only, links are the rebased web links of ADR 0033, the Kept QR address is built from the web address.

## 14. Testing and acceptance, per issue

General: recorded or made-up upstream fixtures only, each mutation (ASN reserve, lost, release, cache write, purge) with happy, upstream-error and network-error cases, each regression test run once against the unfixed code, a guard test that the app lists agree with the registry, e2e on the fake upstreams.

**#242 search in one integration**
- Per plugin: query passed through, limit and offset honoured, hits mapped with kind and facts, upstream 4xx/5xx and timeout mapped to fixed errors.
- API: read scope required; the aggregate route takes at least 2 characters (422 below); the per-integration route keeps listing everything for a blank `q`, as the item list needs; query never in an error body; a plugin without search is 404 `integration_search_unsupported`.
- e2e (Snipe-IT fake upstream): type "Dell", see hits with picture and decision line, open one, add it to the inbox; an ID-looking input still opens directly; keyboard works.
- Screenshots 1280 / 390, light / dark, keyboard-open shot.

**#343 search across all integrations**
- One query reaches all configured searchable integrations in parallel; groups carry counts; one integration timing out or failing yields a group with a status and the others still show; all failing says so; an unconfigured integration is absent.
- An exact id/tag/`loc:` match is `exact` and ranked first; two recognising plugins give two exact hits.
- "Show all N" pages the per-integration route; nothing is cut without a count.
- The aggregate call respects the deadlines (fake slow upstream), and the query is not echoed.
- Works in the top-bar search sheet on a phone.

**#244 details**
- Per-integration mapping tests against recorded responses: expected fields, missing fields omitted (never "None"), money and dates formatted per locale, API base address and keys never present.
- With the D10 switch off the person row is masked and the value is absent from the response; with it on the name and checkout date appear; the canary test of section 6.2.
- e2e on the Snipe-IT item page: model, serial and location shown; print controls first on a phone.

**#28 image proxy**
- First request fetches and caches, second serves from cache; ETag revalidation (304 keeps the copy); Spoolman swatch is a valid PNG matching `color_hex`.
- Size cap, pixel cap, content-type and magic check, SVG refused, redirect rules, private-address refusal, cache budget eviction, TTL, purge (admin only), cache cleared on base address or token change, ids hashed in file names, directory writable by the non-root user.
- No token, upstream address or upstream text in any response or log line (log capture assertions); no upstream URL in the response body.
- Missing image: 404 `item_image_not_found` and the UI placeholder.

**#236 Snipe-IT locations (UI, assets, honest messages; resolve is PR #541)**
- Assets at a location are listed, paged, with name, tag, model, status; sub-locations listed as links; "include sub-locations" adds their assets with bounds and a truncation note.
- Not-found, ambiguous (candidates listed) and unreachable states show the three distinct messages; "Not found in Snipe-IT" never appears for a value that was not sent.
- Select some or all, add to the inbox or print straight away; the location label prints; the selection count is stated.
- Regression test for the old behaviour (non-numeric code answered "not found" before any request) is the one #541 adds; P4's tests start from its state.

**#173 Kept**
- Plugin tests with recorded responses: short code folding, `/l/` link, container/place/thing classification, search, details with no person fields.
- Container label: table-driven tests of the line rules from the examples (leading "Box " dropped, dimension suffix dropped, brand plus model, `Kept 7KQ-4MZ` with an ASCII hyphen), QR is `<web_url>/l/<shortCode>`, two copies by default, content type `qr_three_lines`, preset `compact`, orientation `across`; rendered at 62 mm and compared structurally (not pixel-for-pixel).
- Place and thing label lines as in section 9.
- Nothing is written to Kept (a fake Kept that fails on any non-GET request).
- Hardware: the container label is already printed and recorded; place and thing labels are recorded in `print-feasibility.md` after a real print.

**#151 Paperless ASN**
- With ASNs 1–100 in Paperless except 7 and 12, and 101–140 printed but not scanned, "fill gaps" prints 7, 12, then 141 onwards; "continue" prints from 141.
- A job that failed before any page was sent, or was cancelled before start, leaves its numbers free; a completed job records them with sheet and cell; an `unconfirmed` or partly printed job keeps all its numbers as printed-not-scanned (never reused, only release or mark lost); a number later found in Paperless counts as assigned.
- Uniqueness is on the integer: a prefix change keeps all reservations and no number is printed twice across prefixes.
- "Continue after the highest" works with only the highest ASN read; "fill gaps" over the cap fails with "too many documents".
- "Use up a started sheet" offers only ASN-tagged sheets of the chosen type; other fillers skip ASN-tagged sheets; cells carry source `paperless-asn` and the number.
- "Use up" on a sheet with 40 free cells prints exactly 40 consecutive free numbers and marks the sheet full; "new sheet, partly, 50" prints 50 labels into a new sheet, which with the sheet ID cell leaves 51 used and 138 free (L4731REV); "new sheet, complete" prints 188 labels and the ID cell (the repo's sheet-ID-cell convention; the mockups' "189" is read as 188 plus the ID cell).
- The printer list holds page printers only; sheet types without `allow_qr` are not offered.
- Release without the confirmation is refused in UI and API; marking lost removes the number for good; a lost number never appears in a later job.
- Two jobs started at once never share a number (concurrency test).
- Series (10.7): overlapping ranges on one connection are refused and on two connections accepted; a marker with a digit is refused; the label text is `<instance prefix>-<marker>-<number>` (`ASN-GEM-20107`) and starts with the instance prefix; free numbers and the highest number are taken inside the range only; an exhausted range ends the job before any reservation; the same integer in two connections is reserved independently; a connection with series or reservations cannot be removed.
- Paperless unreachable: the job cannot start, the page says why; the document list is read with `archive_serial_number` only, ordered by ASN, page size 1000, `Accept: application/json; version=10` (request assertions: no `content` field; a short or clamped answer is an error).
- No QR is fetched from an external service (network guard in the test).

## 15. Deliverables and ADRs (the owner writes them, before the matching merge)

| ADR | Supersedes / extends | Covers |
|---|---|---|
| **Image proxy and cache** | `Related: 0046, 0074` (no Supersedes). ADR 0046 listed "a tile grid with pictures and an image proxy" as never built; its status is `Superseded by 0074`, and 0074 does not restate that item. 0046 stays untouched (a partial supersede is not allowed by the ADR rules); the new ADR records that the need arose in P4 | the proxy exists; sources are plugin-given paths under the configured base address; the limits and cache of section 7; no third-party image service |
| Capability table as the single source of the integration lists | `Related: 0074` | one table of integrations and their capability flags (`lookup`, `search`, `details`, `asn`); static types and a guard test enforce that every list agrees; non-lookup integrations (Paperless) are entries with their own flags |
| Search across integrations | `Related: 0074` | the aggregate endpoint, per-integration deadlines, partial results as data, exact match first |
| Person names hidden by default per integration | settles milestone decision D10 (#244) | the setting, the plugin-projection enforcement point, masked row; only integrations that declare person fields |
| Kept as a read-only integration | `Related`: milestone decision D2 (#173), ADR 0049, 0073 | token scope `read`, sealed; nothing written back; the three label kinds |
| Paperless ASN number sets and reservations | settles milestone decision D19 (#151); the capability table, the connections and series, and the ASN-tagged sheets are three further ADRs (one decision each) | the four sets, live read, uniqueness by integer within one Paperless connection, outcome rules, ASN-tagged sheets, mark lost versus confirmed release; Paperless as a non-lookup integration with capability flags |
| Paperless connections and ASN series (operator decision 2026-12-15) | refines the uniqueness rule above | several named Paperless connections (own prefix and integer space), several series per connection (name, letters-only marker, non-overlapping range, padding), label text `<instance prefix>-<marker>-<number>`, free numbers only inside the range; its own ADR (one decision each: number sets, connections and series, ASN-tagged sheets) |

Draft content of the image-proxy ADR for the owner (template of `docs/decisions/_template.md`, English, one decision): **Decision** – (1) `GET /api/v1/lookup/{app}/{id}/image` serves hub-produced, re-encoded images; (2) a plugin names an image only as a path under the integration's configured base address or generates one; (3) the hub contacts no other host, follows no cross-host redirect and refuses private targets unless the configured address is one; (4) 5 MiB, pixel cap, allowed types with magic check, SVG refused; (5) disk cache bounded by budget and TTL, keyed per base address, purge by admin; (6) the browser never receives an upstream address or token. **Context** – search hits and the item page need a picture; integration images sit behind tokens. **Rejected** – hot-linking the upstream (leaks address and requires its auth in the browser); no pictures (hits are hard to tell apart). **Related** – 0046 (listed an image proxy as never built), 0074, 0033, 0068, 0069. **Enforced by** – the SSRF and cache tests of section 14.

The register gets D68 onward for these, after the owner assigns numbers (next free: D68, ADR 0077). The ADRs are written in task order inside the plan: capability table, image proxy, search, person names, Kept, ASN number sets, connections and series, ASN-tagged sheets.

## 16. Order of work

1. Registry as the single app list and the contract additions (`kind`, `facts`, `details`, `image`); guard test. No UI.
2. Image proxy and cache (#28), ADR first; Spoolman swatch as the first source.
3. Search per integration and the aggregate (#242, #343); Snipe-IT, Grocy, then Spoolman facts.
4. Details and the D10 switch (#244).
5. Snipe-IT location assets and honest messages (#236, after PR #541 is on the milestone branch).
6. Kept plugin, settings tab and the three labels (#173).
7. Paperless client, settings, `asn_reservations` migration, number logic and preview, job, numbers page (#151), with the spike as its first task.

Backend tasks may start before UI tasks; the approved mockups gate UI (D25, done). One migration (ASN) in this package; it lands before P5's migrations.

## 17. Left to the builder

- Exact upstream calls and field names per integration (confirmed in the spikes); the Grocy barcode search route.
- Whether details are a separate endpoint or part of `LookupResult` (one request per item page is the requirement).
- Cache budget and TTL defaults (they are settings), thumbnail and detail sizes.
- How the frontend writes the typed number runs (a run of three or more neighbours as a range, two as two numbers) in each language, and the exact text of the fixed messages (de/en).
- Whether to add "Mark selected lost" as a follow-up issue.
- Whether Kept's `labelPrinted` is marked by the hub: **not in 1.9.0** (D2, no write-back); revisit when Kept has its own Labelyard integration.
- Page printers and sheet types offered for ASN beyond L4731REV, as long as `allow_qr` holds.

## 18. Maintainer approval

Mockups P4-1 to P4-7c approved as drawn on 2026-12-15 (P4-7d, the series picker and series settings, was added after the operator decision of 2026-12-15 and needs its own approval), including: the person switch in an "Item details" panel on the connection tab, off by default; Kept place and thing labels as drawn (no longer "proposed"); Kept container label 62 mm, QR and three lines, two copies; read-only sealed Kept token, no write-back; the Kept webhook belongs to P5; Paperless ASN labels for numbers not yet assigned exactly as #151; the image proxy needs a new ADR (`Related: 0046, 0074`, no Supersedes; 0046 had listed an image proxy as never built and stays untouched).

**Deviation from the approved mockup p4-07d (to report to the operator, not yet approved):** the frames `settings` and `editor` say "read-only token (sealed)" under each Paperless connection. That is wrong for Paperless (no read-only tokens exist, 10.5). The built text is **"token (sealed), the hub only reads"**. The mockup file stays as approved; the change is shown in the PR for the operator's approval. The connection also shows the visibility warning of 10.5 (not drawn).
